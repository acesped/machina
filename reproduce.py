#!/usr/bin/env python3
"""
Reproduce el último video del canal @deusdigitalis usando Playwright + cookies.
v9.2: better diagnostics.
"""
import asyncio
import base64
import json
import os
import sys
from datetime import datetime
from playwright.async_api import async_playwright

print("[VERSION] reproduce.py v9.2-cookies-diagnostics")

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"
COOKIES_B64   = os.environ.get("YOUTUBE_COOKIES", "")


def sanitize_cookies(cookies):
    clean = []
    dropped = 0
    for c in cookies:
        if not c.get("name") or c.get("value") is None:
            dropped += 1
            continue
        domain = c.get("domain", "")
        if not domain:
            dropped += 1
            continue
        expires = c.get("expires", -1)
        if expires is None:
            expires = -1
        elif isinstance(expires, (int, float)):
            if expires > 10**11:
                expires = int(expires // 1000)
            else:
                expires = int(expires)
            if expires <= 0 and expires != -1:
                expires = -1
            if expires > 2**31 - 1:
                expires = -1
        else:
            expires = -1
        same_site = c.get("sameSite", "Lax")
        if same_site not in ("Strict", "Lax", "None"):
            same_site = "Lax"
        secure = bool(c.get("secure", False))
        if same_site == "None" and not secure:
            same_site = "Lax"
        clean.append({
            "name": c["name"],
            "value": str(c["value"]),
            "domain": domain,
            "path": c.get("path", "/") or "/",
            "secure": secure,
            "httpOnly": bool(c.get("httpOnly", False)),
            "sameSite": same_site,
            "expires": expires,
        })
    if dropped:
        print(f"[WARN] {dropped} cookies descartadas")
    return clean


def load_cookies():
    if not COOKIES_B64:
        print("[ERROR] YOUTUBE_COOKIES no está definido")
        sys.exit(1)
    try:
        raw = base64.b64decode(COOKIES_B64).decode()
        cookies = json.loads(raw)
        print(f"[INFO] {len(cookies)} cookies cargadas desde secret")
        return sanitize_cookies(cookies)
    except Exception as e:
        print(f"[ERROR] No se pudieron decodificar las cookies: {e}")
        sys.exit(1)


def is_duration(s):
    s = (s or "").strip()
    if not s:
        return False
    parts = s.split(":")
    if len(parts) < 2 or len(parts) > 3:
        return False
    return all(p.isdigit() for p in parts)


async def accept_consent(page):
    for sel in [
        'button:has-text("Aceptar todo")', 'button:has-text("Accept all")',
        'button:has-text("Rechazar todo")', 'button:has-text("Reject all")',
        '#introAgreeButton',
    ]:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                await btn.click(timeout=3000)
                return True
        except Exception:
            continue
    return False


async def skip_ad(page):
    for sel in [
        "button.ytp-skip-ad-button",
        "button.ytp-ad-skip-button",
        "button.ytp-ad-skip-button-modern",
        ".ytp-ad-skip-button-container button",
        ".ytp-ad-overlay-close-button",
    ]:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=800):
                await btn.click(timeout=2000)
                print("[INFO] Anuncio saltado")
                return True
        except Exception:
            continue
    return False


async def get_video_title(link):
    aria = await link.get_attribute("aria-label")
    if aria and " by " in aria:
        title = aria.split(" by ")[0].strip()
        if title and not is_duration(title):
            return title
    title = await link.get_attribute("title")
    if title and not is_duration(title):
        return title.strip()
    try:
        parent = link.locator(
            "xpath=ancestor::ytd-rich-grid-media | "
            "ancestor::ytd-grid-video-renderer | "
            "ancestor::ytd-video-renderer | "
            "ancestor::ytd-rich-item-renderer"
        ).first
        if await parent.count() > 0:
            for sel in ["#video-title", "#video-title-link", "yt-formatted-string#video-title", "h3 a"]:
                el = parent.locator(sel).first
                if await el.count() > 0:
                    t = await el.get_attribute("title") or await el.inner_text()
                    if t and not is_duration(t):
                        return t.strip()
    except Exception:
        pass
    return "(título desconocido)"


def extract_video_id(href):
    if "v=" in href:
        return href.split("v=")[1].split("&")[0]
    return None


async def get_video_list(page, limit=3):
    for _ in range(5):
        await page.evaluate("window.scrollBy(0, 900)")
        await asyncio.sleep(1)
    await page.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(1)

    links = await page.locator('a[href*="/watch?v="]').all()
    print(f"[DEBUG] Enlaces /watch?v= encontrados: {len(links)}")

    videos = []
    seen = set()
    for link in links:
        href = await link.get_attribute("href")
        if not href or "/shorts/" in href:
            continue
        vid = extract_video_id(href)
        if not vid or vid in seen:
            continue
        try:
            if await link.is_visible():
                title = await get_video_title(link)
                seen.add(vid)
                videos.append((vid, title))
                if len(videos) >= limit:
                    break
        except Exception:
            continue
    return videos


async def force_play(page):
    return await page.evaluate("""
        () => {
            const videos = document.querySelectorAll('video');
            let attempted = 0, hasSrc = 0;
            for (const v of videos) {
                try {
                    if (v.src || v.currentSrc) hasSrc++;
                    v.muted = true;
                    const p = v.play();
                    if (p && p.then) p.then(() => {}).catch(() => {});
                    attempted++;
                } catch (e) {}
            }
            return { total: videos.length, attempted, hasSrc };
        }
    """)


async def check_login_state(page):
    try:
        avatar = await page.locator(
            'button#avatar-btn, img#avatar, yt-img-shadow#avatar, #end #avatar'
        ).count()
        if avatar > 0:
            return "logged_in"
        signin = await page.locator(
            'a[href*="accounts.google.com/ServiceLogin"], '
            'ytd-button-renderer a:has-text("Sign in"), '
            'a:has-text("Iniciar sesión")'
        ).count()
        if signin > 0:
            return "not_logged_in"
    except Exception:
        pass
    return "unknown"


async def dump_page_info(page, label):
    try:
        url = page.url
        title = await page.title()
        body_text = await page.evaluate("document.body.innerText")
        print(f"[DEBUG] {label}: url={url}")
        print(f"[DEBUG] {label}: title={title}")
        print(f"[DEBUG] {label}: body_text[:500]={body_text[:500]!r}")
    except Exception as e:
        print(f"[DEBUG] {label}: dump error: {e}")


async def check_bot_check(page):
    body_text = await page.evaluate("document.body.innerText")
    for ind in [
        "Sign in to confirm", "Inicia sesión para confirmar",
        "not a bot", "no eres un robot",
        "Verify it's you", "Verifica que eres tú",
        "Confirm your identity", "Confirma tu identidad",
        "This video is unavailable", "Este video no está disponible",
        "Video unavailable",
        "not available in your country", "no está disponible en tu país",
        "has been removed", "ha sido eliminado",
        "only available to members", "solo disponible para miembros",
    ]:
        if ind.lower() in body_text.lower():
            return ind
    return None


async def main():
    print(f"[{datetime.now().isoformat()}] Canal: @{CHANNEL} | Duración: {PLAY_DURATION}s")

    cookies = load_cookies()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--mute-audio",
            ],
        )
        # Firefox UA (cookies vienen de Firefox)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
            ),
            locale="es-ES",
            viewport={"width": 1280, "height": 720},
        )

        await context.add_cookies(cookies)

        page = await context.new_page()

        try:
            print(f"[INFO] Navegando a {CHANNEL_URL}")
            await page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)
            await accept_consent(page)
            await asyncio.sleep(2)

            print(f"[DEBUG] URL final: {page.url}")
            print(f"[DEBUG] Título: {await page.title()}")

            # Verificar si estamos logueados
            login_state = await check_login_state(page)
            print(f"[DEBUG] Login state: {login_state}")

            videos = await get_video_list(page, limit=3)
            if not videos:
                print("[ERROR] No se encontró ningún video")
                await dump_page_info(page, "no_videos")
                sys.exit(1)

            print(f"[INFO] {len(videos)} videos a probar:")
            for i, (vid, title) in enumerate(videos):
                print(f"  {i+1}. {vid} — {title}")

            playing = False
            for i, (vid, title) in enumerate(videos):
                print(f"\n[INFO] === Video {i+1}/{len(videos)}: {vid} — {title} ===")
                video_url = f"https://www.youtube.com/watch?v={vid}"
                print(f"[INFO] Navegando a {video_url}")
                await page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(4)
                await accept_consent(page)

                # Diagnóstico: login state + bot check
                login_state = await check_login_state(page)
                print(f"[DEBUG] Login state en video: {login_state}")

                bot = await check_bot_check(page)
                if bot:
                    print(f"[WARN] Bot-check detectado: {bot}")
                    await dump_page_info(page, f"bot_check_{vid}")
                    continue

                try:
                    await page.wait_for_selector("video", timeout=20000, state="attached")
                except Exception:
                    print("[WARN] No se encontró <video>")
                    await dump_page_info(page, f"no_video_{vid}")
                    continue

                await asyncio.sleep(3)

                state = await page.evaluate("""
                    () => {
                        const v = document.querySelector('video');
                        return v ? {
                            src: !!v.src, currentSrc: !!v.currentSrc,
                            readyState: v.readyState,
                            videoWidth: v.videoWidth,
                            videoHeight: v.videoHeight,
                            error: v.error ? v.error.code : null
                        } : null;
                    }
                """)
                print(f"[DEBUG] Video state: {state}")

                if not state or (not state["src"] and not state["currentSrc"]):
                    print("[WARN] El <video> no tiene fuente")
                    await dump_page_info(page, f"no_source_{vid}")
                    continue

                await force_play(page)
                await asyncio.sleep(2)

                state = await page.evaluate("""
                    () => {
                        const v = document.querySelector('video');
                        return v ? { paused: v.paused, currentTime: v.currentTime } : null;
                    }
                """)
                if state and (state["paused"] or state["currentTime"] == 0):
                    print("[INFO] Click en el player...")
                    try:
                        await page.click(".html5-video-player", timeout=5000)
                        await asyncio.sleep(2)
                        await force_play(page)
                    except Exception as e:
                        print(f"[WARN] Click falló: {e}")

                playing = True
                break

            if not playing:
                print("[ERROR] Ningún video se pudo reproducir")
                await dump_page_info(page, "all_failed")
                try:
                    await page.screenshot(path="error.png", full_page=True)
                    with open("debug.html", "w", encoding="utf-8") as f:
                        f.write(await page.content())
                    print("[INFO] Debug guardado: error.png, debug.html")
                except Exception:
                    pass
                sys.exit(1)

            elapsed = 0
            while elapsed < PLAY_DURATION:
                await asyncio.sleep(5)
                elapsed += 5
                await skip_ad(page)

                state = await page.evaluate("""
                    () => {
                        const v = document.querySelector('video');
                        return v ? {
                            paused: v.paused,
                            currentTime: Math.round(v.currentTime),
                            duration: Math.round(v.duration || 0),
                            ended: v.ended
                        } : null;
                    }
                """)
                print(f"[INFO] t={elapsed}s estado={state}")

                if state and state["paused"] and not state["ended"]:
                    await force_play(page)
                if state and state["ended"]:
                    print("[INFO] Video terminó")
                    break

            print("[OK] Reproducción completada")

        except Exception as e:
            print(f"[ERROR] {e}")
            try:
                await page.screenshot(path="error.png", full_page=True)
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(await page.content())
                print("[INFO] Debug guardado")
            except Exception:
                pass
            sys.exit(1)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

#!/usr/bin/env python3
"""
Reproduce el último video de la fanpage de Facebook @deusdigitalis.
Usa Playwright + cookies opcionales de Facebook.
"""
import asyncio
import base64
import json
import os
import sys
from datetime import datetime
from playwright.async_api import async_playwright

print("[VERSION] reproduce.py v1.0-facebook")

FANPAGE       = os.environ.get("FANPAGE", "deusdigitalis").lstrip("@")
FANPAGE_URL   = os.environ.get("FANPAGE_URL") or f"https://www.facebook.com/{FANPAGE}/videos/"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"
COOKIES_B64   = os.environ.get("FACEBOOK_COOKIES", "")


def sanitize_cookies(cookies):
    clean = []
    for c in cookies:
        if not c.get("name") or c.get("value") is None:
            continue
        domain = c.get("domain", "")
        if not domain:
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
    return clean


def load_cookies():
    if not COOKIES_B64:
        print("[WARN] FACEBOOK_COOKIES no definido — intentando sin login")
        return []
    try:
        raw = base64.b64decode(COOKIES_B64).decode()
        cookies = json.loads(raw)
        print(f"[INFO] {len(cookies)} cookies cargadas desde secret")
        return sanitize_cookies(cookies)
    except Exception as e:
        print(f"[ERROR] Cookies inválidas: {e}")
        return []


async def accept_consent(page):
    for sel in [
        'button:has-text("Aceptar todas")',
        'button:has-text("Accept all")',
        'button:has-text("Allow all cookies")',
        'button:has-text("Permitir todas las cookies")',
        'button:has-text("Only allow essential cookies")',
        'button[data-testid="cookie-policy-manage-dialog-accept-button"]',
        'button[data-cookiebanner="accept_button"]',
        'div[aria-label="Aceptar todas"] button',
    ]:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                await btn.click(timeout=3000)
                print(f"[INFO] Consent aceptado: {sel}")
                await asyncio.sleep(2)
                return True
        except Exception:
            continue
    return False


async def check_login_wall(page):
    body = await page.evaluate("document.body.innerText")
    for ind in [
        "You must log in",
        "Debes iniciar sesión",
        "Log in to continue",
        "Inicia sesión para continuar",
        "See more on Facebook",
        "Ver más en Facebook",
        "Log into Facebook",
        "Inicia sesión en Facebook",
        "Create new account",
        "Crear cuenta nueva",
    ]:
        if ind.lower() in body.lower():
            return ind
    return None


async def check_login_state(page):
    try:
        avatar = await page.locator(
            '[aria-label="Tu perfil"], '
            '[aria-label="Your profile"], '
            '[data-testid="royal_login_button"], '
            'div[aria-label*="cuenta"], '
            'div[aria-label*="account"]'
        ).count()
        if avatar > 0:
            return "logged_in"
        login_btn = await page.locator(
            'button:has-text("Iniciar sesión"), '
            'button:has-text("Log in"), '
            'a[href*="login"]'
        ).count()
        if login_btn > 0:
            return "not_logged_in"
    except Exception:
        pass
    return "unknown"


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


async def find_and_click_video(page):
    """Encuentra un video en la grilla y hace click para abrir el modal."""
    selectors = [
        'a[href*="/videos/"]',
        'a[href*="/watch/"]',
        'a[href*="/reel/"]',
        'a[href*="/reels/"]',
    ]
    for sel in selectors:
        links = await page.locator(sel).all()
        print(f"[DEBUG] {sel}: {len(links)} links")
        for link in links:
            try:
                if not await link.is_visible():
                    continue
                href = await link.get_attribute("href")
                if not href:
                    continue
                if href.rstrip("/").endswith("/videos"):
                    continue
                if "login" in href.lower() or "signup" in href.lower():
                    continue
                print(f"[INFO] Click en link: {href[:80]}")
                await link.click()
                await asyncio.sleep(3)
                return True
            except Exception as e:
                print(f"[WARN] Click falló: {str(e)[:100]}")
                continue
    return False


async def wait_for_video(page):
    try:
        await page.wait_for_selector("video", timeout=15000, state="attached")
        return True
    except Exception:
        return False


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


async def main():
    print(f"[{datetime.now().isoformat()}] Fanpage: @{FANPAGE}")
    print(f"[INFO] URL objetivo: {FANPAGE_URL}")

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
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
            ),
            locale="es-ES",
            viewport={"width": 1280, "height": 720},
        )

        if cookies:
            await context.add_cookies(cookies)

        page = await context.new_page()

        try:
            print(f"[INFO] Navegando a {FANPAGE_URL}")
            await page.goto(FANPAGE_URL, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(4)
            await accept_consent(page)
            await asyncio.sleep(2)

            print(f"[DEBUG] URL final: {page.url}")
            print(f"[DEBUG] Título: {await page.title()}")

            login_state = await check_login_state(page)
            print(f"[DEBUG] Login state: {login_state}")

            wall = await check_login_wall(page)
            if wall:
                print(f"[WARN] Login wall detectado: {wall}")

            # Scroll para cargar videos
            for _ in range(5):
                await page.evaluate("window.scrollBy(0, 900)")
                await asyncio.sleep(1)
            await page.evaluate("window.scrollTo(0, 0)")
            await asyncio.sleep(1)

            videos = await page.locator("video").all()
            print(f"[DEBUG] Videos encontrados en grilla: {len(videos)}")

            playing = False

            # Estrategia 1: reproducir video en grilla
            for i, v in enumerate(videos[:5]):
                try:
                    if not await v.is_visible():
                        continue
                    state = await v.evaluate("""
                        (el) => ({
                            src: !!el.src,
                            currentSrc: !!el.currentSrc,
                            readyState: el.readyState,
                            paused: el.paused,
                            duration: el.duration
                        })
                    """)
                    print(f"[DEBUG] Video {i+1}: {state}")
                    if state["src"] or state["currentSrc"]:
                        await force_play(page)
                        await asyncio.sleep(2)
                        playing = True
                        break
                except Exception as e:
                    print(f"[WARN] Video {i+1} error: {e}")
                    continue

            # Estrategia 2: click en un video para abrir modal
            if not playing:
                print("[INFO] Intentando click en video...")
                clicked = await find_and_click_video(page)
                if clicked:
                    if await wait_for_video(page):
                        await force_play(page)
                        await asyncio.sleep(2)
                        playing = True
                    else:
                        print("[WARN] No se encontró <video> tras click")
                        await dump_page_info(page, "after_click")

            if not playing:
                print("[ERROR] No se pudo reproducir ningún video")
                await dump_page_info(page, "all_failed")
                await page.screenshot(path="error.png", full_page=True)
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(await page.content())
                sys.exit(1)

            # Loop de reproducción
            elapsed = 0
            while elapsed < PLAY_DURATION:
                await asyncio.sleep(5)
                elapsed += 5

                state = await page.evaluate("""
                    () => {
                        const videos = document.querySelectorAll('video');
                        let best = null;
                        for (const v of videos) {
                            if (v.src || v.currentSrc) {
                                if (!best || v.duration > best.duration) {
                                    best = v;
                                }
                            }
                        }
                        return best ? {
                            paused: best.paused,
                            currentTime: Math.round(best.currentTime),
                            duration: Math.round(best.duration || 0),
                            ended: best.ended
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

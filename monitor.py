#!/usr/bin/env python3
"""
Reproduce el último video del canal @deusdigitalis usando Playwright.

Estrategia:
  1. Obtener video ID desde la página del canal (no dispara bot-check)
  2. Reproducir vía URL de embed (evita el bot-check del watch page)
  3. Fallback: extraer URL directa con yt-dlp y reproducir con <video>
"""
import asyncio
import os
import subprocess
import sys
from datetime import datetime
from playwright.async_api import async_playwright

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"


async def accept_consent(page):
    for sel in [
        'button:has-text("Aceptar todo")',
        'button:has-text("Accept all")',
        'button:has-text("Rechazar todo")',
        'button:has-text("Reject all")',
        'tp-yt-paper-button:has-text("Aceptar")',
        'tp-yt-paper-button:has-text("Accept")',
        '#introAgreeButton',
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
    if aria:
        title = aria.split(" by ")[0].strip()
        if title and not title.replace(":", "").replace(" ", "").isdigit():
            return title
    title = await link.get_attribute("title")
    if title and not title.replace(":", "").replace(" ", "").isdigit():
        return title.strip()
    try:
        parent = link.locator(
            "xpath=ancestor::ytd-rich-grid-media | "
            "ancestor::ytd-grid-video-renderer | "
            "ancestor::ytd-video-renderer"
        ).first
        title_el = parent.locator("#video-title").first
        if await title_el.count() > 0:
            t = await title_el.get_attribute("title") or await title_el.inner_text()
            if t:
                return t.strip()
    except Exception:
        pass
    return "(título desconocido)"


async def find_first_video(page):
    for _ in range(5):
        await page.evaluate("window.scrollBy(0, 900)")
        await asyncio.sleep(1)
    await page.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(1)

    links = await page.locator('a[href*="/watch?v="]').all()
    print(f"[DEBUG] Enlaces /watch?v= encontrados: {len(links)}")

    for link in links:
        href = await link.get_attribute("href")
        if not href or "/shorts/" in href:
            continue
        try:
            if await link.is_visible():
                title = await get_video_title(link)
                return link, href, title
        except Exception:
            continue
    return None, None, None


def extract_video_id(href):
    if "v=" in href:
        return href.split("v=")[1].split("&")[0]
    return None


async def force_play(page):
    result = await page.evaluate("""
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
    print(f"[DEBUG] force_play: {result}")
    return result


async def try_embed(page, video_id):
    """Intenta reproducir vía URL de embed. Devuelve (ok, error)."""
    embed_url = (
        f"https://www.youtube.com/embed/{video_id}"
        f"?autoplay=1&mute=1&rel=0&modestbranding=1"
    )
    print(f"[INFO] Probando embed: {embed_url}")
    await page.goto(embed_url, wait_until="domcontentloaded", timeout=60000)
    await asyncio.sleep(3)

    body_text = await page.evaluate("document.body.innerText")
    for ind in [
        "Video unavailable", "Este video no está disponible",
        "Playback on other websites has been disabled",
        "La reproducción en otros sitios web se ha deshabilitado",
        "Sign in to confirm", "Inicia sesión para confirmar",
        "not a bot", "no eres un robot",
    ]:
        if ind.lower() in body_text.lower():
            return False, f"EMBED_ERROR: {ind}"

    try:
        await page.wait_for_selector("video", timeout=15000, state="attached")
    except Exception:
        return False, "no video element"

    state = await page.evaluate("""
        () => {
            const v = document.querySelector('video');
            return v ? {
                src: !!v.src, currentSrc: !!v.currentSrc,
                readyState: v.readyState
            } : null;
        }
    """)
    print(f"[DEBUG] Embed state: {state}")

    if not state or (not state["src"] and not state["currentSrc"]):
        return False, "no source"

    return True, None


async def try_ytdlp(page, video_id):
    """Fallback: extrae URL directa con yt-dlp y reproduce con <video>."""
    print(f"[INFO] yt-dlp fallback para {video_id}")
    cmd = [
        "yt-dlp", "--no-warnings", "--no-playlist",
        "--extractor-args",
        "youtube:player_client=web_safari,tv_embedded,ios,android",
        "-f", "best[height<=720][ext=mp4]/best[height<=720]",
        "-g",
        f"https://www.youtube.com/watch?v={video_id}",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return False, "yt-dlp timeout"

    if r.returncode != 0:
        return False, f"yt-dlp: {r.stderr.strip()[:300]}"

    url = r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""
    if not url or not url.startswith("http"):
        return False, f"yt-dlp URL inválida: {url[:100]}"
    if ".mpd" in url:
        return False, "DASH manifest, no reproducible directo"

    print(f"[INFO] URL directa obtenida ({len(url)} chars)")
    html = f"""<!DOCTYPE html>
    <html><body style="margin:0;background:#000">
    <video id="v" src="{url}" autoplay muted playsinline
           style="width:100%;height:100vh"></video>
    </body></html>"""
    await page.set_content(html)
    await asyncio.sleep(2)
    await force_play(page)
    return True, None


async def main():
    print(f"[{datetime.now().isoformat()}] Canal: @{CHANNEL} | Duración: {PLAY_DURATION}s")
    print(f"[INFO] URL objetivo: {CHANNEL_URL}")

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
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="es-ES",
            viewport={"width": 1280, "height": 720},
        )

        await context.add_cookies([
            {"name": "SOCS",    "value": "CAI",    "domain": ".youtube.com", "path": "/"},
            {"name": "CONSENT", "value": "YES+cb", "domain": ".youtube.com", "path": "/"},
        ])

        page = await context.new_page()

        try:
            print(f"[INFO] Navegando a {CHANNEL_URL}")
            await page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)

            print(f"[DEBUG] URL final: {page.url}")
            print(f"[DEBUG] Título: {await page.title()}")

            await accept_consent(page)
            await asyncio.sleep(2)

            print("[INFO] Esperando contenido del canal...")
            try:
                await page.wait_for_selector(
                    'ytd-rich-grid-renderer, ytd-grid-renderer, '
                    'ytd-section-list-renderer, a[href*="/watch?v="]',
                    timeout=20000, state="attached",
                )
            except Exception as e:
                print(f"[WARN] Timeout esperando contenedor: {e}")

            await asyncio.sleep(2)

            link, href, title = await find_first_video(page)
            if not link:
                await page.screenshot(path="error.png", full_page=True)
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(await page.content())
                print("[ERROR] No se encontró ningún video")
                sys.exit(1)

            video_id = extract_video_id(href)
            print(f"[INFO] Video: {title}")
            print(f"[INFO] ID: {video_id}")

            if not video_id:
                print("[ERROR] No se pudo extraer el video ID")
                sys.exit(1)

            # --- Estrategia 1: embed ---
            ok, err = await try_embed(page, video_id)
            if ok:
                print("[OK] Embed cargado")
            else:
                print(f"[WARN] Embed falló: {err}")
                # --- Estrategia 2: yt-dlp ---
                ok, err = await try_ytdlp(page, video_id)
                if not ok:
                    print(f"[ERROR] yt-dlp falló: {err}")
                    await page.screenshot(path="error.png", full_page=True)
                    with open("debug.html", "w", encoding="utf-8") as f:
                        f.write(await page.content())
                    sys.exit(1)
                print("[OK] yt-dlp cargado")

            # Forzar play
            await force_play(page)
            await asyncio.sleep(2)

            # Si sigue pausado, click en el player
            state = await page.evaluate("""
                () => {
                    const v = document.querySelector('video');
                    return v ? { paused: v.paused, currentTime: v.currentTime } : null;
                }
            """)
            if state and (state["paused"] or state["currentTime"] == 0):
                print("[INFO] Click en el player...")
                try:
                    await page.click("video", timeout=5000)
                    await asyncio.sleep(2)
                    await force_play(page)
                except Exception as e:
                    print(f"[WARN] Click falló: {e}")

            # Loop de reproducción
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

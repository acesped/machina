#!/usr/bin/env python3
"""
Reproduce el último video del canal @deusdigitalis usando Playwright.
"""
import asyncio
import os
import sys
from datetime import datetime
from playwright.async_api import async_playwright

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"


async def accept_consent(page):
    selectors = [
        'button:has-text("Aceptar todo")',
        'button:has-text("Accept all")',
        'button:has-text("Rechazar todo")',
        'button:has-text("Reject all")',
        'tp-yt-paper-button:has-text("Aceptar")',
        'tp-yt-paper-button:has-text("Accept")',
        '#introAgreeButton',
    ]
    for sel in selectors:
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
    """Extrae el título real (no el badge de duración)."""
    # 1) aria-label: "Title by Channel X 2 minutes 44 seconds"
    aria = await link.get_attribute("aria-label")
    if aria:
        title = aria.split(" by ")[0].strip()
        if title and not title.replace(":", "").replace(" ", "").isdigit():
            return title

    # 2) title attribute
    title = await link.get_attribute("title")
    if title and not title.replace(":", "").replace(" ", "").isdigit():
        return title.strip()

    # 3) #video-title dentro del contenedor padre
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


async def check_page_errors(page):
    """Detecta bot-check o video no disponible."""
    body_text = await page.evaluate("document.body.innerText")
    bot_indicators = [
        "Sign in to confirm",
        "not a bot",
        "This helps protect our community",
        "Verifica que no eres un robot",
        "Inicia sesión para confirmar",
        "confirma que no eres un robot",
    ]
    for ind in bot_indicators:
        if ind.lower() in body_text.lower():
            return f"BOT_CHECK: {ind}"

    unavailable = [
        "Video unavailable",
        "Este video no está disponible",
        "This video is unavailable",
        "Private video",
        "Video privado",
    ]
    for ind in unavailable:
        if ind.lower() in body_text.lower():
            return f"VIDEO_UNAVAILABLE: {ind}"

    return None


async def force_play(page):
    """Fuerza play en todos los <video> del DOM."""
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
            viewport={"width": 1920, "height": 1080},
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
                    timeout=20000,
                    state="attached",
                )
            except Exception as e:
                print(f"[WARN] Timeout esperando contenedor: {e}")

            await asyncio.sleep(2)

            link, href, title = await find_first_video(page)
            if not link:
                html = await page.content()
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(html)
                await page.screenshot(path="error.png", full_page=True)
                print("[ERROR] No se encontró ningún video")
                sys.exit(1)

            print(f"[INFO] Video seleccionado: {title}")
            print(f"[INFO] URL video: {href}")

            video_url = href if href.startswith("http") else f"https://www.youtube.com{href}"
            await page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)

            await accept_consent(page)

            # --- CAMBIO CLAVE: state="attached" en vez de "visible" ---
            print("[INFO] Esperando reproductor (attached)...")
            await page.wait_for_selector("video", timeout=30000, state="attached")
            await asyncio.sleep(3)

            # Detectar bot-check / errores
            err = await check_page_errors(page)
            if err:
                print(f"[ERROR] {err}")
                await page.screenshot(path="error.png", full_page=True)
                html = await page.content()
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(html)
                sys.exit(1)

            # Verificar que el video tiene fuente
            state = await page.evaluate("""
                () => {
                    const v = document.querySelector('video');
                    return v ? {
                        src: !!v.src,
                        currentSrc: !!v.currentSrc,
                        readyState: v.readyState,
                        paused: v.paused,
                        currentTime: v.currentTime
                    } : null;
                }
            """)
            print(f"[DEBUG] Estado inicial: {state}")

            if not state or (not state["src"] and not state["currentSrc"]):
                print("[ERROR] El <video> no tiene fuente (posible bot-check o error)")
                await page.screenshot(path="error.png", full_page=True)
                html = await page.content()
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(html)
                sys.exit(1)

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
                print("[INFO] Click en el player para desbloquear...")
                try:
                    await page.click(".html5-video-player", timeout=5000)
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
                    print("[INFO] Video terminó antes de tiempo")
                    break

            print("[OK] Reproducción completada")

        except Exception as e:
            print(f"[ERROR] {e}")
            try:
                await page.screenshot(path="error.png", full_page=True)
                html = await page.content()
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(html)
                print("[INFO] Debug guardado: error.png, debug.html")
            except Exception:
                pass
            sys.exit(1)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

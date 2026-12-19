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
    """Acepta el banner de cookies de Google/YouTube si aparece."""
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
    """Intenta saltar anuncios."""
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


async def find_first_video(page):
    """Hace scroll para cargar videos lazy y devuelve el primer video regular."""
    # Scroll para disparar lazy loading
    for _ in range(5):
        await page.evaluate("window.scrollBy(0, 900)")
        await asyncio.sleep(1)
    await page.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(1)

    # Selector genérico: cualquier enlace a /watch?v= (evita Shorts)
    links = await page.locator('a[href*="/watch?v="]').all()
    print(f"[DEBUG] Enlaces /watch?v= encontrados: {len(links)}")

    for link in links:
        href = await link.get_attribute("href")
        if not href or "/shorts/" in href:
            continue
        try:
            if await link.is_visible():
                title = (await link.get_attribute("title")) or (await link.inner_text())
                return link, href, (title or "").strip()
        except Exception:
            continue
    return None, None, None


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

        # Cookies de consentimiento pre-establecidas (evita el banner)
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

            if "consent" in page.url:
                print("[WARN] Redirigido a consent, reintentando...")
                await accept_consent(page)
                await page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(3)

            # Esperar contenedor (state="attached" es más permisivo que "visible")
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

            # Buscar primer video
            link, href, title = await find_first_video(page)
            if not link:
                html = await page.content()
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(html)
                await page.screenshot(path="error.png", full_page=True)
                print("[ERROR] No se encontró ningún video")
                print(f"[DEBUG] HTML guardado ({len(html)} bytes) en debug.html")
                sys.exit(1)

            print(f"[INFO] Video seleccionado: {title}")
            print(f"[INFO] URL video: {href}")

            # Navegar directamente al video
            video_url = href if href.startswith("http") else f"https://www.youtube.com{href}"
            await page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)

            await accept_consent(page)

            print("[INFO] Esperando reproductor...")
            await page.wait_for_selector("video", timeout=30000)
            await asyncio.sleep(3)

            # Forzar reproducción
            await page.evaluate("""
                () => {
                    const v = document.querySelector('video');
                    if (v) { v.muted = true; v.play().catch(()=>{}); }
                }
            """)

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
                    await page.evaluate("document.querySelector('video')?.play()")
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

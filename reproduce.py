#!/usr/bin/env python3
"""
Reproduce el último video del canal de YouTube indicado usando Playwright.
"""
import asyncio
import os
import sys
from datetime import datetime
from playwright.async_api import async_playwright

CHANNEL        = os.environ.get("CHANNEL", "sismonauta")
CHANNEL_URL    = f"https://www.youtube.com/@deusdigitalis/videos"
PLAY_DURATION  = int(os.environ.get("PLAY_DURATION", "300"))   # segundos
HEADLESS       = os.environ.get("HEADLESS", "true").lower() == "true"


async def handle_consent(page):
    """Acepta el banner de cookies/consentimiento si aparece."""
    selectors = [
        'button:has-text("Aceptar todo")',
        'button:has-text("Accept all")',
        'button[aria-label="Aceptar todo"]',
        'button[aria-label="Accept all"]',
        'tp-yt-paper-button:has-text("Aceptar")',
        'tp-yt-paper-button:has-text("Accept")',
    ]
    for sel in selectors:
        try:
            await page.click(sel, timeout=3000)
            print(f"[INFO] Consent aceptado: {sel}")
            return True
        except Exception:
            continue
    return False


async def skip_ad(page):
    """Intenta saltar anuncios si aparecen."""
    for sel in [
        "button.ytp-skip-ad-button",
        "button.ytp-ad-skip-button",
        "button.ytp-ad-skip-button-modern",
        ".ytp-ad-skip-button-container button",
    ]:
        try:
            await page.click(sel, timeout=1500)
            print("[INFO] Anuncio saltado")
            return True
        except Exception:
            continue
    return False


async def main():
    print(f"[{datetime.now().isoformat()}] Canal: {CHANNEL} | Duración: {PLAY_DURATION}s")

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
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="es-ES",
            viewport={"width": 1280, "height": 720},
        )

        page = await context.new_page()

        try:
            print(f"[INFO] Navegando a {CHANNEL_URL}")
            await page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)

            await handle_consent(page)

            print("[INFO] Esperando lista de videos...")
            await page.wait_for_selector(
                'a#video-title-link, ytd-rich-grid-media a#video-title-link, '
                'ytd-grid-video-renderer a#video-title',
                timeout=30000,
            )

            first = page.locator("a#video-title-link").first
            title = await first.get_attribute("title") or await first.inner_text()
            print(f"[INFO] Video seleccionado: {title}")

            await first.click()

            print("[INFO] Esperando reproductor...")
            await page.wait_for_selector("video", timeout=30000)
            await asyncio.sleep(3)

            # Forzar reproducción (por si autoplay no dispara)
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
                print("[INFO] Screenshot guardado: error.png")
            except Exception:
                pass
            sys.exit(1)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

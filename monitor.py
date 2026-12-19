#!/usr/bin/env python3
"""
Reproduce el último video del canal @deusdigitalis usando Playwright.

Cadena de fallbacks (para sortear el bot-check de YouTube en GH Actions):
  1. Embed youtube.com/embed
  2. Embed youtube-nocookie.com/embed
  3. yt-dlp con múltiples player_client (android_vr, web_creator, tv, mweb, ios)
  4. Invidious (múltiples instancias públicas)
  5. Piped (múltiples instancias públicas)
  6. Cobalt API
"""
import asyncio
import os
import subprocess
import sys
from datetime import datetime
from playwright.async_api import async_playwright

print("[VERSION] reproduce.py v3.0-multi-fallback")

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"

INVIDIOUS_INSTANCES = [
    "https://inv.nadeko.net",
    "https://invidious.nerdvpn.de",
    "https://yewtu.be",
    "https://invidious.privacyredirect.com",
    "https://iv.melmac.space",
    "https://invidious.f5.si",
    "https://invidious.reallyaweso.me",
    "https://inv.tux.pizza",
]

PIPED_INSTANCES = [
    "https://pipedapi.kavin.rocks",
    "https://pipedapi.adminforge.de",
    "https://api.piped.private.coffee",
    "https://pipedapi.reallyaweso.me",
    "https://pipedapi.drgns.space",
]

COBALT_INSTANCES = [
    "https://api.cobalt.tools",
    "https://co.wuk.sh",
]


# ---------- Utilidades ----------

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


async def play_direct_url(page, url, label):
    """Carga la URL directa en un <video> propio y reproduce."""
    print(f"[INFO] Reproduciendo URL directa ({label}): {url[:80]}...")
    html = f"""<!DOCTYPE html>
    <html><body style="margin:0;background:#000">
    <video id="v" src="{url}" autoplay muted playsinline
           crossorigin="anonymous"
           style="width:100%;height:100vh"></video>
    </body></html>"""
    await page.set_content(html)
    await asyncio.sleep(2)
    await force_play(page)
    return True


# ---------- Estrategia 1: Embed ----------

async def try_embed(page, video_id, domain="www.youtube.com"):
    embed_url = (
        f"https://{domain}/embed/{video_id}"
        f"?autoplay=1&mute=1&rel=0&modestbranding=1&playsinline=1"
    )
    print(f"[INFO] Probando embed: {embed_url}")
    try:
        await page.goto(embed_url, wait_until="domcontentloaded", timeout=60000)
    except Exception as e:
        return False, f"goto: {e}"
    await asyncio.sleep(4)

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


# ---------- Estrategia 2: yt-dlp con múltiples clientes ----------

async def try_ytdlp_clients(video_id):
    clients = ["android_vr", "web_creator", "tv", "mweb", "ios", "android", "web_safari"]
    for client in clients:
        print(f"[INFO] yt-dlp client: {client}")
        cmd = [
            "yt-dlp", "--no-warnings", "--no-playlist",
            "--extractor-args", f"youtube:player_client={client}",
            "-f", "best[height<=720][ext=mp4]/best[height<=720]",
            "-g",
            f"https://www.youtube.com/watch?v={video_id}",
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            print(f"[WARN] {client}: timeout")
            continue
        if r.returncode == 0 and r.stdout.strip():
            url = r.stdout.strip().splitlines()[0]
            if url.startswith("http") and ".mpd" not in url:
                print(f"[OK] yt-dlp {client} devolvió URL")
                return url, f"yt-dlp/{client}"
            else:
                print(f"[WARN] {client}: URL no reproducible")
        else:
            err = r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "?"
            print(f"[WARN] {client}: {err[:150]}")
    return None, None


# ---------- Estrategia 3: Invidious ----------

async def try_invidious(page, video_id):
    for instance in INVIDIOUS_INSTANCES:
        try:
            print(f"[INFO] Invidious: {instance}")
            r = await page.request.get(
                f"{instance}/api/v1/videos/{video_id}",
                timeout=15000,
            )
            if r.status != 200:
                print(f"[WARN] {instance}: HTTP {r.status}")
                continue
            data = await r.json()

            # Preferir formatStreams (progresivo, con audio)
            for f in data.get("formatStreams", []):
                url = f.get("url")
                if url and "mp4" in f.get("type", ""):
                    return url, f"invidious/{instance}"

            # Fallback: adaptiveFormats con video mp4
            for f in data.get("adaptiveFormats", []):
                url = f.get("url")
                if url and "video/mp4" in f.get("type", ""):
                    return url, f"invidious/{instance}"
        except Exception as e:
            print(f"[WARN] {instance}: {str(e)[:120]}")
            continue
    return None, None


# ---------- Estrategia 4: Piped ----------

async def try_piped(page, video_id):
    for instance in PIPED_INSTANCES:
        try:
            print(f"[INFO] Piped: {instance}")
            r = await page.request.get(
                f"{instance}/streams/{video_id}",
                timeout=15000,
            )
            if r.status != 200:
                print(f"[WARN] {instance}: HTTP {r.status}")
                continue
            data = await r.json()

            # Preferir videoStreams con videoOnly=false (progresivo)
            for s in data.get("videoStreams", []):
                if s.get("videoOnly") is False and "mp4" in s.get("mimeType", ""):
                    return s["url"], f"piped/{instance}"

            # Fallback: cualquier mp4
            for s in data.get("videoStreams", []):
                if "mp4" in s.get("mimeType", ""):
                    return s["url"], f"piped/{instance}"
        except Exception as e:
            print(f"[WARN] {instance}: {str(e)[:120]}")
            continue
    return None, None


# ---------- Estrategia 5: Cobalt ----------

async def try_cobalt(page, video_id):
    for instance in COBALT_INSTANCES:
        try:
            print(f"[INFO] Cobalt: {instance}")
            r = await page.request.post(
                f"{instance}/",
                data={"url": f"https://www.youtube.com/watch?v={video_id}"},
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                timeout=20000,
            )
            if r.status not in (200, 201, 302):
                print(f"[WARN] {instance}: HTTP {r.status}")
                continue
            data = await r.json()
            url = data.get("url") or data.get("audio")
            if url and url.startswith("http"):
                return url, f"cobalt/{instance}"
        except Exception as e:
            print(f"[WARN] {instance}: {str(e)[:120]}")
            continue
    return None, None


# ---------- Main ----------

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

            # ============ CADENA DE FALLBACKS ============
            playing = False

            # 1. Embed youtube.com
            ok, err = await try_embed(page, video_id, "www.youtube.com")
            if ok:
                print("[OK] Embed (youtube.com) cargado")
                playing = True
            else:
                print(f"[WARN] Embed youtube.com falló: {err}")

            # 2. Embed youtube-nocookie.com
            if not playing:
                ok, err = await try_embed(page, video_id, "www.youtube-nocookie.com")
                if ok:
                    print("[OK] Embed (nocookie) cargado")
                    playing = True
                else:
                    print(f"[WARN] Embed nocookie falló: {err}")

            # 3. yt-dlp con múltiples clientes
            if not playing:
                url, source = await try_ytdlp_clients(video_id)
                if url:
                    await play_direct_url(page, url, source)
                    playing = True
                else:
                    print("[WARN] yt-dlp (todos los clientes) falló")

            # 4. Invidious
            if not playing:
                url, source = await try_invidious(page, video_id)
                if url:
                    await play_direct_url(page, url, source)
                    playing = True
                else:
                    print("[WARN] Invidious (todas las instancias) falló")

            # 5. Piped
            if not playing:
                url, source = await try_piped(page, video_id)
                if url:
                    await play_direct_url(page, url, source)
                    playing = True
                else:
                    print("[WARN] Piped (todas las instancias) falló")

            # 6. Cobalt
            if not playing:
                url, source = await try_cobalt(page, video_id)
                if url:
                    await play_direct_url(page, url, source)
                    playing = True
                else:
                    print("[WARN] Cobalt falló")

            if not playing:
                print("[ERROR] Todas las estrategias fallaron")
                await page.screenshot(path="error.png", full_page=True)
                with open("debug.html", "w", encoding="utf-8") as f:
                    f.write(await page.content())
                sys.exit(1)

            # ============ LOOP DE REPRODUCCIÓN ============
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
                    await page.click("video", timeout=5000)
                    await asyncio.sleep(2)
                    await force_play(page)
                except Exception as e:
                    print(f"[WARN] Click falló: {e}")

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

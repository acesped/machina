#!/usr/bin/env python3
"""
Reproduce el último video del canal @deusdigitalis.
v6.0: free proxy rotation + InnerTube con visitorData.
"""
import asyncio
import json
import os
import random
import subprocess
import sys
from datetime import datetime
from playwright.async_api import async_playwright

print("[VERSION] reproduce.py v6.0-freeproxy-innertube")

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"
MAX_VIDEOS    = int(os.environ.get("MAX_VIDEOS", "3"))
MAX_PROXIES   = int(os.environ.get("MAX_PROXIES", "20"))

INNERTUBE_KEY = "AIzaSyA8eiZmM1FaDVjRy-df2KTyQ_vz_yYM39w"
INNERTUBE_URL = f"https://www.youtube.com/youtubei/v1/player?key={INNERTUBE_KEY}"

# Fuentes de proxies gratuitos (HTTP/HTTPS)
PROXY_SOURCES = [
    "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=10000&country=all&ssl=yes&anonymity=all",
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt",
]


def is_duration(s):
    s = (s or "").strip()
    if not s:
        return False
    parts = s.split(":")
    if len(parts) < 2 or len(parts) > 3:
        return False
    return all(p.isdigit() for p in parts)


def fetch_free_proxies():
    """Descarga listas públicas de proxies HTTP."""
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        print("[WARN] curl_cffi no instalado")
        return []

    proxies = set()
    for src in PROXY_SOURCES:
        try:
            print(f"[INFO] Descargando proxies de {src[:60]}...")
            r = cffi_requests.get(src, impersonate="chrome124", timeout=15)
            if r.status_code != 200:
                print(f"[WARN] HTTP {r.status_code}")
                continue
            for line in r.text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if ":" in line and not line.startswith("http"):
                    proxies.add(f"http://{line}")
                elif line.startswith("http"):
                    proxies.add(line)
        except Exception as e:
            print(f"[WARN] {src[:60]}: {str(e)[:100]}")
    result = list(proxies)
    random.shuffle(result)
    print(f"[INFO] {len(result)} proxies descargados")
    return result[:MAX_PROXIES]


def try_innertube_with_proxy(video_id, proxy_url):
    """Llama a InnerTube usando un proxy."""
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        return None, None

    payload = {
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20241201.01.00",
                "hl": "en", "gl": "US",
            }
        },
        "videoId": video_id,
        "contentCheckOk": True,
        "racyCheckOk": True,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://www.youtube.com",
        "Referer": "https://www.youtube.com/",
    }
    try:
        r = cffi_requests.post(
            INNERTUBE_URL,
            json=payload,
            headers=headers,
            impersonate="chrome124",
            proxies={"http": proxy_url, "https": proxy_url},
            timeout=20,
        )
    except Exception:
        return None, None

    if r.status_code != 200:
        return None, None
    try:
        data = r.json()
    except Exception:
        return None, None

    if data.get("playabilityStatus", {}).get("status") != "OK":
        return None, None

    streaming = data.get("streamingData", {})
    formats = streaming.get("formats", []) + streaming.get("adaptiveFormats", [])
    for f in formats:
        if "url" in f and "mp4" in f.get("mimeType", ""):
            return f["url"], proxy_url
    return None, None


def try_innertube_with_proxies(video_id, proxies):
    """Prueba InnerTube con cada proxy hasta que uno funcione."""
    for i, proxy in enumerate(proxies):
        print(f"[INFO] Proxy {i+1}/{len(proxies)}: {proxy[:50]}")
        url, used = try_innertube_with_proxy(video_id, proxy)
        if url:
            print(f"[OK] Proxy funcionó: {proxy[:50]}")
            return url, f"innertube-proxy/{proxy}"
    return None, None


async def accept_consent(page):
    for sel in [
        'button:has-text("Aceptar todo")',
        'button:has-text("Accept all")',
        'button:has-text("Rechazar todo")',
        'button:has-text("Reject all")',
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


async def get_video_title(link):
    aria = await link.get_attribute("aria-label")
    if aria and " by " in aria:
        title = aria.split(" by ")[0].strip()
        if title and not is_duration(title):
            return title
    title = await link.get_attribute("title")
    if title and not is_duration(title):
        return title.strip()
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


async def play_direct_url(page, url, label):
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


async def main():
    print(f"[{datetime.now().isoformat()}] Canal: @{CHANNEL} | Duración: {PLAY_DURATION}s")

    proxies = fetch_free_proxies()
    if not proxies:
        print("[ERROR] No se pudieron descargar proxies")
        sys.exit(1)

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
            await accept_consent(page)
            await asyncio.sleep(2)

            videos = await get_video_list(page, limit=MAX_VIDEOS)
            if not videos:
                print("[ERROR] No se encontró ningún video")
                sys.exit(1)

            print(f"[INFO] {len(videos)} videos a probar:")
            for i, (vid, title) in enumerate(videos):
                print(f"  {i+1}. {vid} — {title}")

            playing = False
            for i, (vid, title) in enumerate(videos):
                print(f"\n[INFO] === Video {i+1}/{len(videos)}: {vid} — {title} ===")
                url, source = try_innertube_with_proxies(vid, proxies)
                if url:
                    await play_direct_url(page, url, source)
                    playing = True
                    break
                print(f"[WARN] Video {vid} falló con todos los proxies")

            if not playing:
                print("[ERROR] Ningún proxy funcionó para ningún video")
                sys.exit(1)

            await force_play(page)
            await asyncio.sleep(2)

            elapsed = 0
            while elapsed < PLAY_DURATION:
                await asyncio.sleep(5)
                elapsed += 5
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
                    break

            print("[OK] Reproducción completada")

        except Exception as e:
            print(f"[ERROR] {e}")
            sys.exit(1)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

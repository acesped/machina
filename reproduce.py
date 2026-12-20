#!/usr/bin/env python3
"""
v8.0: InnerTube con visitorData + headers correctos + ANDROID_VR.
"""
import asyncio
import os
import sys
from datetime import datetime
from playwright.async_api import async_playwright

print("[VERSION] reproduce.py v8.0-visitordata-headers")

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"
MAX_VIDEOS    = int(os.environ.get("MAX_VIDEOS", "3"))

INNERTUBE_KEY = "AIzaSyA8eiZmM1FaDVjRy-df2KTyQ_vz_yYM39w"
INNERTUBE_URL = f"https://www.youtube.com/youtubei/v1/player?key={INNERTUBE_KEY}"

# (name, client_name_header, client_version, client_dict, user_agent)
CLIENTS = [
    ("ANDROID_VR", "28", "1.60.19", {
        "clientName": "ANDROID_VR",
        "clientVersion": "1.60.19",
        "androidSdkVersion": 32,
        "osName": "Android",
        "osVersion": "12L",
        "hl": "en", "gl": "US",
    }, "com.google.android.apps.youtube.vr.oculus/1.60.19 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip"),

    ("ANDROID", "3", "19.09.37", {
        "clientName": "ANDROID",
        "clientVersion": "19.09.37",
        "androidSdkVersion": 30,
        "osName": "Android",
        "osVersion": "11",
        "hl": "en", "gl": "US",
    }, "com.google.android.youtube/19.09.37 (Linux; U; Android 11) gzip"),

    ("IOS", "5", "19.09.3", {
        "clientName": "IOS",
        "clientVersion": "19.09.3",
        "deviceMake": "Apple",
        "deviceModel": "iPhone14,3",
        "osName": "iPhone",
        "osVersion": "15.6.0.19G71",
        "hl": "en", "gl": "US",
    }, "com.google.ios.youtube/19.09.3 (iPhone14,3; U; CPU iOS 15_6 like Mac OS X)"),

    ("TVHTML5", "7", "7.20241201.18.00", {
        "clientName": "TVHTML5",
        "clientVersion": "7.20241201.18.00",
        "hl": "en", "gl": "US",
    }, "Mozilla/5.0 (SMART-TV; Linux; Tizen 6.0) AppleWebKit/537.36 (KHTML, like Gecko) Version/6.0 TV Safari/537.36"),

    ("WEB_EMBEDDED_PLAYER", "56", "1.20241201.01.00", {
        "clientName": "WEB_EMBEDDED_PLAYER",
        "clientVersion": "1.20241201.01.00",
        "clientScreen": "EMBED",
        "hl": "en", "gl": "US",
    }, None),

    ("MWEB", "2", "2.20241201.01.00", {
        "clientName": "MWEB",
        "clientVersion": "2.20241201.01.00",
        "hl": "en", "gl": "US",
    }, "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"),

    ("ANDROID_UNPLUGGED", "29", "8.11.53", {
        "clientName": "ANDROID_UNPLUGGED",
        "clientVersion": "8.11.53",
        "androidSdkVersion": 30,
        "osName": "Android",
        "osVersion": "11",
        "hl": "en", "gl": "US",
    }, "com.google.android.apps.youtube.music/8.11.53 (Linux; U; Android 11) gzip"),
]


def is_duration(s):
    s = (s or "").strip()
    if not s:
        return False
    parts = s.split(":")
    if len(parts) < 2 or len(parts) > 3:
        return False
    return all(p.isdigit() for p in parts)


async def get_visitor_data(page):
    try:
        await page.goto("https://www.youtube.com/", wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2)
        visitor = await page.evaluate("() => window.ytcfg?.data_?.VISITOR_DATA || ''")
        if visitor:
            print(f"[INFO] visitorData: {visitor[:40]}...")
        else:
            print("[WARN] No visitorData found")
        return visitor
    except Exception as e:
        print(f"[WARN] visitorData error: {e}")
        return ""


def try_innertube_client(video_id, visitor_data, client_name, client_name_header,
                         client_version, client_dict, user_agent):
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        return None

    client = dict(client_dict)
    if visitor_data:
        client["visitorData"] = visitor_data

    payload = {
        "context": {"client": client},
        "videoId": video_id,
        "contentCheckOk": True,
        "racyCheckOk": True,
    }

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Goog-Api-Format-Version": "2",
        "X-Youtube-Client-Name": client_name_header,
        "X-Youtube-Client-Version": client_version,
    }
    if visitor_data:
        headers["X-Goog-Visitor-Id"] = visitor_data
    if user_agent:
        headers["User-Agent"] = user_agent

    try:
        r = cffi_requests.post(
            INNERTUBE_URL, json=payload, headers=headers,
            impersonate="chrome124", timeout=20,
        )
    except Exception as e:
        print(f"[WARN] {client_name}: {str(e)[:100]}")
        return None

    if r.status_code != 200:
        print(f"[WARN] {client_name}: HTTP {r.status_code} {r.text[:150]}")
        return None

    try:
        data = r.json()
    except Exception:
        print(f"[WARN] {client_name}: invalid JSON")
        return None

    playability = data.get("playabilityStatus", {})
    status = playability.get("status")
    if status != "OK":
        reason = playability.get("reason", "unknown")
        print(f"[WARN] {client_name}: status={status} reason={reason[:100]}")
        return None

    streaming = data.get("streamingData", {})
    formats = streaming.get("formats", []) + streaming.get("adaptiveFormats", [])
    for f in formats:
        if "url" in f and "mp4" in f.get("mimeType", ""):
            print(f"[OK] {client_name}: got URL")
            return f["url"]

    print(f"[WARN] {client_name}: no mp4 formats")
    return None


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
            # 1. Obtener visitorData
            print("[INFO] Obteniendo visitorData...")
            visitor_data = await get_visitor_data(page)
            await accept_consent(page)
            await asyncio.sleep(2)

            # 2. Navegar al canal
            print(f"[INFO] Navegando a {CHANNEL_URL}")
            await page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)
            await accept_consent(page)
            await asyncio.sleep(2)

            # 3. Obtener lista de videos
            videos = await get_video_list(page, limit=MAX_VIDEOS)
            if not videos:
                print("[ERROR] No se encontró ningún video")
                sys.exit(1)

            print(f"[INFO] {len(videos)} videos a probar:")
            for i, (vid, title) in enumerate(videos):
                print(f"  {i+1}. {vid} — {title}")

            # 4. Probar cada video con cada cliente InnerTube
            playing = False
            for i, (vid, title) in enumerate(videos):
                print(f"\n[INFO] === Video {i+1}/{len(videos)}: {vid} — {title} ===")
                for (name, hdr_name, hdr_ver, cdict, ua) in CLIENTS:
                    print(f"[INFO] Trying client: {name}")
                    url = try_innertube_client(
                        vid, visitor_data, name, hdr_name, hdr_ver, cdict, ua
                    )
                    if url:
                        await play_direct_url(page, url, f"innertube/{name}")
                        playing = True
                        break
                if playing:
                    break
                print(f"[WARN] Video {vid} falló con todos los clientes")

            if not playing:
                print("[ERROR] Ningún cliente InnerTube funcionó")
                sys.exit(1)

            # 5. Loop de reproducción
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
                    print("[INFO] Video terminó")
                    break

            print("[OK] Reproducción completada")

        except Exception as e:
            print(f"[ERROR] {e}")
            sys.exit(1)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

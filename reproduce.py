#!/usr/bin/env python3
"""
Reproduce el último video del canal @deusdigitalis usando Playwright.

Estrategias (en orden):
  1. InnerTube con curl_cffi (TLS impersonation de Chrome) + headers correctos
  2. Embed youtube.com / nocookie con playwright-stealth
  3. yt-dlp con múltiples player_client + player_skip
  4. Invidious / Piped / Cobalt (públicas, suelen fallar)
"""
import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime
from playwright.async_api import async_playwright

print("[VERSION] reproduce.py v5.0-curl-cffi-innertube")

CHANNEL       = os.environ.get("CHANNEL", "deusdigitalis").lstrip("@")
CHANNEL_URL   = os.environ.get("CHANNEL_URL") or f"https://www.youtube.com/@{CHANNEL}/videos"
PLAY_DURATION = int(os.environ.get("PLAY_DURATION", "300"))
HEADLESS      = os.environ.get("HEADLESS", "true").lower() == "true"
MAX_VIDEOS    = int(os.environ.get("MAX_VIDEOS", "5"))

INNERTUBE_KEY = "AIzaSyA8eiZmM1FaDVjRy-df2KTyQ_vz_yYM39w"
INNERTUBE_URL = f"https://www.youtube.com/youtubei/v1/player?key={INNERTUBE_KEY}"


# ---------- Utilidades ----------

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
        'button:has-text("Aceptar todo")',
        'button:has-text("Accept all")',
        'button:has-text("Rechazar todo")',
        'button:has-text("Reject all")',
        'tp-yt-paper-button:has-text("Aceptar")',
        'tp-yt-paper-button:has-text("Accept")',
        '#intro

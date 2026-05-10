"""helpers for routers"""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Request

EXPIRY_MAP = {
    "1h": timedelta(hours=1),
    "3h": timedelta(hours=3),
    "6h": timedelta(hours=6),
    "12h": timedelta(hours=12),
    "1d": timedelta(days=1),
    "3d": timedelta(days=3),
    "never": None,
}


def expiry_to_datetime(value: str) -> Optional[datetime]:
    delta = EXPIRY_MAP.get(value)
    if delta is None:
        return None
    return datetime.utcnow() + delta


def base_url_for(request: Request) -> str:
    from ..config import settings
    if settings.BASE_URL:
        return settings.BASE_URL
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


EXPIRED_HTML = """<!DOCTYPE html>
<html><head><title>Expired \u2014 PawShare</title></head>
<body style="background:#0a0a0a;color:#666;font-family:monospace;display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
  <div style="text-align:center">
    <p style="font-size:48px;margin:0;color:#1e1e1e">\u231b</p>
    <p style="font-size:14px;margin:16px 0 4px;color:#f0f0f0">This file has expired.</p>
    <p style="font-size:12px;color:#444">The uploader set an expiry time on this link.</p>
  </div>
</body></html>"""

NOT_FOUND_HTML = """<!DOCTYPE html>
<html><head><title>Not found \u2014 PawShare</title></head>
<body style="background:#0a0a0a;color:#666;font-family:monospace;display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
  <div style="text-align:center">
    <p style="font-size:48px;margin:0;color:#1e1e1e">404</p>
    <p style="font-size:14px;margin:16px 0 4px;color:#f0f0f0">File not found.</p>
    <p style="font-size:12px;color:#444">This link may be invalid or the file was deleted.</p>
  </div>
</body></html>"""

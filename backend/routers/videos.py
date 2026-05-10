"""video upload + public stream route with embed"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
import html as _html
import os
import mimetypes
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import current_user
from ..db import User, VideoRecord, get_session
from ..services import storage
from ..services.user_creds import decrypt_credential
from ..shortid import generate, slugify
from ._common import EXPIRED_HTML, NOT_FOUND_HTML, base_url_for, expiry_to_datetime
from .accounts import get_user_tg

router = APIRouter()

BOT_AGENTS = (
    "discordbot", "twitterbot", "slackbot", "facebookexternalhit",
    "linkedinbot", "telegrambot", "whatsapp",
)


def _is_bot(ua: str) -> bool:
    ua = (ua or "").lower()
    return any(b in ua for b in BOT_AGENTS)


def _parse_range(header: str, size: int):
    """Return (start, end) or None if header invalid. End is inclusive."""
    if not header or not header.lower().startswith("bytes="):
        return None
    spec = header.split("=", 1)[1].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    s, e = spec.split("-", 1)
    try:
        if s == "":
            # suffix range: last N bytes
            n = int(e)
            if n <= 0:
                return None
            start = max(0, size - n)
            end = size - 1
        else:
            start = int(s)
            end = int(e) if e else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        return None
    end = min(end, size - 1)
    return (start, end)


def _embed_html(rec: VideoRecord, full_url: str) -> str:
    title = _html.escape(rec.title or rec.filename)
    mime = rec.mimetype or "video/mp4"
    sep = "&" if "?" in full_url else "?"
    raw_url = f"{full_url}{sep}raw=1"
    return f"""<!DOCTYPE html>
<html><head>
<meta charset="utf-8" />
<title>{title}</title>
<meta property="og:type" content="video.other" />
<meta property="og:site_name" content="PawShare" />
<meta property="og:title" content="{title}" />
<meta property="og:url" content="{full_url}" />
<meta property="og:video" content="{raw_url}" />
<meta property="og:video:secure_url" content="{raw_url}" />
<meta property="og:video:type" content="{mime}" />
<meta name="twitter:card" content="player" />
<meta name="twitter:title" content="{title}" />
<meta name="twitter:player:stream" content="{raw_url}" />
<meta name="twitter:player:stream:content_type" content="{mime}" />
<meta http-equiv="refresh" content="0; url={full_url}" />
</head><body></body></html>"""


@router.post("/upload/video")
async def upload_video(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(...),
    expires_in: str = Form("never"),
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
):
    bot_token, chat_id = get_user_tg(user)
    mimetype = file.content_type or "video/mp4"
    if not mimetype.startswith("video/"):
        raise HTTPException(400, "File is not a video")

    original_name = file.filename or f"{slugify(title)}.mp4"
    try:
        stored = await storage.upload_encrypted_stream(
            file, original_name, mimetype,
            bot_token=bot_token, chat_id=chat_id,
        )
    except Exception as e:
        raise HTTPException(502, f"Upload failed: {e}")

    short = generate()
    while db.get(VideoRecord, short) is not None:
        short = generate()

    slug_name = slugify(title) + "." + (original_name.rsplit(".", 1)[-1] if "." in original_name else "mp4")
    rec = VideoRecord(
        id=short,
        user_id=user.id,
        title=title,
        filename=slug_name,
        mimetype=mimetype,
        size_bytes=stored["size_bytes"],
        tg_file_id=stored["tg_file_id"],
        tg_msg_id=stored["tg_msg_id"],
        chunks_json=stored["chunks_json"],
        enc_key_wrapped=stored["enc_key_wrapped"],
        enc_nonce_prefix=stored["enc_nonce_prefix"],
        is_encrypted=stored["is_encrypted"],
        created_at=datetime.utcnow(),
        expires_at=expiry_to_datetime(expires_in),
    )
    db.add(rec)
    db.commit()

    base = base_url_for(request)
    return {
        "url": f"{base}/v/{short}/{rec.filename}",
        "shortid": short,
        "title": rec.title,
        "filename": rec.filename,
        "size_bytes": rec.size_bytes,
        "expires_at": rec.expires_at.isoformat() + "Z" if rec.expires_at else None,
        "mimetype": mimetype,
        "encrypted": True,
    }


@router.get("/v/{shortid}/{filename}")
async def stream_video(
    shortid: str,
    filename: str,
    request: Request,
    db: Session = Depends(get_session),
    raw: int = 0,
):
    rec: Optional[VideoRecord] = db.get(VideoRecord, shortid)
    if not rec or rec.deleted:
        return HTMLResponse(NOT_FOUND_HTML, status_code=404)
    if rec.expires_at and rec.expires_at < datetime.utcnow():
        return HTMLResponse(EXPIRED_HTML, status_code=410)

    owner = db.get(User, rec.user_id) if rec.user_id else None
    if not owner or not owner.tg_bot_token_enc:
        return HTMLResponse(NOT_FOUND_HTML, status_code=404)
    bot_token = decrypt_credential(owner.tg_bot_token_enc)

    user_agent = request.headers.get("user-agent", "")
    range_header = request.headers.get("range")
    if _is_bot(user_agent) and not range_header and not raw:
        full_url = f"{base_url_for(request)}/v/{shortid}/{rec.filename}"
        return HTMLResponse(_embed_html(rec, full_url))

    size = rec.size_bytes or 0
    headers = {
        "Content-Type": rec.mimetype or "video/mp4",
        "Content-Disposition": f'inline; filename="{rec.filename}"',
        "Accept-Ranges": "bytes" if size else "none",
        "Cache-Control": "private, max-age=0, no-store",
    }

    if range_header and size:
        rng = _parse_range(range_header, size)
        if rng is None:
            return HTMLResponse("Bad Range", status_code=416,
                                headers={"Content-Range": f"bytes */{size}"})
        start, end = rng
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        headers["Content-Length"] = str(end - start + 1)
        return StreamingResponse(
            storage.stream_decrypted_range(rec, bot_token=bot_token, start=start, end=end),
            status_code=206, headers=headers,
        )

    if size:
        headers["Content-Length"] = str(size)
    return StreamingResponse(
        storage.stream_decrypted(rec, bot_token=bot_token),
        status_code=200, headers=headers,
    )


# ===== video upload from URL =====
class VideoUrlBody(BaseModel):
    url: str
    title: str
    expires_in: str = "never"


class _StreamReader:
    def __init__(self, resp):
        self._iter = resp.aiter_bytes(1024 * 1024).__aiter__()
        self._buf = bytearray()
    async def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            out = bytearray()
            async for chunk in self._iter:
                out.extend(chunk)
            return bytes(out)
        while len(self._buf) < n:
            try: chunk = await self._iter.__anext__()
            except StopAsyncIteration: break
            self._buf.extend(chunk)
        out = bytes(self._buf[:n]); del self._buf[:n]; return out


@router.post("/upload/video-url")
async def upload_video_url(
    request: Request,
    body: VideoUrlBody,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
):
    url = body.url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(400, "URL must start with http:// or https://")
    title = body.title.strip()
    if not title:
        raise HTTPException(400, "Title required")
    bot_token, chat_id = get_user_tg(user)

    timeout = httpx.Timeout(60.0, connect=30.0, read=None, write=None)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        async with client.stream("GET", url, headers={"User-Agent": "PawShare/1.0"}) as resp:
            if resp.status_code >= 400:
                raise HTTPException(400, f"Source returned HTTP {resp.status_code}")
            mimetype = (resp.headers.get("content-type") or "video/mp4").split(";")[0].strip().lower()
            if not mimetype.startswith("video/"):
                # try infer from URL extension
                guessed, _ = mimetypes.guess_type(parsed.path)
                if guessed and guessed.startswith("video/"):
                    mimetype = guessed
                else:
                    raise HTTPException(400, "Source is not a video")
            path_name = os.path.basename(parsed.path) or (slugify(title) + ".mp4")
            if "." not in path_name:
                ext = mimetypes.guess_extension(mimetype) or ".mp4"
                path_name += ext
            reader = _StreamReader(resp)
            try:
                stored = await storage.upload_encrypted_stream(
                    reader, path_name, mimetype,
                    bot_token=bot_token, chat_id=chat_id,
                )
            except Exception as e:
                raise HTTPException(502, f"Upload failed: {e}")

    short = generate()
    while db.get(VideoRecord, short) is not None:
        short = generate()
    slug_name = slugify(title) + "." + (path_name.rsplit(".", 1)[-1] if "." in path_name else "mp4")
    rec = VideoRecord(
        id=short, user_id=user.id, title=title, filename=slug_name,
        mimetype=mimetype, size_bytes=stored["size_bytes"],
        tg_file_id=stored["tg_file_id"], tg_msg_id=stored["tg_msg_id"],
        chunks_json=stored["chunks_json"], enc_key_wrapped=stored["enc_key_wrapped"],
        enc_nonce_prefix=stored["enc_nonce_prefix"], is_encrypted=stored["is_encrypted"],
        created_at=datetime.utcnow(), expires_at=expiry_to_datetime(body.expires_in),
    )
    db.add(rec); db.commit()
    base = base_url_for(request)
    return {
        "url": f"{base}/v/{short}/{rec.filename}",
        "shortid": short, "title": rec.title, "filename": rec.filename,
        "size_bytes": rec.size_bytes,
        "expires_at": rec.expires_at.isoformat() + "Z" if rec.expires_at else None,
        "mimetype": mimetype, "encrypted": True,
    }

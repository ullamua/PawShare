"""File upload (file + URL) and public download."""
from __future__ import annotations

from datetime import datetime
from typing import Optional
import html as _html
import io
import mimetypes
import os
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import current_user
from ..config import settings
from ..db import FileRecord, User, get_session
from ..services import storage
from ..services.user_creds import decrypt_credential
from ..shortid import generate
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


def _is_inline_type(mime: str) -> bool:
    if not mime:
        return False
    mime = mime.lower()
    return (
        mime.startswith("image/")
        or mime.startswith("video/")
        or mime.startswith("audio/")
        or mime in ("application/pdf", "text/plain")
    )


def _bot_embed_html(rec: FileRecord, full_url: str) -> str:
    title = _html.escape(rec.filename)
    mime = (rec.mimetype or "").lower()
    sep = "&" if "?" in full_url else "?"
    raw_url = f"{full_url}{sep}raw=1"
    tags = [
        '<meta charset="utf-8" />',
        f'<title>{title}</title>',
        f'<meta property="og:site_name" content="PawShare" />',
        f'<meta property="og:title" content="{title}" />',
        f'<meta property="og:url" content="{full_url}" />',
    ]
    if mime.startswith("image/"):
        tags += [
            '<meta property="og:type" content="website" />',
            f'<meta property="og:image" content="{raw_url}" />',
            f'<meta property="og:image:secure_url" content="{raw_url}" />',
            f'<meta property="og:image:type" content="{rec.mimetype}" />',
            '<meta name="twitter:card" content="summary_large_image" />',
            f'<meta name="twitter:image" content="{raw_url}" />',
        ]
    elif mime.startswith("video/"):
        tags += [
            '<meta property="og:type" content="video.other" />',
            f'<meta property="og:video" content="{raw_url}" />',
            f'<meta property="og:video:secure_url" content="{raw_url}" />',
            f'<meta property="og:video:type" content="{rec.mimetype}" />',
            '<meta name="twitter:card" content="player" />',
            f'<meta name="twitter:player:stream" content="{raw_url}" />',
            f'<meta name="twitter:player:stream:content_type" content="{rec.mimetype}" />',
        ]
    else:
        tags += [
            '<meta property="og:type" content="website" />',
            f'<meta property="og:description" content="File: {title}" />',
        ]
    tags.append(f'<meta http-equiv="refresh" content="0; url={full_url}" />')
    return "<!DOCTYPE html><html><head>" + "".join(tags) + "</head><body></body></html>"


def _commit_file(db: Session, *, user: User, request: Request, filename: str, mimetype: str, stored: dict, expires_in: str):
    short = generate()
    while db.get(FileRecord, short) is not None:
        short = generate()
    rec = FileRecord(
        id=short,
        user_id=user.id,
        filename=filename or "file",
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
    return rec, short


@router.post("/upload/file")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    expires_in: str = Form("never"),
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
):
    mimetype = (file.content_type or "application/octet-stream").lower()
    if mimetype.startswith("video/"):
        raise HTTPException(400, "Files and images only — please use the Video Upload box for videos.")
    bot_token, chat_id = get_user_tg(user)

    try:
        stored = await storage.upload_encrypted_stream(
            file, file.filename or "file", mimetype,
            bot_token=bot_token, chat_id=chat_id,
        )
    except Exception as e:
        raise HTTPException(502, f"Upload to storage failed: {e}")
    if stored["size_bytes"] > settings.MAX_FILE_SIZE_MB * 1024 * 1024:
        raise HTTPException(413, f"File too large (max {settings.MAX_FILE_SIZE_MB} MB)")

    rec, short = _commit_file(db, user=user, request=request,
                              filename=file.filename or "file",
                              mimetype=mimetype, stored=stored, expires_in=expires_in)
    base = base_url_for(request)
    return {
        "url": f"{base}/f/{short}/{rec.filename}",
        "shortid": short,
        "filename": rec.filename,
        "size_bytes": rec.size_bytes,
        "expires_at": rec.expires_at.isoformat() + "Z" if rec.expires_at else None,
        "mimetype": mimetype,
        "encrypted": True,
    }


# ----- Upload via URL -----

class UrlUploadBody(BaseModel):
    url: str = Field(..., min_length=8)
    expires_in: str = "never"
    filename: Optional[str] = None


class _StreamReader:
    """Adapter giving FastAPI-style .read(n) over an httpx streaming response"""
    def __init__(self, resp: httpx.Response):
        self._iter = resp.aiter_bytes(1024 * 1024).__aiter__()
        self._buf = bytearray()

    async def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            out = bytearray()
            async for chunk in self._iter:
                out.extend(chunk)
            return bytes(out)
        while len(self._buf) < n:
            try:
                chunk = await self._iter.__anext__()
            except StopAsyncIteration:
                break
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out


def _filename_from_url(url: str, content_disposition: Optional[str]) -> str:
    if content_disposition:
        # very small parser for filename="..." or filename=...
        for part in content_disposition.split(";"):
            part = part.strip()
            if part.lower().startswith("filename="):
                v = part.split("=", 1)[1].strip().strip('"').strip("'")
                if v:
                    return os.path.basename(v)
    path = urlparse(url).path
    name = os.path.basename(path) or "download"
    return name or "download"


@router.post("/upload/url")
async def upload_url(
    request: Request,
    body: UrlUploadBody,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
):
    url = body.url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(400, "URL must start with http:// or https://")
    bot_token, chat_id = get_user_tg(user)

    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    timeout = httpx.Timeout(60.0, connect=30.0, read=None, write=None)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        async with client.stream("GET", url, headers={"User-Agent": "PawShare/1.0"}) as resp:
            if resp.status_code >= 400:
                raise HTTPException(400, f"Source returned HTTP {resp.status_code}")

            content_length = resp.headers.get("content-length")
            if content_length and int(content_length) > max_bytes:
                raise HTTPException(413, f"Source file too large (max {settings.MAX_FILE_SIZE_MB} MB)")

            mimetype = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip().lower()
            filename = body.filename or _filename_from_url(url, resp.headers.get("content-disposition"))
            # If we know mime but filename has no useful ext, append one.
            if "." not in filename:
                ext = mimetypes.guess_extension(mimetype) or ""
                filename += ext

            if mimetype.startswith("video/"):
                raise HTTPException(400, "Use the video upload form for video URLs.")

            reader = _StreamReader(resp)
            try:
                stored = await storage.upload_encrypted_stream(
                    reader, filename, mimetype,
                    bot_token=bot_token, chat_id=chat_id,
                )
            except Exception as e:
                raise HTTPException(502, f"Upload failed: {e}")

    if stored["size_bytes"] > max_bytes:
        raise HTTPException(413, f"File too large (max {settings.MAX_FILE_SIZE_MB} MB)")

    rec, short = _commit_file(db, user=user, request=request,
                              filename=filename, mimetype=mimetype,
                              stored=stored, expires_in=body.expires_in)
    base = base_url_for(request)
    return {
        "url": f"{base}/f/{short}/{rec.filename}",
        "shortid": short,
        "filename": rec.filename,
        "size_bytes": rec.size_bytes,
        "expires_at": rec.expires_at.isoformat() + "Z" if rec.expires_at else None,
        "mimetype": mimetype,
        "encrypted": True,
    }


# ----- Public download -----

@router.get("/f/{shortid}/{filename}")
async def download_file(
    shortid: str,
    filename: str,
    request: Request,
    db: Session = Depends(get_session),
    raw: int = 0,
):
    rec: Optional[FileRecord] = db.get(FileRecord, shortid)
    if not rec or rec.deleted:
        return HTMLResponse(NOT_FOUND_HTML, status_code=404)
    if rec.expires_at and rec.expires_at < datetime.utcnow():
        return HTMLResponse(EXPIRED_HTML, status_code=410)

    # Resolve owners TG token for streaming.
    owner = db.get(User, rec.user_id) if rec.user_id else None
    if not owner or not owner.tg_bot_token_enc:
        return HTMLResponse(NOT_FOUND_HTML, status_code=404)
    bot_token = decrypt_credential(owner.tg_bot_token_enc)

    range_header = request.headers.get("range")
    user_agent = request.headers.get("user-agent", "")

    if _is_bot(user_agent) and not range_header and not raw:
        full_url = f"{base_url_for(request)}/f/{shortid}/{rec.filename}"
        return HTMLResponse(_bot_embed_html(rec, full_url))

    disposition = "inline" if _is_inline_type(rec.mimetype) else "attachment"
    headers = {
        "Content-Type": rec.mimetype,
        "Content-Disposition": f'{disposition}; filename="{rec.filename}"',
        "Accept-Ranges": "none",
        "Cache-Control": "private, max-age=0, no-store",
    }
    if rec.size_bytes:
        headers["Content-Length"] = str(rec.size_bytes)

    return StreamingResponse(
        storage.stream_decrypted(rec, bot_token=bot_token),
        status_code=200, headers=headers,
    )

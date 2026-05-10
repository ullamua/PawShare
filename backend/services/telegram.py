"""Telegram Bot API wrapper. All public functions take explicit (token, chat_id)
so per-user credentials can be passed in cleanly"""
from __future__ import annotations

import asyncio
import logging
import random
from typing import AsyncIterator, Optional

import httpx

API_BASE = "https://api.telegram.org"
_log = logging.getLogger("pawshare.telegram")

_MIN_INTERCALL_SLEEP = 1.05
_MAX_RETRIES = 8
_last_send_at: float = 0.0
_send_lock = asyncio.Lock()


def _bot_url(token: str) -> str:
    if not token:
        raise RuntimeError("Telegram bot token not configured")
    return f"{API_BASE}/bot{token}"


async def send_document(
    bot_token: str,
    chat_id: str,
    file_bytes: bytes,
    filename: str,
    mimetype: str,
) -> dict:
    if not chat_id:
        raise RuntimeError("Telegram channel id not configured")
    url = f"{_bot_url(bot_token)}/sendDocument"
    data = {"chat_id": chat_id}

    global _last_send_at
    attempt = 0
    while True:
        async with _send_lock:
            wait = _MIN_INTERCALL_SLEEP - (asyncio.get_event_loop().time() - _last_send_at)
            if wait > 0:
                await asyncio.sleep(wait)
            _last_send_at = asyncio.get_event_loop().time()

        files = {"document": (filename, file_bytes, mimetype)}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(600.0)) as client:
                resp = await client.post(url, data=data, files=files)
        except (httpx.ReadError, httpx.WriteError, httpx.ConnectError, httpx.RemoteProtocolError) as e:
            attempt += 1
            if attempt >= _MAX_RETRIES:
                raise RuntimeError(f"Telegram network error after {attempt} retries: {e}") from e
            backoff = min(60.0, (2 ** attempt) + random.random())
            _log.warning("send_document network error %s, retry %d in %.1fs", e, attempt, backoff)
            await asyncio.sleep(backoff)
            continue

        try:
            payload = resp.json()
        except Exception:
            payload = {}

        if resp.status_code == 429 or (isinstance(payload, dict) and payload.get("error_code") == 429):
            params = (payload.get("parameters") or {}) if isinstance(payload, dict) else {}
            retry_after = float(params.get("retry_after") or resp.headers.get("Retry-After") or 0)
            attempt += 1
            if attempt >= _MAX_RETRIES:
                raise RuntimeError(f"Telegram 429 after {attempt} retries: {payload}")
            backoff = max(retry_after, min(60.0, (2 ** attempt) + random.random()))
            _log.warning("Telegram 429 (chunk %s), sleeping %.1fs (attempt %d/%d)",
                         filename, backoff, attempt, _MAX_RETRIES)
            await asyncio.sleep(backoff)
            continue

        if resp.status_code >= 500:
            attempt += 1
            if attempt >= _MAX_RETRIES:
                resp.raise_for_status()
            backoff = min(60.0, (2 ** attempt) + random.random())
            await asyncio.sleep(backoff)
            continue

        resp.raise_for_status()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram error: {payload}")
        result = payload["result"]
        doc = result.get("document") or result.get("video") or result.get("audio") or {}
        return {
            "file_id": doc.get("file_id"),
            "message_id": result.get("message_id"),
        }


async def get_file_url(bot_token: str, file_id: str) -> str:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(f"{_bot_url(bot_token)}/getFile", params={"file_id": file_id})
        resp.raise_for_status()
        data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram getFile error: {data}")
    file_path = data["result"]["file_path"]
    return f"{API_BASE}/file/bot{bot_token}/{file_path}"


async def stream_file(
    bot_token: str,
    file_id: str,
    range_header: Optional[str] = None,
) -> tuple[httpx.Response, AsyncIterator[bytes], httpx.AsyncClient]:
    download_url = await get_file_url(bot_token, file_id)
    headers = {}
    if range_header:
        headers["Range"] = range_header
    client = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=30.0))
    req = client.build_request("GET", download_url, headers=headers)
    resp = await client.send(req, stream=True)
    return resp, resp.aiter_bytes(64 * 1024), client


async def delete_message(bot_token: str, chat_id: str, message_id: int) -> bool:
    if not bot_token or not chat_id:
        return False
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{_bot_url(bot_token)}/deleteMessage",
                data={"chat_id": chat_id, "message_id": message_id},
            )
            return r.json().get("ok", False)
    except Exception:
        return False


async def test_connection(bot_token: str, channel_id: str) -> dict:
    """validate by calling getMe and posting + deleting a test message"""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            me = await client.get(f"{API_BASE}/bot{bot_token}/getMe")
            me_data = me.json()
            if not me_data.get("ok"):
                return {"valid": False, "bot_username": None, "error": "Invalid bot token"}
            username = me_data["result"].get("username")

            send = await client.post(
                f"{API_BASE}/bot{bot_token}/sendMessage",
                data={"chat_id": channel_id, "text": "pawshare connection test"},
            )
            sent = send.json()
            if not sent.get("ok"):
                return {
                    "valid": False,
                    "bot_username": username,
                    "error": sent.get("description", "Could not post to channel"),
                }
            msg_id = sent["result"]["message_id"]
            await client.post(
                f"{API_BASE}/bot{bot_token}/deleteMessage",
                data={"chat_id": channel_id, "message_id": msg_id},
            )
            return {"valid": True, "bot_username": username, "error": None}
    except Exception as e:
        return {"valid": False, "bot_username": None, "error": str(e)}

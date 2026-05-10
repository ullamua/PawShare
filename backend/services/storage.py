"""upload pipeline: spool → strip metadata → encrypt chunk → push to telegram."""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
from typing import AsyncIterator, Awaitable, Callable, Optional

from . import crypto, metadata as meta_mod, telegram

log = logging.getLogger("pawshare.storage")
_READ_SIZE = 1 * 1024 * 1024


async def upload_encrypted_stream(
    upload,
    filename: str,
    mimetype: str,
    *,
    bot_token: str,
    chat_id: str,
    on_progress: Optional[Callable[[int, int, int], Awaitable[None] | None]] = None,
) -> dict:
    spool_path = await _spool_to_disk(upload)
    try:
        spool_path = meta_mod.strip_file_inplace(spool_path, mimetype, filename)
        size = os.path.getsize(spool_path)
        total_chunks = max(1, math.ceil(size / crypto.CHUNK_PLAINTEXT_SIZE))

        file_key, prefix = crypto.generate_file_key()
        chunks: list[dict] = []
        first_file_id: Optional[str] = None
        first_msg_id: Optional[int] = None
        bytes_uploaded = 0

        with open(spool_path, "rb") as fh:
            for idx in range(total_chunks):
                part = fh.read(crypto.CHUNK_PLAINTEXT_SIZE)
                if not part and idx == 0:
                    part = b""
                ct = crypto.encrypt_chunk(file_key, prefix, idx, part)
                part_name = f"{filename}.enc.{idx:04d}"
                tg = await telegram.send_document(bot_token, chat_id, ct, part_name, "application/octet-stream")
                if not tg.get("file_id"):
                    raise RuntimeError("Telegram did not return a file_id for chunk")
                chunks.append({
                    "file_id": tg["file_id"],
                    "msg_id": tg.get("message_id"),
                    "ciphertext_size": len(ct),
                })
                if idx == 0:
                    first_file_id = tg["file_id"]
                    first_msg_id = tg.get("message_id")
                bytes_uploaded += len(part)
                if on_progress is not None:
                    res = on_progress(idx + 1, total_chunks, bytes_uploaded)
                    if hasattr(res, "__await__"):
                        await res

        log.info("upload_encrypted_stream: %s plaintext=%d bytes chunks=%d",
                 filename, size, len(chunks))
        return {
            "size_bytes": size,
            "tg_file_id": first_file_id,
            "tg_msg_id": first_msg_id,
            "chunks_json": json.dumps(chunks),
            "enc_key_wrapped": crypto.wrap_key(file_key),
            "enc_nonce_prefix": prefix,
            "is_encrypted": True,
        }
    finally:
        try:
            os.unlink(spool_path)
        except OSError:
            pass


async def _spool_to_disk(upload) -> str:
    fd, path = tempfile.mkstemp(prefix="pawshare-upload-")
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                piece = upload.read(_READ_SIZE)
                if hasattr(piece, "__await__"):
                    piece = await piece
                if not piece:
                    break
                out.write(piece)
        return path
    except Exception:
        try: os.unlink(path)
        except OSError: pass
        raise


async def stream_decrypted(rec, *, bot_token: str) -> AsyncIterator[bytes]:
    chunks_json = getattr(rec, "chunks_json", None)
    is_encrypted = bool(getattr(rec, "is_encrypted", False))

    if chunks_json:
        chunks = json.loads(chunks_json)
    else:
        chunks = [{"file_id": rec.tg_file_id, "msg_id": rec.tg_msg_id}]

    file_key = crypto.unwrap_key(rec.enc_key_wrapped) if is_encrypted else None
    prefix = rec.enc_nonce_prefix or b""

    for idx, ch in enumerate(chunks):
        upstream, iterator, client = await telegram.stream_file(bot_token, ch["file_id"], None)
        try:
            buf = bytearray()
            async for piece in iterator:
                buf.extend(piece)
            blob = bytes(buf)
        finally:
            await upstream.aclose()
            await client.aclose()

        if file_key is not None:
            yield crypto.decrypt_chunk(file_key, prefix, idx, blob)
        else:
            yield blob


async def stream_decrypted_range(rec, *, bot_token: str, start: int, end: int) -> AsyncIterator[bytes]:
    """yield plaintext bytes between byte offsets [start, end] inclusive.

    decrypts only the chunks that overlap the requested range.
    """
    chunks_json = getattr(rec, "chunks_json", None)
    is_encrypted = bool(getattr(rec, "is_encrypted", False))
    if chunks_json:
        chunks = json.loads(chunks_json)
    else:
        chunks = [{"file_id": rec.tg_file_id, "msg_id": rec.tg_msg_id}]

    file_key = crypto.unwrap_key(rec.enc_key_wrapped) if is_encrypted else None
    prefix = rec.enc_nonce_prefix or b""
    cps = crypto.CHUNK_PLAINTEXT_SIZE
    remaining = end - start + 1
    cursor = start
    for idx, ch in enumerate(chunks):
        if remaining <= 0:
            break
        chunk_start = idx * cps
        chunk_end = chunk_start + cps - 1
        if chunk_end < cursor:
            continue
        if chunk_start > end:
            break
        upstream, iterator, client = await telegram.stream_file(bot_token, ch["file_id"], None)
        try:
            buf = bytearray()
            async for piece in iterator:
                buf.extend(piece)
            blob = bytes(buf)
        finally:
            await upstream.aclose()
            await client.aclose()
        plain = crypto.decrypt_chunk(file_key, prefix, idx, blob) if file_key is not None else blob
        # slice the relevant portion.
        local_start = max(0, cursor - chunk_start)
        local_end = min(len(plain), end - chunk_start + 1)
        slice_bytes = plain[local_start:local_end]
        if slice_bytes:
            yield slice_bytes
            cursor += len(slice_bytes)
            remaining -= len(slice_bytes)


async def delete_all_chunks(rec, *, bot_token: str, chat_id: str) -> None:
    chunks_json = getattr(rec, "chunks_json", None)
    if chunks_json:
        try:
            chunks = json.loads(chunks_json)
        except Exception:
            chunks = []
    else:
        chunks = [{"msg_id": rec.tg_msg_id}] if getattr(rec, "tg_msg_id", None) else []

    for ch in chunks:
        msg_id = ch.get("msg_id")
        if not msg_id:
            continue
        try:
            await telegram.delete_message(bot_token, chat_id, msg_id)
        except Exception as e:
            log.warning("could not delete TG msg %s: %s", msg_id, e)

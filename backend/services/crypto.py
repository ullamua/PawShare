"""AES-256-GCM encryption with chunked stream support.

Chunk plaintext size is bounded by Telegram's BOT-API DOWNLOAD cap, not the
upload cap.

  * sendDocument cap (upload):  ~50 MB
  * getFile / file/<path> cap (download): 20 MB

if a chunks ciphertext exceeds 20 MB the bot CAN upload it but the resulting
file_id is undownloadable via Bot API - getFile succeeds but the bytes URL
returns nothing, which surfaces to the client as a 0-byte download. so we
keep ciphertext strictly under 20 MB. AES-GCM tag is 16 B, so 19 MiB
plaintext → 19 MiB + 16 B ciphertext, comfortably under the 20 MB cap.
"""
from __future__ import annotations

import base64
import logging
import secrets
import struct
from typing import Iterator

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..config import settings, update_env

log = logging.getLogger("pawshare.crypto")

CHUNK_PLAINTEXT_SIZE = 19 * 1024 * 1024


def _master_key() -> bytes:
    raw = settings.FILE_ENCRYPTION_KEY
    if not raw:
        new = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")
        update_env("FILE_ENCRYPTION_KEY", new)
        log.warning("FILE_ENCRYPTION_KEY not set — generated and persisted a new master key")
        raw = new
    pad = "=" * (-len(raw) % 4)
    key = base64.urlsafe_b64decode(raw + pad)
    if len(key) != 32:
        raise RuntimeError("FILE_ENCRYPTION_KEY must decode to exactly 32 bytes")
    return key


def generate_file_key() -> tuple[bytes, bytes]:
    """Returns (32-byte file key, 8-byte nonce prefix)."""
    return secrets.token_bytes(32), secrets.token_bytes(8)


def wrap_key(file_key: bytes) -> bytes:
    """Wrap per-file key with master key. Layout: nonce(12) || ciphertext."""
    nonce = secrets.token_bytes(12)
    ct = AESGCM(_master_key()).encrypt(nonce, file_key, None)
    return nonce + ct


def unwrap_key(blob: bytes) -> bytes:
    nonce, ct = blob[:12], blob[12:]
    return AESGCM(_master_key()).decrypt(nonce, ct, None)


def _chunk_nonce(prefix: bytes, index: int) -> bytes:
    if len(prefix) != 8:
        raise ValueError("nonce prefix must be 8 bytes")
    return prefix + struct.pack(">I", index)


def encrypt_chunk(file_key: bytes, prefix: bytes, index: int, plaintext: bytes) -> bytes:
    return AESGCM(file_key).encrypt(_chunk_nonce(prefix, index), plaintext, None)


def decrypt_chunk(file_key: bytes, prefix: bytes, index: int, ciphertext: bytes) -> bytes:
    return AESGCM(file_key).decrypt(_chunk_nonce(prefix, index), ciphertext, None)


def split_into_chunks(data: bytes) -> Iterator[bytes]:
    if not data:
        yield b""
        return
    for i in range(0, len(data), CHUNK_PLAINTEXT_SIZE):
        yield data[i : i + CHUNK_PLAINTEXT_SIZE]

"""Per-user Telegram credential storage (encrypted with the master key)"""
from __future__ import annotations

from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import secrets

from .crypto import _master_key


def _enc(plaintext: str) -> bytes:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(_master_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return nonce + ct


def _dec(blob: bytes) -> str:
    nonce, ct = blob[:12], blob[12:]
    return AESGCM(_master_key()).decrypt(nonce, ct, None).decode("utf-8")


def encrypt_credential(value: Optional[str]) -> Optional[bytes]:
    return _enc(value) if value else None


def decrypt_credential(blob: Optional[bytes]) -> Optional[str]:
    return _dec(blob) if blob else None

"""User auth: password hashing + JWT bearer tokens"""
from __future__ import annotations

import time
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from .config import settings
from .db import User, get_session

JWT_ALG = "HS256"
JWT_TTL_SECONDS = 60 * 60 * 24 * 30 


def _truncate_for_bcrypt(p: str) -> bytes:
    # bcrypt only uses the first 72 bytes; we encode then truncate explicitly.
    return p.encode("utf-8")[:72]


def hash_password(p: str) -> str:
    return bcrypt.hashpw(_truncate_for_bcrypt(p), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(p: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(_truncate_for_bcrypt(p), h.encode("utf-8"))
    except Exception:
        return False


def make_token(user_id: int, username: str) -> str:
    payload = {
        "sub": str(user_id),
        "u": username,
        "iat": int(time.time()),
        "exp": int(time.time()) + JWT_TTL_SECONDS,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=JWT_ALG)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[JWT_ALG])


def current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_session),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired")
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    try:
        uid = int(payload.get("sub", "0"))
    except ValueError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token payload")
    user = db.get(User, uid)
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    return user

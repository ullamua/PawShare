"""Auth router: signup, login, username availability."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import current_user, hash_password, make_token, verify_password
from ..db import User, get_session

router = APIRouter(prefix="/auth")

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,32}$")


class SignupBody(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=8, max_length=200)


class LoginBody(BaseModel):
    username: str
    password: str


def _validate_username(u: str) -> str:
    u = (u or "").strip()
    if not USERNAME_RE.match(u):
        raise HTTPException(400, "Username must be 3–32 chars (letters, digits, underscore).")
    return u


@router.get("/username-available")
def username_available(u: str, db: Session = Depends(get_session)):
    try:
        u = _validate_username(u)
    except HTTPException:
        return {"available": False, "valid": False}
    exists = db.query(User).filter(User.username == u).first() is not None
    return {"available": not exists, "valid": True}


@router.post("/signup")
def signup(body: SignupBody, db: Session = Depends(get_session)):
    username = _validate_username(body.username)
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(409, "Username is already taken.")
    if len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters.")
    user = User(username=username, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": make_token(user.id, user.username), "username": user.username}


@router.post("/login")
def login(body: LoginBody, db: Session = Depends(get_session)):
    user = db.query(User).filter(User.username == (body.username or "").strip()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid username or password.")
    return {"token": make_token(user.id, user.username), "username": user.username}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"username": user.username, "tg_connected": bool(user.tg_bot_token_enc and user.tg_channel_id_enc)}

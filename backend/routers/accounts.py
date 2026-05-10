"""Per-user Telegram account connection."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import current_user
from ..db import User, get_session
from ..services import telegram
from ..services.user_creds import decrypt_credential, encrypt_credential

router = APIRouter(prefix="/accounts")


class TelegramConnect(BaseModel):
    bot_token: str
    channel_id: str


@router.get("/status")
def status(user: User = Depends(current_user)):
    connected = bool(user.tg_bot_token_enc and user.tg_channel_id_enc)
    return {
        "telegram": {
            "connected": connected,
            "channel_id": decrypt_credential(user.tg_channel_id_enc) if connected else None,
            "bot_username": user.tg_bot_username if connected else None,
        }
    }


@router.post("/telegram")
async def connect_telegram(body: TelegramConnect, user: User = Depends(current_user), db: Session = Depends(get_session)):
    token = (body.bot_token or "").strip()
    chan = (body.channel_id or "").strip()
    if not token or not chan:
        raise HTTPException(400, "Bot token and channel ID are required.")
    result = await telegram.test_connection(token, chan)
    if not result["valid"]:
        raise HTTPException(400, result.get("error") or "Connection failed")
    user.tg_bot_token_enc = encrypt_credential(token)
    user.tg_channel_id_enc = encrypt_credential(chan)
    user.tg_bot_username = result.get("bot_username")
    db.commit()
    return {"success": True, "bot_username": result["bot_username"]}


@router.delete("/telegram")
def disconnect_telegram(user: User = Depends(current_user), db: Session = Depends(get_session)):
    user.tg_bot_token_enc = None
    user.tg_channel_id_enc = None
    user.tg_bot_username = None
    db.commit()
    return {"success": True}


def get_user_tg(user: User) -> tuple[str, str]:
    """Helper for other routers; returns (bot_token, channel_id) or raises 400"""
    if not user.tg_bot_token_enc or not user.tg_channel_id_enc:
        raise HTTPException(400, "Telegram is not connected for this account.")
    return decrypt_credential(user.tg_bot_token_enc), decrypt_credential(user.tg_channel_id_enc)

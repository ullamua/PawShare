"""Per-user dashboard listing/deletion/stats."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import current_user
from ..db import FileRecord, User, VideoRecord, get_session
from ..services import storage
from ..services.user_creds import decrypt_credential
from ._common import base_url_for

router = APIRouter(prefix="/dashboard")


def _file_to_dict(rec: FileRecord, base: str) -> dict:
    return {
        "shortid": rec.id,
        "filename": rec.filename,
        "mimetype": rec.mimetype,
        "size_bytes": rec.size_bytes,
        "url": f"{base}/f/{rec.id}/{rec.filename}",
        "created_at": rec.created_at.isoformat() + "Z" if rec.created_at else None,
        "expires_at": rec.expires_at.isoformat() + "Z" if rec.expires_at else None,
    }


def _video_to_dict(rec: VideoRecord, base: str) -> dict:
    return {
        "shortid": rec.id,
        "title": rec.title,
        "filename": rec.filename,
        "size_bytes": rec.size_bytes,
        "url": f"{base}/v/{rec.id}/{rec.filename}",
        "created_at": rec.created_at.isoformat() + "Z" if rec.created_at else None,
        "expires_at": rec.expires_at.isoformat() + "Z" if rec.expires_at else None,
    }


@router.get("/files")
def list_files(request: Request, page: int = 1, limit: int = 50,
               user: User = Depends(current_user), db: Session = Depends(get_session)):
    page = max(page, 1)
    limit = min(max(limit, 1), 200)
    base = base_url_for(request)
    q = (db.query(FileRecord)
           .filter(FileRecord.user_id == user.id, FileRecord.deleted == False)
           .order_by(FileRecord.created_at.desc()))
    total = q.count()
    items = q.offset((page - 1) * limit).limit(limit).all()
    return {"items": [_file_to_dict(f, base) for f in items], "page": page, "limit": limit, "total": total}


@router.get("/videos")
def list_videos(request: Request, page: int = 1, limit: int = 50,
                user: User = Depends(current_user), db: Session = Depends(get_session)):
    page = max(page, 1)
    limit = min(max(limit, 1), 200)
    base = base_url_for(request)
    q = (db.query(VideoRecord)
           .filter(VideoRecord.user_id == user.id, VideoRecord.deleted == False)
           .order_by(VideoRecord.created_at.desc()))
    total = q.count()
    items = q.offset((page - 1) * limit).limit(limit).all()
    return {"items": [_video_to_dict(v, base) for v in items], "page": page, "limit": limit, "total": total}


@router.delete("/files/{shortid}")
async def delete_file(shortid: str, user: User = Depends(current_user), db: Session = Depends(get_session)):
    rec = db.get(FileRecord, shortid)
    if not rec or rec.user_id != user.id:
        raise HTTPException(404, "Not found")
    rec.deleted = True
    db.commit()
    if user.tg_bot_token_enc and user.tg_channel_id_enc:
        await storage.delete_all_chunks(
            rec,
            bot_token=decrypt_credential(user.tg_bot_token_enc),
            chat_id=decrypt_credential(user.tg_channel_id_enc),
        )
    return {"success": True}


@router.delete("/videos/{shortid}")
async def delete_video(shortid: str, user: User = Depends(current_user), db: Session = Depends(get_session)):
    rec = db.get(VideoRecord, shortid)
    if not rec or rec.user_id != user.id:
        raise HTTPException(404, "Not found")
    rec.deleted = True
    db.commit()
    if user.tg_bot_token_enc and user.tg_channel_id_enc:
        await storage.delete_all_chunks(
            rec,
            bot_token=decrypt_credential(user.tg_bot_token_enc),
            chat_id=decrypt_credential(user.tg_channel_id_enc),
        )
    return {"success": True}


@router.get("/stats")
def stats(user: User = Depends(current_user), db: Session = Depends(get_session)):
    soon = datetime.utcnow() + timedelta(hours=24)
    total_files = db.query(func.count(FileRecord.id)).filter(
        FileRecord.user_id == user.id, FileRecord.deleted == False).scalar() or 0 
    total_videos = db.query(func.count(VideoRecord.id)).filter(
        VideoRecord.user_id == user.id, VideoRecord.deleted == False).scalar() or 0  
    file_bytes = db.query(func.coalesce(func.sum(FileRecord.size_bytes), 0)).filter(
        FileRecord.user_id == user.id, FileRecord.deleted == False).scalar() or 0  
    video_bytes = db.query(func.coalesce(func.sum(VideoRecord.size_bytes), 0)).filter(
        VideoRecord.user_id == user.id, VideoRecord.deleted == False).scalar() or 0  
    expires_soon = (
        db.query(func.count(FileRecord.id)).filter(
            FileRecord.user_id == user.id, FileRecord.deleted == False,
            FileRecord.expires_at != None, FileRecord.expires_at < soon,  
        ).scalar() or 0
    ) + (
        db.query(func.count(VideoRecord.id)).filter(
            VideoRecord.user_id == user.id, VideoRecord.deleted == False,
            VideoRecord.expires_at != None, VideoRecord.expires_at < soon, 
        ).scalar() or 0
    )
    return {
        "total_files": total_files,
        "total_videos": total_videos,
        "storage_used_bytes": int(file_bytes) + int(video_bytes),
        "expires_soon": expires_soon,
    }

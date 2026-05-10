"""APScheduler cleanup job for expired files & videos (per owners TG creds)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from ..db import FileRecord, SessionLocal, User, VideoRecord
from . import storage
from .user_creds import decrypt_credential

log = logging.getLogger("pawshare.expiry")


def cleanup_expired() -> None:
    now = datetime.utcnow()
    cleaned_files = 0
    cleaned_videos = 0
    db = SessionLocal()
    try:
        for model, counter_name in ((FileRecord, "files"), (VideoRecord, "videos")):
            rows = (
                db.query(model)
                .filter(model.deleted == False)  
                .filter(model.expires_at != None)  
                .filter(model.expires_at < now)
                .all()
            )
            for r in rows:
                owner = db.get(User, r.user_id) if r.user_id else None
                if owner and owner.tg_bot_token_enc and owner.tg_channel_id_enc:
                    try:
                        asyncio.run(storage.delete_all_chunks(
                            r,
                            bot_token=decrypt_credential(owner.tg_bot_token_enc),
                            chat_id=decrypt_credential(owner.tg_channel_id_enc),
                        ))
                    except Exception as e:
                        log.warning("Could not delete TG chunks for %s: %s", r.id, e)
                r.deleted = True
                if counter_name == "files":
                    cleaned_files += 1
                else:
                    cleaned_videos += 1
        db.commit()
    finally:
        db.close()
    if cleaned_files or cleaned_videos:
        log.info("Cleanup: %d files, %d videos", cleaned_files, cleaned_videos)

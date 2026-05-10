"""SQLAlchemy models + session factory"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer, LargeBinary,
    String, Text, create_engine,
)
from sqlalchemy.orm import declarative_base, sessionmaker

DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parent.parent).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "data.db"

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    # Per-user Telegram credentials, encrypted with the master key (AES-GCM).
    tg_bot_token_enc = Column(LargeBinary, nullable=True)
    tg_channel_id_enc = Column(LargeBinary, nullable=True)
    tg_bot_username = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class FileRecord(Base):
    __tablename__ = "files"
    id = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    filename = Column(String, nullable=False)
    mimetype = Column(String, nullable=False)
    size_bytes = Column(Integer)
    tg_file_id = Column(String, nullable=False)
    tg_msg_id = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)
    deleted = Column(Boolean, default=False)
    chunks_json = Column(Text, nullable=True)
    enc_key_wrapped = Column(LargeBinary, nullable=True)
    enc_nonce_prefix = Column(LargeBinary, nullable=True)
    is_encrypted = Column(Boolean, default=False)


class VideoRecord(Base):
    __tablename__ = "videos"
    id = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    title = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    mimetype = Column(String, nullable=False, default="video/mp4")
    size_bytes = Column(Integer)
    tg_file_id = Column(String, nullable=False)
    tg_msg_id = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)
    deleted = Column(Boolean, default=False)
    chunks_json = Column(Text, nullable=True)
    enc_key_wrapped = Column(LargeBinary, nullable=True)
    enc_nonce_prefix = Column(LargeBinary, nullable=True)
    is_encrypted = Column(Boolean, default=False)


_NEW_COLS = [
    ("chunks_json", "TEXT"),
    ("enc_key_wrapped", "BLOB"),
    ("enc_nonce_prefix", "BLOB"),
    ("is_encrypted", "INTEGER DEFAULT 0"),
    ("user_id", "INTEGER"),
]


def create_tables() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(videos)").fetchall()}
        if "tg_file_id" not in cols:
            conn.exec_driver_sql("ALTER TABLE videos ADD COLUMN tg_file_id TEXT")
        if "tg_msg_id" not in cols:
            conn.exec_driver_sql("ALTER TABLE videos ADD COLUMN tg_msg_id INTEGER")
        if "mimetype" not in cols:
            conn.exec_driver_sql("ALTER TABLE videos ADD COLUMN mimetype TEXT DEFAULT 'video/mp4'")

        for table in ("files", "videos"):
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}
            for col_name, col_type in _NEW_COLS:
                if col_name not in existing:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")


def get_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

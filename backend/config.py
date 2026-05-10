"""runtime configuration"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv, set_key

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
if ENV_PATH.exists():
    load_dotenv(ENV_PATH)


class Settings:
    @property
    def BASE_URL(self) -> Optional[str]:
        v = os.getenv("BASE_URL")
        return v.rstrip("/") if v else None

    @property
    def SECRET_KEY(self) -> str:
        # Used to sign JWTs. Must be set in production.
        return os.getenv("SECRET_KEY", "dev-insecure-change-me")

    @property
    def MAX_FILE_SIZE_MB(self) -> int:
        try:
            return int(os.getenv("MAX_FILE_SIZE_MB", "1900"))
        except ValueError:
            return 1900

    @property
    def FILE_ENCRYPTION_KEY(self) -> Optional[str]:
        return os.getenv("FILE_ENCRYPTION_KEY") or None


def update_env(key: str, value: str) -> None:
    ENV_PATH.touch(exist_ok=True)
    os.environ[key] = value or ""
    set_key(str(ENV_PATH), key, value or "", quote_mode="never")


def clear_env(key: str) -> None:
    update_env(key, "")


settings = Settings()

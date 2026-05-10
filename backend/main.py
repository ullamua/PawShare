"""FastAPI app entry point"""
from __future__ import annotations

import logging
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import create_tables
from .routers import accounts, auth as auth_router, dashboard, files, videos
from .services.expiry import cleanup_expired

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("pawshare")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="PawShare")
scheduler = BackgroundScheduler()


@app.get("/health")
async def health():
    return {"status": "ok"}


app.include_router(auth_router.router)
app.include_router(files.router)
app.include_router(videos.router)
app.include_router(accounts.router)
app.include_router(dashboard.router)


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/favicon.png", include_in_schema=False)
async def favicon():
    return FileResponse(str(FRONTEND_DIR / "favicon.png"))


app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.on_event("startup")
def on_startup():
    create_tables()
    # pre-warm the master encryption key (auto-generates + persists if missing).
    try:
        from .services import crypto as _c
        _c._master_key()
    except Exception as e:
        log.warning("could not init master key on startup: %s", e)
    scheduler.add_job(cleanup_expired, "interval", minutes=15, id="cleanup_expired", replace_existing=True)
    scheduler.start()
    log.info("PawShare ready.")


@app.on_event("shutdown")
def on_shutdown():
    try:
        scheduler.shutdown(wait=False)
    except Exception:
        pass

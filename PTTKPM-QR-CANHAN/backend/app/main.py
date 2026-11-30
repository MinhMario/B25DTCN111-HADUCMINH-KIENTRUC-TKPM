"""Điểm khởi chạy ứng dụng FastAPI – Hệ thống điểm danh sự kiện bằng QR (bản 2.2, SQLite)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import db as app_db
from app import models  # noqa: F401
from app.config import BASE_DIR, config
from app.db import get_db, init_database_schema
from app.errors import register_error_handlers
from app.rate_limit import limiter
from app.routers import admin, auth, checkin, events, registrations, reports
from app.services.common import ensure_default_settings
from seed import seed_if_empty

logger = logging.getLogger("qr_event")
_schema_initialized_urls: set[str] = set()


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.upload_dir.mkdir(parents=True, exist_ok=True)
    try:
        url_key = str(app_db.engine.url)
        if url_key not in _schema_initialized_urls:
            init_database_schema(app_db.engine)
            _schema_initialized_urls.add(url_key)
            with app_db.SessionLocal() as db:
                if config.is_sqlite and "test_qr_event" not in url_key:
                    seed_if_empty(db)
                else:
                    ensure_default_settings(db)
    except Exception:
        logger.exception("Khởi tạo cơ sở dữ liệu thất bại; API có thể không hoạt động đúng.")
    yield


app = FastAPI(
    title=config.app_name,
    version="2.2.0",
    description="Backend Hệ thống điểm danh sự kiện bằng mã QR (Nhóm 4) – SQLite + FastAPI v2.2",
    lifespan=lifespan,
)

app.state.limiter = limiter
register_error_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

config.upload_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(config.upload_dir)), name="uploads")

FRONTEND_DIR = BASE_DIR.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/web", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(admin.router, prefix=API_PREFIX)
app.include_router(events.router, prefix=API_PREFIX)
app.include_router(registrations.router, prefix=API_PREFIX)
app.include_router(checkin.router, prefix=API_PREFIX)
app.include_router(reports.router, prefix=API_PREFIX)


@app.get("/api/v1/health", tags=["Health"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "database": "connected",
        "engine": "sqlite" if config.is_sqlite else "mysql",
    }


@app.get("/", tags=["Health"])
def root() -> dict[str, str]:
    return {"message": f"{config.app_name} v2.2 (SQLite) đang chạy. Mở /web/ hoặc /docs để sử dụng."}


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<rect width="32" height="32" rx="6" fill="#1d4ed8"/>'
        '<text x="16" y="21" text-anchor="middle" font-family="sans-serif" font-weight="bold" font-size="14" fill="#fff">QR</text>'
        "</svg>"
    )
    return Response(content=svg, media_type="image/svg+xml")

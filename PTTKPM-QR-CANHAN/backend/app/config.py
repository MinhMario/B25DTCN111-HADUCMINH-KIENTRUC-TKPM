"""Cấu hình ứng dụng đọc từ biến môi trường / file .env (mặc định dùng SQLite)."""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else BASE_DIR / p


class Settings:
    def __init__(self) -> None:
        self.app_name: str = os.getenv("APP_NAME", "QR Event Attendance API")
        self.db_engine: str = os.getenv("DB_ENGINE", "sqlite").strip().lower()
        self.sqlite_path: Path = _resolve_path(os.getenv("SQLITE_PATH", "qr_event.db"))

        # Tùy chọn dự phòng nếu cấu hình DATABASE_URL rõ ràng
        self.db_host: str = os.getenv("DB_HOST", "127.0.0.1")
        self.db_port: int = int(os.getenv("DB_PORT", "3306"))
        self.db_user: str = os.getenv("DB_USER", "root")
        self.db_password: str = os.getenv("DB_PASSWORD", "")
        self.db_name: str = os.getenv("DB_NAME", "qr_event_v2_db")
        self._explicit_db_url: str | None = os.getenv("DATABASE_URL") or None

        env_jwt = os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY") or ""
        if not env_jwt:
            logging.getLogger("qr_event").warning(
                "Chưa cấu hình JWT_SECRET_KEY trong .env; tạm sinh khóa ngẫu nhiên theo phiên chạy."
            )
            env_jwt = secrets.token_hex(32)
        self.jwt_secret_key: str = env_jwt
        self.qr_secret_key: str = os.getenv("QR_SECRET_KEY") or self.jwt_secret_key
        self.jwt_algorithm: str = "HS256"
        self.access_token_expire_minutes: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

        self.frontend_url: str = os.getenv(
            "FRONTEND_URL",
            "http://127.0.0.1:5500,http://localhost:5500,http://127.0.0.1:8000,http://localhost:8000,http://localhost:5173",
        )
        self.upload_dir: Path = _resolve_path(os.getenv("UPLOAD_DIR", "uploads"))
        self.max_banner_bytes: int = int(float(os.getenv("MAX_BANNER_MB", "2")) * 1024 * 1024)

        self.smtp_host: str = os.getenv("SMTP_HOST", "").strip()
        self.smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user: str = os.getenv("SMTP_USER", "").strip()
        self.smtp_password: str = os.getenv("SMTP_PASSWORD", "")
        self.smtp_from: str = os.getenv("SMTP_FROM", self.smtp_user or "noreply@qrevent.vn")
        self.smtp_use_tls: bool = os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
        self.smtp_use_ssl: bool = os.getenv("SMTP_USE_SSL", "false").lower() in ("1", "true", "yes")

        self.rate_limit_enabled: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() in ("1", "true", "yes")

    @property
    def is_sqlite(self) -> bool:
        if self._explicit_db_url:
            return self._explicit_db_url.startswith("sqlite")
        return self.db_engine == "sqlite"

    @property
    def database_url(self) -> str | URL:
        if self._explicit_db_url:
            return self._explicit_db_url
        if self.db_engine == "sqlite":
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{self.sqlite_path.as_posix()}"
        return URL.create(
            "mysql+pymysql",
            username=self.db_user,
            password=self.db_password or None,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"charset": "utf8mb4"},
        )

    @property
    def cors_origins(self) -> list[str]:
        origins = [o.strip() for o in self.frontend_url.split(",") if o.strip()]
        return origins or ["http://127.0.0.1:5500"]


config = Settings()

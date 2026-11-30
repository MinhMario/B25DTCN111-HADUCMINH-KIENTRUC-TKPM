"""Kết nối SQLite (WAL + khóa đồng bộ an toàn đa luồng) qua SQLAlchemy 2.0."""
from __future__ import annotations

import threading
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.config import config

_sqlite_write_lock = threading.RLock()

VIEW_SUMMARY_SQL = """
CREATE VIEW IF NOT EXISTS v_event_attendance_summary AS
SELECT
    e.event_id,
    e.event_name,
    e.organizer_id,
    e.status AS event_status,
    COALESCE(SUM(CASE WHEN r.status IN ('Registered','Checked_in') THEN 1 ELSE 0 END), 0) AS total_registered,
    COALESCE(SUM(CASE WHEN r.status = 'Checked_in' THEN 1 ELSE 0 END), 0)                 AS total_checked_in,
    COALESCE(SUM(CASE WHEN r.status = 'Registered' THEN 1 ELSE 0 END), 0)                 AS total_not_checked_in,
    COALESCE(SUM(CASE WHEN r.status = 'Pending' THEN 1 ELSE 0 END), 0)                    AS total_pending,
    COALESCE(SUM(CASE WHEN r.status = 'Waitlisted' THEN 1 ELSE 0 END), 0)                 AS total_waitlisted,
    ROUND(
        100.0 * SUM(CASE WHEN r.status = 'Checked_in' THEN 1 ELSE 0 END)
        / NULLIF(SUM(CASE WHEN r.status IN ('Registered','Checked_in') THEN 1 ELSE 0 END), 0),
        2
    ) AS attendance_rate
FROM Events e
LEFT JOIN Registrations r ON r.event_id = e.event_id
GROUP BY e.event_id, e.event_name, e.organizer_id, e.status;
"""

VIEW_STAFF_SQL = """
CREATE VIEW IF NOT EXISTS v_staff_checkin_stats AS
SELECT
    r.event_id,
    c.staff_id,
    COUNT(*) AS total_checkins,
    COALESCE(SUM(CASE WHEN c.method = 'QR_scan' THEN 1 ELSE 0 END), 0) AS qr_checkins,
    COALESCE(SUM(CASE WHEN c.method = 'Manual' THEN 1 ELSE 0 END), 0)  AS manual_checkins,
    COALESCE(SUM(CASE WHEN c.is_late = 1 THEN 1 ELSE 0 END), 0)        AS late_checkins
FROM Checkin_Logs c
JOIN Registrations r ON r.registration_id = c.registration_id
GROUP BY r.event_id, c.staff_id;
"""


def build_engine(db_url) -> Engine:
    is_sqlite = str(db_url).startswith("sqlite")
    if is_sqlite:
        eng = create_engine(
            db_url,
            connect_args={"check_same_thread": False, "timeout": 30},
            poolclass=QueuePool,
            pool_size=25,
            max_overflow=30,
            future=True,
        )

        @event.listens_for(eng, "connect")
        def _on_sqlite_connect(dbapi_conn, _connection_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.execute("PRAGMA journal_mode = WAL")
            cur.execute("PRAGMA synchronous = NORMAL")
            cur.execute("PRAGMA busy_timeout = 30000")
            cur.close()

        return eng

    eng = create_engine(
        db_url,
        isolation_level="READ COMMITTED",
        pool_size=20,
        max_overflow=30,
        pool_pre_ping=True,
        pool_recycle=1800,
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _set_vn_timezone(dbapi_conn, _connection_record):
        with dbapi_conn.cursor() as cursor:
            cursor.execute("SET time_zone = '+07:00'")

    return eng


@contextmanager
def row_lock_guard(db: Session):
    """Đồng bộ hóa vùng tranh chấp chỗ / quét QR cho SQLite (tương đương SELECT ... FOR UPDATE)."""
    dialect_name = db.get_bind().dialect.name
    if dialect_name == "sqlite":
        with _sqlite_write_lock:
            db.commit()
            db.expire_all()
            yield
    else:
        yield


def ensure_views(target_engine: Engine) -> None:
    with target_engine.begin() as conn:
        conn.execute(text(VIEW_SUMMARY_SQL))
        conn.execute(text(VIEW_STAFF_SQL))


def init_database_schema(target_engine: Engine) -> None:
    from app.models import Base

    with _sqlite_write_lock:
        Base.metadata.create_all(bind=target_engine)
        ensure_views(target_engine)


engine = build_engine(config.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

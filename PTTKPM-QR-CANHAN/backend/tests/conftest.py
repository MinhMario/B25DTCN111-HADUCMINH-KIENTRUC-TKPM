"""Cấu hình Pytest chạy trên SQLite thật (file test_qr_event.db có WAL + BEGIN IMMEDIATE)."""
from __future__ import annotations

import os
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)

DEFAULT_TEST_SQLITE = (BASE_DIR / "test_qr_event.db").as_posix()
TEST_DB_URL = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{DEFAULT_TEST_SQLITE}"
if TEST_DB_URL == "sqlite:///test_qr_event.db":
    TEST_DB_URL = f"sqlite:///{DEFAULT_TEST_SQLITE}"

os.environ["DATABASE_URL"] = TEST_DB_URL

from app import db as app_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AttendeeProfile, Event, EventStatus, Role, User, UserStatus  # noqa: E402
from app.rate_limit import reset_rate_limiter  # noqa: E402
from app.security import create_access_token, hash_password  # noqa: E402
from app.services import notify  # noqa: E402
from app.services.common import ensure_default_settings  # noqa: E402
from app.time_utils import now_vn  # noqa: E402

test_engine = app_db.build_engine(TEST_DB_URL)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

app_db.engine = test_engine
app_db.SessionLocal = TestSessionLocal


def override_get_db() -> Generator[Session, None, None]:
    session = TestSessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


app.dependency_overrides[app_db.get_db] = override_get_db

ALL_TABLES = [
    "Checkin_Attempts",
    "Checkin_Logs",
    "Notifications",
    "Registrations",
    "Event_Staff",
    "Events",
    "Attendee_Profiles",
    "Password_Reset_Tokens",
    "Audit_Log",
    "System_Settings",
    "Users",
]


@pytest.fixture(scope="session", autouse=True)
def setup_test_schema():
    with test_engine.begin() as conn:
        conn.execute(text("DROP VIEW IF EXISTS v_staff_checkin_stats"))
        conn.execute(text("DROP VIEW IF EXISTS v_event_attendance_summary"))
        conn.execute(text("PRAGMA foreign_keys = OFF"))
        for tbl in ALL_TABLES:
            conn.execute(text(f'DROP TABLE IF EXISTS "{tbl}"'))
        conn.execute(text("PRAGMA foreign_keys = ON"))

    app_db.init_database_schema(test_engine)
    yield


@pytest.fixture(autouse=True)
def clean_db():
    reset_rate_limiter()
    notify.clear_secret_bodies()
    with test_engine.begin() as conn:
        for tbl in ALL_TABLES:
            conn.execute(text(f'DELETE FROM "{tbl}"'))

    with TestSessionLocal() as db:
        ensure_default_settings(db)
    yield


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    with TestSessionLocal() as db:
        yield db


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def make_user(
    db: Session,
    *,
    email: str,
    role: str = Role.ATTENDEE.value,
    full_name: str = "Test User",
    password: str = "Pass123456",
    is_verified: bool = True,
    status: str = UserStatus.ACTIVE.value,
    must_change_password: bool = False,
    phone: str | None = "0912345678",
    student_code: str | None = None,
    organization: str | None = None,
) -> User:
    now = now_vn()
    u = User(
        full_name=full_name,
        email=email.lower(),
        password_hash=hash_password(password),
        phone=phone,
        role=role,
        status=status,
        is_verified=is_verified,
        must_change_password=must_change_password,
        created_at=now,
        updated_at=now,
    )
    db.add(u)
    db.flush()
    if role == Role.ATTENDEE.value and (student_code or organization):
        db.add(
            AttendeeProfile(
                user_id=u.user_id,
                student_code=student_code,
                organization=organization,
            )
        )
    db.commit()
    db.refresh(u)
    return u


def auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(user.user_id)
    return {"Authorization": f"Bearer {token}"}


def make_event(
    db: Session,
    organizer: User,
    *,
    name: str = "Hội thảo AI 2026",
    location: str = "Hội trường A",
    start_offset_hours: float = 48.0,
    end_offset_hours: float = 52.0,
    deadline_offset_hours: float | None = 24.0,
    max_attendees: int | None = 50,
    require_approval: bool = False,
    status: str = EventStatus.UPCOMING.value,
) -> Event:
    now = now_vn()
    ev = Event(
        event_name=name,
        description="Mô tả sự kiện",
        location=location,
        organizer_id=organizer.user_id,
        start_time=now + timedelta(hours=start_offset_hours),
        end_time=now + timedelta(hours=end_offset_hours),
        registration_deadline=(
            now + timedelta(hours=deadline_offset_hours) if deadline_offset_hours is not None else None
        ),
        max_attendees=max_attendees,
        require_approval=require_approval,
        status=status,
        created_at=now,
        updated_at=now,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev

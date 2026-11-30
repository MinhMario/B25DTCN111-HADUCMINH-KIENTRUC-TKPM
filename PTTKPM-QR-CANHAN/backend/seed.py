"""Script khởi tạo CSDL SQLite + dữ liệu mẫu để chạy thử trên Swagger UI / Frontend.

Chạy độc lập:  python seed.py
Hoặc tự động được gọi lần đầu khi khởi động server nếu bảng Users đang trống.
"""
from __future__ import annotations

import os
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import SessionLocal, engine, init_database_schema
from app.models import (
    AttendeeProfile,
    Event,
    EventStaff,
    EventStatus,
    RegSource,
    RegStatus,
    Registration,
    Role,
    User,
    UserStatus,
)
from app.security import hash_password
from app.services.common import ensure_default_settings
from app.time_utils import now_vn


def seed_db(db: Session) -> dict[str, str]:
    default_pw = os.getenv("SEED_DEFAULT_PASSWORD", "QrEvent@2026")
    pw_hash = hash_password(default_pw)
    now = now_vn()

    ensure_default_settings(db)

    def upsert_user(email: str, full_name: str, role: str, phone: str) -> User:
        u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if u is None:
            u = User(
                full_name=full_name,
                email=email,
                password_hash=pw_hash,
                phone=phone,
                role=role,
                status=UserStatus.ACTIVE.value,
                is_verified=True,
                must_change_password=False,
                created_at=now,
                updated_at=now,
            )
            db.add(u)
            db.flush()
        return u

    admin = upsert_user("admin@qrevent.vn", "Quản Trị Hệ Thống", Role.ADMIN.value, "0901000001")
    organizer = upsert_user("organizer@qrevent.vn", "Hà Đức Minh (Organizer)", Role.ORGANIZER.value, "0901000002")
    staff = upsert_user("staff@qrevent.vn", "Nhân Viên Trực Cổng A", Role.STAFF.value, "0901000003")
    attendee = upsert_user("attendee@qrevent.vn", "Nguyễn Văn Tham Dự", Role.ATTENDEE.value, "0901000004")

    if attendee.profile is None:
        db.add(
            AttendeeProfile(
                user_id=attendee.user_id,
                student_code="B25DTCN111",
                organization="Học viện Công nghệ Bưu chính Viễn thông (PTIT)",
            )
        )

    ev = db.execute(
        select(Event).where(Event.event_name == "Hội thảo AI & Chuyển đổi số 2026")
    ).scalar_one_or_none()
    if ev is None:
        ev = Event(
            event_name="Hội thảo AI & Chuyển đổi số 2026",
            description="Sự kiện mẫu phục vụ kiểm thử hệ thống điểm danh QR.",
            location="Hội trường A2, PTIT",
            organizer_id=organizer.user_id,
            start_time=now + timedelta(days=3),
            end_time=now + timedelta(days=3, hours=3),
            registration_deadline=now + timedelta(days=2),
            max_attendees=100,
            require_approval=False,
            status=EventStatus.UPCOMING.value,
            created_at=now,
            updated_at=now,
        )
        db.add(ev)
        db.flush()

        db.add(EventStaff(event_id=ev.event_id, staff_id=staff.user_id, assigned_at=now))
        db.add(
            Registration(
                event_id=ev.event_id,
                attendee_id=attendee.user_id,
                status=RegStatus.REGISTERED.value,
                source=RegSource.ONLINE.value,
                qr_version=0,
                qr_active=True,
                registration_time=now,
                updated_at=now,
            )
        )

    db.commit()
    return {
        "admin": admin.email,
        "organizer": organizer.email,
        "staff": staff.email,
        "attendee": attendee.email,
    }


def seed_if_empty(db: Session) -> bool:
    ensure_default_settings(db)
    user_count = int(db.execute(select(func.count()).select_from(User)).scalar_one())
    if user_count == 0:
        seed_db(db)
        return True
    return False


def seed() -> None:
    init_database_schema(engine)
    with SessionLocal() as db:
        accounts = seed_db(db)
        print("Seed SQLite thành công:")
        for role_key, email in accounts.items():
            print(f"  {role_key.capitalize():10}: {email}")


if __name__ == "__main__":
    seed()

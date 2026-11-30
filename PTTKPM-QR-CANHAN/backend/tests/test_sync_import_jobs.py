"""Kiểm thử Bước 6 & Bước 7: Đồng bộ Offline, Import Excel/CSV, Walk-in, Job nền & SMTP Retry."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import config
from app.models import (
    AuditLog,
    CheckinAttempt,
    CheckinLog,
    Event,
    EventStaff,
    EventStatus,
    NotiStatus,
    NotiType,
    Notification,
    PasswordResetToken,
    RegStatus,
    Registration,
    Role,
)
from app.qr_token import make_qr_token
from app.services import jobs, notify
from app.services.common import record_audit
from app.time_utils import now_vn
from tests.conftest import auth_headers, make_event, make_user


def test_offline_sync_idempotent_and_time_validation(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    staff = make_user(db_session, email="staff@x.com", role=Role.STAFF.value)
    att = make_user(db_session, email="att@x.com", role=Role.ATTENDEE.value)

    now = now_vn()
    ev = make_event(
        db_session,
        org,
        start_offset_hours=-2.0,
        end_offset_hours=-0.5,
        deadline_offset_hours=-3.0,
        status=EventStatus.COMPLETED.value,
    )
    db_session.add(EventStaff(event_id=ev.event_id, staff_id=staff.user_id, assigned_at=now))
    reg = Registration(
        event_id=ev.event_id,
        attendee_id=att.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now - timedelta(hours=4),
        updated_at=now - timedelta(hours=4),
    )
    db_session.add(reg)
    db_session.commit()

    qr_tok = make_qr_token(config.qr_secret_key, reg.registration_id, 0)

    # scanned_at ở tương lai -> 400 INVALID_SCAN_TIME
    future_scan = (now + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
    r_future = client.post(
        "/api/v1/checkin/sync",
        headers=auth_headers(staff),
        json={
            "scans": [
                {
                    "event_id": ev.event_id,
                    "qr_token": qr_tok,
                    "gate": "Cổng A",
                    "scanned_at": future_scan,
                    "client_scan_id": str(uuid.uuid4()),
                }
            ]
        },
    )
    assert r_future.status_code == 400
    assert r_future.json()["code"] == "INVALID_SCAN_TIME"

    # Đồng bộ hợp lệ trong cửa sổ 12 giờ sau khi sự kiện kết thúc
    valid_scan_dt = (now - timedelta(hours=1, minutes=30)).strftime("%Y-%m-%dT%H:%M:%S")
    cid1 = str(uuid.uuid4())
    cid2 = str(uuid.uuid4())
    payload = {
        "scans": [
            {
                "event_id": ev.event_id,
                "qr_token": qr_tok,
                "gate": "Cổng A",
                "scanned_at": valid_scan_dt,
                "client_scan_id": cid1,
            },
            {
                "event_id": ev.event_id,
                "qr_token": "QR1.9999." + "0" * 32,
                "gate": "Cổng A",
                "scanned_at": valid_scan_dt,
                "client_scan_id": cid2,
            },
        ]
    }
    r_sync = client.post("/api/v1/checkin/sync", headers=auth_headers(staff), json=payload)
    assert r_sync.status_code == 200
    results = r_sync.json()["results"]
    assert results[0]["code"] == "Success"
    assert results[1]["code"] == "Invalid_Token"

    # Gửi lại cùng batch client_scan_id -> không ghi lần 2, kết quả giữ nguyên
    r_sync_retry = client.post("/api/v1/checkin/sync", headers=auth_headers(staff), json=payload)
    assert r_sync_retry.status_code == 200
    assert r_sync_retry.json()["results"][0]["code"] == "Success"
    log_cnt = db_session.execute(select(func.count()).select_from(CheckinLog)).scalar_one()
    assert log_cnt == 1


def test_import_csv_errors_and_event_full_and_walkin(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    existing_att = make_user(db_session, email="exist@x.com", role=Role.ATTENDEE.value)
    ev = make_event(db_session, org, max_attendees=3, require_approval=True, status=EventStatus.UPCOMING.value)

    # Đăng ký trước 1 người để chiếm 1/3 chỗ
    client.post(f"/api/v1/events/{ev.event_id}/registrations", headers=auth_headers(existing_att))

    # CSV gồm: 1 người đã có (skip), 1 dòng sai email, 2 người mới (chỉ 1 người vào được chỗ thứ 2, Walk-in sau sẽ lấy chỗ thứ 3 hoặc import lấy chỗ 2 & 3, dòng thứ 4 bị EVENT_FULL)
    csv_content = (
        "full_name,email,student_code\n"
        "Đã Đăng Ký,exist@x.com,B25001\n"
        "Email Lỗi,not-an-email,B25002\n"
        "Người Mới 1,new1@x.com,B25003\n"
        "Người Mới 2,new2@x.com,B25004\n"
        "Người Vượt Chỗ,overflow@x.com,B25005\n"
    ).encode("utf-8")

    r_imp = client.post(
        f"/api/v1/events/{ev.event_id}/registrations/import",
        headers=auth_headers(org),
        files={"file": ("import.csv", csv_content, "text/csv")},
    )
    assert r_imp.status_code == 200
    data = r_imp.json()
    assert data["created"] == 2
    assert data["skipped_existing"] == 1
    reasons = {err["row"]: err["reason"] for err in data["errors"]}
    assert reasons[3] == "Email không hợp lệ"
    assert reasons[6] == "EVENT_FULL"

    # Tăng sức chứa lên 4 để thử Walk-in
    client.put(f"/api/v1/events/{ev.event_id}", headers=auth_headers(org), json={"max_attendees": 4})
    r_walk = client.post(
        f"/api/v1/events/{ev.event_id}/registrations/walk-in",
        headers=auth_headers(org),
        json={"full_name": "Khách Vãng Lai", "email": "walkin@x.com"},
    )
    assert r_walk.status_code == 201
    assert r_walk.json()["source"] == "Walk_in"
    assert r_walk.json()["status"] == "Registered"


def test_background_jobs_transitions_reminders_cleanup_and_smtp_retry(db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    staff = make_user(db_session, email="staff@x.com", role=Role.STAFF.value)
    att = make_user(db_session, email="att@x.com", role=Role.ATTENDEE.value)

    base_now = now_vn()
    ev = make_event(
        db_session,
        org,
        start_offset_hours=12.0,
        end_offset_hours=15.0,
        deadline_offset_hours=10.0,
        status=EventStatus.UPCOMING.value,
    )
    reg = Registration(
        event_id=ev.event_id,
        attendee_id=att.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=base_now,
        updated_at=base_now,
    )
    db_session.add(reg)
    db_session.commit()

    # 1. Job nhắc lịch (còn 12h <= 24h -> xếp hàng đúng 1 email Event_Reminder, chạy lại không trùng)
    assert jobs.job_send_event_reminders(db_session, base_now) == 1
    assert jobs.job_send_event_reminders(db_session, base_now) == 0

    # 2. Job chuyển trạng thái sự kiện: Upcoming -> Ongoing -> Completed
    jobs.job_transition_event_statuses(db_session, base_now + timedelta(hours=13))
    db_session.expire_all()
    assert db_session.get(Event, ev.event_id).status == EventStatus.ONGOING.value

    jobs.job_transition_event_statuses(db_session, base_now + timedelta(hours=16))
    db_session.expire_all()
    assert db_session.get(Event, ev.event_id).status == EventStatus.COMPLETED.value

    # 3. Job gửi email: giả lập lỗi SMTP -> tăng retry_count tới 3 lần, sau đó thành công khi hết lỗi
    noti = notify.queue_email(
        db_session,
        recipient_email=att.email,
        registration_id=reg.registration_id,
        noti_type=NotiType.QR_CONFIRMATION,
        title="Vé QR test retry",
        content="Nội dung email vé QR",
    )
    db_session.commit()

    def failing_sender(**_kwargs):
        raise ConnectionError("SMTP down")

    res_fail_1 = jobs.job_process_email_queue(db_session, base_now, send_fn=failing_sender)
    assert res_fail_1["failed"] >= 1
    db_session.expire_all()
    refreshed_noti = db_session.get(Notification, noti.notification_id)
    assert refreshed_noti.status == NotiStatus.FAILED.value
    assert refreshed_noti.retry_count == 1

    captured = []

    def ok_sender(**kwargs):
        captured.append(kwargs)

    res_ok = jobs.job_process_email_queue(db_session, base_now, send_fn=ok_sender)
    assert res_ok["sent"] >= 1
    db_session.expire_all()
    assert db_session.get(Notification, noti.notification_id).status == NotiStatus.SENT.value
    # Đảm bảo QR_Confirmation tự động đính kèm file PNG
    qr_mail = next(m for m in captured if m["subject"] == "Vé QR test retry")
    assert qr_mail["png_attachment"] is not None
    assert qr_mail["png_attachment"][1].startswith(b"\x89PNG")

    # 4. Job dọn token hết hạn & log cũ quá MAX_LOG_RETENTION_DAYS (365 ngày)
    db_session.add(
        PasswordResetToken(
            user_id=att.user_id,
            reset_token="a" * 64,
            expires_at=base_now - timedelta(minutes=5),
            created_at=base_now - timedelta(minutes=35),
        )
    )
    old_dt = base_now - timedelta(days=400)
    db_session.add(
        CheckinAttempt(
            event_id=ev.event_id,
            staff_id=staff.user_id,
            registration_id=None,
            method="QR_scan",
            result="Invalid_Token",
            scanned_at=old_dt,
            created_at=old_dt,
        )
    )
    audit = record_audit(db_session, user_id=org.user_id, action="OLD_TEST", target_table="Events")
    audit.created_at = old_dt
    db_session.commit()

    tok_clean = jobs.job_cleanup_expired_tokens(db_session, base_now)
    assert tok_clean["deleted_reset_tokens"] == 1

    log_clean = jobs.job_cleanup_old_logs(db_session, base_now)
    assert log_clean["deleted_attempts"] == 1
    assert log_clean["deleted_audits"] == 1

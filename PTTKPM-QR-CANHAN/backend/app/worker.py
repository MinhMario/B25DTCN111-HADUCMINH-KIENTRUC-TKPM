"""Tiến trình worker nền độc lập (chạy bằng: python -m app.worker).

Không gắn vào tiến trình web để tránh chạy trùng khi mở rộng nhiều worker uvicorn.
"""
from __future__ import annotations

import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from app.db import SessionLocal
from app.services import jobs
from app.time_utils import VN_TZ, now_vn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("qr_event.worker")


def _run_with_session(fn_name: str, job_fn) -> None:
    db = SessionLocal()
    try:
        res = job_fn(db, now_vn())
        logger.info("Job %s completed: %s", fn_name, res)
    except Exception as exc:
        db.rollback()
        logger.error("Job %s failed: %s", fn_name, type(exc).__name__)
    finally:
        db.close()


def main() -> None:
    scheduler = BlockingScheduler(timezone=VN_TZ)

    scheduler.add_job(
        lambda: _run_with_session("transition_events", jobs.job_transition_event_statuses),
        "interval",
        minutes=1,
        id="transition_events",
    )
    scheduler.add_job(
        lambda: _run_with_session("process_emails", jobs.job_process_email_queue),
        "interval",
        seconds=30,
        id="process_emails",
    )
    scheduler.add_job(
        lambda: _run_with_session("event_reminders", jobs.job_send_event_reminders),
        "interval",
        hours=1,
        id="event_reminders",
    )
    scheduler.add_job(
        lambda: _run_with_session("cleanup_tokens", jobs.job_cleanup_expired_tokens),
        "cron",
        hour=2,
        minute=0,
        id="cleanup_tokens",
    )
    scheduler.add_job(
        lambda: _run_with_session("cleanup_logs", jobs.job_cleanup_old_logs),
        "cron",
        hour=3,
        minute=0,
        id="cleanup_logs",
    )

    logger.info("Starting QR Event background worker...")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Worker stopped.")


if __name__ == "__main__":
    main()

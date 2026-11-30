"""Hàm thời gian chuẩn giờ Việt Nam (UTC+7, naive datetime)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))


def now_vn() -> datetime:
    """Trả về thời điểm hiện tại theo giờ Việt Nam (naive datetime, bỏ microsecond)."""
    return datetime.now(VN_TZ).replace(tzinfo=None, microsecond=0)


def normalize_vn_dt(value: datetime | None) -> datetime | None:
    """Chuẩn hóa datetime đầu vào thành naive datetime giờ Việt Nam (không microsecond)."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(VN_TZ).replace(tzinfo=None)
    return value.replace(microsecond=0)

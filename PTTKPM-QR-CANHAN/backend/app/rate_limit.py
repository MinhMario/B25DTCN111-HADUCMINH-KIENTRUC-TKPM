"""Giới hạn tần suất (slowapi) theo bảng ở mục 0 của API_QR_Event.md."""
from __future__ import annotations

import json

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import config


def _extract_json_email(request: Request) -> str:
    raw = getattr(request, "_body", None)
    if not raw:
        return "unknown"
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("email"), str):
            return data["email"].strip().lower() or "unknown"
    except Exception:
        pass
    return "unknown"


def key_ip(request: Request) -> str:
    return f"ip:{get_remote_address(request)}"


def key_ip_and_email(request: Request) -> str:
    return f"ip_email:{get_remote_address(request)}:{_extract_json_email(request)}"


def key_email(request: Request) -> str:
    return f"email:{request.url.path}:{_extract_json_email(request)}"


def key_staff_user(request: Request) -> str:
    uid = getattr(request.state, "user_id", None)
    if uid is not None:
        return f"staff:{uid}"
    return f"staff_ip:{get_remote_address(request)}"


limiter = Limiter(key_func=key_ip, enabled=config.rate_limit_enabled)


def reset_rate_limiter() -> None:
    """Xóa bộ đếm trong bộ nhớ (phục vụ kiểm thử tự động)."""
    limiter.reset()

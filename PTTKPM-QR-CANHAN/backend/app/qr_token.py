"""Sinh và kiểm tra vé QR ký HMAC-SHA256 (không lưu token vào DB).

Định dạng: QR1.<registration_id>.<signature_32_hex>
Trong đó signature = HMAC-SHA256(secret_key, "<registration_id>:<qr_version>")[:32].
"""
from __future__ import annotations

import hashlib
import hmac

TOKEN_PREFIX = "QR1"
SIG_LENGTH = 32


def _sign(secret_key: str, registration_id: int, qr_version: int) -> str:
    msg = f"{registration_id}:{qr_version}".encode("utf-8")
    digest = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return digest[:SIG_LENGTH]


def make_qr_token(secret_key: str, registration_id: int, qr_version: int) -> str:
    """Tạo token QR động từ registration_id và qr_version."""
    sig = _sign(secret_key, registration_id, qr_version)
    return f"{TOKEN_PREFIX}.{registration_id}.{sig}"


def parse_qr_registration_id(token: str) -> int | None:
    """Tách registration_id từ chuỗi token QR; trả None nếu sai định dạng."""
    if not token or not isinstance(token, str):
        return None
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        return None
    reg_part, sig_part = parts[1], parts[2]
    if not reg_part.isdigit() or len(sig_part) != SIG_LENGTH:
        return None
    reg_id = int(reg_part)
    return reg_id if reg_id > 0 else None


def verify_qr_token(secret_key: str, token: str, expected_registration_id: int, qr_version: int) -> bool:
    """Kiểm tra token QR có khớp với registration_id và qr_version hiện tại không."""
    if not token or not isinstance(token, str):
        return False
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        return False
    reg_part, sig_part = parts[1], parts[2]
    if not reg_part.isdigit() or int(reg_part) != expected_registration_id:
        return False
    if len(sig_part) != SIG_LENGTH:
        return False
    expected_sig = _sign(secret_key, expected_registration_id, qr_version)
    return hmac.compare_digest(sig_part, expected_sig)

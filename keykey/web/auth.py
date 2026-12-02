"""Telegram Mini App initData check: HMAC-SHA256 signed with the bot token, and only the owner gets in.

https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE = 24 * 3600  # an initData older than this is refused


class AuthError(Exception):
    """initData is missing, forged, expired or not the owner's."""


def sign(fields: dict[str, str], bot_token: str) -> str:
    """The hash Telegram puts into initData for these fields."""
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()


def check_init_data(init_data: str, bot_token: str, owner_id: int, *, max_age: int = MAX_AGE,
                    now: float | None = None) -> dict:
    """The Telegram user from a valid owner's initData; AuthError otherwise."""
    if not init_data:
        raise AuthError("no initData")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise AuthError("malformed initData") from exc
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise AuthError("duplicate fields")
    received = fields.pop("hash", "")
    if not received or not hmac.compare_digest(sign(fields, bot_token), received):
        raise AuthError("bad signature")
    try:
        auth_date = int(fields.get("auth_date", "0"))
        user = json.loads(fields.get("user", "{}"))
    except ValueError as exc:
        raise AuthError("malformed fields") from exc
    if (now if now is not None else time.time()) - auth_date > max_age:
        raise AuthError("expired")
    if not isinstance(user, dict) or user.get("id") != owner_id:
        raise AuthError("not the owner")
    return user

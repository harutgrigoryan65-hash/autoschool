"""Проверка, что страницу открыл настоящий пользователь Telegram из нашего бота."""

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE = 24 * 60 * 60


def user_id_from(init_data: str, token: str, now: float | None = None) -> int | None:
    """Номер пользователя из подписанной Telegram строки initData или None, если ей нельзя верить."""
    if not token or not init_data:
        return None
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    received = fields.pop("hash", "")
    lines = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, lines.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), received.encode()):
        return None
    try:
        age = (time.time() if now is None else now) - int(fields["auth_date"])
        user = json.loads(fields["user"])["id"]
    except (KeyError, TypeError, ValueError):
        return None
    if age > MAX_AGE or type(user) is not int:
        return None
    return user

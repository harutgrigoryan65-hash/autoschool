import json
import queue
import random
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg

from config import DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER, GEMINI_API_KEY as _ENV_GEMINI_API_KEY, GEMINI_MODEL as _ENV_GEMINI_MODEL


DEFAULT_AI_QUOTA = 10
_SCHEMA_LOCK = threading.Lock()
_ENSURED_SCHEMA_KEYS: set[str] = set()
_QUESTION_COUNT_CACHE: dict[str, float | int] = {"value": 0, "expires_at": 0.0}


def _normalize_language_code(language_code: str | None) -> str:
    if not language_code:
        return "hy"

    code = language_code.lower()
    if code.startswith("ru"):
        return "ru"
    if code.startswith("en"):
        return "en"
    return "hy"


# Новое подключение на сервере занимает 50-200 мс, поэтому свободные ждут следующего запроса.
_IDLE_CONNECTIONS: "queue.LifoQueue[tuple[psycopg.Connection, float]]" = queue.LifoQueue(maxsize=4)
_CHECK_AFTER_SECONDS = 20.0


def _take_connection() -> psycopg.Connection:
    while True:
        try:
            conn, used_at = _IDLE_CONNECTIONS.get_nowait()
        except queue.Empty:
            return psycopg.connect(
                host=DB_HOST,
                port=DB_PORT,
                dbname=DB_NAME,
                user=DB_USER,
                password=DB_PASSWORD,
            )
        if time.monotonic() - used_at < _CHECK_AFTER_SECONDS:
            return conn
        try:  # за время простоя базу могли перезапустить
            conn.execute("SELECT 1")
            conn.rollback()
            return conn
        except psycopg.Error:
            conn.close()


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    conn = _take_connection()
    try:
        yield conn
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except psycopg.Error:
            conn.close()
        raise
    finally:
        if not conn.closed:
            try:
                _IDLE_CONNECTIONS.put_nowait((conn, time.monotonic()))
            except queue.Full:
                conn.close()


def _ensure_schema_once(key: str, statements: list[str]) -> None:
    if key in _ENSURED_SCHEMA_KEYS:
        return

    with _SCHEMA_LOCK:
        if key in _ENSURED_SCHEMA_KEYS:
            return

        with get_connection() as conn:
            with conn.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)
            conn.commit()

        _ENSURED_SCHEMA_KEYS.add(key)


def fetch_question_by_id(question_id: int) -> dict[str, Any] | None:
    query = """
        SELECT q.id, t.test_number, q.question, q.answers, q.correct, q.image
        FROM questions q
        JOIN tests t ON t.id = q.test_id
        WHERE q.id = %s
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (question_id,))
            row = cur.fetchone()

    if not row:
        return None

    answers = row[3]
    if isinstance(answers, str):
        answers = json.loads(answers)

    return {
        "id": row[0],
        "test": row[1],
        "question": row[2],
        "answers": answers,
        "correct": row[4],
        "image": row[5],
    }


def fetch_random_question() -> dict[str, Any] | None:
    now = time.monotonic()
    cached_total = int(_QUESTION_COUNT_CACHE["value"])
    if now >= float(_QUESTION_COUNT_CACHE["expires_at"]):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM questions")
                count_row = cur.fetchone()
        cached_total = int(count_row[0]) if count_row and count_row[0] else 0
        _QUESTION_COUNT_CACHE["value"] = cached_total
        _QUESTION_COUNT_CACHE["expires_at"] = now + 60.0

    if cached_total <= 0:
        return None

    offset = random.randint(0, cached_total - 1)
    query = """
        SELECT q.id, t.test_number, q.question, q.answers, q.correct, q.image
        FROM questions q
        JOIN tests t ON t.id = q.test_id
        ORDER BY q.id
        OFFSET %s
        LIMIT 1
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (offset,))
            row = cur.fetchone()

    if not row:
        return None

    answers = row[3]
    if isinstance(answers, str):
        answers = json.loads(answers)

    return {
        "id": row[0],
        "test": row[1],
        "question": row[2],
        "answers": answers,
        "correct": row[4],
        "image": row[5],
    }


def _ensure_content_settings_table() -> None:
    _ensure_schema_once(
        "content_settings",
        [
            """
            CREATE TABLE IF NOT EXISTS content_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        ],
    )


def _ensure_test_settings_table() -> None:
    _ensure_schema_once(
        "test_settings",
        [
            """
            CREATE TABLE IF NOT EXISTS test_settings (
                test_number INTEGER PRIMARY KEY,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        ],
    )


def fetch_test_numbers(include_inactive: bool = False) -> list[int]:
    _ensure_test_settings_table()

    if include_inactive:
        query = "SELECT test_number FROM tests ORDER BY test_number"
        params = ()
    else:
        query = """
            SELECT t.test_number
            FROM tests t
            LEFT JOIN test_settings ts ON ts.test_number = t.test_number
            WHERE COALESCE(ts.is_active, TRUE) = TRUE
            ORDER BY t.test_number
        """
        params = ()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

    return [int(row[0]) for row in rows]


def get_test_active_status(test_number: int) -> bool:
    _ensure_test_settings_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT is_active FROM test_settings WHERE test_number = %s", (test_number,))
            row = cur.fetchone()

    return bool(row[0]) if row else True


def set_test_active_status(test_number: int, is_active: bool) -> None:
    _ensure_test_settings_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO test_settings (test_number, is_active)
                VALUES (%s, %s)
                ON CONFLICT (test_number)
                DO UPDATE SET is_active = EXCLUDED.is_active, updated_at = NOW()
                """,
                (test_number, is_active),
            )
        conn.commit()


def get_greeting_settings() -> dict[str, Any]:
    _ensure_content_settings_table()

    default_text = (
        "Բարև 👋\n"
        "Սա վարորդական քննության թեստային բոտ է 🚗\n\n"
        "Ընտրեք՝ ինչպես ցանկանում եք անցնել թեստը👇"
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT key, value FROM content_settings WHERE key IN ('greeting_text', 'greeting_photo')")
            rows = cur.fetchall()

    data = {row[0]: row[1] for row in rows}
    has_custom_text = bool(data.get("greeting_text"))
    return {
        "text": data.get("greeting_text") or default_text,
        "photo": data.get("greeting_photo") or None,
        "has_custom_text": has_custom_text,
    }


def set_greeting_text(text: str) -> None:
    _ensure_content_settings_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('greeting_text', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (text,),
            )
        conn.commit()


def set_greeting_photo(photo_url: str | None) -> None:
    _ensure_content_settings_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('greeting_photo', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (photo_url,),
            )
        conn.commit()


def get_about_settings() -> dict[str, Any]:
    _ensure_content_settings_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT key, value FROM content_settings WHERE key IN ('about_text', 'about_photo')")
            rows = cur.fetchall()

    data = {row[0]: row[1] for row in rows}
    return {
        "text": data.get("about_text") or "",
        "photo": data.get("about_photo") or None,
        "has_custom_text": bool(data.get("about_text")),
    }


def set_about_text(text: str) -> None:
    _ensure_content_settings_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('about_text', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (text,),
            )
        conn.commit()


def set_about_photo(photo_url: str | None) -> None:
    _ensure_content_settings_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('about_photo', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (photo_url,),
            )
        conn.commit()


def get_developer_contact() -> dict[str, Any]:
    _ensure_content_settings_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key, value FROM content_settings WHERE key IN ('developer_user_id', 'developer_username')"
            )
            rows = cur.fetchall()

    data = {row[0]: row[1] for row in rows}
    user_id_raw = data.get("developer_user_id")
    user_id = int(user_id_raw) if user_id_raw and str(user_id_raw).isdigit() else None
    username = data.get("developer_username") or None

    return {
        "user_id": user_id,
        "username": username,
        "configured": bool(user_id or username),
    }


def set_developer_contact(user_id: int | None = None, username: str | None = None) -> None:
    _ensure_content_settings_table()

    clean_username = (username or "").strip()
    if clean_username.startswith("@"):
        clean_username = clean_username[1:]
    clean_username = clean_username or None

    user_id_value = str(user_id) if user_id is not None else None

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('developer_user_id', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (user_id_value,),
            )
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('developer_username', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (clean_username,),
            )
        conn.commit()


def fetch_questions_by_test_number(test_number: int) -> list[dict[str, Any]]:
    query = """
        SELECT q.id, t.test_number, q.question, q.answers, q.correct, q.image
        FROM questions q
        JOIN tests t ON t.id = q.test_id
        WHERE t.test_number = %s
        ORDER BY q.id
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (test_number,))
            rows = cur.fetchall()

    result: list[dict[str, Any]] = []
    for row in rows:
        answers = row[3]
        if isinstance(answers, str):
            answers = json.loads(answers)

        result.append(
            {
                "id": row[0],
                "test": row[1],
                "question": row[2],
                "answers": answers,
                "correct": row[4],
                "image": row[5],
            }
        )

    return result


def _ensure_settings_tables() -> None:
    _ensure_schema_once(
        "settings_tables",
        [
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id BIGINT PRIMARY KEY,
                ordered_mode BOOLEAN NOT NULL DEFAULT TRUE,
                exam_auto_next BOOLEAN NOT NULL DEFAULT TRUE,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """,
            """
            ALTER TABLE user_settings
            ADD COLUMN IF NOT EXISTS exam_auto_next BOOLEAN NOT NULL DEFAULT TRUE
            """,
            """
            ALTER TABLE user_settings
            ADD COLUMN IF NOT EXISTS language_code TEXT NOT NULL DEFAULT 'hy'
            """,
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                bool_value BOOLEAN NOT NULL,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """,
        ],
    )


def get_user_ordered_mode(user_id: int) -> bool:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT ordered_mode FROM user_settings WHERE user_id = %s", (user_id,))
            row = cur.fetchone()

    return bool(row[0]) if row else True


def get_user_language(user_id: int, telegram_language_code: str | None = None) -> str:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT language_code FROM user_settings WHERE user_id = %s", (user_id,))
            row = cur.fetchone()

    if row and row[0]:
        return _normalize_language_code(str(row[0]))

    inferred = _normalize_language_code(telegram_language_code)
    set_user_language(user_id, inferred)
    return inferred


def set_user_language(user_id: int, language_code: str) -> None:
    _ensure_settings_tables()
    normalized = _normalize_language_code(language_code)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_settings (user_id, ordered_mode, exam_auto_next, language_code)
                VALUES (%s, TRUE, TRUE, %s)
                ON CONFLICT (user_id)
                DO UPDATE SET language_code = EXCLUDED.language_code, updated_at = NOW()
                """,
                (user_id, normalized),
            )
        conn.commit()


def set_user_ordered_mode(user_id: int, enabled: bool) -> None:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_settings (user_id, ordered_mode)
                VALUES (%s, %s)
                ON CONFLICT (user_id)
                DO UPDATE SET ordered_mode = EXCLUDED.ordered_mode, updated_at = NOW()
                """,
                (user_id, enabled),
            )
        conn.commit()


def get_user_exam_auto_next(user_id: int) -> bool:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT exam_auto_next FROM user_settings WHERE user_id = %s", (user_id,))
            row = cur.fetchone()

    return bool(row[0]) if row else True


def set_user_exam_auto_next(user_id: int, enabled: bool) -> None:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_settings (user_id, ordered_mode, exam_auto_next)
                VALUES (%s, TRUE, %s)
                ON CONFLICT (user_id)
                DO UPDATE SET exam_auto_next = EXCLUDED.exam_auto_next, updated_at = NOW()
                """,
                (user_id, enabled),
            )
        conn.commit()


def get_global_shuffle_enabled() -> bool:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT bool_value FROM app_settings WHERE key = 'global_shuffle'")
            row = cur.fetchone()

    return bool(row[0]) if row else False


def set_global_shuffle_enabled(enabled: bool) -> None:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (key, bool_value)
                VALUES ('global_shuffle', %s)
                ON CONFLICT (key)
                DO UPDATE SET bool_value = EXCLUDED.bool_value, updated_at = NOW()
                """,
                (enabled,),
            )
        conn.commit()


def should_shuffle_for_user(user_id: int) -> bool:
    if get_global_shuffle_enabled():
        return True
    return not get_user_ordered_mode(user_id)


def _ensure_ai_access_table() -> None:
    _ensure_schema_once(
        "ai_user_access",
        [
            """
            CREATE TABLE IF NOT EXISTS ai_user_access (
                user_id BIGINT PRIMARY KEY,
                is_allowed BOOLEAN NOT NULL DEFAULT FALSE,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        ],
    )


def _ensure_ai_quota_table() -> None:
    _ensure_schema_once(
        "ai_user_quota",
        [
            """
            CREATE TABLE IF NOT EXISTS ai_user_quota (
                user_id BIGINT PRIMARY KEY,
                remaining INTEGER NOT NULL DEFAULT 10,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        ],
    )


def get_default_ai_quota() -> int:
    _ensure_content_settings_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM content_settings WHERE key = 'default_ai_quota'")
            row = cur.fetchone()

    if not row or row[0] is None:
        return DEFAULT_AI_QUOTA

    try:
        return max(0, min(999, int(row[0])))
    except (TypeError, ValueError):
        return DEFAULT_AI_QUOTA


def set_default_ai_quota(amount: int) -> int:
    _ensure_content_settings_table()
    safe_amount = max(0, min(999, int(amount)))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('default_ai_quota', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (str(safe_amount),),
            )
        conn.commit()

    return safe_amount


def get_duel_win_reward_quota() -> int:
    _ensure_content_settings_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM content_settings WHERE key = 'duel_win_reward_quota'")
            row = cur.fetchone()

    if not row or row[0] is None:
        return 0

    try:
        return max(0, min(999, int(row[0])))
    except (TypeError, ValueError):
        return 0


def set_duel_win_reward_quota(amount: int) -> int:
    _ensure_content_settings_table()
    safe_amount = max(0, min(999, int(amount)))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('duel_win_reward_quota', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (str(safe_amount),),
            )
        conn.commit()

    return safe_amount


def grant_duel_winner_ai_reward(user_id: int) -> tuple[int, int]:
    """Add configured AI generation reward to duel winner.

    Returns: (reward_amount, new_remaining_quota)
    """
    reward = get_duel_win_reward_quota()
    if reward <= 0:
        return 0, get_user_ai_quota(user_id)

    new_value = change_user_ai_quota(user_id, reward)
    return reward, new_value


def reset_all_user_ai_quota_to_default() -> int:
    _ensure_ai_quota_table()
    _ensure_user_presence_table()

    default_amount = get_default_ai_quota()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_user_quota (user_id, remaining)
                SELECT user_id, %s
                FROM user_presence
                ON CONFLICT (user_id)
                DO UPDATE SET remaining = EXCLUDED.remaining, updated_at = NOW()
                """,
                (default_amount,),
            )
            cur.execute(
                """
                UPDATE ai_user_quota
                SET remaining = %s, updated_at = NOW()
                """,
                (default_amount,),
            )
        conn.commit()

    return default_amount


def _ensure_ai_advice_history_table() -> None:
    _ensure_schema_once(
        "ai_advice_history",
        [
            """
            CREATE TABLE IF NOT EXISTS ai_advice_history (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                question_id BIGINT NOT NULL,
                advice TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_ai_advice_history_user_question_created
            ON ai_advice_history (user_id, question_id, created_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_ai_advice_history_user_created
            ON ai_advice_history (user_id, created_at DESC)
            """,
        ],
    )


def get_cached_ai_advice(user_id: int, question_id: int) -> str | None:
    _ensure_ai_advice_history_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT advice
                FROM ai_advice_history
                WHERE user_id = %s AND question_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (user_id, question_id),
            )
            row = cur.fetchone()

    return row[0] if row else None


def save_ai_advice(user_id: int, question_id: int, advice: str, keep_last: int = 15) -> None:
    _ensure_ai_advice_history_table()

    safe_keep_last = max(1, min(200, keep_last))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_advice_history (user_id, question_id, advice)
                VALUES (%s, %s, %s)
                """,
                (user_id, question_id, advice),
            )

            # Храним только последние N генераций на пользователя.
            cur.execute(
                """
                DELETE FROM ai_advice_history
                WHERE user_id = %s
                  AND id NOT IN (
                      SELECT id
                      FROM ai_advice_history
                      WHERE user_id = %s
                      ORDER BY created_at DESC, id DESC
                      LIMIT %s
                  )
                """,
                (user_id, user_id, safe_keep_last),
            )

        conn.commit()


def _ensure_user_presence_table() -> None:
    _ensure_schema_once(
        "user_presence",
        [
            """
            CREATE TABLE IF NOT EXISTS user_presence (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                role TEXT NOT NULL DEFAULT 'user',
                current_state TEXT,
                last_action TEXT,
                last_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_user_presence_last_seen
            ON user_presence (last_seen_at DESC)
            """,
        ],
    )


def upsert_user_presence(
    user_id: int,
    username: str | None,
    full_name: str | None,
    role: str,
    current_state: str | None,
    last_action: str | None,
) -> None:
    _ensure_user_presence_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_presence (
                    user_id,
                    username,
                    full_name,
                    role,
                    current_state,
                    last_action,
                    last_seen_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (user_id)
                DO UPDATE SET
                    username = EXCLUDED.username,
                    full_name = EXCLUDED.full_name,
                    role = EXCLUDED.role,
                    current_state = EXCLUDED.current_state,
                    last_action = EXCLUDED.last_action,
                    last_seen_at = NOW(),
                    updated_at = NOW()
                """,
                (
                    user_id,
                    username,
                    full_name,
                    role,
                    current_state,
                    last_action,
                ),
            )
        conn.commit()


def list_user_presence(page: int = 0, page_size: int = 8) -> dict[str, Any]:
    _ensure_user_presence_table()

    safe_page = max(0, page)
    safe_size = max(1, min(30, page_size))
    offset = safe_page * safe_size

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM user_presence")
            total = int(cur.fetchone()[0])

            cur.execute(
                """
                SELECT user_id, username, full_name, role, current_state, last_action, last_seen_at
                FROM user_presence
                ORDER BY last_seen_at DESC
                LIMIT %s OFFSET %s
                """,
                (safe_size, offset),
            )
            rows = cur.fetchall()

    items = [
        {
            "user_id": int(row[0]),
            "username": row[1] or "",
            "full_name": row[2] or "",
            "role": row[3] or "user",
            "current_state": row[4] or "-",
            "last_action": row[5] or "-",
            "last_seen_at": row[6],
        }
        for row in rows
    ]

    total_pages = (total + safe_size - 1) // safe_size if total else 1
    return {
        "items": items,
        "page": safe_page,
        "page_size": safe_size,
        "total": total,
        "total_pages": total_pages,
    }


def list_all_known_user_ids() -> list[int]:
    _ensure_settings_tables()
    _ensure_user_presence_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id FROM user_settings
                UNION
                SELECT user_id FROM user_presence
                ORDER BY user_id
                """
            )
            rows = cur.fetchall()

    return [int(row[0]) for row in rows]


def get_user_presence_details(user_id: int) -> dict[str, Any] | None:
    _ensure_user_presence_table()
    _ensure_settings_tables()
    _ensure_ai_access_table()
    _ensure_ai_quota_table()
    _ensure_exam_attempts_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, username, full_name, role, current_state, last_action, last_seen_at
                FROM user_presence
                WHERE user_id = %s
                """,
                (user_id,),
            )
            profile = cur.fetchone()
            if not profile:
                return None

            cur.execute(
                "SELECT ordered_mode, exam_auto_next FROM user_settings WHERE user_id = %s",
                (user_id,),
            )
            settings_row = cur.fetchone()

            cur.execute("SELECT is_allowed FROM ai_user_access WHERE user_id = %s", (user_id,))
            ai_row = cur.fetchone()

            cur.execute("SELECT remaining FROM ai_user_quota WHERE user_id = %s", (user_id,))
            quota_row = cur.fetchone()

            cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(CASE WHEN passed THEN 1 ELSE 0 END), 0) FROM exam_attempts WHERE user_id = %s",
                (user_id,),
            )
            exam_row = cur.fetchone()

    return {
        "user_id": int(profile[0]),
        "username": profile[1] or "",
        "full_name": profile[2] or "",
        "role": profile[3] or "user",
        "current_state": profile[4] or "-",
        "last_action": profile[5] or "-",
        "last_seen_at": profile[6],
        "ordered_mode": bool(settings_row[0]) if settings_row else True,
        "exam_auto_next": bool(settings_row[1]) if settings_row else True,
        "ai_access": bool(ai_row[0]) if ai_row else False,
        "ai_quota": int(quota_row[0]) if quota_row else get_default_ai_quota(),
        "attempts_count": int(exam_row[0]) if exam_row else 0,
        "passed_count": int(exam_row[1]) if exam_row else 0,
    }


def get_gemini_settings() -> dict[str, Any]:
    _ensure_content_settings_table()
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key, value FROM content_settings WHERE key IN ('gemini_api_key', 'gemini_model')"
            )
            content_rows = cur.fetchall()

            cur.execute("SELECT bool_value FROM app_settings WHERE key = 'gemini_enabled'")
            enabled_row = cur.fetchone()

            cur.execute("SELECT bool_value FROM app_settings WHERE key = 'gemini_per_user_mode'")
            per_user_row = cur.fetchone()

    content = {row[0]: row[1] for row in content_rows}

    return {
        "api_key": content.get("gemini_api_key") or _ENV_GEMINI_API_KEY,
        "model": content.get("gemini_model") or _ENV_GEMINI_MODEL,
        "enabled": bool(enabled_row[0]) if enabled_row else False,
        "per_user_mode": bool(per_user_row[0]) if per_user_row else False,
    }


def set_gemini_api_key(api_key: str) -> None:
    _ensure_content_settings_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('gemini_api_key', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (api_key,),
            )
        conn.commit()


def set_gemini_model(model: str) -> None:
    _ensure_content_settings_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO content_settings (key, value)
                VALUES ('gemini_model', %s)
                ON CONFLICT (key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (model,),
            )
        conn.commit()


def set_gemini_enabled(enabled: bool) -> None:
    _ensure_settings_tables()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (key, bool_value)
                VALUES ('gemini_enabled', %s)
                ON CONFLICT (key)
                DO UPDATE SET bool_value = EXCLUDED.bool_value, updated_at = NOW()
                """,
                (enabled,),
            )
        conn.commit()


def set_gemini_per_user_mode(enabled: bool) -> None:
    _ensure_settings_tables()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (key, bool_value)
                VALUES ('gemini_per_user_mode', %s)
                ON CONFLICT (key)
                DO UPDATE SET bool_value = EXCLUDED.bool_value, updated_at = NOW()
                """,
                (enabled,),
            )
        conn.commit()


def get_auto_ai_after_wrong_enabled() -> bool:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT bool_value FROM app_settings WHERE key = 'auto_ai_after_wrong'")
            row = cur.fetchone()

    return bool(row[0]) if row else False


def set_auto_ai_after_wrong_enabled(enabled: bool) -> None:
    _ensure_settings_tables()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (key, bool_value)
                VALUES ('auto_ai_after_wrong', %s)
                ON CONFLICT (key)
                DO UPDATE SET bool_value = EXCLUDED.bool_value, updated_at = NOW()
                """,
                (enabled,),
            )
        conn.commit()


def get_user_ai_access(user_id: int) -> bool:
    _ensure_ai_access_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT is_allowed FROM ai_user_access WHERE user_id = %s", (user_id,))
            row = cur.fetchone()
    return bool(row[0]) if row else False


def get_user_ai_quota(user_id: int) -> int:
    _ensure_ai_quota_table()
    default_amount = get_default_ai_quota()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT remaining FROM ai_user_quota WHERE user_id = %s", (user_id,))
            row = cur.fetchone()
            if row:
                return max(0, int(row[0]))

            cur.execute(
                """
                INSERT INTO ai_user_quota (user_id, remaining)
                VALUES (%s, %s)
                ON CONFLICT (user_id) DO NOTHING
                """,
                (user_id, default_amount),
            )
        conn.commit()
    return default_amount


def set_user_ai_quota(user_id: int, amount: int) -> int:
    _ensure_ai_quota_table()
    safe_amount = max(0, min(999, int(amount)))
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_user_quota (user_id, remaining)
                VALUES (%s, %s)
                ON CONFLICT (user_id)
                DO UPDATE SET remaining = EXCLUDED.remaining, updated_at = NOW()
                """,
                (user_id, safe_amount),
            )
        conn.commit()
    return safe_amount


def change_user_ai_quota(user_id: int, delta: int) -> int:
    _ensure_ai_quota_table()
    current = get_user_ai_quota(user_id)
    return set_user_ai_quota(user_id, current + int(delta))


def consume_user_ai_quota(user_id: int, amount: int = 1) -> int | None:
    _ensure_ai_quota_table()
    safe_amount = max(1, int(amount))
    default_amount = get_default_ai_quota()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_user_quota (user_id, remaining)
                VALUES (%s, %s)
                ON CONFLICT (user_id) DO NOTHING
                """,
                (user_id, default_amount),
            )
            cur.execute(
                """
                UPDATE ai_user_quota
                SET remaining = remaining - %s, updated_at = NOW()
                WHERE user_id = %s AND remaining >= %s
                RETURNING remaining
                """,
                (safe_amount, user_id, safe_amount),
            )
            row = cur.fetchone()
        conn.commit()

    if not row:
        return None
    return max(0, int(row[0]))


def set_user_ai_access(user_id: int, is_allowed: bool) -> None:
    _ensure_ai_access_table()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_user_access (user_id, is_allowed)
                VALUES (%s, %s)
                ON CONFLICT (user_id)
                DO UPDATE SET is_allowed = EXCLUDED.is_allowed, updated_at = NOW()
                """,
                (user_id, is_allowed),
            )
        conn.commit()


def _ensure_exam_attempts_table() -> None:
    _ensure_schema_once(
        "exam_attempts",
        [
            """
            CREATE TABLE IF NOT EXISTS exam_attempts (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                test_number INTEGER NOT NULL,
                score INTEGER NOT NULL,
                total INTEGER NOT NULL,
                passed BOOLEAN NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_exam_attempts_user_test_created
            ON exam_attempts (user_id, test_number, created_at DESC)
            """,
        ],
    )


def record_exam_attempt(user_id: int, test_number: int, score: int, total: int, passed: bool) -> None:
    _ensure_exam_attempts_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO exam_attempts (user_id, test_number, score, total, passed)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (user_id, test_number, score, total, passed),
            )
        conn.commit()


def _ensure_active_exams_table() -> None:
    _ensure_schema_once(
        "active_exams",
        [
            """
            CREATE TABLE IF NOT EXISTS active_exams (
                user_id BIGINT PRIMARY KEY,
                test_number INTEGER NOT NULL,
                question_ids JSONB NOT NULL,
                answers JSONB NOT NULL DEFAULT '[]'::jsonb,
                started DOUBLE PRECISION NOT NULL
            )
            """
        ],
    )


def start_active_exam(user_id: int, test_number: int, question_ids: list[int], started: float) -> None:
    """Начатый тест один на пользователя и общий для чата и сайта. Новый заменяет прежний."""
    _ensure_active_exams_table()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO active_exams (user_id, test_number, question_ids, started)
            VALUES (%s, %s, %s::jsonb, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                test_number = EXCLUDED.test_number, question_ids = EXCLUDED.question_ids,
                answers = '[]'::jsonb, started = EXCLUDED.started
            """,
            (user_id, test_number, json.dumps(question_ids), started),
        )


def get_active_exam(user_id: int) -> dict[str, Any] | None:
    _ensure_active_exams_table()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT test_number, question_ids, answers, started FROM active_exams WHERE user_id = %s", (user_id,)
        ).fetchone()
    return dict(zip(("test", "question_ids", "answers", "started"), row)) if row else None


def add_active_exam_answer(user_id: int, started: float, index: int, choice: int) -> bool:
    """False: на этот вопрос уже ответили в другом окне или идёт уже другой тест."""
    _ensure_active_exams_table()
    with get_connection() as conn:
        changed = conn.execute(
            """
            UPDATE active_exams SET answers = answers || to_jsonb(%s::int)
            WHERE user_id = %s AND started = %s AND jsonb_array_length(answers) = %s
            """,
            (choice, user_id, started, index),
        ).rowcount
    return changed == 1


def close_active_exam(user_id: int, started: float) -> bool:
    """True получает только тот, кто закрыл тест первым: он и записывает результат."""
    _ensure_active_exams_table()
    with get_connection() as conn:
        closed = conn.execute(
            "DELETE FROM active_exams WHERE user_id = %s AND started = %s", (user_id, started)
        ).rowcount
    return closed == 1


def get_user_test_stats(user_id: int, test_number: int) -> dict[str, Any]:
    _ensure_exam_attempts_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) AS attempts_count,
                    COALESCE(SUM(CASE WHEN passed THEN 1 ELSE 0 END), 0) AS passed_count
                FROM exam_attempts
                WHERE user_id = %s AND test_number = %s
                """,
                (user_id, test_number),
            )
            summary = cur.fetchone()

            cur.execute(
                """
                SELECT score, total, passed, created_at
                FROM exam_attempts
                WHERE user_id = %s AND test_number = %s
                ORDER BY created_at DESC
                LIMIT 5
                """,
                (user_id, test_number),
            )
            last_rows = cur.fetchall()

    return {
        "attempts_count": int(summary[0]) if summary else 0,
        "passed_count": int(summary[1]) if summary else 0,
        "last_results": [
            {
                "score": int(row[0]),
                "total": int(row[1]),
                "passed": bool(row[2]),
                "created_at": row[3],
            }
            for row in last_rows
        ],
    }


def get_user_tests_progress(user_id: int) -> dict[int, dict[str, Any]]:
    """
    Возвращает прогресс пользователя по тестам:
    {
        test_number: {
            "attempts_count": int,
            "passed_count": int,
            "status": "passed" | "attempted" | "new"
        }
    }
    """
    _ensure_exam_attempts_table()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    test_number,
                    COUNT(*) AS attempts_count,
                    COALESCE(SUM(CASE WHEN passed THEN 1 ELSE 0 END), 0) AS passed_count
                FROM exam_attempts
                WHERE user_id = %s
                GROUP BY test_number
                """,
                (user_id,),
            )
            rows = cur.fetchall()

    result: dict[int, dict[str, Any]] = {}
    for row in rows:
        test_number = int(row[0])
        attempts_count = int(row[1])
        passed_count = int(row[2])

        if passed_count > 0:
            status = "passed"
        elif attempts_count > 0:
            status = "attempted"
        else:
            status = "new"

        result[test_number] = {
            "attempts_count": attempts_count,
            "passed_count": passed_count,
            "status": status,
        }

    return result


def _ensure_ai_generation_history_table() -> None:
    _ensure_schema_once(
        "ai_generation_history",
        [
            """
            CREATE TABLE IF NOT EXISTS ai_generation_history (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                question_id INT NOT NULL,
                advice TEXT,
                generated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                downloaded BOOLEAN NOT NULL DEFAULT FALSE,
                downloaded_at TIMESTAMP,
                UNIQUE(user_id, question_id)
            )
            """
        ],
    )


def record_ai_generation(user_id: int, question_id: int, advice: str) -> None:
    """Сохранить или обновить запись о генерировании AI совета"""
    _ensure_ai_generation_history_table()
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_generation_history (user_id, question_id, advice, generated_at)
                VALUES (%s, %s, %s, NOW())
                ON CONFLICT (user_id, question_id)
                DO UPDATE SET advice = EXCLUDED.advice, generated_at = NOW()
                """,
                (user_id, question_id, advice),
            )
        conn.commit()


def mark_ai_as_downloaded(user_id: int, question_id: int) -> None:
    """Отметить что пользователь скачал PDF"""
    _ensure_ai_generation_history_table()
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ai_generation_history 
                SET downloaded = TRUE, downloaded_at = NOW()
                WHERE user_id = %s AND question_id = %s
                """,
                (user_id, question_id),
            )
        conn.commit()


def get_ai_generation_history(user_id: int, question_id: int) -> dict[str, Any] | None:
    """Получить запись о ранее генерированном совете"""
    _ensure_ai_generation_history_table()
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, advice, generated_at, downloaded, downloaded_at
                FROM ai_generation_history
                WHERE user_id = %s AND question_id = %s
                """,
                (user_id, question_id),
            )
            row = cur.fetchone()
    
    if not row:
        return None
    
    return {
        "id": row[0],
        "advice": row[1],
        "generated_at": row[2],
        "downloaded": row[3],
        "downloaded_at": row[4],
    }


def get_all_user_ai_generations(user_id: int, limit: int = 100) -> list[dict[str, Any]]:
    """Получить все генерирования пользователя"""
    _ensure_ai_generation_history_table()
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, question_id, advice, generated_at, downloaded, downloaded_at
                FROM ai_generation_history
                WHERE user_id = %s
                ORDER BY generated_at DESC
                LIMIT %s
                """,
                (user_id, limit),
            )
            rows = cur.fetchall()
    
    return [
        {
            "id": row[0],
            "question_id": row[1],
            "advice": row[2],
            "generated_at": row[3],
            "downloaded": row[4],
            "downloaded_at": row[5],
        }
        for row in rows
    ]


def check_ai_generation_exists(user_id: int, question_id: int) -> dict[str, Any] | None:
    """Проверить, был ли уже сгенерирован совет для этого вопроса"""
    _ensure_ai_generation_history_table()
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, advice, generated_at, downloaded
                FROM ai_generation_history
                WHERE user_id = %s AND question_id = %s
                LIMIT 1
                """,
                (user_id, question_id),
            )
            row = cur.fetchone()
    
    if not row:
        return None
    
    return {
        "id": row[0],
        "advice": row[1],
        "generated_at": row[2],
        "downloaded": row[3],
    }

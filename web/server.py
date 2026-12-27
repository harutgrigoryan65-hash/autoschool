"""Сервер веб-версии экзамена.

Дома: web/start, без входа, через час простоя выключается сам.
На сервере: WEB_PROD=1, только за HTTPS-прокси и только для пользователей Telegram-бота.
"""

import hashlib
import json
import logging
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from utils.questions_loader import load_questions  # noqa: E402
from web.exam import ExamError, ExamStore  # noqa: E402
from web.telegram import user_id_from  # noqa: E402

log = logging.getLogger("web")

STATIC = Path(__file__).resolve().parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/scene.js": ("scene.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
MAX_BODY = 4096
IDLE_SECONDS = 60 * 60
CONTENT_POLICY = "; ".join([
    "default-src 'none'",
    "script-src 'self' https://telegram.org",
    "style-src 'self' https://fonts.googleapis.com",
    "font-src https://fonts.gstatic.com",
    "img-src 'self' data: https://api.avtodproc.com",
    "connect-src 'self'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors https://web.telegram.org https://*.telegram.org",
])


class IdleTimer:
    """Выключает сервер, если за IDLE_SECONDS к нему никто не обратился."""

    def __init__(self, limit: float = IDLE_SECONDS, clock=time.time):
        self._limit = limit
        self._clock = clock
        self._last = clock()

    def touch(self) -> None:
        self._last = self._clock()

    def expired(self) -> bool:
        return self._clock() - self._last >= self._limit

    def watch(self, stop, sleep=time.sleep) -> None:
        while not self.expired():
            sleep(30)
        print("Час никто не заходил, сервер выключен.", flush=True)
        stop()


class BotAccount:
    """Вход и результаты общие с ботом: та же база, те же включённые тесты."""

    def __init__(self, token: str, username: str, db):
        self._token = token
        self._db = db
        self.username = username

    def user(self, init_data: str) -> int | None:
        return user_id_from(init_data, self._token)

    def tests(self, user: int, listing: dict) -> dict:
        """Если база не отвечает, тесты всё равно открываются, просто без отметок."""
        try:
            active = set(self._db.fetch_test_numbers())
            progress = self._db.get_user_tests_progress(user)
        except Exception:
            log.exception("Не удалось прочитать прогресс")
            return listing
        return {
            **listing,
            "tests": [n for n in listing["tests"] if n in active],
            "progress": {str(n): item["status"] for n, item in progress.items()},
        }

    # Начатый тест лежит в базе, поэтому его видно и в чате, и на сайте.
    def shuffle(self, user: int) -> bool:
        return bool(self._ask(False, "should_shuffle_for_user", user))

    def load(self, user: int) -> dict | None | bool:
        """None: начатого теста нет, False: база не отвечает."""
        return self._ask(False, "get_active_exam", user)

    def begin(self, user: int, test: int, question_ids: list[int], started: float) -> bool:
        return self._ask(False, "start_active_exam", user, test, question_ids, started) is not False

    def add(self, user: int, started: float, index: int, choice: int) -> bool | None:
        return self._ask(None, "add_active_exam_answer", user, started, index, choice)

    def close(self, user: int, started: float) -> bool:
        return self._ask(True, "close_active_exam", user, started)

    def _ask(self, fallback, name: str, *args):
        """Если база не отвечает, тест на сайте всё равно идёт до конца."""
        try:
            return getattr(self._db, name)(*args)
        except Exception:
            log.exception("База не ответила: %s", name)
            return fallback

    def closed(self, test) -> bool:
        if type(test) is not int:
            return False
        try:
            return not self._db.get_test_active_status(test)
        except Exception:
            log.exception("Не удалось проверить, включён ли тест")
            return False

    def save(self, user: int, test: int, result: dict) -> None:
        try:
            self._db.record_exam_attempt(user, test, result["correct"], result["total"], bool(result["passed"]))
        except Exception:
            log.exception("Не удалось сохранить результат")


def handle_api(store: ExamStore, path: str, body: dict, user: int | None = None,
               account: BotAccount | None = None) -> tuple[int, dict]:
    try:
        if path == "/api/tests":
            listing = account.tests(user, store.tests()) if account else store.tests()
            row = store.active(user)
            return 200, {**listing, "active": {"test": row["test"], "answered": len(row["answers"])} if row else None}
        if path == "/api/resume":
            return 200, store.resume(user)
        if path == "/api/start":
            if account and account.closed(body.get("test")):
                raise ExamError("unknown_test")
            return 200, store.start(body.get("test"), user)
        if path == "/api/state":
            return 200, store.state(body.get("sid"), user)
        if path == "/api/finish":
            return 200, store.finish(body.get("sid"), user)
        if path == "/api/scene":
            return 200, store.scene(body.get("id"))
        if path == "/api/answer":
            return 200, store.answer(body.get("sid"), body.get("index"), body.get("choice"), user)
    except ExamError as error:
        return 400, {"error": str(error)}
    return 404, {"error": "not_found"}


def make_handler(store: ExamStore, on_request=lambda: None, account: BotAccount | None = None):
    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def _send(self, status: int, content_type: str, data: bytes, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            for name, value in {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **(extra or {})}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode())

        def do_GET(self) -> None:
            on_request()
            path = self.path.split("?")[0]
            if path == "/health":
                self._json(200, {"ok": True})
                return
            found = FILES.get(path)
            if not found:
                self._json(404, {"error": "not_found"})
                return
            data = (STATIC / found[0]).read_bytes()
            # Браузер каждый раз спрашивает, не изменился ли файл, и скачивает только новый.
            tag = hashlib.sha256(data).hexdigest()[:20]
            headers = {"Cache-Control": "no-cache", "ETag": f'"{tag}"', "Content-Security-Policy": CONTENT_POLICY}
            # Прокси при сжатии дописывает к ETag своё: W/"..." или "...-gzip".
            if tag in self.headers.get("If-None-Match", ""):
                self._send(304, found[1], b"", headers)
                return
            self._send(200, found[1], data, headers)

        def do_POST(self) -> None:
            on_request()
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= MAX_BODY:
                    raise ValueError
                body = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                self.close_connection = True
                self._json(400, {"error": "bad_request"})
                return
            user = None
            if account:
                user = account.user(self.headers.get("X-Telegram-Init-Data", ""))
                if user is None:
                    self._json(401, {"error": "unauthorized", "bot": account.username})
                    return
            self._json(*handle_api(store, self.path, body, user, account))

        def log_message(self, *args) -> None:
            pass

    return Handler


def serve_bot_users(questions: list[dict], scenes: dict) -> None:
    import config
    from utils import db

    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(name)s | %(message)s")
    account = BotAccount(config.BOT_TOKEN, config.BOT_USERNAME, db)
    store = ExamStore(questions, scenes, on_finish=account.save, shared=account)
    port = int(os.environ.get("WEB_PORT", "8099"))
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(store, account=account))
    log.info("Экзамен запущен на 127.0.0.1:%s, вопросов %s, сцен %s", port, len(questions), len(scenes))
    server.serve_forever()


def main() -> None:
    scenes_file = Path(__file__).resolve().parent / "scenes.json"
    scenes = json.loads(scenes_file.read_text(encoding="utf-8")) if scenes_file.exists() else {}
    questions = load_questions(ROOT / "all_questions.json")
    if os.environ.get("WEB_PROD"):
        serve_bot_users(questions, scenes)
        return
    store = ExamStore(questions, scenes)
    port = int(os.environ.get("WEB_PORT", "8097"))
    # По умолчанию страница видна только на этом компьютере; web/start phone открывает её в Wi-Fi сети.
    phone_ip = os.environ.get("WEB_PHONE_IP")
    idle = IdleTimer()
    server = ThreadingHTTPServer(("0.0.0.0" if phone_ip else "127.0.0.1", port), make_handler(store, idle.touch))
    threading.Thread(target=idle.watch, args=(server.shutdown,), daemon=True).start()
    print(f"Экзамен открыт: http://{phone_ip or 'localhost'}:{port}   Остановить: Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()

# python3 -m unittest tests.test_web_exam
import hashlib
import hmac
import json
import logging
import socket
import threading
import time
import unittest
from urllib.parse import urlencode

from web.exam import EXAM_SECONDS, ExamError, ExamStore
from web.server import BotAccount, IdleTimer, handle_api, make_handler
from web.telegram import MAX_AGE, user_id_from

TOKEN = "1:test"


def sign(token=TOKEN, **fields) -> str:
    lines = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return urlencode({**fields, "hash": hmac.new(secret, lines.encode(), hashlib.sha256).hexdigest()})


class FakeDb:
    def __init__(self):
        self.saved = []
        self.broken = False

    def _check(self):
        if self.broken:
            raise OSError("база недоступна")

    def fetch_test_numbers(self):
        self._check()
        return [1]

    def get_user_tests_progress(self, user):
        self._check()
        return {1: {"status": "passed"}} if user == 7 else {}

    def get_test_active_status(self, test):
        self._check()
        return test == 1

    def record_exam_attempt(self, *row):
        self._check()
        self.saved.append(row)

    # Общая таблица начатых тестов, с теми же условиями, что в utils/db.py
    active = None

    def should_shuffle_for_user(self, user):
        self._check()
        return False

    def start_active_exam(self, user, test, question_ids, started):
        self._check()
        self.active = {**(self.active or {}), user: {"test": test, "question_ids": question_ids, "answers": [], "started": started}}

    def get_active_exam(self, user):
        self._check()
        row = (self.active or {}).get(user)
        return {**row, "answers": list(row["answers"])} if row else None

    def add_active_exam_answer(self, user, started, index, choice):
        self._check()
        row = (self.active or {}).get(user)
        if not row or row["started"] != started or len(row["answers"]) != index:
            return False
        row["answers"].append(choice)
        return True

    def close_active_exam(self, user, started):
        self._check()
        row = (self.active or {}).get(user)
        return bool(row and row["started"] == started and self.active.pop(user))


def make_questions(test: int, count: int, first_id: int) -> list[dict]:
    return [
        {"id": first_id + i, "test": test, "question": f"q{i}", "answers": ["a", "b", "c"], "correct": 1, "image": None}
        for i in range(count)
    ]


SCENES = {
    "1": {
        "signs": {"S": "stop"},
        "vehicles": [{"id": "red"}, {"id": "blue"}],
        "steps": [{"go": ["red"], "who": "first", "why": "because"}, {"go": ["blue"], "who": "second", "why": "because"}],
    },
    "2": {"steps": []},
    "3": {},
}


class ExamTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        questions = make_questions(1, 20, 1) + make_questions(2, 5, 100) + make_questions(3, 40, 200)
        self.store = ExamStore(questions, SCENES, clock=lambda: self.now)

    def test_only_full_tests_listed(self):
        self.assertEqual(self.store.tests(), {"tests": [1, 3], "demo": [3]})
        self.assertEqual(len(self.store.start(3)["questions"]), 20)
        for bad in (2, 99, "1", "demo", "demo2", True, None, [], {}):
            with self.assertRaises(ExamError):
                self.store.start(bad)

    def test_correct_answer_hidden_until_answered(self):
        state = self.store.start(1)
        self.assertEqual(set(state["questions"][0]), {"text", "answers", "image", "setup"})
        self.assertEqual(state["answered"], [])
        reply = self.store.answer(state["sid"], 0, 0)
        self.assertEqual(reply["answer"], {"choice": 0, "correct": 1, "scene": SCENES["1"]})
        self.assertIsNone(reply["result"])
        self.assertEqual(len(self.store.state(state["sid"])["answered"]), 1)

    def test_scene_before_answer_has_no_order(self):
        questions = self.store.start(1)["questions"]
        self.assertEqual(questions[0]["setup"], {"signs": {"S": "stop"}, "vehicles": [{"id": "blue"}, {"id": "red"}]})
        self.assertIsNone(questions[1]["setup"])
        self.assertIsNone(questions[5]["setup"])

    def test_ways_before_answer_do_not_show_the_right_one(self):
        ways = [{"via": [[22, 78], [22, -110]]}, {"via": [[22, 78], [-110, -22]]}, {"via": [[22, 78], [110, 22]]}]
        steps = [{"ways": [0], "ok": True, "who": "a", "why": "b"}, {"ways": [1, 2], "ok": False, "who": "c", "why": "d"}]
        full = {"road": True, "waits": ["x"], "ways": ways, "steps": steps, "vehicles": [{"id": "you", "x": 22, "y": 78}]}
        store = ExamStore(make_questions(1, 20, 1), {"1": full})
        setup = store.start(1)["questions"][0]["setup"]
        self.assertEqual(set(setup), {"road", "ways", "vehicles"})
        self.assertEqual(setup["ways"], sorted(ways, key=lambda way: way["via"]))
        self.assertNotEqual(setup["ways"], ways)
        self.assertEqual(store.tests()["demo"], [])

    def test_arrow_before_answer_does_not_show_where_to_stop(self):
        ways = [{"via": [[22, 160], [22, 78]], "ask": [[22, 160], [22, 118]]}, {"via": [[22, 78], [22, -130]], "ask": []}]
        full = {"ways": ways, "steps": [], "vehicles": [{"id": "you", "x": 22, "y": 160}]}
        setup = ExamStore([], {"1": full})._setup({"id": 1})
        self.assertEqual(setup["ways"], [{"via": [[22, 160], [22, 118]]}])

    def test_exam_goes_on_after_second_mistake(self):
        sid = self.store.start(1)["sid"]
        self.assertFalse(self.store.answer(sid, 0, 0)["failed"])
        reply = self.store.answer(sid, 1, 0)
        self.assertTrue(reply["failed"])
        self.assertIsNone(reply["result"])
        self.assertTrue(self.store.state(sid)["failed"])
        for i in range(2, 20):
            reply = self.store.answer(sid, i, 1)
        self.assertEqual(reply["result"], {"reason": "complete", "passed": False, "correct": 18, "wrong": 2, "total": 20})

    def test_finish_early_saves_failed_attempt_once(self):
        saved = []
        store = ExamStore(make_questions(1, 20, 1), {}, on_finish=lambda *row: saved.append(row))
        sid = store.start(1, 7)["sid"]
        store.answer(sid, 0, 0, 7)
        store.answer(sid, 1, 0, 7)
        self.assertEqual(saved, [])
        with self.assertRaises(ExamError):
            store.finish(sid, 8)
        for _ in range(2):
            result = store.finish(sid, 7)["result"]
        self.assertEqual((result["reason"], result["passed"], result["wrong"]), ("stopped", False, 2))
        self.assertEqual(saved, [(7, 1, result)])
        self.assertIsNone(store.answer(sid, 2, 1, 7)["answer"])

    def test_early_finish_without_mistakes_is_not_a_pass(self):
        sid = self.store.start(1)["sid"]
        for i in range(19):
            self.store.answer(sid, i, 1)
        self.assertFalse(self.store.finish(sid)["result"]["passed"])

    def test_single_scene_for_chat_button(self):
        reply = self.store.scene(1)
        self.assertEqual(set(reply), {"text", "image", "setup", "scene"})
        self.assertEqual(reply["scene"], SCENES["1"])
        for bad in (2, 5, 9999, "1", True, None, [], {}):
            with self.assertRaises(ExamError):
                self.store.scene(bad)

    def test_pass_with_one_mistake(self):
        sid = self.store.start(1)["sid"]
        for i in range(20):
            reply = self.store.answer(sid, i, 0 if i == 5 else 1)
        self.assertEqual(reply["result"], {"reason": "complete", "passed": True, "correct": 19, "wrong": 1, "total": 20})
        self.now += EXAM_SECONDS * 2
        self.assertTrue(self.store.state(sid)["result"]["passed"])

    def test_time_limit(self):
        sid = self.store.start(1)["sid"]
        self.now += EXAM_SECONDS
        reply = self.store.answer(sid, 0, 1)
        self.assertIsNone(reply["answer"])
        self.assertEqual((reply["result"]["reason"], reply["result"]["passed"]), ("time", False))

    def test_demo_has_no_mistake_limit(self):
        sid = self.store.start("demo1")["sid"]
        for i in range(3):
            reply = self.store.answer(sid, i, 0)
        self.assertEqual((reply["result"]["reason"], reply["result"]["passed"]), ("complete", None))

    def test_crossroads_split_and_repeats_skipped(self):
        questions = make_questions(1, 25, 1) + make_questions(2, 1, 500)
        scenes = {str(q["id"]): {"steps": [q["question"]]} for q in questions}
        store = ExamStore(questions, scenes)
        self.assertEqual(store.tests()["demo"], [20, 5])
        self.assertEqual(len(store.start("demo2")["questions"]), 5)

    def test_server_stops_after_idle_hour(self):
        now = [0.0]
        waits = []
        stopped = []
        timer = IdleTimer(limit=3600, clock=lambda: now[0])

        def sleep(seconds):
            now[0] += seconds
            waits.append(seconds)
            if now[0] == 3000:
                timer.touch()

        timer.watch(lambda: stopped.append(now[0]), sleep)
        self.assertEqual(stopped, [6600.0])

    def test_bad_requests(self):
        sid = self.store.start(1)["sid"]
        for body in ({"sid": sid, "index": 1, "choice": 0}, {"sid": sid, "index": 0, "choice": 3},
                     {"sid": sid, "index": 0, "choice": -1}, {"sid": sid, "index": False, "choice": True},
                     {"sid": "x", "index": 0, "choice": 0}, {"sid": [], "index": 0, "choice": 0}, {}):
            self.assertEqual(handle_api(self.store, "/api/answer", body)[0], 400)
        self.assertEqual(handle_api(self.store, "/api/other", {})[0], 404)


class TelegramTests(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.db = FakeDb()
        self.account = BotAccount(TOKEN, "bot", self.db)
        self.now = 1000.0
        self.store = ExamStore(make_questions(1, 20, 1) + make_questions(3, 20, 200), SCENES,
                               clock=lambda: self.now, on_finish=self.account.save)

    def call(self, path, body=None, user=7):
        return handle_api(self.store, path, body or {}, user, self.account)

    def test_signature(self):
        good = {"auth_date": "1000", "user": '{"id": 7, "first_name": "Ա & Բ"}', "signature": "x"}
        self.assertEqual(user_id_from(sign(**good), TOKEN, 1000 + MAX_AGE), 7)
        self.assertIsNone(user_id_from(sign(**good), TOKEN, 1001 + MAX_AGE))
        self.assertIsNone(user_id_from(sign(**good), "2:other", 1000))
        self.assertIsNone(user_id_from(sign(**good).replace("%3A+7", "%3A+8"), TOKEN, 1000))
        self.assertIsNone(user_id_from(sign(**good), "", 1000))
        for bad in ("", "hash=", "hash=%D5%A1", "user=1&hash=abc", sign(auth_date="1000"), sign(auth_date="x", user="{}"),
                    sign(auth_date="1000", user="[]"), sign(auth_date="1000", user='{"id": "7"}')):
            self.assertIsNone(user_id_from(bad, TOKEN, 1000))

    def test_result_saved_once(self):
        sid = self.call("/api/start", {"test": 1})[1]["sid"]
        for i in range(20):
            self.call("/api/answer", {"sid": sid, "index": i, "choice": 0 if i == 3 else 1})
        self.call("/api/state", {"sid": sid})
        self.call("/api/answer", {"sid": sid, "index": 5, "choice": 1})
        self.assertEqual(self.db.saved, [(7, 1, 19, 20, True)])

    def test_failed_and_expired_saved_as_not_passed(self):
        sid = self.call("/api/start", {"test": 1})[1]["sid"]
        self.now += EXAM_SECONDS
        self.assertEqual(self.call("/api/state", {"sid": sid})[1]["result"]["reason"], "time")
        self.assertEqual(self.db.saved, [(7, 1, 0, 20, False)])

    def test_crossroads_not_saved(self):
        sid = self.call("/api/start", {"test": "demo1"})[1]["sid"]
        for i in range(3):
            self.call("/api/answer", {"sid": sid, "index": i, "choice": 1})
        self.assertEqual(self.db.saved, [])

    def test_other_user_cannot_open_session(self):
        sid = self.call("/api/start", {"test": 1})[1]["sid"]
        self.assertEqual(self.call("/api/state", {"sid": sid}, user=8), (400, {"error": "unknown_session"}))
        self.assertEqual(self.call("/api/answer", {"sid": sid, "index": 0, "choice": 1}, user=8)[0], 400)

    def test_switched_off_test_hidden_and_closed(self):
        listing = self.call("/api/tests")[1]
        self.assertEqual((listing["tests"], listing["progress"]), ([1], {"1": "passed"}))
        self.assertEqual(self.call("/api/start", {"test": 3}), (400, {"error": "unknown_test"}))

    def test_exam_works_without_database(self):
        self.db.broken = True
        self.assertEqual(self.call("/api/tests")[1]["tests"], [1, 3])
        sid = self.call("/api/start", {"test": 1})[1]["sid"]
        self.now += EXAM_SECONDS
        self.assertEqual(self.call("/api/state", {"sid": sid})[0], 200)

    def test_http_needs_signature_and_caches_files(self):
        def request(text):
            ours, theirs = socket.socketpair()
            ours.settimeout(5)
            ours.sendall(text.encode())
            ours.shutdown(socket.SHUT_WR)

            def serve():
                make_handler(self.store, account=self.account)(theirs, ("127.0.0.1", 1), None)
                theirs.close()

            thread = threading.Thread(target=serve)
            thread.start()
            data = b""
            while part := ours.recv(65536):
                data += part
            thread.join(5)
            ours.close()
            return data.decode()

        post = "POST /api/tests HTTP/1.0\r\nContent-Length: 2\r\n{}\r\n{{}}"
        self.assertIn(" 401 ", request(post.format("")))
        token = sign(auth_date=str(int(time.time())), user='{"id": 7}')
        reply = request(post.format(f"X-Telegram-Init-Data: {token}\r\n"))
        self.assertIn(" 200 ", reply)
        self.assertEqual(json.loads(reply.split("\r\n\r\n", 1)[1])["progress"], {"1": "passed"})
        page = request("GET / HTTP/1.0\r\n\r\n")
        self.assertIn("Content-Security-Policy", page)
        tag = page.split('ETag: "')[1].split('"')[0]
        again = request(f'GET / HTTP/1.0\r\nIf-None-Match: W/"{tag}-gzip"\r\n\r\n')
        self.assertIn(" 304 ", again)
        self.assertEqual(again.split("\r\n\r\n", 1)[1], "")
        self.assertIn(" 200 ", request("GET /health HTTP/1.0\r\n\r\n"))


class CommonExamTests(unittest.TestCase):
    """Тест начат в одном месте и продолжен в другом. Чат здесь это прямые вызовы базы."""

    def setUp(self):
        self.now = 1000.0
        self.db = FakeDb()
        account = BotAccount(TOKEN, "bot", self.db)
        self.store = ExamStore(make_questions(1, 20, 1), SCENES, clock=lambda: self.now, on_finish=account.save, shared=account)
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_started_in_chat_continues_on_site(self):
        self.db.start_active_exam(7, 1, list(range(20, 0, -1)), 990.0)
        self.db.add_active_exam_answer(7, 990.0, 0, 0)
        self.assertEqual(handle_api(self.store, "/api/tests", {}, 7)[1]["active"], {"test": 1, "answered": 1})
        self.assertIsNone(handle_api(self.store, "/api/tests", {}, 8)[1]["active"])
        state = self.store.resume(7)
        self.assertEqual((len(state["answered"]), state["questions"][0]["text"], state["remaining"]), (1, "q19", 1790))
        for i in range(1, 20):
            reply = self.store.answer(state["sid"], i, 1, 7)
        self.assertTrue(reply["result"]["passed"])
        self.assertEqual(self.db.saved, [(7, 1, 19, 20, True)])
        self.assertIsNone(self.db.get_active_exam(7))

    def test_answer_given_in_chat_reaches_open_site(self):
        sid = self.store.start(1, 7)["sid"]
        self.store.answer(sid, 0, 1, 7)
        self.assertTrue(self.db.add_active_exam_answer(7, 1000.0, 1, 0))
        with self.assertRaisesRegex(ExamError, "wrong_question"):
            self.store.answer(sid, 1, 1, 7)
        self.assertEqual([a["choice"] for a in self.store.state(sid, 7)["answered"]], [1, 0])
        self.assertIsNotNone(self.store.answer(sid, 2, 1, 7)["answer"])
        self.assertEqual(self.db.get_active_exam(7)["answers"], [1, 0, 1])

    def test_finished_in_chat_is_not_saved_twice(self):
        sid = self.store.start(1, 7)["sid"]
        self.assertTrue(self.db.close_active_exam(7, 1000.0))
        with self.assertRaisesRegex(ExamError, "unknown_session"):
            self.store.answer(sid, 0, 1, 7)
        self.assertEqual(self.db.saved, [])

    def test_new_exam_in_chat_replaces_the_one_on_site(self):
        sid = self.store.start(1, 7)["sid"]
        self.db.start_active_exam(7, 1, list(range(1, 21)), 1005.0)
        with self.assertRaisesRegex(ExamError, "unknown_session"):
            self.store.state(sid, 7)

    def test_expired_exam_is_not_offered(self):
        self.store.start(1, 7)
        self.now += EXAM_SECONDS
        self.assertIsNone(self.store.active(7))
        with self.assertRaises(ExamError):
            self.store.resume(7)

    def test_site_works_without_database(self):
        sid = self.store.start(1, 7)["sid"]
        self.store.answer(sid, 0, 1, 7)
        self.db.broken = True
        self.store.answer(sid, 1, 1, 7)
        self.db.broken = False
        for i in range(2, 20):
            reply = self.store.answer(sid, i, 1, 7)
        self.assertTrue(reply["result"]["passed"])
        self.assertEqual(len(self.db.saved), 1)
        self.db.broken = True
        sid = self.store.start(1, 7)["sid"]
        for i in range(20):
            reply = self.store.answer(sid, i, 1, 7)
        self.assertTrue(reply["result"]["passed"])

    def test_crossroads_stay_on_the_site(self):
        store = ExamStore(make_questions(1, 20, 1), {str(i): {"steps": [i]} for i in range(1, 21)}, shared=BotAccount(TOKEN, "b", self.db))
        sid = store.start("demo1", 7)["sid"]
        store.answer(sid, 0, 1, 7)
        self.assertIsNone(self.db.get_active_exam(7))


if __name__ == "__main__":
    unittest.main()

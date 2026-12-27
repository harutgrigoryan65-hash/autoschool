"""Логика веб-экзамена без привязки к серверу. Правила те же, что в боте."""

import json
import random
import secrets
import threading
import time

EXAM_SECONDS = 30 * 60
MAX_WRONG = 2  # с этой ошибки экзамен не сдан, но тест можно пройти до конца
PASS_CORRECT = 18
QUESTIONS_PER_TEST = 20
SESSION_TTL = 2 * 60 * 60
MAX_SESSIONS = 2000

# Что видно на дороге ещё до ответа. Очередь проезда и пояснения сюда не входят.
SETUP_KEYS = (
    "arms", "signs", "mainRoad", "lights", "tracks", "dirt", "wide", "ring", "road", "rural", "line", "median",
    "zebra", "stopline", "paint", "boards", "props", "cop", "bridge", "rail", "rails", "train", "plain", "gate", "flash",
)


class ExamError(Exception):
    """Ошибка запроса: неизвестный тест, чужая очередь вопроса и т.п."""


class ExamStore:
    def __init__(self, questions: list[dict], scenes: dict[str, dict], clock=time.time, on_finish=None, shared=None):
        """shared хранит начатые тесты вместе с ботом: load, begin, add, close, shuffle. Без него всё в памяти."""
        self._shared = shared
        self._clock = clock
        self._on_finish = on_finish
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}
        self._scenes = scenes
        self._by_id = {str(question["id"]): question for question in questions}
        self._tests: dict[int, list[dict]] = {}
        for question in questions:
            self._tests.setdefault(int(question["test"]), []).append(question)
        # Одинаковые вопросы из разных тестов показываем в наборах один раз.
        unique = {}
        for question in questions:
            scene = scenes.get(str(question["id"]))
            if scene is not None and self._is_crossroad(scene):
                unique.setdefault((question["question"], json.dumps(scene, sort_keys=True)), question)
        crossroads = list(unique.values())
        self._demo = [crossroads[i:i + QUESTIONS_PER_TEST] for i in range(0, len(crossroads), QUESTIONS_PER_TEST)]

    @staticmethod
    def _is_crossroad(scene: dict) -> bool:
        """Перекрёсток с очередью проезда. Остальные сцены встречаются только внутри тестов."""
        return not scene.get("road") and not scene.get("ways") and not scene.get("cop")

    def tests(self) -> dict:
        numbers = sorted(n for n, items in self._tests.items() if len(items) >= QUESTIONS_PER_TEST)
        return {"tests": numbers, "demo": [len(items) for items in self._demo]}

    def start(self, test, user=None) -> dict:
        demo = {f"demo{i}": items for i, items in enumerate(self._demo, 1)}
        if isinstance(test, str) and test in demo:
            questions = demo[test]
        elif type(test) is int and len(self._tests.get(test, [])) >= QUESTIONS_PER_TEST:
            questions = self._tests[test][:QUESTIONS_PER_TEST]
            if self._shared and self._shared.shuffle(user):
                questions = random.sample(questions, len(questions))
        else:
            raise ExamError("unknown_test")

        now = self._clock()
        common = bool(self._shared) and type(test) is int
        if common:
            common = self._shared.begin(user, test, [q["id"] for q in questions], now)
        return self.state(self._open(test, user, questions, [], now, common), user)

    def _open(self, test, user, questions: list[dict], answers: list[int], started: float, common: bool) -> str:
        sid = secrets.token_urlsafe(24)
        with self._lock:
            self._drop_old(self._clock())
            self._sessions[sid] = {
                "test": test, "user": user, "questions": questions, "common": common,
                "answers": answers, "started": started, "ended": None, "stopped": False, "saved": False,
            }
        return sid

    def active(self, user) -> dict | None:
        """Тест, который ученик начал в чате или на сайте и ещё не закончил."""
        row = self._shared.load(user) if self._shared else None
        if not row or self._clock() - row["started"] >= EXAM_SECONDS or len(row["answers"]) >= len(row["question_ids"]):
            return None
        return row if all(str(number) in self._by_id for number in row["question_ids"]) else None

    def resume(self, user=None) -> dict:
        row = self.active(user)
        if not row:
            raise ExamError("unknown_session")
        questions = [self._by_id[str(number)] for number in row["question_ids"]]
        return self.state(self._open(row["test"], user, questions, list(row["answers"]), row["started"], True), user)

    def _pull(self, sid, user) -> None:
        """Подтягивает ответы, которые ученик дал в чате."""
        with self._lock:
            session = self._get(sid, user)
            if not session["common"] or session["saved"]:
                return
            started = session["started"]
        row = self._shared.load(user)
        if row is False:  # база не отвечает, продолжаем по своей памяти
            return
        with self._lock:
            if session["saved"]:
                return
            if not row or row["started"] != started:
                self._sessions.pop(sid, None)
                raise ExamError("unknown_session")
            if len(row["answers"]) > len(session["answers"]):
                session["answers"] = list(row["answers"])

    def state(self, sid, user=None) -> dict:
        self._pull(sid, user)
        with self._lock:
            session = self._get(sid, user)
            reply = {
                "sid": sid,
                "test": session["test"],
                "questions": [
                    {
                        "text": q["question"],
                        "answers": q["answers"],
                        "image": q.get("image"),
                        "setup": self._setup(q),
                    }
                    for q in session["questions"]
                ],
                "answered": [self._reveal(session, i) for i in range(len(session["answers"]))],
                "remaining": self._remaining(session),
                "failed": self._failed(session),
                "common": session["common"],
                "result": self._result(session),
            }
        self._save(session, reply["result"])
        return reply

    def answer(self, sid, index, choice, user=None) -> dict:
        self._pull(sid, user)
        with self._lock:
            session = self._get(sid, user)
            self._check(session, index, choice)
            common = session["common"] and not self._result(session)
        # База решает, чей ответ первый, если тест открыт сразу в чате и на сайте.
        added = self._shared.add(user, session["started"], index, choice) if common else True
        if added is None:  # база не отвечает: дальше тест идёт только в этом окне
            session["common"] = False
        elif not added:
            raise ExamError("wrong_question")
        with self._lock:
            reply = self._take(session, index, choice)
        self._save(session, reply["result"])
        return reply

    def finish(self, sid, user=None) -> dict:
        """Ученик сам закончил тест раньше последнего вопроса."""
        self._pull(sid, user)
        with self._lock:
            session = self._get(sid, user)
            if not self._result(session):
                session["stopped"] = True
                session["ended"] = self._clock()
            result = self._result(session)
        self._save(session, result)
        return {"result": result}

    def scene(self, number) -> dict:
        """Одна сцена с разбором: её открывают из чата после ответа на вопрос."""
        question = self._by_id.get(str(number)) if type(number) is int else None
        setup = self._setup(question) if question else None
        if setup is None:
            raise ExamError("unknown_scene")
        return {
            "text": question["question"], "image": question.get("image"),
            "setup": setup, "scene": self._scenes[str(number)],
        }

    def _check(self, session: dict, index, choice) -> None:
        if self._result(session):
            return
        if type(index) is not int or index != len(session["answers"]):
            raise ExamError("wrong_question")
        if type(choice) is not int or not 0 <= choice < len(session["questions"][index]["answers"]):
            raise ExamError("wrong_choice")

    def _take(self, session: dict, index, choice) -> dict:
        if self._result(session):
            return {"answer": None, "failed": self._failed(session), "result": self._result(session)}
        self._check(session, index, choice)
        session["answers"].append(choice)
        if self._reason(session):
            session["ended"] = self._clock()
        return {
            "answer": self._reveal(session, index),
            "failed": self._failed(session),
            "result": self._result(session),
        }

    def _save(self, session: dict, result: dict | None) -> None:
        """Один раз отдаёт итог настоящего теста наружу. База может отвечать долго, поэтому вне замка."""
        if not result or type(session["test"]) is not int:
            return
        with self._lock:
            if session["saved"]:
                return
            session["saved"] = True
        if session["common"] and not self._shared.close(session["user"], session["started"]):
            return  # тест уже закрыт и записан в чате
        if not self._on_finish:
            return
        self._on_finish(session["user"], session["test"], result)

    def _get(self, sid, user=None) -> dict:
        session = self._sessions.get(sid) if isinstance(sid, str) else None
        if session is None or session["user"] != user:
            raise ExamError("unknown_session")
        return session

    def _drop_old(self, now: float) -> None:
        for sid in [s for s, v in self._sessions.items() if now - v["started"] > SESSION_TTL]:
            del self._sessions[sid]
        while len(self._sessions) >= MAX_SESSIONS:
            del self._sessions[next(iter(self._sessions))]

    def _remaining(self, session: dict) -> int:
        now = session["ended"] or self._clock()
        return max(0, int(EXAM_SECONDS - (now - session["started"])))

    def _setup(self, question: dict) -> dict | None:
        """Сцена до ответа: дорога, знаки и машины, без очереди проезда и пояснений."""
        scene = self._scenes.get(str(question["id"]))
        if not scene or not scene.get("vehicles"):
            return None
        setup = {key: scene[key] for key in SETUP_KEYS if key in scene}
        # В файле машины записаны по очереди проезда, а траектории начиная с разрешённых.
        # Порядок в ответе не должен выдавать ни то, ни другое.
        setup["vehicles"] = sorted(scene["vehicles"], key=lambda v: v["id"])
        if scene.get("ways"):
            # ask: что рисовать до ответа, если сама траектория показывает, где остановиться.
            ways = [{**way, "via": way.get("ask", way["via"])} for way in scene["ways"]]
            shown = [{key: value for key, value in way.items() if key != "ask"} for way in ways if way["via"]]
            setup["ways"] = sorted(shown, key=lambda way: (way.get("label", ""), way["via"]))
        return setup

    def _reveal(self, session: dict, index: int) -> dict:
        question = session["questions"][index]
        return {
            "choice": session["answers"][index],
            "correct": question["correct"],
            "scene": self._scenes.get(str(question["id"])),
        }

    @staticmethod
    def _wrong(session: dict) -> int:
        return sum(a != q["correct"] for a, q in zip(session["answers"], session["questions"]))

    def _failed(self, session: dict) -> bool:
        # В наборах с перекрёстками сдать или не сдать нельзя, там важно досмотреть все сцены.
        return type(session["test"]) is int and self._wrong(session) >= MAX_WRONG

    def _reason(self, session: dict) -> str | None:
        if len(session["answers"]) == len(session["questions"]):
            return "complete"
        if session["stopped"]:
            return "stopped"
        if self._remaining(session) == 0:
            return "time"
        return None

    def _result(self, session: dict) -> dict | None:
        reason = self._reason(session)
        if reason is None:
            return None
        wrong = self._wrong(session)
        correct = len(session["answers"]) - wrong
        passed = None
        if type(session["test"]) is int:
            passed = reason == "complete" and correct >= PASS_CORRECT and wrong < MAX_WRONG
        return {
            "reason": reason,
            "passed": passed,
            "correct": correct,
            "wrong": wrong,
            "total": len(session["questions"]),
        }

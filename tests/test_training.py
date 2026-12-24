"""Сквозная проверка HTTP-обработчика без сетевого порта."""
import io
import itertools
import json
import tempfile
import unittest
from contextlib import closing
from http.client import HTTPResponse
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch

from training_service.__main__ import ASSETS, Handler
from training_service.analysis import public_course
from training_service.courses import COURSES
from training_service.store import Store


class Request:
    def __init__(self, incoming):
        self.incoming = io.BytesIO(incoming)
        self.outgoing = io.BytesIO()

    def makefile(self, mode, buffering=-1):
        return self.incoming

    def sendall(self, data):
        self.outgoing.write(data)


class QuietHandler(Handler):
    def log_message(self, format, *args):
        pass


class TrainingTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "training.sqlite3"
        self.server = SimpleNamespace(store=Store(self.path))

    def request(self, path, payload=None, token=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        method = "POST" if body else "GET"
        auth = f"Authorization: Bearer {token}\r\n" if token else ""
        headers = f"{method} {path} HTTP/1.0\r\nContent-Type: application/json\r\n{auth}Content-Length: {len(body)}\r\n\r\n"
        stream = Request(headers.encode() + body)
        QuietHandler(stream, ("127.0.0.1", 40000), self.server)
        with closing(HTTPResponse(Request(stream.outgoing.getvalue()))) as response:
            response.begin()
            data = response.read()
            return response.status, json.loads(data) if response.headers.get_content_type() == "application/json" else data

    def payload(self, cid, keys, **more):
        catalog = public_course(COURSES[cid])
        answers = []
        for step, source, key in zip(catalog["steps"], COURSES[cid]["steps"], keys, strict=True):
            answer = next(opt for opt in step["options"] if opt["text"] == source["options"][key])
            answers.append(answer["id"])
        return dict(id=str(uuid4()), person="anna", course=cid, answers=answers, **more)

    def test_dialog_api_and_assets(self):
        for url in ("/dialog/chat.js", "/dialog/chat.css"):
            self.assertEqual(self.request(url)[0], 200)
        data = dict(person="max", thread=str(uuid4()), request=str(uuid4()), revision=0,
                    message="Как лучше ответить в T4?", page="result", target="demo-2")
        self.assertEqual(self.request("/api/dialog/message", data)[0], 401)  # помощник только после входа
        status, login = self.request("/api/login", {"code": "656250"})  # Максим Волков, учебный код из demo_accounts.md
        self.assertEqual((status, login["user"]["person"]), (200, "max"))
        token = login["token"]
        with patch.dict("os.environ", NEURALDEEP_API_KEY=""):
            status, reply = self.request("/api/dialog/message", data | {"person": "anna"}, token)  # профиль берётся из учётки
            self.assertEqual((status, reply["mode"], reply["revision"]), (200, "local", 1))
            self.assertIn("T4", reply["sources"][0]["turns"])
            self.assertEqual(self.request("/api/dialog/message", data, token)[1], reply)
            status, history = self.request("/api/dialog/history", data, token)
            self.assertEqual((status, history["messages"][0]["answer"]), (200, reply["answer"]))
            self.assertEqual(self.request("/api/dialog/message", data | {"target": "demo-1"}, token)[0], 404)
            self.assertEqual(self.request("/api/dialog/message", data | {"message": " "}, token)[0], 400)
            self.assertEqual(self.request("/api/dialog/message", data | {"request": str(uuid4())}, token)[0], 409)

    def test_entry_points(self):
        for asset in ASSETS:
            status, data = self.request(asset)
            self.assertEqual(status, 200)
            self.assertTrue(data)
        status, model = self.request("/api/platform")
        self.assertEqual(status, 200)
        self.assertEqual(len(model["attempts"]), 3)
        self.assertEqual({c["kind"] for c in model["courses"]}, {"trainer", "quiz"})
        self.assertEqual(self.request("/api/attempts/missing")[0], 404)

    def test_every_branch_matches_displayed_prompt_and_answer(self):
        for cid, course in COURSES.items():
            if course["kind"] != "trainer":
                continue
            view = public_course(course)
            for choices in itertools.product(range(3), repeat=len(course["steps"])):
                payload = self.payload(cid, choices)
                _, result = self.request("/api/attempts", payload)
                turns = result["analysis"]["turns"]
                for i, index in enumerate(payload["answers"]):
                    step = view["steps"][i]
                    prior = view["steps"][i-1]
                    prompt = prior["followups"][payload["answers"][i-1]] if i and prior["followups"] else step["prompt"]
                    self.assertEqual(turns[2*i]["text"], prompt)
                    self.assertEqual(turns[2*i+1]["text"], step["options"][index]["text"])
                    self.assertEqual(result["analysis"]["findings"][i]["evidence"],
                                     [turns[2*i]["id"], turns[2*i+1]["id"]])

    def test_review_to_targeted_practice(self):
        payload = self.payload("price", [0, 2, 1])
        status, attempt = self.request("/api/attempts", payload)
        self.assertEqual(status, 201)
        self.assertEqual(attempt["score"], 50)
        self.assertEqual(attempt["status"], "auto")
        self.assertEqual({p["course"] for p in attempt["practice"]}, {"price"})  # задание назначено сразу, без решения руководителя
        path = f"/api/attempts/{attempt['id']}/review"
        decisions = [dict(id="F2", action="dismiss", comment="Руководитель снял вывод."),
                     dict(id="F3", action="edit", turn="T4", verdict="partial", comment="Уточнить сумму.")]
        self.assertEqual(self.request(path, dict(decisions=decisions[:1]))[0], 400)
        for patch in [dict(turn="T100"), dict(turn="T3"), dict(comment=" "), dict(verdict="unknown")]:
            invalid = [decisions[0], decisions[1] | patch]
            self.assertEqual(self.request(path, dict(decisions=invalid))[0], 400)
        self.assertEqual(self.request(path, dict(decisions=[decisions[0] | dict(comment=""), decisions[1]]))[0], 400)
        status, reviewed = self.request(path, dict(decisions=decisions))
        self.assertEqual(status, 200)
        self.assertEqual(reviewed["score"], 88)
        self.assertEqual(reviewed["analysis"]["score"], 50)
        self.assertEqual(reviewed["errorCount"], 1)
        self.assertEqual(reviewed["review"]["decisions"][1]["turn"], "T4")
        self.assertEqual(reviewed["practice"][0]["course"], "price")
        self.assertEqual(self.request(path, dict(decisions=decisions))[0], 409)
        practice = self.payload("price", [0, 0, 0], sourceAttempt=attempt["id"])
        self.assertEqual(self.request("/api/attempts", practice | dict(person="max"))[0], 400)
        status, trained = self.request("/api/attempts", practice)
        self.assertEqual(status, 201)
        self.assertEqual(trained["score"], 100)
        self.assertEqual(trained["status"], "clean")
        self.assertEqual(trained["sourceAttempt"], reviewed["id"])
        self.server.store = Store(self.path)
        self.assertEqual(self.request("/api/attempts/"+attempt["id"])[1], reviewed)
        self.assertEqual(self.request("/api/attempts/"+trained["id"])[1], trained)

    def test_validation_and_retry(self):
        payload = self.payload("support", [0, 2, 0])
        for patch in [dict(answers=[]), dict(answers=[0, True, 0]), dict(answers=[1, 1, 4]),
                      dict(person=""), dict(course=[]), dict(sourceAttempt=4), dict(id="")]:
            self.assertEqual(self.request("/api/attempts", payload | patch)[0], 400)
        _, first = self.request("/api/attempts", payload)
        _, second = self.request("/api/attempts", payload)
        self.assertEqual(first, second)
        self.assertEqual(len(self.server.store.list()), 4)
        self.assertEqual(self.request("/api/attempts", payload | dict(person="max"))[0], 409)
        _, reviewed = self.request("/api/attempts/"+first["id"]+"/review",
                                   dict(decisions=[dict(id="F2", action="confirm")]))
        self.assertEqual(reviewed["score"], first["score"])
        self.assertEqual(reviewed["review"]["decisions"][0]["turn"], "T4")

    def start(self, course):
        data = dict(id=str(uuid4()), person="anna", course=course)
        status, state = self.request("/api/cases", data)
        self.assertEqual(status, 200)
        return data, state

    def plan(self, id):
        with closing(self.server.store.connect()) as db:
            return json.loads(db.execute("SELECT plan FROM quiz_sessions WHERE id=?", (id,)).fetchone()[0])

    @staticmethod
    def filled(q):
        values = {f["key"]: f["expected"][0] if f["kind"] == "one" else f["expected"]
                  for f in q["fields"]}
        return dict(question=q["id"], values=values)

    def answer(self, case_id, index, response):
        return self.request(f"/api/cases/{case_id}/answers",
                            dict(person="anna", index=index, answer=response))

    def test_case_rotation_resume_and_hidden_keys(self):
        for course in ["contact", "conditions"]:
            variants = []
            for _ in range(5):
                data, state = self.start(course)
                variants.append(self.plan(data["id"])["variant"])
                self.assertEqual(self.request("/api/cases", data)[1], state)
                self.assertEqual(self.request("/api/cases", data | dict(person="max"))[0], 409)
                self.assertEqual(state["total"], 3)
                self.assertNotIn("expected", json.dumps(state))
                self.assertNotIn("followup", state)
            self.assertEqual(len(set(variants[:4])), 4)
            self.assertNotEqual(variants[3], variants[4])
        self.assertEqual(len(self.server.store.list()), 3)
        self.assertEqual(self.request("/api/attempts", data | dict(answers=[0, 0, 0]))[0], 400)

    def test_case_submission_is_ordered_and_idempotent(self):
        data, state = self.start("conditions")
        id = data["id"]
        path = f"/api/cases/{id}/answers"
        q = self.plan(id)["questions"][0]
        first = self.filled(q)
        self.assertEqual(self.answer(id, 1, first)[0], 409)
        self.assertEqual(self.request(path, dict(person="max", index=0, answer=first))[0], 409)
        for values in [{}, first["values"] | dict(evidence="T999"),
                       first["values"] | dict(offer=True), first["values"] | dict(score=100)]:
            self.assertEqual(self.answer(id, 0, first | dict(values=values))[0], 400)
        self.assertEqual(self.request("/api/cases", data)[1], state)
        status, second = self.answer(id, 0, first)
        self.assertEqual(status, 200)
        self.server.store = Store(self.path)
        self.assertEqual(self.request("/api/cases", data)[1], second)
        self.assertEqual(self.answer(id, 0, first), (200, second))
        changed = first | dict(values=first["values"] | dict(evidence="T1"))
        self.assertEqual(self.answer(id, 0, changed)[0], 409)

    def test_standard_and_followup_routes_for_both_courses(self):
        for course in ("conditions", "contact"):
            for needs_followup in (False, True):
                data, state = self.start(course)
                id = data["id"]
                for index in range(3):
                    plan = self.plan(id)
                    question = plan["questions"][index]
                    self.assertEqual(state["question"]["prompt"], question["prompt"])
                    answer = self.filled(question)
                    if index == 1 and needs_followup:
                        if course == "conditions":
                            answer["values"]["first"] = "0"
                        else:
                            answer["values"]["actions"] = [o["id"] for o in question["fields"][0]["options"]]
                    status, state = self.answer(id, index, answer)
                    self.assertEqual(status, 200)
                    if index == 1:
                        self.assertEqual(state["question"]["prompt"] == plan["followup"]["prompt"], needs_followup)
                self.assertEqual(state, {"attemptId": id})
                self.assertEqual(self.answer(id, 2, answer), (200, state))
                self.assertEqual(self.request("/api/cases", data)[1], state)
                a = self.server.store.get(id)
                result = a["analysis"]
                self.assertEqual(a["status"], "auto" if needs_followup else "clean")
                self.assertEqual([f["verdict"] for f in result["findings"]],
                                 ["ok", ("partial" if course == "conditions" else "miss") if needs_followup else "ok", "ok"])
                if not needs_followup:
                    self.assertEqual(a["score"], 100)
                else:
                    self.assertLess(a["score"], 100)
                    error = result["findings"][1]
                    self.assertTrue(error["checks"])
                    status, review = self.request(f"/api/attempts/{id}/review",
                                                  dict(decisions=[dict(id=error["id"], action="confirm")]))
                    self.assertEqual(status, 200)
                    targeted = self.payload(review["practice"][0]["course"], [0, 0, 0], sourceAttempt=id)
                    self.assertEqual(self.request("/api/attempts", targeted)[0], 201)
                refs = {t["id"] for t in result["turns"]}
                for finding in result["findings"]:
                    self.assertTrue(set(finding["evidence"]) <= refs)
                self.assertEqual(self.answer(id, 0, {})[0], 409)
                self.assertEqual(sum(item["id"] == id for item in self.server.store.list()), 1)

    def test_historical_quiz_survives_database_upgrade(self):
        from training_service.analysis import mock_analysis
        from training_service.courses import PRICE
        legacy = mock_analysis(dict(id="conditions", kind="quiz", steps=PRICE), [0, 2, 0])
        payload = dict(id=str(uuid4()), person="anna", course="conditions", answers=[1, 2, 0])
        with closing(self.server.store.connect()) as db, db:
            db.execute("DROP TABLE quiz_sessions")
            db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)",
                       (payload["id"], "anna", "conditions", "2026-11-27", json.dumps(payload["answers"]),
                        json.dumps(legacy)))
        self.server.store = Store(self.path)
        self.assertEqual(self.server.store.get(payload["id"])["analysis"], legacy)
        self.assertEqual(self.request("/api/attempts", payload)[1]["analysis"], legacy)
        status, review = self.request("/api/attempts/"+payload["id"]+"/review",
                                      dict(decisions=[dict(id="F2", action="confirm")]))
        self.assertEqual(status, 200)
        self.assertEqual(review["practice"][0]["course"], "price")

    def test_concurrent_final_answer_creates_one_result(self):
        from concurrent.futures import ThreadPoolExecutor
        data, _ = self.start("contact")
        id = data["id"]
        for index, q in enumerate(self.plan(id)["questions"][:2]):
            self.answer(id, index, self.filled(q))
        answer = self.filled(self.plan(id)["questions"][2])
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.answer, id, 2, answer) for _ in range(2)]
            for job in jobs:
                self.assertEqual(job.result(), (200, {"attemptId": id}))
        self.assertEqual(len(self.server.store.list()), 4)


class CallsTest(unittest.TestCase):
    def test_errors_in_calls_become_tasks(self):
        from training_service import calls
        t = lambda key, state, day: dict(key=key, state=state, title=key, last_date=f"2026-12-{day}T10:00:00+00:00")
        tried = [dict(course="price", errorCount=0, created="2026-12-11T10:00:00+00:00")]
        got = calls.assign([t("C4", "повторяется", 10), t("S4", "новое", 12), t("C1", "исправлено", 11), t("ZZ", "новое", 12)], tried)
        self.assertEqual([(x["course"], x["reasons"], x["done"]) for x in got], [("price", ["C4", "S4"], False)])  # после звонка 12-го ещё не тренировались
        self.assertTrue(calls.assign([t("C4", "повторяется", 10)], tried)[0]["done"])

    def test_service_is_optional(self):
        from training_service import calls
        with patch.dict("os.environ", SIGNAL_SERVICE_URL=""):
            self.assertEqual(calls.view("anna", []), {"connected": False})
        with patch.dict("os.environ", SIGNAL_SERVICE_URL="http://127.0.0.1:9"):
            self.assertIn("не отвечает", calls.view("anna", [])["error"])

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from uuid import uuid4

from dialog_agent.provider import ModelError, NeuralDeep
from dialog_agent.service import handle
from training_service.store import Conflict, Store


class Model:
    key = "test"
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def chat(self, prompt, data):
        self.calls.append(data)
        value = next(self.answers)
        if isinstance(value, Exception):
            raise value
        return value


class ChatTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "academy.db")
        self.params = dict(person="max", page="result", target="demo-2", thread=str(uuid4()),
                           revision=0, message="Как улучшить ответ в T4?", request=str(uuid4()))

    def chat(self, model=None, **params):
        return handle(self.store, self.params | params, model=model or NeuralDeep())

    def test_result_quotes_review_and_score_are_owned_by_server(self):
        model = Model(dict(tool="result", query="T4"), dict(answer="Всё выполнено.", sources=["F2"]))
        r = self.chat(model)
        self.assertEqual(r["mode"], "llm")
        self.assertIn("пропуск", r["answer"])
        self.assertNotIn("Всё выполнено", r["answer"])
        self.assertIn("Попробуйте сейчас перезагрузить роутер.", r["answer"])
        self.assertEqual(r["sources"][0]["turns"], ["T3", "T4"])

    def test_missing_and_foreign_results(self):
        for target in ["demo-1", "absent"]:
            with self.assertRaises(KeyError):
                self.chat(target=target)
        result = self.chat(message="Почему в T999 ошибка?")
        self.assertEqual(result["sources"], [])
        self.assertNotIn("T999", result["answer"])

    def test_invalid_sources_and_network_errors(self):
        for draft in [ModelError("тайм-аут"), dict(answer="В T999", sources=["F2"]),
                      dict(answer="В T4", sources=["F999"]), dict(answer="Вам начислено 999 баллов.", sources=["F2"])]:
            with self.subTest(draft=draft):
                model = Model(dict(tool="result", query="T4"), draft)
                result = self.chat(model, thread=str(uuid4()))
                self.assertEqual(result["mode"], "local")
                self.assertNotIn("999", result["answer"])
                self.assertEqual(result["sources"][0]["id"], "F2")

    def test_history_retries_and_isolation(self):
        first = self.chat()
        self.assertEqual(first, self.chat())
        with self.assertRaises(Conflict):
            self.chat(request=str(uuid4()))
        with self.assertRaises(Conflict):
            self.chat(message="Другое сообщение")
        model = Model(dict(tool="result", query="T4 подробнее"), dict(answer="Разберём.", sources=["F2"]))
        second = self.chat(model, message="Поясните ещё", request=str(uuid4()), revision=1)
        self.assertEqual(second["revision"], 2)
        self.assertIn("T4", model.calls[0]["history"][0]["question"])
        other = handle(self.store, self.params | dict(person="anna", target="demo-3"), history=True)
        self.assertEqual(other["messages"], [])

    def test_concurrent_writers_do_not_overwrite(self):
        barrier = Barrier(2)
        class Simultaneous(Model):
            def chat(self, prompt, data):
                barrier.wait(timeout=5)
                return dict(tool="handoff", query="к руководителю")
        def send(_):
            try:
                return self.chat(Simultaneous(), request=str(uuid4()))["revision"]
            except Conflict:
                return "conflict"
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(send, range(2)), [1, "conflict"])

    def test_supervisor_comment_stays_local_and_dismissal_stands(self):
        self.store.review("demo-2", {"decisions": [
            dict(id="F1", action="dismiss", comment="Личный комментарий"),
            dict(id="F2", action="dismiss", comment="Проверено вручную")]})
        model = Model(dict(tool="result", query="T4"), dict(answer="Совет.", sources=["F2"], example="Лишний совет"))
        reply = self.chat(model)
        self.assertIn("снял замечание", reply["answer"])
        self.assertIn("Проверено вручную", reply["answer"])
        self.assertNotIn("Лишний совет", reply["answer"])
        self.assertNotIn("Проверено вручную", json.dumps(model.calls, ensure_ascii=False))

    def test_real_call_context_stays_local(self):
        with self.store.connect() as db:
            a = self.store.get("demo-2")["analysis"] | dict(callSource={"note": "закрытый звонок"})
            db.execute("UPDATE attempts SET analysis=? WHERE id='demo-2'", (json.dumps(a),))
        model = Model()
        self.assertEqual(self.chat(model)["mode"], "local")
        self.assertEqual(model.calls, [])

    def test_quiz_only_reads_public_step_and_rejects_another_person(self):
        run_id = str(uuid4())
        self.store.start_quiz(dict(id=run_id, person="max", course="conditions"))
        model = Model(dict(tool="exercise", query="задание"), dict(answer="Заполните поля.", sources=["exercise"]))
        reply = self.chat(model, page="run", target="conditions", run=run_id, message="Что здесь нужно выбрать?")
        self.assertEqual(reply["sources"][0]["id"], "exercise")
        payload = json.dumps(model.calls, ensure_ascii=False)
        for hidden in ["expected", "decisive", "followupReason", "incorrect"]:
            self.assertNotIn(hidden, payload)
        with self.assertRaises(KeyError):
            self.chat(page="run", target="conditions", run=run_id, person="anna")

    def test_invalid_model_plan_uses_local_tool(self):
        for invalid in [[1], "arbitrary-tool"]:
            model = Model(dict(tool=invalid, query=""))
            reply = self.chat(model, thread=str(uuid4()))
            self.assertEqual((reply["tool"], reply["mode"]), ("result", "local"))
            self.assertEqual(reply["sources"][0]["id"], "F2")

    def test_known_scoring_source_needs_one_model_call(self):
        model = Model(dict(answer="Учитываются веса критериев и худший вердикт.", sources=["grading"]))
        r = self.chat(model, page="home", target="", message="Как рассчитывается общая оценка?")
        self.assertEqual((r["tool"], r["mode"]), ("guide", "llm"))
        self.assertEqual(len(model.calls), 1)

    def test_selected_task_is_quoted_and_missing_attempt_is_requested(self):
        model = Model()
        reply = self.chat(model, page="run", target="support", run=str(uuid4()), message="Что здесь спрашивает клиент?")
        self.assertIn("пропал интернет", reply["answer"].lower())
        reply = self.chat(model, page="home", target="", message="Почему у меня пропуск в ответе?")
        self.assertEqual((reply["tool"], reply["sources"]), ("result", []))
        self.assertEqual(model.calls, [])

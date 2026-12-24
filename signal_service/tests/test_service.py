"""Сервис без тяжёлых моделей: приём, очередь, оценка, события, доступ. Речевой этап подменён, остальное настоящее."""
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from signal_service import api, clean, config, crm, db, evaluate, llm, net, speech, view, worker

TURNS = [("o", "Добрый день, SkyNet, меня зовут Марина. Звоню по вашей заявке, удобно говорить?"), ("c", "Да, здравствуйте, хочу подключить интернет."),
         ("o", "Подскажите, для чего нужен интернет, сколько устройств?"), ("c", "Это дорого у вас, сколько можно звонить!"),
         ("o", "Понимаю вас. Тариф 100 мегабит, 1300 рублей за 4 месяца, потом 750 рублей в месяц."), ("c", "Хорошо, давайте.")]


def fake_speech(*_):
    turns, t = [], 0.0
    for i, (r, x) in enumerate(TURNS):
        f = {"role": r, "start": t, "end": t + 3, "speech": 3.0, "energy": -30.0 + (9 if i == 3 else 0), "f0": 200.0 if r == "o" else 130.0, "f0Range": 40.0,
             "rate": 5.0, "latency": .5, "interrupt": False, "emo": None}
        turns.append({"role": r, "text": x, "start": t, "end": t + 3, "d_db": 6.0 if i == 3 else -3.0 if r == "c" else 0.0, "d_tone": 0.0, "d_rate": 0.0, "emotion": None,
                      "emotion_p": None, "label": "повышенный тон" if i == 3 else "ровно", "interrupt": False, "latency": .5, "features": f})
        t += 3.5
    return turns, {"stereo": True, "duration": t, "talk": {"o": 9.0, "c": 9.0}, "silence": 3.0, "interrupts": {"o": 0, "c": 0}, "snr_db": [30.0, 28.0],
                   "denoise": "off", "asr": "test", "mean_db": {"o": -30.0, "c": -27.0}}, {"clean": 0.0, "speech": .1}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {"SIGNAL_AUDIO_ORIGINS": "http://127.0.0.1:9", "SIGNAL_CRM_CONFIG": self.tmp.name + "/нет.json"}
        for k in ("SIGNAL_WEBHOOK_URL", "SIGNAL_WEBHOOK_SECRET"):
            env[k] = ""
        for p in (mock.patch.object(config, "STATE", Path(self.tmp.name)), mock.patch.dict(os.environ, env), mock.patch.object(speech, "run", fake_speech)):
            p.start()
            self.addCleanup(p.stop)
        db.init()
        db.save_settings({"provider": "rules"})
        self.http = TestClient(api.app)
        self.h = {n: {"Authorization": "Bearer " + api.add_key(n, [n])} for n in ("ingest", "read", "review", "admin")}

    def upload(self, ext="c-1", **kw):
        return self.http.post("/v1/calls/upload", headers=self.h["ingest"], files={"file": ("a.wav", b"RIFF1234")},
                              data={"data": json.dumps({"external_id": ext, "manager": "Марина К.", "dept": "sales", "operator_channel": 0, **kw})})

    def done(self, ext="c-1", **kw):
        cid = self.upload(ext, **kw).json()["call_id"]
        self.assertTrue(worker.step())
        return cid


class ApiTest(Base):
    def test_full_path_and_duplicate(self):
        r = self.upload()
        self.assertEqual((r.status_code, r.json()["created"]), (202, True))
        self.assertFalse(self.upload().json()["created"])
        self.assertEqual(len(list((Path(self.tmp.name) / "audio").iterdir())), 1)  # файл повтора удалён
        self.assertTrue(worker.step())
        self.assertFalse(worker.step())
        got = self.http.get(f"/v1/calls/{r.json()['call_id']}", headers=self.h["read"]).json()
        self.assertEqual(got["status"], "done")
        self.assertIsInstance(got["result"]["score"], int)
        self.assertEqual(got["result"]["voice"]["max_deviation_db"]["c"], 6.0)
        tr = self.http.get(f"/v1/calls/{got['id']}/transcript", headers=self.h["read"]).json()["turns"]
        self.assertEqual((len(tr), tr[3]["d_db"]), (6, 6.0))

    def test_access(self):
        for hd, code in ((None, 401), ({"Authorization": "Bearer x"}, 401), (self.h["ingest"], 403), (self.h["read"], 200), (self.h["admin"], 200)):
            self.assertEqual(self.http.get("/v1/calls", headers=hd).status_code, code)
        self.assertEqual(self.http.put("/v1/admin/settings", headers=self.h["read"], json={}).status_code, 403)
        self.assertNotIn("sig_", json.dumps(db.get("keys")))  # в базе только хэши

    def test_audio_url_must_be_allowed(self):
        for url in ("http://169.254.169.254/latest", "file:///etc/passwd", "http://127.0.0.1:9@evil.test/a", "https://127.0.0.1:9/a"):
            r = self.http.post("/v1/calls", headers=self.h["ingest"], json={"external_id": "x", "audio_url": url})
            self.assertEqual(r.status_code, 422, url)
        self.assertEqual(self.http.post("/v1/calls", headers=self.h["ingest"], json={"external_id": "x", "audio_url": "http://127.0.0.1:9/a"}).status_code, 202)

    def test_settings_switch_and_script(self):
        a = self.h["admin"]
        self.assertEqual(self.http.put("/v1/admin/settings", headers=a, json={"provider": "нет такого"}).status_code, 422)
        self.assertEqual(self.http.put("/v1/admin/settings", headers=a, json={"provider": "local"}).json()["provider"], "local")
        body = {"title": "Короткий", "steps": [{"id": "A", "name": "Имя", "rule": "Назвал имя", "weight": 3}, {"id": "B", "name": "Итог", "rule": "Подвёл итог"}]}
        self.assertEqual(self.http.put("/v1/scripts/short", headers=a, json=body).status_code, 200)
        ans = {"steps": [{"id": "A", "status": "done", "evidence": ["T1"], "reason": "да"}, {"id": "B", "status": "missing", "evidence": [], "reason": "нет"}],
               "summary": "С", "client_mood": "м", "manager_tone": "т", "advice": []}
        with mock.patch.object(llm, "ask", return_value=(ans, "m")):
            cid = self.done(script="short")
        self.assertEqual(view.result(cid)["score"], 75)

    def test_review_goes_out_and_marks_analytics(self):
        cid = self.done()
        r = self.http.put(f"/v1/calls/{cid}/review", headers=self.h["review"], json={"author": "Ирина", "agree": False, "score": 60, "emotions": {"T4": "angry"}})
        self.assertEqual(r.status_code, 200)
        ws = self.http.get("/v1/analytics/workspace?dept=sales", headers=self.h["read"]).json()
        self.assertTrue(ws["team"]["calls"][0]["reviewed"])
        self.assertEqual(self.http.get("/v1/analytics/workspace?dept=support", headers=self.h["read"]).json()["dialogs"], [])
        with db.tx() as c:
            self.assertEqual([x[0] for x in c.execute("SELECT event FROM outbox ORDER BY id")], ["call.completed", "review.saved"])


class QueueTest(Base):
    def test_retry_then_fail_and_permanent(self):
        cid = self.upload().json()["call_id"]
        with mock.patch.object(speech, "run", side_effect=OSError("секрет клиента")):
            worker.step()
            row = db.call_row(cid)
            self.assertEqual((row["status"], row["error"]), ("queued", "OSError"))  # текст ошибки не раскрываем
            for _ in range(3):
                with db.tx() as c:
                    c.execute("UPDATE calls SET run_after=0")
                worker.step()
        self.assertEqual(db.call_row(cid)["status"], "failed")
        two = self.upload("c-2").json()["call_id"]
        with mock.patch.object(speech, "run", side_effect=speech.BadAudio("тишина")):
            worker.step()
        self.assertEqual((db.call_row(two)["status"], db.call_row(two)["attempts"]), ("failed", 1))

    def test_no_talk_is_not_scored(self):
        for n, (turns, why) in enumerate((([("o", "Алло, добрый день")], "слышен только менеджер"), ([("o", "Алло"), ("c", "Не звоните")], "всего 3 слов"))):
            with self.subTest(why), mock.patch.dict(globals(), TURNS=turns):
                row = db.call_row(self.done(f"short-{n}"))
                self.assertEqual((row["status"], row["attempts"]), ("failed", 1))
                self.assertIn(why, row["error"])
                self.assertIsNone(view.result(row["id"]))
                self.assertTrue(view.transcript(row["id"]))

    def test_crashed_call_returns_soon(self):
        self.upload()
        first = db.take()
        with mock.patch.object(db.time, "time", return_value=time.time() + 121):
            self.assertEqual(db.take()["id"], first["id"])

    def test_crashed_worker_lease(self):
        self.upload()
        first = db.take()
        self.assertIsNone(db.take())
        with db.tx() as c:
            c.execute("UPDATE calls SET lease_until=0")
        second = db.take()
        self.assertEqual(first["id"], second["id"])
        with self.assertRaises(RuntimeError):  # старый работник не может записать результат
            db.stage(first, "evaluate")

    def test_llm_down_keeps_speech_then_falls_back(self):
        db.save_settings({"provider": "local"})
        cid = self.upload().json()["call_id"]
        with mock.patch.object(llm, "ask", side_effect=llm.Unavailable("нет связи")):
            worker.step()
            self.assertEqual(db.call_row(cid)["status"], "queued")
            with mock.patch.object(speech, "run", side_effect=AssertionError("распознавание не повторяем")):
                for _ in range(3):
                    with db.tx() as c:
                        c.execute("UPDATE calls SET run_after=0")
                    worker.step()
        r = view.result(cid)
        self.assertEqual((r["provider"], r["needs_review"]), ("rules", True))

    def test_audio_retention(self):
        cid = self.done()
        p = Path(db.call_row(cid)["audio_path"])
        worker.cleanup()
        self.assertTrue(p.exists())
        with db.tx() as c:
            c.execute("UPDATE calls SET updated=0")
        worker.cleanup()
        self.assertFalse(p.exists())
        self.assertIsNotNone(view.result(cid))


class EvaluateTest(Base):
    def test_model_cannot_invent_or_acquit(self):
        turns, au, _ = fake_speech()
        for i, t in enumerate(turns, 1):
            t["id"] = f"T{i}"
        raw = {"steps": [{"id": s["id"], "status": "done", "evidence": ["T99"], "reason": "всё отлично"} for s in evaluate.get_script("default")["steps"]],
               "summary": "", "client_mood": "", "manager_tone": "", "advice": [{"evidence": ["T77"], "advice": "x", "phrase": "y"}]}
        base = evaluate.run(turns, au, "default", "rules")
        with mock.patch.object(llm, "ask", return_value=(raw, "m")):
            ev = evaluate.run(turns, au, "default", "local")
        self.assertEqual(ev["score"], base["score"])  # «выполнено» без существующей реплики не засчитано
        self.assertTrue(all(s["llm"]["status"] == "check" for s in ev["steps"]))
        self.assertEqual((ev["advice"], ev["critical"]), ([], base["critical"]))

    def test_bad_sound_does_not_accuse(self):
        call = [(t["role"], t["text"]) for t in next(d for d in evaluate.data.dialogs() if d["id"] == "D-1047")["turns"]]
        with mock.patch.dict(globals(), TURNS=call):
            turns, au, _ = fake_speech()
        for i, t in enumerate(turns, 1):
            t["id"] = f"T{i}"
        run = lambda **kw: evaluate.run(turns, {**au, **kw}, "default", "rules")
        clean_ = run()
        self.assertIn("miss", {c["verdict"] for c in clean_["critical"]})
        for bad in ({"snr_db": [18.3, 30.0]}, {"stereo": False}):
            ev = run(**bad)
            self.assertEqual({c["verdict"] for c in ev["critical"]}, {"check"})
            self.assertEqual(len(ev["critical"]), len(clean_["critical"]))  # замечание не потеряно
            self.assertFalse({f["verdict"] for f in ev["analysis"]["findings"]} & {"miss", "partial"})
            self.assertTrue(ev["needs_review"])
            self.assertNotIn("критичное нарушение", ev["review_reasons"])

    def test_invented_phrase_is_dropped(self):
        t = [{"role": "o", "text": "Тариф 400, это 1 300 рублей, подключение бесплатное"}, {"role": "c", "text": "А 900?"}]
        for ok in ("Давайте сравним: 1300 рублей подойдёт?", "Для чего вам интернет?", "Для чего вам интернет? Кто им пользуется?"):
            self.assertEqual(evaluate.safe_phrase(ok, t), ok)
        for bad in ("Предлагаю тариф 1100 Мбит/с", "Оформим рассрочку", "Ваш роутер поддерживает гигабит", "Тариф X за Y рублей", "Сделаем за 900", "Роутер мы включаем в комплект.", "Роутер уже в комплекте. Подключаем?"):
            self.assertEqual(evaluate.safe_phrase(bad, t), "", bad)

    def test_mask_for_external(self):
        t = llm.mask("Мой номер +7 921 123-45-67, почта ivan@mail.ru, улица Ленина, дом 5, квартира 12. Тариф 1300 рублей, потом 750.")
        for x in ("921", "ivan@", "Ленина", "12."):
            self.assertNotIn(x, t)
        self.assertIn("1300 рублей, потом 750", t)


class DeliveryTest(Base):
    def setUp(self):
        super().setUp()
        self.got, outer = [], self
        self.code = 200

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                items = [{"id": "z1", "rec": "/a.wav", "m": {"n": "Анна"}, "d": "Продажи"}, {"id": "z2", "rec": None}]
                k = "cursor=2" in self.path
                b = b"RIFF" if self.path.startswith("/a.wav") else json.dumps({"data": {"items": items[1:] if k else items[:1]}, "next": None if k else "2"}).encode()
                outer.auth = self.headers.get("X-Token")
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_POST(self):
                outer.got.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(outer.code); self.send_header("Content-Length", "0"); self.end_headers()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        cfg = {"name": "crm", "base_url": self.base, "auth_header": "X-Token", "auth_env": "T_CRM", "list": {"path": "/list", "from_param": "a", "to_param": "b", "cursor_param": "cursor",
               "items": "data.items", "next": "next"}, "fields": {"external_id": "id", "audio_url": "rec", "manager": "m.n", "dept": "d"}, "depts": {"Продажи": "sales"},
               "result": {"path": "/calls/{external_id}/eval"}}
        p = Path(self.tmp.name) / "crm.json"
        p.write_text(json.dumps(cfg), "utf-8")
        e = mock.patch.dict(os.environ, {"SIGNAL_CRM_CONFIG": str(p), "T_CRM": "tok", "SIGNAL_WEBHOOK_URL": self.base + "/hook", "SIGNAL_WEBHOOK_SECRET": "s"})
        e.start()
        self.addCleanup(e.stop)

    def test_crm_to_crm(self):
        r = crm.poll(crm.load())
        self.assertEqual((r["seen"], r["new"], r["without_recording"], self.auth), (2, 1, 1, "tok"))
        self.assertEqual(crm.poll(crm.load())["new"], 0)
        worker.step()
        self.assertEqual(worker.deliver(), 1)
        self.assertEqual({p for p, _, _ in self.got}, {"/calls/z1/eval", "/hook"})
        _, hd, raw = next(x for x in self.got if x[0] == "/hook")
        self.assertEqual(net.sign("s", raw, int(hd["X-Signal-Timestamp"]))["X-Signal-Signature"], hd["X-Signal-Signature"])
        self.assertEqual(json.loads(raw)["result"]["dept"], "sales")
        self.assertEqual(worker.deliver(), 0)

    def test_failed_delivery_retries_later(self):
        self.done("m-1")
        self.code = 500
        self.assertEqual(worker.deliver(), 0)
        self.assertEqual(worker.deliver(), 0)  # пауза перед повтором
        self.assertEqual(len(self.got), 1)
        self.code = 200
        with db.tx() as c:
            c.execute("UPDATE outbox SET run_after=0")
        self.assertEqual(worker.deliver(), 1)


class CleanTest(unittest.TestCase):
    def test_length_snr_and_missing_model(self):
        import numpy as np
        rng = np.random.default_rng(0)
        x = (rng.standard_normal(16000 * 4) * .001).astype("float32")
        self.assertLess(clean.snr_db(x), 5)
        x[16000:32000] += .3 * np.sin(np.arange(16000) / 5)
        self.assertGreater(clean.snr_db(x), 30)
        self.assertEqual(len(clean.clean(x, "off")[0]), len(x))
        if clean.available("gtcrn"):
            self.assertEqual(clean.clean(x, "gtcrn", .5)[1].shape, x.shape)


if __name__ == "__main__":
    unittest.main()

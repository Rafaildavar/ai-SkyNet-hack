"""Сервис без тяжёлых моделей: приём, очередь, оценка, события, доступ. Речевой этап подменён, остальное настоящее."""
import base64
import json
import math
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import httpx
import numpy as np
from fastapi.testclient import TestClient

from signal_service import api, arbiter, clean, config, crm, db, evaluate, feedback, fuse, llm, net, speech, view, who, worker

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
        self.assertEqual(self.http.put("/v1/admin/settings", headers=a, json={"tone": "local"}).status_code, 422)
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
        self.assertEqual((r["provider"], r["confidence"]), ("rules", "низкая"))

    def spin(self, n=4):
        for _ in range(n):
            with db.tx() as c:
                c.execute("UPDATE calls SET run_after=0 WHERE status='queued'")
            worker.step()

    def test_long_outage_heals_without_people(self):
        cid, bad = self.upload().json()["call_id"], self.upload("c-2").json()["call_id"]
        with mock.patch.object(speech, "run", side_effect=OSError):
            self.spin(8)
        with db.tx() as c:
            c.execute("UPDATE calls SET run_after=0 WHERE id=?", (bad,))  # неисправимая запись
        self.assertEqual({db.call_row(x)["status"] for x in (cid, bad)}, {"failed"})
        worker.heal()
        self.assertEqual(db.call_row(cid)["status"], "failed")  # час ещё не прошёл
        later = time.time() + db.SLOW + 1
        with mock.patch.object(db.time, "time", return_value=later):
            worker.heal()
            with mock.patch.object(speech, "run", side_effect=OSError):
                worker.step()  # узел всё ещё лежит: одна попытка и снова ждём час, второго события о сбое нет
        self.assertEqual(db.call_row(cid)["status"], "failed")
        with mock.patch.object(db.time, "time", return_value=later + db.SLOW + 1):
            worker.heal()
            worker.step()
        self.assertEqual((db.call_row(cid)["status"], db.call_row(bad)["status"]), ("done", "failed"))
        with db.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM outbox WHERE event='call.failed' AND call_id=?", (cid,)).fetchone()[0], 1)
            c.execute("UPDATE calls SET status='failed', run_after=1, attempts=4, created=0 WHERE id=?", (cid,))
        worker.heal()
        with db.tx() as c:
            c.execute("DELETE FROM audio")
        with mock.patch.object(speech, "run", side_effect=OSError):
            worker.step()
        self.assertEqual(db.call_row(cid)["run_after"], 0)  # старше трёх суток: больше не пробуем

    def test_score_without_llm_is_redone_when_llm_returns(self):
        db.save_settings({"provider": "local"})
        cid = self.upload().json()["call_id"]
        with mock.patch.object(llm, "ask", side_effect=llm.Unavailable("нет связи")):
            self.spin()
            self.assertEqual(db.without_llm(), [cid])
            with mock.patch.object(llm, "alive", return_value=False):
                worker.heal()
            self.assertEqual(db.call_row(cid)["status"], "done")
        answer = {"steps": [{"id": f"S{i}", "status": "done", "evidence": ["T1"]} for i in range(1, 10)], "items": [], "summary": "ок", "client_mood": "ровно", "manager_tone": "ровно", "advice": []}
        with mock.patch.object(llm, "alive", return_value=True), mock.patch.object(llm, "ask", return_value=(answer, "m")):
            worker.heal()
            self.assertTrue(worker.step())
        self.assertEqual((view.result(cid)["provider"], db.without_llm()), ("local", []))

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
        same = [{"role": t["role"], "text": t["text"]} for t in turns]
        run = lambda provider="rules", **kw: evaluate.run(turns, {**au, **kw}, "default", provider)
        clean_ = run()
        self.assertIn("miss", {c["verdict"] for c in clean_["critical"]})
        for bad in ({"snr_db": [18.3, 30.0]}, {"stereo": False}):  # второго мнения нет: не обвиняем, а выводим из оценки
            ev = run(**bad)
            self.assertEqual(ev["critical"], [])
            self.assertTrue({c["criterion"] for c in clean_["critical"]} <= {u["criterion"] for u in ev["unrated"]})
        ev = run(snr_db=[18.3, 30.0], alts=[same, same, same])  # все прослушивания сошлись — нарушение подтверждено без человека
        self.assertEqual({c["criterion"] for c in ev["critical"]}, {c["criterion"] for c in clean_["critical"]})
        for ev in (clean_, ev):
            self.assertFalse([f for f in ev["analysis"]["findings"] if f["verdict"] == "check"])
            self.assertNotIn("needs_review", ev)

    def test_arbiter_decides_between_hearings(self):
        f = {"criterion": "C5", "verdict": "miss"}
        bad, ok = {"C5": "miss"}, {"C5": "ok"}
        for heard, clear, stereo, said, want in (
                ([], True, True, None, "miss"), ([], True, True, "violation", "miss"), ([], True, True, "misheard", None), ([], True, True, "fine", "miss"), ([ok, bad], False, True, "misheard", "ok"), ([bad, bad, bad], False, True, None, "miss"), ([bad, bad, bad], False, False, None, None),
                ([bad, bad, ok], False, True, "violation", None), ([bad, bad], False, False, "violation", "miss"), ([bad, bad], False, False, "fine", None), ([ok, ok, bad], False, True, None, "ok"), ([bad, bad, bad], False, True, "fine", "miss"), ([bad, bad, bad], False, True, "misheard", None), ([bad, ok], False, True, "fine", None),
                ([bad, ok], False, True, "unclear", None), ([], False, True, "violation", "miss")):
            self.assertEqual(arbiter.decide(f, heard, clear, stereo, said)[0], want, (heard, clear, stereo, said))
        self.assertEqual(arbiter.decide({**f, "verdict": "check"}, [], True, True, "violation")[0], "partial")
        self.assertIsNone(arbiter.decide({**f, "verdict": "check"}, [], True, True, None)[0])
        self.assertEqual(arbiter.decide({**f, "verdict": "check"}, [ok, ok], False, True, "fine")[0], "ok")
        self.assertIsNone(arbiter.decide({**f, "verdict": "check"}, [ok, bad, bad], False, True, "fine")[0])

    def test_critical_violation_needs_second_opinion_on_clean_audio(self):
        au = {"snr_db": [40.0, 40.0], "stereo": True}
        base = lambda: {"findings": [{"id": "F1", "criterion": "C4", "verdict": "miss", "title": "Т", "reasoning": "", "confidence": "высокая"}]}
        for said, want in (("violation", ["miss"]), ("unclear", ["miss"]), ("fine", ["miss"]), ("misheard", [])):
            with mock.patch.object(arbiter, "ask", return_value={"F1": {"verdict": said, "reason": ""}}) as ask:
                arbiter.settle(b := base(), [], [], au, "local", {}, False)
            self.assertEqual(ask.call_count, 1)
            self.assertEqual([f["verdict"] for f in b["findings"]], want)
            self.assertEqual([u["criterion"] for u in b["unrated"]], [] if want else ["C4"])

    def test_invented_phrase_is_dropped(self):
        t = [{"role": "o", "text": "Тариф 400, это 1 300 рублей, подключение бесплатное"}, {"role": "c", "text": "А 900?"}]
        for ok in ("Давайте сравним: 1300 рублей подойдёт?", "Для чего вам интернет?", "Для чего вам интернет? Кто им пользуется?"):
            self.assertEqual(evaluate.safe_phrase(ok, t), ok)
        for bad in ("Предлагаю тариф 1100 Мбит/с", "Оформим рассрочку", "Ваш роутер поддерживает гигабит", "Тариф X за Y рублей", "Сделаем за 900", "Роутер мы включаем в комплект.", "Роутер уже в комплекте. Подключаем?"):
            self.assertEqual(evaluate.safe_phrase(bad, t), "", bad)

    def test_endless_answer_gets_second_try(self):
        sent = []

        def post(url, json, **_):
            sent.append(json["options"])
            return mock.Mock(json=lambda: {"message": {"content": '{"a": "без конца' if len(sent) % 2 else '{"a": 1}'}})
        with mock.patch.object(llm.httpx, "post", post):
            self.assertEqual(llm.ask("local", "", "", {})[0], {"a": 1})
        self.assertTrue(all(o["num_predict"] == llm.MAX_TOKENS for o in sent))
        self.assertNotEqual(sent[0]["seed"], sent[1]["seed"])
        with mock.patch.object(llm.httpx, "post", return_value=mock.Mock(json=lambda: {"message": {"content": "{"}})), self.assertRaises(llm.Unavailable):
            llm.ask("local", "", "", {})

    def test_mask_for_external(self):
        t = llm.mask("Мой номер +7 921 123-45-67, почта ivan@mail.ru, улица Ленина, дом 5, квартира 12. Тариф 1300 рублей, потом 750.")
        for x in ("921", "ivan@", "Ленина", "12."):
            self.assertNotIn(x, t)
        self.assertIn("1300 рублей, потом 750", t)


class FeedbackTest(Base):
    def call(self, ext, *replies):
        with mock.patch.dict(globals(), TURNS=[*TURNS, *replies]):
            return self.done(ext, started_at=f"2026-12-{10 + int(ext)}T10:00:00Z")

    def test_feedback_reaches_manager_without_review(self):
        cid = self.call("1")
        f = self.http.get(f"/v1/calls/{cid}/feedback", headers=self.h["read"]).json()
        said = {t["text"] for _, t in enumerate(view.transcript(cid))}
        self.assertTrue(f["improve"] and f["good"] and len(f["improve"]) <= feedback.LIMIT)
        for x in [*f["good"], *f["improve"]]:
            self.assertTrue(x["quote"] is None or x["quote"]["text"] in said)
        self.assertIn(f["improve"][0]["title"], f["text"])
        self.assertEqual(view.result(cid)["feedback"], f)  # тем же событием уходит в CRM

    def test_next_calls_show_fixed_and_repeated(self):
        visit, bye = ("o", "Мастер приедет завтра с 10 до 12, удобно?"), ("c", "Да, удобно.")
        self.call("1"), self.call("2")
        st = lambda: {t["key"]: t["state"] for t in self.http.get("/v1/managers/feedback", params={"manager": "Марина К."}, headers=self.h["read"]).json()["topics"]}
        self.assertEqual(st()["S8"], "повторяется")
        self.call("3", visit, bye), self.call("4", visit, bye)
        self.assertEqual(st()["S8"], "исправлено")
        self.assertEqual(self.http.get("/v1/managers/feedback", headers=self.h["read"]).status_code, 422)


class HearingTest(unittest.TestCase):
    A, B = [[{"start": 0, "end": 1, "text": "добрый день"}], []], [[{"start": 0, "end": 1, "text": "добрый вечер"}], []]
    text = staticmethod(lambda hs: [" ".join(w[2] for c in h for w in c) for h in hs])

    def test_noisy_text_comes_from_the_lead_model(self):
        """Текст — у модели для плохого звука на исходном звуке, остальные три прослушивания остаются свидетелями."""
        asked = []

        def hear(kind, model=None):
            asked.append((kind, model))
            return self.B if model else self.A
        self.assertEqual(self.text(speech.ensemble(self.A, hear)), ["добрый вечер", "добрый вечер", "добрый день", "добрый день"])
        self.assertEqual(asked, [("raw", speech.LEAD), ("clean", speech.LEAD), ("raw", None)])

    def test_lost_question_mark(self):
        """Потерянный знак вопроса возвращается только коротким фразам: иначе у клиента появились бы вопросы, которых он не задавал."""
        def ask(text, gap=0.0):
            t, out = 0.0, []
            for w in text.split():
                out.append((t, t + .3, w.replace("|", "")))
                t += .3 + (2 if "|" in w else gap)
            return " ".join(w for *_, w in fuse.questions(out))
        self.assertEqual(ask("Ну ладно. А когда| Спасибо."), "Ну ладно. А когда? Спасибо.")
        self.assertEqual(ask("Андрей, ну всё-таки сколько потом скажите."), "Андрей, ну всё-таки сколько потом скажите?")
        for x in ("Когда включаю роутер, интернет пропадает.", "Когда я включаю роутер на кухне интернет пропадает.", "Мастер скажет когда.", "Почему?"):
            self.assertEqual(ask(x), x)

    def test_glued_numbers(self):
        self.assertEqual(fuse.repair("тариф хочу Skynet 1540 рублей"), "тариф хочу СкайНэт 1000 за 540 рублей")
        for x in ("адаптер 16000 рублей", "заявка 14502", "СкайНэт 1300 рублей"):
            self.assertEqual(fuse.repair(x), x)

    def test_mono_roles_by_vote(self):
        import numpy as np
        chan = [[{"start": 0, "end": 2, "text": "Добрый день. Какой адрес?"}, {"start": 4, "end": 5, "text": "Лесная, 8."}], [{"start": 2.2, "end": 3, "text": "Здравствуйте."}]]
        ans = {"1": "М", "2": "М", "3": "К", "4": "К"}  # голос отдал адрес менеджеру, оба прохода модели — клиенту
        with mock.patch.object(llm, "ask", return_value=(ans, "m")):
            new, _, spk, other = speech.audio.respeak(chan, ["o", "c"], np.ones(300, bool), lambda w: list(zip(p := who.cut(w), who.assign(p, "local"))))
        self.assertEqual([x["text"] for x in new[1]], ["Здравствуйте.", "Лесная, 8."])
        self.assertEqual([x["text"] for x in other[1]], ["Здравствуйте."])  # адрес спорный: у свидетеля он остался менеджеру
        self.assertEqual([[x["text"] for x in c] for c in speech.audio.resplit([[{"start": 0, "end": 5, "text": "а б в г д"}], []], spk)], [["а б"], ["в г д"]])
        with mock.patch.object(llm, "ask", side_effect=llm.Unavailable("нет")):
            self.assertIsNone(who.assign([{"text": "а", "voice": "o"}], "local"))
        self.assertIsNone(who.assign([{"text": "а", "voice": "o"}], "rules"))

    def test_arbiter_answer_is_limited(self):
        """Предел ответа зависит от числа вопросов: зациклившаяся модель не держит звонок минутами."""
        f = {"id": "F1", "criterion": "C3", "title": "т", "reasoning": "р"}
        sent = []

        def post(url, **kw):
            sent.append(kw["json"]["options"]["num_predict"])
            return httpx.Response(200, json={"message": {"content": '{"items": []}'}}, request=httpx.Request("POST", url))
        with mock.patch.object(llm, "providers", lambda: {"local": {"kind": "ollama", "url": "http://x", "model": "m"}}), mock.patch.object(httpx, "post", post):
            arbiter.ask("local", [f], [], [], {"C3": "правило"})
            arbiter.ask("local", [{**f, "id": f"F{i}"} for i in range(20)], [], [], {"C3": "правило"})
        self.assertEqual(sent, [500, llm.MAX_TOKENS])

    def test_mono_speaker_needs_a_pause(self):
        """Без пауз с обеих сторон говорит тот же человек. Короткий ответ поверх речи остаётся у собеседника."""
        def roles(text, gap):
            parts = [{"start": 0, "end": 2, "text": "Тариф остаётся.", "voice": "o"}, {"start": 2 + gap, "end": 3, "text": text, "voice": "o"},
                     {"start": 3 + gap, "end": 5, "text": "Для активации нужно 2300 рублей.", "voice": "o"},
                     {"start": 6, "end": 7, "text": "Понятно.", "voice": "c"}]
            with mock.patch.object(llm, "ask", return_value=({"1": "М", "2": "К", "3": "М", "4": "К"}, "m")):
                return "".join(who.assign(parts, "local"))
        self.assertEqual([roles("Хочу СкайНэт 400.", 0), roles("Хочу СкайНэт 400.", .5), roles("Да, помню.", 0)], ["oooc", "ococ", "ococ"])

    def test_second_model_failure_is_not_fatal(self):
        def hear(kind, model=None):
            if model:
                raise RuntimeError
            return self.A
        self.assertEqual(self.text(speech.ensemble(self.A, hear)), ["добрый день", "добрый день"])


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


class Tone(unittest.TestCase):
    """Вторая модель интонации: протокол vLLM, согласие моделей, отказ сервера, запрет внешних провайдеров."""
    ONE = {"name": "ear", "kind": "openai", "url": "http://127.0.0.1:9/v1", "model": "m", "audio": True, "external": False}
    OWN = {"angry": .9, "neutral": .06, "positive": .02, "sad": .02}

    def answer(self, text, top=()):
        from signal_service import tone
        seen = []

        def post(url, **kw):
            seen.append((url, kw["json"]))
            body = {"choices": [{"message": {"content": text}, "logprobs": {"content": [{"top_logprobs": [{"token": t, "logprob": math.log(v)} for t, v in top]}]} if top else None}]}
            return httpx.Response(200, json=body, request=httpx.Request("POST", url))
        return tone, seen, post

    def test_word_and_probabilities(self):
        tone, seen, post = self.answer("Злость.", [("зл", .7), ("ней", .2), ("Да", .1)])
        with mock.patch.object(llm, "providers", lambda: {"ear": self.ONE}), mock.patch.object(httpx, "post", post):
            p = tone.listen("ear", np.zeros(32000, np.float32))
        self.assertAlmostEqual(p["angry"], .7 / .9, 3)
        self.assertEqual(p["sad"], 0)
        url, body = seen[0]
        self.assertTrue(url.endswith("/v1/chat/completions"))
        wav = base64.b64decode(body["messages"][0]["content"][0]["input_audio"]["data"])
        self.assertEqual(wav[:4], b"RIFF")

    def test_manager_is_blamed_only_when_both_agree(self):
        from signal_service import tone
        calm = {"angry": .05, "neutral": .85, "positive": .05, "sad": .05}
        self.assertLess(tone.judge("o", self.OWN, calm)["angry"], .5)
        self.assertGreaterEqual(tone.judge("o", self.OWN, {**calm, "angry": .85, "neutral": .05})["angry"], .5)
        self.assertGreaterEqual(tone.judge("c", {**calm, "angry": .3, "neutral": .6}, {**calm, "angry": .85, "neutral": .05})["angry"], .5)
        self.assertAlmostEqual(sum(tone.judge("o", self.OWN, calm).values()), 1, 2)

    def test_outburst_late_in_a_long_turn(self):
        audio = speech.audio
        calm, burst = {"angry": .02, "neutral": .9, "positive": .05, "sad": .03}, {"angry": .8, "neutral": .1, "positive": .05, "sad": .05}
        self.assertEqual(len(audio.pieces(np.zeros(16000 * 11))), 1)
        parts = audio.pieces(np.zeros(16000 * 30))
        self.assertEqual((len(parts), sum(map(len, parts))), (4, 16000 * 30))
        self.assertEqual(audio.strongest([calm, calm, burst]), burst)
        self.assertLess(audio.strongest([calm, {**calm, "angry": .4}])["angry"], .5)
        loud = np.concatenate([np.zeros(16000 * 20), np.ones(16000 * 5)]).astype(np.float32)
        with mock.patch.object(audio, "emo_available", lambda: True), mock.patch.object(audio, "emotion_piece", lambda s: burst if s.max() > .5 else calm):
            self.assertEqual(audio.emotion(loud), burst)

    def test_second_head_is_blended(self):
        """Две головы вместе: уверенность одной не перевешивает явное несогласие другой, сумма вероятностей — единица."""
        audio = speech.audio
        own = {"angry": .6, "neutral": .38, "positive": .01, "sad": .01}
        for other, angry in (({"angry": .02, "neutral": .96, "positive": .01, "sad": .01}, False), ({"angry": .8, "neutral": .18, "positive": .01, "sad": .01}, True)):
            with mock.patch.object(audio, "emotion_embed", lambda s: (np.zeros(4), own)), mock.patch.object(audio, "emotion_head", lambda: None), \
                    mock.patch.object(audio, "tone_head", lambda: {"есть": 1}), mock.patch.object(audio, "tone_layers", lambda s: None), mock.patch.object(audio, "tone_probs", lambda f: other):
                p = audio.emotion_piece(np.zeros(16000))
            self.assertEqual(p["angry"] >= .5, angry)
            self.assertAlmostEqual(sum(p.values()), 1, 2)

    def test_refusal_is_not_a_failure(self):
        """На брань модель может ответить отказом. Эта реплика остаётся с прежней оценкой, следующие спрашиваются как обычно."""
        tone, seen, post = self.answer("Я не могу обсуждать оскорбления")
        with mock.patch.object(llm, "providers", lambda: {"ear": self.ONE}), mock.patch.object(httpx, "post", post):
            s = tone.Second("ear")
            for _ in range(2):
                self.assertEqual(s("c", np.zeros(32000, np.float32), self.OWN), self.OWN)
        self.assertEqual((len(seen), s.down), (2, None))

    def test_dead_server_is_asked_once(self):
        tone, _, _ = self.answer("")
        calls = []

        def post(url, **kw):
            calls.append(url)
            raise httpx.ConnectError("нет")
        with mock.patch.object(llm, "providers", lambda: {"ear": self.ONE}), mock.patch.object(httpx, "post", post):
            s = tone.Second("ear")
            for _ in range(5):
                self.assertEqual(s("o", np.zeros(32000, np.float32), self.OWN), self.OWN)
        self.assertEqual(len(calls), 1)
        self.assertTrue(s.down)

    def test_voice_never_leaves_to_external_provider(self):
        tone, seen, post = self.answer("Злость")
        with mock.patch.object(llm, "providers", lambda: {"ear": {**self.ONE, "external": True}}), mock.patch.object(httpx, "post", post):
            self.assertEqual(tone.ready(), [])
            with self.assertRaises(llm.Unavailable):
                tone.listen("ear", np.zeros(32000, np.float32))
        self.assertEqual(seen, [])

if __name__ == "__main__":
    unittest.main()

"""Сквозные тесты с эмуляцией внешних моделей: LLM (OpenAI-совместимый сервер), распознавание речи,
GigaAM-Emo, SMTP и весь HTTP-API. Работают без сети, без torch и без весов моделей.

Запуск: python -m unittest discover tests
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from signal_review import audio, client, competency, data, llm, meta, nlp, script


# ---------- поддельная LLM ----------

class FakeLLM(BaseHTTPRequestHandler):
    """Отвечает как OpenAI /chat/completions. Режим задаёт класс: ok, think, garbage, error."""
    mode = "ok"
    calls = 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        FakeLLM.calls += 1
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["messages"][-1]["content"], "пустой промпт"
        if FakeLLM.mode == "error":
            self.send_response(500)
            self.end_headers()
            return
        content = {"ok": '{"topic": "Дорогой тариф", "confidence": 0.91, "about": "Клиент спрашивает цену после акции."}',
                   "think": '<think>{"topic": "Другое"} рассуждаю…</think>\n{"topic": "Отключение и расторжение", "confidence": 0.8, "about": "Хочет расторгнуть договор",}',
                   "garbage": "Извините, не могу ответить",
                   "offlist": '{"topic": "Погода", "confidence": 0.99}'}[FakeLLM.mode]
        out = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class LLMEmulationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLLM)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def run_mode(self, mode, dialog="D-1042"):
        FakeLLM.mode = mode
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(llm, "CACHE", Path(tmp)), \
                mock.patch.dict(os.environ, {"LLM_BASE_URL": self.url, "LLM_MODEL": "fake", "LLM_TIMEOUT": "5"}):
            d = next(x for x in data.dialogs() if x["id"] == dialog)
            return meta.analyze(d, "hybrid"), meta.analyze(d, "local")

    def test_topic_from_llm_verdicts_from_rules(self):
        hyb, loc = self.run_mode("ok")
        self.assertEqual((hyb["mode"], hyb["topic"], hyb["topicModel"]), ("hybrid", "Дорогой тариф", "LLM"))
        self.assertEqual(hyb["client"]["goalLLM"], "Клиент спрашивает цену после акции.")
        self.assertEqual([(f["criterion"], f["verdict"]) for f in hyb["findings"]], [(f["criterion"], f["verdict"]) for f in loc["findings"]])
        self.assertEqual(hyb["competencies"]["avg"], loc["competencies"]["avg"])

    def test_thinking_model_and_trailing_comma(self):
        hyb, _ = self.run_mode("think")
        self.assertEqual(hyb["topic"], "Отключение и расторжение")  # <think>…</think> отброшен, висячая запятая починена

    def test_garbage_and_http_error_fall_back_to_ml(self):
        for mode in ("garbage", "error"):
            hyb, loc = self.run_mode(mode)
            self.assertEqual(hyb["mode"], "local", mode)
            self.assertEqual(hyb["topic"], loc["topic"], mode)
            self.assertTrue(any("LLM недоступна" in n for n in hyb["notes"]), mode)

    def test_topic_outside_list_is_ignored(self):
        hyb, loc = self.run_mode("offlist")
        self.assertEqual(hyb["topic"], loc["topic"])

    def test_cache_reused_and_keyed_by_provider(self):
        FakeLLM.mode = "ok"
        d = next(x for x in data.dialogs() if x["id"] == "D-1047")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(llm, "CACHE", Path(tmp)):
            with mock.patch.dict(os.environ, {"LLM_BASE_URL": self.url, "LLM_MODEL": "fake"}):
                n0 = FakeLLM.calls
                meta.analyze(d, "hybrid")
                meta.analyze(d, "hybrid")
                self.assertEqual(FakeLLM.calls - n0, 1)  # второй разбор — из кэша
            with mock.patch.dict(os.environ, {"LLM_BASE_URL": self.url + "/", "LLM_MODEL": "fake"}):
                meta.analyze(d, "hybrid")
                self.assertEqual(FakeLLM.calls - n0, 2)  # другой адрес провайдера — новый запрос


# ---------- поддельные распознавание речи и эмоции ----------

def synth_stereo(path: str, plan: list[tuple[int, float, float, float]]) -> None:
    """Стерео-WAV 16 кГц: (канал, начало, конец, частота тона) — «речь» с огибающей слогов."""
    from scipy.io import wavfile
    sr, dur = audio.SR, max(e for _, _, e, _ in plan) + 1.0
    x = np.zeros((int(sr * dur), 2), np.float32)
    rng = np.random.default_rng(0)
    for ch, a, b, f0 in plan:
        t = np.arange(int(sr * (b - a))) / sr
        sig = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 6)) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t))
        x[int(sr * a):int(sr * a) + len(t), ch] += 0.25 * sig
    x += 0.002 * rng.standard_normal(x.shape).astype(np.float32)
    wavfile.write(path, sr, (x * 32767).astype(np.int16))


PLAN = [(1, 0.5, 3.5, 125), (0, 4.0, 6.0, 240), (1, 6.5, 11.0, 125), (0, 11.5, 14.5, 240), (1, 15.0, 18.0, 125), (0, 18.5, 20.0, 240)]
TEXTS = {(1, 0): "Добрый день, компания SkyNet, меня зовут Олег. Анна, верно?",
         (0, 1): "Да, здравствуйте.",
         (1, 2): "Звоним по вашей заявке. Тариф «Хочу СкайНэт 100», по акции 325 рублей, после акции 750 рублей.",
         (0, 3): "Третий день без интернета! Сколько можно? Это безобразие!",
         (1, 4): "Понимаю ваше раздражение. Мастер приедет завтра с 10 до 12, я сам проверю заявку.",
         (0, 5): "Ладно, жду."}


def fake_transcribe_channels(x, masks):
    """Распознавание: текст каждой «фразы» плана в её канал, с таймкодами плана."""
    out = [[], []]
    for i, (ch, a, b, _) in enumerate(PLAN):
        out[ch].append({"start": a, "end": b, "text": TEXTS[(ch, i)]})
    return out


def fake_emotion(seg):
    """GigaAM-Emo: «злость» на высоком тоне с громкой огибающей — только для реплики клиента в 11,5–14,5 с."""
    return {"angry": 0.0, "sad": 0.0, "neutral": 1.0, "positive": 0.0}


class AudioEmulationTest(unittest.TestCase):
    def process(self, emo=fake_emotion):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "call.wav")
            synth_stereo(p, PLAN)
            with mock.patch.object(audio, "available", return_value={"ffmpeg": True, "asr": "mock-asr"}), \
                    mock.patch.object(audio, "transcribe_channels", fake_transcribe_channels), \
                    mock.patch.object(audio, "emotion", emo):
                return audio.process(p)

    def test_roles_order_and_features(self):
        r = self.process()
        self.assertTrue(r["audio"]["stereo"])
        self.assertEqual([t["role"] for t in r["turns"]], ["o", "c", "o", "c", "o", "c"])  # оператор — канал с «SkyNet»
        self.assertEqual(len(r["audio"]["features"]), 6)
        f0 = [f["f0"] for f in r["audio"]["features"]]
        self.assertTrue(all(abs(v - 125) < 15 for v in f0[0::2]) and all(abs(v - 240) < 25 for v in f0[1::2]), f0)

    def test_angry_client_from_emotion_model_reaches_review(self):
        def emo(seg):  # злость в сегменте клиента с жалобой: узнаём по длине (3 с)
            return {"angry": 0.9, "sad": 0.0, "neutral": 0.1, "positive": 0.0} if 2.8 * audio.SR < len(seg) < 3.2 * audio.SR and seg.std() > 0 else fake_emotion(seg)
        r = self.process(emo)
        turns = data.prepare_turns(r["turns"])
        res = meta.analyze({"id": "mock", "turns": turns, "audio": r["audio"]}, "local")
        st = {s["turn"]: s for s in res["client"]["states"]}
        self.assertEqual(st["T4"]["state"], "раздражён")
        k11 = next(c for c in res["competencies"]["items"] if c["id"] == "K11")
        self.assertIsNotNone(k11["score"])  # клиент давил — стрессоустойчивость оценивается
        self.assertTrue(any("конкретным шагом" in p["text"] for p in k11["pos"]))
        self.assertEqual(res["script"]["steps"][7]["status"], "done")  # S8: «завтра с 10 до 12»

    def test_angry_operator_voice_lowers_k10(self):
        def emo(seg):
            return {"angry": 0.8, "sad": 0, "neutral": 0.2, "positive": 0} if 4.3 * audio.SR < len(seg) < 4.7 * audio.SR else fake_emotion(seg)
        r = self.process(emo)
        res = meta.analyze({"id": "mock", "turns": data.prepare_turns(r["turns"]), "audio": r["audio"]}, "local")
        ov = res["client"]["operatorVoice"]
        self.assertIn("раздражение", ov["label"])
        k10 = next(c for c in res["competencies"]["items"] if c["id"] == "K10")
        self.assertTrue(any("раздражение" in n["text"] for n in k10["neg"]))


# ---------- весь HTTP-API ----------

class APITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main
        cls.main = main
        cls.tmp = tempfile.TemporaryDirectory()
        cls.p = mock.patch.object(main, "REVIEWS", Path(cls.tmp.name))
        cls.p.start()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.token = "test-rop"
        main.auth._sessions[cls.token] = {"login": "t", "name": "Тест", "role": "rop", "dept": "Отдел продаж", "person": None}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.p.stop()
        cls.tmp.cleanup()

    def req(self, path, body=None, headers=None, raw=None):
        data_ = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(self.base + path, data=data_, headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.token}", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_calls_are_not_public(self):
        no = {"Authorization": ""}
        self.assertEqual([self.req(p, headers=no)[0] for p in ("/api/data", "/api/reviews")], [401, 401])
        for p in ("/api/analyze", "/api/reviews", "/api/transcribe", "/api/send-mail"):
            self.assertEqual(self.req(p, {"id": "x"}, headers=no)[0], 401, p)

    def test_data_and_analyze(self):
        code, d = self.req("/api/data")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(d["dialogs"]), 7)
        self.assertEqual(len(d["team"]["calls"]), 729)
        code, r = self.req("/api/analyze", {"dialogId": "D-2001", "mode": "local"})
        self.assertEqual((code, r["client"]["outcome"]["code"]), (200, "connect"))
        code, r = self.req("/api/analyze", {"turns": [{"role": "o", "text": "SkyNet, здравствуйте!"}, {"role": "c", "text": "Сколько стоит роутер?"},
                                                      {"role": "o", "text": "Cudy WR3000 стоит 3500 рублей."}], "mode": "local"})
        self.assertEqual(code, 200)
        self.assertTrue(any(f["criterion"] == "C3" and f["verdict"] == "ok" for f in r["findings"]))
        self.assertEqual(self.req("/api/analyze", {"turns": [{"role": "o", "text": "x"}]})[0], 400)
        self.assertEqual(self.req("/api/analyze", {"dialogId": "нет", "mode": "local"})[0], 404)
        self.assertEqual(self.req("/api/analyze", {"dialogId": "D-2001", "mode": "чужой"})[0], 400)

    def test_reviews_save_list_and_broken_file(self):
        self.assertEqual(self.req("/api/reviews", {"id": "../../etc"})[0], 400)  # обход пути
        self.assertEqual(self.req("/api/reviews", {"id": "R-1", "title": "тест"})[0], 200)
        (Path(self.tmp.name) / "broken.json").write_text("{недописан", "utf-8")
        code, lst = self.req("/api/reviews")
        self.assertEqual(code, 200)
        self.assertEqual([x["id"] for x in lst], ["R-1"])

    def test_transcribe_validation_and_mocked_audio(self):
        with mock.patch.object(self.main.audio, "available", return_value={"ffmpeg": True, "asr": "mock"}):
            self.assertEqual(self.req("/api/transcribe", raw=b"")[0], 400)
            fake = {"turns": [{"role": "o", "text": "Привет", "start": 0, "end": 1}], "audio": {"stereo": True}}
            with mock.patch.object(self.main.audio, "process", return_value=fake):
                code, r = self.req("/api/transcribe", raw=b"RIFF....", headers={"X-Filename": "../../evil.sh"})
            self.assertEqual((code, r["turns"][0]["text"]), (200, "Привет"))
        with mock.patch.object(self.main.audio, "available", return_value={"ffmpeg": True, "asr": None}):
            self.assertEqual(self.req("/api/transcribe", raw=b"x")[0], 400)

    def test_send_mail_mocked_smtp_and_guards(self):
        env = {"SMTP_HOST": "smtp.test", "SMTP_PORT": "465", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "rop@example.com"}
        sent = []

        class FakeSMTP:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def login(self, u, p): assert (u, p) == ("u", "p")
            def send_message(self, m): sent.append(m)

        with mock.patch.dict(os.environ, env), mock.patch.object(self.main.smtplib, "SMTP_SSL", FakeSMTP):
            ok = {"to": "igor@example.com", "subject": "Разбор недели", "body": "Текст", "fromName": "Ирина"}
            self.assertEqual(self.req("/api/send-mail", ok)[0], 200)
            self.assertEqual((sent[0]["To"], "Ирина" in str(sent[0]["From"])), ("igor@example.com", True))
            self.assertEqual(self.req("/api/send-mail", {**ok, "to": "не-адрес"})[0], 400)
            self.assertEqual(self.req("/api/send-mail", {**ok, "subject": "x\nBcc: all@corp"})[0], 500)  # заголовки не внедрить
            with mock.patch.object(self.main.Handler, "mail_allowed", return_value=False):
                self.assertEqual(self.req("/api/send-mail", ok)[0], 403)  # не с этого компьютера и без токена
        self.assertEqual(len(sent), 1)


# ---------- понимание текста: узлы по отдельности ----------

class TextNodesTest(unittest.TestCase):
    def test_price_numbers_context(self):
        self.assertEqual(nlp.amounts("Стоимость такой акции составляет 1300, это на 4 месяца"), [1300])
        self.assertEqual(nlp.amounts("Оформил заявку 4471, мастер позвонит"), [])
        self.assertEqual(nlp.amounts("Тариф «Хочу СкайНэт 400», для активации 2300 рублей"), [2300])
        self.assertEqual(nlp.amounts("100 мегабит, по 325 рублей"), [325])
        self.assertEqual(nlp.price_numbers("наша модель — это 3 500", asked=True), [3500])

    def test_offered_speeds(self):
        self.assertEqual(competency.offered([{"role": "o", "text": "Для вас «Хочу СкайНэт 1000» за 540"}]), {1000})
        self.assertEqual(competency.offered([{"role": "o", "text": "Если порты на 100 Мбит/с, роутер урежет скорость"}]), set())

    def test_objection_types(self):
        cases = {"Это дорого, у Ростелекома дешевле": {"price", "competitor"}, "Я подумаю и перезвоню": {"think"},
                 "Хочу расторгнуть договор": {"cancel"}, "Опять не работает интернет, сколько можно!": {"anger"}}
        for text, expected in cases.items():
            turns = data.prepare_turns([{"role": "o", "text": "SkyNet, здравствуйте"}, {"role": "c", "text": text}])
            got = {s["objection"] for s in client.turn_states(turns, None)} - {None}
            self.assertTrue(got & expected, f"{text}: {got}")

    def test_script_greeting_steps(self):
        st = lambda op: {s["id"]: s["status"] for s in script.run(data.prepare_turns([{"role": "o", "text": op}, {"role": "c", "text": "Да"}]))}["S1"]
        self.assertEqual(st("Алло"), "missing")  # ни приветствия, ни имени, ни обращения
        self.assertEqual(st("Здравствуйте, SkyNet, меня зовут Олег"), "partial")  # нет обращения к клиенту
        self.assertEqual(st("Здравствуйте, SkyNet, меня зовут Олег. Анна, верно?"), "done")


if __name__ == "__main__":
    unittest.main()

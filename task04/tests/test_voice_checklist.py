"""Голос клиента, скрипт и компетенции по чек-листу организаторов. Запуск: python -m unittest discover tests"""
import unittest

import numpy as np

from signal_review import audio, client, competency, data, meta, nlp, script

DIALOGS = {d["id"]: d for d in data.dialogs()}
REC = DIALOGS["D-2001"]  # реальная запись, признаки голоса посчитаны audio.process


class AudioTest(unittest.TestCase):
    def test_split_words_on_pause(self):
        words = [(0.0, 0.4, " Ну"), (0.5, 0.9, " тогда"), (4.0, 4.5, " а"), (4.6, 5.0, " сколько?")]
        segs = audio._split_words(words)
        self.assertEqual([s["text"] for s in segs], ["Ну тогда", "а сколько?"])

    def test_backchannel_over_other_speaker_is_not_a_turn(self):
        n = 500
        op = np.zeros(n, bool); op[0:400] = True
        cl = np.zeros(n, bool); cl[200:210] = True; cl[420:480] = True
        chan = [[{"start": 0.0, "end": 8.0, "text": "Длинная реплика оператора про тариф"}],
                [{"start": 4.0, "end": 4.2, "text": "угу"}, {"start": 8.4, "end": 9.6, "text": "А сколько потом?"}]]
        turns, back = audio.build_turns(chan, ["o", "c"], [op, cl])
        self.assertEqual([t["role"] for t in turns], ["o", "c"])
        self.assertEqual(back["c"], 1)

    def test_vad_ignores_quiet_echo_of_other_channel(self):
        db_main = np.full(100, -60.0); db_main[20:60] = -20
        db_echo = db_main - 15  # эхо в соседнем канале на 15 дБ тише
        self.assertFalse(audio.vad(db_echo, db_main)[30:50].any())

    def test_recorded_dialog_has_real_timestamps_and_features(self):
        self.assertTrue(all("start" in t for t in REC["turns"]))
        self.assertEqual(len(REC["audio"]["features"]), len(REC["turns"]))


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.cl = client.analyze(REC["turns"], REC["audio"])

    def test_needs_and_objection_from_recording(self):
        ids = {n["id"] for n in self.cl["needs"]}
        self.assertTrue({"video", "work", "equipment", "price"} <= ids)
        rent = [o for o in self.cl["objections"] if o["type"] == "rent"]
        self.assertEqual(rent[0]["turn"], "T13")
        self.assertFalse(rent[0]["steps"]["agree"])  # присоединения к возражению не было

    def test_outcome_and_risks(self):
        self.assertEqual(self.cl["outcome"]["code"], "connect")
        self.assertTrue(any("цене" in r for r in self.cl["risks"]))
        self.assertTrue(any("T10" in r for r in self.cl["risks"]))  # монолог оператора

    def test_voice_marks_quiet_agreement(self):
        st = {s["turn"]: s for s in self.cl["states"]}
        self.assertEqual(st["T17"]["state"], "соглашается без энтузиазма")
        self.assertTrue(self.cl["byVoice"])

    def test_text_only_dialog_says_so(self):
        cl = client.analyze(DIALOGS["D-1042"]["turns"])
        self.assertFalse(cl["byVoice"])
        self.assertTrue(any(o["type"] == "price" for o in cl["objections"]))


class ScriptTest(unittest.TestCase):
    def test_recording_script_steps(self):
        cl = client.analyze(REC["turns"], REC["audio"])
        st = {s["id"]: s for s in script.run(REC["turns"], nlp.extract(REC["turns"]), cl["objections"], None, cl["needs"])}
        for sid in ("S1", "S2", "S3", "S4", "S5", "S8"):
            self.assertEqual(st[sid]["status"], "done", sid)
        self.assertEqual(st["S9"]["status"], "partial")  # итог без тарифа и адреса
        self.assertEqual(st["S7"]["status"], "partial")  # модель роутера клиента не уточнили

    def test_support_call_skips_sales_steps(self):
        d = DIALOGS["D-1051"]
        st = {s["id"]: s for s in script.run(d["turns"], topic="Пропал интернет")}
        self.assertEqual(st["S4"]["status"], "na")


class CompetencyTest(unittest.TestCase):
    def test_scale_matches_checklist_table(self):
        self.assertEqual(competency.scale(5, 0, 5), 7)
        self.assertEqual(competency.scale(3, 0, 5), 6)
        self.assertEqual(competency.scale(4, 1, 5), 5)
        self.assertEqual(competency.scale(3, 2, 5), 4)
        self.assertEqual(competency.scale(1, 3, 5), 3)
        self.assertEqual(competency.scale(0, 2, 5), 2)
        self.assertEqual(competency.scale(0, 0, 5), 1)

    def test_unobservable_competencies_are_not_scored(self):
        r = meta.analyze(REC, "local")
        by = {c["id"]: c for c in r["competencies"]["items"]}
        self.assertIsNone(by["K12"]["score"])
        self.assertIsNone(by["K11"]["score"])  # клиент не давил
        self.assertEqual(by["K4"]["score"], 3)

    def test_reference_dialog_scores_higher_than_weak_one(self):
        good = meta.analyze(DIALOGS["D-1055"], "local")["competencies"]["avg"]
        weak = meta.analyze(DIALOGS["D-1051"], "local")["competencies"]["avg"]
        self.assertGreater(good, weak)


class AngryClientTest(unittest.TestCase):
    def setUp(self):
        self.r = meta.analyze(DIALOGS["D-1060"], "local")

    def test_angry_client_detected_and_stress_scored(self):
        states = {s["turn"]: s["state"] for s in self.r["client"]["states"]}
        self.assertEqual(states["T2"], "раздражён")
        k11 = next(c for c in self.r["competencies"]["items"] if c["id"] == "K11")
        self.assertIsNotNone(k11["score"])
        self.assertTrue(any("Оправдывается" in n["text"] for n in k11["neg"]))
        self.assertTrue(any("конкретным шагом" in p["text"] for p in k11["pos"]))

    def test_rhetorical_question_is_not_unanswered(self):
        self.assertFalse(nlp.is_question({"role": "c", "text": "Третий день без интернета! Сколько можно?"}))
        self.assertFalse(any(f["criterion"] == "C3" and f["verdict"] == "miss" for f in self.r["findings"]))


class TeamDataTest(unittest.TestCase):
    def test_team_dataset_shape(self):
        t = data.load("team.json")
        self.assertEqual(len(t["depts"]), 3)
        self.assertEqual(len(t["managers"]), 12)
        c = t["calls"][0]
        for k in ("week", "dept", "manager", "success", "steps", "comp", "closing", "objections", "angry", "engagementCurve", "profit"):
            self.assertIn(k, c)
        self.assertTrue(all(1 <= v <= 7 for x in t["calls"] for v in x["comp"].values()))


class VoiceRulesTest(unittest.TestCase):
    def test_loudness_deviation_from_own_mean(self):
        from signal_review import voice
        th = {**voice.DEFAULTS}
        self.assertEqual(voice.classify({"dDb": 11, "dSt": 1}, th)["level"], 1)       # восклицание
        self.assertEqual(voice.classify({"dDb": -12, "dSt": -1}, th)["level"], -1)    # пониженный голос
        self.assertEqual(voice.classify({"dDb": 4, "dSt": 0}, th)["level"], 0)        # в пределах нормы
        self.assertEqual(voice.classify({"dDb": 7, "dSt": 4}, th)["level"], 1)        # громче + выше тон

    def test_deltas_are_per_speaker(self):
        from signal_review import voice
        f = [{"role": "o", "energy": -20, "f0": 120, "rate": 5, "speech": 3}, {"role": "c", "energy": -40, "f0": 240, "rate": 5, "speech": 3},
             {"role": "o", "energy": -20, "f0": 120, "rate": 5, "speech": 3}, {"role": "c", "energy": -28, "f0": 300, "rate": 6, "speech": 3}]
        d = voice.deltas(f)
        self.assertEqual(d[0]["dDb"], 0.0)       # оператор ровно
        self.assertGreater(d[3]["dDb"], 5)        # клиент громче своего среднего, а не оператора
        self.assertGreater(d[3]["dSt"], 1)  # медиана двух реплик — между ними

    def test_quiet_agreement_on_recording(self):
        st = {s["turn"]: s for s in client.analyze(REC["turns"], REC["audio"])["states"]}
        self.assertEqual(st["T17"]["voice"]["level"], -1)
        self.assertLessEqual(st["T17"]["voice"]["dDb"], -10)

    def test_operator_voice_even_on_recording(self):
        ov = client.analyze(REC["turns"], REC["audio"])["operatorVoice"]
        self.assertTrue(ov["observed"])
        self.assertTrue(ov["even"])


class MonoDiarizationTest(unittest.TestCase):
    def test_two_voices_split_by_pitch_and_timbre(self):
        sr, rng = audio.SR, np.random.default_rng(1)
        def voice_seg(f0, sec):
            t = np.arange(int(sr * sec)) / sr
            sig = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 8))
            return (0.2 * sig * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t)) + 0.01 * rng.standard_normal(len(t))).astype(np.float32)
        sil = np.zeros(int(sr * 0.5), np.float32)
        order = [0, 1, 0, 1, 1, 0, 1, 0]
        x = np.concatenate([np.concatenate([voice_seg(125 if k == 0 else 240, 2.0), sil]) for k in order])
        mask = audio.vad(audio.frame_db(x))
        parts = audio.diarize(x, mask)
        labels = [k for a, b, k in parts]
        truth = [order[int(((a + b) / 2) // 2.5)] for a, b, k in parts]
        acc = max(np.mean(np.array(labels) == np.array(truth)), np.mean(np.array(labels) != np.array(truth)))
        self.assertGreater(acc, 0.9)


class TariffPriceTest(unittest.TestCase):
    def run_c5(self, text):
        from signal_review import rules
        t = data.prepare_turns([{"role": "c", "text": "Хочу подключить гигабитный интернет."}, {"role": "o", "text": text}])
        return [f["verdict"] for f in rules.run(t)[0] if f["criterion"] == "C5"]

    def test_price_of_other_tariff_is_violation(self):
        self.assertEqual(self.run_c5("Для «Хочу СкайНэт 1000» цена после акции составляет 850 рублей в месяц."), ["miss"])
        self.assertEqual(self.run_c5("Для «Хочу СкайНэт 1000» цена после акции составляет 1000 рублей в месяц."), ["ok"])

    def test_summary_with_several_prices_of_same_tariff_is_ok(self):
        self.assertEqual(self.run_c5("Итак: «Хочу СкайНэт 1000», 540 ₽ по акции, затем 1000 ₽; 1800 ₽ на счёт для активации."), ["ok"])

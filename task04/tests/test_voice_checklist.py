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

    def test_llm_cannot_move_score_more_than_two_points(self):
        r = meta.analyze(REC, "local")
        comp, cl = r["competencies"], r["client"]
        note = meta.merge_coach({"competencies": [{"id": "K4", "score": 7}, {"id": "K5", "score": 6, "evidence": ["T26", "T99"]},
                                                  {"id": "K12", "score": 7}]}, comp, cl, REC["turns"])
        by = {c["id"]: c for c in comp["items"]}
        self.assertEqual(by["K4"]["score"], 3)          # 3 → 7: отклонено
        self.assertEqual(by["K5"]["score"], 6)          # 5 → 6: принято
        self.assertEqual(by["K5"]["llmEvidence"], ["T26"])  # выдуманная реплика отброшена
        self.assertIsNone(by["K12"]["score"])           # ненаблюдаемое LLM не оценивает
        self.assertIn("1", note)


if __name__ == "__main__":
    unittest.main()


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

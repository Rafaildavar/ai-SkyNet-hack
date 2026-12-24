"""Запуск: python -m unittest discover tests"""
import os
import unittest

from signal_review import abtest, data, meta, nlp, rules

LABELS = data.gold()["labels"]
DIALOGS = {d["id"]: d for d in data.dialogs()}


def worst(findings, crit):
    rank = {"miss": 0, "partial": 1, "check": 2, "ok": 3}
    vs = [f["verdict"] for f in findings if f["criterion"] == crit]
    return min(vs, key=rank.get) if vs else None


class RulesTest(unittest.TestCase):
    def test_formal_criteria_match_reference(self):
        for did, d in DIALOGS.items():
            found, _ = rules.run(d["turns"])
            for crit in ("C1", "C3", "C4", "C5", "C6"):
                if crit in LABELS[did]:
                    with self.subTest(dialog=did, criterion=crit):
                        self.assertEqual(worst(found, crit), LABELS[did][crit])

    def test_late_price_answer_is_partial_not_miss(self):
        found, _ = rules.run(DIALOGS["D-1042"]["turns"])
        c3 = [f for f in found if f["criterion"] == "C3"]
        self.assertTrue(c3 and all(f["verdict"] == "partial" for f in c3))
        self.assertIn("T11", c3[0]["context"])

    def test_address_in_closed_question_counts(self):
        found, _ = rules.run(DIALOGS["D-1043"]["turns"])
        self.assertEqual(worst(found, "C1"), "ok")


    def test_question_without_mark_is_not_a_deal(self):
        turns = data.prepare_turns([{"role": r, "text": t} for r, t in (("o", "На какой день удобно перенести"), ("c", "На четверг"), ("o", "Ставлю на четверг"))])
        self.assertEqual(nlp.extract(turns)["commitment"], 2)

    def test_router_port_speed_is_not_a_tariff(self):
        say = "посмотрите, есть ли на портах отметка 1000, если порты на 100 мегабитс, он урежет скорость, тогда можно взять новый с вайфай за 3500 рублей"
        self.assertEqual(nlp.amounts(say), [3500])
        self.assertIsNone(rules.tariff_mismatch(say, [1000, 3500]))
        self.assertIsNotNone(rules.tariff_mismatch("для вас 100 мегабит, после акции 1000 рублей", [1000]))


class MetaTest(unittest.TestCase):
    def test_grounding_drops_fake_references(self):
        turns = DIALOGS["D-1042"]["turns"]
        out, off = meta.ground([
            {"criterion": "C3", "verdict": "miss", "evidence": ["T6", "T99"], "context": []},
            {"criterion": "C5", "verdict": "miss", "evidence": [], "context": []},
            {"criterion": "C42", "verdict": "miss", "evidence": ["T1"]},
        ], turns, "LLM")
        self.assertEqual(off, 1)
        self.assertEqual(out[0]["evidence"], ["T6"])
        self.assertEqual(out[0]["dropped"], 1)
        self.assertEqual(out[1]["verdict"], "check")

    def test_llm_only_sets_topic_never_verdicts(self):
        from unittest import mock
        from signal_review import llm
        d = DIALOGS["D-1042"]
        local = meta.analyze(d, "local")
        with mock.patch.object(llm, "configured", return_value=True), \
             mock.patch.object(llm, "topic", return_value={"topic": "Дорогой тариф", "confidence": 0.9, "about": "Клиент спрашивает цену после акции."}):
            hyb = meta.analyze(d, "hybrid")
        self.assertEqual(hyb["topic"], "Дорогой тариф")
        self.assertEqual(hyb["topicModel"], "LLM")
        self.assertEqual([(f["criterion"], f["verdict"]) for f in hyb["findings"]], [(f["criterion"], f["verdict"]) for f in local["findings"]])
        self.assertEqual(hyb["competencies"]["avg"], local["competencies"]["avg"])

    def test_hybrid_without_llm_falls_back_to_local(self):
        os.environ.pop("LLM_BASE_URL", None)
        res = meta.analyze(DIALOGS["D-1047"], "hybrid")
        self.assertEqual(res["mode"], "local")
        self.assertTrue(any("LLM не настроена" in n for n in res["notes"]))


class ABTest(unittest.TestCase):
    def test_sample_size(self):
        self.assertAlmostEqual(abtest.sample_size(0.3, 0.4), 356, delta=2)

    def test_demo_arms_link_to_operator_turns_and_preserve_totals(self):
        dialogs = {d["id"]: d for d in data.dialogs(include_experiments=True)}
        human, bot = [abtest.summarize(e) for e in data.load("experiments.json")["experiments"]]
        self.assertEqual([(v["success"], v["n"]) for v in human["variants"]], [(54, 180), (67, 176)])
        for exp in (human, bot):
            for arm in exp["variants"]:
                ref = arm["example"]
                dialog = dialogs[ref["dialog"]]
                turns = {t["id"]: t for t in dialog["turns"]}
                with self.subTest(example=ref):
                    self.assertEqual(turns[ref["turn"]]["role"], "o")
                    if "byManager" in arm:
                        self.assertIn(dialog["operator"], arm["byManager"])
        self.assertLess(bot["test"]["p"], 0.05)
        self.assertGreater(bot["needPerArm"], min(v["n"] for v in bot["variants"]))
        self.assertEqual(bot["status"], "мало данных")

    def test_clear_winner(self):
        t = abtest.z_test(372, 620, 435, 640)
        self.assertLess(t["p"], 0.01)
        self.assertGreater(t["diff"], 0)


if __name__ == "__main__":
    unittest.main()

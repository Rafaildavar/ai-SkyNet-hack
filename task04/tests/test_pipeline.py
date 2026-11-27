"""Запуск: python -m unittest discover tests"""
import os
import unittest

from signal_review import abtest, data, meta, rules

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

    def test_binding_rule_wins_over_llm(self):
        rule = [{"criterion": "C4", "verdict": "miss", "binding": True, "suggestion": "", "betterPhrase": "", "evidence": ["T7"]}]
        llm_f = [{"criterion": "C4", "verdict": "ok", "suggestion": "совет", "betterPhrase": "фраза", "evidence": ["T7"]},
                 {"criterion": "C7", "verdict": "partial", "suggestion": "", "betterPhrase": "", "evidence": ["T7"]}]
        final, conflicts = meta.arbitrate(rule, llm_f)
        self.assertEqual(conflicts, 1)
        c4 = [f for f in final if f["criterion"] == "C4"]
        self.assertEqual([f["verdict"] for f in c4], ["miss"])
        self.assertEqual(c4[0]["betterPhrase"], "фраза")
        self.assertTrue(any(f["criterion"] == "C7" for f in final))

    def test_hybrid_without_llm_falls_back_to_local(self):
        os.environ.pop("LLM_BASE_URL", None)
        res = meta.analyze(DIALOGS["D-1047"], "hybrid")
        self.assertEqual(res["mode"], "local")
        self.assertTrue(any("LLM не настроена" in n for n in res["notes"]))


class ABTest(unittest.TestCase):
    def test_sample_size(self):
        self.assertAlmostEqual(abtest.sample_size(0.3, 0.4), 356, delta=2)

    def test_clear_winner(self):
        t = abtest.z_test(372, 620, 435, 640)
        self.assertLess(t["p"], 0.01)
        self.assertGreater(t["diff"], 0)


if __name__ == "__main__":
    unittest.main()

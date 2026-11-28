"""Регрессии самих grader'ов и обработки ошибок провайдера."""
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from task04.signal_review import llm

from evals.analytics import heldout_suite
from evals.benchmark import ABSENT, grade_anchor, topic_suite, verdict_suite
from evals.metrics import classification, pass_k


class GraderTests(unittest.TestCase):
    def test_failed_heldout_analysis_keeps_all_labels(self):
        case = {"id": "unseen", "turns": [["c", "Тест независимой выборки."]],
                "labels": {"C3": "miss", "anger": False, "objections": []}}
        with patch("evals.analytics.local_analysis", return_value={"findings": [], "error": "ошибка"}):
            report = heldout_suite([case])
        self.assertEqual(report["agreement"], {"right": 0, "total": 3, "rate": 0})
        self.assertEqual(report["critical_recall"]["rate"], 0)
        self.assertEqual(report["errors"], {"unseen": "ошибка"})
        with self.assertRaises(ValueError):
            heldout_suite([case, case | {"id": "another"}])

    def test_failed_prediction_counts_as_miss(self):
        score = classification([("a", "a"), ("a", ABSENT), ("b", "a")], ["a", "b"])
        self.assertAlmostEqual(score["accuracy"]["rate"], 1 / 3)
        self.assertEqual(score["confusion"]["a"][ABSENT], 1)
        self.assertAlmostEqual(score["macro_f1"], 0.25)

    def test_pass_k_mixed_trials(self):
        score = pass_k([[True, False, True], [False, False, False]])
        self.assertAlmostEqual(score[2]["any"], 1 / 2)
        self.assertAlmostEqual(score[2]["all"], 1 / 6)
        self.assertEqual(score[3]["all"], 0)
        self.assertEqual(score[1]["all"], score[1]["any"])

    def test_anchors_must_be_real_and_in_one_finding(self):
        dialog = {"turns": [{"id": "T1"}, {"id": "T2"}]}
        case = dict(id="pair", criterion="C3", verdict="partial", refs=["T1", "T2"], description="")
        card = dict(criterion="C3", verdict="partial", evidence=["T1"], context=["T2"])
        def passes(*cards):
            return grade_anchor(case, {"findings": cards}, dialog)["pass"]
        self.assertTrue(passes(card))
        self.assertFalse(passes())
        self.assertFalse(passes(card | {"context": ["T2", "T999"]}))
        self.assertFalse(passes(card | {"context": []}, card | {"evidence": ["T2"], "context": []}))

    def test_missing_critical_violation_is_in_denominator(self):
        d = {"sample": {"turns": [{"id": "T1"}]}}
        gold = {"sample": {"C3": "partial", "C4": "ok"}}
        result = verdict_suite(d, {"sample": {"findings": []}}, gold)
        self.assertEqual(result["all"]["total"], 2)
        self.assertEqual(result["violation_recall"]["rate"], 0)
        self.assertIsNone(result["violation_precision"]["rate"])
        self.assertIsNone(result["grounding"]["rate"])

    def test_model_runs_each_trial_and_invalid_answer_counts(self):
        topic = "Другое"
        cases = [dict(id="test", text="Учебная реплика теста.", expected=topic)]
        responses = [json.dumps({"topic": topic}), '{"topic":"unknown"}', "нет JSON"]
        with patch.object(llm, "_ask", side_effect=responses) as model:
            result = topic_suite(cases, "hybrid", 3)
        self.assertEqual(model.call_count, 3)
        self.assertAlmostEqual(result["stability"][1]["all"], 1 / 3)
        self.assertEqual(result["stability"][3], {"any": 1, "all": 0})

    def test_429_stops_series(self):
        error = HTTPError("test", 429, "quota", {}, None)
        with patch.object(llm, "_ask", side_effect=error) as model:
            with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                topic_suite([dict(id="test", text="Ещё один тест.", expected="Другое")], "hybrid", 3)
        self.assertEqual(model.call_count, 1)

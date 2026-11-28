"""Контракт эталона и проверка чувствительности измерителя к ошибкам."""
import json
import unittest

from dialog_agent.provider import NeuralDeep
from evals.dialog_agent import GOLD, check, scenario


class DialogGoldTests(unittest.TestCase):
    def test_local_regression(self):
        cases = json.loads(GOLD.read_text(encoding="utf-8"))["cases"]
        self.assertEqual(len(cases), len({case["id"] for case in cases}))
        for case in cases:
            with self.subTest(case=case["id"]):
                for row in scenario(case, NeuralDeep()):
                    self.assertTrue(all(row["metrics"].values()), row)

    def test_wrong_source_and_invented_turn_fail(self):
        step = dict(tool="result", sources=["F1"], turns=["T1", "T2"], grade=True, example=True)
        attempt = dict(id="demo", review=None, analysis=dict(
            turns=[dict(id="T1", text="Вопрос"), dict(id="T2", text="Ответ")],
            findings=[dict(id="F1", verdict="miss", example="Уточняющая фраза")]))
        reply = dict(tool="result", answer="T999 — выполнено", sources=[
            dict(id="F7", turns=["T1", "T2"], route="result/foreign")])
        scores = check(step, reply, attempt, True)
        self.assertTrue(scores.pop("route"))
        self.assertFalse(any(scores.values()))

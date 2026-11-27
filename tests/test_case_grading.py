import unittest
from unittest.mock import patch

from training_service.cases import build_case
from training_service.case_grading import grade


class CaseGradingTest(unittest.TestCase):
    def test_tariff_matrix_against_independent_amounts(self):
        # 100 Мбит/с, обычная цена 700, акция 350 на месяц, активация 150, аренда 70.
        with patch("training_service.cases.RNG.choice", side_effect=lambda values: values[0]):
            for variant, expected in enumerate([(500, 1200), (700, 1400), (570, 1340), (770, 1540)]):
                q = build_case("conditions", variant)["questions"][1]
                first, total = map(str, expected)
                def response(a, b):
                    return {"question": "C3", "values": {"first": a, "total": b}}
                self.assertEqual(grade(q, response(first, total))[0], "ok")
                verdict, checks = grade(q, response(first, str(int(total) + 1)))
                self.assertEqual(verdict, "partial")
                self.assertEqual(checks[1]["expected"], total)
                self.assertEqual(grade(q, response("0", "0"))[0], "miss")
                with self.assertRaises(ValueError):
                    grade(q, response("-3", total))

    def test_selection_partial_excess_missing_and_duplicates(self):
        q = build_case("conditions", 3)["questions"][2]
        field = q["fields"][0]
        correct = field["expected"]
        wrong = [o["id"] for o in field["options"] if o["id"] not in correct]
        def submit(selections):
            return grade(q, dict(question=q["id"], values={"terms": selections}))
        self.assertEqual(submit(correct)[0], "ok")
        verdict, checks = submit([*correct[:2], wrong[0]])
        self.assertEqual(verdict, "partial")
        self.assertEqual(len(checks[0]["missing"]), 1)
        self.assertEqual(len(checks[0]["extra"]), 1)
        self.assertEqual(submit(correct + wrong)[0], "miss")
        for invalid in ([], [correct[0], correct[0]], ["other"], "1", [{}]):
            with self.assertRaises(ValueError):
                submit(invalid)

    def test_decision_requires_evidence_and_correct_course_of_action(self):
        for variant in range(4):
            q = build_case("contact", variant)["questions"][0]
            decision, proof = q["fields"]
            right = decision["expected"][0]
            wrong = next(o["id"] for o in decision["options"] if o["id"] != right)
            for action, turn, expected in [(right, proof["expected"][0], "ok"),
                                           (right, "T1", "partial"), (wrong, proof["expected"][0], "miss")]:
                verdict, _ = grade(q, dict(question="C1", values=dict(identity=action, evidence=turn)))
                self.assertEqual(verdict, expected)

    def test_callback_deadline_crosses_hour(self):
        with patch("training_service.cases.RNG.choice", side_effect=lambda values: values[0]):
            q = build_case("contact", 1)["questions"][2]
        summary, ticket, deadline = q["fields"]
        values = dict(summary=summary["expected"][0], ticket=ticket["expected"], time="10:15")
        self.assertEqual(grade(q, dict(question="C6", values=values))[0], "ok")
        self.assertEqual(grade(q, dict(question="C6", values=values | dict(time="09:15")))[0], "partial")
        with self.assertRaises(ValueError):
            grade(q, dict(question="C6", values=values | dict(time="9:90")))

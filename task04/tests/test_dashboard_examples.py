"""Связь учебных проблем с отдельной подборкой доступных расшифровок."""
import unittest

from main import problem_turns
from signal_review import data, meta


class DashboardExamplesTest(unittest.TestCase):
    def test_examples_match_local_observations_and_existing_turns(self):
        examples = {}
        for dialog in data.dialogs():
            turns = dialog["turns"]
            analysis = meta.analyze(dialog, "local")
            links = problem_turns(analysis, turns)
            with self.subTest(dialog=dialog["id"]):
                ids = {t["id"] for t in turns}
                self.assertTrue(all(ref is None or ref in ids for ref in links.values()))
                for key, ref in links.items():
                    if ref is None:
                        item = next(c for c in analysis["competencies"]["items"] if c["id"] == key)
                        self.assertLessEqual(item["score"], 3)
            examples[dialog["id"]] = links
        self.assertEqual(examples["D-1042"]["obj"], "T6")
        self.assertIn("c4", examples["D-1042"])
        self.assertNotIn("c4", examples["D-1043"])
        self.assertNotIn("closing", examples["D-1047"])
        self.assertEqual(examples["D-2001"]["mono"], "T10")

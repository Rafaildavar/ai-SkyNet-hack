"""Контракт пилотной выгрузки и решения по независимым метрикам."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from task04.signal_review import data

from evals import pilot


class PilotTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.input = self.folder / "events.jsonl"
        self.policy = pilot.read_policy(pilot.POLICY)
        self.policy.update(dict.fromkeys(pilot.SAMPLE_MINIMUMS, 1))

    def write_events(self, rows):
        events = [dict({"release": "test-1", "event_id": f"event-{i}"}, **row) for i, row in enumerate(rows)]
        self.input.write_text("".join(json.dumps(row) + "\n" for row in events), encoding="utf-8")

    def sample(self):
        rows = []
        for arm, duration in [("manual", 400), ("assisted", 300)]:
            for gold in (True, False):
                rows.append(dict(kind="review", arm=arm, flagged=gold, gold=gold, duration_ms=duration))
            rows.extend([dict(kind="call", arm=arm, reviewed=True),
                         dict(kind="followup", arm=arm, repeated_14d=False)])
        for platform in ("training", "analytics"):
            rows.extend([dict(kind="agent", platform=platform, decision="confirm", grounded=True),
                         dict(kind="request", platform=platform, elapsed_ms=2000, ok=True, fallback=False)])
        rows.extend(dict(kind="topic", prediction=t, gold=t) for t in data.topics_week()["topics"])
        return rows + [dict(kind="training", before=50, after=60)]

    def test_cli_meets_every_gate_including_boundary_values(self):
        self.write_events(self.sample())
        policy = self.folder / "policy.json"
        policy.write_text(json.dumps(self.policy), encoding="utf-8")
        output = self.folder / "report.json"
        with redirect_stdout(StringIO()):
            self.assertEqual(pilot.main([str(self.input), "--policy", str(policy), "--output", str(output)]), 0)
        report = json.loads(output.read_text())
        self.assertEqual(set(x["status"] for x in report["sections"].values()), {"pass"})
        self.assertEqual(report["release"], "test-1")
        self.assertEqual(report["input_sha256"], hashlib.sha256(self.input.read_bytes()).hexdigest())
        self.assertNotIn("event-0", output.read_text())

    def test_empty_window_and_incomplete_followup(self):
        self.assertEqual(pilot.summarize({}, self.policy)["status"], "insufficient")
        follow = [{"arm": "manual", "repeated_14d": False}, {"arm": "assisted", "repeated_14d": None}]
        section = pilot.field_effect([], follow, self.policy)
        self.assertEqual(section["status"], "insufficient")
        self.assertIsNone(section["arms"]["assisted"]["repeat_error_share_14d"]["rate"])
        self.assertEqual(section["arms"]["assisted"]["observed_followups"]["rate"], 0)

    def test_known_failure_overrides_missing_audits(self):
        groups = {"training": [{"before": 30, "after": None}]}
        report = pilot.summarize(groups, self.policy)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["sections"]["training_transfer"]["gates"], {"completion": "fail", "gain": "insufficient"})
        groups = {"review": [dict(arm=a, flagged=False, gold=None, duration_ms=100) for a in ("manual", "assisted")]}
        self.assertEqual(pilot.summarize(groups, self.policy)["sections"]["analytics_reviews"]["gates"],
                         {"time": "fail", "recall": "insufficient", "false_alarms": "insufficient"})

    def test_errors_abstentions_and_agent_edits(self):
        labels = data.topics_week()["topics"]
        topics = [dict(prediction=None, gold=labels[0]), dict(prediction=labels[0], gold=None)]
        result = pilot.topic_quality(topics, self.policy)
        self.assertEqual(result["audit_coverage"]["rate"], 0.5)
        self.assertEqual(result["scores"]["accuracy"]["rate"], 0)
        self.assertEqual(result["status"], "insufficient")
        agents = [dict(grounded=False, decision="edit"), dict(grounded=None, decision=None)]
        result = pilot.agent_quality(agents, self.policy)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["decisions"]["edit"]["rate"], 1)
        self.assertEqual(result["review_coverage"]["rate"], 0.5)
        service = [dict(elapsed_ms=i, ok=i != 20, fallback=i == 1) for i in range(1, 21)]
        result = pilot.service(service, self.policy)
        self.assertEqual(result["p95_ms"], 19)
        self.assertEqual(result["errors"]["rate"], 0.05)
        self.assertEqual(result["status"], "fail")

    def test_input_rejected_without_echoing_payload(self):
        row = dict(kind="call", arm="manual", reviewed=True)
        for bad in ({"transcript": "private-text"}, {"reviewed": 1}, {"event_id": "event-0"},
                    {"release": "different"}, {"arm": None}, {"kind": []}):
            with self.subTest(bad=bad):
                self.write_events([row, row | bad])
                with self.assertRaisesRegex(ValueError, "Строка 2") as err:
                    pilot.read_events(self.input)
                self.assertNotIn("private-text", str(err.exception))
        self.write_events([row])
        before = self.input.read_bytes()
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as err:
            pilot.main([str(self.input), "--output", str(self.input)])
        self.assertEqual(err.exception.code, 2)
        self.assertEqual(self.input.read_bytes(), before)

    def test_policy_requires_valid_thresholds_and_sample_minimums(self):
        for key, value in (("min_paired_attempts", 0), ("min_completion", True), ("max_error_rate", 1.1)):
            with self.subTest(key=key):
                path = self.folder / "policy.json"
                path.write_text(json.dumps(self.policy | {key: value}))
                with self.assertRaises(ValueError):
                    pilot.read_policy(path)

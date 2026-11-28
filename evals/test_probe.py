import json
from io import BytesIO
import os
import unittest
from unittest.mock import patch

from evals.probe import contract, probe


class DeploymentProbeTests(unittest.TestCase):
    def test_new_installation_and_inconsistent_total(self):
        panel = {"assessed": 0, "calls": []}
        body = {"dialogs": [], "criteria": [], "team": {"transcriptC4": panel}}
        self.assertTrue(contract("analytics", body))
        panel["assessed"] = 1
        self.assertFalse(contract("analytics", body))
        self.assertFalse(contract("training", {"courses": [], "attempts": []}))

    def test_only_status_and_timings_leave_the_probe(self):
        body = BytesIO(json.dumps({"courses": [{"id": "demo"}], "attempts": [{"person": "private"}]}).encode())
        body.status = 200
        with patch("evals.probe.build_opener") as client, patch.dict(os.environ, {"EVALS_TRAINING_TOKEN": "secret"}):
            client.return_value.open.return_value = body
            result = probe("training", "https://example.invalid/study", 5)
            request = client.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://example.invalid/study/api/platform")
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.get_header("Authorization"), "Bearer secret")
            with self.assertRaises(ValueError):
                probe("training", "http://example.invalid", 5)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(set(result), {"status", "http_status", "route", "elapsed_ms"})

    def test_timeout_is_a_failed_probe(self):
        with patch("evals.probe.build_opener") as client:
            client.return_value.open.side_effect = TimeoutError()
            result = probe("training", "https://example.invalid", 3)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["error"], "TimeoutError")

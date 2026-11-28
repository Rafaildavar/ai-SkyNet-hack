import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from finance_agent.calls import demo_estimates
from finance_agent.model import ROOT, build_report, cash_flow


def with_measurements(**values):
    return build_report({"source": "Учебный замер для теста", "values": values})


class FinanceTests(unittest.TestCase):
    def test_scenario_controls_from_business_case_v3(self):
        scenarios = build_report()["scenarios"]
        # Независимые округлённые итоги бизнес-обоснования от 28.11.2026.
        expected = {"conservative": (4.2, -2.0, None), "base": (13.4, 7.6, 4),
                    "optimistic": (31.9, 24.1, 3)}
        for name, (effect, net, month) in expected.items():
            with self.subTest(name=name):
                self.assertEqual(round(scenarios[name]["E_tot"] / 1e6, 1), effect)
                self.assertEqual(round(scenarios[name]["net12"] / 1e6, 1), net)
                self.assertEqual(scenarios[name]["pb"], month)

    def test_measurement_changes_all_dependent_outputs(self):
        original = build_report()
        price = original["baseUnitEconomics"]["newConnectionYearRub"]
        changed = with_measurements(P24=price * 2, F05=900)
        self.assertEqual(changed["baseUnitEconomics"]["newConnectionYearRub"], price * 2)
        self.assertEqual(changed["referenceTariffs"]["F05"]["rubPerMonth"], 900)
        self.assertEqual(changed["referenceTariffs"]["F05"]["source"], changed["overrides"]["source"])
        for name, metrics in changed["scenarios"].items():
            previous = original["scenarios"][name]
            self.assertAlmostEqual(metrics["E2"], 2 * previous["E2"], delta=0.02)
            self.assertAlmostEqual(metrics["be_conn"], previous["be_conn"] / 2, delta=1e-6)
            self.assertGreater(metrics["net12"], previous["net12"])
            self.assertEqual(metrics["C_y1"], previous["C_y1"])

    def test_zero_is_distinct_from_undefined(self):
        for m in with_measurements(P25=0, P38=0)["scenarios"].values():
            self.assertEqual(m["E_tot"], 0)
            self.assertEqual(m["net12"], -m["C_y1"])
            self.assertIsNone(m["pb"])
            self.assertIsNone(m["be_conn"])
        self.assertIsNone(cash_flow(12, 0, 0, [1] * 24)["roi12"])
        self.assertEqual(cash_flow(120, 0, 240, [1] * 24)["pb"], 24)

    def test_bad_measurements(self):
        for changes in ({"P123": 1}, {"P25": 55}, {"P06": 0}, {"P34": False},
                        {"P23": float("nan")}, {"P24": -1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                with_measurements(**changes)

    def test_call_subtotal_uses_priced_outcomes_only(self):
        rates = with_measurements(P02=800, P24=7000, P31=6)["baseUnitEconomics"]
        cases = [("sales", "refuse", 0), ("sales", "think", 0), ("retention", "churn", 0),
                 ("sales", "connect", 1), ("sales", "connect", 0), ("support", "callback", 0)]
        calls = [{"id": str(i), "dept": dept, "outcome": outcome, "profit": profit, "lostRub": 99}
                 for i, (dept, outcome, profit) in enumerate(cases)]
        sample = demo_estimates({"calls": calls}, rates)
        self.assertEqual(sample["summary"], {"pricedCalls": 3, "unpricedCalls": 3,
                                             "pricedSubtotalRub": 11800})
        self.assertEqual([row["lostRub"] for row in sample["byCallId"].values()],
                         [7000, None, 4800, 0, None, None])
        self.assertEqual(sample["byCallId"]["5"]["possibleRepeatCostRub"], rates["repeatSupportCallCostRub"])
        self.assertIsNone(demo_estimates({"calls": calls[1:2]}, rates)["summary"]["pricedSubtotalRub"])
        with self.assertRaisesRegex(ValueError, "Повторный ID"):
            demo_estimates({"calls": calls + calls}, rates)

    def test_cli_refresh_check_and_failed_update_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            out, pilot = Path(temp) / "metrics.json", Path(temp) / "pilot.json"
            args = [sys.executable, "-m", "finance_agent", "-o", str(out)]

            def run(*options):
                return subprocess.run(args + list(options), cwd=ROOT, capture_output=True).returncode

            self.assertEqual(run("--check"), 1)
            self.assertEqual(run(), 0)
            baseline = out.read_bytes()
            self.assertEqual(run("--check"), 0)
            pilot.write_text(json.dumps({"source": "Демо", "values": {"P24": 8001}}), encoding="utf-8")
            options = ("--overrides", str(pilot), "--demo-team", "task04/data/team.json")
            self.assertEqual(run(*options, "--check"), 1)
            self.assertEqual(out.read_bytes(), baseline)
            self.assertEqual(run(*options), 0)
            self.assertEqual(run(*options, "--check"), 0)
            updated = out.read_bytes()
            self.assertEqual(json.loads(updated)["callEstimates"]["kind"], "synthetic_demo")
            pilot.write_text('{"values":', encoding="utf-8")
            self.assertEqual(run(*options), 2)
            self.assertEqual(out.read_bytes(), updated)

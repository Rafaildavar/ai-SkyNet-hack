import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

from finance_agent.__main__ import main
from finance_agent.agent import MAX_ROUNDS, run_agent
from finance_agent.evaluate import CASES, compare
from finance_agent.provider import ChatModel, ModelError
from finance_agent.tools import FinanceTools, question_numbers, snapshot


def call(name, **args):
    return {"tool_calls": [{"type": "function", "id": "test", "function": {
            "name": name, "arguments": json.dumps(args)}}]}


class Sequence:
    model = "test"

    def __init__(self, *answers):
        self.answers = iter(answers)

    def complete(self, messages, tools):
        return next(self.answers), {}


class AgentTests(unittest.TestCase):
    def test_comparison_against_v1(self):
        results = compare()
        self.assertEqual(results["correct"], len(CASES))
        self.assertEqual(results["snapshotsMatched"], len(CASES))
        self.assertTrue(all(case["requests"] == 0 for case in results["cases"]))

    def test_tool_errors_and_fabricated_reference_can_be_corrected(self):
        tools = FinanceTools("Покажи окупаемость")
        client = Sequence(call("finish", refs=["invented"]), call("unknown"),
                          call("get_metrics", scenario="other", metrics=["pb"]),
                          call("get_metrics", scenario="base", metrics=["pb"]),
                          call("finish", refs=["metric.base.pb"]))
        answer = run_agent(tools, client)
        self.assertEqual(answer["mode"], "llm")
        self.assertEqual(answer["requests"], 5)
        self.assertIn("4 мес.", answer["answer"])
        self.assertEqual(list(answer["evidence"]), ["metric.base.pb"])

    def test_hypothesis_must_use_number_from_question_and_is_not_persisted(self):
        tools = FinanceTools("А если маржа составит 40%?")
        args = dict(parameter="P25", scenario="base", metrics=["E2"], value=0.8)
        with self.assertRaises(ValueError):
            tools.run("simulate", args)
        tools.run("simulate", dict(args, value=0.4))
        self.assertEqual(tools.report, snapshot())
        self.assertLess(next(iter(tools.evidence.values()))["delta"], 0)
        self.assertEqual(list(question_numbers("P24 до 7,8 тыс. и рост 1,5 п.п.")), [7800, 0.015])

    def test_no_model_and_exhausted_agent_do_not_produce_llm_answer(self):
        tools = FinanceTools("Какая окупаемость?")
        for client in (None, Sequence(*[{"content": "100 млн ₽"}] * MAX_ROUNDS)):
            result = run_agent(tools, client)
            self.assertEqual(result["mode"], "local_fallback")
            self.assertFalse(result["evidence"])
            self.assertIsNone(result["answer"])
        self.assertEqual(tools.report, snapshot())

    def test_highest_effect_uses_current_measurements(self):
        tools = FinanceTools("Что даёт наибольший эффект?", {"source": "учебный пример", "values": {"P23": 0}})
        result = tools.run("largest_effect", {"scenario": "base"})
        self.assertEqual(result["refs"], ["metric.base.E4"])

    def test_provider_uses_native_calls_and_keeps_local_evidence_off_wire(self):
        responses = [call("get_input", scenario="base", code="P24"), call("finish", refs=["input.base.P24"])]
        tools = FinanceTools("Откуда взят P24?", {"source": "PRIVATE_PILOT_NOTE", "values": {"P24": 1234567}})
        wire = []

        def transport(request, timeout):
            data = json.loads(request.data)
            wire.append(data)
            result = {"choices": [{"message": responses[len(wire) - 1]}], "usage": {"total_tokens": 9}}
            return io.BytesIO(json.dumps(result).encode())

        with patch("finance_agent.provider.urlopen", side_effect=transport):
            result = run_agent(tools, ChatModel("http://localhost/v1/chat/completions", "", "test"))
        self.assertEqual(result["evidence"]["input.base.P24"]["value"], 1234567)
        self.assertIn("PRIVATE_PILOT_NOTE", result["answer"])
        self.assertIn("tools", wire[0])
        self.assertEqual(wire[1]["messages"][-1]["role"], "tool")
        self.assertNotIn("1234567", json.dumps(wire))
        self.assertNotIn("PRIVATE_PILOT_NOTE", json.dumps(wire))
        self.assertEqual(result["tokens"], {"total_tokens": 18})

    def test_cli_fallback_writes_identical_file(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            out = Path(temp) / "metrics.json"
            self.assertEqual(main(["-o", str(out)]), 0)
            baseline = out.read_bytes()
            model = ChatModel("http://localhost", "", "test")
            with patch.object(ChatModel, "configured", return_value=model), patch.object(
                    model, "complete", side_effect=ModelError("недоступно")):
                self.assertEqual(main(["--agent", "-o", str(out)]), 0)
            self.assertEqual(out.read_bytes(), baseline)

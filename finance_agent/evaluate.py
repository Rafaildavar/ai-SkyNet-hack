"""Сравнение v1 и v2 на одних данных. По умолчанию проверяется протокол без сети."""

import argparse
import json
import statistics
from time import perf_counter

from .agent import run_agent
from .model import ROOT
from .provider import ChatModel
from .tools import FinanceTools, snapshot


CASES = (
    ("Когда окупится базовый сценарий?", "get_metrics", {"scenario": "base", "metrics": ["pb"]},
     "metric.base.pb"),
    ("Как изменился чистый эффект первого года в базе по замерам пилота?", "compare_pilot",
     {"scenario": "base", "metrics": ["net12"]}, "pilot.base.net12"),
    ("Как изменятся текущие годовые затраты в базе, если аренда GPU станет 120 000 рублей в месяц?",
     "simulate", {"scenario": "base", "metrics": ["C_run"], "parameter": "P34", "value": 120000},
     "whatif.P34.120000.base.C_run"),
    ("Каковы подытог упущенной выручки и покрытие оценки по учебным звонкам?", "call_coverage", {},
     "calls.coverage"),
)


class Replay:
    """Эталонный маршрут для проверки контракта инструментов, без модели."""
    model = "scripted-protocol"

    def __init__(self, name, args):
        self.name, self.args = name, args

    def complete(self, messages, tools):
        if messages[-1]["role"] == "tool":
            name, args = "finish", json.loads(messages[-1]["content"])
        else:
            name, args = self.name, self.args
        return {"tool_calls": [{"id": f"c{len(messages)}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}, {}


def compare(live=False):
    client = ChatModel.configured(ROOT) if live else None
    pilot = json.loads((ROOT / "finance_agent/example_overrides.json").read_text(encoding="utf-8"))
    team = {"calls": [{"id": "demo-a", "dept": "sales", "outcome": "refuse"},
                      {"id": "demo-b", "dept": "sales", "outcome": "think"}]}
    baseline = snapshot()
    results = []
    for question, name, args, ref in CASES:
        start = perf_counter()
        original = snapshot(pilot, team)
        elapsed_local = perf_counter() - start
        expected = original["scenarios"]["base"]
        forecast = snapshot({"source": "Учебная гипотеза", "values": {**pilot["values"], "P34": 120000}})
        oracle = {
            "get_metrics": {"value": expected["pb"]},
            "compare_pilot": {"before": baseline["scenarios"]["base"]["net12"], "value": expected["net12"]},
            "simulate": {"before": expected["C_run"], "value": forecast["scenarios"]["base"]["C_run"]},
            "call_coverage": original["callEstimates"]["summary"],
        }[name]
        start = perf_counter()
        tools = FinanceTools(question, pilot, team)
        analysis = run_agent(tools, client if live else Replay(name, args))
        elapsed_agent = perf_counter() - start
        row = analysis["evidence"].get(ref, {})
        success = (analysis["mode"] == "llm" and set(analysis["evidence"]) == {ref}
                   and all(k in row and row[k] == v for k, v in oracle.items()))
        results.append({"question": question, "mode": analysis["mode"] if live else "scripted",
                        "reason": analysis["reason"], "correctAnswer": success,
                        "identicalSnapshot": tools.report == original, "tools": analysis["tools"],
                        "requests": analysis["requests"] if live else 0, "tokens": analysis["tokens"],
                        "v1Ms": round(1000 * elapsed_local, 2), "v2Ms": round(1000 * elapsed_agent, 2)})
    return {"backend": (client.model if client else "unconfigured") if live else "scripted",
            "correct": sum(row["correctAnswer"] for row in results),
            "snapshotsMatched": sum(row["identicalSnapshot"] for row in results),
            "v1MedianMs": statistics.median(r["v1Ms"] for r in results),
            "v2MedianMs": statistics.median(r["v2Ms"] for r in results), "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="прогнать вопросы через настроенный LLM API")
    result = compare(parser.parse_args().live)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    raise SystemExit(0 if result["correct"] == result["snapshotsMatched"] == len(CASES) else 1)

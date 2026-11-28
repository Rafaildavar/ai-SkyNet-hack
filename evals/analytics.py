"""Независимый от набора разработки прогон на размеченных расшифровках heldout.json."""
from collections import defaultdict

from task04.signal_review import data, evaluate, nlp

from .benchmark import CRITICAL, local_analysis, verdict_suite
from .metrics import ABSENT, fraction


def observed(analysis):
    if "error" in analysis:
        return {}
    client = analysis["client"]
    outcome = client["outcome"]["code"]
    return {
        **evaluate.verdicts(analysis),
        **{s["id"]: s["status"] for s in analysis["script"]["steps"]},
        "topic": analysis["topic"],
        "outcome": ("positive" if outcome in {"connect", "agreed", "resolved"} else
                    "negative" if outcome in {"refused", "thinking"} else "unknown"),
        "objections": sorted({o["type"] for o in client["objections"]}),
        "anger": any(s["state"] == "раздражён" for s in client["states"]),
    }


def heldout_suite(cases):
    dialogs, predictions, labels = {}, {}, {}
    rows, by_field = [], defaultdict(list)
    development = data.dialogs()
    ids = {d["id"] for d in development}
    seen = {tuple((t["role"], nlp.norm(t["text"])) for t in d["turns"]) for d in development}
    if not cases:
        raise ValueError("В отложенной выборке нет диалогов.")
    for case in cases:
        did = case["id"]
        transcript = tuple((role, nlp.norm(text)) for role, text in case["turns"])
        if did in ids or not transcript or transcript in seen or not case["labels"]:
            raise ValueError(f"Проверьте пересечение выборок, реплики и разметку диалога {did}.")
        ids.add(did)
        seen.add(transcript)
        turns = data.prepare_turns([{"role": role, "text": text} for role, text in case["turns"]])
        dialogs[did] = {"id": did, "turns": turns}
        predictions[did] = local_analysis(dialogs[did])
        labels[did] = {k: v for k, v in case["labels"].items() if k in CRITICAL}
        fields = observed(predictions[did])
        for field, expected in case["labels"].items():
            actual = fields.get(field, ABSENT)
            if field == "objections":
                expected = sorted(expected)
            passed = actual == expected
            rows.append({"id": did, "field": field, "expected": expected, "actual": actual, "pass": passed})
            by_field[field].append(passed)
    verdicts = verdict_suite(dialogs, predictions, labels)
    return {
        "dialogs": len(dialogs), "cases": rows, "per_field": {k: fraction(sum(v), len(v)) for k, v in by_field.items()},
        "agreement": fraction(sum(r["pass"] for r in rows), len(rows)),
        "critical_recall": verdicts["violation_recall"], "critical_precision": verdicts["violation_precision"],
        "grounding": verdicts["grounding"], "coverage": verdicts["coverage"],
        "errors": {k: v["error"] for k, v in predictions.items() if "error" in v},
    }

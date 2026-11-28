"""Эталоны, прогоны рабочих компонентов и проверки выводов агента."""
import json
from pathlib import Path

from task04.signal_review import data, evaluate, llm, meta

from .metrics import ABSENT, fraction
from .ml import topic_suite
from .agents import policy_suite
from .reviews import review_benchmark

CASES = Path(__file__).with_name("cases.json")
CRITICAL = {"C3", "C4", "C5"}
VIOLATIONS = {"partial", "miss"}


def ground_ok(finding, ids):
    return bool(finding["evidence"]) and set(finding["evidence"] + finding["context"]) <= ids


def verdict_suite(dialogs, predictions, labels):
    rows = []
    evidence = []
    for did, dialog in dialogs.items():
        out = predictions[did]
        predicted = evaluate.verdicts(out)
        ids = {t["id"] for t in dialog["turns"]}
        for f in out["findings"]:
            evidence.append({"dialog": did, "id": f["id"], "pass": ground_ok(f, ids)})
        for code, expected in labels[did].items():
            if code != "topic":
                rows.append({"dialog": did, "criterion": code, "expected": expected,
                             "actual": predicted.get(code, ABSENT)})

    def accuracy(subset):
        return fraction(sum(r["expected"] == r["actual"] for r in subset), len(subset))

    critical = [r for r in rows if r["criterion"] in CRITICAL]
    positives = [r for r in critical if r["expected"] in VIOLATIONS]
    alarms = [r for r in critical if r["actual"] in VIOLATIONS]
    tp = sum(r["actual"] in VIOLATIONS for r in positives)
    return {
        "all": accuracy(rows), "critical": accuracy(critical),
        "coverage": fraction(sum(r["actual"] not in (ABSENT, "check") for r in rows), len(rows)),
        "violation_recall": fraction(tp, len(positives)), "violation_precision": fraction(tp, len(alarms)),
        "grounding": fraction(sum(r["pass"] for r in evidence), len(evidence)),
        "invalid_evidence": [r for r in evidence if not r["pass"]],
        "per_criterion": {c: accuracy([r for r in rows if r["criterion"] == c])
                          for c in sorted({r["criterion"] for r in rows})},
        "cases": rows,
    }


def grade_anchor(case, out, dialog):
    ids = {t["id"] for t in dialog["turns"]}
    if not set(case["refs"]) <= ids:
        raise ValueError(f"Ошибка эталона реплик в {case['id']}")
    findings = [f for f in out["findings"] if f["criterion"] == case["criterion"]]
    actual = evaluate.verdicts(out).get(case["criterion"], ABSENT)
    grounded = any(f["verdict"] == case["verdict"] and ground_ok(f, ids)
                   and set(case["refs"]) <= set(f["evidence"] + f["context"]) for f in findings)
    return {"id": case["id"], "criterion": case["criterion"], "description": case["description"],
            "expected": case["verdict"], "refs": case["refs"], "actual": actual,
            "pass": actual == case["verdict"] and grounded,
            **({"error": out["error"]} if "error" in out else {}),
            "findings": [{"verdict": f["verdict"], "evidence": f["evidence"], "context": f["context"]} for f in findings]}


def local_analysis(dialog):
    try:
        return meta.analyze(dialog, "local")
    except Exception as exc:
        return {"findings": [], "error": f"{type(exc).__name__}: {exc}"}


def benchmark(cases, mode, repeats):
    if mode == "hybrid" and not llm.configured():
        raise ValueError("Для hybrid задайте LLM_BASE_URL и параметры модели в окружении.")
    topics = topic_suite(cases["topics"], mode, repeats)
    available = {d["id"]: d for d in data.dialogs()}
    dialogs = {did: available[did] for did in cases["development_dialogs"]}
    labels = data.gold()["labels"]
    outputs = {did: local_analysis(dialog) for did, dialog in dialogs.items()}
    verdicts = verdict_suite(dialogs, outputs, labels)
    anchors, null_anchors = [], []
    empty = {"findings": []}
    for case in cases["regressions"]:
        if "dialog" in case:
            dialog, out = dialogs[case["dialog"]], outputs[case["dialog"]]
        else:
            dialog = {"turns": data.prepare_turns([{"role": r, "text": t} for r, t in case["turns"]])}
            out = local_analysis(dialog)
        anchors.append(grade_anchor(case, out, dialog))
        null_anchors.append(grade_anchor(case, empty, dialog)["pass"])
    null = verdict_suite(dialogs, dict.fromkeys(dialogs, empty), labels)
    policies, errors = policy_suite(dialogs["D-1042"], outputs["D-1042"])
    return {
        "topics": topics, "verdicts": verdicts, "anchors": anchors, "reviews": review_benchmark(),
        "policies": policies, "policy_errors": errors,
        "analysis_errors": {did: out["error"] for did, out in outputs.items() if "error" in out},
        "null": {"verdicts": null["all"], "anchors": fraction(sum(null_anchors), len(null_anchors))},
    }


def load_cases():
    return json.loads(CASES.read_text(encoding="utf-8"))

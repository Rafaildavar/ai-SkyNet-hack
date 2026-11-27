"""Эталоны, прогоны рабочих компонентов и проверки выводов агента."""
import json
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from task04.signal_review import data, evaluate, llm, meta, nlp, topics

from .metrics import classification, fraction, pass_k
from .reviews import mentor_trace, review_benchmark

CASES = Path(__file__).with_name("cases.json")
CRITICAL = {"C3", "C4", "C5"}
VIOLATIONS = {"partial", "miss"}
ABSENT = "нет вывода"


def topic_trial(turns, labels, mode):
    if mode == "local":
        prediction = topics.predict(turns)
        source = prediction["model"]
    else:
        source = llm.model_name()
        # Изолированный пустой кэш для каждого запроса, включая повторы.
        with TemporaryDirectory() as tmp, patch.object(llm, "CACHE", Path(tmp)):
            prediction = llm.topic(turns, labels)
    label = prediction["topic"]
    if label not in labels:
        raise ValueError("Тема вне списка")
    confidence = prediction["confidence"]
    return {"prediction": label, "model": source,
            "uncertain": confidence is not None and confidence < meta.TOPIC_MIN_CONFIDENCE}


def topic_suite(cases, mode, repeats):
    labels = data.topics_week()["topics"]
    training = {nlp.norm(text) for _, text in data.load("topics_train.json")["examples"]}
    seen = set()
    rows = []
    for case in cases:
        text = nlp.norm(case["text"])
        if text in training or text in seen or case["expected"] not in labels:
            raise ValueError(f"Проверьте эталон темы {case['id']}.")
        seen.add(text)
        turns = data.prepare_turns([{"role": "c", "text": case["text"]}])
        trials = []
        for _ in range(repeats):
            try:
                trials.append(topic_trial(turns, labels, mode))
            except (OSError, HTTPException) as exc:
                reason = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
                raise RuntimeError(f"{case['id']}: сбой окружения ({reason}), серия прервана.") from None
            except Exception as exc:
                trials.append({"prediction": ABSENT, "model": None, "uncertain": None, "error": type(exc).__name__})
        rows.append({"id": case["id"], "expected": case["expected"], "trials": trials})
    pairs = [(r["expected"], r["trials"][0]["prediction"]) for r in rows]
    stability = pass_k([[t["prediction"] == r["expected"] for t in r["trials"]] for r in rows])
    return classification(pairs, labels) | {"stability": stability, "cases": rows}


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


def policy_suite(dialog, local):
    # Подставляем только внешний ответ. Граундинг и арбитраж выполняет код приложения.
    def binding_and_score():
        fake = {"topic": local["topic"], "confidence": local["topicConfidence"] or 0.9, "score": -100,
                "findings": [{"criterion": "C3", "verdict": "ok", "evidence": ["T999"]}]}
        with patch.object(llm, "configured", return_value=True), patch.object(llm, "topic", return_value=fake) as stub:
            hybrid = meta.analyze(dialog, "hybrid")
        return (stub.call_count == 1 and hybrid["mode"] == "hybrid" and hybrid["topicModel"] == "LLM"
                and any(f["binding"] for f in local["findings"]) and hybrid["findings"] == local["findings"]
                and hybrid["competencies"]["avg"] == local["competencies"]["avg"])

    def model_timeout():
        with patch.object(llm, "configured", return_value=True), patch.object(llm, "topic", side_effect=TimeoutError("учебный тайм-аут")):
            fallback = meta.analyze(dialog, "hybrid")
        return (fallback["mode"] == "local" and fallback["topic"] == local["topic"]
                and fallback["findings"] == local["findings"] and any("тайм-аут" in n for n in fallback["notes"]))

    def invalid_references():
        raw = [{"criterion": "C3", "verdict": "miss", "evidence": ["T6", "T999"], "context": ["T998"]},
               {"criterion": "C4", "verdict": "miss", "evidence": ["T999"]},
               {"criterion": "C999", "verdict": "miss", "evidence": ["T6"]}]
        cleaned, dropped = meta.ground(raw, dialog["turns"], "учебная модель")
        return (dropped == 1 and len(cleaned) == 2 and cleaned[0]["criterion"] == "C3"
                and cleaned[0]["evidence"] == ["T6"] and cleaned[0]["context"] == []
                and cleaned[1]["criterion"] == "C4" and not cleaned[1]["evidence"] and cleaned[1]["verdict"] == "check")

    checks, errors = {}, {}
    for probe in (binding_and_score, model_timeout, invalid_references, mentor_trace):
        try:
            checks[probe.__name__] = probe()
        except Exception as exc:
            checks[probe.__name__] = False
            errors[probe.__name__] = f"{type(exc).__name__}: {exc}"
    return checks, errors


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

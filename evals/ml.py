"""Классификация тем, матрица ошибок, уверенность и повторяемость."""
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from task04.signal_review import data, llm, meta, nlp, topics

from .metrics import ABSENT, classification, fraction, pass_k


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
            "confidence": confidence,
            "uncertain": confidence is not None and confidence < meta.TOPIC_MIN_CONFIDENCE}


def topic_suite(cases, mode, repeats):
    labels = data.topics_week()["topics"]
    training = {nlp.norm(text) for _, text in data.load("topics_train.json")["examples"]}
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Нужен непустой набор тем с уникальными ID.")
    seen = set()
    rows = []
    for case in cases:
        text = nlp.norm(case["text"])
        if not text or text in training or text in seen or case["expected"] not in labels:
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
    confident = [r for r in rows if r["trials"][0].get("confidence") is not None and not r["trials"][0]["uncertain"]]
    return classification(pairs, labels) | {
        "stability": stability, "cases": rows,
        "confident_coverage": fraction(len(confident), len(rows)),
        "confident_accuracy": fraction(sum(r["expected"] == r["trials"][0]["prediction"] for r in confident), len(confident)),
        "prediction_errors": sum("error" in t for r in rows for t in r["trials"]),
    }

"""Проверки поведения агентов при контролируемых ответах провайдера."""
from importlib.util import find_spec
from unittest.mock import patch

from task04.signal_review import llm, meta

from .reviews import mentor_trace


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
    probes = [binding_and_score, model_timeout, invalid_references]
    if find_spec("training_service.agents") is not None:
        probes.append(mentor_trace)
    for probe in probes:
        try:
            checks[probe.__name__] = probe()
        except Exception as exc:
            checks[probe.__name__] = False
            errors[probe.__name__] = f"{type(exc).__name__}: {exc}"
    return checks, errors

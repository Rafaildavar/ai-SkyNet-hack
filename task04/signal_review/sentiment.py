"""ML-субагент: тональность реплик клиента по тексту (негатив / нейтрально / позитив).

Классификатор — textclf.TextClassifier, обучен на data/sentiment_train.json.
Для разговора считается траектория: с каким настроем клиент пришёл, с каким ушёл,
где был самый негативный момент. Каждый вывод ссылается на номер реплики.
Тональность по голосу считает отдельный модуль ser.py; здесь только слова.
"""
from functools import lru_cache

from .data import load
from .textclf import TextClassifier

LABELS = ("негатив", "нейтрально", "позитив")
SHORT_NEUTRAL = 2  # «да», «20 48 113»: без оценочных слов такие ответы считаются нейтральными
MIN_CONFIDENCE = 0.45


@lru_cache
def _model() -> TextClassifier:
    return TextClassifier(load("sentiment_train.json")["examples"], C=5.0)


def model_name() -> str:
    return _model().name


def classify(text: str) -> dict:
    """Метка, уверенность и score от −1 (негатив) до +1 (позитив)."""
    label, conf, probs = _model().predict(text)
    score = probs.get("позитив", 0.0) - probs.get("негатив", 0.0)
    if conf < MIN_CONFIDENCE:
        label = "нейтрально"
    if label == "нейтрально":
        score = 0.0  # неуверенный или нейтральный ответ не двигает траекторию разговора
    return {"label": label, "confidence": round(conf, 2), "score": round(score, 2)}


def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 2) if xs else None


def analyze(turns: list[dict]) -> dict:
    """Тональность каждой реплики клиента и траектория разговора."""
    rows = []
    for i, t in enumerate(turns):
        if t["role"] != "c" or not t["text"].strip():
            continue
        r = classify(t["text"])
        if len(t["text"].split()) <= SHORT_NEUTRAL and r["confidence"] < 0.6:
            r["label"], r["score"] = "нейтрально", 0.0
        rows.append({"turn": t["id"], "index": i, **r})
    if not rows:
        return {"model": model_name(), "turns": [], "overall": None, "start": None, "end": None,
                "trend": None, "worst": None, "shares": {}}
    k = max(1, len(rows) // 3)
    start, end = _mean([r["score"] for r in rows[:k]]), _mean([r["score"] for r in rows[-k:]])
    delta = end - start
    trend = "улучшилось" if delta >= 0.25 else "ухудшилось" if delta <= -0.25 else "без изменений"
    worst = min(rows, key=lambda r: r["score"])
    shares = {lab: round(sum(r["label"] == lab for r in rows) / len(rows), 2) for lab in LABELS}
    overall = _mean([r["score"] for r in rows])
    label = "негатив" if overall <= -0.2 else "позитив" if overall >= 0.2 else "нейтрально"
    return {"model": model_name(), "turns": rows, "overall": overall, "overallLabel": label,
            "start": start, "end": end, "trend": trend,
            "worst": {"turn": worst["turn"], "score": worst["score"]} if worst["label"] == "негатив" else None,
            "shares": shares}

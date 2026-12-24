"""Второе мнение об интонации: модель, которая слушает звук целиком (GigaChat Audio, Qwen3-Omni) на сервере компании.

Включается настройкой tone — имя провайдера с "audio": true в providers.json. Протокол OpenAI, звук в поле input_audio, так его принимает vLLM.
Голос нельзя обезличить, поэтому внешним провайдерам записи не отправляются. Если модель не ответила, остаётся мнение GigaAM-Emo.
"""
import base64
import io
import math
import re
import sys

import httpx
import numpy as np
import soundfile as sf

from . import config, llm

sys.path.insert(0, str(config.REPO / "task04"))
from signal_review.audio import pieces, strongest  # noqa: E402

SR = 16000
MIN_SPEECH = 1.0  # с. «Да» и «алло» обе модели путают
WORDS = {"angry": "злость", "neutral": "нейтрально", "positive": "радость", "sad": "грусть"}
ASK = ("Определи эмоцию говорящего по голосу: интонации, громкости и темпу речи. "
       "Ответь одним словом из списка: злость, нейтрально, радость, грусть.")
TIMEOUT = httpx.Timeout(float(config.env("SIGNAL_TONE_TIMEOUT", "30")), connect=3)


def ready() -> list[str]:
    return [n for n, p in llm.providers().items() if p.get("audio") and not p.get("external")]


def _class(text: str) -> str | None:
    t = re.sub(r"[^а-яё]", "", text.lower())
    return next((c for c, w in WORDS.items() if t and (w.startswith(t) or t.startswith(w[:4]))), None)


def listen(name: str, seg: np.ndarray) -> dict | None:
    """→ вероятности четырёх эмоций или None, если модель ответила не по делу. Сервер, который не отдаёт вероятности слов, даёт просто ответ, ему верим на 85%."""
    p = llm.providers().get(name) or {}
    if not p.get("audio") or p.get("external"):
        raise llm.Unavailable(f"{name}: не локальная модель для звука")
    f = io.BytesIO()
    sf.write(f, np.clip(seg, -1, 1), SR, format="WAV", subtype="PCM_16")
    try:
        r = httpx.post(p["url"].rstrip("/") + "/chat/completions", timeout=TIMEOUT, json={
            "model": p["model"], "temperature": 0, "max_tokens": 6, "logprobs": True, "top_logprobs": 20, "messages": [{"role": "user", "content": [
                {"type": "input_audio", "input_audio": {"data": base64.b64encode(f.getvalue()).decode(), "format": "wav"}},
                {"type": "text", "text": p.get("ask", ASK)}]}], **p.get("extra", {})})
        r.raise_for_status()
        ch = r.json()["choices"][0]
        said = _class(ch["message"]["content"])
        if not said:  # отказ отвечать на брань или слово не из списка: по этой реплике мнения нет, но модель жива
            return None
        got = dict.fromkeys(WORDS, 0.0)
        for t in (((ch.get("logprobs") or {}).get("content") or [{}])[0].get("top_logprobs") or []):
            c = _class(t["token"])
            if c:
                got[c] += math.exp(t["logprob"])
        if got[said] <= 0:
            got = {c: .85 if c == said else .05 for c in WORDS}
        s = sum(got.values())
        return {c: v / s for c, v in got.items()}
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as e:
        raise llm.Unavailable(f"{name}: {type(e).__name__}") from e


def judge(role: str, own: dict, other: dict) -> dict:
    """Вторая модель уточняет только злость: в остальных эмоциях она слабее своих моделей (docs/AUDIT.md).
    Раздражение менеджера — обвинение, нужно согласие обеих, берётся меньшее. Для клиента среднее: ложных отметок вдвое меньше, а найдено столько же."""
    a = min(own["angry"], other["angry"]) if role == "o" else (own["angry"] + other["angry"]) / 2
    k = (1 - a) / max(1 - own["angry"], 1e-6)
    p = {**{c: v * k for c, v in own.items()}, "angry": a}
    s = sum(p.values())
    return {c: round(v / s, 3) for c, v in p.items()}


class Second:
    """Спрашивает вторую модель по каждой реплике. После первой ошибки до конца звонка не спрашивает: сервер лёг, ждать его 40 раз незачем."""

    def __init__(self, name: str):
        self.name, self.asked, self.down = name, 0, None

    def __call__(self, role: str, seg: np.ndarray, own: dict | None) -> dict | None:
        if not own or self.down or len(seg) < SR * MIN_SPEECH:
            return own
        try:
            said = [p for p in (listen(self.name, s) for s in pieces(seg)) if p]
        except llm.Unavailable as e:
            self.down = str(e)
            return own
        self.asked += 1
        return judge(role, own, strongest(said)) if said else own

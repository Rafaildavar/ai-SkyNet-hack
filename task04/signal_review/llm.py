"""LLM-субагент: определяет тему обращения и коротко описывает, что происходит в разговоре.

Баллы и вердикты модель не ставит — их считают NLP-правила и ML, чтобы оценка была воспроизводимой.

Работает с любой OpenAI-совместимой моделью: облачной или локальной (Ollama, LM Studio, vLLM).
Переменные окружения: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL.
"""
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path


WHO = {"o": "Оператор", "c": "Клиент"}


def configured() -> bool:
    return bool(os.environ.get("LLM_BASE_URL"))


def model_name() -> str:
    return os.environ.get("LLM_MODEL", "gpt-4o-mini")


def topic_prompt(turns: list[dict], topics: list[str]) -> str:
    talk = "\n".join(f'{t["id"]} [{WHO[t["role"]]}]: {t["text"]}' for t in turns[:12])
    return f"""Определи тему обращения клиента интернет-провайдера и коротко опиши, что происходит в разговоре.

Темы (выбери ровно одну): {"; ".join(topics)}.

Верни только JSON: {{"topic": "...", "confidence": 0.0-1.0, "about": "1-2 предложения: чего хочет клиент и чем закончился разговор"}}

РАЗГОВОР:
{talk}"""


CACHE = Path(__file__).resolve().parent.parent / ".llm_cache"


def ask(prompt: str) -> str:
    """Запрос к модели. Ответы кэшируются по хэшу модели и промпта: повторный разбор того же звонка мгновенный."""
    key = hashlib.sha256((os.environ.get("LLM_BASE_URL", "") + "\n" + model_name() + "\n" + prompt).encode()).hexdigest()[:32]
    hit = CACHE / f"{key}.txt"
    if hit.exists():
        return hit.read_text("utf-8")
    out = _ask(prompt)
    CACHE.mkdir(exist_ok=True)
    hit.write_text(out, "utf-8")
    return out


def _ask(prompt: str) -> str:
    body = json.dumps({"model": model_name(), "temperature": 0.1, "response_format": {"type": "json_object"}, "messages": [
        {"role": "system", "content": "Отвечай только валидным JSON."}, {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("LLM_API_KEY", "none")})
    with urllib.request.urlopen(req, timeout=int(os.environ.get("LLM_TIMEOUT", 300))) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def topic(turns: list[dict], topics: list[str]) -> dict:
    """Тема и суть диалога. Баллы и вердикты LLM не ставит: их считают NLP-правила и ML."""
    res = parse_json(ask(topic_prompt(turns, topics)))
    try:
        res["confidence"] = round(max(0.0, min(1.0, float(res.get("confidence", 0.7)))), 2)
    except (TypeError, ValueError):
        res["confidence"] = 0.7
    return res


def parse_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)  # «думающие» модели (qwen3 и др.)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("Модель не вернула JSON")
    raw = text[a:b + 1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:  # частые ошибки локальных моделей: висячие запятые
        return json.loads(re.sub(r",\s*([}\]])", r"\1", raw))

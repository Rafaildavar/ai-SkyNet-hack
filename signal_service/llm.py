"""Кто оценивает звонок: правила без LLM, локальная модель (Ollama) или любой OpenAI-совместимый сервер.

Провайдеры описаны в signal_service/providers.json, выбор — настройкой provider. Ключ лежит только в переменной окружения,
имя которой указано в key_env. Для внешних провайдеров (external: true) личные данные маскируются до отправки.
"""
import json
import os
import re

import httpx

from . import config

TIMEOUT = httpx.Timeout(float(config.env("SIGNAL_LLM_TIMEOUT", "240")), connect=5)
PII = [(re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[почта]"),
       (re.compile(r"(?<!\d)(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)"), "[телефон]"),
       (re.compile(r"(?i)\b(ул(?:ица|ице|ицы|\.)|проспекте?|пр-т|переулок|набережная|шоссе|бульвар)\s+[А-ЯЁа-яё-]+(?:[\s,]+(?:д(?:ом)?\.?\s*)?\d+\w?)?"), "[адрес]"),
       (re.compile(r"(?i)\b(квартира|кв\.?|дом|корпус)\s*\d+\w?"), r"\1 [номер]"),
       (re.compile(r"(?<![\d,.])\d(?:[\s-]?\d){6,}(?![\d,.])"), "[номер]")]


class Unavailable(RuntimeError):
    """Провайдер не ответил или ответил не тем. Звонок вернётся в очередь."""


def mask(text: str) -> str:
    for rx, to in PII:
        text = rx.sub(to, text)
    return text


def providers() -> dict:
    path = config.ROOT / "providers.json"
    return {p["name"]: p for p in json.loads(path.read_text("utf-8"))} if path.exists() else {}


def describe() -> list[dict]:
    """Для администратора: что подключено. Без ключей."""
    out = [{"name": "rules", "kind": "rules", "model": None, "external": False, "ready": True}]
    for p in providers().values():
        out.append({"name": p["name"], "kind": p["kind"], "model": p["model"], "external": bool(p.get("external")),
                    "ready": not p.get("key_env") or bool(os.environ.get(p["key_env"]))})
    return out


def ask(name: str, system: str, user: str, schema: dict) -> tuple[dict, str]:
    """→ (разобранный JSON, имя модели)."""
    p = providers().get(name)
    if not p:
        raise Unavailable(f"провайдер {name} не описан в providers.json")
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": mask(user) if p.get("external") else user}]
    try:
        if p["kind"] == "ollama":
            r = httpx.post(p["url"].rstrip("/") + "/api/chat", timeout=TIMEOUT, json={
                "model": p["model"], "messages": msgs, "stream": False, "think": False, "format": schema, "keep_alive": p.get("keep_alive", "20s"),
                "options": {"temperature": 0, "seed": 7, "num_ctx": p.get("num_ctx", 16384)}})
            r.raise_for_status()
            text = r.json()["message"]["content"]
        else:
            key = os.environ.get(p["key_env"]) if p.get("key_env") else None
            if p.get("key_env") and not key:
                raise Unavailable(f"не задана переменная {p['key_env']}")
            r = httpx.post(p["url"].rstrip("/") + "/chat/completions", timeout=TIMEOUT, headers={"Authorization": f"Bearer {key}"} if key else {}, json={
                "model": p["model"], "messages": msgs, "temperature": 0, "seed": 7, "response_format": {"type": "json_object"}, **p.get("extra", {})})
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"]
        return parse(text), p["model"]
    except httpx.HTTPStatusError as e:
        raise Unavailable(f"{name}: HTTP {e.response.status_code}") from e
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as e:
        raise Unavailable(f"{name}: {type(e).__name__}") from e


def parse(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    a, b = text.find("{"), text.rfind("}")
    out = json.loads(re.sub(r",\s*([}\]])", r"\1", text[a:b + 1]))
    if not isinstance(out, dict):
        raise ValueError("не объект")
    return out

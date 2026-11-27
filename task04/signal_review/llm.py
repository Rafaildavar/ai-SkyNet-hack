"""LLM-субагент: смысловая оценка (качество выполнения, «ответил ли по существу», тон).

Работает с любой OpenAI-совместимой моделью: облачной или локальной (Ollama, LM Studio, vLLM).
Переменные окружения: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL.
"""
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

from .data import catalog, checklist, criteria

WHO = {"o": "Оператор", "c": "Клиент"}


def configured() -> bool:
    return bool(os.environ.get("LLM_BASE_URL"))


def model_name() -> str:
    return os.environ.get("LLM_MODEL", "gpt-4o-mini")


def build_prompt(turns: list[dict], topics: list[str], facts: list[dict] | None = None) -> str:
    crit = "\n".join(f'{c["id"]} «{c["name"]}» (вес {c["weight"]}{", критичный" if c.get("critical") else ""}): {c["rule"]}' for c in criteria())
    cat = catalog()
    tariffs = "\n".join(
        f'{t["name"]}: {t["speed"]}, {t["promo"]} ₽/мес по акции, после акции {t["afterPromo"]} ₽/мес помесячно или {t.get("afterPromoAnnual", t["afterPromo"])} ₽/мес при годовой оплате, '
        f'для активации внести на счёт {t["activation"]} ₽; включено: {t["includes"]}' for t in cat["tariffs"])
    eq = "; ".join(f'{e["name"]} — {e["price"]} ₽' for e in cat["equipment"])
    talk = "\n".join(f'{t["id"]} [{WHO[t["role"]]}]: {t["text"]}' for t in turns)
    facts_block = ""
    if facts:
        lines = "\n".join(f'- {f["criterion"]} {f["verdict"]}: {f["title"]} ({", ".join(f["evidence"])})' for f in facts if f.get("binding"))
        facts_block = f"""
ФАКТЫ, УЖЕ ПРОВЕРЕННЫЕ ПРАВИЛАМИ (порядок реплик, суммы, номера заявок). Не спорь с ними, можешь только объяснить и дать совет:
{lines}
Твоя задача в первую очередь: смысловые критерии C2 и C7, качество ответов в C3 и примеры фраз.
"""
    return f"""Ты агент контроля качества поддержки интернет-провайдера SkyNet. Разбери завершённый учебный разговор оператора с клиентом по критериям и помоги руководителю дать оператору обратную связь.

КРИТЕРИИ:
{crit}

КАТАЛОГ (skynet.ru, просмотр 27.11.2026):
{tariffs}
{cat["promoRules"]}
Оборудование: {eq}
{facts_block}
ПРАВИЛА:
- Каждый вывод опирается на номера реплик (evidence), например ["T6","T7"]. Текст реплик не цитируй, только номера.
- context: реплики, которые показывают, как продолжился разговор.
- Если ответ на вопрос дан позже, это partial, а не miss; укажи реплику с ответом в context.
- Если не уверен или данных не хватает, ставь verdict "check" и confidence "низкая".
- Не придумывай условия, которых нет в каталоге.
- Отметь удачные эпизоды (verdict "ok").
- Не больше 7 выводов. Пиши по-русски, коротко.
- topic: тема обращения по первым репликам клиента, ровно одна из списка: {"; ".join(topics)}.

Верни только JSON без пояснений:
{{"topic":"...","summary":"2-3 предложения","findings":[{{"criterion":"C3","verdict":"miss|partial|check|ok","confidence":"высокая|средняя|низкая","title":"...","reasoning":"...","evidence":["T6"],"context":["T11"],"suggestion":"...","betterPhrase":"..."}}]}}

РАЗГОВОР:
{talk}"""


CACHE = Path(__file__).resolve().parent.parent / ".llm_cache"


def ask(prompt: str) -> str:
    """Запрос к модели. Ответы кэшируются по хэшу модели и промпта: повторный разбор того же звонка мгновенный."""
    key = hashlib.sha256((model_name() + "\n" + prompt).encode()).hexdigest()[:32]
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


def coach_prompt(turns: list[dict], comp: dict, cl: dict) -> str:
    ck = checklist()
    talk = "\n".join(f'{t["id"]} [{WHO[t["role"]]}]: {t["text"]}' for t in turns)
    lines = []
    for c, m in zip(comp["items"], ck["competencies"]):
        if c["localScore"] is None:
            continue
        found = "; ".join(f'+ {x["text"]}' for x in c["pos"]) + ("; " if c["pos"] and c["neg"] else "") + "; ".join(f'- {x["text"]}' for x in c["neg"])
        lines.append(f'{c["id"]} «{c["name"]}». Положительные индикаторы: {"; ".join(m["positive"])}. Отрицательные: {"; ".join(m["negative"])}.\n'
                     f'   Правила нашли: {found or "ничего"} → балл по индикаторам {c["localScore"]}.')
    scale = "\n".join(f'{s["score"]}: {s["rule"]}' for s in ck["scale"])
    states = "; ".join(f'{s["turn"]}: {s["state"]}' for s in cl["states"])
    return f"""Ты наставник операторов интернет-провайдера SkyNet. Оцени компетенции оператора по чек-листу и пойми клиента.

ШКАЛА:
{scale}

КОМПЕТЕНЦИИ И НАЙДЕННЫЕ ПРАВИЛАМИ ИНДИКАТОРЫ:
{chr(10).join(lines)}

СОСТОЯНИЕ КЛИЕНТА ПО РЕПЛИКАМ (голос и текст): {states}

ПРАВИЛА:
- Для каждой компетенции из списка поставь балл 1–7 по шкале, учитывая индикаторы правил и смысл разговора.
- comment: одно предложение, что именно сделать оператору лучше. evidence: номера реплик, без цитат.
- clientGoal: одно предложение, чего на самом деле хочет клиент и что для него важно.
- nextBestAction: одно конкретное действие, чтобы клиент подключился и остался после акции. Только честные условия.

Верни только JSON:
{{"clientGoal":"...","nextBestAction":"...","competencies":[{{"id":"K2","score":5,"comment":"...","evidence":["T6"]}}]}}

РАЗГОВОР:
{talk}"""


def coach(turns: list[dict], comp: dict, cl: dict) -> dict:
    return parse_json(ask(coach_prompt(turns, comp, cl)))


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


def analyze(turns: list[dict], topics: list[str], facts: list[dict] | None = None) -> dict:
    return parse_json(ask(build_prompt(turns, topics, facts)))

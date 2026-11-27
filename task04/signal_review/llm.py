"""LLM-субагент: смысловая оценка (качество выполнения, «ответил ли по существу», тон).

Работает с любой OpenAI-совместимой моделью: облачной или локальной (Ollama, LM Studio, vLLM).
Переменные окружения: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL.
"""
import json
import os
import urllib.request

from .data import catalog, criteria

WHO = {"o": "Оператор", "c": "Клиент"}


def configured() -> bool:
    return bool(os.environ.get("LLM_BASE_URL"))


def model_name() -> str:
    return os.environ.get("LLM_MODEL", "gpt-4o-mini")


def build_prompt(turns: list[dict], topics: list[str], facts: list[dict] | None = None) -> str:
    crit = "\n".join(f'{c["id"]} «{c["name"]}» (вес {c["weight"]}{", критичный" if c.get("critical") else ""}): {c["rule"]}' for c in criteria())
    cat = catalog()
    tariffs = "\n".join(
        f'{t["name"]}: {t["speed"]}, {t["promo"]} ₽/мес по акции, после акции {t["afterPromo"]} ₽/мес (учебное допущение), '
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


def ask(prompt: str) -> str:
    body = json.dumps({"model": model_name(), "temperature": 0.1, "messages": [
        {"role": "system", "content": "Отвечай только валидным JSON."}, {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("LLM_API_KEY", "none")})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def parse_json(text: str) -> dict:
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("Модель не вернула JSON")
    return json.loads(text[a:b + 1])


def analyze(turns: list[dict], topics: list[str], facts: list[dict] | None = None) -> dict:
    return parse_json(ask(build_prompt(turns, topics, facts)))

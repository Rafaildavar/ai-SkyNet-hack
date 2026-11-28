"""FinAgent v2. Модель выбирает инструменты и основания, Python вычисляет суммы."""

import json

from .provider import ModelError
from .tools import valid

INSTRUCTION = """Ты финансовый аналитик. Ответь на вопрос вызовами предоставленных функций.
Сначала запроси нужные данные, потом вызови finish с точными refs из ответов инструментов.
Свободный текст не используется. По умолчанию сценарий base. Для сравнения с исходной моделью
используй compare_pilot, для новой гипотезы пользователя simulate, для источника допущения get_input.
Если об одном показателе спрашивают в двух сценариях, получи оба. Выбирай все запрошенные показатели.
При отсутствии данных вызови unavailable. Инструменты исполняются локально, числа выводятся по refs.
"""
MAX_ROUNDS = 6
# Публичный словарь интерфейса. Данные и обоснования из исследования не входят в запрос.
GLOSSARY = """E_tot — годовой эффект, E_cash — маржа, rev_tot — выручка, team_E — эффект команды,
E1 — время руководителей, E2 — подключения, E3 — цена до согласия, E4 — удержание, E5 — повторы.
C_infra — инфраструктура, C_ops — сопровождение, C_run — ежегодные расходы, C_impl — внедрение,
C_y1 — затраты первого года, net12 — чистый эффект первого года, roi12 — ROI, pb — месяц окупаемости.
cost_min — цена минуты, be_conn и be_conn_mgr — подключения для безубыточности отдела и менеджера,
be_uplift — безубыточный прирост, e2_mgr — дополнительные подключения на менеджера,
qa_cost — полный ручной контроль, e_share_profit и e_share_rev — доля прибыли и выручки.
P02 — ARPU, P23 — прирост подключений, P24 — выручка с нового клиента за год, P25 — маржа,
P31 — срок удержания, P34 — аренда GPU в месяц, P37 — стоимость внедрения, P38 — доля монетизации времени.
F05 — цена после акции, F06 — акционная цена. Для иных вводных используй код пользователя."""


def describe(row):
    if "pricedCalls" in row:
        subtotal = row["pricedSubtotalRub"]
        amount = "нет оценки" if subtotal is None else f"{subtotal:,} ₽".replace(",", " ")
        return (f"Подытог по учебным звонкам — {amount}. Оценены {row['pricedCalls']} "
                f"из {row['pricedCalls'] + row['unpricedCalls']} звонков.")

    def quantity(value):
        if value is None:
            return (f"за {row['horizonMonths']} мес. окупаемость не достигнута"
                    if "horizonMonths" in row else "нет оценки")
        unit = row["unit"]
        units = {"RUB/year": "₽/год", "RUB": "₽", "RUB/min": "₽/мин", "month": "мес.",
                 "fraction": "%", "ratio": "×", "connections/month": "подкл./мес.",
                 "connections/manager/month": "подкл./менеджера/мес."}
        number = value * 100 if unit == "fraction" else value
        formatted = f"{number:,.6f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")
        return f"{formatted} {units.get(unit, unit)}"

    scenario = {"base": "Базовый", "conservative": "Консервативный", "optimistic": "Оптимистичный"}
    amount = quantity(row["value"])
    if "before" in row:
        amount = f"{quantity(row['before'])} → {amount}"
    line = f"{scenario[row['scenario']]} сценарий. {row['label']} — {amount.rstrip('.')}."
    if hypothesis := row.get("hypothesis"):
        line += f" В гипотезе «{hypothesis['label']}» принято {hypothesis['value']} {hypothesis['unit']}."
    if "code" in row:
        line += f" По данным источника «{row['source']}»."
    return line


def run_agent(tools, client):
    schemas = tools.schemas()
    parameters = {s["function"]["name"]: s["function"]["parameters"] for s in schemas}
    messages = [{"role": "system", "content": INSTRUCTION + GLOSSARY},
        {"role": "user", "content": tools.question}]
    trace, usage = [], {}
    requests = 0

    def answer(mode, refs=(), reason=None):
        evidence = {ref: tools.evidence[ref] for ref in dict.fromkeys(refs)}
        return {"version": 2, "mode": mode, "model": client.model if client else None,
                "question": tools.question, "reason": reason,
                "answer": "\n".join(describe(row) for row in evidence.values()) or None, "evidence": evidence,
                "tools": trace, "requests": requests, "tokens": usage or None}

    try:
        if client is None:
            raise ModelError("LLM не настроена")
        for _ in range(MAX_ROUNDS):
            requests += 1
            message, billed = client.complete(messages, schemas)
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if isinstance(billed, dict) and type(billed.get(key)) is int:
                    usage[key] = usage.get(key, 0) + billed[key]
            calls = message.get("tool_calls")
            if not calls:
                messages.append({"role": "user", "content": "Продолжи вызовом функции. Для готового ответа используй finish."})
                continue
            if not isinstance(calls, list) or len(calls) > 8:
                raise ModelError("некорректный список вызовов")
            messages.append({"role": "assistant", "content": None, "tool_calls": calls})
            for call in calls:
                if not isinstance(call, dict) or not isinstance(call.get("id"), str):
                    raise ModelError("отсутствует ID вызова")
                spec = call.get("function")
                if not isinstance(spec, dict) or not isinstance(spec.get("name"), str):
                    raise ModelError("неверное описание вызова")
                name = spec["name"]
                trace.append(name)
                try:
                    args = json.loads(spec["arguments"])
                    if name not in parameters or not valid(args, parameters[name]):
                        raise ValueError("Проверь имя инструмента, типы и допустимые аргументы")
                    if name == "finish":
                        if len(calls) != 1 or not all(ref in tools.evidence for ref in args["refs"]):
                            raise ValueError("Запроси основания и вызови finish отдельно с полученными refs")
                        return answer("llm", args["refs"])
                    if name == "unavailable":
                        return answer("unavailable", reason="Для ответа недостаточно данных модели")
                    result = tools.run(name, args)
                except (ValueError, TypeError, KeyError, OverflowError) as exc:
                    result = {"error": str(exc)[:200]}
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(result, ensure_ascii=False)})
        raise ModelError("исчерпан лимит шагов без подтверждённого ответа")
    except ModelError as exc:
        return answer("local_fallback", reason=str(exc))

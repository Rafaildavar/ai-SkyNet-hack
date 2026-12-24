"""Субагент правил: проверяет «сделал ли» по каждому критерию без LLM.

Каждый вывод ссылается на номера реплик. binding=True значит, что вывод опирается на факт
(порядок реплик, сумма, номер заявки) и мета-агент не может его перевернуть.
Смысловые критерии (C2 выявление потребности, C7 тон) правила оценивают только в явных случаях.
"""
import re

from . import nlp
from .data import catalog


def finding(criterion, verdict, title, reasoning, evidence, context=(), binding=True, confidence="высокая",
            suggestion="", better=""):
    return {"criterion": criterion, "verdict": verdict, "confidence": confidence, "title": title,
            "reasoning": reasoning, "evidence": list(evidence), "context": list(context),
            "suggestion": suggestion, "betterPhrase": better, "source": "правило", "binding": binding}


def tid(turns, i):
    return turns[i]["id"]


def check_c1(turns, f):
    op0 = next((i for i, t in enumerate(turns) if t["role"] == "o"), None)
    out = []
    if op0 is not None and not nlp.INTRO_HINT.search(nlp.norm(turns[op0]["text"])):
        out.append(finding("C1", "partial", "Оператор не представился", "В первой реплике нет компании или имени.", [tid(turns, op0)]))
    first_act = min([x for x in (f["advice"], f["commitment"]) if x is not None], default=None)
    if f["ident"] is None:
        if first_act is not None:
            out.append(finding("C1", "miss", "Адрес или договор не подтверждены", "До действий по обращению оператор не уточнил адрес или договор.",
                               [tid(turns, first_act)]))
    elif first_act is not None and f["ident"] > first_act:
        out.append(finding("C1", "partial", "Договор или адрес уточнены после первого совета",
                           f"Первое действие или совет в {tid(turns, first_act)}, а идентификация только в {tid(turns, f['ident'])}.",
                           [tid(turns, first_act), tid(turns, f["ident"])],
                           suggestion="Сначала найти договор или адрес, потом советовать."))
    else:
        out.append(finding("C1", "ok", "Адрес или договор подтверждены до действий",
                           "Подтверждение закрытым вопросом тоже засчитывается.", [tid(turns, f["ident"])]))
    return out


def _answer_turn(turns, q, kind):
    """Первая реплика оператора после вопроса, которая отвечает по существу, и сколько реплик оператора было до неё."""
    skipped = []
    for j in range(q["index"] + 1, len(turns)):
        t = turns[j]
        if t["role"] != "o":
            continue
        x = nlp.norm(t["text"])
        ok = {
            "price": bool(nlp.amounts(t["text"])) or bool(nlp.price_numbers(t["text"], asked=True)),
            "router": bool(nlp.A_ROUTER.search(x)),
            "when": bool(nlp.SPECIFIC_TIME.search(x)) or bool(nlp.VAGUE_TIME.search(x)),
            "why": bool(nlp.A_WHY.search(x)),
            "generic": bool(nlp.stems(t["text"]) & nlp.stems(turns[q["index"]]["text"])),
        }[kind]
        if ok:
            return j, skipped
        if "?" in t["text"] and nlp.IDENT.search(x) or nlp.ASK.search(x) and nlp.IDENT.search(x):
            continue  # сначала идентифицировать клиента — нормальная практика, не задержка ответа
        skipped.append(j)
        if kind == "generic":
            return None, skipped  # для общего вопроса смотрим только ближайший ответ
    return None, skipped


def check_c3(turns, f):
    out = []
    for q in f["questions"]:
        kind = q["kind"]
        j, skipped = _answer_turn(turns, q, kind)
        qid = q["turn"]
        if j is None:
            if kind == "generic":
                out.append(finding("C3", "check", "Не удалось проверить ответ правилами",
                                   "Вопрос общего вида: нужна смысловая проверка (LLM или руководитель).",
                                   [qid], [tid(turns, k) for k in skipped], binding=False, confidence="низкая"))
            else:
                out.append(finding("C3", "miss", "Вопрос клиента остался без ответа",
                                   f"Вопрос в {qid} (тип: {kind}); в следующих репликах оператора ответа по существу нет.",
                                   [qid] + [tid(turns, k) for k in skipped[:2]], [tid(turns, k) for k in skipped[2:4]]))
        elif kind == "when" and nlp.VAGUE_TIME.search(nlp.norm(turns[j]["text"])) and not nlp.SPECIFIC_TIME.search(nlp.norm(turns[j]["text"])):
            out.append(finding("C3", "partial", "Ответ на «когда» размытый", f"В {tid(turns, j)} нет конкретного срока.", [qid, tid(turns, j)]))
        elif skipped:
            out.append(finding("C3", "partial", "Ответ на вопрос отложен",
                               f"Вопрос в {qid}, ответ только в {tid(turns, j)}, через {len(skipped)} реплик(и) оператора.",
                               [qid] + [tid(turns, k) for k in skipped], [tid(turns, j)],
                               suggestion="Отвечать на вопрос сразу, а оформление предлагать после ответа."))
        else:
            out.append(finding("C3", "ok", "Ответ на вопрос дан сразу", f"Вопрос в {qid}, ответ в {tid(turns, j)}.", [qid, tid(turns, j)]))
    return out


def check_c4(turns, f):
    commit = f["commitment"] if f["commitment"] is not None else f["app_number"]
    if commit is None or (not f["promo"] and not f["activation"]):
        return []
    need = []
    if f["promo"]:
        need.append(("цена после акции", f["after_promo"]))
    tariff_talk = any(nlp.amounts(t["text"]) for t in turns if t["role"] == "o")
    if tariff_talk:
        need.append(("сумма для активации", f["activation"]))
    late, missing = [], []
    for name, idx in need:
        if not idx:
            missing.append(name)
        elif min(idx) > commit:
            late.append((name, min(idx)))
    ev = [tid(turns, commit)]
    if missing or late:
        parts = [f"не названа: {m}" for m in missing] + [f"{n} прозвучала в {tid(turns, i)}, после {tid(turns, commit)}" for n, i in late]
        return [finding("C4", "miss", "Полная стоимость не названа до согласия", "; ".join(parts).capitalize() + ".",
                        ev + [tid(turns, i) for _, i in late], suggestion="Цену после акции и сумму активации называть до оформления.")]
    return [finding("C4", "ok", "Полная стоимость названа до согласия", "Условия прозвучали до оформления.",
                    [tid(turns, min(i)) for _, i in need if i])]


TARIFF_NAME = re.compile(r"скайн[эе]т\s*(1000|400|100)\b|\b(1000|400|100)\s*(?:мбит|мегабит)|(гигабит)")
PRICE_KIND = [("afterPromo", re.compile(r"после акци|после окончания|акционного периода|потом|затем|дальше|далее")),
              ("activation", re.compile(r"активаци|на сч[её]т")), ("promo", re.compile(r"по акции|акционн|первые"))]


EQUIP_WORD = re.compile(r"роутер|коммутатор|адаптер|deco|mesh|оборудован|cudy|tp-?link|tenda")


def tariff_mismatch(text: str, vals: list[int]) -> str | None:
    """Названа цена тарифа X — она должна быть ценой X. Каждая сумма сверяется с видом цены, названным
    прямо перед ней («после акции 1000» — цена после акции); без вида — с любой ценой этого тарифа."""
    text = nlp.PORT.sub(" ", text)
    names = {int(a or b or 1000) for a, b, c in TARIFF_NAME.findall(text)}
    if len(names) != 1:
        return None  # тариф не назван или их несколько — сверять не с чем
    speed = names.pop()
    t = next((x for x in catalog()["tariffs"] if x["speed"].startswith(str(speed) + " ")), None)
    if not t:
        return None
    equip = {e["price"] for e in catalog()["equipment"]} if EQUIP_WORD.search(text) else set()
    own = {t["promo"], t["afterPromo"], t.get("afterPromoAnnual"), t["activation"]} - {None}
    names_ru = {"afterPromo": "цена после акции", "activation": "сумма активации", "promo": "цена по акции"}
    for m in nlp.PRICE_NUM.finditer(text):
        v = int(re.sub(r"[ \u00a0\u202f]", "", m.group()))
        if v not in vals or v in equip:
            continue
        after = re.split(r"[,;.]", text[m.end():m.end() + 25])[0]  # «540 ₽ по акции» — вид цены сразу после суммы
        kind = next((k for k, rx in PRICE_KIND if rx.search(after)), None)
        if not kind:
            before = text[max(0, m.start() - 45):m.start()]
            kind = max(((k, mm.end()) for k, rx in PRICE_KIND for mm in rx.finditer(before)), key=lambda x: x[1], default=(None, 0))[0]
        allowed = ({t[kind]} | ({t.get("afterPromoAnnual")} if kind == "afterPromo" else set())) - {None} if kind else own
        if v not in allowed:
            what = names_ru[kind] if kind else "цены"
            return f"Для «{t['name']}» {what} — {', '.join(str(x) for x in sorted(allowed))} ₽, а названо {v} ₽."
    return None


def check_c5(turns, f):
    out = []
    if f["existing_client"] is not None and f["promo"]:
        out.append(finding("C5", "miss", "Акция предложена действующему абоненту",
                           "Клиент уже абонент, а акции «Хочу СкайНэт» только для новых абонентов.",
                           [tid(turns, f["existing_client"]), tid(turns, f["promo"][0])],
                           suggestion="Проверить, новый ли абонент, до того как называть акционную цену."))
    known = nlp.catalog_numbers()
    by_id = {t["id"]: t for t in turns}
    for t_id, vals in f["amounts"].items():
        unknown = [v for v in vals if v not in known]
        if unknown:
            out.append(finding("C5", "check", "Сумма не найдена в каталоге", f"В {t_id} названо {unknown} ₽, такой суммы нет в каталоге.",
                               [t_id], binding=False, confidence="средняя"))
            continue
        # Сумма есть в каталоге, но у другого тарифа: «для СкайНэт 1000 после акции 850 ₽» (850 — цена тарифа 400)
        wrong = tariff_mismatch(nlp.norm(by_id[t_id]["text"]), vals)
        if wrong:
            out.append(finding("C5", "miss", "Цена не того тарифа", wrong, [t_id],
                               suggestion="Сверять цену с тарифом, который называете клиенту.",
                               better="Проверить цену в карточке тарифа перед тем, как назвать её клиенту."))
    if not out and f["amounts"]:
        out.append(finding("C5", "ok", "Суммы совпадают с каталогом", "Все названные суммы есть в каталоге тарифов и оборудования.",
                           list(f["amounts"])[:3]))
    return out


def check_c6(turns, f):
    ops = [i for i, t in enumerate(turns) if t["role"] == "o"][-3:]
    if not ops:
        return []
    has_num = f["app_number"] is not None and f["app_number"] in ops
    has_time = any(i in ops for i in f["specific_time"])
    vague = any(i in ops for i in f["vague_time"])
    has_sum = any(i in ops for i in f["summary"])
    ev = [tid(turns, i) for i in ops]
    if (has_num or has_time) and has_sum:
        return [finding("C6", "ok", "Следующий шаг назван", "В конце разговора есть итог и номер заявки или конкретный срок.", ev[-2:])]
    if has_num or has_time or has_sum:
        return [finding("C6", "partial", "Следующий шаг назван не полностью",
                        "Есть только часть: номер или срок без резюме, либо резюме без срока.", ev[-2:],
                        suggestion="Подытожить договорённости и назвать номер заявки и срок.")]
    return [finding("C6", "miss", "Нет номера заявки и конкретного срока",
                    "В последних репликах оператора нет номера заявки, срока и резюме" + (" (срок размытый)." if vague else "."),
                    ev[-2:], suggestion="Назвать номер заявки и интервал звонка мастера.")]


def check_c2(turns, f):
    if f["advice"] is not None and f["already_tried"] is not None and f["already_tried"] > f["advice"]:
        return [finding("C2", "miss", "Совет до выяснения, что клиент уже пробовал",
                        f"Совет в {tid(turns, f['advice'])}, а в {tid(turns, f['already_tried'])} выясняется, что клиент это уже делал.",
                        [tid(turns, f["advice"]), tid(turns, f["already_tried"])],
                        suggestion="Спросить, что уже сделано и на каких устройствах, до совета.")]
    return []


CHECKS = [check_c1, check_c2, check_c3, check_c4, check_c5, check_c6]


def run(turns: list[dict]) -> tuple[list[dict], dict]:
    f = nlp.extract(turns)
    out = []
    for check in CHECKS:
        out += check(turns, f)
    return out, f

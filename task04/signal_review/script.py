"""Проверка скрипта организаторов: 9 шагов разговора, каждый с репликой-основанием.

Статусы: done (выполнен), partial (частично), missing (пропущен), na (не требовался: например,
возражений не было). Это факты «сделал ли», их LLM не переворачивает.
"""
import re

from . import nlp
from .data import load

GREET = re.compile(r"здравствуй|добрый (день|вечер|утро)|доброе утро|приветству")
NAME_ASK = re.compile(r"как (к вам )?(можно )?обращаться|как вас зовут|ваше имя|фамили|фио|отчеств|[А-ЯЁ][а-яё]+,\s*верно\?")
PURPOSE = re.compile(r"чем помочь|звоним по|звоню по|по вашему обращению|по вашей заявке|оставляли|чем могу помочь|по поводу|цель звонка|звоним (как раз|чтобы)|напомнить|акци\w* заканчива")
NEED_Q = re.compile(r"под какие задачи|для чего|сколько (устройств|человек)|работаете|играете|смотрите|что (для вас )?важно|какая скорость|какой у вас|чем пользуетесь|что сейчас|какой провайдер|как используете")
TARIFF = re.compile(r"мегабит|мбит|хочу ?скайн|тариф|скорост")
BENEFIT = re.compile(r"подойд|хватит|достаточно|для ваш|вам (как раз|подойдет)|под ваши|можно подключ")
EQUIP_C = re.compile(r"роутер|оборудован|аренд|модем|приставк")
VISIT_TIME = re.compile(r"завтра|послезавтра|понедельник|вторник|сред[ау]|четверг|пятниц|суббот|воскресень|\d{1,2}[:.]\d{2}|с \d{1,2} до \d{1,2}|\d{1,2}\s*[–-]\s*\d{1,2}")
VISIT_CTX = re.compile(r"слот|мастер|техник|подключ|визит|приед|провести|удобн|запис")
MODEL_Q = re.compile(r"какой у вас роутер|модел\w* (вашего|роутера|у вас)|что за роутер|есть ли у вас роутер|у вас есть (свой )?роутер|подскажите модель|модель на наклейке|посмотрите модель|отметк\w* 1000|какие порты")
EQUIP_O = re.compile(r"порт|модел|мбит|мегабит|wi-?fi|гигабит|ваш роутер|свой роутер|совмест|подойд")
SUMMARY_PARTS = {
    "тариф": re.compile(r"мегабит|мбит|тариф|хочу ?скайн"),
    "стоимость": nlp.AMOUNT,
    "дата и время": nlp.SPECIFIC_TIME,
    "адрес": re.compile(r"адрес|улиц|квартир|\bдом\b"),
    "оборудование": re.compile(r"роутер|оборудован"),
    "документы и оплата": re.compile(r"паспорт|личн\w* кабинет|оплат"),
}


def steps_meta() -> list[dict]:
    return load("checklist.json")["script"]


def step(sid, status, evidence=(), note=""):
    return {"id": sid, "status": status, "evidence": list(evidence), "note": note}


SUPPORT = {"Пропал интернет", "Низкая скорость", "Не работает роутер"}


def run(turns: list[dict], facts: dict | None = None, objections: list[dict] | None = None, topic: str | None = None,
        needs: list[dict] | None = None) -> list[dict]:
    f = facts or nlp.extract(turns)
    ops = [(i, t) for i, t in enumerate(turns) if t["role"] == "o"]
    norm = {t["id"]: nlp.norm(t["text"]) for t in turns}
    res = []

    # S1 приветствие и обращение
    first = ops[0][1] if ops else None
    early = [t for _, t in ops[:3]]
    greet = first and GREET.search(norm[first["id"]])
    intro = first and nlp.INTRO_HINT.search(norm[first["id"]])
    name = next((t for t in early if NAME_ASK.search(t["text"]) or NAME_ASK.search(norm[t["id"]])), None)
    got = [bool(greet), bool(intro), bool(name)]
    ev = [first["id"]] if first else []
    if name and name["id"] not in ev:
        ev.append(name["id"])
    miss = [n for n, g in zip(("приветствие", "представился", "обращение к клиенту"), got) if not g]
    res.append(step("S1", "done" if all(got) else "partial" if any(got) else "missing", ev,
                    "Нет: " + ", ".join(miss) if miss else "Поздоровался, представился, обратился по имени"))

    # S2 цель звонка
    p = next((t for _, t in ops[:4] if PURPOSE.search(norm[t["id"]])), None)
    res.append(step("S2", "done" if p else "missing", [p["id"]] if p else ev[:1],
                    "Цель звонка названа" if p else "Цель звонка не прозвучала"))

    # S3 адрес
    if f["ident"] is not None:
        res.append(step("S3", "done", [turns[f["ident"]]["id"]], "Адрес или договор подтверждены"))
    else:
        res.append(step("S3", "missing", ev[:1], "Адрес не уточнён"))

    # S4 потребности
    nq = [t for _, t in ops if NEED_Q.search(norm[t["id"]]) and "?" in t["text"]]
    early_needs = [n for n in (needs or []) if any(tid in [t["id"] for t in turns[:4]] for tid in n["turns"])]
    echo = next((t for _, t in ops[:3] if early_needs and re.search(r"понял|понятно|значит|то есть|итак", norm[t["id"]])), None)
    if topic in SUPPORT:
        res.append(step("S4", "na", [], "Сервисное обращение: выявление потребностей для продажи не требуется"))
    elif not nq and echo:
        res.append(step("S4", "done", [echo["id"]], "Клиент сам назвал задачи, оператор их резюмировал"))
    else:
        res.append(step("S4", "done" if len(nq) >= 2 else "partial" if nq else "missing", [t["id"] for t in nq][:3],
                        f"Вопросов о задачах клиента: {len(nq)}" + ("" if len(nq) >= 2 else ". Нужно хотя бы два: задачи и число устройств")))

    # S5 презентация
    pres = [t for _, t in ops if TARIFF.search(norm[t["id"]])]
    if topic in SUPPORT and not pres:
        res.append(step("S5", "na", [], "Сервисное обращение: презентация тарифа не требуется"))
    else:
        pb = [t for t in pres if BENEFIT.search(norm[t["id"]])]
        res.append(step("S5", "done" if pb else "partial" if pres else "missing", [t["id"] for t in (pb or pres)][:2],
                        "Тариф с привязкой к задачам" if pb else "Тариф назван без выгоды для клиента" if pres else "Тариф не презентован"))

    # S6 возражения
    objs = objections or []
    if not objs:
        res.append(step("S6", "na", [], "Возражений не было"))
    else:
        good = [o for o in objs if o["handled"] >= 3]
        evs = [x for o in objs for x in (o["turn"], o["reply"]) if x]
        res.append(step("S6", "done" if len(good) == len(objs) else "partial" if any(o["handled"] for o in objs) else "missing", evs,
                        f"Отработано полностью {len(good)} из {len(objs)} (СВАТ: присоединение, уточнение, довод, направляющий вопрос)"))

    # S7 оборудование
    eq = next((t for t in turns if t["role"] == "c" and EQUIP_C.search(norm[t["id"]])), None)
    if not eq:
        res.append(step("S7", "na", [], "Оборудование клиента не обсуждалось"))
    else:
        i = turns.index(eq)
        ans = next((t for t in turns[i + 1:] if t["role"] == "o" and EQUIP_O.search(norm[t["id"]])), None)
        model_q = any(MODEL_Q.search(norm[t["id"]]) for _, t in ops)
        res.append(step("S7", "done" if ans and model_q else "partial" if ans else "missing", [eq["id"]] + ([ans["id"]] if ans else []),
                        "Совместимость проверена" if ans and model_q else "Оборудование обсудили, но модель роутера клиента не уточнили" if ans else "Вопрос об оборудовании без ответа"))

    # S8 дата визита
    slot = next((t for _, t in ops if VISIT_TIME.search(norm[t["id"]]) and VISIT_CTX.search(norm[t["id"]])), None)
    res.append(step("S8", "done" if slot else "missing", [slot["id"]] if slot else [],
                    "Дата и время визита названы" if slot else "Дата визита не назначена"))

    # S9 резюме: в последних репликах оператора повторены договорённости
    tail = " ".join(norm[t["id"]] for _, t in ops[-3:])
    parts = [k for k, r in SUMMARY_PARTS.items() if r.search(tail)]
    lack = [k for k in SUMMARY_PARTS if k not in parts]
    res.append(step("S9", "done" if len(parts) >= 4 else "partial" if parts else "missing", [t["id"] for _, t in ops[-3:]][-2:],
                    ("В итоге есть: " + ", ".join(parts) if parts else "Итога нет") + (". Не повторены: " + ", ".join(lack) if lack else "")))
    return res


def completion(steps: list[dict]) -> dict:
    need = [s for s in steps if s["status"] != "na"]
    val = {"done": 1, "partial": .5, "missing": 0}
    got = sum(val[s["status"]] for s in need)
    return {"done": sum(s["status"] == "done" for s in need), "total": len(need), "pct": round(got / max(1, len(need)) * 100)}

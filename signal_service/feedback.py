"""Обратная связь менеджеру без участия руководителя.

Текст собирает код из окончательных выводов: цитата, почему это важно, что сказать в следующий раз. Поэтому в нём нет ничего,
чего не было в звонке или в правилах. То, что запись не позволила оценить, в обратную связь не попадает.
По следующим звонкам того же менеджера сервис сам отмечает, исправлена ошибка или повторяется.
"""
import re
from datetime import timezone

from . import db, view
from .arbiter import BAD
from .evaluate import CRITICAL
from .speech import sound

LIMIT = 3  # больше трёх пунктов за раз человек не отработает
STEP_DO = {
    "S1": ("Поздоровайтесь, назовите себя и спросите, как обращаться к клиенту.", "Как к вам можно обращаться?"),
    "S2": ("В начале разговора скажите, зачем звоните.", "Вы оставляли заявку на подключение, удобно сейчас обсудить?"),
    "S3": ("Уточните адрес до того, как обсуждать тариф.", "Подскажите, пожалуйста, адрес подключения?"),
    "S4": ("Задайте хотя бы два вопроса о задачах клиента до того, как предлагать тариф.", "Для чего вам нужен интернет и сколько устройств будет подключено?"),
    "S5": ("Свяжите тариф с тем, что рассказал клиент.", ""),
    "S6": ("Сначала покажите, что услышали возражение, потом уточните причину и предложите решение.", "Понимаю вас. Подскажите, что именно вас беспокоит?"),
    "S7": ("Проверьте, подойдёт ли оборудование клиента.", "Какая у вас модель роутера? Она указана на наклейке снизу."),
    "S8": ("Предложите конкретные день и время.", "Когда вам удобно принять мастера?"),
    "S9": ("В конце повторите тариф, стоимость, адрес и время.", "Давайте всё повторим: тариф, стоимость, адрес и время. Всё верно?"),
}

WHY = {
    "C1": "Без точного адреса или договора дальше можно обсуждать не те условия.",
    "C2": "Клиент уже пробовал то, что вы посоветовали, и чувствует, что его не слушают.",
    "C3": "Клиент задал вопрос и не получил ответа сразу.",
    "C4": "Клиент соглашается, не зная всей суммы, и потом чувствует себя обманутым.",
    "C5": "Клиент услышал условия, которых для него нет.",
    "C6": "Без номера заявки и срока клиент не понимает, что будет дальше.",
    "C7": "Такая фраза отталкивает клиента.",
}
PHRASE = {
    "C1": "Подскажите, пожалуйста, адрес или номер договора?",
    "C2": "Что вы уже пробовали сделать и на каких устройствах?",
    "C4": "Сразу назову все суммы: по акции, после акции и за подключение. Хорошо?",
    "C5": "Вы подключаетесь к нам впервые или уже наш абонент?",
    "C6": "Повторю номер заявки и время визита мастера. Всё верно?",
}


def plain(x: str, key: str = "") -> str:
    """Пояснение для менеджера: предложения с номерами реплик ему ничего не говорят, рядом и так стоит цитата."""
    keep = " ".join(s for s in re.split(r"(?<=[.!?;])\s+", x or "") if not re.search(r"\b[TtТт]\d+\b|реплик", s)).rstrip(";,: ")
    keep += "." if keep and keep[-1] not in ".!?…" else ""
    return " ".join(v for v in (keep[:1].upper() + keep[1:], WHY.get(key, "")) if v)


def marks(ev: dict) -> dict:
    """Что в звонке оценено: код пункта → нарушен ли он. Спорные шаги и неоценённые критерии не входят."""
    out = {f["criterion"]: False for f in ev["analysis"]["findings"] if f["verdict"] == "ok"}
    out |= {f["criterion"]: True for f in ev["analysis"]["findings"] if f["verdict"] in BAD}
    return out | {s["id"]: s["value"] < 1 for s in ev["steps"] if s["value"] in (0, .5, 1) and not s["disputed"]
                  and len({x["status"] for x in (s["rule"], s["llm"]) if x and x["status"] != "check"}) == 1}


def build(ev: dict, turns: list[dict], au: dict) -> dict:
    said = {t["id"]: t for t in turns}

    def quote(ids, who=None):
        t = next((said[i] for i in ids if i in said and who in (None, said[i]["role"])), None)
        return {"turn": t["id"], "who": "вы" if t["role"] == "o" else "клиент", "text": t["text"]} if t else None
    ok, fix = [], []
    m = marks(ev)
    for f in ev["analysis"]["findings"]:
        if f["verdict"] in BAD and f["criterion"] not in {x["key"] for x in fix}:
            fix.append({"key": f["criterion"], "critical": f["criterion"] in CRITICAL, "weight": 2 * (f["criterion"] in CRITICAL) + (f["verdict"] == "miss"), "title": f["title"], "why": plain(f["reasoning"], f["criterion"]),
                        "do": f.get("suggestion") or "", "phrase": "" if f["title"] == "Цена не того тарифа" else PHRASE.get(f["criterion"], ""), "quote": quote(f["evidence"])})
    for s in ev["steps"]:
        got = s["llm"] or s["rule"] or {}
        ids = [*(s["rule"] or {}).get("evidence", []), *(s["llm"] or {}).get("evidence", [])]
        if m.get(s["id"]) is False:
            ok.append({"key": s["id"], "title": s["name"], "quote": quote(ids, "o")})
        elif m.get(s["id"]):
            do, phrase = STEP_DO.get(s["id"], ("", "")) if ev["script"]["id"] == "default" else ("", "")
            fix.append({"key": s["id"], "critical": False, "weight": .5 if s["value"] == 0 else 0, "title": f"{s['name']}: " + ("пропущено" if s["value"] == 0 else "сделано частично"),
                        "why": plain(got.get("reason") or got.get("note")), "do": do, "phrase": phrase, "quote": quote(ids, "o") if s["value"] else None})
    fix = sorted(fix, key=lambda x: -x["weight"])[:LIMIT]
    for x in fix:
        del x["weight"]
    ok = [x for x in ok if x["quote"]][:LIMIT]
    tone = []
    if not sound(au):  # громкость и перебивания измеримы только на чёткой записи с двумя каналами
        loud = next((t for t in turns if t["role"] == "o" and t["label"] == "повышенный тон"), None)
        if loud:
            tone.append(f"В реплике «{short(loud['text'])}» вы говорили заметно громче обычного ({loud['d_db']:+.0f} дБ).")
        if au["interrupts"]["o"] >= 3:
            tone.append(f"Вы начинали говорить, пока говорил клиент: {au['interrupts']['o']} раз.")
    advice = [a for a in ev["advice"] if a["advice"] and plain(a["advice"])][:1] if len(fix) < LIMIT else []
    out = {"score": ev["score"], "good": ok, "improve": fix, "tone": tone, "advice": advice, "not_rated": [u["title"] for u in ev["unrated"]]}
    return out | {"text": text(out)}


def short(x: str, n: int = 110) -> str:
    return x if len(x) <= n else x[:n].rsplit(" ", 1)[0] + "…"


def text(f: dict) -> str:
    out = [f"Оценка звонка: {f['score']} из 100." if f["score"] is not None else "Звонок разобран."]
    if f["good"]:
        out += ["", "Что получилось:"] + [f"• {x['title']}: «{short(x['quote']['text'])}»" for x in f["good"]]
    if f["improve"]:
        out += ["", "Что исправить:"]
        for i, x in enumerate(f["improve"], 1):
            out.append(f"{i}. {x['title']}." + (" Это критичный пункт." if x["critical"] else ""))
            if x["quote"]:
                out.append(f"   {x['quote']['who'].capitalize()}: «{short(x['quote']['text'])}»")
            out += [f"   {v}" for v in (x["why"], x["do"]) if v]
            if x["phrase"]:
                out.append(f"   Можно сказать так: «{x['phrase']}»")
    else:
        out += ["", "Замечаний нет."]
    if f["tone"]:
        out += ["", "Голос:"] + [f"• {x}" for x in f["tone"]]
    if f["advice"]:
        out += ["", "Совет: " + f["advice"][0]["advice"]]
    return "\n".join(out)


def call(call_id: str) -> dict | None:
    ev, sp = db.latest_evaluation(call_id), db.speech(call_id)
    return build(ev, *sp) if ev and sp else None


def manager(name: str | None, manager_id: str | None = None, days: int = 30) -> dict:
    """Сводка по менеджеру: последние разборы и что стало с каждой ошибкой в следующих звонках."""
    got = view.rows(manager=name, manager_id=manager_id, days=days)  # новые сверху
    seen, calls = {}, []
    for n, (row, ev, au, _) in enumerate(got):
        for k, bad in marks(ev).items():
            seen.setdefault(k, []).append((bad, n))
        if n < 20:
            calls.append({"call_id": row["id"], "external_id": row["external_id"], "date": view.local_day(row).isoformat(), "topic": ev["analysis"]["topic"],
                          "feedback": build(ev, db.speech(row["id"])[0], au)})
    topics = []
    for k, xs in seen.items():
        hits = [n for bad, n in xs if bad]
        if not hits:
            continue
        clean = next(i for i, (bad, _) in enumerate(xs) if bad)  # сколько последних звонков подряд без этой ошибки
        state = "исправлено" if clean >= 2 else "повторяется" if len(hits) >= 2 else "новое"
        row, ev, au, _ = got[hits[0]]
        last = next((x for x in build(ev, db.speech(row["id"])[0], au)["improve"] if x["key"] == k), None)
        name_ = next((f["title"] for f in ev["analysis"]["findings"] if f["criterion"] == k and f["verdict"] in BAD), None) or next((s["name"] for s in ev["steps"] if s["id"] == k), k)
        topics.append({"key": k, "title": name_, "critical": k in CRITICAL, "state": state, "times": len(hits), "clean_since": clean,
                       "last_call": row["id"], "last_date": view.local_day(row).astimezone(timezone.utc).isoformat(), "phrase": last["phrase"] if last else "", "do": last["do"] if last else ""})
    order = {"повторяется": 0, "новое": 1, "исправлено": 2}
    topics.sort(key=lambda t: (order[t["state"]], not t["critical"], -t["times"]))
    scores = [ev["score"] for _, ev, _, _ in got if ev["score"] is not None]
    return {"manager": name or (got[0][0]["manager"] if got else None), "manager_id": manager_id, "days": days, "calls_total": len(got),
            "avg_score": round(sum(scores) / len(scores)) if scores else None, "topics": topics, "calls": calls}

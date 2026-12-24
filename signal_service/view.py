"""Во что превращается результат наружу: карточка для CRM и запись для аналитики РОПа (тот же вид, что task04/data/team.json)."""
import json
import time
from datetime import datetime, timedelta, timezone

from . import db, evaluate  # noqa: F401
from signal_review.evaluate import verdicts

OUTCOME = {"connect": "connect", "resolved": "resolved", "agreed": "callback", "thinking": "think", "refused": "refuse"}
MSK = timezone(timedelta(hours=3))
NOTE = "Оценка и обратная связь поставлены автоматически. Правка руководителя возможна, но не обязательна."


def result(call_id: str) -> dict | None:
    """Исходящая карточка. Полная расшифровка — отдельным запросом: в CRM она уходит только если её попросили."""
    row, ev, sp = db.call_row(call_id), db.latest_evaluation(call_id), db.speech(call_id)
    if not row or not ev or not sp:
        return None
    from . import feedback  # feedback сам читает звонки через view
    au, t = sp[1], ev["analysis"]["client"]
    return {
        "call_id": row["id"], "external_id": row["external_id"], "source": row["source"], "manager": row["manager"], "manager_id": row["manager_id"],
        "dept": row["dept"], "started_at": row["started_at"], "script": ev["script"], "provider": ev["provider"], "model": ev["model"],
        "score": ev["score"], "confidence": ev["confidence"], "doubts": ev["doubts"], "unrated": ev["unrated"], "summary": ev["summary"],
        "steps": [{k: s[k] for k in ("id", "name", "value", "disputed")} | {"evidence": sorted({*(s["rule"] or {}).get("evidence", []), *(s["llm"] or {}).get("evidence", [])}, key=lambda x: int(x[1:]))}
                  for s in ev["steps"]],
        "critical": ev["critical"], "advice": ev["advice"], "outcome": t["outcome"],
        "talk": {"duration_sec": au["duration"], "manager_sec": au["talk"]["o"], "client_sec": au["talk"]["c"], "silence_sec": au["silence"],
                 "manager_interrupts": au["interrupts"]["o"], "client_interrupts": au["interrupts"]["c"]},
        "voice": {"client_mood": ev["client_mood"], "manager_tone": ev["manager_tone"], "mean_db": au["mean_db"],
                  "max_deviation_db": {w: max((t["d_db"] for t in sp[0] if t["role"] == w and t["d_db"] is not None), key=abs, default=None) for w in "oc"}},
        "recording": {"stereo": au["stereo"], "snr_db": au["snr_db"], "denoise": au["denoise"], "asr": au["asr"], "listened": au.get("ears", 1)},
        "feedback": feedback.build(ev, *sp), "review": db.review(call_id), "note": NOTE,
    }


def transcript(call_id: str) -> list[dict] | None:
    sp = db.speech(call_id)
    return [{k: v for k, v in t.items() if k != "features"} for t in sp[0]] if sp else None


def local_day(row: dict) -> datetime:
    try:
        d = datetime.fromisoformat((row["started_at"] or "").replace("Z", "+00:00"))
    except ValueError:
        d = datetime.fromtimestamp(row["created"], timezone.utc)
    return (d if d.tzinfo else d.replace(tzinfo=MSK)).astimezone(MSK)


def team_call(row: dict, ev: dict, au: dict, review: dict | None) -> dict:
    """Один разобранный звонок в виде, который читает аналитика РОПа."""
    a = ev["analysis"]
    cl, comp = a["client"], {c["id"]: c["score"] for c in a["competencies"]["items"] if c["score"] is not None}
    # аналитика знает три значения; расхождение правил и модели (0,25 и 0,75) — это «частично»
    steps = {s["id"]: s["value"] if s["value"] in (None, 0, 1) else .5 for s in ev["steps"]} if ev["script"]["id"] == "default" else {}
    out = OUTCOME.get(cl["outcome"]["code"], "unknown")
    marks = [s["engagement"] for s in cl["states"]] or [50]
    curve = [round(sum(p) / len(p)) for p in ([marks[min(len(marks) - 1, i * len(marks) // 5)], marks[min(len(marks) - 1, (i + 1) * len(marks) // 5 - (len(marks) >= 5))]] for i in range(5))]
    angry = any(s["state"] == "раздражён" for s in cl["states"])
    k11 = comp.get("K11")
    talk = au["talk"]["o"] + au["talk"]["c"]
    return {
        "id": row["id"], "externalId": row["external_id"], "date": local_day(row).strftime("%Y-%m-%d"), "dept": row["dept"] or "sales", "manager": row["manager"] or "Не указан",
        "topic": a["topic"], "durationSec": round(au["duration"]), "outcome": out, "success": out in ("connect", "resolved"),
        "steps": steps, "comp": comp, "compAvg": a["competencies"]["avg"], "closing": {1: "full", .5: "partial"}.get(steps.get("S9"), "none"),
        "fullPriceBeforeAgree": {"ok": True, "miss": False, "partial": False}.get(verdicts(a).get("C4")),  # не оценено → None
        "objections": [{"type": o["type"], "handled": o["handled"]} for o in cl["objections"]], "angry": angry,
        "angryReaction": (None if not angry or k11 is None else "kept" if k11 >= 5 else "dry" if k11 >= 3 else "raised"),
        "engagement": cl["engagement"] or 0, "engagementCurve": curve, "monologue": bool(cl["dynamics"]["monologues"]),
        "clientShare": round(100 * au["talk"]["c"] / talk) if talk else 0, "quietAgree": any(s["state"] == "соглашается без энтузиазма" for s in cl["states"]),
        "profit": a["competencies"]["profit"]["value"], "lostRub": 0, "priceRisk": any("чувствителен к цене" in r for r in cl["risks"]),
        "reviewed": bool(review), "ropAgree": bool(review and review["agree"]), "score": ev["score"], "confidence": ev["confidence"],
    }


def rows(dept: str | None = None, manager: str | None = None, days: int | None = None, limit: int = 500, manager_id: str | None = None) -> list[tuple]:
    """Готовые звонки, новые сверху: (звонок, оценка, сведения о записи, решение руководителя)."""
    q, args = "", []
    for cond, v in (("c.dept=?", dept), ("c.manager=?", manager), ("c.manager_id=?", manager_id), ("c.created>?", days and time.time() - days * 86400)):
        if v:
            q += f" AND {cond}"
            args.append(v)
    with db.tx() as c:
        rs = c.execute("SELECT c.*, e.data ev, a.data au, r.data review FROM calls c JOIN audio a ON a.call_id=c.id "
                       "JOIN evaluations e ON e.id=(SELECT MAX(id) FROM evaluations WHERE call_id=c.id) LEFT JOIN reviews r ON r.call_id=c.id "
                       f"WHERE c.status='done'{q} ORDER BY COALESCE(c.started_at,'') DESC, c.created DESC LIMIT ?", (*args, limit)).fetchall()
    return [(dict(r), json.loads(r["ev"]), json.loads(r["au"]), json.loads(r["review"]) if r["review"] else None) for r in rs]


def workspace(dept: str | None = None, days: int = 28) -> dict:
    """Всё, что нужно рабочему месту РОПа: сводка по команде за 4 недели и лента последних звонков."""
    got = rows(dept, None, days, 5000)
    today = datetime.now(MSK).date()
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(days=7 * k) for k in (3, 2, 1, 0)]
    calls = []
    for row, ev, au, rev in got:
        c = team_call(row, ev, au, rev)
        w = next((i for i in (3, 2, 1, 0) if datetime.strptime(c["date"], "%Y-%m-%d").date() >= starts[i]), None)
        if w is not None:
            calls.append({**c, "week": w + 1})
    names = {"sales": "Продажи (заявки с сайта)", "support": "Техподдержка", "retention": "Удержание"}
    depts = sorted({c["dept"] for c in calls})
    managers = sorted({(c["manager"], c["dept"]) for c in calls})
    dialogs = []
    for row, ev, au, rev in got[:100]:
        dialogs.append({"id": row["id"], "title": f"Звонок {row['external_id']}", "operator": row["manager"] or "Не указан", "dept": row["dept"],
                        "date": local_day(row).strftime("%d.%m.%Y %H:%M"), "channel": f"запись из {row['source']}, " + ("стерео" if au["stereo"] else "моно") + f", очистка: {au['denoise']}",
                        "turns": [{"id": t["id"], "role": t["role"], "text": t["text"], "start": t["start"], "end": t["end"]} for t in db.speech(row["id"])[0]],
                        "analysis": ev["analysis"], "evaluation": {k: v for k, v in ev.items() if k != "analysis"}})
    f = lambda d: d.strftime("%d.%m")
    return {"dialogs": dialogs, "team": {
        "note": "Данные из разобранных звонков CRM.", "real": True, "weeks": [f"{f(s)}–{f(s + timedelta(days=6))}" for s in starts],
        "depts": [{"id": d, "name": names.get(d, d)} for d in depts], "managers": [{"name": m, "dept": d, "email": ""} for m, d in managers],
        "repeatAfterReview": {}, "calls": calls}}

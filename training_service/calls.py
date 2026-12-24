"""Обратная связь по настоящим звонкам: сервис оценки присылает готовый разбор, Академия назначает под него задание.

Связь включается переменными SIGNAL_SERVICE_URL и SIGNAL_SERVICE_KEY. Сотрудника ищем по полям crm_id или crm_name учётки,
а если их нет — по имени. Контур замкнут без руководителя: ошибка в звонке → задание → следующий звонок показывает, исправлена ли она.
"""
import json
import os
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .auth import ACCOUNTS
from .courses import COURSES, PRACTICE

# шаги скрипта S1–S9 → чем отработать; критерии C1–C7 уже описаны в PRACTICE
STEPS = {"S1": "contact", "S2": "contact", "S3": "support", "S4": "price", "S5": "price", "S6": "retention", "S7": "support", "S8": "retention", "S9": "retention"}


def get(path: str) -> dict:
    req = Request(os.environ["SIGNAL_SERVICE_URL"].rstrip("/") + path, headers={"Authorization": "Bearer " + os.environ.get("SIGNAL_SERVICE_KEY", "")})
    with urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def who(person: str) -> dict:
    acc = next(a for a in json.loads(ACCOUNTS.read_text("utf-8")) if a.get("person") == person)
    return {"manager_id": acc["crm_id"]} if acc.get("crm_id") else {"manager": acc.get("crm_name") or acc["name"]}


def assign(topics: list[dict], attempts: list[dict]) -> list[dict]:
    """Задания по неисправленным ошибкам, по одному на курс. Выполнено — если после звонка есть попытка без ошибок."""
    out = {}
    for t in topics:
        cid = PRACTICE.get(t["key"]) or STEPS.get(t["key"])
        if t["state"] == "исправлено" or not cid:
            continue
        x = out.setdefault(cid, {"course": cid, "title": COURSES[cid]["title"], "reasons": [], "since": t["last_date"]})
        x["reasons"].append(t["title"])
        x["since"] = max(x["since"], t["last_date"])
    for x in out.values():
        x["done"] = any(a["course"] == x["course"] and not a["errorCount"] and a["created"] > x["since"] for a in attempts)
    return list(out.values())


def view(person: str, attempts: list[dict]) -> dict:
    if not os.environ.get("SIGNAL_SERVICE_URL"):
        return {"connected": False}
    try:
        got = get("/v1/managers/feedback?" + urlencode(who(person)))
    except HTTPError as e:
        return {"connected": True, "error": f"Сервис оценки ответил {e.code}."}
    except (OSError, ValueError):
        return {"connected": True, "error": "Сервис оценки звонков не отвечает."}
    return {"connected": True, **got, "tasks": assign(got["topics"], [a for a in attempts if a["person"] == person])}

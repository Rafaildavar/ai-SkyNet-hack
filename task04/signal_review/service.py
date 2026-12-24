"""Связь рабочего места с сервисом оценки звонков (signal_service). Включается переменными SIGNAL_SERVICE_URL и
SIGNAL_SERVICE_KEY. Ключ остаётся на сервере, браузер получает только готовые данные для показа."""
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .data import load

CALL_ID = re.compile(r"Z\d{1,12}")


class Down(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.environ.get("SIGNAL_SERVICE_URL"))


def call(path: str, body: dict | None = None, method: str | None = None):
    req = Request(os.environ["SIGNAL_SERVICE_URL"].rstrip("/") + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                  headers={"Authorization": "Bearer " + os.environ.get("SIGNAL_SERVICE_KEY", ""), "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except HTTPError as e:
        raise Down(f"сервис оценки ответил {e.code}") from e
    except (OSError, ValueError) as e:
        raise Down("сервис оценки звонков не отвечает") from e


def scope(user: dict) -> str | None:
    """Отдел, которым ограничен пользователь: РОП видит всех (None), супервайзер — только свой отдел."""
    if user["role"] == "rop":
        return None
    return next((d["id"] for d in load("team.json")["depts"] if d["name"] == user["dept"]), "нет отдела")


def workspace(user: dict) -> dict:
    s = scope(user)
    return call("/v1/analytics/workspace" + ("?" + urlencode({"dept": s}) if s else ""))


def allowed(user: dict, call_id: str) -> bool:
    r = call(f"/v1/calls/{call_id}")["result"]
    return bool(r) and scope(user) in (None, r["dept"])


def analysis(call_id: str) -> dict:
    return call(f"/v1/calls/{call_id}/analysis")["analysis"]


def save_review(user: dict, rv: dict) -> None:
    """Решение руководителя уходит в сервис, а оттуда событием review.saved — в CRM."""
    agree = all(d.get("type") != "reject" for d in rv.get("decisions") or [])
    score = rv.get("scoreFinal")
    call(f"/v1/calls/{rv['dialogId']}/review", method="PUT", body={
        "author": user["name"], "agree": agree, "comment": str(rv.get("note") or "")[:4000],
        "score": round(score) if isinstance(score, (int, float)) and 0 <= score <= 100 else None})

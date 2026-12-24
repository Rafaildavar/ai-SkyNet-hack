"""Коннектор CRM. Поля и пути описаны в signal_service/crm.json, код под конкретную CRM менять не нужно.

Записи появляются в CRM через 1–1,5 часа после звонка, поэтому окно опроса каждый раз начинается на lag_hours раньше
отметки прошлого опроса. Повторы отсекает уникальность (источник, номер звонка), а звонок без записи просто ждёт следующего опроса.
"""
import json
import os
import time
from datetime import datetime, timezone
from urllib.parse import quote, urljoin

import httpx

from . import config, db


def load() -> dict | None:
    p = config.ROOT / "crm.json"
    if config.env("SIGNAL_CRM_CONFIG"):
        p = config.Path(config.env("SIGNAL_CRM_CONFIG"))
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def headers(crm: dict) -> dict:
    token = os.environ.get(crm.get("auth_env") or "")
    return {crm.get("auth_header", "Authorization"): crm.get("auth_prefix", "") + token} if token else {}


def dig(obj, path: str | None):
    for k in (path or "").split("."):
        obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def to_call(crm: dict, item: dict) -> dict:
    out = {k: dig(item, p) for k, p in crm["fields"].items()}
    out = {k: str(v) if v is not None and k != "operator_channel" else v for k, v in out.items()}
    out["operator_channel"] = out.get("operator_channel") if out.get("operator_channel") in (0, 1) else None
    out["dept"] = crm.get("depts", {}).get(out.get("dept"), out.get("dept"))
    if out.get("audio_url"):
        out["audio_url"] = urljoin(crm["base_url"], out["audio_url"])
    elif crm.get("audio_url_template") and not crm["fields"].get("audio_url"):
        out["audio_url"] = urljoin(crm["base_url"], crm["audio_url_template"].format(id=quote(out["external_id"], safe="")))
    return out


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def poll(crm: dict, since: float | None = None) -> dict:
    """Один опрос. Отметка времени сдвигается только после того, как прочитаны все страницы."""
    now, L = time.time(), crm["list"]
    lag = crm.get("lag_hours", 3) * 3600
    start = since if since is not None else db.get("crm_mark", now - 24 * 3600) - lag
    cursor, seen, new, waiting = None, 0, 0, 0
    with httpx.Client(base_url=crm["base_url"], headers=headers(crm), timeout=30) as http:
        for _ in range(1000):
            q = {L["from_param"]: iso(start), L["to_param"]: iso(now)}
            if cursor:
                q[L["cursor_param"]] = cursor
            r = http.get(L["path"], params=q)
            r.raise_for_status()
            page = r.json()
            for item in dig(page, L["items"]) or []:
                seen += 1
                c = to_call(crm, item)
                if not c.get("external_id"):
                    continue
                if not c.get("audio_url"):
                    waiting += 1
                    continue
                new += db.add_call(crm["name"], c["external_id"], c)[1]
            nxt = dig(page, L.get("next"))
            if not nxt or nxt == cursor:
                break
            cursor = nxt
    db.put("crm_mark", now)
    res = {"at": iso(now), "from": iso(start), "seen": seen, "new": new, "without_recording": waiting}
    db.put("crm_last", res)
    return res


def push_result(crm: dict, external_id: str, body: dict) -> None:
    """Возвращает оценку в карточку звонка в CRM."""
    res = crm["result"]
    r = httpx.request(res.get("method", "POST"), urljoin(crm["base_url"], res["path"].format(external_id=quote(external_id, safe=""))),
                      json=body, headers=headers(crm), timeout=30)
    r.raise_for_status()

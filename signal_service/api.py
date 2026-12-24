"""HTTP API сервиса: приём звонков, результаты, управление. Описание OpenAPI — /docs и /openapi.json.

    python -m uvicorn signal_service.api:app --host 127.0.0.1 --port 8090

Доступ — ключ в заголовке Authorization: Bearer. Права: ingest (приём), read (чтение), review (решения), admin (настройки).
"""
import hashlib
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import alert, backup, clean, config, crm, db, evaluate, feedback, llm, net, tone, view

SCOPES = {"ingest", "read", "review", "admin"}


@asynccontextmanager
async def life(_):
    _busy = db.hold()  # пока открыт, базу нельзя подменить копией
    if not _busy:
        raise RuntimeError("база сейчас восстанавливается из копии, запустите позже")
    db.init()
    yield


app = FastAPI(title="SkyNet Signal · сервис оценки звонков", version="1.0", lifespan=life)


def add_key(name: str, scopes: list[str]) -> str:
    """Создаёт ключ и возвращает его один раз: в базе остаётся только хэш."""
    if not set(scopes) <= SCOPES or not scopes:
        raise ValueError(f"права: {', '.join(sorted(SCOPES))}")
    key = "sig_" + secrets.token_urlsafe(32)
    db.put("keys", {**{h: k for h, k in db.get("keys", {}).items() if k["name"] != name},
                    hashlib.sha256(key.encode()).hexdigest(): {"name": name, "scopes": scopes}})
    return key


def need(scope: str):
    def check(authorization: str = Header(default="")) -> str:
        k = db.get("keys", {}).get(hashlib.sha256(authorization.removeprefix("Bearer ").strip().encode()).hexdigest())
        if not k:
            raise HTTPException(401, "нужен ключ доступа")
        if scope not in k["scopes"] and "admin" not in k["scopes"]:
            raise HTTPException(403, f"у ключа нет права {scope}")
        return k["name"]
    return Depends(check)


class CallIn(BaseModel):
    """Звонок из CRM. external_id — номер звонка в вашей системе, по нему отсекаются повторы."""
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(min_length=1, max_length=200)
    source: str = Field("api", max_length=60, pattern=r"^[\w.-]+$")
    audio_url: str | None = Field(None, max_length=2000)
    manager: str | None = Field(None, max_length=200)
    manager_id: str | None = Field(None, max_length=200)
    dept: str | None = Field(None, max_length=100)
    direction: Literal["in", "out"] | None = None
    client_ref: str | None = Field(None, max_length=200, description="Номер клиента в CRM. Телефон и ФИО не передавайте.")
    started_at: str | None = Field(None, max_length=40, description="ISO 8601")
    operator_channel: Literal[0, 1] | None = Field(None, description="Канал оператора в стереозаписи: 0 — левый, 1 — правый")
    script: str = Field("default", max_length=60)
    meta: dict = Field(default_factory=dict)


def check_script(sid: str) -> None:
    if sid not in evaluate.scripts():
        raise HTTPException(422, f"нет скрипта {sid}")


def found(row):
    if not row:
        raise HTTPException(404, "звонок не найден")
    return row


@app.get("/healthz", tags=["служебное"])
def healthz():
    return {"ok": True}


@app.post("/v1/calls", status_code=202, tags=["входящий API"], summary="Поставить звонок в очередь по ссылке на запись")
def create_call(body: CallIn, _=need("ingest")):
    check_script(body.script)
    if not body.audio_url:
        raise HTTPException(422, "нужен audio_url; файл отправляйте на /v1/calls/upload")
    if net.origin(body.audio_url) not in net.allowed_origins(crm.load()):
        raise HTTPException(422, "узел записи не разрешён: добавьте его в SIGNAL_AUDIO_ORIGINS")
    cid, new = db.add_call(body.source, body.external_id, body.model_dump())
    return {"call_id": cid, "created": new, "status_url": f"/v1/calls/{cid}"}


@app.post("/v1/calls/upload", status_code=202, tags=["входящий API"], summary="Отправить файл записи")
async def upload_call(file: UploadFile = File(), data: str = Form(description="JSON с полями звонка, как в POST /v1/calls"), _=need("ingest")):
    try:
        body = CallIn.model_validate_json(data)
    except ValidationError as e:
        raise HTTPException(422, [{"field": ".".join(map(str, x["loc"])), "error": x["msg"]} for x in e.errors()]) from e
    await run_in_threadpool(check_script, body.script)
    path = config.STATE / "audio" / ("up_" + secrets.token_hex(12))
    path.parent.mkdir(parents=True, exist_ok=True)
    h, size, keep = hashlib.sha256(), 0, False
    try:
        with open(path, "wb") as f:
            while b := await file.read(1 << 20):
                size += len(b)
                if size > net.MAX_AUDIO:
                    raise HTTPException(413, "запись больше допустимого размера")
                h.update(b)
                f.write(b)
        if not size:
            raise HTTPException(422, "пустой файл")
        cid, keep = await run_in_threadpool(db.add_call, body.source, body.external_id, {**body.model_dump(), "audio_url": None}, str(path), h.hexdigest())
    finally:
        if not keep:
            path.unlink(missing_ok=True)
    return {"call_id": cid, "created": keep, "status_url": f"/v1/calls/{cid}"}


@app.get("/v1/calls", tags=["исходящий API"], summary="Список звонков")
def list_calls(status: Literal["queued", "processing", "done", "failed"] | None = None, dept: str | None = None, manager: str | None = None,
               external_id: str | None = None, updated_after: float | None = None, after: int = 0, limit: int = 100, _=need("read")):
    q, args = "SELECT rowid n, id, external_id, source, manager, dept, started_at, status, stage, attempts, error, created, updated FROM calls WHERE rowid>?", [after]
    for col, v in (("status=?", status), ("dept=?", dept), ("manager=?", manager), ("external_id=?", external_id), ("updated>?", updated_after)):
        if v is not None:
            q += " AND " + col
            args.append(v)
    limit = max(1, min(limit, 500))
    with db.tx() as c:
        rs = [dict(r) for r in c.execute(q + " ORDER BY rowid LIMIT ?", (*args, limit))]
    return {"items": rs, "next": rs[-1]["n"] if len(rs) == limit else None}


@app.get("/v1/calls/{call_id}", tags=["исходящий API"], summary="Состояние и результат")
def get_call(call_id: str, _=need("read")):
    row = found(db.call_row(call_id))
    return {k: row[k] for k in ("id", "external_id", "source", "status", "stage", "attempts", "error", "created", "updated")} | {"result": view.result(call_id)}


@app.get("/v1/calls/{call_id}/transcript", tags=["исходящий API"], summary="Расшифровка с интонацией по репликам")
def get_transcript(call_id: str, _=need("read")):
    found(db.call_row(call_id))
    return {"call_id": call_id, "turns": view.transcript(call_id) or []}


@app.get("/v1/calls/{call_id}/analysis", tags=["исходящий API"], summary="Полный разбор: правила, скрипт, компетенции, клиент")
def get_analysis(call_id: str, _=need("read")):
    found(db.call_row(call_id))
    ev = db.latest_evaluation(call_id)
    if not ev:
        raise HTTPException(409, "звонок ещё не разобран")
    return ev


@app.get("/v1/calls/{call_id}/feedback", tags=["обратная связь"], summary="Готовая обратная связь менеджеру по звонку")
def get_feedback(call_id: str, _=need("read")):
    found(db.call_row(call_id))
    got = feedback.call(call_id)
    if not got:
        raise HTTPException(409, "звонок ещё не разобран")
    return got


@app.get("/v1/managers/feedback", tags=["обратная связь"], summary="Сводка менеджера: последние разборы, повторяющиеся и исправленные ошибки")
def manager_feedback(manager: str | None = None, manager_id: str | None = None, days: int = 30, _=need("read")):
    if not (manager or manager_id):
        raise HTTPException(422, "нужен manager или manager_id")
    return feedback.manager(manager, manager_id, max(1, min(days, 365)))


@app.post("/v1/calls/{call_id}/reprocess", status_code=202, tags=["управление"], summary="Разобрать заново")
def reprocess(call_id: str, speech: bool = False, _=need("admin")):
    """speech=true — повторить и распознавание; иначе только оценку (например, после смены модели или скрипта)."""
    row = found(db.call_row(call_id))
    if speech and not (row["audio_url"] or row["audio_path"]):
        raise HTTPException(409, "запись удалена по сроку хранения")
    if not db.requeue(call_id, keep_speech=not speech):
        raise HTTPException(409, "звонок сейчас в работе")
    return {"call_id": call_id, "status": "queued"}


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    author: str = Field(min_length=1, max_length=200)
    agree: bool
    score: int | None = Field(None, ge=0, le=100, description="Итоговый балл руководителя, если он отличается")
    comment: str = Field("", max_length=4000)
    steps: dict[str, Literal["done", "partial", "missing", "na"]] = Field(default_factory=dict)
    emotions: dict[str, Literal["neutral", "angry", "sad", "positive"]] = Field(default_factory=dict,
                                                                                 description="Поправки интонации по репликам: из них дообучается модель")


@app.put("/v1/calls/{call_id}/review", tags=["решение руководителя"], summary="Сохранить решение руководителя")
def put_review(call_id: str, body: ReviewIn, _=need("review")):
    found(db.call_row(call_id))
    db.save_review(call_id, body.author, body.model_dump(exclude={"author"}))
    return db.review(call_id)


@app.get("/v1/analytics/workspace", tags=["исходящий API"], summary="Данные для рабочего места РОПа")
def workspace(dept: str | None = None, days: int = 28, _=need("read")):
    return view.workspace(dept, max(1, min(days, 90)))


@app.get("/v1/scripts", tags=["управление"])
def list_scripts(_=need("read")):
    return [evaluate.get_script(s) for s in evaluate.scripts()]


class StepIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    name: str = Field(min_length=1, max_length=200)
    rule: str = Field(min_length=1, max_length=1000)
    weight: float = Field(1, gt=0, le=100)


class ScriptIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    steps: list[StepIn] = Field(min_length=1, max_length=40)


@app.put("/v1/scripts/{script_id}", tags=["управление"], summary="Добавить или изменить скрипт оценки")
def put_script(script_id: str, body: ScriptIn, _=need("admin")):
    if script_id == "default" or not script_id.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(422, "базовый скрипт не меняется; для нового нужен код из букв и цифр")
    if len({s.id for s in body.steps}) != len(body.steps):
        raise HTTPException(422, "коды шагов повторяются")
    db.put("scripts", {**db.get("scripts", {}), script_id: {"id": script_id, **body.model_dump()}})
    return evaluate.get_script(script_id)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str | None = None
    ears: Literal["one", "auto", "all"] | None = None
    tone: str | None = None
    denoise: Literal["off", "auto", "gtcrn", "dpdfnet", "dpdfnet2"] | None = None
    denoise_wet: float | None = Field(None, ge=0, le=1)
    denoise_snr: float | None = Field(None, ge=0, le=60)
    keep_audio_days: int | None = Field(None, ge=0, le=3650)
    crm_poll_minutes: int | None = Field(None, ge=1, le=1440)
    webhook_events: list[Literal["call.completed", "call.failed", "review.saved"]] | None = None


@app.get("/v1/admin/settings", tags=["управление"], summary="Настройки и доступные модели")
def get_settings(_=need("admin")):
    return {"settings": db.settings(), "providers": llm.describe(), "denoisers": [k for k in clean.KINDS if clean.available(k)]}


@app.put("/v1/admin/settings", tags=["управление"], summary="Выбрать модель и режимы; действует со следующего звонка")
def put_settings(body: SettingsIn, _=need("admin")):
    p = body.model_dump(exclude_none=True)
    if "provider" in p and p["provider"] not in {x["name"] for x in llm.describe() if x["ready"]}:
        raise HTTPException(422, "провайдер не описан или для него не задан ключ")
    if p.get("tone") and p["tone"] not in tone.ready():
        raise HTTPException(422, "нужен локальный провайдер с \"audio\": true в providers.json")
    if p.get("denoise") in clean.KINDS and not clean.available(p["denoise"]):
        raise HTTPException(422, "файл модели очистки не скачан")
    return db.save_settings(p)


@app.get("/v1/admin/status", tags=["управление"], summary="Проблемы, последняя копия базы, очередь, скорость этапов, CRM, исходящие события")
def status(_=need("admin")):
    with db.tx() as c:
        calls = {r[0]: r[1] for r in c.execute("SELECT status, COUNT(*) FROM calls GROUP BY status")}
        out = {r[0]: r[1] for r in c.execute("SELECT status, COUNT(*) FROM outbox GROUP BY status")}
        oldest = c.execute("SELECT MIN(created) FROM calls WHERE status='queued'").fetchone()[0]
        stages = {r[0]: round(r[1], 2) for r in c.execute("SELECT stage, AVG(seconds) FROM timings WHERE at>strftime('%s','now')-86400 GROUP BY stage")}
    last = [p.name for p in backup.copies()][-1:]
    return {"problems": alert.open_now(), "last_backup": last[0] if last else None, "calls": calls, "oldest_queued": oldest, "avg_stage_seconds_24h": stages, "outbox": out, "crm": db.get("crm_last"), "crm_configured": crm.load() is not None}


@app.post("/v1/admin/crm/poll", tags=["управление"], summary="Опросить CRM сейчас")
def poll_now(hours: float | None = None, _=need("admin")):
    """hours — взять звонки за столько последних часов (для первой загрузки или пропуска)."""
    import time
    c = crm.load()
    if not c:
        raise HTTPException(409, "CRM не настроена: нужен signal_service/crm.json")
    try:
        return crm.poll(c, time.time() - hours * 3600 if hours else None)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"CRM не ответила: {type(e).__name__}") from e


@app.post("/v1/admin/outbox/retry", tags=["управление"], summary="Повторить недоставленные события")
def retry_outbox(_=need("admin")):
    with db.tx() as c:
        return {"requeued": c.execute("UPDATE outbox SET status='pending', attempts=0, run_after=0 WHERE status='dead'").rowcount}

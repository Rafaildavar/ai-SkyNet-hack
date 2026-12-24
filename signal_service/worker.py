"""Обработчик: опрос CRM → запись → очистка → расшифровка и интонация → база → оценка → исходящие события.

Отдельный процесс от API: тяжёлые модели не тормозят ответы. Для большего потока запускается несколько обработчиков.

    python -m signal_service.worker            постоянная работа
    python -m signal_service.worker --once     разобрать очередь и выйти
"""
import json
import logging
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

import httpx

from . import config, crm, db, evaluate, net, speech, view

log = logging.getLogger("signal")
PERMANENT = (speech.BadAudio, net.Refused, KeyError)


def handle(call: dict) -> None:
    s, spent = db.settings(), {}
    ready = db.speech(call["id"])
    if ready is None:
        path = Path(call["audio_path"]) if call["audio_path"] else None
        if path is None or not path.exists():
            if not call["audio_url"]:
                raise speech.BadAudio("запись удалена по сроку хранения, расшифровки нет")
            db.stage(call, "download")
            t = time.time()
            path = config.STATE / "audio" / call["id"]
            sha = net.download(call["audio_url"], path, crm.load())
            spent["download"] = round(time.time() - t, 2)
            with db.tx() as c:
                c.execute("UPDATE calls SET audio_path=?, audio_sha=? WHERE id=?", (str(path), sha, call["id"]))
        db.stage(call, "speech")
        turns, au, sp = speech.run(str(path), s, call["operator_channel"])
        spent |= sp
        db.stage(call, "store")
        db.save_speech(call, turns, au)
        ready = db.speech(call["id"])
    speech.need_talk(ready[0])
    db.stage(call, "evaluate")
    t = time.time()
    ev = evaluate.run(*ready, call["script"], s["provider"], last_try=call["attempts"] >= db.MAX_ATTEMPTS)
    spent["evaluate"] = round(time.time() - t, 2)
    db.save_evaluation(call, ev, spent)
    log.info("%s готов: балл %s, %s", call["id"], ev["score"], spent)


def step() -> bool:
    call = db.take()
    if not call:
        return False
    stop = threading.Event()

    def beat():  # длинный этап не должен потерять аренду
        while not stop.wait(db.LEASE / 3):
            try:
                with db.tx() as c:
                    c.execute("UPDATE calls SET lease_until=? WHERE id=? AND lease=?", (time.time() + db.LEASE, call["id"], call["lease"]))
            except sqlite3.OperationalError:  # база занята: продлим в следующий раз, запас — два продления
                log.warning("%s: аренда не продлена, база занята", call["id"])
    threading.Thread(target=beat, daemon=True).start()
    try:
        handle(call)
    except Exception as e:  # граница обработчика: один плохой звонок не останавливает поток
        # в журнал и базу идёт только вид ошибки, без текста разговора
        msg = str(e) if isinstance(e, (*PERMANENT, evaluate.llm.Unavailable, FileNotFoundError)) else f"{type(e).__name__}"
        status = db.fail(call, msg, permanent=isinstance(e, PERMANENT))
        log.warning("%s: %s → %s", call["id"], msg, status)
        log.debug("подробности", exc_info=True)
    finally:
        stop.set()
    return True


def deliver() -> int:
    """Исходящие события: в CRM и подписчикам. Каждому получателю — своя запись, сбой одного не мешает другим."""
    now, s, c_crm = time.time(), db.settings(), crm.load()
    hook, secret = config.env("SIGNAL_WEBHOOK_URL"), config.env("SIGNAL_WEBHOOK_SECRET")
    with db.tx() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM outbox WHERE status='pending' AND run_after<=? ORDER BY id LIMIT 50", (now,))]
    sent = 0
    for r in rows:
        p = json.loads(r["payload"])
        done = set(p.pop("_sent", []))
        err = None
        body = {**p, "event_id": r["id"], "created": crm.iso(r["created"])}
        if r["event"] == "call.completed":
            body["result"] = view.result(r["call_id"])
        targets = []
        if c_crm and c_crm.get("result") and r["event"] == "call.completed" and p["source"] == c_crm["name"]:
            targets.append("crm")
        if hook and secret and r["event"] in s["webhook_events"]:
            targets.append("webhook")
        for t in targets:
            if t in done:
                continue
            try:
                if t == "crm":
                    crm.push_result(c_crm, p["external_id"], body["result"])
                else:
                    raw = db.dumps(body).encode()
                    httpx.post(hook, content=raw, timeout=15, headers={"Content-Type": "application/json", "X-Signal-Event": r["event"],
                                                                      "X-Signal-Delivery": str(r["id"]), **net.sign(secret, raw)}).raise_for_status()
                done.add(t)
            except httpx.HTTPError as e:
                err = f"{t}: {type(e).__name__}" + (f" {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else "")
        n = r["attempts"] + 1
        status = "sent" if not err and targets else "skipped" if not err else "dead" if r["created"] < now - db.GIVE_UP else "pending"
        sent += status == "sent"
        with db.tx() as c:
            c.execute("UPDATE outbox SET status=?, attempts=?, error=?, payload=?, run_after=? WHERE id=?",
                      (status, n, err, db.dumps({**p, "_sent": sorted(done)}), time.time() + min(3600, 10 * 2 ** n), r["id"]))
    return sent


def cleanup() -> None:
    """Аудио хранится ограниченный срок: для оценки дальше достаточно расшифровки и признаков голоса."""
    edge = time.time() - db.settings()["keep_audio_days"] * 86400
    with db.tx() as c:
        rows = c.execute("SELECT id, audio_path FROM calls WHERE audio_path IS NOT NULL AND status IN ('done','failed') AND updated<?", (edge,)).fetchall()
        c.executemany("UPDATE calls SET audio_path=NULL WHERE id=?", [(r["id"],) for r in rows])
    root = (config.STATE / "audio").resolve()
    for r in rows:
        p = Path(r["audio_path"]).resolve()
        if p.is_relative_to(root):  # удаляем только своё хранилище
            p.unlink(missing_ok=True)


def heal() -> None:
    """Самовосстановление: звонки, не разобранные из-за временного сбоя, и оценки, сделанные без LLM, пока она лежала."""
    n, m, p = db.retry_failed(), 0, db.settings()["provider"]
    if p != "rules" and (ids := db.without_llm()) and evaluate.llm.alive(p):
        for cid in ids:
            row, got = db.call_row(cid), db.speech(cid)
            # в моно LLM решает и роли: пока запись хранится, разбираем её заново целиком
            redo = bool(got and got[1].get("roles") == "голос" and row["audio_path"] and Path(row["audio_path"]).exists())
            m += db.requeue(cid, keep_speech=not redo)
    if n or m:
        log.info("самовосстановление: повторно в работе %s, пересчёт с LLM %s", n, m)


def side_loop(stop: threading.Event) -> None:
    last_poll = last_clean = last_heal = 0.0
    while not stop.is_set():
        try:
            deliver()
            c = crm.load()
            if c and time.time() - last_poll > db.settings()["crm_poll_minutes"] * 60:
                last_poll = time.time()
                log.info("CRM: %s", crm.poll(c))
            if time.time() - last_heal > 300:
                last_heal = time.time()
                heal()
            if time.time() - last_clean > 3600:
                last_clean = time.time()
                cleanup()
        except httpx.HTTPError as e:
            why = type(e).__name__ + (f" {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else "")  # 401 — неверный токен, 5xx — сбой у них
            db.put("crm_last", {"at": crm.iso(time.time()), "error": why})
            log.warning("CRM недоступна: %s", why)
        except Exception:
            log.exception("фоновая задача")
        stop.wait(5)


def pulse(stop: threading.Event) -> None:
    """Знак, что процесс не застыл целиком: по нему run.py решает, не пора ли перезапустить обработчик."""
    while not stop.is_set():
        (config.STATE / "worker.beat").touch()
        stop.wait(20)


def main() -> None:
    logging.basicConfig(level=os.environ.get("SIGNAL_LOG", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel("WARNING")  # иначе адреса записей попадут в журнал
    _busy = db.hold()  # пока открыт, базу нельзя подменить копией
    if not _busy:
        sys.exit("База сейчас восстанавливается из копии, запустите позже")
    db.init()
    if "--once" in sys.argv:
        c = crm.load()
        if c:
            log.info("CRM: %s", crm.poll(c))
        while step():
            pass
        deliver()
        return
    stop = threading.Event()
    for loop in (side_loop, pulse):
        threading.Thread(target=loop, args=(stop,), daemon=True).start()
    log.info("обработчик запущен, оценивает: %s", db.settings()["provider"])
    try:
        while True:
            if not step():
                time.sleep(2)
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()

"""Сигналы администратору: что сломалось, что починилось. Проверяет запускающий процесс (run.py) раз в минуту.

    python -m signal_service.alert         проверить сейчас: печатает проблемы, код выхода 1, если они есть
    python -m signal_service.alert test    отправить пробное сообщение

Куда писать, задаётся в .env: SIGNAL_ALERT_URL — адрес входящего вебхука Mattermost, Slack и подобных. Для Телеграма это
https://api.telegram.org/bot<токен>/sendMessage, а в SIGNAL_ALERT_CHAT — номер чата. Имён, телефонов и текста разговоров в сигналах нет.
Состояние лежит в файле, а не в базе: о поломке самой базы тоже нужно сообщить.
"""
import json
import logging
import shutil
import sqlite3
import sys
import time

import httpx

from . import backup, config, crm, db, llm

log = logging.getLogger("signal")
logging.getLogger("httpx").setLevel("WARNING")  # иначе адрес вебхука с токеном попадёт в журнал
AGAIN = 86400   # с: напоминать о том же не чаще раза в сутки
CALM = 300      # с: столько проблемы не должно быть, чтобы считать её решённой
STUCK = 3600    # с: дольше этого один этап звонка не длится


def hours(sec: float) -> str:
    return f"{sec / 3600:.0f} ч" if sec >= 7200 else f"{sec / 60:.0f} мин"


def stuck(limit: float) -> tuple[str, str] | None:
    """Звонок, который слишком долго стоит на одном этапе: обработчик жив, но завис."""
    with db.tx() as c:
        r = c.execute("SELECT id, stage FROM calls WHERE status='processing' AND updated<? AND lease_until>?", (time.time() - limit, time.time())).fetchone()
    return (r[0], r[1]) if r else None


def problems() -> dict[str, tuple[str, float]]:
    """Что не так прямо сейчас: код → (текст, сколько секунд это терпимо)."""
    now, out = time.time(), {}
    for name, where in {"базы": config.STATE, "копий": backup.folder()}.items():
        d = shutil.disk_usage(where) if where.exists() else None
        if d and d.free < .1 * d.total:
            out[f"disk {name}"] = (f"На диске {name} мало места: свободно {d.free / 1e9:.0f} ГБ, это {100 * d.free / d.total:.0f}%", 0)
    got = backup.copies()
    if got and now - time.mktime(time.strptime(got[-1].name, "%Y-%m-%d_%H%M%S")) > 26 * 3600:
        out["backup"] = (f"Копии базы нет больше суток, последняя: {got[-1].name[:10]}", 0)
    if got and backup.shrunk(got):
        out["shrunk"] = ("В новой копии базы звонков вдвое меньше, чем в прошлых. Старые копии сохранены и сами не удаляются", 0)
    try:
        s = db.settings()
        with db.tx() as c:
            n, since = c.execute("SELECT COUNT(*), MIN(MAX(updated, run_after)) FROM calls WHERE status='queued' AND run_after<=?", (now,)).fetchone()
            lost, why = c.execute("SELECT COUNT(*), MAX(error) FROM outbox WHERE status='pending' AND created<?", (now - 7200,)).fetchone()
    except sqlite3.DatabaseError as e:
        return {**out, "db": (f"База не читается: {e}", 60)}
    if n and now - since > 7200:
        out["queue"] = (f"Очередь не успевает: ждут {n}, дольше всего {hours(now - since)}", 0)
    if hang := stuck(STUCK):
        out["stuck"] = (f"Звонок {hang[0]} больше часа стоит на этапе {hang[1]}, перезапускаю обработчик", 0)
    if lost:
        out["outbox"] = (f"Результаты не доходят до получателя больше двух часов: {lost}. {why or ''}".strip(), 0)
    try:
        c = crm.load()
    except ValueError:
        c, out["crm"] = None, ("Файл crm.json с ошибкой, звонки из CRM не забираются", 0)
    if c:
        last, mark = db.get("crm_last") or {}, db.get("crm_mark")
        if last.get("error"):
            out["crm"] = (f"CRM не отвечает: {last['error']}", 3600)
        elif mark and now - mark > 3600 + 120 * s["crm_poll_minutes"]:
            out["crm"] = (f"CRM не опрашивалась {hours(now - mark)}", 0)
    for name in {s["provider"], s["tone"]} - {"rules", ""}:
        if not llm.alive(name):
            out[f"llm {name}"] = (f"Модель {name} не отвечает. Звонки пока разбираются без неё", 1800)
    return out


def load() -> dict:
    try:
        return {"open": {}, "notes": [], **json.loads((config.STATE / "alerts.json").read_text("utf-8"))}
    except (OSError, ValueError):
        return {"open": {}, "notes": []}


def store(st: dict) -> None:
    p = config.STATE / "alerts.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), "utf-8")
    tmp.replace(p)


def send(text: str) -> bool:
    """False — не доставлено, попробуем через минуту. Адрес в журнал не пишем: в нём бывает токен."""
    url, chat = config.env("SIGNAL_ALERT_URL"), config.env("SIGNAL_ALERT_CHAT")
    if not url:
        return True
    try:
        httpx.post(url, json={"text": f"SkyNet Signal\n{text}", **({"chat_id": chat} if chat else {})}, timeout=10).raise_for_status()
        return True
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        code = f" {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else ""
        log.warning("сигнал не доставлен: %s%s", type(e).__name__, code)
        return False


def last_words(text: str) -> None:
    """Сервис останавливается и сам не починится. Система будет запускать его снова и снова, поэтому сообщаем раз в сутки."""
    st, now = load(), time.time()
    if now - st.get("stopped", 0) >= AGAIN and send(text):
        store({**st, "stopped": now})


def tell(text: str) -> None:
    """Разовое событие: уйдёт со следующей проверкой и не потеряется, если связи сейчас нет."""
    log.warning("%s", text)
    st = load()
    store({**st, "notes": [*st["notes"], text][-20:]})


def check(extra: dict[str, tuple[str, float]] | None = None) -> list[str]:
    """Одна проверка: новое и починившееся уходит одним сообщением. → строки сообщения."""
    now, st = time.time(), load()
    cur, known, say, told, over = {**problems(), **(extra or {})}, st["open"], [], [], []
    notes = st["notes"]
    for code, (text, wait) in cur.items():
        p = known.setdefault(code, {"since": now, "sent": 0})
        p |= {"text": text, "wait": wait, "seen": now}
        if now - p["since"] >= wait and now - p["sent"] >= AGAIN:
            say.append(("Всё ещё: " if p["sent"] else "Проблема: ") + text)
            told.append(p)
    for code, p in known.items():
        if code not in cur and now - p["seen"] >= CALM:
            over.append(code)
            if p["sent"]:
                say.append(f"Исправилось: {p['text']}")
    for line in say:
        log.warning("%s", line)
    if not (notes or say) or send("\n".join(notes + say)):
        notes = []
        for p in told:
            p["sent"] = now
        for code in over:
            del known[code]
    store({**st, "notes": notes, "beat": now})
    return say


def open_now() -> list[dict]:
    """Нерешённые проблемы, о которых пора знать, — для GET /v1/admin/status."""
    return [{"code": c, "text": p["text"], "since": crm.iso(p["since"])} for c, p in load()["open"].items() if time.time() - p["since"] >= p["wait"]]


def started() -> None:
    """После простоя сообщает, сколько сервис не работал: сам он об этом во время простоя сказать не мог."""
    gone = time.time() - load().get("beat", time.time())
    if gone > 600:
        tell(f"Сервис снова работает. Простой {hours(gone)}, пропущенные звонки заберу из CRM")


if __name__ == "__main__":
    logging.basicConfig(level="WARNING", format="%(message)s")
    if sys.argv[1:] == ["test"]:
        if not config.env("SIGNAL_ALERT_URL"):
            sys.exit("SIGNAL_ALERT_URL не задан в signal_service/.env")
        sys.exit(0 if send("Пробное сообщение: сигналы доходят") else 1)
    now_ = problems()
    print("\n".join(t for t, _ in now_.values()) or "Проблем нет")
    sys.exit(bool(now_))

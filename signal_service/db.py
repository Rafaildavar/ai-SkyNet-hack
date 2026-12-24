"""База сервиса (SQLite, WAL): звонки, реплики с интонацией, оценки, решения руководителя, исходящие события.

Очередь — это сами звонки со статусом: один источник правды, нечему разъезжаться. Работник берёт звонок в аренду;
если процесс упал, аренда истекает и звонок берётся снова. Повторная загрузка того же звонка из CRM ничего не дублирует.
"""
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
  id TEXT PRIMARY KEY, source TEXT NOT NULL, external_id TEXT NOT NULL, manager TEXT, manager_id TEXT, dept TEXT,
  direction TEXT, client_ref TEXT, started_at TEXT, operator_channel INTEGER, meta TEXT NOT NULL DEFAULT '{}',
  audio_path TEXT, audio_url TEXT, audio_sha TEXT, script TEXT NOT NULL DEFAULT 'default',
  status TEXT NOT NULL DEFAULT 'queued', stage TEXT, attempts INTEGER NOT NULL DEFAULT 0, error TEXT,
  run_after REAL NOT NULL DEFAULT 0, lease_until REAL, lease TEXT, created REAL NOT NULL, updated REAL NOT NULL,
  UNIQUE(source, external_id));
CREATE INDEX IF NOT EXISTS calls_queue ON calls(status, run_after);
CREATE INDEX IF NOT EXISTS calls_started ON calls(started_at);
CREATE TABLE IF NOT EXISTS turns(
  call_id TEXT NOT NULL REFERENCES calls(id) ON DELETE CASCADE, n INTEGER NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
  start REAL, "end" REAL, d_db REAL, d_tone REAL, d_rate REAL, emotion TEXT, emotion_p TEXT, label TEXT, interrupt INTEGER,
  latency REAL, features TEXT, PRIMARY KEY(call_id, n));
CREATE TABLE IF NOT EXISTS audio(call_id TEXT PRIMARY KEY REFERENCES calls(id) ON DELETE CASCADE, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evaluations(
  id INTEGER PRIMARY KEY, call_id TEXT NOT NULL REFERENCES calls(id) ON DELETE CASCADE, provider TEXT NOT NULL, model TEXT,
  script TEXT NOT NULL, script_version TEXT NOT NULL, score INTEGER, data TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS evaluations_call ON evaluations(call_id, id);
CREATE TABLE IF NOT EXISTS reviews(call_id TEXT PRIMARY KEY REFERENCES calls(id) ON DELETE CASCADE, author TEXT, data TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS timings(call_id TEXT NOT NULL REFERENCES calls(id) ON DELETE CASCADE, stage TEXT NOT NULL, seconds REAL NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, event TEXT NOT NULL, call_id TEXT, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0, run_after REAL NOT NULL DEFAULT 0, error TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
LEASE = 120  # через столько секунд звонок упавшего обработчика берут снова; живой продлевает аренду каждые 40 с
MAX_ATTEMPTS = 4
SLOW, GIVE_UP = 3600, 3 * 86400  # после быстрых попыток: раз в час, не дольше трёх суток


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


@contextmanager
def tx():
    """Одна короткая транзакция. Модели и сеть внутри неё не вызываем."""
    config.STATE.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.STATE / "signal.sqlite3", timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA synchronous=NORMAL")
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def init() -> None:
    config.STATE.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.STATE / "signal.sqlite3")
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    c.close()


def hold(alone: bool = False, name: str = "in-use", wait: bool = False):
    """Отметка «база занята», пока открыт возвращённый файл. alone — занять, только если больше никто не держит; иначе None.
    Отметку снимает сама система, даже если процесс убит."""
    import fcntl
    config.STATE.mkdir(parents=True, exist_ok=True)
    f = open(config.STATE / f"{name}.lock", "w")
    try:
        fcntl.flock(f, (fcntl.LOCK_EX if alone else fcntl.LOCK_SH) | (0 if wait else fcntl.LOCK_NB))
        return f
    except BlockingIOError:
        f.close()
        return None


def settings() -> dict:
    with tx() as c:
        r = c.execute("SELECT value FROM kv WHERE key='settings'").fetchone()
    return {**config.DEFAULTS, **(json.loads(r["value"]) if r else {})}


def save_settings(patch: dict) -> dict:
    new = {**settings(), **patch}
    put("settings", {k: new[k] for k in config.DEFAULTS})
    return new


def get(key: str, default=None):
    with tx() as c:
        r = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def put(key: str, value) -> None:
    with tx() as c:
        c.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, dumps(value)))


FIELDS = ("manager", "manager_id", "dept", "direction", "client_ref", "started_at", "operator_channel", "audio_url", "script")


def add_call(source: str, external_id: str, info: dict, audio_path: str | None = None, sha: str | None = None) -> tuple[str, bool]:
    """Ставит звонок в очередь. Возвращает (id, новый ли). Тот же source + external_id второй раз не создаётся."""
    now = time.time()
    vals = {k: info.get(k) for k in FIELDS}
    vals["script"] = vals["script"] or "default"
    with tx() as c:
        old = c.execute("SELECT id FROM calls WHERE source=? AND external_id=?", (source, external_id)).fetchone()
        if old:
            return old["id"], False
        cid = f"Z{c.execute('SELECT COALESCE(MAX(rowid),0)+1 FROM calls').fetchone()[0]}"  # короткий номер: его видят люди
        c.execute(f"INSERT INTO calls(id,source,external_id,{','.join(FIELDS)},meta,audio_path,audio_sha,created,updated) "
                  f"VALUES(?,?,?,{','.join('?' * len(FIELDS))},?,?,?,?,?)",
                  (cid, source, external_id, *(vals[k] for k in FIELDS), dumps(info.get("meta") or {}), audio_path, sha, now, now))
    return cid, True


def take() -> dict | None:
    """Следующий звонок в работу. Просроченная аренда = процесс упал: звонок снова доступен."""
    now, lease = time.time(), secrets.token_hex(8)
    with tx() as c:
        c.execute("UPDATE calls SET status='failed', error='процесс падал на этом звонке', lease=NULL, run_after=0, updated=? "
                  "WHERE status='processing' AND lease_until<? AND attempts>=?", (now, now, MAX_ATTEMPTS))
        r = c.execute("SELECT id FROM calls WHERE (status='queued' AND run_after<=?) OR (status='processing' AND lease_until<?) "
                      "ORDER BY created LIMIT 1", (now, now)).fetchone()
        if not r:
            return None
        c.execute("UPDATE calls SET status='processing', lease=?, lease_until=?, attempts=attempts+1, updated=? WHERE id=?",
                  (lease, now + LEASE, now, r["id"]))
        return dict(c.execute("SELECT * FROM calls WHERE id=?", (r["id"],)).fetchone())


def stage(call: dict, name: str) -> None:
    """Отметка этапа продлевает аренду. Если аренду забрал другой работник — прекращаем, чтобы не записать результат дважды."""
    with tx() as c:
        n = c.execute("UPDATE calls SET stage=?, lease_until=?, updated=? WHERE id=? AND lease=?",
                      (name, time.time() + LEASE, time.time(), call["id"], call["lease"])).rowcount
    if not n:
        raise RuntimeError("аренда звонка потеряна")


def fail(call: dict, error: str, permanent: bool = False) -> str:
    """Четыре быстрые попытки, дальше раз в час в течение GIVE_UP: узел записей или CRM могут лежать дольше нескольких минут.
    У неисправимой записи run_after=0, к ней не возвращаемся."""
    now, dead = time.time(), permanent or call["attempts"] >= MAX_ATTEMPTS
    status = "failed" if dead else "queued"
    again = now + 30 * 4 ** (call["attempts"] - 1) if not dead else 0 if permanent or call["created"] < now - GIVE_UP else now + SLOW
    with tx() as c:
        n = c.execute("UPDATE calls SET status=?, error=?, run_after=?, lease=NULL, updated=? WHERE id=? AND lease=?",
                      (status, error[:500], again, now, call["id"], call["lease"])).rowcount
        if n and dead and not c.execute("SELECT 1 FROM outbox WHERE call_id=? AND event='call.failed'", (call["id"],)).fetchone():
            emit(c, "call.failed", call["id"], {"error": error[:500]})
    return status


def retry_failed() -> int:
    """Возвращает в очередь звонки, которые не разобрались из-за временного сбоя: по одной попытке за раз."""
    with tx() as c:
        return c.execute("UPDATE calls SET status='queued', attempts=? WHERE status='failed' AND run_after>0 AND run_after<=?",
                         (MAX_ATTEMPTS - 1, time.time())).rowcount


def without_llm() -> list[str]:
    """Свежие звонки, оценённые без LLM только потому, что она была недоступна. Не больше пяти оценок на звонок."""
    with tx() as c:
        return [r[0] for r in c.execute(
            "SELECT c.id FROM calls c JOIN evaluations e ON e.id=(SELECT MAX(id) FROM evaluations WHERE call_id=c.id) WHERE c.status='done' AND e.created>? "
            "AND json_extract(e.data,'$.fallback')=1 AND (SELECT COUNT(*) FROM evaluations WHERE call_id=c.id)<5", (time.time() - GIVE_UP,))]


def emit(c, event: str, call_id: str, extra: dict) -> None:
    """Событие пишется в той же транзакции, что и результат: оно не потеряется и не уйдёт раньше результата."""
    r = c.execute("SELECT external_id, source FROM calls WHERE id=?", (call_id,)).fetchone()
    c.execute("INSERT INTO outbox(event,call_id,payload,created) VALUES(?,?,?,?)",
              (event, call_id, dumps({"event": event, "call_id": call_id, "external_id": r["external_id"], "source": r["source"], **extra}), time.time()))


def save_speech(call: dict, turns: list[dict], audio: dict) -> None:
    with tx() as c:
        c.execute("DELETE FROM turns WHERE call_id=?", (call["id"],))
        c.executemany('INSERT INTO turns(call_id,n,role,text,start,"end",d_db,d_tone,d_rate,emotion,emotion_p,label,interrupt,latency,features) '
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(call["id"], i, t["role"], t["text"], t["start"], t["end"], t["d_db"], t["d_tone"], t["d_rate"], t["emotion"],
                        dumps(t["emotion_p"]) if t["emotion_p"] else None, t["label"], int(t["interrupt"]), t["latency"], dumps(t["features"]))
                       for i, t in enumerate(turns, 1)])
        c.execute("INSERT INTO audio VALUES(?,?) ON CONFLICT(call_id) DO UPDATE SET data=excluded.data", (call["id"], dumps(audio)))


def save_evaluation(call: dict, ev: dict, timings: dict) -> None:
    now = time.time()
    with tx() as c:
        n = c.execute("UPDATE calls SET status='done', stage=NULL, error=NULL, lease=NULL, updated=? WHERE id=? AND lease=?",
                      (now, call["id"], call["lease"])).rowcount
        if not n:
            raise RuntimeError("аренда звонка потеряна")
        c.execute("INSERT INTO evaluations(call_id,provider,model,script,script_version,score,data,created) VALUES(?,?,?,?,?,?,?,?)",
                  (call["id"], ev["provider"], ev["model"], ev["script"]["id"], ev["script"]["version"], ev["score"], dumps(ev), now))
        c.executemany("INSERT INTO timings VALUES(?,?,?,?)", [(call["id"], k, v, now) for k, v in timings.items()])
        emit(c, "call.completed", call["id"], {"score": ev["score"], "confidence": ev["confidence"], "critical": ev["critical"]})


def speech(call_id: str) -> tuple[list[dict], dict] | None:
    with tx() as c:
        a = c.execute("SELECT data FROM audio WHERE call_id=?", (call_id,)).fetchone()
        rows = c.execute("SELECT * FROM turns WHERE call_id=? ORDER BY n", (call_id,)).fetchall()
    if not a:
        return None
    out = []
    for r in rows:
        t = {k: r[k] for k in ("role", "text", "start", "end", "d_db", "d_tone", "d_rate", "emotion", "label", "latency")}
        out.append({"id": f"T{r['n']}", **t, "interrupt": bool(r["interrupt"]), "emotion_p": json.loads(r["emotion_p"]) if r["emotion_p"] else None,
                    "features": json.loads(r["features"])})
    return out, json.loads(a["data"])


def call_row(call_id: str) -> dict | None:
    with tx() as c:
        r = c.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
    return dict(r) if r else None


def latest_evaluation(call_id: str) -> dict | None:
    with tx() as c:
        r = c.execute("SELECT data FROM evaluations WHERE call_id=? ORDER BY id DESC LIMIT 1", (call_id,)).fetchone()
    return json.loads(r["data"]) if r else None


def review(call_id: str) -> dict | None:
    with tx() as c:
        r = c.execute("SELECT * FROM reviews WHERE call_id=?", (call_id,)).fetchone()
    return {"author": r["author"], "created": r["created"], **json.loads(r["data"])} if r else None


def save_review(call_id: str, author: str, body: dict) -> None:
    with tx() as c:
        c.execute("INSERT INTO reviews VALUES(?,?,?,?) ON CONFLICT(call_id) DO UPDATE SET author=excluded.author,data=excluded.data,created=excluded.created",
                  (call_id, author, dumps(body), time.time()))
        emit(c, "review.saved", call_id, {"author": author})


def requeue(call_id: str, keep_speech: bool = True) -> bool:
    """Повторный разбор: например, сменили модель или скрипт. С keep_speech распознавание не повторяется."""
    with tx() as c:
        if not keep_speech:
            c.execute("DELETE FROM audio WHERE call_id=?", (call_id,))
        return bool(c.execute("UPDATE calls SET status='queued', attempts=0, error=NULL, run_after=0, updated=? WHERE id=? AND status!='processing'",
                              (time.time(), call_id)).rowcount)

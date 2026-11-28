"""История вкладки и вызов одного хода. Транзакция никогда не ждёт сетевой запрос."""
import json
import re
from contextlib import closing
from uuid import UUID

from training_service.courses import COURSES, PEOPLE
from training_service.store import Conflict

from .graph import run
from .provider import NeuralDeep

PAGES = {"home", "program", "skills", "trainer", "quiz", "library", "history", "journal",
         "review", "result", "run", "skill", "skill-result", "skill-compare", "material"}
TABLE = """CREATE TABLE IF NOT EXISTS dialog_messages (
    person TEXT NOT NULL, scope TEXT NOT NULL, thread TEXT NOT NULL,
    seq INTEGER NOT NULL, request TEXT NOT NULL, question TEXT NOT NULL,
    query TEXT NOT NULL, reply TEXT NOT NULL, memory TEXT NOT NULL,
    PRIMARY KEY(person,scope,thread,seq), UNIQUE(person,scope,thread,request))"""
WHERE = "person=? AND scope=? AND thread=?"


def uuid_field(data, name):
    try:
        return str(UUID(str(data.get(name))))
    except ValueError:
        raise ValueError("Некорректный идентификатор сообщения или диалога.") from None


def scope_for(store, data):
    person = data.get("person")
    if not isinstance(person, str) or person not in (store.people() if hasattr(store, "people") else PEOPLE):
        raise ValueError("Выберите учебный профиль.")
    page, target = data.get("page", "home"), data.get("target", "")
    if not isinstance(page, str) or page not in PAGES or not isinstance(target, str) or len(target) > 100:
        raise ValueError("Неизвестная страница обучения.")
    attempt = skill = None
    scope = "general"
    route = page
    if page in ("result", "review"):
        attempt = store.get(target)
        if attempt["person"] != person:
            raise KeyError("attempt")
        scope = "attempt/" + target
        route += "/" + target
    elif page == "skill-result":
        match = re.fullmatch(r"(C[1-7])/([1-9][0-9]{0,8})", target)
        if not match or not hasattr(store, "skill_feedback") or not (skill := store.skill_feedback(person, *match.groups())):
            raise KeyError("skill")
        scope = route = "skill-result/" + target
    elif page == "run" and target in COURSES:
        route += "/" + target
    elif page == "skill" and re.fullmatch("C[1-7]", target):
        route += "/" + target
    elif page == "material" and target in ("script", "checklist"):
        route += "/" + target
    return dict(person=person, page=route, attempt=attempt, skill=skill, route=route,
                private=bool(attempt and "callSource" in attempt["analysis"])), (person, scope, uuid_field(data, "thread"))


def recent(db, key):
    return list(reversed(db.execute(f"SELECT * FROM dialog_messages WHERE {WHERE} ORDER BY seq DESC LIMIT 20", key).fetchall()))


def handle(store, data, *, history=False, model=None):
    state, key = scope_for(store, data)
    with closing(store.connect()) as db:
        db.execute(TABLE)
        rows = recent(db, key)
    revision = rows[-1]["seq"] if rows else 0
    if history:
        return dict(revision=revision, messages=[dict(question=r["question"], **json.loads(r["reply"])) for r in rows])
    question = data.get("message")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1800:
        raise ValueError("Введите вопрос длиной от 1 до 1800 символов.")
    question = question.strip()
    request = uuid_field(data, "request")
    expected = data.get("revision")
    if type(expected) is not int or expected < 0:
        raise ValueError("Некорректная версия диалога.")

    def replay(row):
        if row["question"] != question or row["seq"] != expected + 1:
            raise Conflict("Этот номер сообщения уже использован.")
        return json.loads(row["reply"]) | {"revision": row["seq"]}

    previous = next((r for r in rows if r["request"] == request), None)
    if previous:
        return replay(previous)
    if expected != revision:
        raise Conflict("Диалог обновился. Откройте последнюю версию.")
    memory = [dict(question=r["question"], query=r["query"], tool=json.loads(r["reply"])["tool"],
                   answer=r["memory"]) for r in rows[-5:]]
    finished = run(state | dict(store=store, question=question, history=memory,
                                model=model if model is not None else NeuralDeep.configured()))
    reply = finished["result"]
    # Сохраняем текст для продолжения без персональных комментариев и исходных звонков в промпте.
    context = " ".join(s["title"] for s in reply["sources"]) if state["attempt"] or state["skill"] else reply["answer"]
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        same = db.execute(f"SELECT * FROM dialog_messages WHERE {WHERE} AND request=?", (*key, request)).fetchone()
        if same:
            return replay(same)
        latest = db.execute(f"SELECT COALESCE(MAX(seq),0) FROM dialog_messages WHERE {WHERE}", key).fetchone()[0]
        if latest != revision:
            raise Conflict("Диалог обновился. Откройте последнюю версию.")
        db.execute("INSERT INTO dialog_messages VALUES (?,?,?,?,?,?,?,?,?)",
                   (*key, revision + 1, request, question, finished["query"], json.dumps(reply, ensure_ascii=False), context[:900]))
    return reply | {"revision": revision + 1}

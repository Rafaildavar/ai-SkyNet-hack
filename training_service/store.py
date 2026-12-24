"""SQLite-хранилище завершённых попыток и решений руководителя."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import UUID

from .analysis import answer_key, mock_analysis, score, VERDICTS
from .courses import PEOPLE, COURSES
from .cases import RNG, VARIANTS, build_case, public_question
from .case_grading import case_analysis, grade


class Conflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS attempts
                (id TEXT PRIMARY KEY, person TEXT NOT NULL, course TEXT NOT NULL,
                 created TEXT NOT NULL, payload TEXT NOT NULL, analysis TEXT NOT NULL,
                 review TEXT, origin TEXT REFERENCES attempts(id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS quiz_sessions
                (id TEXT PRIMARY KEY, person TEXT NOT NULL, course TEXT NOT NULL,
                 variant INTEGER NOT NULL, plan TEXT NOT NULL, answers TEXT NOT NULL)""")
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM attempts LIMIT 1").fetchone():
                self.seed(db)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def seed(self, db):
        for i, (person, cid, choices) in enumerate([
            ("anna", "conditions", [0, 0, 2]), ("max", "support", [1, 2, 0]),
            ("anna", "contact", [0, 0, 0]),
        ]):
            course = COURSES[cid]
            if course["kind"] == "quiz":
                plan = build_case(cid, i)
                answers = []
                for q in plan["questions"]:
                    values = {}
                    for field in q["fields"]:
                        value = field["expected"]
                        if field["kind"] == "one":
                            value = value[0]
                        if i == 0 and field["kind"] == "many":
                            value = [option["id"] for option in field["options"]]
                        values[field["key"]] = value
                    answers.append(dict(question=q["id"], values=values))
                result = case_analysis(plan, answers)
            else:
                answers = choices
                result = mock_analysis(course, choices)
            review = None
            if i == 0:
                decisions = [dict(id="F3", action="confirm", verdict="miss",
                                  turn=result["findings"][-1]["evidence"][-1],
                                  comment="Перед оформлением перечислите все три суммы.")]
                review = dict(decisions=decisions, score=score(result["findings"], decisions),
                              saved=(now()-timedelta(days=1)).isoformat())
            db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                       (f"demo-{i+1}", person, cid, (now()-timedelta(days=3-i)).isoformat(),
                        json.dumps(answers), json.dumps(result), json.dumps(review) if review else None))

    @staticmethod
    def read(row, full=False):
        analysis = json.loads(row["analysis"])
        review = json.loads(row["review"]) if row["review"] else None
        decisions = {d["id"]: d for d in review["decisions"]} if review else {}
        errors = [f for f in analysis["findings"] if f["verdict"] != "ok"]
        active = [f for f in errors if decisions.get(f["id"], f)["verdict"] != "ok"]
        item = dict(id=row["id"], person=row["person"], course=row["course"],
                    created=row["created"], score=review["score"] if review else analysis["score"],
                    errorCount=len(active), sourceAttempt=row["origin"],
                    status="reviewed" if review else "auto" if errors else "clean",  # auto — разобрано системой, правка руководителя не обязательна
                    practice=[dict(course=f["practice"], criterion=f["criterion"], title=f["title"])
                              for f in active])
        if full:
            item.update(analysis=analysis, review=review)
        return item

    def list(self):
        with closing(self.connect()) as db:
            return [self.read(r) for r in db.execute("SELECT * FROM attempts ORDER BY created DESC, id")]

    def get(self, id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM attempts WHERE id=?", (id,)).fetchone()
            if row is None:
                raise KeyError(id)
            return self.read(row, True)

    @staticmethod
    def session_view(id, plan, answers):
        index = len(answers)
        if index == len(plan["questions"]):
            return dict(attemptId=id)
        return dict(id=id, title=plan["title"], facts=plan["facts"], turns=plan["turns"],
                    index=index, total=len(plan["questions"]), question=public_question(plan["questions"][index]))

    def start_quiz(self, data):
        person, cid = data.get("person"), data.get("course")
        if not isinstance(person, str) or person not in PEOPLE or cid not in ("conditions", "contact"):
            raise ValueError("Выберите учебный профиль и тест.")
        try:
            id = str(UUID(str(data.get("id"))))
        except ValueError:
            raise ValueError("Некорректный номер попытки.") from None
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM quiz_sessions WHERE id=?", (id,)).fetchone()
            if row is not None:
                if (row["person"], row["course"]) != (person, cid):
                    raise Conflict("Вариант уже выдан другому профилю или тесту.")
                return self.session_view(id, json.loads(row["plan"]), json.loads(row["answers"]))
            if db.execute("SELECT 1 FROM attempts WHERE id=?", (id,)).fetchone():
                raise Conflict("Номер попытки уже использован.")
            usage = db.execute("""SELECT variant, count(*) AS uses, max(rowid) AS latest
                                  FROM quiz_sessions WHERE person=? AND course=?
                                  GROUP BY variant ORDER BY latest DESC""", (person, cid)).fetchall()
            counts = {row["variant"]: row["uses"] for row in usage}
            candidates = [v for v in VARIANTS if not usage or v != usage[0]["variant"]]
            least_used = min(counts.get(v, 0) for v in candidates)
            variant = RNG.choice([v for v in candidates if counts.get(v, 0) == least_used])
            plan = build_case(cid, variant)
            db.execute("INSERT INTO quiz_sessions VALUES (?, ?, ?, ?, ?, '[]')",
                       (id, person, cid, variant, json.dumps(plan)))
            return self.session_view(id, plan, [])

    def answer_quiz(self, id, data):
        index, response = data.get("index"), data.get("answer")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM quiz_sessions WHERE id=?", (id,)).fetchone()
            if row is None:
                raise KeyError(id)
            if data.get("person") != row["person"]:
                raise Conflict("Эта попытка относится к другому профилю.")
            plan, answers = json.loads(row["plan"]), json.loads(row["answers"])
            if type(index) is not int or not 0 <= index < len(plan["questions"]):
                raise ValueError("Некорректный номер вопроса.")
            if index < len(answers):
                if answers[index] != response:
                    raise Conflict("Ответ на этот вопрос уже зафиксирован.")
                return self.session_view(id, plan, answers)
            if index != len(answers):
                raise Conflict("Сначала завершите текущий вопрос.")
            verdict, _ = grade(plan["questions"][index], response)
            answers.append(response)
            if index == 1 and verdict != "ok":
                plan["questions"][2] = plan["followup"]
                plan["followupReason"] = "После неполного или ошибочного ответа на второй вопрос выдано задание на перепроверку."
            encoded = json.dumps(answers)
            db.execute("UPDATE quiz_sessions SET answers=?, plan=? WHERE id=?",
                       (encoded, json.dumps(plan), id))
            if len(answers) == len(plan["questions"]):
                analysis = case_analysis(plan, answers)
                db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)",
                           (id, row["person"], row["course"], now().isoformat(), encoded, json.dumps(analysis)))
            return self.session_view(id, plan, answers)

    def submit(self, data):
        person, cid, answers = (data.get(k) for k in ("person", "course", "answers"))
        if not isinstance(person, str) or person not in PEOPLE or not isinstance(cid, str) or cid not in COURSES:
            raise ValueError("Выберите учебный профиль и задание.")
        course = COURSES[cid]
        try:
            id = str(UUID(str(data.get("id"))))
        except ValueError:
            raise ValueError("Некорректный номер попытки.") from None
        origin = data.get("sourceAttempt")
        if origin is not None and not isinstance(origin, str):
            raise ValueError("Некорректная исходная попытка.")
        payload = json.dumps(answers)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM attempts WHERE id=?", (id,)).fetchone()
            if old:
                if (old["person"], old["course"], old["payload"], old["origin"]) != (person, cid, payload, origin):
                    raise Conflict("Этот номер попытки уже использован.")
                return self.read(old, True)
            if course["kind"] == "quiz":
                raise ValueError("Сначала откройте индивидуальный вариант теста.")
            if db.execute("SELECT 1 FROM quiz_sessions WHERE id=?", (id,)).fetchone():
                raise Conflict("Номер попытки уже использован.")
            if (not isinstance(answers, list) or len(answers) != len(course["steps"])
                    or any(type(a) is not int or a not in range(3) for a in answers)):
                raise ValueError("Нужен один ответ на каждый вопрос.")
            if origin is not None:
                parent = db.execute("SELECT * FROM attempts WHERE id=? AND person=?", (origin, person)).fetchone()
                if not parent or cid not in {p["course"] for p in self.read(parent)["practice"]}:
                    raise ValueError("Задание должно соответствовать сохранённому замечанию.")
            analysis = mock_analysis(course, [answer_key(course, i, a) for i, a in enumerate(answers)])
            db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
                       (id, person, cid, now().isoformat(), payload, json.dumps(analysis), origin))
        return self.get(id)

    def review(self, id, data):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM attempts WHERE id=?", (id,)).fetchone()
            if row is None:
                raise KeyError(id)
            attempt = self.read(row, True)
            if attempt["status"] != "auto":
                raise Conflict("По этой попытке разбор уже завершён.")
            analysis = attempt["analysis"]
            errors = [f for f in analysis["findings"] if f["verdict"] != "ok"]
            turns = {t["id"] for t in analysis["turns"] if t["role"] == "Сотрудник"}
            decisions = data.get("decisions")
            if not isinstance(decisions, list) or len(decisions) != len(errors):
                raise ValueError("Примите решение по каждому замечанию.")
            resolved = []
            for f, d in zip(errors, decisions, strict=True):
                if not isinstance(d, dict) or d.get("id") != f["id"]:
                    raise ValueError("Некорректная ссылка на замечание.")
                action, note = d.get("action"), d.get("comment", "")
                if action not in ("confirm", "edit", "dismiss") or not isinstance(note, str) or len(note) > 1500:
                    raise ValueError("Проверьте решение и комментарий (до 1500 символов).")
                if action in ("edit", "dismiss") and not note.strip():
                    raise ValueError("Укажите причину изменения или снятия замечания.")
                verdict = {"confirm": f["verdict"], "dismiss": "ok", "edit": d.get("verdict")}[action]
                turn = d.get("turn") if action == "edit" else f["evidence"][-1]
                if verdict not in VERDICTS or not isinstance(turn, str) or turn not in turns:
                    raise ValueError("Выберите вердикт и реплику сотрудника.")
                resolved.append(dict(id=f["id"], action=action, verdict=verdict, comment=note.strip(), turn=turn))
            result = dict(decisions=resolved, score=score(analysis["findings"], resolved), saved=now().isoformat())
            db.execute("UPDATE attempts SET review=? WHERE id=?", (json.dumps(result), id))
        return self.get(id)

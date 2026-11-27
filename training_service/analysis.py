"""Адаптер AI Core System Analysis для демо. Все результаты детерминированы."""
from .courses import COURSES, CRITERIA, PRACTICE
from .cases import QUESTION_COUNT

VERDICTS = ("ok", "partial", "miss")
VALUES = {"ok": 1, "partial": 0.5, "miss": 0}


def client_text(course, index, previous):
    step = course["steps"][index]
    if course["kind"] == "trainer" and previous == 2 and step["after_miss"]:
        return step["after_miss"]
    return step["client"]


def score(findings, decisions=()):
    by_id = {decision["id"]: decision for decision in decisions}
    values = {}
    for item in findings:
        decision = by_id.get(item["id"])
        verdict = decision["verdict"] if decision else item["verdict"]
        code = item["criterion"]
        values[code] = min(values.get(code, 1), VALUES[verdict])
    return round(100 * sum(CRITERIA[c][1] * v for c, v in values.items())
                 / sum(CRITERIA[c][1] for c in values))


def mock_analysis(course, answers):
    transcript, findings = [], []
    for i, (step, choice) in enumerate(zip(course["steps"], answers, strict=True)):
        prompt_id, answer_id = f"T{2*i+1}", f"T{2*i+2}"
        transcript.extend([
            {"id": prompt_id, "role": "Клиент", "text": client_text(course, i, answers[i-1] if i else None)},
            {"id": answer_id, "role": "Сотрудник", "text": step["options"][choice]},
        ])
        code = step["criterion"]
        practice = course["id"] if course["kind"] == "trainer" else PRACTICE[code]
        # Сохраняем снимок реплик и рекомендаций для последующего разбора.
        findings.append(dict(id=f"F{i+1}", criterion=code, title=CRITERIA[code][0],
                             verdict=VERDICTS[choice], evidence=[prompt_id, answer_id],
                             advice=step["advice"], example=step["options"][0], practice=practice))
    return dict(source="AI Core System Analysis · мок", turns=transcript,
                findings=findings, score=score(findings))


def answer_key(course, step, position):
    return (position + step + list(COURSES).index(course["id"]) + 1) % 3


def public_course(course):
    base = {k: v for k, v in course.items() if k != "steps"}
    if course["kind"] == "quiz":
        return dict(base, questionCount=QUESTION_COUNT)
    steps = []
    for i, item in enumerate(course["steps"]):
        # Порядок вариантов отличается между заданиями и вопросами.
        order = [answer_key(course, i, n) for n in range(3)]
        steps.append({"prompt": item["client"], "options": [
            {"id": pos, "text": item["options"][n]} for pos, n in enumerate(order)
        ], "followups": (
            [client_text(course, i + 1, n) for n in order]
            if i+1 < len(course["steps"]) and course["kind"] == "trainer" else []
        )})
    return dict(base, steps=steps)

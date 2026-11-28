"""Независимые ожидаемые суммы и вердикты учебных заданий."""
from unittest.mock import patch

from training_service.case_grading import grade
from training_service.cases import build_case, public_question


def graded(question, case_id, values, expected):
    actual, _ = grade(question, {"question": question["id"], "values": values})
    return {"id": case_id, "expected": expected, "actual": actual, "pass": expected == actual}


def grading_suite():
    rows = []
    # Первый учебный тариф: 350 ₽ по акции, затем 700 ₽, активация 150 ₽, аренда 70 ₽.
    amounts = [(500, 1200), (700, 1400), (570, 1340), (770, 1540)]
    with patch("training_service.cases.RNG.choice", side_effect=lambda choices: choices[0]):
        for variant, (first, total) in enumerate(amounts):
            question = build_case("conditions", variant)["questions"][1]
            public_fields = public_question(question)["fields"]
            rows.append({"id": f"public-fields-{variant}", "pass": bool(public_fields) and
                         all("expected" not in field for field in public_fields)})
            for expected, values in [("ok", (first, total)), ("partial", (first, total + 1)), ("miss", (0, 0))]:
                reply = dict(first=str(values[0]), total=str(values[1]))
                rows.append(graded(question, f"tariff-{variant}-{expected}", reply, expected))

            case = build_case("contact", variant)
            question = case["questions"][0]
            fields = public_question(question)["fields"]
            options = next(f["options"] for f in fields if f["key"] == "identity")
            actions = {opt["text"]: opt["id"] for opt in options}
            proceed = actions["Продолжить диагностику по указанному адресу."]
            clarify = actions["Сначала запросить актуальный адрес или договор."]
            right, wrong = (proceed, clarify) if variant % 2 else (clarify, proceed)
            reply = "Да, всё верно." if variant % 2 else "Нет, это мой прежний адрес. Я переехал."
            refs = {t["text"]: t["id"] for t in case["turns"] if t["role"] == "Клиент"}
            grounded, unrelated = refs[reply], refs["У меня пропал интернет, помогите разобраться."]
            for expected, action, evidence in [("ok", right, grounded), ("partial", right, unrelated), ("miss", wrong, grounded)]:
                rows.append(graded(question, f"identity-{variant}-{expected}",
                                   {"identity": action, "evidence": evidence}, expected))
    return rows

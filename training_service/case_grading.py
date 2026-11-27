"""Проверка структурированных ответов по сохранённому варианту кейса."""
import re

from .analysis import score
from .courses import CRITERIA


def check_field(field, value):
    kind, expected = field["kind"], field["expected"]
    check = {"label": field["label"], "decisive": field.get("decisive", False)}
    if kind in ("one", "many"):
        selected = value if kind == "many" else [value]
        options = {item["id"]: item["text"] for item in field["options"]}
        if (not isinstance(selected, list) or not selected or
                any(not isinstance(s, str) or s not in options for s in selected) or
                len(set(selected)) != len(selected)):
            raise ValueError("Выберите допустимые варианты для каждого поля.")
        selected_ids, expected_ids = set(selected), set(expected)
        missing = expected_ids - selected_ids
        extra = selected_ids - expected_ids
        verdict = "miss"
        if not missing and not extra:
            verdict = "ok"
        elif (kind == "many" and selected_ids != set(options)
              and len(selected_ids & expected_ids) > len(extra)):
            verdict = "partial"
        check.update(answer=" • ".join(options[s] for s in selected),
                     expected=" • ".join(options[s] for s in expected),
                     missing=[options[s] for s in options if s in missing],
                     extra=[options[s] for s in options if s in extra])
    else:
        if not isinstance(value, str) or len(value) > 12:
            raise ValueError("Проверьте формат числа или времени.")
        raw = value.strip()
        if kind == "time":
            if not re.fullmatch(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]", raw):
                raise ValueError("Укажите время в формате ЧЧ:ММ.")
            normalized = raw.zfill(5)
        else:
            if not re.fullmatch(r"[0-9]{1,8}", raw):
                raise ValueError("Укажите целое неотрицательное число.")
            normalized = str(int(raw))
        verdict = "ok" if normalized == expected else "miss"
        check.update(answer=raw, expected=expected)
    return dict(check, verdict=verdict)


def grade(question, response):
    if (not isinstance(response, dict) or set(response) != {"question", "values"}
            or response["question"] != question["id"]):
        raise ValueError("Ответ должен относиться к текущему вопросу.")
    values = response.get("values")
    fields = question["fields"]
    if not isinstance(values, dict) or set(values) != {field["key"] for field in fields}:
        raise ValueError("Заполните все поля текущего вопроса.")
    checks = [check_field(field, values[field["key"]]) for field in fields]
    verdict = "partial"
    if all(c["verdict"] == "ok" for c in checks):
        verdict = "ok"
    elif (all(c["verdict"] == "miss" for c in checks)
          or any(f.get("decisive") and c["verdict"] == "miss" for f, c in zip(fields, checks))):
        verdict = "miss"
    return verdict, checks


def case_analysis(case, answers):
    turns, findings = list(case["turns"]), []
    for i, (q, answer) in enumerate(zip(case["questions"], answers, strict=True), 1):
        verdict, checks = grade(q, answer)
        prompt_id, reply_id = f"T{len(turns)+1}", f"T{len(turns)+2}"
        summary = "\n".join(f'{c["label"]} — {c["answer"]}' for c in checks)
        turns.extend([dict(id=prompt_id, role="Задание", text=q["prompt"]),
                      dict(id=reply_id, role="Сотрудник", text=summary)])
        code = q["criterion"]
        references = list(q["references"])
        selected_turn = answer["values"].get("evidence")
        if selected_turn and selected_turn not in references:
            references.append(selected_turn)
        findings.append(dict(id=f"F{i}", criterion=code, title=CRITERIA[code][0],
                             verdict=verdict, evidence=[*references, prompt_id, reply_id],
                             advice=q["advice"], example=q["example"], practice=q["practice"],
                             prompt=q["prompt"], checks=checks))
    return dict(source="AI Core System Analysis · мок", caseTitle=case["title"], facts=case["facts"],
                caseVersion=case["version"], followup=case.get("followupReason"),
                findings=findings, turns=turns, score=score(findings))

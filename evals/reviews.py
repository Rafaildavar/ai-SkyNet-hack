"""Проверки результата сохранения через публичные методы учебного сервиса."""
from copy import deepcopy
from inspect import signature
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from training_service.analysis import mock_analysis
from training_service.courses import COURSES
from training_service.store import Conflict, Store

ATTEMPT = "00000000-0000-4000-8000-000000000001"
CONFIRM = [{"id": "F1", "action": "confirm"}, {"id": "F2", "action": "confirm"}]
REVISE = [
    {"id": "F1", "action": "edit", "verdict": "miss", "turn": "T2", "comment": "Уточните адрес."},
    {"id": "F2", "action": "dismiss", "comment": "Ранее выполненные действия учтены."},
]


def isolated_store(path, analytics_root=None):
    options = {}
    parameters = signature(Store).parameters
    if "provider" in parameters:
        from training_service.agents import NeuralDeep
        options["provider"] = NeuralDeep()  # Принудительный офлайн даже при наличии ключа в .env.
    if "analytics_root" in parameters:
        options["analytics_root"] = analytics_root or path.parent
    return Store(path, **options)


def mentor_trace():
    from training_service.agents import run_agents

    analysis = mock_analysis(COURSES["support"], [1, 2, 0])
    before = deepcopy(analysis)
    note = {"id": "F2", "turn": "T4", "source": "s4", "observation": "Совет повторяет уже сделанный шаг."}
    other = note | {"id": "F1", "source": "s1"}  # Реплика T4 относится к F2.
    advice = {"id": "F2", "advice": "Уточните симптомы.", "example": "На каких устройствах пропала сеть?"}
    client = Mock(model="учебная заглушка")
    client.chat.side_effect = [{"items": [other, note]}, {"items": [advice | {"id": "F1"}, advice]}]
    result = run_agents(client, analysis)
    payloads = [call.args[1] for call in client.chat.call_args_list]
    return (len(payloads) == 2 and "observations" not in payloads[0] and payloads[1].get("observations") == [note]
            and [(c["id"], c["turn"], c["example"]) for c in result["cards"]] == [("F2", "T4", advice["example"])]
            and analysis == before)


def review_case(name, store):
    # Фиксированные публичные ответы дают partial, miss, ok по C1, C2, C3 (веса 1, 2, 3).
    store.submit({"id": ATTEMPT, "person": "max", "course": "support", "answers": [2, 2, 2]})
    decisions = {
        "confirm": CONFIRM, "revise": REVISE, "incomplete": CONFIRM[:1],
        "unknown-turn": [REVISE[0] | {"turn": "T999"}, REVISE[1]],
        "missing-reason": [REVISE[0], REVISE[1] | {"comment": "  "}],
        "second-review": REVISE,
    }[name]
    if name == "second-review":
        store.review(ATTEMPT, {"decisions": CONFIRM})
    before = {row["id"]: store.get(row["id"]) for row in store.list()}
    initial = before[ATTEMPT]
    accepted = name in ("confirm", "revise")
    expected = before.copy()
    status = "accepted"
    try:
        store.review(ATTEMPT, {"decisions": decisions, "score": 999})
    except Conflict:
        status = "conflict"
    except ValueError:
        status = "invalid"

    # Каждое чтение Store открывает новое соединение. Сверяем и остальные попытки журнала.
    after = {row["id"]: store.get(row["id"]) for row in store.list()}
    target = after.get(ATTEMPT, {})
    expected_status = "accepted" if accepted else "invalid"
    if name == "second-review":
        expected_status = "conflict"
    checks = {"disposition": status == expected_status,
              "original_score": initial["analysis"]["score"] == 58}
    if accepted:
        verdicts = ["partial", "miss"] if name == "confirm" else ["miss", "ok"]
        expected_score = 58 if name == "confirm" else 83
        resolved = []
        practice = []
        findings = initial["analysis"]["findings"]
        for i, (decision, verdict) in enumerate(zip(decisions, verdicts, strict=True)):
            resolved.append({"turn": f"T{2*i+2}", "comment": "", **decision, "verdict": verdict})
            if verdict != "ok":
                f = findings[i]
                practice.append({"course": "support", "criterion": f["criterion"], "title": f["title"]})
        saved = (target.get("review") or {}).get("saved")
        # Новые версии хранят также якорь и время назначения. Сверяем их с решением.
        active_decisions = [d for d in resolved if d["verdict"] != "ok"]
        for expected_task, actual_task, d in zip(practice, target.get("practice", []), active_decisions):
            if "turn" in actual_task:
                expected_task["turn"] = d["turn"]
            if "saved" in actual_task:
                expected_task["saved"] = saved
        expected[ATTEMPT] = initial | {
            "status": "reviewed", "score": expected_score, "errorCount": len(practice), "practice": practice,
            "review": {"decisions": resolved, "score": expected_score, "saved": saved},
        }
        checks["saved"] = bool(saved)
        analysis = target.get("analysis", {})
        employees = {t["id"] for t in analysis.get("turns", []) if t["role"] == "Сотрудник" and t["text"].strip()}
        cards = {f["id"]: f for f in analysis.get("findings", [])}
        actual_decisions = (target.get("review") or {}).get("decisions", [])
        active = [d for d in actual_decisions if d["verdict"] != "ok"]
        checks["operator_feedback"] = bool(active) and all(
            d["turn"] in employees and cards[d["id"]]["example"].strip() and cards[d["id"]]["advice"].strip()
            for d in active
        )
    checks["persisted_state"] = after == expected
    return {"id": name, "pass": all(checks.values()), "checks": checks, "response": status,
            "score_after": target.get("score")}


def review_benchmark():
    rows = []
    for name in ("confirm", "revise", "incomplete", "unknown-turn", "missing-reason", "second-review"):
        with TemporaryDirectory() as folder:
            try:
                rows.append(review_case(name, isolated_store(Path(folder) / "study.sqlite3")))
            except Exception as exc:
                rows.append({"id": name, "pass": False, "error": f"{type(exc).__name__}: {exc}"})
    return rows

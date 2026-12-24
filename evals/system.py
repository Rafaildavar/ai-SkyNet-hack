"""Сквозная проверка двух HTTP API в одноразовом хранилище."""
import argparse
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from unittest.mock import patch
from urllib.request import ProxyHandler, Request, build_opener

from .reporting import write_file
from .reviews import ATTEMPT, CONFIRM, isolated_store

ROOT = Path(__file__).resolve().parents[1]
OPENER = build_opener(ProxyHandler({}))
SESSION = "evals-system"  # звонки и разборы открыты только вошедшему руководителю


@contextmanager
def serve(handler, store=None):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.store = store
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def request(root, route, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = Request(root + route, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {SESSION}"})
    with OPENER.open(req, timeout=30) as response:
        return json.load(response)


def handlers(folder):
    from training_service.__main__ import Handler as TrainingHandler

    # main.py выводит пути .env и reviews из __file__. Копируем только точку входа.
    entry = folder / "main.py"
    copyfile(ROOT / "task04/main.py", entry)
    spec = spec_from_file_location("evals_analytics_http", entry)
    module = module_from_spec(spec)
    with patch.object(sys, "path", [str(ROOT / "task04"), *sys.path]):
        spec.loader.exec_module(module)
    module.WEB = ROOT / "task04/web"
    module.auth._sessions[SESSION] = {"login": "evals", "name": "Стенд", "role": "rop", "dept": "Отдел продаж", "person": None}
    return module.Handler, TrainingHandler


def workflow(folder, checks, timings, unavailable):
    analytics, training = handlers(folder)
    db = folder / "study.sqlite3"
    attempt = {"id": ATTEMPT, "course": "support", "person": "max", "answers": [2, 2, 2]}
    with serve(analytics) as a, serve(training, isolated_store(db, folder)) as t:
        dataset = request(a, "/api/data")
        panel = dataset["team"]["transcriptC4"]
        transcripts = [d for d in dataset["dialogs"] if d["turns"]]
        expected = {}
        for d in transcripts:
            verdicts = {f["verdict"] for f in d["pre"]["findings"] if f["criterion"] == "C4"}
            worst = next((v for v in ("miss", "partial", "check", "ok") if v in verdicts), None)
            if worst in {"miss", "partial", "ok"}:
                expected[d["id"]] = worst
        checks["dashboard_c4_denominators"] = (
            bool(expected) and panel["transcripts"] == len(transcripts)
            and panel["assessed"] == len(panel["calls"]) == len(expected)
            and panel["passed"] == sum(v == "ok" for v in expected.values())
            and {c["id"]: c["verdict"] for c in panel["calls"]} == expected)
        dialog = next(d for d in dataset["dialogs"] if d["id"] == "D-1042")
        start = perf_counter()
        result = request(a, "/api/analyze", {"dialogId": dialog["id"], "mode": "local"})
        timings["analyze_ms"] = round((perf_counter() - start) * 1000, 2)
        checks["local_analysis"] = result["mode"] == "local" and any(
            f["criterion"] == "C3" and f["verdict"] == "partial" and
            {"T6", "T11"} <= set(f["evidence"] + f["context"]) for f in result["findings"])
        f = next(f for f in result["findings"] if f["criterion"] == "C4" and f["verdict"] == "miss")
        turns = {turn["id"]: turn for turn in dialog["turns"]}
        quotes = []
        for ref in dict.fromkeys(f["evidence"] + f["context"]):
            turn = turns[ref]
            role = "Оператор" if turn["role"] == "o" else "Клиент"
            quotes.append(f'{ref} ({turn["time"]}) {role}: «{turn["text"]}»')
        review = {"id": "eval-D-1042", "dialogId": dialog["id"], "topic": result["topic"],
                  "items": [{"criterion": "C4", "title": f["title"], "verdict": "miss", "focus": f["evidence"][0],
                             "quotes": quotes, "action": f["suggestion"], "phrase": f["betterPhrase"]}],
                  "decisions": [{"criterion": "C4", "type": "confirm"}]}
        checks["analytics_save"] = request(a, "/api/reviews", review).get("ok") is True
        info = request(t, "/api/platform")
        checks["training_catalog"] = "support" in {course["id"] for course in info["courses"]}
        if "callPriorities" in info:
            checks["confirmed_call_in_training"] = any(
                p["criterion"] == "C4" and p["count"] == 1 and not p["demo"] for p in info["callPriorities"])
        else:
            unavailable.append("confirmed_call_in_training")
        initial = request(t, "/api/attempts", attempt)
        checks["training_score"] = initial["status"] == "pending" and initial["score"] == 58
        saved = request(t, f"/api/attempts/{ATTEMPT}/review", {"decisions": CONFIRM})
        checks["training_review"] = (saved["status"] == "reviewed" and saved["score"] == 58 and
                                     [p["criterion"] for p in saved["practice"]] == ["C1", "C2"])
    # Новые серверы и новое соединение с той же временной БД.
    with serve(analytics) as a, serve(training, isolated_store(db, folder)) as t:
        checks["analytics_read_after_reopen"] = request(a, "/api/reviews") == [review]
        checks["training_read_after_reopen"] = request(t, f"/api/attempts/{ATTEMPT}") == saved
        checks["retry_same_attempt"] = request(t, "/api/attempts", attempt) == saved
        followup = request(t, "/api/attempts", {**attempt, "id": "00000000-0000-4000-8000-000000000002",
                                                "sourceAttempt": ATTEMPT})
        checks["assigned_practice"] = followup["sourceAttempt"] == ATTEMPT and followup["course"] == "support"


def main(argv):
    parser = argparse.ArgumentParser(prog="python -m evals system", description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-all", action="store_true", help="Требовать также передачу замечания из аналитики в обучение.")
    args = parser.parse_args(argv)
    report = {"schema": 1, "data": "учебные", "checks": {}, "timings": {}, "unavailable": []}
    try:
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"LLM_BASE_URL": "", "LANGFUSE_PUBLIC_KEY": "",
                                                                 "NEURALDEEP_API_KEY": ""}):
            workflow(Path(tmp), report["checks"], report["timings"], report["unavailable"])
        passed = bool(report["checks"]) and all(report["checks"].values())
        report["status"] = "pass" if passed and not (args.require_all and report["unavailable"]) else "fail"
    except (OSError, ImportError, ValueError, KeyError, StopIteration, RuntimeError) as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}")
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        write_file(args.output, text)
    print(text, end="")
    return {"pass": 0, "fail": 1, "error": 2}[report["status"]]

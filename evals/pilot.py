"""Локальная оценка согласованного окна пилота по обезличенной JSONL-выгрузке."""
import argparse
from collections import defaultdict
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from statistics import mean, median

from task04.signal_review import data

from .metrics import ABSENT, classification, fraction
from .reporting import write_file

POLICY = Path(__file__).with_name("pilot_policy.json")
FIELDS = {
    "review": {"arm", "duration_ms", "flagged", "gold"},
    "call": {"arm", "reviewed"},
    "followup": {"arm", "repeated_14d"},
    "training": {"before", "after"},
    "topic": {"prediction", "gold"},
    "agent": {"platform", "decision", "grounded"},
    "request": {"platform", "elapsed_ms", "ok", "fallback"},
}
SAMPLE_MINIMUMS = {"min_reviews_per_arm", "min_audited_positives_per_arm", "min_audited_negatives_per_arm",
                   "min_training_assignments", "min_paired_attempts", "min_requests_per_platform",
                   "min_agent_audits_per_platform", "min_topic_labels_per_class",
                   "min_calls_per_arm", "min_followups_per_arm"}


def number(value, low=0, high=math.inf):
    return type(value) in (float, int) and low <= value <= min(high, sys.float_info.max)


def read_policy(path):
    policy = json.loads(path.read_text(encoding="utf-8"))
    rates = {"min_time_saving", "min_completion", "max_error_rate", "min_topic_macro_f1", "min_grounded_share",
             "min_followup_coverage"}
    if (not isinstance(policy, dict) or set(policy) != SAMPLE_MINIMUMS | rates | {"min_mean_gain_points", "max_p95_ms"}
            or not all(type(policy[k]) is int and policy[k] > 0 for k in SAMPLE_MINIMUMS)
            or not all(number(policy[k], 0, 1) for k in rates)
            or not number(policy["min_mean_gain_points"], 0, 100) or not number(policy["max_p95_ms"])):
        raise ValueError("Некорректные поля или пороги политики пилота.")
    return policy


def read_events(path):
    groups = defaultdict(list)
    seen = set()
    release = None
    digest = hashlib.sha256()
    labels = data.topics_week()["topics"]
    with path.open("rb") as stream:
        for line_no, line in enumerate(stream, 1):
            digest.update(line)
            if not line.strip():
                continue
            error = ValueError(f"Строка {line_no}: неверная схема, значение или повтор event_id.")
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                raise error from None
            kind = row.get("kind") if isinstance(row, dict) else None
            if not isinstance(kind, str) or kind not in FIELDS or set(row) != FIELDS[kind] | {"event_id", "kind", "release"}:
                raise error
            event_id = row["event_id"]
            if not isinstance(event_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", event_id) or event_id in seen:
                raise error
            if not isinstance(row["release"], str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", row["release"]):
                raise error
            if release is not None and release != row["release"]:
                raise ValueError(f"Строка {line_no}: в выгрузке несколько релизов.")
            release = row["release"]
            if kind == "review":
                valid = (row["arm"] in ("manual", "assisted") and number(row["duration_ms"], 1, 2**53 - 1)
                         and type(row["flagged"]) is bool and (row["gold"] is None or type(row["gold"]) is bool))
            elif kind == "training":
                valid = number(row["before"], 0, 100) and (row["after"] is None or number(row["after"], 0, 100))
            elif kind == "call":
                valid = row["arm"] in ("manual", "assisted") and type(row["reviewed"]) is bool
            elif kind == "followup":
                valid = (row["arm"] in ("manual", "assisted") and
                         (row["repeated_14d"] is None or type(row["repeated_14d"]) is bool))
            elif kind == "topic":
                valid = all(row[k] is None or row[k] in labels for k in ("prediction", "gold"))
            elif kind == "agent":
                valid = (row["platform"] in ("analytics", "training")
                         and row["decision"] in (None, "confirm", "edit", "dismiss")
                         and (row["grounded"] is None or type(row["grounded"]) is bool))
            else:
                valid = (row["platform"] in ("analytics", "training") and number(row["elapsed_ms"], 0, 2**53 - 1)
                         and type(row["ok"]) is bool and type(row["fallback"]) is bool)
            if not valid:
                raise error
            seen.add(event_id)
            groups[kind].append({k: row[k] for k in FIELDS[kind]})
    return groups, release, digest.hexdigest()


def decision(ready, passed):
    if not ready:
        return "insufficient"
    return "pass" if passed else "fail"


def combined(statuses):
    statuses = set(statuses)
    if "fail" in statuses:
        return "fail"
    return "insufficient" if "insufficient" in statuses else "pass"


def reviews(rows, policy):
    arms = {}
    for arm in ("manual", "assisted"):
        sample = [r for r in rows if r["arm"] == arm]
        positive = [r for r in sample if r["gold"] is True]
        negative = [r for r in sample if r["gold"] is False]
        arms[arm] = {"n": len(sample), "median_ms": median(r["duration_ms"] for r in sample) if sample else None,
                     "audit_coverage": fraction(len(positive) + len(negative), len(sample)),
                     "recall": fraction(sum(r["flagged"] for r in positive), len(positive)),
                     "false_alarm_rate": fraction(sum(r["flagged"] for r in negative), len(negative))}
    manual, assisted = arms["manual"], arms["assisted"]
    saving = 1 - assisted["median_ms"] / manual["median_ms"] if manual["n"] and assisted["n"] else None
    enough_time = all(a["n"] >= policy["min_reviews_per_arm"] for a in arms.values())
    enough_positive = all(a["recall"]["total"] >= policy["min_audited_positives_per_arm"] for a in arms.values())
    enough_negative = all(a["false_alarm_rate"]["total"] >= policy["min_audited_negatives_per_arm"] for a in arms.values())
    gates = {"time": decision(enough_time, enough_time and saving >= policy["min_time_saving"]),
             "recall": decision(enough_positive, enough_positive and assisted["recall"]["rate"] >= manual["recall"]["rate"]),
             "false_alarms": decision(enough_negative, enough_negative and assisted["false_alarm_rate"]["rate"] <= manual["false_alarm_rate"]["rate"])}
    return {"status": combined(gates.values()), "gates": gates, "arms": arms, "time_saving": saving}


def learning(rows, policy):
    gains = [r["after"] - r["before"] for r in rows if r["after"] is not None]
    completion = fraction(len(gains), len(rows))
    gain = mean(gains) if gains else None
    enough_assigned = len(rows) >= policy["min_training_assignments"]
    enough_paired = len(gains) >= policy["min_paired_attempts"]
    gates = {"completion": decision(enough_assigned, enough_assigned and completion["rate"] >= policy["min_completion"]),
             "gain": decision(enough_paired, enough_paired and gain >= policy["min_mean_gain_points"])}
    return {"status": combined(gates.values()), "gates": gates,
            "completion": completion, "mean_paired_gain_points": gain}


def field_effect(calls, followups, policy):
    arms = {}
    for arm in ("manual", "assisted"):
        assigned = [r for r in calls if r["arm"] == arm]
        employees = [r["repeated_14d"] for r in followups if r["arm"] == arm]
        observed = [val for val in employees if val is not None]
        arms[arm] = {"call_review_share": fraction(sum(r["reviewed"] for r in assigned), len(assigned)),
                     "observed_followups": fraction(len(observed), len(employees)),
                     "repeat_error_share_14d": fraction(sum(observed), len(observed))}
    manual, assisted = arms["manual"], arms["assisted"]
    enough_calls = all(a["call_review_share"]["total"] >= policy["min_calls_per_arm"] for a in arms.values())
    enough_followups = all(a["repeat_error_share_14d"]["total"] >= policy["min_followups_per_arm"] and
                           a["observed_followups"]["rate"] >= policy["min_followup_coverage"] for a in arms.values())
    gates = {"call_review_share": decision(enough_calls, enough_calls and
                  assisted["call_review_share"]["rate"] >= manual["call_review_share"]["rate"]),
             "repeat_error_share_14d": decision(enough_followups, enough_followups and
                  assisted["repeat_error_share_14d"]["rate"] <= manual["repeat_error_share_14d"]["rate"])}
    return {"status": combined(gates.values()), "gates": gates, "arms": arms}


def service(rows, policy):
    times = sorted(r["elapsed_ms"] for r in rows)
    errors = fraction(sum(not r["ok"] for r in rows), len(rows))
    p95 = times[math.ceil(0.95 * len(times)) - 1] if times else None
    ready = len(rows) >= policy["min_requests_per_platform"]
    return {"status": decision(ready, ready and errors["rate"] <= policy["max_error_rate"] and p95 <= policy["max_p95_ms"]),
            "p95_ms": p95, "errors": errors, "fallback": fraction(sum(r["fallback"] for r in rows), len(rows))}


def topic_quality(rows, policy):
    labels = data.topics_week()["topics"]
    pairs = [(r["gold"], r["prediction"] or ABSENT) for r in rows if r["gold"] is not None]
    scores = classification(pairs, labels) if pairs else None
    ready = bool(scores) and all(c["support"] >= policy["min_topic_labels_per_class"]
                                 for c in scores["per_class"].values())
    return {"status": decision(ready, ready and scores["macro_f1"] >= policy["min_topic_macro_f1"]),
            "audit_coverage": fraction(len(pairs), len(rows)),
            "prediction_coverage": fraction(sum(r["prediction"] is not None for r in rows), len(rows)),
            "scores": scores}


def agent_quality(rows, policy):
    audited = [r for r in rows if r["grounded"] is not None]
    reviewed = [r for r in rows if r["decision"] is not None]
    grounded = fraction(sum(r["grounded"] for r in audited), len(audited))
    ready = len(audited) >= policy["min_agent_audits_per_platform"]
    return {"status": decision(ready, ready and grounded["rate"] >= policy["min_grounded_share"]),
            "grounded": grounded, "audit_coverage": fraction(len(audited), len(rows)),
            "review_coverage": fraction(len(reviewed), len(rows)),
            "decisions": {d: fraction(sum(r["decision"] == d for r in reviewed), len(reviewed))
                          for d in ("confirm", "edit", "dismiss")}}


def summarize(groups, policy):
    sections = {"analytics_reviews": reviews(groups.get("review", []), policy),
                "field_effect": field_effect(groups.get("call", []), groups.get("followup", []), policy),
                "training_transfer": learning(groups.get("training", []), policy),
                "topic_model": topic_quality(groups.get("topic", []), policy)}
    for platform in ("analytics", "training"):
        sections[f"{platform}_agent"] = agent_quality(
            [r for r in groups.get("agent", []) if r["platform"] == platform], policy)
        sections[f"{platform}_requests"] = service(
            [r for r in groups.get("request", []) if r["platform"] == platform], policy)
    status = combined(s["status"] for s in sections.values())
    return {"schema": 1, "status": status, "policy": policy, "sections": sections}


def main(argv):
    parser = argparse.ArgumentParser(prog="python -m evals pilot", description=__doc__)
    parser.add_argument("events", type=Path)
    parser.add_argument("--policy", type=Path, default=POLICY)
    parser.add_argument("--window", nargs=2, type=date.fromisoformat, metavar=("START", "END"),
                        help="Даты окна заранее отобранной выгрузки включительно, ГГГГ-ММ-ДД.")
    parser.add_argument("--output", type=Path, help="JSON с агрегатами. По умолчанию выводится в stdout.")
    args = parser.parse_args(argv)
    try:
        if args.window and args.window[0] > args.window[1]:
            raise ValueError("Дата начала окна позже даты окончания.")
        if args.output and args.output.resolve() in {args.events.resolve(), args.policy.resolve()}:
            raise ValueError("Путь отчёта совпадает со входными данными.")
        groups, release, checksum = read_events(args.events)
        result = summarize(groups, read_policy(args.policy))
        result.update(release=release, input_sha256=checksum)
        if args.window:
            result["window"] = {"start": args.window[0].isoformat(), "end": args.window[1].isoformat()}
        text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            write_file(args.output, text)
            print(f"{result['status']} · {args.output}")
        else:
            print(text, end="")
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    return {"pass": 0, "fail": 1, "insufficient": 3}[result["status"]]

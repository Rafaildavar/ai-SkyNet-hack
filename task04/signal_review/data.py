"""Загрузка учебных данных. Реплики получают номера T1..Tn и учебные таймкоды."""
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def load(name: str):
    return json.loads((DATA / name).read_text("utf-8"))


def fmt_time(sec: int) -> str:
    return f"{sec // 60:02d}:{sec % 60:02d}"


def prepare_turns(turns: list[dict]) -> list[dict]:
    """Номера реплик и таймкоды. Для записей таймкоды настоящие (из распознавания речи),
    для текстовых диалогов оцениваются по длине реплики (~14 символов в секунду)."""
    out, sec = [], 0
    for i, t in enumerate(turns, 1):
        real = t.get("start")
        time = fmt_time(int(real)) if real is not None else (t.get("time") or fmt_time(sec))
        x = {"id": f"T{i}", "role": t["role"], "text": t["text"], "time": time}
        if real is not None:
            x |= {"start": real, "end": t.get("end", real)}
        out.append(x)
        sec += max(2, round(len(t["text"]) / 14)) + 1
    return out


@lru_cache
def criteria() -> list[dict]:
    return load("criteria.json")


@lru_cache
def catalog() -> dict:
    return load("catalog.json")


@lru_cache
def topics_week() -> dict:
    return load("topics_week.json")


@lru_cache
def checklist() -> dict:
    return load("checklist.json")


@lru_cache
def gold() -> dict:
    return load("gold.json")


def dialogs(*, include_experiments: bool = False) -> list[dict]:
    rows = load("dialogs.json")
    if include_experiments:
        rows.extend(load("experiments.json").get("demoDialogs", []))
    return [{**d, "turns": prepare_turns(d["turns"])} for d in rows]


def crit_map() -> dict:
    return {c["id"]: c for c in criteria()}

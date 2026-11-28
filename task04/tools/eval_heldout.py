"""Понимание текста на отложенной выборке (data/heldout.json): 10 диалогов, не использованных при настройке правил.

    python tools/eval_heldout.py [--mode local|hybrid]

Сравнивает с меткой человека: тему, факты C3–C5 (худший вердикт), шаги S8/S9, итог звонка
(positive / negative / unknown), типы возражений и раздражение клиента. Печатает долю совпадений
по каждому полю и все расхождения — их и нужно разбирать.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from signal_review import data, meta  # noqa: E402

RANK = {"miss": 0, "partial": 1, "check": 2, "ok": 3}
POS = {"connect", "agreed", "resolved"}
NEG = {"refused", "thinking"}


def run(mode: str = "local") -> dict:
    hd = data.load("heldout.json")["dialogs"]
    score, misses = defaultdict(lambda: [0, 0]), []
    for d in hd:
        turns = data.prepare_turns([{"role": r, "text": t} for r, t in d["turns"]])
        r = meta.analyze({"id": d["id"], "turns": turns}, mode)
        got = {"topic": r["topic"]}
        for c in ("C3", "C4", "C5"):
            vs = [f["verdict"] for f in r["findings"] if f["criterion"] == c]
            got[c] = min(vs, key=RANK.get) if vs else "нет вывода"
        st = {s["id"]: s["status"] for s in r["script"]["steps"]}
        got["S8"], got["S9"] = st["S8"], st["S9"]
        oc = r["client"]["outcome"]["code"]
        got["outcome"] = "positive" if oc in POS else "negative" if oc in NEG else "unknown"
        got["objections"] = sorted({o["type"] for o in r["client"]["objections"]})
        got["anger"] = any(s["state"] == "раздражён" for s in r["client"]["states"])
        for k, want in d["labels"].items():
            ok = (set(got[k]) == set(want)) if k == "objections" else got[k] == want
            score[k][0] += ok
            score[k][1] += 1
            if not ok:
                misses.append(f"{d['id']} {k}: ждали {want}, получили {got[k]}")
    return {"score": {k: f"{a}/{b}" for k, (a, b) in score.items()},
            "total": f"{sum(a for a, _ in score.values())}/{sum(b for _, b in score.values())}", "misses": misses}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="local", choices=["local", "hybrid"])
    res = run(ap.parse_args().mode)
    print("| Поле | Совпало |\n|---|---|")
    for k, v in res["score"].items():
        print(f"| {k} | {v} |")
    print(f"| **всего** | **{res['total']}** |\n")
    print("Расхождения:" if res["misses"] else "Расхождений нет.")
    for m in res["misses"]:
        print("  -", m)


if __name__ == "__main__":
    main()

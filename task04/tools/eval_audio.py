"""Стенд проверки на реальных записях: папка с 20–30 звонками → разбор каждого → сводная таблица.

    python tools/eval_audio.py путь/к/папке [--labels разметка.csv] [--out результаты]

Для каждой записи: стерео или моно, число реплик, доля речи клиента, эмоции клиента по голосу,
ровность голоса оператора, итог звонка, шаги скрипта, баллы 1–7 по компетенциям.

Если передать --labels (CSV: file, topic, outcome, client_emotion, operator_even, K1..K10 — любые
колонки можно оставить пустыми), стенд посчитает совпадение агента с человеком. Без разметки стенд
создаёт шаблон labels_template.csv, который руководитель заполняет по прослушиванию.
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from signal_review import audio, data, meta  # noqa: E402

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac"}


def run_one(path: Path) -> dict:
    t0 = time.time()
    p = audio.process(str(path))
    d = {"id": path.stem, "turns": data.prepare_turns(p["turns"]), "audio": p["audio"]}
    r = meta.analyze(d, "local")
    cl, cp = r["client"], r["competencies"]
    emo = [s["voice"]["label"] for s in cl["states"] if s.get("voice", {}).get("level")]
    return {"file": path.name, "sec": round(time.time() - t0, 1), "stereo": p["audio"]["stereo"], "turns": len(d["turns"]),
            "clientShare": cl["dynamics"]["clientShare"], "topic": r["topic"], "outcome": cl["outcome"]["code"],
            "client_emotion": "; ".join(sorted(set(emo))) or "ровно", "mood": cl["mood"],
            "operator_even": cl["operatorVoice"].get("label", "мало данных"), "script": f'{r["script"]["done"]}/{r["script"]["total"]}',
            "compAvg": cp["avg"], **{c["id"]: c["score"] for c in cp["items"]}, "_review": r, "_turns": d["turns"]}


def agreement(rows: list[dict], labels: dict) -> list[str]:
    out, keys = [], ["topic", "outcome", "client_emotion", "operator_even"] + [f"K{i}" for i in range(1, 11)]
    for k in keys:
        pairs = [(r[k], labels[r["file"]].get(k)) for r in rows if r["file"] in labels and labels[r["file"]].get(k) not in (None, "")]
        if not pairs:
            continue
        if k.startswith("K"):
            ok = sum(1 for a, b in pairs if a is not None and abs(float(a) - float(b)) <= 1)
            out.append(f"| {k} | {ok}/{len(pairs)} (±1 балл) |")
        else:
            ok = sum(1 for a, b in pairs if str(b).lower() in str(a).lower())
            out.append(f"| {k} | {ok}/{len(pairs)} |")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--labels")
    ap.add_argument("--out", default="eval_out")
    a = ap.parse_args()
    files = sorted(p for p in Path(a.folder).iterdir() if p.suffix.lower() in AUDIO_EXT)
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    rows = []
    for f in files:
        try:
            r = run_one(f)
            (out / f"{f.stem}.json").write_text(json.dumps({"turns": r.pop("_turns"), "review": r.pop("_review")}, ensure_ascii=False, indent=1), "utf-8")
            rows.append(r)
            print(f"✓ {f.name}: {r['turns']} реплик, {r['sec']} с, компетенции {r['compAvg']}, клиент: {r['client_emotion']}")
        except Exception as e:  # битый файл не останавливает прогон
            print(f"✗ {f.name}: {e}")
    if not rows:
        print("Нет записей для разбора")
        return
    cols = list(rows[0].keys())
    with open(out / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in rows]
    if a.labels:
        labels = {row["file"]: row for row in csv.DictReader(open(a.labels, encoding="utf-8"))}
        lines += ["", "Совпадение с разметкой человека:", "| Поле | Совпало |", "|---|---|"] + agreement(rows, labels)
    else:
        with open(out / "labels_template.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["file", "topic", "outcome", "client_emotion", "operator_even"] + [f"K{i}" for i in range(1, 11)])
            for r in rows:
                w.writerow([r["file"]] + [""] * 14)
        lines += ["", f"Шаблон разметки для руководителя: {out / 'labels_template.csv'}"]
    (out / "report.md").write_text("\n".join(lines), "utf-8")
    print("\n".join(lines[-3:]))
    print(f"Готово: {len(rows)} записей → {out}/summary.csv, {out}/report.md")


if __name__ == "__main__":
    main()

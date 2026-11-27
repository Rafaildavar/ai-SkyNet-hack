"""Калибровка эмоций по голосу на размеченной русской речи (RESD, Aniemore/resd_annotated, MIT).

    python tools/calibrate_voice.py train.parquet test.parquet

Для каждой фразы считаются те же признаки, что в разборе звонка (audio.voice_stats): громкость речи,
высота тона, размах тона в полутонах, разброс громкости, яркость спектра и спектральный наклон.
Признаки центрируются по медиане (в звонке — по медиане этого же говорящего).

1. Порог громкости: разница средних «злость/энтузиазм − нейтраль» и «грусть − нейтраль»; F1 на test
   при этом пороге и при стартовых ±10 дБ.
2. Модель: логистическая регрессия на 6 признаках, 3 класса — восклицание (злость, энтузиазм),
   пониженный голос (грусть), ровно (нейтраль). Обучение на train, качество — на test.

Пишет data/voice_thresholds.json и data/voice_model.json — разбор подхватывает их сразу.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from signal_review import audio  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
LAB = {"anger": "up", "enthusiasm": "up", "sadness": "down", "neutral": "flat"}
F = audio.VOICE_FEATURES


def wav_bytes_to_pcm(b: bytes) -> np.ndarray:
    # Телефонный канал, как в звонках: 8 кГц, полоса 300–3400 Гц — иначе признаки спектра не переносятся
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1", "-af", "aresample=8000,highpass=f=300,lowpass=f=3400,aresample=16000",
                          "-ar", str(audio.SR), "-f", "f32le", "-"],
                         input=b, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def measure(path: str, split: str) -> list[dict]:
    rows = []
    for x in pq.read_table(path).to_pylist():
        pcm = wav_bytes_to_pcm(x["speech"]["bytes"])
        db = audio.frame_db(pcm)
        m = audio.vad(db)
        if m.sum() < 10:
            continue
        st = audio.voice_stats(pcm, m, db, audio.pitch(pcm, m))
        if st:
            rows.append({**st, "emotion": x["emotion"], "split": split})
    return rows


def vec(r: dict, med: dict) -> list[float]:
    out = []
    for k in F:
        v = r.get(k)
        v = med[k] if v is None or v != v else v
        out.append(12 * np.log2(v / med[k]) if k == "f0" else v - med[k])
    return out


def f1_at(rows, base, pos, sign, t):
    """F1 правила «громче (тише) базы на t дБ» для эмоций pos против нейтрали."""
    xs = [((r["energy"] - base) * sign, r["emotion"] in pos) for r in rows if r["emotion"] in pos | {"neutral"}]
    tp = sum(v >= t and y for v, y in xs)
    fp = sum(v >= t and not y for v, y in xs)
    fn = sum(v < t and y for v, y in xs)
    p = tp / (tp + fp) if tp + fp else 0
    rc = tp / (tp + fn) if tp + fn else 0
    return {"f1": round(2 * p * rc / (p + rc), 2) if p + rc else 0, "precision": round(p, 2), "recall": round(rc, 2)}


def main():
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import classification_report, f1_score
    train, test = measure(sys.argv[1], "train"), measure(sys.argv[2], "test")
    med = {k: float(np.nanmedian([r[k] for r in train if r[k] is not None])) for k in F}
    mean_db = lambda E: float(np.mean([r["energy"] for r in train if r["emotion"] in E]))
    neutral = mean_db({"neutral"})
    up_gap, down_gap = mean_db({"anger", "enthusiasm"}) - neutral, mean_db({"sadness"}) - neutral
    db_up = round(max(3.0, up_gap), 1)
    db_down = round(-db_up, 1)  # грусть в RESD не тише нейтрали (актёрский плач): берём симметричный порог
    th = {"db_up": db_up, "db_down": db_down,
          "source": f"калибровка на RESD (MIT): злость/энтузиазм громче нейтрали на {up_gap:+.1f} дБ; {len(train)} фраз train, {len(test)} test",
          "calibration": {"gap_up_db": round(up_gap, 1), "gap_sad_db": round(down_gap, 1),
                          "baseline": "средняя громкость нейтральной речи",
                          "test_at_threshold": {"up": f1_at(test, neutral, {"anger", "enthusiasm"}, 1, db_up),
                                                "down": f1_at(test, neutral, {"sadness"}, -1, -db_down)},
                          "test_at_10db": {"up": f1_at(test, neutral, {"anger", "enthusiasm"}, 1, 10),
                                           "down": f1_at(test, neutral, {"sadness"}, -1, 10)}}}
    tr = [r for r in train if r["emotion"] in LAB]
    te = [r for r in test if r["emotion"] in LAB]
    Xtr, Xte = np.array([vec(r, med) for r in tr]), np.array([vec(r, med) for r in te])
    mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-9
    m = LogisticRegression(max_iter=2000, class_weight="balanced").fit((Xtr - mu) / sd, [LAB[r["emotion"]] for r in tr])
    pred = m.predict((Xte - mu) / sd)
    yte = [LAB[r["emotion"]] for r in te]
    rep = classification_report(yte, pred, output_dict=True)
    model = {"features": F, "mu": mu.tolist(), "sd": sd.tolist(), "classes": m.classes_.tolist(), "coef": m.coef_.tolist(),
             "intercept": m.intercept_.tolist(), "source": "логистическая регрессия, RESD train в телефонном качестве (8 кГц, 300–3400 Гц); качество — RESD test",
             "test": {"macro_f1": round(f1_score(yte, pred, average="macro"), 2),
                      **{c: {"f1": round(rep[c]["f1-score"], 2), "precision": round(rep[c]["precision"], 2), "recall": round(rep[c]["recall"], 2)} for c in m.classes_}}}
    (DATA / "voice_thresholds.json").write_text(json.dumps(th, ensure_ascii=False, indent=1), "utf-8")
    (DATA / "voice_model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({"thresholds": th, "model_test": model["test"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

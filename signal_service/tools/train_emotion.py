"""Дообучение распознавания интонации на русской речи в телефонном качестве.

    python -m signal_service.tools.train_emotion resd .models/resd/train.parquet .models/resd/test.parquet
    python -m signal_service.tools.train_emotion calls            добавить поправки руководителей из базы сервиса

Энкодер GigaAM-Emo не меняется, поверх него обучается новая голова (логистическая регрессия на 4 класса): данных тысячи, а не
миллионы, и весь энкодер на них переобучился бы. Проверка — по диалогам: реплики одного диалога не попадают и в обучение, и в тест.
Голова сохраняется, только если она лучше исходной модели на телефонном звуке. На одном RESD это не так (см. docs/AUDIT.md):
нужны размеченные реплики реальных звонков.
"""
import io
import json
import re
import sys
from pathlib import Path

import numpy as np

from .. import clean, config, db, speech
from .bench_denoise import SR, mix, phone

audio = speech.audio
CLASSES = ["angry", "neutral", "positive", "sad"]
MAP = {"anger": "angry", "disgust": "angry", "neutral": "neutral", "happiness": "positive", "enthusiasm": "positive", "sadness": "sad"}  # страх в звонках не ищем
OUT = config.REPO / "task04" / "data" / "emotion_head.json"
CACHE = config.REPO / ".models" / "emotion_cache.npz"


def from_resd(paths):
    import pyarrow.parquet as pq
    import soundfile as sf
    from scipy.signal import resample_poly
    rng = np.random.default_rng(5)
    X, P, y, g, noisy = [], [], [], [], []
    babble = None
    for path in paths:
        for batch in pq.ParquetFile(path).iter_batches(64):
            for r in batch.to_pylist():
                if r["emotion"] not in MAP:
                    continue
                w, sr = sf.read(io.BytesIO(r["speech"]["bytes"]), dtype="float32", always_2d=True)
                w = resample_poly(w[:sr * 12, 0], SR, sr).astype(np.float32)
                if len(w) < SR * .6:
                    continue
                w /= np.abs(w).max() + 1e-9
                # фон для следующих фраз — смесь прошлых чужих голосов
                babble = np.resize(w, SR * 12) if babble is None else .8 * babble + .6 * np.roll(np.resize(w, SR * 12), int(rng.integers(SR)))
                nz = babble if rng.random() < .5 else rng.standard_normal(SR * 12)
                for k, x in enumerate((phone(w), phone(mix(w, nz, float(rng.uniform(5, 15))).astype(np.float32)))):
                    e, p = audio.emotion_embed(x)
                    X.append(e), P.append([p[c] for c in CLASSES]), y.append(CLASSES.index(MAP[r["emotion"]]))
                    g.append(int(re.match(r"\d+", r["name"])[0])), noisy.append(k)
        print(path, len(X), flush=True)
    return tuple(map(np.asarray, (X, P, y, g, noisy)))


def from_calls():
    """Поправки руководителей: PUT /v1/calls/{id}/review, поле emotions. Нужна ещё не удалённая запись."""
    X, P, y, g = [], [], [], []
    with db.tx() as c:
        rs = c.execute("SELECT c.id, c.audio_path, c.operator_channel oc, r.data FROM reviews r JOIN calls c ON c.id=r.call_id WHERE c.audio_path IS NOT NULL").fetchall()
    for n, r in enumerate(rs):
        marks = json.loads(r["data"]).get("emotions") or {}
        if not marks or not Path(r["audio_path"]).exists():
            continue
        x = audio.decode(r["audio_path"])
        for t in db.speech(r["id"])[0]:
            if t["id"] in marks:
                ch = (r["oc"] if t["role"] == "o" else 1 - r["oc"]) if r["oc"] in (0, 1) else 0
                seg = np.ascontiguousarray(x[int(t["start"] * SR):int(t["end"] * SR), ch])
                if len(seg) >= SR * .6:
                    e, p = audio.emotion_embed(seg)
                    X.append(e), P.append([p[k] for k in CLASSES]), y.append(CLASSES.index(marks[t["id"]])), g.append(10_000 + n)
    return tuple(map(np.asarray, (X, P, y, g, np.zeros(len(y)))))


def model():
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(), LogisticRegression(C=.003, class_weight="balanced", max_iter=2000))


def report(name, y, pr, thr=.5):
    from sklearn.metrics import f1_score
    from sklearn.metrics import average_precision_score
    out = {"macro_f1": round(f1_score(y, pr.argmax(1), average="macro"), 3), "ap": {c: round(average_precision_score(y == CLASSES.index(c), pr[:, CLASSES.index(c)]), 3) for c in ("angry", "sad")}}
    for c in ("angry", "sad"):
        k = CLASSES.index(c)
        hit = pr[:, k] >= thr
        out[c] = {"точность": round(float((y[hit] == k).mean()), 2) if hit.any() else None, "полнота": round(float(hit[y == k].mean()), 2)}
    print(name, json.dumps(out, ensure_ascii=False), flush=True)
    return out


def main():
    from sklearn.model_selection import GroupKFold, cross_val_predict
    if sys.argv[1] == "resd":
        X, P, y, g, nz = from_resd(sys.argv[2:])
        np.savez(CACHE, X=X, P=P, y=y, g=g, nz=nz)
    else:
        if CACHE.exists():
            z = np.load(CACHE)
            X, P, y, g, nz = (z[k] for k in ("X", "P", "y", "g", "nz"))
        if sys.argv[1] == "calls":
            more = from_calls()
            print("размеченных реплик из звонков:", len(more[2]))
            if len(more[2]):
                X, P, y, g, nz = (np.concatenate(p) for p in zip((X, P, y, g, nz), more))
    pr = cross_val_predict(model(), X, y, groups=g, cv=GroupKFold(5), method="predict_proba")
    print("реплик:", len(y), "диалогов:", len(set(g)))
    res = {}
    for k, nm in ((0, "телефон"), (1, "телефон + шум")):
        m = nz == k
        res[nm] = {"исходная": report(f"{nm} · исходная GigaAM-Emo", y[m], P[m]), "дообученная": report(f"{nm} · дообученная голова", y[m], pr[m])}
    # F1 при фиксированном пороге растёт и от простого сдвига порога, поэтому сравниваем среднюю точность (AP) по всем порогам
    if not all(r["дообученная"]["ap"][c] > r["исходная"]["ap"][c] + .02 for r in res.values() for c in ("angry", "sad")):
        sys.exit("дообученная голова не лучше исходной: не сохраняю")
    m = model().fit(X, y)
    sc, lr = m.named_steps.values()
    w = lr.coef_ / sc.scale_
    OUT.write_text(json.dumps({"classes": CLASSES, "coef": np.round(w, 6).tolist(), "bias": np.round(lr.intercept_ - w @ sc.mean_, 5).tolist(),
                               "metrics": res, "note": "Обучено signal_service/tools/train_emotion.py, проверка по диалогам (5 частей)"}, ensure_ascii=False), "utf-8")
    print("сохранено", OUT)


if __name__ == "__main__":
    main()

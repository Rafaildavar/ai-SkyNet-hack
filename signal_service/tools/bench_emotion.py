"""Сравнение моделей интонации на открытых русских записях в телефонном качестве.

    python -m signal_service.tools.bench_emotion fetch                 скачать наборы, около 1,9 ГБ
    python -m signal_service.tools.bench_emotion emo                   GigaAM-Emo, которая стоит в сервисе
    python -m signal_service.tools.bench_emotion gigachat-audio        модель сервера: имя провайдера с "audio": true из providers.json
    python -m signal_service.tools.bench_emotion emo+gigachat-audio    обе вместе, как в сервисе

Наборы: dusha — фразы по ролям, GigaAM-Emo училась на том же корпусе; resd — актёрские диалоги, их не видела ни одна модель сервиса;
calls — настоящие телефонные записи Open STT: реплики с бранью и угрозами против обычных той же длины. Разметка calls сделана по тексту,
поэтому это проверка «слышит ли модель настоящую злость», а не точность: часть обычных реплик тоже сказана со злостью.
Лицензии: Dusha — с указанием авторства, как CC BY-SA; RESD — MIT; Open STT — CC BY-NC, только для проверки, не для обучения.
"""
import io
import json
import sys
import time
import urllib.request

import numpy as np

from .. import config, speech, tone
from .bench_denoise import SR, mix, phone

DIR = config.REPO / ".models" / "emo"
HF = "https://huggingface.co/datasets"
FILES = {"dusha/test-0.parquet": f"{HF}/nixiieee/dusha_balanced/resolve/main/data/test-00000-of-00002.parquet",
         "dusha/test-1.parquet": f"{HF}/nixiieee/dusha_balanced/resolve/main/data/test-00001-of-00002.parquet",
         "resd/test.parquet": f"{HF}/Aniemore/resd_annotated/resolve/main/data/test-00000-of-00001-a2b788d59856c4ae.parquet",
         "resd/train.parquet": f"{HF}/Aniemore/resd_annotated/resolve/main/data/train-00000-of-00001-1f5fe73d1293189c.parquet",
         "calls/0.parquet": f"{HF}/Joarnixon/open-stt-calls/resolve/main/data/train-00000-of-00002.parquet",
         "calls/1.parquet": f"{HF}/Joarnixon/open-stt-calls/resolve/main/data/train-00001-of-00002.parquet"}
CLASSES = ["angry", "neutral", "positive", "sad"]
DUSHA = {0: 1, 1: 0, 2: 2, 3: 3}
RESD = {"anger": 0, "disgust": 0, "neutral": 1, "happiness": 2, "enthusiasm": 2, "sadness": 3}
CALLS = config.ROOT / "tools" / "angry_calls.json"  # какие записи Open STT взяты


def fetch():
    for name, url in FILES.items():
        p = DIR / name
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(url, p.with_suffix(".part"))
            p.with_suffix(".part").rename(p)
        print("есть", name, f"{p.stat().st_size / 1e6:.0f} МБ", flush=True)


def wave(b, cap=10):
    import soundfile as sf
    from scipy.signal import resample_poly
    w, sr = sf.read(io.BytesIO(b), dtype="float32", always_2d=True)
    w = w[:sr * cap, 0]
    w = w if sr == SR else resample_poly(w, SR, sr).astype(np.float32)
    return w / (np.abs(w).max() + 1e-9)


def rows(files, *cols):
    import pyarrow.parquet as pq
    for f in files:
        for b in pq.ParquetFile(DIR / f).iter_batches(128, columns=list(cols)):
            yield from b.to_pylist()


def noise(rng, talk, n):
    """гул колл-центра — шесть чужих голосов сразу, либо гудящая линия"""
    if rng.random() < .5:
        return sum(np.resize(talk[i], n) for i in rng.integers(len(talk), size=6))
    p = np.cumsum(rng.standard_normal(n))
    p -= np.convolve(p, np.ones(800) / 800, "same")
    return p / (p.std() + 1e-9) + .3 * rng.standard_normal(n)


def labelled(kind, per, files=None):
    """по per записей каждой эмоции: телефонный канал и он же с шумом 5–15 дБ"""
    rng = np.random.default_rng(3)
    files = files or [f for f in FILES if f.startswith(kind)]
    col, tag = ("audio", DUSHA) if kind == "dusha" else ("speech", RESD)
    by = [[] for _ in CLASSES]
    for r in rows(files, col, "emotion"):
        k = tag.get(r["emotion"])
        if k is not None and len(by[k]) < per * 3:
            by[k].append(r[col]["bytes"])
    got = [(k, wave(v[i])) for k, v in enumerate(by) for i in rng.permutation(len(v))[:per]]
    got = [(k, w) for k, w in got if len(w) >= SR]
    talk = [got[i][1] for i in rng.permutation(len(got))[:60]]
    y = np.array([k for k, _ in got])
    return {f"{kind}, телефон": (y, [phone(w) for _, w in got]),
            f"{kind}, телефон и шум": (y, [phone(mix(w, noise(rng, talk, len(w)), float(rng.uniform(5, 15))).astype(np.float32)) for _, w in got])}


def calls(per):
    ids = json.loads(CALLS.read_text("utf-8"))
    tag = {i: k for k, name in enumerate(("angry", "other")) for i in ids[name][:per * 3]}
    got = [(tag[i], wave(r["audio"]["bytes"])) for r in rows([f for f in FILES if f.startswith("calls")], "audio", "path") if (i := r["path"].split("/")[-1].removesuffix(".wav")) in tag]
    return {"calls, настоящие звонки": (np.array([k for k, _ in got]), [w for _, w in got])}


def judge(who):
    names = who.split("+")

    def one(x):
        p = speech.audio.emotion(x) if "emo" in names else None
        for n in names:
            if n != "emo":
                q = tone.listen(n, x) or p or dict.fromkeys(CLASSES, .25)
                p = tone.judge("c", p, q) if p else q
        return [p[c] for c in CLASSES]
    return one


def main():
    from sklearn.metrics import f1_score, roc_auc_score
    if sys.argv[1:2] == ["fetch"]:
        return fetch()
    who, per = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 100
    f, res = judge(who), {}
    for name, (y, xs) in {**labelled("dusha", per), **labelled("resd", per), **calls(per)}.items():
        t = time.time()
        p = np.array([f(x) for x in xs])
        a = p[:, 0] >= .5
        res[name] = {"реплик": len(y), "F1": None if name.startswith("calls") else round(f1_score(y, p.argmax(1), average="macro"), 3), "AUC злости": round(roc_auc_score(y == 0, p[:, 0]), 3),
                     "злость найдена": round(float(a[y == 0].mean()), 2), "отмечена на спокойных": round(float(a[y == 1].mean()), 2), "с на реплику": round((time.time() - t) / len(y), 3)}
        print(f"{name:26s}", "  ".join(f"{k} {v}" for k, v in res[name].items() if v is not None), flush=True)
    out = DIR / f"bench-{who}.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print("сохранено", out)


if __name__ == "__main__":
    main()

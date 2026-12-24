"""Что даёт очистка звука распознаванию: WER на русской речи (RESD, MIT) в телефонном качестве с шумом.

    python -m signal_service.tools.bench_denoise .models/resd/test.parquet [сколько фраз]
"""
import json
import re
import sys
import time

import numpy as np

from task04.signal_review import audio
from .. import clean

SR = 16000
norm = lambda s: re.sub(r"[^а-яa-z0-9 ]", " ", s.lower().replace("ё", "е")).split()


def edits(r, h):
    d = np.arange(len(h) + 1)
    for i, a in enumerate(r, 1):
        p, d = d, np.empty_like(d)
        d[0] = i
        for j, b in enumerate(h, 1):
            d[j] = min(p[j] + 1, d[j - 1] + 1, p[j - 1] + (a != b))
    return int(d[-1])


def phone(x):
    """Телефонный канал: 300–3400 Гц, 8 кГц, G.711 μ-law."""
    from scipy.signal import butter, resample_poly, sosfilt
    y = resample_poly(sosfilt(butter(4, [300, 3400], "bandpass", fs=SR, output="sos"), x), 1, 2)
    y = np.clip(y / (np.abs(y).max() + 1e-9) * .5, -1, 1)
    q = np.round(np.sign(y) * np.log1p(255 * np.abs(y)) / np.log(256) * 127) / 127
    return resample_poly(np.sign(q) * (np.power(256, np.abs(q)) - 1) / 255, 2, 1).astype(np.float32)


def mix(x, n, snr):
    n = np.resize(n, len(x))
    return x + n * np.sqrt((x ** 2).mean() / ((n ** 2).mean() + 1e-12) / 10 ** (snr / 10))


def main():
    import io
    import pyarrow.parquet as pq
    import soundfile as sf
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    rng = np.random.default_rng(7)
    rows = pq.read_table(sys.argv[1]).to_pylist()
    rows = [rows[i] for i in rng.permutation(len(rows))]
    wav = []
    for r in rows[:n + 8]:
        x, sr = sf.read(io.BytesIO(r["speech"]["bytes"]), dtype="float32", always_2d=True)
        from scipy.signal import resample_poly
        wav.append((resample_poly(x[:, 0], SR, sr).astype(np.float32), norm(r["text"])))
    babble = sum(np.resize(w / (np.abs(w).max() + 1e-9), SR * 20) for w, _ in wav[n:])  # гул офиса: 8 чужих голосов
    pink = np.cumsum(rng.standard_normal(SR * 20))
    line = clean.highpass(pink.astype(np.float32)) / 40 + .3 * rng.standard_normal(SR * 20) + .5 * np.sin(2 * np.pi * 400 * np.arange(SR * 20) / SR)
    cond = {"без шума": None, "гул офиса 10 дБ": (babble, 10), "гул офиса 5 дБ": (babble, 5), "шум линии 5 дБ": (line, 5), "шум линии 0 дБ": (line, 0)}
    ways = {"сырой": None, "срез гула": ("off", 0)} | {f"{k} {w}": (k, w) for k in ("gtcrn", "dpdfnet", "dpdfnet2") for w in (1, .5)}
    res, spent = {}, {}
    for cn, c in cond.items():
        noisy = [(phone(mix(w, c[0], c[1]) if c else w), t) for w, t in wav[:n]]
        pure = {}
        for k in {w[0] for w in ways.values() if w and w[0] != "off"}:
            t0 = time.time()
            pure[k] = [clean.neural(clean.highpass(x), k) for x, _ in noisy]
            spent[k] = spent.get(k, 0) + time.time() - t0
        for wn, w in ways.items():
            err = tot = 0
            for i, (x, ref) in enumerate(noisy):
                y = x if not w else clean.highpass(x) if w[0] == "off" else w[1] * pure[w[0]][i] + (1 - w[1]) * clean.highpass(x)
                hyp = norm("".join(s["text"] + " " for s in audio._asr(y)))
                err, tot = err + edits(ref, hyp), tot + len(ref)
            res.setdefault(wn, {})[cn] = round(100 * err / tot, 1)
        print(cn, {k: v[cn] for k, v in res.items()}, flush=True)
    sec = sum(len(w) for w, _ in wav[:n]) / SR * len(cond)
    for k, v in res.items():
        v["в среднем"] = round(float(np.mean(list(v.values()))), 1)
        v["скорость, × реального времени"] = round(sec / spent[k.split()[0]]) if k.split()[0] in spent else None
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

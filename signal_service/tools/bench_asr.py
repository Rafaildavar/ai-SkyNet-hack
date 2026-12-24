"""Сравнение распознавателей GigaAM на настоящих телефонных репликах Open STT, чистых и с добавленным шумом 3–10 дБ.

    python -m signal_service.tools.bench_emotion fetch
    python -m signal_service.tools.bench_asr 100 v4_rnnt multilingual_v2_rnnt

Печатает долю ошибок в словах. Расшифровки набора местами неточные, поэтому смотреть надо на разницу моделей, а не на сами числа.
"""
import re
import sys
import time

import numpy as np

from .. import clean, speech
from . import bench_emotion as bench
from .bench_denoise import SR, edits, mix, phone


SKIP = re.compile(r"\d|\b(ноль|один|одн|два|две|три|четыр|пят|шест|сем[ьи]|восем|девят|десят|сорок|сто|двест|тысяч|полтор)\w*")  # числа модели пишут цифрами
norm = lambda s: [w for w in re.sub(r"[^а-яa-z ]", " ", s.lower().replace("ё", "е").replace("-", "")).split() if not re.fullmatch(r"[эмаы]{2,}|м|э", w)]


def data(n):
    rng = np.random.default_rng(2)
    rs = [r for r in bench.rows(["calls/1.parquet"], "audio", "sentence") if 1.5 <= len(r["audio"]["bytes"]) / 32000 <= 9 and not SKIP.search(r["sentence"]) and len(r["sentence"].split()) > 2]
    rs = [rs[i] for i in rng.permutation(len(rs))[:n]]
    xs = [bench.wave(r["audio"]["bytes"]) for r in rs]
    noisy = [phone(mix(x, bench.noise(rng, xs, len(x)), float(rng.uniform(3, 10)))).astype(np.float32) for x in xs]
    return [norm(r["sentence"]) for r in rs], {"как есть": xs, "с шумом": noisy, "с шумом, очищенные": [clean.clean(x, "dpdfnet2")[0].astype(np.float32) for x in noisy]}


def main():
    refs, sets = data(int(sys.argv[1]))
    for model in sys.argv[2:]:
        for name, xs in sets.items():
            t = time.time()
            e = [edits(r, norm(" ".join(w[2] for w in speech.audio._gigaam_words(x, model)))) for r, x in zip(refs, xs)]
            print(f"{model:22s} {name:20s} ошибок в словах {100 * sum(e) / sum(map(len, refs)):.1f}%  {sum(map(len, xs)) / SR / (time.time() - t):.0f}× реального времени", flush=True)


if __name__ == "__main__":
    main()

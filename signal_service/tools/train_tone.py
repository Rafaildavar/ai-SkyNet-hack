"""Вторая голова интонации: маленькая сеть поверх слоёв распознавателя GigaAM v4, который и так загружен.

    python -m signal_service.tools.bench_emotion fetch        проверочные наборы
    python -m signal_service.tools.train_tone fetch           обучающие части Dusha, около 1,4 ГБ
    python -m signal_service.tools.train_tone 900             обучить на 900 фразах каждой эмоции и проверить

Обучается на Dusha в двух видах: телефонный канал и он же с шумом 5–15 дБ. Проверяется на записях, которых голова не видела: тест Dusha,
актёрские диалоги RESD и настоящие звонки Open STT. Сохраняется, только если вместе с GigaAM-Emo она лучше, чем GigaAM-Emo одна, везде.
Веса обучены на Dusha (SberDevices): при распространении нужны указание авторства и те же условия, что у набора.
"""
import json
import sys
import urllib.request

import numpy as np

from .. import config, speech
from . import bench_emotion as bench

audio = speech.audio
OUT = config.REPO / "task04" / "data" / "tone_head.npz"
CACHE = bench.DIR / "tone"
TRAIN = {f"dusha/train-{k}.parquet": f"{bench.HF}/nixiieee/dusha_balanced/resolve/main/data/train-000{k}-of-00011.parquet" for k in ("00", "04", "08")}


def features(name, xs):
    """признаки распознавателя и ответ GigaAM-Emo; считаются один раз"""
    f = CACHE / f"{name.replace(', ', '-').replace(' ', '-')}-{len(xs)}.npz"
    if not f.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        emo = []
        for x in xs:
            p = audio.emotion_embed(x)[1]
            emo.append([p[c] for c in bench.CLASSES])
        np.savez(f, F=np.array([audio.tone_layers(x) for x in xs], np.float16), P=np.array(emo, np.float32))
        print("признаки", name, len(xs), flush=True)
    with np.load(f) as z:
        return z["F"].astype(np.float32), z["P"]


def fit(X, y, mu, sd, seed):
    """взвешенная сумма слоёв + один скрытый слой; лучшая эпоха — по отложенным 10%"""
    import torch
    torch.manual_seed(seed)
    r = np.random.default_rng(seed)
    order = r.permutation(len(y) // 2)
    cut = len(order) // 10
    both = lambda i: np.concatenate([i, i + len(y) // 2])  # чистый и шумный вид одной фразы — в одной части
    val, tr = both(order[:cut]), both(order[cut:])
    Z, Y = torch.tensor((X - mu) / sd), torch.tensor(y)
    w = torch.nn.Parameter(torch.zeros(X.shape[1]))
    net = torch.nn.Sequential(torch.nn.Dropout(.3), torch.nn.Linear(X.shape[2], 128), torch.nn.GELU(), torch.nn.Dropout(.4), torch.nn.Linear(128, 4))
    run = lambda x: net((torch.softmax(w, 0)[None, :, None] * x).sum(1))
    opt = torch.optim.AdamW([w, *net.parameters()], 1e-3, weight_decay=3e-2)
    weight = torch.tensor(len(y) / 4 / np.bincount(y, minlength=4), dtype=torch.float32)
    best, at, keep = 9.0, 0, None
    for ep in range(60):
        net.train()
        for b in torch.tensor(r.permutation(tr)).split(128):
            opt.zero_grad()
            torch.nn.functional.cross_entropy(run(Z[b]), Y[b], weight, label_smoothing=.1).backward()
            opt.step()
        net.eval()
        with torch.no_grad():
            loss = float(torch.nn.functional.cross_entropy(run(Z[val]), Y[val], weight))
        if loss < best:
            best, at, keep = loss, ep, [p.detach().numpy().copy() for p in (w, net[1].weight, net[1].bias, net[4].weight, net[4].bias)]
        elif ep - at > 10:
            break
    return keep


def scores(name, y, p):
    from sklearn.metrics import f1_score, roc_auc_score
    a = p[:, 0] >= .5
    return {"F1": None if name.startswith("calls") else round(f1_score(y, p.argmax(1), average="macro"), 3), "AUC злости": round(roc_auc_score(y == 0, p[:, 0]), 3),
            "злость найдена": round(float(a[y == 0].mean()), 2), "отмечена на спокойных": round(float(a[y == 1].mean()), 2)}


def main():
    if sys.argv[1:2] == ["fetch"]:
        for name, url in TRAIN.items():
            p = bench.DIR / name
            if not p.exists():
                urllib.request.urlretrieve(url, p.with_suffix(".part"))
                p.with_suffix(".part").rename(p)
            print("есть", name, flush=True)
        return
    per = int(sys.argv[1]) if len(sys.argv) > 1 else 900
    train = list(bench.labelled("dusha", per, list(TRAIN)).items())
    y = np.concatenate([v[0] for _, v in train])
    X = np.concatenate([features("обучение " + n, v[1])[0] for n, v in train])
    mu, sd = X.mean(0), X.std(0) + 1e-5
    nets = [fit(X, y, mu, sd, s) for s in range(3)]
    head = {"classes": np.array(bench.CLASSES), "mu": mu, "sd": sd, **{k: np.array([n[i] for n in nets], np.float16) for i, k in enumerate("wabcd")}}
    was = OUT.read_bytes() if OUT.exists() else None
    np.savez(OUT, **head)
    audio.tone_head.cache_clear()
    res, better = {}, True
    for name, (yt, xs) in {**bench.labelled("dusha", 150), **bench.labelled("resd", 150), **bench.calls(120)}.items():
        F, own = features(name, xs)
        q = np.array([[audio.tone_probs(f)[c] for c in bench.CLASSES] for f in F])
        both = np.sqrt(own * q)
        both /= both.sum(1, keepdims=True)
        res[name] = {"GigaAM-Emo": scores(name, yt, own), "голова": scores(name, yt, q), "вместе": scores(name, yt, both)}
        better &= all(res[name]["вместе"][k] >= res[name]["GigaAM-Emo"][k] for k in ("F1", "AUC злости") if res[name]["вместе"][k] is not None)
        for k, v in res[name].items():
            print(f"{name:26s} {k:11s}", "  ".join(f"{a} {b}" for a, b in v.items() if b is not None), flush=True)
    (bench.DIR / "tone.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    if not better:
        OUT.unlink() if was is None else OUT.write_bytes(was)
        sys.exit("вместе не лучше GigaAM-Emo: голова не сохранена")
    print("сохранено", OUT, f"{OUT.stat().st_size / 1e6:.1f} МБ")


if __name__ == "__main__":
    main()

"""Проверка голосового блока на 30 размеченных диалогах (langswap/dialogs-ru-emotional-conversations, OpenRAIL).

    python tools/eval_dialogs.py папка_набора [--out папка]

В папке набора: selection.json (какие фразы подряд образуют диалог) и wavs/. Из фраз собираются
«телефонные» звонки (8 кГц, полоса 300–3400 Гц): стерео — каждый говорящий в своём канале, и моно.
Эталон — разметка набора: кто говорит, текст, эмоция каждой фразы (актёрская игра, не реальный звонок).

Что меряем:
1. Разделение голосов в моно: доля времени речи, где роль определена верно (с перестановкой ролей).
2. Распознавание речи: WER по словам против эталонного текста (стерео).
3. Эмоции по голосу на эталонной нарезке фраз: злость → «восклицание», грусть → «пониженный голос»,
   нейтраль → «ровно». Правило громкости от средней манеры говорящего в диалоге + модель.
"""
import argparse
import os
import difflib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from signal_review import audio, ser, voice  # noqa: E402

PHONE = "aresample=8000,highpass=f=300,lowpass=f=3400,aresample=16000" if os.environ.get("EVAL_PHONE", "1") == "1" else "anull"
EMO = {"angry": 1, "sad": -1, "neutral": 0}
SER7 = {"angry": "anger", "sad": "sadness", "neutral": "neutral", "happy": "happiness", "fear": "fear", "disgust": "disgust"}


def load(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-af", PHONE, "-ar", str(audio.SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def build(dlg: dict, root: Path, out: Path):
    spk = []
    for u in dlg["utts"]:
        if u["speaker"] not in spk:
            spk.append(u["speaker"])
    gap = np.zeros(int(audio.SR * 0.35), np.float32)
    chans, truth, t = [[], []], [], 0.0
    for u in dlg["utts"]:
        p = root / u["wav"]
        if not p.exists():
            continue
        x = load(p)
        # громкость фраз не выравниваем: разница громкости — это и есть сигнал эмоции
        ch = spk.index(u["speaker"])
        for c in (0, 1):
            chans[c] += [x if c == ch else np.zeros_like(x), gap]
        truth.append({"ch": ch, "start": t, "end": t + len(x) / audio.SR, "text": u["text"], "emotion": u["emotion"], "role": "o" if ch == 0 else "c"})
        t += (len(x) + len(gap)) / audio.SR
    st = np.stack([np.concatenate(chans[0]), np.concatenate(chans[1])], axis=1)
    for name, data, ac in (("stereo", st, 2), ("mono", st.mean(axis=1, keepdims=True), 1)):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(audio.SR), "-ac", str(ac), "-i", "pipe:0", str(out / f"{dlg['id']}_{name}.wav")],
                       input=data.astype(np.float32).tobytes(), check=True)
    return st, truth


def wer(ref: str, hyp: str) -> tuple[int, int]:
    n = lambda s: re.findall(r"[а-яёa-z0-9]+", s.lower().replace("ё", "е"))
    r, h = n(ref), n(hyp)
    sm = difflib.SequenceMatcher(None, r, h, autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"), len(r)


def role_acc(turns: list[dict], truth: list[dict]) -> tuple[float, float]:
    ok = tot = 0.0
    for u in truth:
        for t in turns:
            ov = min(u["end"], t["end"]) - max(u["start"], t["start"])
            if ov > 0:
                tot += ov
                ok += ov * (t["role"] == u["role"])
    return ok, tot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--out", default="eval_dialogs_out")
    ap.add_argument("--emotion-only", action="store_true", help="только эмоции, без распознавания речи (быстро)")
    a = ap.parse_args()
    root, out = Path(a.root), Path(a.out)
    out.mkdir(exist_ok=True)
    sel = json.loads((root / "selection.json").read_text("utf-8"))
    th = voice.thresholds()
    errs = words = 0
    mono_ok = mono_tot = 0.0
    conf, conf_ser, exact = Counter(), Counter(), Counter()
    rows = []
    for dlg in sel:
        st, truth = build(dlg, root, out)
        if len(truth) < 6:
            continue
        # 3. эмоции на эталонной нарезке: признаки голоса по фразам, отклонение от манеры говорящего
        dbs = [audio.frame_db(st[:, 0]), audio.frame_db(st[:, 1])]
        masks = [audio.vad(dbs[0], dbs[1]), audio.vad(dbs[1], dbs[0])]
        feats = audio.features(st, truth, masks, dbs)
        dl = voice.deltas(feats)
        for u, d in zip(truth, dl):
            if u["emotion"] in EMO and d.get("dDb") is not None:
                conf[(EMO[u["emotion"]], voice.classify(d, th)["level"])] += 1
            if ser.available():  # нейросеть на той же фразе (канал говорящего, телефонное качество)
                seg = st[int(u["start"] * audio.SR):int(u["end"] * audio.SR), u["ch"]]
                sm = ser.summarize(ser.predict(np.ascontiguousarray(seg)))
                if sm:
                    if u["emotion"] in EMO:
                        conf_ser[(EMO[u["emotion"]], sm["level"] if sm["top"] in ("anger", "sadness", "neutral", "disgust", "fear") else 0)] += 1
                    t7 = SER7.get(u["emotion"])
                    if t7:
                        exact[(t7, sm["top"])] += 1
        if a.emotion_only:
            continue
        # 2. распознавание (стерео) и 1. роли в моно
        ps = audio.process(str(out / f"{dlg['id']}_stereo.wav"))
        e, w = wer(" ".join(u["text"] for u in truth), " ".join(t["text"] for t in ps["turns"]))
        errs, words = errs + e, words + w
        pm = audio.process(str(out / f"{dlg['id']}_mono.wav"))
        ok, tot = role_acc(pm["turns"], truth)
        swapped, _ = role_acc([{**t, "role": "c" if t["role"] == "o" else "o"} for t in pm["turns"]], truth)
        best = max(ok, swapped)  # роли «оператор/клиент» в сыгранном диалоге условны — берём лучшую перестановку
        mono_ok, mono_tot = mono_ok + best, mono_tot + tot
        rows.append({"id": dlg["id"], "utts": len(truth), "wer": round(e / max(1, w), 2), "monoRoles": round(best / max(tot, 1e-9), 2)})
        print(f"{dlg['id']}: фраз {len(truth)}, WER {e / max(1, w):.0%}, роли в моно {best / max(tot, 1e-9):.0%}")

    def f1(level, conf=conf):
        tp = conf[(level, level)]
        fp = sum(v for (t, p), v in conf.items() if p == level and t != level)
        fn = sum(v for (t, p), v in conf.items() if t == level and p != level)
        p = tp / (tp + fp) if tp + fp else 0
        r = tp / (tp + fn) if tp + fn else 0
        return {"precision": round(p, 2), "recall": round(r, 2), "f1": round(2 * p * r / (p + r), 2) if p + r else 0}

    res = {"dialogs": len(rows), "wer": round(errs / max(1, words), 3), "monoRoleAccuracy": round(mono_ok / max(mono_tot, 1e-9), 3),
           "emotion": {"угрожающе громко / восклицание (злость)": f1(1), "пониженный голос (грусть)": f1(-1), "ровно (нейтраль)": f1(0),
                       "confusion": {f"{t}->{p}": v for (t, p), v in sorted(conf.items())}},
           "ser": {"злость": f1(1, conf_ser), "грусть": f1(-1, conf_ser), "нейтраль": f1(0, conf_ser),
                   "exact_accuracy": round(sum(v for (t, p), v in exact.items() if t == p) / max(1, sum(exact.values())), 3),
                   "exact_n": sum(exact.values()), "confusion": {f"{t}->{p}": v for (t, p), v in sorted(exact.items())}} if conf_ser else None,
           "thresholds": {"db_up": th["db_up"], "db_down": th["db_down"]}, "rows": rows}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

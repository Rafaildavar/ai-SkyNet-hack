"""Аудио-субагент: запись звонка → реплики с ролями и таймкодами + признаки голоса.

Шаги:
1. ffmpeg декодирует запись в 16 кГц. Стерео из телефонии обычно пишет оператора и клиента
   в разные каналы: тогда роли разделяются без отдельной модели диаризации.
2. Детектор речи по энергии находит, кто и когда говорит (паузы, перебивания, поддакивания).
3. Распознавание речи (mlx-whisper на Mac или faster-whisper) даёт текст каждого канала.
   Куски, где канал звучит, а модель ничего не распознала, распознаются повторно по смеси каналов.
4. По каждой реплике: громкость, высота и разброс тона, темп (слоги в секунду), пауза перед ответом,
   перебивание. Признаки сравниваются с обычной манерой этого же говорящего в звонке (z-оценки),
   а не с «нормой вообще»: так меньше зависимость от микрофона и голоса.

Модели эмоций на русском (например, обученные на датасете Dusha) в прототипе нет: состояние клиента
считается прозрачными правилами в client.py и калибруется в пилоте по решениям руководителей.
"""
import os
import re
import shutil
import subprocess
import threading
from functools import lru_cache

import numpy as np

SR = 16000
FRAME = 0.02  # 20 мс
HALLUCINATIONS = re.compile(r"продолжение следует|субтитры|спасибо за просмотр|редактор субтитров|подписывайтесь", re.I)
VOWELS = re.compile(r"[аеёиоуыэюяaeiouy]", re.I)


VOICE_FEATURES = ["energy", "f0", "f0Range", "centroid", "tilt", "eStd"]


def level(db: np.ndarray) -> float:
    """Громкость куска речи: средняя мощность в дБ. Среднее самих децибел тянут вниз тихие кадры на границах слов."""
    return float(10 * np.log10((10 ** (db / 10)).mean()))


def voice_stats(x: np.ndarray, sp: np.ndarray, db: np.ndarray, f0: np.ndarray) -> dict | None:
    """Признаки голоса куска речи: громкость, тон, размах тона (пт), разброс громкости, яркость и наклон спектра.
    x — сигнал (канал), sp/db/f0 — маска речи, громкость и тон по кадрам этого же куска."""
    if sp.sum() < 5:
        return None
    n = int(SR * FRAME)
    frames = x[:len(sp) * n].reshape(-1, n)[: len(sp)][sp]
    if len(frames) < 3:
        return None
    spec = np.abs(np.fft.rfft(frames * np.hanning(n), 512)) ** 2
    fq = np.fft.rfftfreq(512, 1 / SR)
    hi, lo = spec[:, fq >= 1000].sum(1), spec[:, fq < 1000].sum(1) + 1e-12
    p = f0[sp] if len(f0) == len(sp) else f0
    p = p[~np.isnan(p)]
    return {"energy": level(db[sp]), "f0": float(np.median(p)) if len(p) > 5 else None,
            "f0Range": float(12 * np.log2(np.percentile(p, 90) / np.percentile(p, 10))) if len(p) > 5 else None,
            "eStd": float(db[sp].std()), "centroid": float((spec @ fq / (spec.sum(1) + 1e-12)).mean()),
            "tilt": float(np.median(10 * np.log10(hi / lo + 1e-12)))}


def available() -> dict:
    """Что доступно для разбора аудио. Порядок: GigaAM-v4 (SberDevices, MIT) → mlx-whisper → faster-whisper.
    ASR_BACKEND=whisper принудительно выбирает whisper."""
    backend = None
    pref = os.environ.get("ASR_BACKEND", "").lower()
    if pref != "whisper":
        try:
            import gigaam  # noqa: F401
            backend = "gigaam-" + os.environ.get("GIGAAM_MODEL", "v4_rnnt")
        except Exception:
            pass
    if not backend:
        try:
            import mlx_whisper  # noqa: F401
            backend = "mlx-whisper"
        except Exception:
            try:
                import faster_whisper  # noqa: F401
                backend = "faster-whisper"
            except Exception:
                pass
    return {"ffmpeg": bool(shutil.which("ffmpeg")), "asr": backend}


# Модели одни на процесс; ThreadingHTTPServer обслуживает запросы в потоках — загрузка и вызовы под одним замком
MODEL_LOCK = threading.RLock()


@lru_cache
def _gigaam(name: str | None = None):
    import gigaam
    import torch
    name = name or os.environ.get("GIGAAM_MODEL", "v4_rnnt")
    dev = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    light = dev == "mps" and name.startswith("multilingual")  # 775 млн параметров: на Mac сама библиотека точность не снижает
    m = gigaam.load_model(name, device="cpu" if light else dev, fp16_encoder=dev != "cpu", download_root=os.environ.get("GIGAAM_CACHE") or None)
    return _half(m).to(dev) if light else m


def _half(m):
    """Энкодер в половинной точности: 1,6 ГБ вместо 3,1, ответы те же (49 из 50 проверочных реплик совпали дословно)."""
    import torch
    full = m.encoder.half().forward

    def forward(x, n, **kw):
        with torch.autocast(x.device.type, dtype=torch.float16):
            y, k = full(x.half(), n, **kw)
        return y.float(), k
    m.encoder.forward = forward
    return m


@lru_cache
def _gigaam_emo():
    import gigaam
    import torch
    dev = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    return gigaam.load_model("emo", device=dev, download_root=os.environ.get("GIGAAM_CACHE") or None)


def emo_available() -> bool:
    if os.environ.get("EMO_BACKEND", "").lower() == "off":
        return False
    try:
        import gigaam  # noqa: F401
        return True
    except Exception:
        return False


def emotion_embed(seg: np.ndarray) -> tuple[np.ndarray, dict]:
    """Эмбеддинг GigaAM-Emo и вероятности её исходной головы (обучена на Dusha)."""
    import torch
    with MODEL_LOCK, torch.no_grad():
        m = _gigaam_emo()
        dev = next(m.parameters()).device
        x = torch.from_numpy(np.clip(seg[: SR * 15], -1, 1).astype(np.float32)).to(dev)[None]
        enc, _ = m.forward(x, torch.tensor([x.shape[-1]], device=dev))
        e = enc.float().mean(-1)
        p = torch.softmax(m.head(e.to(enc.dtype))[0].float(), -1).cpu().tolist()
        return e[0].cpu().numpy(), {m.id2name[i]: v for i, v in enumerate(p)}


@lru_cache
def emotion_head() -> dict | None:
    """Голова, дообученная на телефонном звуке (signal_service/tools/train_emotion.py)."""
    import json
    from .data import DATA
    p = DATA / "emotion_head.json"
    if not p.exists():
        return None
    h = json.loads(p.read_text("utf-8"))
    return {**h, "coef": np.array(h["coef"]), "bias": np.array(h["bias"])}


def pieces(seg: np.ndarray, sec: int = 8) -> list[np.ndarray]:
    """Длинная реплика по частям: злость в конце минутного монолога не должна теряться в среднем и тем более за границей окна модели."""
    n = max(1, round(len(seg) / (SR * sec)))
    return [seg] if len(seg) <= SR * sec * 1.5 else np.array_split(seg, n)


def strongest(ps: list[dict]) -> dict:
    """Вспышка злости хотя бы в одной части — злая реплика; остальное — среднее по частям."""
    top = max(ps, key=lambda p: p["angry"])
    return top if top["angry"] >= .5 else {k: round(sum(p[k] for p in ps) / len(ps), 3) for k in top}


def emotion(seg: np.ndarray) -> dict | None:
    """Вероятности angry / sad / neutral / positive для реплики."""
    if len(seg) < SR * 0.6 or not emo_available():
        return None
    return strongest([emotion_piece(s) for s in pieces(seg)])


def emotion_piece(seg: np.ndarray) -> dict:
    """GigaAM-Emo с головой, дообученной на звонках, если она есть, и вторая голова на слоях распознавателя: вместе они точнее каждой."""
    e, p = emotion_embed(seg)
    h = emotion_head()
    if h:
        z = h["coef"] @ e + h["bias"]
        z = np.exp(z - z.max())
        p = dict(zip(h["classes"], z / z.sum()))
    if tone_head():
        q = tone_probs(tone_layers(seg))
        p = {k: (v * q[k]) ** .5 for k, v in p.items()}
        s = sum(p.values())
        p = {k: v / s for k, v in p.items()}
    return {k: round(float(v), 3) for k, v in p.items()}


@lru_cache
def tone_head() -> dict | None:
    """Голова интонации поверх слоёв распознавателя, обучена на телефонном и шумном звуке (signal_service/tools/train_tone.py)."""
    from .data import DATA
    p = DATA / "tone_head.npz"
    if not p.exists() or os.environ.get("GIGAAM_MODEL", "v4_rnnt") != "v4_rnnt":
        return None
    with np.load(p) as z:
        return {k: z[k].astype(np.float32) if z[k].dtype.kind == "f" else z[k].tolist() for k in z.files}


def tone_layers(seg: np.ndarray) -> np.ndarray:
    """Среднее и разброс по времени для четырёх слоёв распознавателя: голос слышен в средних слоях, слова — в последних."""
    import torch
    with MODEL_LOCK, torch.no_grad():
        m, got = _gigaam(), {}
        layers = [x for s in m.encoder.encoder.encoders for x in s.layers]
        n = len(layers)
        idx = sorted({n // 4, n // 2, 3 * n // 4, n - 1})
        hooks = [layers[i].register_forward_hook(lambda _, a, o, i=i: got.__setitem__(i, o[0] if isinstance(o, tuple) else o)) for i in idx]
        try:
            dev = next(m.parameters()).device
            x = torch.from_numpy(np.clip(seg[: SR * 15], -1, 1).astype(np.float32)).to(dev)[None]
            m.forward(x, torch.tensor([x.shape[-1]], device=dev))
        finally:
            for h in hooks:
                h.remove()
        out = [torch.cat([h.mean(0), h.std(0)]) for h in (got[i].float().reshape(-1, got[i].shape[-1]) for i in idx)]
        width = max(map(len, out))
        return torch.stack([torch.nn.functional.pad(v, (0, width - len(v))) for v in out]).cpu().numpy()


def tone_probs(f: np.ndarray) -> dict:
    from scipy.special import erf
    h, soft = tone_head(), lambda z: np.exp(z - z.max()) / np.exp(z - z.max()).sum()
    x, ps = (f - h["mu"]) / h["sd"], []
    for w, a, b, c, d in zip(h["w"], h["a"], h["b"], h["c"], h["d"]):
        z = a @ (soft(w)[:, None] * x).sum(0) + b
        ps.append(soft(c @ (z * .5 * (1 + erf(z / 2 ** .5))) + d))
    return dict(zip(h["classes"], np.mean(ps, 0).tolist()))


def _gigaam_words(audio: np.ndarray, model: str | None = None) -> list[tuple[float, float, str]]:
    """GigaAM: длинная запись режется встроенным VAD, у каждого слова — таймкоды."""
    import tempfile
    from scipy.io import wavfile
    with tempfile.NamedTemporaryFile(suffix=".wav") as f, MODEL_LOCK:
        m = _gigaam(model)
        wavfile.write(f.name, SR, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
        pick = lambda r: r["e2e"] if isinstance(r, dict) else r  # v4: две головы (e2e/raw), v3 — один результат
        if len(audio) / SR <= 20:
            segs = [pick(m.transcribe(f.name, word_timestamps=True))]
        else:
            segs = pick(m.transcribe_longform(f.name, word_timestamps=True)).segments
    out = []
    for sg in segs:
        ws = getattr(sg, "words", None) or []
        if ws:
            out += [(float(w.start), float(w.end), " " + w.text.strip()) for w in ws]
        elif getattr(sg, "text", "").strip():
            out.append((float(getattr(sg, "start", 0.0)), float(getattr(sg, "end", len(audio) / SR)), " " + sg.text.strip()))
    return out


def decode(path: str) -> np.ndarray:
    """Стерео float32, форма (n, 2). Моно-запись даёт два одинаковых канала."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def frame_db(x: np.ndarray) -> np.ndarray:
    n = int(SR * FRAME)
    k = len(x) // n
    fr = x[:k * n].reshape(k, n)
    return 20 * np.log10(np.sqrt((fr ** 2).mean(axis=1)) + 1e-9)


def vad(db: np.ndarray, other: np.ndarray | None = None) -> np.ndarray:
    """Речь в кадре: выше порога и (в стерео) заметно громче другого канала, чтобы не ловить эхо."""
    thr = max(np.percentile(db, 20) + 12, np.percentile(db, 97) - 32)
    sp = db > thr
    if other is not None:
        sp &= db > other - 6
    return smooth(sp)


def smooth(sp: np.ndarray, gap: float = 0.3, short: float = 0.2) -> np.ndarray:
    sp = sp.copy()
    segs = runs(sp)
    for (a, b), (c, _) in zip(segs, segs[1:]):  # заполняем короткие паузы внутри фразы
        if (c - b) * FRAME < gap:
            sp[b:c] = True
    for a, b in runs(sp):
        if (b - a) * FRAME < short:
            sp[a:b] = False
    return sp


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def pitch(x: np.ndarray, voiced: np.ndarray) -> np.ndarray:
    """Основной тон по автокорреляции в кадрах 40 мс, 70–400 Гц. NaN там, где тона нет."""
    n = int(SR * FRAME)
    win = 2 * n
    lo, hi = SR // 400, SR // 70
    f0 = np.full(len(voiced), np.nan)
    for i in np.where(voiced)[0]:
        seg = x[i * n:i * n + win]
        if len(seg) < win:
            break
        seg = seg - seg.mean()
        spec = np.fft.rfft(seg, 2 * win)
        ac = np.fft.irfft(spec * np.conj(spec))[:win]
        if ac[0] <= 0:
            continue
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] / ac[0] > 0.35:
            f0[i] = SR / lag
    return f0


# ---------- распознавание ----------

def _split_words(words: list[tuple[float, float, str]], gap: float = 1.0) -> list[dict]:
    """Сегмент модели может накрыть две фразы, между которыми говорил собеседник: режем по паузам между словами."""
    out, cur = [], []
    for w in words:
        if cur and w[0] - cur[-1][1] > gap:
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return [{"start": c[0][0], "end": c[-1][1], "text": "".join(x[2] for x in c).strip()} for c in out]


def _asr(audio: np.ndarray, model: str | None = None) -> list[dict]:
    back = available()["asr"]
    res = []
    if back and back.startswith("gigaam"):
        return _split_words(_gigaam_words(audio, model))
    if back == "mlx-whisper":
        import mlx_whisper
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=os.environ.get("ASR_MODEL", "mlx-community/whisper-large-v3-turbo"),
                                   language="ru", condition_on_previous_text=False, word_timestamps=True)
        for s in r["segments"]:
            ws = [(w["start"], w["end"], w["word"]) for w in s.get("words", [])]
            res += _split_words(ws) if ws else [{"start": s["start"], "end": s["end"], "text": s["text"].strip()}]
        return res
    if back == "faster-whisper":
        from faster_whisper import WhisperModel
        m = WhisperModel(os.environ.get("ASR_MODEL", "small"), compute_type="int8")
        segs, _ = m.transcribe(audio, language="ru", vad_filter=True, word_timestamps=True)
        for s in segs:
            ws = [(w.start, w.end, w.word) for w in (s.words or [])]
            res += _split_words(ws) if ws else [{"start": s.start, "end": s.end, "text": s.text.strip()}]
        return res
    raise RuntimeError("Нет модели распознавания речи: установите mlx-whisper (Mac) или faster-whisper")


BACKCHANNEL_EN = re.compile(r"(?i)\b(mm-?hmm|uh-?huh|hmm)\b\.?")


def _clean(segs: list[dict], offset: float = 0.0) -> list[dict]:
    out = []
    for s in segs:
        t = BACKCHANNEL_EN.sub("Угу.", s["text"]).strip()
        if t and not HALLUCINATIONS.search(t):
            out.append({"start": round(s["start"] + offset, 2), "end": round(s["end"] + offset, 2), "text": t})
    return out


def trim(s: dict, m: np.ndarray) -> dict:
    """Whisper растягивает конец сегмента до следующей фразы. Подрезаем по детектору речи канала."""
    a, b = int(s["start"] / FRAME), int(s["end"] / FRAME) + 1
    idx = np.where(m[a:b])[0]
    if len(idx):
        s = {**s, "start": round((a + idx[0]) * FRAME, 2), "end": round((a + idx[-1] + 1) * FRAME, 2)}
    return s


def share(m: np.ndarray, s: dict) -> float:
    a, b = int(s["start"] / FRAME), int(s["end"] / FRAME) + 1
    return float(m[a:b].mean()) if b > a and a < len(m) else 0.0


def transcribe_channels(x: np.ndarray, masks: list[np.ndarray], model: str | None = None) -> list[list[dict]]:
    """Текст каждого канала. Куски, где канал звучит ≥3 с, а модель ничего не распознала,
    повторно распознаются по смеси каналов; из результата берутся только фразы этого канала."""
    mono = x.mean(axis=1)
    res = []
    for ch, m in enumerate(masks):
        other = masks[1 - ch] if len(masks) == 2 else np.zeros_like(m)
        segs = [trim(s, m) for s in _clean(_asr(np.ascontiguousarray(x[:, ch]), model))]
        # Слишком мало слогов на секунду речи — модель пропустила часть фразы: распознаём кусок заново
        segs = [s for s in segs if not ((sp := share(m, s) * (s["end"] - s["start"])) >= 3
                                        and len(VOWELS.findall(s["text"])) / sp < 2)]
        covered = np.zeros(len(m), bool)
        for s in segs:
            covered[int(s["start"] / FRAME):int(s["end"] / FRAME) + 1] = True
        for a, b in runs(smooth(m & ~covered, gap=1.0)):
            if (b - a) * FRAME < 3:
                continue
            pad = int(0.5 / FRAME)
            a0, b0 = max(0, a - pad), min(len(m), b + pad)
            lo, hi = int(a0 * FRAME * SR), int(b0 * FRAME * SR)
            best = []
            for src in (x[lo:hi, ch], mono[lo:hi]):  # сначала свой канал, потом смесь каналов
                got = [trim(s, m) for s in _clean(_asr(np.ascontiguousarray(src), model), offset=a0 * FRAME)
                       if share(m, s) >= share(other, s)]
                if sum(len(VOWELS.findall(s["text"])) for s in got) > sum(len(VOWELS.findall(s["text"])) for s in best):
                    best = got
            segs += best
        res.append(sorted(segs, key=lambda s: s["start"]))
    return res


# ---------- реплики и признаки ----------

def build_turns(chan_segs: list[list[dict]], roles: list[str], masks: list[np.ndarray]) -> tuple[list[dict], dict]:
    """Склейка сегментов в реплики. Короткое «угу/да» поверх речи собеседника — поддакивание, а не реплика."""
    items = []
    for ch, segs in enumerate(chan_segs):
        for s in segs:
            items.append({**s, "ch": ch, "role": roles[ch]})
    items.sort(key=lambda s: s["start"])
    back = {"o": 0, "c": 0}
    turns = []
    for s in items:
        other = masks[1 - s["ch"]] if len(masks) == 2 else None
        words = len(s["text"].split())
        if other is not None and words <= 2:
            a, b = int(s["start"] / FRAME), int(s["end"] / FRAME) + 1
            if other[a:b].size and other[a:b].mean() > 0.6:
                back[s["role"]] += 1
                continue
        if turns and turns[-1]["role"] == s["role"]:
            turns[-1]["text"] += " " + s["text"]
            turns[-1]["end"] = max(turns[-1]["end"], s["end"])
        else:
            turns.append({"role": s["role"], "text": s["text"], "start": s["start"], "end": s["end"], "ch": s["ch"]})
    return turns, back


def z(v, arr):
    arr = [a for a in arr if a is not None and not np.isnan(a)]
    if v is None or np.isnan(v) or len(arr) < 3:
        return 0.0
    sd = float(np.std(arr)) or 1.0
    return float((v - np.median(arr)) / sd)


def features(x: np.ndarray, turns: list[dict], masks: list[np.ndarray], dbs: list[np.ndarray], tone=None) -> list[dict]:
    """tone(роль, звук реплики, мнение GigaAM-Emo) → уточнённые вероятности эмоций; необязательная вторая модель."""
    f0s = [pitch(np.ascontiguousarray(x[:, ch]), masks[ch]) for ch in range(len(masks))]
    out = []
    for i, t in enumerate(turns):
        ch = t["ch"]
        a, b = int(t["start"] / FRAME), max(int(t["start"] / FRAME) + 1, int(t["end"] / FRAME))
        sp = masks[ch][a:b]
        speech = float(sp.sum() * FRAME) or max(0.5, t["end"] - t["start"])
        f0 = f0s[ch][a:b][sp] if sp.any() else np.array([])
        f0 = f0[~np.isnan(f0)]
        # Пауза перед репликой и перебивание — по детектору речи собеседника, а не по таймкодам модели
        latency, interrupt = None, False
        if len(masks) == 2 and masks[1 - ch].any():
            om = masks[1 - ch]
            before = np.where(om[:a])[0]
            if len(before):
                latency = round((a - before[-1] - 1) * FRAME, 2)
                pre, post = om[max(0, a - 25):a], om[a:a + 30]
                interrupt = bool(len(pre) and pre.mean() > 0.7 and len(post) and post.mean() > 0.7)
                if interrupt:
                    latency = 0.0
        n = int(SR * FRAME)
        vs = voice_stats(np.ascontiguousarray(x[a * n:b * n, ch]), sp, dbs[ch][a:b], f0s[ch][a:b]) or {}
        seg = np.ascontiguousarray(x[a * n:b * n, ch])
        emo = emotion(seg) if sp.any() else None
        if tone:
            emo = tone(t["role"], seg, emo)
        out.append({"role": t["role"], "start": t["start"], "end": t["end"], "emo": emo, "centroid": vs.get("centroid"), "tilt": vs.get("tilt"),
                    "eStd": vs.get("eStd"), "f0RangeSt": vs.get("f0Range"),
                    "energy": round(level(dbs[ch][a:b][sp]), 1) if sp.any() else None,
                    "f0": round(float(np.median(f0)), 1) if len(f0) > 5 else None,
                    "f0Range": round(float(np.percentile(f0, 90) - np.percentile(f0, 10)), 1) if len(f0) > 5 else None,
                    "rate": round(len(VOWELS.findall(t["text"])) / speech, 2),
                    "latency": latency, "interrupt": interrupt, "speech": round(speech, 1)})
    for role in ("o", "c"):  # сравнение с манерой этого же говорящего
        mine = [f for f in out if f["role"] == role]
        for k in ("energy", "f0", "rate"):
            vals = [f[k] for f in mine]
            for f in mine:
                f["z_" + k] = round(z(f[k], vals), 2)
    return out


def detect_roles(chan_segs: list[list[dict]], masks: list[np.ndarray]) -> list[str]:
    """Оператор — канал, где звучит представление компании; иначе тот, кто говорит дольше."""
    hint = re.compile(r"skynet|скайнэт|скайнет|меня зовут|компания", re.I)
    score = [sum(bool(hint.search(s["text"])) for s in segs[:4]) for segs in chan_segs]
    if score[0] != score[1]:
        op = int(np.argmax(score))
    else:
        op = int(np.argmax([m.sum() for m in masks]))
    return ["o" if ch == op else "c" for ch in range(2)]


# ---------- моно: разделение двух голосов по тембру ----------

def _mel_fb(n_fft: int, n_mels: int = 24, fmin: float = 80, fmax: float = 3800) -> np.ndarray:
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = imel(np.linspace(mel(fmin), mel(fmax), n_mels + 2))
    bins = np.floor((n_fft + 1) * pts / SR).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1))
    for m in range(1, n_mels + 1):
        a, c, b = bins[m - 1], bins[m], bins[m + 1]
        fb[m - 1, a:c] = (np.arange(a, c) - a) / max(1, c - a)
        fb[m - 1, c:b] = (b - np.arange(c, b)) / max(1, b - c)
    return fb


def voiceprint(seg: np.ndarray) -> np.ndarray:
    """Тембр куска речи: средние лог-мел-энергии (форма спектра без громкости) + их разброс."""
    n, hop = 400, 160
    if len(seg) < n:
        seg = np.pad(seg, (0, n - len(seg)))
    frames = np.lib.stride_tricks.sliding_window_view(seg, n)[::hop] * np.hanning(n)
    spec = np.abs(np.fft.rfft(frames, 512)) ** 2
    mel = np.log(spec @ _mel_fb(512).T + 1e-10)
    mel -= mel.mean(axis=1, keepdims=True)  # убираем громкость, оставляем форму спектра (тембр)
    return np.concatenate([mel.mean(axis=0), mel.std(axis=0)])


def kmeans2(X: np.ndarray, w: np.ndarray, iters: int = 30, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    best, best_in = None, np.inf
    for _ in range(10):
        c = X[rng.choice(len(X), 2, replace=False)]
        for _ in range(iters):
            lab = np.argmin(((X[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
            for k in (0, 1):
                if (lab == k).any():
                    c[k] = np.average(X[lab == k], axis=0, weights=w[lab == k])
        inertia = (w * ((X - c[lab]) ** 2).sum(-1)).sum()
        if inertia < best_in and len(set(lab)) == 2:
            best, best_in = lab.copy(), inertia
    return best if best is not None else np.zeros(len(X), int)


def diarize(mono: np.ndarray, mask: np.ndarray, chunk: float = 1.2) -> list[tuple[float, float, int]]:
    """Делит речь на куски ≤1,2 с, описывает тембр и высоту тона, кластеризует на два голоса.
    Одиночные короткие «перескоки» между соседями сглаживаются."""
    pieces = []
    step = int(chunk / FRAME)
    for a, b in runs(smooth(mask, gap=0.25)):
        for s in range(a, b, step):
            e = min(b, s + step)
            if (e - s) * FRAME >= 0.3:
                pieces.append((s, e))
    if len(pieces) < 4:
        return [(a * FRAME, b * FRAME, 0) for a, b in pieces]
    f0 = pitch(mono, mask)
    vp, pf, w = [], [], []
    for a, b in pieces:
        vp.append(voiceprint(mono[int(a * FRAME * SR):int(b * FRAME * SR)])[:24])
        p = f0[a:b]
        p = p[~np.isnan(p)]
        pf.append(np.log(np.median(p)) if len(p) >= 3 else np.nan)
        w.append(b - a)
    pf = np.array(pf)
    pf = np.where(np.isnan(pf), np.nanmedian(pf) if not np.isnan(pf).all() else 0.0, pf)
    z = lambda X: (X - X.mean(0)) / (X.std(0) + 1e-6)
    # Высота тона — главный признак (на телефонной записи даёт ~98%), тембр (форма спектра) — вторым
    # весом: помогает, когда голоса близки по высоте. Проверено на стерео-записи, сведённой в моно.
    X = np.hstack([z(np.array(vp)) / np.sqrt(24), z(pf[:, None])])
    lab = kmeans2(X, np.array(w, float))
    for i in range(1, len(lab) - 1):  # одиночный кусок между двумя кусками другого голоса
        if lab[i - 1] == lab[i + 1] != lab[i] and (pieces[i][1] - pieces[i][0]) * FRAME < 0.8 and pieces[i + 1][0] - pieces[i][1] < 10:
            lab[i] = lab[i - 1]
    return [(a * FRAME, b * FRAME, int(k)) for (a, b), k in zip(pieces, lab)]


def mono_channels(x: np.ndarray, mask: np.ndarray | None = None, words: list[dict] | None = None) -> tuple[list[list[dict]], list[np.ndarray], list[np.ndarray]]:
    """Моно-запись → два «виртуальных канала» по тембру: сегменты текста и маски речи для каждого голоса."""
    mono = np.ascontiguousarray(x[:, 0])
    db = frame_db(mono)
    m = vad(db) if mask is None else mask
    parts = diarize(mono, m)
    spk = np.full(len(m), -1)
    for a, b, k in parts:
        spk[int(a / FRAME):int(b / FRAME)] = k
    masks = [m & (spk == 0), m & (spk == 1)]
    # Голос назначается целой фразе (сегмент между паузами), большинством по её кускам:
    # так граница реплики не режет фразу пополам. Длинная фраза с явной сменой голоса делится по словам.
    words = _asr_words(mono) if words is None else words
    phrases = _split_words([(w["start"], w["end"], w["text"]) for w in words], gap=0.6)
    def vote(st, en):
        a_, b_ = int(st / FRAME), max(int(st / FRAME) + 1, int(en / FRAME))
        seg = spk[a_:b_]
        seg = seg[seg >= 0]
        if not len(seg):
            near = min(parts, key=lambda p: abs((p[0] + p[1]) / 2 - (st + en) / 2)) if parts else (0, 0, 0)
            return near[2], 1.0
        share = float((seg == 1).mean())
        return (1 if share >= 0.5 else 0), max(share, 1 - share)
    chan = [[], []]
    for ph in phrases:
        ws = [w for w in words if w["start"] >= ph["start"] - 0.01 and w["end"] <= ph["end"] + 0.01] or [{**ph}]
        labs = [vote(w["start"], w["end"])[0] for w in ws]
        # короткий «перескок» (< 0,8 с) внутри фразы — шум разметки, отдаём соседям
        runs_ = []
        for w, k in zip(ws, labs):
            if runs_ and runs_[-1]["k"] == k:
                runs_[-1]["ws"].append(w)
            else:
                runs_.append({"k": k, "ws": [w]})
        for i, r in enumerate(runs_):
            if len(runs_) > 1 and r["ws"][-1]["end"] - r["ws"][0]["start"] < 0.8:
                r["k"] = runs_[i - 1]["k"] if i > 0 else runs_[i + 1]["k"]
        cur = None
        for r in runs_:
            for w in r["ws"]:
                if cur and cur["k"] == r["k"]:
                    cur["end"], cur["text"] = w["end"], cur["text"] + w["text"]
                else:
                    if cur:
                        chan[cur["k"]].append({"start": cur["start"], "end": cur["end"], "text": cur["text"].strip()})
                    cur = {"k": r["k"], "start": w["start"], "end": w["end"], "text": w["text"]}
        if cur:
            chan[cur["k"]].append({"start": cur["start"], "end": cur["end"], "text": cur["text"].strip()})
    return chan, masks, [db, db]


def _asr_words(audio: np.ndarray, model: str | None = None) -> list[dict]:
    """Слова с таймкодами (для моно: каждое слово относим к голосу по времени)."""
    back = available()["asr"]
    out = []
    if back and back.startswith("gigaam"):
        return [{"start": a, "end": b, "text": t} for a, b, t in _gigaam_words(audio, model)]
    if back == "mlx-whisper":
        import mlx_whisper
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=os.environ.get("ASR_MODEL", "mlx-community/whisper-large-v3-turbo"),
                                   language="ru", condition_on_previous_text=False, word_timestamps=True)
        for s in r["segments"]:
            if HALLUCINATIONS.search(s["text"]):
                continue
            out += [{"start": w["start"], "end": w["end"], "text": w["word"]} for w in s.get("words", [])]
    elif back == "faster-whisper":
        from faster_whisper import WhisperModel
        m = WhisperModel(os.environ.get("ASR_MODEL", "small"), compute_type="int8")
        segs, _ = m.transcribe(audio, language="ru", vad_filter=True, word_timestamps=True)
        for s in segs:
            out += [{"start": w.start, "end": w.end, "text": w.word} for w in (s.words or [])]
    else:
        raise RuntimeError("Нет модели распознавания речи: установите mlx-whisper (Mac) или faster-whisper")
    return out


def compensated_db(x: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Громкость речи без шума: из мощности кадра вычитается мощность фона, измеренная в паузах этого же канала.
    Иначе на грязной записи тихая и громкая реплики выглядят одинаково — обе не тише шума."""
    p = 10 ** (frame_db(x) / 10)
    quiet = p[~mask]
    floor = float(np.median(quiet)) if len(quiet) > 25 else 0.0
    return 10 * np.log10(np.maximum(p - floor, p * .05) + 1e-18)


def background(db: np.ndarray, mask: np.ndarray, other: np.ndarray) -> np.ndarray:
    """Кадры, где в канале слышен не собеседник, а чужой разговор рядом: говорит вторая сторона, а здесь речь заметно
    (на 6 дБ и больше) тише обычного уровня этого канала. Тихие собственные реплики не трогаем: в них вторая сторона молчит."""
    own = mask & ~other
    if own.sum() < 50:
        return np.zeros(len(mask), bool)
    k = np.ones(25) / 25  # среднее за 0,5 с
    lvl = 10 * np.log10(np.convolve(10 ** (db / 10), k, "same") + 1e-18)
    return other & (lvl < np.percentile(lvl[own], 60) - 6)


def respeak(chan: list[list[dict]], roles: list[str], mask: np.ndarray, who) -> tuple | None:
    """Моно: роли по смыслу. who(куски) → роли; слова и время остаются прежними, меняется только, кому они принадлежат."""
    said = sorted((s["start"], s["end"], s["text"], roles[k]) for k, segs in enumerate(chan) for s in segs)
    words = []
    for a, b, text, r in said:  # время внутри сегмента делим по длине слов
        ws = text.split()
        n, t = sum(len(w) + 1 for w in ws) or 1, a
        for w in ws:
            words.append((t, t := t + (b - a) * (len(w) + 1) / n, w, r))
    got = who(words)
    if not got:
        return None
    new, other, spk = [[], []], [[], []], np.full(len(mask), -1)
    for p, r in got:
        k, seg = "oc".index(r), {"start": p["start"], "end": p["end"], "text": p["text"]}
        new[k].append(seg)
        other[1 - k if p.get("doubt") else k].append({**seg})
        spk[int(p["start"] / FRAME):int(p["end"] / FRAME) + 1] = k
    return new, [mask & (spk == 0), mask & (spk == 1)], spk, other if any(p.get("doubt") for p, _ in got) else None


def resplit(chan: list[list[dict]], spk: np.ndarray) -> list[list[dict]]:
    """Другой вариант распознавания той же записи: роли берутся по времени из уже решённой разметки."""
    known = np.flatnonzero(spk >= 0)
    out = [[], []]
    for s in sorted((s for segs in chan for s in segs), key=lambda s: s["start"]):
        ws = s["text"].split()
        n, t, cur = sum(len(w) + 1 for w in ws) or 1, s["start"], None
        for w in ws:
            d = (s["end"] - s["start"]) * (len(w) + 1) / n
            k = int(spk[known[np.abs(known - (t + d / 2) / FRAME).argmin()]])
            if cur and cur[0] == k:
                cur[1].update(end=t + d, text=cur[1]["text"] + " " + w)
            else:
                cur = (k, {"start": t, "end": t + d, "text": w})
                out[k].append(cur[1])
            t += d
    return out


def process(path: str, cleaner=None, operator_channel: int | None = None, ensemble=None, who=None, tone=None) -> dict:
    """Полный разбор записи: реплики для пайплайна и признаки голоса для client.py.
    cleaner(канал) → (звук для распознавания, звук для детектора речи, грязный ли канал) — необязательная очистка.
    Признаки голоса считаются по исходному звуку, иначе отклонения громкости показывали бы работу фильтра, а не голос.
    ensemble — разбор плохого звука несколькими распознавателями (signal_service/speech.py): получает слова основной модели и функцию
    hear("clean" | "raw", модель), возвращает [итоговые слова, слова каждого варианта…]; варианты уходят в alts и нужны, чтобы перепроверить выводы.
    tone — второе мнение об интонации реплики (signal_service/tone.py).
    who — для моно: раздаёт куски текста собеседникам по смыслу (signal_service/who.py).
    operator_channel (0/1) — канал оператора, если его знает телефония; иначе роль определяется по словам."""
    x = decode(path)
    if len(x) < SR:
        raise ValueError("запись короче секунды или пустая")
    a, b = x[:SR * 30, 0], x[:SR * 30, 1]
    # пустой канал даёт nan: это не стерео, а моно, записанное в один канал
    corr = float(np.corrcoef(a, b)[0, 1]) if a.std() > 1e-6 and b.std() > 1e-6 else None
    if corr is None and x[:, 0].std() < x[:, 1].std():
        x = x[:, ::-1].copy()
    stereo = corr is not None and corr < 0.95
    notes, alts = [], []
    if stereo:
        got = [cleaner(np.ascontiguousarray(x[:, c])) if cleaner else (x[:, c], x[:, c], False) for c in (0, 1)]
        y, src = np.stack([g[0] for g in got], 1), x.copy()
        ydb = [frame_db(g[1]) for g in got]
        masks = [vad(ydb[0], ydb[1]), vad(ydb[1], ydb[0])]
        for c in (0, 1):
            if got[c][2]:
                bg = background(ydb[c], masks[c], vad(ydb[1 - c]))
                masks[c] = smooth(masks[c] & ~bg)
                keep = np.convolve(masks[c] | ~bg, np.ones(11), "same") > 0  # запас 0,1 с вокруг своей речи
                gate = np.repeat(np.append(keep, keep[-1]), int(SR * FRAME))[:len(y)]
                y[:, c] *= gate
                src[:, c] *= gate
        dbs = [compensated_db(x[:, c], masks[c]) if got[c][2] else frame_db(x[:, c]) for c in (0, 1)]
        chan = transcribe_channels(y, masks)
        if ensemble and (heard := ensemble(chan, lambda kind, model=None: transcribe_channels({"clean": y, "raw": src}[kind], masks, model))):
            chan, *alts = [[_split_words([(a, b, " " + w) for a, b, w in ws]) for ws in h] for h in heard]
        roles = ["o" if c == operator_channel else "c" for c in (0, 1)] if operator_channel in (0, 1) else detect_roles(chan, masks)
    else:  # моно: два голоса разделяются по тембру (форма спектра) и высоте тона
        x = x[:, :1].repeat(2, axis=1)
        y, v, dirty = cleaner(np.ascontiguousarray(x[:, 0])) if cleaner else (x[:, 0], x[:, 0], False)
        both, m0 = np.stack([y, y], 1), vad(frame_db(v))
        words, heard = _asr_words(np.ascontiguousarray(y)), None
        if ensemble:
            as_words = lambda ws: [{"start": a, "end": b, "text": " " + w.strip()} for a, b, w in ws]
            heard = ensemble([words], lambda kind, model=None: [_asr_words(np.ascontiguousarray({"clean": y, "raw": x[:, 0]}[kind]), model)])
            if heard:
                words = as_words(heard[0][0])
                alts = [mono_channels(both, m0, as_words(h[0]))[0] for h in heard[1:]]
        chan, masks, _ = mono_channels(both, m0, words)
        db = compensated_db(x[:, 0], masks[0] | masks[1]) if dirty else frame_db(x[:, 0])
        dbs = [db, db]
        roles = detect_roles(chan, masks)
        if who and (got := respeak(chan, roles, masks[0] | masks[1], who)):
            chan, masks, spk, other = got
            # у всех прослушиваний роли общие, поэтому за спорные роли отвечает отдельный свидетель: та же речь, спорные куски у другого собеседника
            roles, alts = ["o", "c"], [*([other] if other else []), *(resplit(c, spk) for c in alts)]
            notes.append("Запись моно: собеседники определены по голосу и по смыслу фраз.")
        else:
            notes.append("Запись моно: голоса разделены по тембру и высоте тона, границы реплик могут быть неточными.")
    turns, back = build_turns(chan, roles, masks)
    alts = [[{"role": t["role"], "text": t["text"], "start": t["start"], "end": t["end"]} for t in build_turns(c, roles, masks)[0]] for c in alts]
    feats = features(x, turns, masks, dbs, tone)
    dur = len(x) / SR
    talk = {r: round(sum(f["speech"] for f in feats if f["role"] == r), 1) for r in ("o", "c")}
    return {"alts": alts, "turns": [{"role": t["role"], "text": t["text"], "start": round(t["start"], 2), "end": round(t["end"], 2)} for t in turns],
            "audio": {"stereo": stereo, "duration": round(dur, 1), "asr": available()["asr"], "talk": talk,
                      "backchannels": back, "features": feats, "notes": notes}}

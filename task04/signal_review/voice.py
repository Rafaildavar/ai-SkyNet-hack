"""Правила эмоций по голосу: отклонение от средней манеры того же говорящего в этом диалоге.

Для каждой реплики:
- громкость: dB реплики минус средняя громкость говорящего за диалог;
- тон (высота голоса): отклонение медианы F0 в полутонах от медианы говорящего;
- темп: слоги в секунду относительно медианы говорящего.

Клиент: громче своего среднего на порог и выше (обычно с ростом тона) — восклицание, возбуждение,
раздражение; тише на порог и ниже (обычно ниже тон и медленнее) — пониженный голос: грусть,
неуверенность, уступка. Оператор должен звучать ровно: беспристрастно, спокойно, без скачков.

Пороги лежат в data/voice_thresholds.json. Стартовые ±10 дБ заданы руководителем проекта и
подбираются на размеченных записях (tools/calibrate_voice.py) по максимуму F1.
"""
import math
from functools import lru_cache

from .data import DATA, load

# стартовые ±10 дБ; рабочие пороги — из калибровки (data/voice_thresholds.json)
DEFAULTS = {"db_up": 10.0, "db_down": -10.0, "st_up": 3.0, "st_down": -3.0, "rate_up": 0.25, "rate_down": -0.25,
            "op_db_spike": 6.0, "op_db_std": 4.0, "source": "стартовые значения, до калибровки"}


@lru_cache
def thresholds() -> dict:
    if (DATA / "voice_thresholds.json").exists():
        return {**DEFAULTS, **load("voice_thresholds.json")}
    return dict(DEFAULTS)


@lru_cache
def model() -> dict | None:
    """Логистическая регрессия по 6 признакам голоса (tools/calibrate_voice.py, RESD)."""
    return load("voice_model.json") if (DATA / "voice_model.json").exists() else None


FEAT_KEYS = {"energy": "energy", "f0": "f0", "f0Range": "f0RangeSt", "centroid": "centroid", "tilt": "tilt", "eStd": "eStd"}


def predict(vec: list[float]) -> dict:
    m = model()
    z = [(v - mu) / sd for v, mu, sd in zip(vec, m["mu"], m["sd"])]
    logits = [b + sum(w * x for w, x in zip(ws, z)) for ws, b in zip(m["coef"], m["intercept"])]
    mx = max(logits)
    ex = [math.exp(l - mx) for l in logits]
    return {c: e / sum(ex) for c, e in zip(m["classes"], ex)}


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def deltas(features: list[dict]) -> list[dict]:
    """Отклонения каждой реплики от средней манеры того же говорящего (o — оператор, c — клиент)."""
    out = [dict() for _ in features]
    for role in ("o", "c"):
        idx = [i for i, f in enumerate(features) if f.get("role") == role]
        # средняя громкость с весом длительности речи: короткое «да» не перетягивает
        w = [(features[i]["energy"], max(0.3, features[i].get("speech") or 1)) for i in idx if features[i].get("energy") is not None]
        mean_db = sum(e * s for e, s in w) / sum(s for _, s in w) if w else None
        med_f0 = _median([features[i].get("f0") for i in idx])
        med_rate = _median([features[i].get("rate") for i in idx if (features[i].get("speech") or 0) >= 1])
        meds = {k: _median([features[i].get(fk) for i in idx]) for k, fk in FEAT_KEYS.items()}
        for i in idx:
            f = features[i]
            vec = None
            if model() and all(meds[k] is not None for k in FEAT_KEYS) and f.get("centroid") is not None:
                vec = [(12 * math.log2(f[fk] / meds[k]) if k == "f0" else f[fk] - meds[k]) if f.get(fk) is not None else 0.0
                       for k, fk in FEAT_KEYS.items()]
            out[i] = {"speech": f.get("speech"), "emo": f.get("emo"), "p": {c: round(v, 2) for c, v in predict(vec).items()} if vec else None,
                "dDb": round(f["energy"] - mean_db, 1) if f.get("energy") is not None and mean_db is not None else None,
                "dSt": round(12 * math.log2(f["f0"] / med_f0), 1) if f.get("f0") and med_f0 else None,
                "dRate": round(f["rate"] / med_rate - 1, 2) if f.get("rate") and med_rate and (f.get("speech") or 0) >= 1 else None,
            }
    return out


def classify(d: dict, th: dict | None = None) -> dict:
    """Эмоциональная окраска реплики по голосу. Возвращает метку и объяснение в цифрах."""
    th = th or thresholds()
    db, st, rate, p = d.get("dDb"), d.get("dSt"), d.get("dRate"), d.get("p") or {}
    why = []
    emo = d.get("emo") or {}
    # Нейросеть GigaAM-Emo — главный сигнал злости и грусти (точность 0,93 / 0,81 на размеченных диалогах)
    if emo.get("angry", 0) >= 0.5:
        why.append(f"нейросеть: злость {emo['angry']:.0%}")
        if db is not None:
            why.append(f"громкость {db:+.0f} дБ к своей норме")
        return {"label": "раздражение, злость", "level": 1, "angry": True, "why": why}
    if emo.get("sad", 0) >= 0.5:
        why.append(f"нейросеть: грусть {emo['sad']:.0%}")
        return {"label": "пониженный голос: грусть, неуверенность", "level": -1, "why": why}
    if db is None:
        return {"label": "нет данных", "level": 0, "why": why}
    short = (d.get("speech") or 9) < 0.8  # «Алло», «да» — короткие, громкость у них скачет сама по себе
    up_model, down_model = p.get("up", 0) >= 0.7, p.get("down", 0) >= 0.7  # модель — подсказка, решает правило громкости
    if not short and (db >= th["db_up"] or (db >= th["db_up"] * 0.6 and st is not None and st >= th["st_up"]) or (up_model and db > 0)):
        if up_model:
            why.append(f"модель: вероятность восклицания {p['up']:.0%}")
        why.append(f"громче своего среднего на {db:+.0f} дБ")
        if st is not None and st >= th["st_up"]:
            why.append(f"тон выше на {st:+.0f} пт")
        if rate is not None and rate >= th["rate_up"]:
            why.append(f"темп быстрее на {rate * 100:+.0f}%")
        return {"label": "восклицание, возбуждение", "level": 1, "why": why}
    if db <= th["db_down"] or (db <= th["db_down"] * 0.6 and st is not None and st <= th["st_down"]) or (down_model and db < 0):
        if down_model:
            why.append(f"модель: вероятность пониженного голоса {p['down']:.0%}")
        why.append(f"тише своего среднего на {db:+.0f} дБ")
        if st is not None and st <= th["st_down"]:
            why.append(f"тон ниже на {st:+.0f} пт")
        if rate is not None and rate <= th["rate_down"]:
            why.append(f"темп медленнее на {rate * 100:+.0f}%")
        return {"label": "пониженный голос: грусть, неуверенность", "level": -1, "why": why}
    why.append(f"громкость в пределах своей нормы ({db:+.0f} дБ)")
    return {"label": "ровно", "level": 0, "why": why}


def operator_evenness(features: list[dict], dl: list[dict], th: dict | None = None) -> dict:
    """Оператор должен звучать ровно: без скачков громкости и тона, спокойно и беспристрастно."""
    th = th or thresholds()
    ops = [i for i, f in enumerate(features) if f.get("role") == "o"]
    first = ops[0] if ops else None  # приветствие обычно громче — его не считаем скачком
    idx = [i for i in ops if i != first and dl[i].get("dDb") is not None and (features[i].get("speech") or 0) >= 1]
    angry_any = [i for i in ops if ((features[i].get("emo") or {}).get("angry") or 0) >= 0.5]
    if len(idx) < 3:  # мало реплик для разброса громкости, но раздражение нейросеть видит и в короткой реплике
        return {"observed": True, "std": None, "spikes": [], "drops": [], "pitchSpikes": [], "angry": angry_any, "even": False,
                "label": "в голосе раздражение"} if angry_any else {"observed": False}
    dbs = [dl[i]["dDb"] for i in idx]
    mean = sum(dbs) / len(dbs)
    std = math.sqrt(sum((x - mean) ** 2 for x in dbs) / len(dbs))
    spikes = [i for i in idx if dl[i]["dDb"] >= th["op_db_spike"]]
    drops = [i for i in idx if dl[i]["dDb"] <= -th["op_db_spike"]]
    pitch_spikes = [i for i in idx if (dl[i].get("dSt") or 0) >= th["st_up"] + 1]
    angry = angry_any
    even = not spikes and std <= th["op_db_std"] and not angry
    label = ("ровный и спокойный" if even else "в голосе раздражение" if angry else "есть скачки громкости" if spikes else "громкость неровная")
    return {"observed": True, "std": round(std, 1), "spikes": spikes, "drops": drops, "pitchSpikes": pitch_spikes, "angry": angry, "even": even, "label": label}


def dialog_mood(states: list[dict]) -> str:
    """Эмоциональная настроенность диалога со стороны клиента."""
    if not states:
        return "нет данных"
    up = sum(1 for s in states if s.get("voice", {}).get("level") == 1)
    down = sum(1 for s in states if s.get("voice", {}).get("level") == -1)
    neg = sum(1 for s in states if s["state"] in ("раздражён", "возражает"))
    if up + neg >= max(2, len(states) / 3):
        return "напряжённый"
    if down >= max(2, len(states) / 3):
        return "подавленный, неуверенный"
    if sum(1 for s in states if s["state"] == "заинтересован") >= len(states) / 3:
        return "позитивный, заинтересованный"
    return "спокойный"

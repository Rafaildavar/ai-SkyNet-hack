"""Запись → реплики с ролями, текстом и интонацией. Модели локальные: очистка (clean.py), GigaAM, GigaAM-Emo."""
import logging
import sys
import time

import numpy as np

from . import clean, config, ear, fuse, tone, who

sys.path.insert(0, str(config.REPO / "task04"))
from signal_review import audio, voice  # noqa: E402


log = logging.getLogger("signal")


class BadAudio(ValueError):
    """Запись нельзя разобрать, повторять бесполезно."""


MIN_WORDS = 20  # меньше — это сброс, автоответчик или обрывок: оценивать работу менеджера не по чему


def need_talk(turns: list[dict]) -> None:
    words = {w: sum(len(t["text"].split()) for t in turns if t["role"] == w) for w in "oc"}
    if not words["o"] or not words["c"]:
        raise BadAudio(f"разговора нет: слышен только {'менеджер' if words['o'] else 'клиент'}")
    if sum(words.values()) < MIN_WORDS:
        raise BadAudio(f"разговора нет: всего {sum(words.values())} слов, оценка начинается с {MIN_WORDS}")


CLEAR_SNR = 25  # дБ. На учебных записях чистый звук даёт 32 и выше, гул колл-центра — 15–21, гудящая линия — 3–9


def sound(au: dict) -> list[str]:
    """Почему расшифровке нельзя верить на слово. Пусто — запись чёткая."""
    return (["шумная запись"] if au["snr_db"] and min(au["snr_db"]) < CLEAR_SNR else []) + (["голоса смешаны в одной дорожке"] if not au["stereo"] else [])


def ensemble(chan: list, again, clean_: list, raw: list) -> list | None:
    """Плохой звук слушают четыре раза: две модели, каждая на очищенном и на исходном звуке. Слова выбираются голосованием.
    → [итог, вариант каждой модели…], каждый — слова по каналам."""
    as_words = lambda segs: fuse.words(segs) if len(segs) and not isinstance(segs[0], tuple) else list(segs)
    main, first_raw = [as_words(c) for c in chan], [as_words(c) for c in again()]
    n = len(main)
    try:
        got = ear.listen([*clean_, *raw]) if ear.engine() else None
    except Exception as e:  # без второй модели разбор продолжается первой
        log.warning("второй распознаватель: %s", type(e).__name__)
        got = None
    if not got:
        return [main, first_raw]
    second, second_raw = got[:n], got[n:]
    fused = [fuse.combine(main[i], first_raw[i], second[i], second_raw[i]) for i in range(n)]
    trusted = all(fuse.agreement(main[i], second[i]) >= fuse.TRUST for i in range(n))
    return [fused, main, first_raw, *([second] if trusted else [])]


def run(path: str, settings: dict, operator_channel: int | None = None) -> tuple[list[dict], dict, dict]:
    """→ (реплики, сведения о записи, время этапов)."""
    spent = {"clean": 0.0}
    info = {"snr_db": [], "denoise": "off", "ears": 1}
    kind = settings["denoise"]

    def cleaner(x: np.ndarray) -> tuple:
        snr = clean.snr_db(x)
        info["snr_db"].append(round(snr, 1))
        k = ("dpdfnet2" if snr < settings["denoise_snr"] else "off") if kind == "auto" else kind
        if k != "off" and not clean.available(k):
            raise FileNotFoundError(f"нет модели очистки {k}: python -m signal_service.tools.fetch_models")
        if k != "off":
            info["denoise"] = f"{k}, доля {settings['denoise_wet']}"
        t = time.time()
        y = clean.clean(x, k, settings["denoise_wet"])
        spent["clean"] += time.time() - t
        return *y, k != "off"

    def strong(chan, *a):
        bad = sound({"snr_db": info["snr_db"], "stereo": len(chan) == 2})
        if settings["ears"] == "one" or settings["ears"] == "auto" and not bad:
            return None
        info["ears"] = 4 if ear.engine() else 2
        return ensemble(chan, *a)

    def by_meaning(words):
        parts = who.cut(words)
        roles = who.assign(parts, settings["provider"])
        info["roles"] = "голос и смысл" if roles else "голос"
        return list(zip(parts, roles)) if roles else None

    second = tone.Second(settings["tone"]) if settings.get("tone") else None
    t0 = time.time()
    try:
        r = audio.process(path, cleaner, operator_channel, strong, by_meaning, second)
    except ValueError as e:
        raise BadAudio(str(e)) from e
    except Exception as e:
        if type(e).__name__ == "CalledProcessError":
            raise BadAudio("файл не читается как аудио") from e
        raise
    for t in [*r["turns"], *(t for alt in r["alts"] for t in alt)]:
        t["text"] = fuse.repair(t["text"])
    if second:
        info["tone"] = f"GigaAM-Emo и {second.name}" if second.asked and not second.down else "GigaAM-Emo"
        if second.down:
            log.warning("вторая модель интонации: %s", second.down)
    if not r["turns"]:
        raise BadAudio("в записи не найдена речь")
    feats = r["audio"]["features"]
    turns = []
    for t, f, d in zip(r["turns"], feats, voice.deltas(feats)):
        emo = f.get("emo") or None
        turns.append({**t, "d_db": d.get("dDb"), "d_tone": d.get("dSt"), "d_rate": d.get("dRate"),
                      "emotion": max(emo, key=emo.get) if emo else None, "emotion_p": emo, "label": voice.classify(d)["label"],
                      "interrupt": f["interrupt"], "latency": f["latency"], "features": f})
    talk, dur = r["audio"]["talk"], r["audio"]["duration"]
    au = {**{k: v for k, v in r["audio"].items() if k != "features"}, **info, "alts": [[{"role": t["role"], "text": t["text"]} for t in alt] for alt in r["alts"]], "mean_db": {
        who: round(float(np.average([f["energy"] for f in fs], weights=[max(.3, f["speech"]) for f in fs])), 1) if fs else None
        for who, fs in ((w, [f for f in feats if f["role"] == w and f["energy"] is not None]) for w in "oc")},
        "silence": round(max(0.0, dur - talk["o"] - talk["c"]), 1), "interrupts": {w: sum(f["interrupt"] for f in feats if f["role"] == w) for w in "oc"}}
    spent = {"clean": round(spent["clean"], 2), "speech": round(time.time() - t0 - spent["clean"], 2)}
    return turns, au, spent

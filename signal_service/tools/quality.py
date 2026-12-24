"""Качество всего пути «звук → вердикт» на учебных диалогах с эталонной разметкой (task04/data/gold.json).

    python -m signal_service.tools.quality audio [чисто|гул|линия|моно ...] [local]   звук → вердикты C3–C5 против эталона; local — с LLM-арбитром
    python -m signal_service.tools.quality audio новые чисто гул local          то же на отложенных диалогах, по которым правила не настраивались
    python -m signal_service.tools.quality llm <провайдер>                    оценка шагов: метки, порча диалога, повторяемость

Голоса синтезированы (macOS), поэтому это верхняя граница: на живой речи хуже.
"""
import json
import re
import sys
import tempfile
import time
from pathlib import Path

from .. import config, db, evaluate, speech
from . import mock_crm as m
from .bench_denoise import edits, norm

from signal_review import data, meta  # noqa: E402  (путь добавляет speech)
from signal_review.evaluate import verdicts  # noqa: E402

DIRT = {"чисто": ("stereo", None), "гул": ("stereo", ("гул", 10)), "линия": ("stereo", ("линия", 5)), "моно": ("mono", ("линия", 15))}
CRIT = ("C3", "C4", "C5")


def dialogs() -> dict:
    d = json.loads((config.REPO / "task04/data/dialogs.json").read_text("utf-8"))
    return {x["id"]: x for x in (d if isinstance(d, list) else d["dialogs"])}


def audio(conds) -> None:
    texts, gold = dialogs(), data.load("gold.json")["labels"]
    if "новые" in conds:
        held = data.load("heldout.json")["dialogs"]
        texts = {d["id"]: {"turns": [{"role": r, "text": x} for r, x in d["turns"]]} for d in held}
        gold = {d["id"]: {c: v for c, v in d["labels"].items() if c in CRIT} for d in held if set(d["labels"]) & set(CRIT)}
        conds = [c for c in conds if c != "новые"]
    m.DIR.mkdir(parents=True, exist_ok=True)
    provider = next((c for c in conds if c not in DIRT), "rules")
    conds, total = [c for c in conds if c in DIRT], {}
    for cond in conds or DIRT:
        mode, dirt = DIRT[cond]
        t = total[cond] = {"слов": 0, "ошибок": 0, "сумм": 0, "сумм найдено": 0, "вердиктов": 0, "верно": 0, "верно по тексту": 0, "не оценено": 0, "ложных нарушений": 0, "секунд": 0.0, "обработка": 0.0, "промахи": []}
        for did, g in gold.items():
            ref = texts[did]["turns"]
            p = m.DIR / f"q-{did}-{cond}.wav"
            if not p.exists():
                m.render(did, mode, dirt, p, ref)
            t0 = time.time()
            turns, au, _ = speech.run(str(p), {**config.DEFAULTS, "provider": provider}, 0 if mode == "stereo" else None)
            t["обработка"] += time.time() - t0
            t["секунд"] += au["duration"]
            for w in "oc":
                a, b = (sum((norm(x["text"]) for x in xs if x["role"] == w), []) for xs in (ref, turns))
                t["слов"] += len(a)
                t["ошибок"] += edits(a, b)
            money = lambda xs: re.findall(r"\b\d{3,4}\b", re.sub(r"(?<=\d)[  ](?=\d{3}\b)", "", " ".join(x["text"] for x in xs if x["role"] == "o")))
            want, have = money(ref), money(turns)
            t["сумм"] += len(want)
            for x in want:
                if x in have:
                    have.remove(x)
                    t["сумм найдено"] += 1
            va = verdicts(evaluate.run([{**x, "id": f"T{i}"} for i, x in enumerate(turns, 1)], au, "default", provider)["analysis"])
            vt = verdicts(meta.analyze({"id": did, "turns": data.prepare_turns([{"role": x["role"], "text": x["text"]} for x in ref])}, "local"))
            for c in CRIT:
                if c in g:
                    t["вердиктов"] += 1
                    t["верно"] += va.get(c) == g[c]
                    t["верно по тексту"] += vt.get(c) == g[c]
                    t["не оценено"] += c not in va
                    t["ложных нарушений"] += g[c] == "ok" and va.get(c) in ("miss", "partial")
                    if va.get(c) != g[c]:
                        t["промахи"].append(f"{did} {c}: эталон {g[c]}, вышло {va.get(c)}")
        print(cond, provider, f"слова и роли: ошибок {100 * t['ошибок'] / t['слов']:.1f}%; суммы {t['сумм найдено']}/{t['сумм']}; вердикты C3–C5 {t['верно']}/{t['вердиктов']} "
              f"(по точному тексту {t['верно по тексту']}/{t['вердиктов']}), не оценено {t['не оценено']}, ложных нарушений {t['ложных нарушений']}; {t['секунд'] / t['обработка']:.1f}× реального времени", t["промахи"], flush=True)


def as_call(turns) -> tuple[list[dict], dict]:
    out, pos = [], 0.0
    for i, (r, x) in enumerate(turns, 1):
        n = max(1.0, len(x) / 14)
        f = {"role": r, "start": pos, "end": pos + n, "speech": n, "energy": -30.0, "f0": 200.0, "f0Range": 40.0, "rate": 5.0, "latency": .5, "interrupt": False, "emo": None}
        out.append({"id": f"T{i}", "role": r, "text": x, "start": pos, "end": pos + n, "d_db": 0.0, "d_tone": 0.0, "d_rate": 0.0, "label": "ровно", "interrupt": False, "features": f})
        pos += n + .5
    return out, {"stereo": True, "duration": pos, "talk": {w: sum(t["end"] - t["start"] for t in out if t["role"] == w) for w in "oc"}, "silence": 1.0, "snr_db": [40.0, 40.0]}


# порча хорошего диалога H01: какие реплики заменить, чтобы шаг точно не был выполнен
BREAK = {"S1": {0: "Да, слушаю."}, "S4": {4: "Адрес доступен, подключить можем."}, "S5": {6: "У нас есть разные тарифы, посмотрите на сайте."},
         "S8": {8: "Мастер придёт, когда освободится.", 9: "Ладно.", 10: "Итак: тариф «Хочу СкайНэт 100», по акции 325 рублей, потом 750 рублей, адрес Ветеранов, 40, квартира 12. Спасибо!"},
         "S9": {10: "Всё, до свидания."}}


def llm(provider: str) -> None:
    held = {d["id"]: d["turns"] for d in data.load("heldout.json")["dialogs"]}
    labels = json.loads((Path(__file__).parent / "heldout_steps.json").read_text("utf-8"))["labels"]
    num = {"d": 1.0, "p": .5, "m": 0.0, "n": None}
    word = {"done": 1.0, "partial": .5, "missing": 0.0}

    def ev(turns):
        e = evaluate.run(*as_call(turns), "default", provider)
        return e, [{"правила": word.get(s["rule"]["status"]), "модель": word.get((s["llm"] or {}).get("status")), "итог": s["value"]} for s in e["steps"]]
    who = ["правила"] if provider == "rules" else ["правила", "модель", "итог"]
    hit = {w: {"совпало": 0, "грубо": 0, "зря засчитано": 0, "зря снято": 0} for w in who}
    base, n, dev, t0 = {}, 0, [], time.time()
    for did, turns in held.items():
        e, got = base[did] = ev(turns)
        ref = [num[x[0]] for x in labels[did]]
        ref = 100 * sum(x for x in ref if x is not None) / sum(x is not None for x in ref)
        dev.append(e["score"] - ref)
        for i, (lab, g) in enumerate(zip(labels[did], got, strict=True), 1):
            n += 1
            for w in who:
                v, ok = g[w], [num[x] for x in lab]
                hit[w]["совпало"] += v in ok
                if v not in ok:
                    near = [x for x in ok if x is not None]
                    hit[w]["грубо"] += v is not None and bool(near) and min(abs(v - x) for x in near) == 1
                    hit[w]["зря засчитано"] += v is not None and (not near or v > max(near))
                    hit[w]["зря снято"] += v is not None and bool(near) and v < min(near)
        print(did, "балл", e["score"], "по разметке", round(ref), "| спорные", e["disputed"], "| шаги (метка: правила/модель)",
              " ".join(f"S{i}{lab}:{g['правила']}/{g['модель']}" for i, (lab, g) in enumerate(zip(labels[did], got), 1)), flush=True)
    print(f"шагов {n}:", hit, "| отклонение балла: среднее", round(sum(dev) / len(dev), 1), "по модулю", round(sum(map(abs, dev)) / len(dev), 1),
          "| секунд на звонок", round((time.time() - t0) / len(held), 1), flush=True)
    e0, st0 = base["H01"]
    for s, repl in BREAK.items():
        e, st = ev([[r, repl.get(i, x)] for i, (r, x) in enumerate(held["H01"])])
        k = int(s[1]) - 1
        print(f"испорчен {s}: {st0[k]} → {st[k]}, балл {e0['score']}→{e['score']}", flush=True)
    print("повтор того же текста:", {k: (base[k][0]["score"], ev(held[k])[0]["score"]) for k in ("H02", "H05", "H09")}, flush=True)


if __name__ == "__main__":
    config.STATE = Path(tempfile.mkdtemp())  # рабочая база не участвует
    db.init()
    audio(sys.argv[2:]) if sys.argv[1] == "audio" else llm(sys.argv[2])

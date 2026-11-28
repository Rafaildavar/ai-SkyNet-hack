"""Качество текстовых классификаторов: темы обращения и тональность реплик клиента.

python -m evals text            — оба режима (scikit-learn и стандартная библиотека), отчёт в results/text.md
python -m evals text --no-write — только вывод в консоль

Наборы: evals/text_heldout.json (темы и тональность, не пересекаются с обучением)
и прежний набор тем из evals/cases.json. Дополнительно — 5-кратная кросс-валидация на обучающих файлах.
"""
import argparse
import json
import random
import sys
import time
from pathlib import Path
from unittest.mock import patch

from task04.signal_review import data, nlp, sentiment
from task04.signal_review.textclf import TextClassifier

from .metrics import classification

ROOT = Path(__file__).resolve().parent
HELDOUT = ROOT / "text_heldout.json"
BLOCK_SKLEARN = {name: None for name in ("sklearn", "sklearn.feature_extraction.text", "sklearn.linear_model", "sklearn.pipeline")}


def build(examples, C, backend):
    if backend == "stdlib":
        with patch.dict(sys.modules, BLOCK_SKLEARN):
            return TextClassifier(examples, C=C)
    return TextClassifier(examples, C=C)


def score(model, cases, labels, post=None):
    pairs, wrong = [], []
    t0 = time.perf_counter()
    for c in cases:
        label, conf, _ = model.predict(c["text"])
        if post:
            label = post(label, conf, c["text"])
        pairs.append((c["expected"], label))
        if label != c["expected"]:
            wrong.append({"id": c["id"], "text": c["text"], "expected": c["expected"], "predicted": label, "confidence": round(conf, 2)})
    ms = (time.perf_counter() - t0) * 1000 / max(1, len(cases))
    return classification(pairs, labels) | {"errors": wrong, "ms_per_text": round(ms, 2)}


def cross_val(examples, labels, C, backend, folds=5, seed=13):
    rnd = random.Random(seed)
    by = {}
    for e in examples:
        by.setdefault(e[0], []).append(e)
    split = [[] for _ in range(folds)]
    for items in by.values():
        items = items[:]
        rnd.shuffle(items)
        for i, e in enumerate(items):
            split[i % folds].append(e)
    pairs = []
    for k in range(folds):
        train = [e for j, part in enumerate(split) if j != k for e in part]
        m = build(train, C, backend)
        pairs += [(e[0], m.predict(e[1])[0]) for e in split[k]]
    return classification(pairs, labels)


def sentiment_post(label, conf, text):
    if conf < sentiment.MIN_CONFIDENCE:
        return "нейтрально"
    if len(text.split()) <= sentiment.SHORT_NEUTRAL and conf < 0.6:
        return "нейтрально"
    return label


def check_disjoint(train, cases, name):
    seen = {nlp.norm(e[1]).strip() for e in train}
    clash = [c["id"] for c in cases if nlp.norm(c["text"]).strip() in seen]
    if clash:
        raise ValueError(f"{name}: отложенные примеры совпадают с обучающими: {clash}")


def run(backends):
    held = json.loads(HELDOUT.read_text("utf-8"))
    topic_train = data.load("topics_train.json")["examples"]
    sent_doc = data.load("sentiment_train.json")
    topic_labels = data.topics_week()["topics"]
    old_cases = json.loads((ROOT / "cases.json").read_text("utf-8"))["topics"]
    check_disjoint(topic_train, held["topics"] + old_cases, "темы")
    check_disjoint(sent_doc["examples"], held["sentiment"], "тональность")
    report = {"sizes": {"topics_train": len(topic_train), "topics_heldout": len(held["topics"]), "topics_cases": len(old_cases),
                        "sentiment_train": len(sent_doc["examples"]), "sentiment_heldout": len(held["sentiment"])},
              "backends": {}}
    for b in backends:
        tm, sm = build(topic_train, 10.0, b), build(sent_doc["examples"], 5.0, b)
        report["backends"][b] = {
            "model": tm.name,
            "topics_heldout": score(tm, held["topics"], topic_labels),
            "topics_cases": score(tm, old_cases, topic_labels),
            "topics_cv": cross_val(topic_train, topic_labels, 10.0, b),
            "sentiment_heldout": score(sm, held["sentiment"], sent_doc["labels"], sentiment_post),
            "sentiment_cv": cross_val(sent_doc["examples"], sent_doc["labels"], 5.0, b),
        }
    return report


def acc(r):
    a = r["accuracy"]
    return f"{a['right']}/{a['total']}"


def markdown(report):
    s = report["sizes"]
    lines = ["# Темы и тональность по тексту · учебные данные", "",
             f"Обучение: {s['topics_train']} фраз по темам, {s['sentiment_train']} реплик с тональностью. "
             f"Отложенные наборы: {s['topics_heldout']} обращений по темам, {s['sentiment_heldout']} реплик с тональностью "
             f"(evals/text_heldout.json), плюс прежние {s['topics_cases']} обращений из evals/cases.json.", "",
             "| Режим | Модель | Темы, отложенные | Macro-F1 | Темы, cases.json | Macro-F1 | Темы, CV-5 Macro-F1 | Тональность, отложенные | Macro-F1 | Тональность, CV-5 Macro-F1 | мс на текст |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for b, r in report["backends"].items():
        lines.append(f"| {b} | {r['model']} | {acc(r['topics_heldout'])} | {r['topics_heldout']['macro_f1']:.3f} | "
                     f"{acc(r['topics_cases'])} | {r['topics_cases']['macro_f1']:.3f} | {r['topics_cv']['macro_f1']:.3f} | "
                     f"{acc(r['sentiment_heldout'])} | {r['sentiment_heldout']['macro_f1']:.3f} | {r['sentiment_cv']['macro_f1']:.3f} | "
                     f"{r['topics_heldout']['ms_per_text']} |")
    lines += ["", "До этой версии на тех же 14 обращениях из cases.json: TF-IDF + LogReg — 12/14 (Macro-F1 0.848), "
              "ключевые слова без scikit-learn — 8/14 (0.559). На новом отложенном наборе прежняя модель "
              "(TF-IDF + LogReg на 45 фразах) верно определяет 27/42 обращений. Тональности по тексту не было.", ""]
    for b, r in report["backends"].items():
        lines += [f"## Ошибки · {b}", ""]
        for name, key in (("Темы, отложенные", "topics_heldout"), ("Темы, cases.json", "topics_cases"), ("Тональность", "sentiment_heldout")):
            errs = r[key]["errors"]
            lines.append(f"**{name}:** " + ("нет" if not errs else ""))
            lines += [f"- `{e['id']}` «{e['text']}» — эталон «{e['expected']}», ответ «{e['predicted']}» ({e['confidence']})" for e in errs]
            lines.append("")
    lines += ["Ограничение: обучающие и отложенные фразы написаны командой, это проверка прототипа, а не оценка на звонках SkyNet. "
              "Для пилота нужна разметка реальных расшифровок.", ""]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-write", action="store_true")
    p.add_argument("--backend", choices=("sklearn", "stdlib", "both"), default="both")
    a = p.parse_args(argv)
    backends = ["sklearn", "stdlib"] if a.backend == "both" else [a.backend]
    report = run(backends)
    md = markdown(report)
    print(md)
    if not a.no_write:
        (ROOT / "results" / "text.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", "utf-8")
        (ROOT / "results" / "text.md").write_text(md, "utf-8")
    return 0

"""Общий текстовый классификатор для тем обращения и тональности реплик.

С scikit-learn: TF-IDF по символьным n-граммам (устойчив к русским окончаниям и ошибкам распознавания речи)
плюс TF-IDF по словам и парам слов, логистическая регрессия с балансом классов.
Без scikit-learn: мультиномиальный наивный Байес на тех же признаках, только стандартная библиотека.
Перед признаками отрицание склеивается со следующим словом («не работает» → «не_работает»),
поэтому «не плохо» и «плохо» различаются и словами, и n-граммами.
"""
import math
import re
from collections import Counter, defaultdict

from . import nlp

TOKEN = re.compile(r"[а-яa-z]+(?:_[а-яa-z]+)?|\d+")
NEGATION = re.compile(r"\b(не|ни|нет|без)\s+(?=[а-яa-z])")


def prepare(text: str) -> str:
    x = nlp.norm(text)
    x = re.sub(r"wi-?fi|вай[ -]?фай", "вайфай", x)
    x = re.sub(r"\d+", " 0 ", x)
    x = re.sub(r"[^а-яa-z0-9 ]+", " ", x)
    x = NEGATION.sub(lambda m: m.group(1) + "_", x)
    return re.sub(r"\s+", " ", x).strip()


def features(text: str) -> Counter:
    """Признаки для запасного режима: слова, пары слов, символьные 3–5-граммы внутри слов."""
    words = TOKEN.findall(text)
    out = Counter(f"w:{w}" for w in words)
    out.update(f"b:{a} {b}" for a, b in zip(words, words[1:]))
    for w in words:
        padded = f" {w} "
        for n in (3, 4, 5):
            out.update(f"c:{padded[i:i + n]}" for i in range(max(1, len(padded) - n + 1)))
    return out


class NaiveBayes:
    def __init__(self, texts: list[str], labels: list[str], alpha: float = 0.3):
        self.classes = sorted(set(labels))
        self.alpha = alpha
        self.counts = defaultdict(Counter)
        prior = Counter(labels)
        for text, label in zip(texts, labels):
            self.counts[label].update(features(text))
        self.vocab = set().union(*self.counts.values())
        self.total = {c: sum(self.counts[c].values()) for c in self.classes}
        self.log_prior = {c: math.log(prior[c] / len(labels)) for c in self.classes}

    def proba(self, text: str) -> dict[str, float]:
        f = features(text)
        v = len(self.vocab)
        scores = {}
        for c in self.classes:
            denom = math.log(self.total[c] + self.alpha * v)
            scores[c] = self.log_prior[c] + sum(n * (math.log(self.counts[c][k] + self.alpha) - denom)
                                               for k, n in f.items() if k in self.vocab)
        # Байес переуверен на длинных текстах: делим логарифмы на корень из числа признаков.
        t = max(1.0, math.sqrt(sum(f.values())))
        top = max(scores.values())
        exp = {c: math.exp((s - top) / t) for c, s in scores.items()}
        z = sum(exp.values())
        return {c: e / z for c, e in exp.items()}


class TextClassifier:
    """fit на парах (метка, текст); predict → метка, уверенность и распределение по классам."""

    def __init__(self, examples: list[list[str]], C: float = 10.0):
        labels = [e[0] for e in examples]
        texts = [prepare(e[1]) for e in examples]
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.linear_model import LogisticRegression
            from sklearn.pipeline import make_pipeline, make_union
        except ImportError:
            self.kind, self.model = "stdlib", NaiveBayes(texts, labels)
            self.name = "наивный Байес (без scikit-learn)"
            return
        vec = make_union(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=1),
            TfidfVectorizer(analyzer="word", ngram_range=(1, 2), token_pattern=TOKEN.pattern, sublinear_tf=True),
        )
        self.model = make_pipeline(vec, LogisticRegression(C=C, max_iter=5000, class_weight="balanced"))
        self.model.fit(texts, labels)
        self.kind, self.name = "sklearn", "TF-IDF (символы + слова) + LogReg"

    def proba(self, text: str) -> dict[str, float]:
        x = prepare(text)
        if self.kind == "stdlib":
            return self.model.proba(x)
        p = self.model.predict_proba([x])[0]
        return {str(c): float(v) for c, v in zip(self.model.classes_, p)}

    def predict(self, text: str) -> tuple[str, float, dict[str, float]]:
        probs = self.proba(text)
        label = max(probs, key=probs.get)
        return label, probs[label], probs

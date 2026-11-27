"""ML-субагент: тема обращения по первым репликам клиента.

TF-IDF по символьным n-граммам (устойчив к русским окончаниям без лемматизатора) +
логистическая регрессия. Без scikit-learn работает запасной вариант: ближайший пример по общим основам слов.
"""
from functools import lru_cache

from . import nlp
from .data import load

FIRST_CLIENT_TURNS = 2


def opener(turns: list[dict]) -> str:
    return " ".join([t["text"] for t in turns if t["role"] == "c"][:FIRST_CLIENT_TURNS])


@lru_cache
def _model():
    ex = load("topics_train.json")["examples"]
    labels, texts = [e[0] for e in ex], [nlp.norm(e[1]) for e in ex]
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
    except ImportError:
        return ("fallback", list(zip(labels, [nlp.stems(t) for t in texts])))
    clf = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True),
                        LogisticRegression(max_iter=2000, C=5))
    clf.fit(texts, labels)
    return ("sklearn", clf)


def predict(turns: list[dict]) -> dict:
    kind, m = _model()
    text = nlp.norm(opener(turns))
    if kind == "sklearn":
        probs = m.predict_proba([text])[0]
        best = probs.argmax()
        return {"topic": str(m.classes_[best]), "confidence": round(float(probs[best]), 2), "model": "TF-IDF + LogReg"}
    s = nlp.stems(text)
    label, score = max(((lab, len(s & st)) for lab, st in m), key=lambda x: x[1])
    return {"topic": label if score else "Другое", "confidence": None, "model": "ключевые слова (без scikit-learn)"}

"""ML-субагент: тема обращения по первым репликам клиента.

Классификатор — textclf.TextClassifier: TF-IDF по символам и словам + логистическая регрессия,
без scikit-learn — наивный Байес на тех же признаках. Обучается на data/topics_train.json.
"""
import re
from functools import lru_cache

from . import nlp
from .data import load
from .textclf import TextClassifier

FIRST_CLIENT_TURNS = 2


GREETING = re.compile(r"^(алло|ало|да|добрый( день| вечер)?|здравствуйте|привет|доброе утро|слушаю|все|всё|хорошо|угу|ага)[\s,.!?]*")
SUBSTANTIVE_WORDS = 3


def substantive(text: str) -> bool:
    """Реплика по делу: без приветствий и «да, все» остаётся хотя бы три слова."""
    rest = nlp.norm(text)
    while (m := GREETING.match(rest)) and m.end():
        rest = rest[m.end():]
    return len(rest.split()) >= SUBSTANTIVE_WORDS


def opener(turns: list[dict]) -> str:
    """Первые реплики клиента по делу. «Алло», «Да, здравствуйте» в записях звонков пропускаются."""
    client = [t["text"] for t in turns if t["role"] == "c"]
    useful = [x for x in client if substantive(x)] or client
    return " ".join(useful[:FIRST_CLIENT_TURNS])


@lru_cache
def _model() -> TextClassifier:
    return TextClassifier(load("topics_train.json")["examples"], C=10.0)


def predict(turns: list[dict]) -> dict:
    m = _model()
    text = opener(turns)
    if not text.strip():
        return {"topic": "Другое", "confidence": None, "model": m.name}
    label, conf, _ = m.predict(text)
    return {"topic": label, "confidence": round(conf, 2), "model": m.name}

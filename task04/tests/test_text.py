"""Темы и тональность по тексту: оба режима (scikit-learn и стандартная библиотека) и встраивание в разбор."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signal_review import data, graph, sentiment, topics  # noqa: E402
from signal_review.textclf import TextClassifier, prepare  # noqa: E402

BLOCK = {n: None for n in ("sklearn", "sklearn.feature_extraction.text", "sklearn.linear_model", "sklearn.pipeline")}


def client(*texts):
    return data.prepare_turns([{"role": "c", "text": t} for t in texts])


class TextTest(unittest.TestCase):
    def test_negation_is_glued(self):
        self.assertEqual(prepare("Интернет НЕ работает, Wi-Fi тоже!"), "интернет не_работает вайфай тоже")

    def test_stdlib_backend_without_sklearn(self):
        with patch.dict(sys.modules, BLOCK):
            m = TextClassifier(data.load("sentiment_train.json")["examples"])
        self.assertEqual(m.kind, "stdlib")
        label, conf, probs = m.predict("спасибо большое, всё заработало")
        self.assertEqual(label, "позитив")
        self.assertAlmostEqual(sum(probs.values()), 1.0, places=6)

    def test_topic_skips_greetings(self):
        turns = data.prepare_turns([{"role": "c", "text": "Алло."}, {"role": "o", "text": "Здравствуйте!"},
                                    {"role": "c", "text": "Да, здравствуйте."}, {"role": "o", "text": "Слушаю вас."},
                                    {"role": "c", "text": "У меня с утра нет интернета вообще."}])
        self.assertEqual(topics.opener(turns), "У меня с утра нет интернета вообще.")
        self.assertEqual(topics.predict(turns)["topic"], "Пропал интернет")

    def test_sentiment_labels_and_trajectory(self):
        res = sentiment.analyze(client("Третий день без интернета, сколько можно!", "Садовая, 5, квартира 12.", "Отлично, спасибо, жду мастера."))
        self.assertEqual([r["label"] for r in res["turns"]], ["негатив", "нейтрально", "позитив"])
        self.assertEqual(res["trend"], "улучшилось")
        self.assertEqual(res["worst"]["turn"], res["turns"][0]["turn"])
        self.assertEqual(sentiment.analyze([])["turns"], [])

    def test_sentiment_in_analysis(self):
        d = next(x for x in data.dialogs() if x["id"] == "D-1060")
        cl = graph.run(d, "local")["client"]
        self.assertEqual(cl["sentiment"]["overallLabel"], "негатив")
        self.assertTrue(all("tone" in s for s in cl["states"]))
        valid = {t["id"] for t in d["turns"]} if "id" in d["turns"][0] else None
        if valid:
            self.assertIn(cl["sentiment"]["worst"]["turn"], valid)


if __name__ == "__main__":
    unittest.main()

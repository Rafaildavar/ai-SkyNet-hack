"""Оценка предсказаний без сторонних зависимостей."""
from collections import Counter
from math import comb
from statistics import mean


ABSENT = "нет вывода"


def fraction(right, total):
    return {"right": right, "total": total, "rate": right / total if total else None}


def classification(pairs, labels):
    """Строка матрицы — эталон. Отказы и сбои остаются в знаменателе."""
    counts = Counter(pairs)
    if not counts or any(expected not in labels for expected, _ in counts):
        raise ValueError("Нужны предсказания с эталонными метками из списка классов.")
    columns = list(labels) + sorted({pred for _, pred in counts} - set(labels))
    matrix = {name: {pred: counts[name, pred] for pred in columns} for name in labels}
    by_class = {}
    for name, row in matrix.items():
        tp = row[name]
        actual, predicted = sum(row.values()), sum(r[name] for r in matrix.values())
        by_class[name] = {
            "support": actual, "precision": tp / predicted if predicted else 0,
            "recall": tp / actual if actual else 0,
            "f1": 2 * tp / (actual + predicted) if actual + predicted else 0,
        }
    return {
        "accuracy": fraction(sum(row[name] for name, row in matrix.items()), counts.total()),
        "macro_f1": mean(row["f1"] for row in by_class.values() if row["support"]),
        "per_class": by_class, "confusion": matrix,
    }


def pass_k(trials):
    """Несмещённые оценки по разным попыткам одной задачи, затем среднее по задачам."""
    n = len(trials[0]) if trials else 0
    if n < 1 or any(len(row) != n for row in trials):
        raise ValueError("Для каждой задачи нужно одинаковое положительное число прогонов.")
    successes = [sum(row) for row in trials]
    estimates = {}
    for k in range(1, n + 1):
        subsets = comb(n, k)
        estimates[k] = {
            "any": mean((subsets - comb(n - c, k)) / subsets for c in successes),
            "all": mean(comb(c, k) / subsets for c in successes),
        }
    return estimates

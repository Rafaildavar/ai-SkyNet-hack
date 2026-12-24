"""Несколько распознавателей слушают одну запись, слова выбираются голосованием.

Модели ошибаются в разных местах: где согласны две из трёх, там почти всегда правда. Основа — первая гипотеза,
остальные выравниваются по ней по словам. Слово заменяется, если остальные сошлись на другом; вставляется, если его
слышали все остальные; убирается, если его не слышал никто больше.
"""
import re
from collections import Counter

Word = tuple[float, float, str]
TRUST = .5  # с какой доли общих слов вторая модель считается расслышавшей запись


def key(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower().replace("ё", "е"))


def words(segs: list[dict]) -> list[Word]:
    """Сегменты → слова; время внутри сегмента делится по длине слов."""
    out = []
    for s in segs:
        ws = s["text"].split()
        n, t = sum(len(w) + 1 for w in ws) or 1, s["start"]
        for w in ws:
            d = (s["end"] - s["start"]) * (len(w) + 1) / n
            out.append((t, t + d, w))
            t += d
    return out


def align(a: list[Word], b: list[Word], slack: float = 1.5) -> list[tuple[int | None, int | None]]:
    """Пары номеров слов с наименьшим числом правок. Слова дальше slack секунд друг от друга не сопоставляются."""
    n, m = len(a), len(b)
    ka, kb = [key(w[2]) for w in a], [key(w[2]) for w in b]
    cost = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        cost[i][0] = i
    for j in range(1, m + 1):
        cost[0][j] = j

    def sub(i, j):
        if a[i][0] > b[j][1] + slack or b[j][0] > a[i][1] + slack:
            return 9.0
        if ka[i] == kb[j]:
            return 0.0
        return .8 if ka[i][:3] == kb[j][:3] else 1.1
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i][j] = min(cost[i - 1][j - 1] + sub(i - 1, j - 1), cost[i - 1][j] + 1, cost[i][j - 1] + 1)
    out, i, j = [], n, m
    while i or j:
        if i and j and abs(cost[i][j] - cost[i - 1][j - 1] - sub(i - 1, j - 1)) < 1e-9:
            i, j = i - 1, j - 1
            out.append((i, j))
        elif i and abs(cost[i][j] - cost[i - 1][j] - 1) < 1e-9:
            i -= 1
            out.append((i, None))
        else:
            j -= 1
            out.append((None, j))
    return out[::-1]


def vote(hyps: list[list[Word]]) -> list[Word]:
    base, rest = hyps[0], hyps[1:]
    if not rest:
        return base
    slots = [[w] for w in base]
    extra: dict[int, list[list[Word]]] = {}  # что другие услышали между словами основы
    for h in rest:
        at, gap = 0, {}
        for i, j in align(base, h):
            if i is None:
                gap.setdefault(at, []).append(h[j])
            else:
                slots[i].append(h[j] if j is not None else None)
                at = i + 1
        for k, ws in gap.items():
            extra.setdefault(k, []).append(ws)
    out = []
    for i in range(len(base) + 1):
        got = extra.get(i, [])
        if got and len(got) == len(rest) and len(rest) > 1:  # вставка: слышали все остальные
            common = set.intersection(*({key(w[2]) for w in ws} for ws in got))
            out += [w for w in got[0] if key(w[2]) in common]
        if i == len(base):
            break
        n = Counter(key(w[2]) if w else "" for w in slots[i])
        best, k = n.most_common(1)[0]
        if k * 2 <= len(hyps):  # большинства нет — остаётся основа
            out.append(base[i])
        elif best:
            w = next(w for w in slots[i] if w and key(w[2]) == best)
            out.append((base[i][0], base[i][1], w[2]))
    return out


def agreement(a: list[Word], b: list[Word]) -> float:
    """Доля слов, на которых две гипотезы сошлись."""
    same = sum(i is not None and j is not None and key(a[i][2]) == key(b[j][2]) for i, j in align(a, b))
    return same / max(len(a), len(b), 1)


def combine(main: list[Word], raw: list[Word], second: list[Word], second_raw: list[Word], trust: float = TRUST) -> list[Word]:
    """main/raw — первая модель на очищенном и исходном звуке, second/second_raw — вторая. Вторая модель на гудящей линии
    иногда разваливается целиком, поэтому каждая её гипотеза голосует, только если в целом согласна с первой."""
    ok = [h for h in (second, second_raw) if agreement(main, h) >= trust]
    return vote([main, *ok] if len(ok) == 2 else [main, raw, *ok])


BRAND = re.compile(r"(?i)\b(?:sky\s?net|sky\s+на|скай\s?н[еэ]т|скай\s+на)\b")
GLUED = re.compile(r"\b1(\d{3})\b")


def repair(text: str) -> str:
    """Название бренда — к одному виду; слипшиеся «1000 за 540» → 1540 и «кв. 17, 540» → 17540 — обратно в два числа.
    Делим, только если целого числа в прайсе нет, а его часть — настоящая цена."""
    from signal_review import nlp
    known = nlp.catalog_numbers()
    text = BRAND.sub("СкайНэт", text)

    def tariff(m):
        n = int(m.group())
        near = nlp.norm(text[max(0, m.start() - 20):m.start()])
        return f"1000 за {n - 1000}" if n not in known and n - 1000 in known and re.search(r"скайн[еэ]т|тариф|хочу", near) else m.group()

    def tail(m):
        d = m.group().replace(" ", "")
        cut = next((k for k in (4, 3) if int(d[-k:]) in known and d[-k] != "0"), None)
        return f"{d[:-cut]}, {d[-cut:]}" if int(d) > max(known) and cut else m.group()
    return re.sub(r"\b\d{2} ?\d{3}\b", tail, GLUED.sub(tariff, text))

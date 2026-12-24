"""Текст прослушиваний: слова со временем и починка чисел и названий, которые распознаватель слепил."""
import re

Word = tuple[float, float, str]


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

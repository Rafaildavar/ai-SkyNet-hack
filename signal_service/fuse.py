"""Текст прослушиваний: слова со временем, потерянные знаки вопроса, слипшиеся числа и названия."""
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


STOP = re.compile(r"[.,!?…]+$")
LEAD_IN = {"а", "ну", "и", "так", "но", "вот", "же", "всё-таки", "все-таки"}
ASKS = {"когда", "сколько", "почему", "зачем", "куда"}


def questions(ws: list[Word]) -> list[Word]:
    """На плохом звуке распознаватель теряет знак вопроса, а правила узнают по нему вопрос клиента. Короткая фраза,
    которая начинается с «когда», «сколько», «почему», — вопрос. Длинную не трогаем: «Когда включаю роутер, всё пропадает»."""
    out, first = list(ws), 0
    for i, (_, end, w) in enumerate(ws):
        pause = i + 1 == len(ws) or ws[i + 1][0] - end > 1
        if not pause and not STOP.search(w):
            continue
        said = [STOP.sub("", x[2]).lower() for x in ws[first:i + 1]]
        while said and said[0] in LEAD_IN:
            said.pop(0)
        if said and len(said) <= 4 and (said[0] in ASKS or said[:2] == ["во", "сколько"]) and not w.endswith((",", "?")):
            out[i] = (*ws[i][:2], STOP.sub("", w) + "?")
        first = i + 1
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

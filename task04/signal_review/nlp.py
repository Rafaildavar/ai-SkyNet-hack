"""NLP-субагент без LLM: извлекает факты из расшифровки.

Всё считается регулярными выражениями по нормализованному тексту, поэтому работает
локально и детерминированно. Эти факты потом обязательны для мета-агента.
"""
import re

WORD = re.compile(r"[а-яa-z0-9]+")
AMOUNT = re.compile(r"(\d[\d \u00a0\u202f]{0,6}\d|\d)\s*(?:₽|руб)")
# Число-цена без валюты: распознавание (GigaAM) пишет «3 500», «1300» без «руб»
PRICE_NUM = re.compile(r"\b\d{1,3}(?:[ \u00a0\u202f]\d{3})+\b|\b\d{3,6}\b")
APP_NUMBER = re.compile(r"(?:заявк\w*|номер заявки)\D{0,12}(\d{3,})")
SPECIFIC_TIME = re.compile(
    r"\d{1,2}\s*[–-]\s*\d{1,2}|\d{1,2}[:.]\d{2}|\bс \d{1,2} до \d{1,2}\b|"
    r"понедельник|вторник|сред[ау]|четверг|пятниц|суббот|воскресень|завтра|за час|до \d{1,2}"
)
VAGUE_TIME = re.compile(r"в течение (дня|недели)|скоро|как можно|позже")
SUMMARY = re.compile(r"\bитак\b|\bготово\b|вс[её] верно|оформлен|перенес[её]н|записал")
ACTION = re.compile(r"оформ|переоформ|ставлю|записал|перенес|подключ\w* вас|заявку укажу|заявку в работу|анкету составил")
SENT = re.compile(r"(?<=[.!?])\s+")
AGREE = re.compile(r"^(да|удобно|хорошо|давайте|согласен|согласна|оформляйте|подходит|ок)\b")
VISIT = re.compile(r"мастер|приехать|оформ|подключ(им|ить|аем)|визит|заявк")
ADVICE = re.compile(r"перезагрузите|подождите|проверьте|выключите|переподключите")
IDENT = re.compile(r"адрес|договор|улиц|\bдом\b|дом \w+|квартир|лицев")
ASK = re.compile(r"назовите|подскажите|уточните|продиктуйте")
INTRO_HINT = re.compile(r"меня зовут|skynet|скайнэт")
PROMO = re.compile(r"акци|скидк")
AFTER_PROMO = re.compile(r"после акци|потом|после окончания|акционного периода|тарифный план|годов")
ACTIVATION = re.compile(r"на сч[её]т|активаци|стоимость (такой )?акции")
EXISTING = re.compile(r"перейти|переходим|сменить тариф|поменять тариф|у меня уже|мы уже (ваш|абонент)")
ALREADY_TRIED = re.compile(r"\bуже\b|пробовал|перезагружал")

Q_PRICE = re.compile(r"сколько|цен|стоит|стоимост|платить|после акци|дорог")
Q_ROUTER = re.compile(r"роутер|потянет|подойд")
Q_WHEN = re.compile(r"\bкогда\b|во сколько|какого числа|сроки")
Q_WHY = re.compile(r"\bпочему\b|зачем")
A_ROUTER = re.compile(r"порт|модел|мбит|наклейк|cudy|wi-fi|урежет|потянет|подойд[её]т")
A_WHY = re.compile(r"потому|услови|из-за|так как|это ")
STOP = set("а и в во на по с со к ко у о об от до за из не ни но же ли бы то это так как что я мы вы он она они вас нас мне вам там тут уже еще всё все".split())


def norm(text: str) -> str:
    return text.lower().replace("ё", "е")


def amounts(text: str) -> list[int]:
    return [int(re.sub(r"[ \u00a0\u202f]", "", m)) for m in AMOUNT.findall(text)]


def stems(text: str) -> set[str]:
    return {w[:5] for w in WORD.findall(norm(text)) if w not in STOP and len(w) > 2}


def question_kind(text: str) -> str:
    t = norm(text)
    if Q_ROUTER.search(t):
        return "router"
    if Q_PRICE.search(t):
        return "price"
    if Q_WHEN.search(t):
        return "when"
    if Q_WHY.search(t):
        return "why"
    return "generic"


RHETORIC = re.compile(r"сколько можно|мне какое дело|почему я должен|вы издеваетесь|это нормально")


def is_question(turn: dict) -> bool:
    """Вопрос клиента, на который нужен ответ. Риторические возгласы раздражения («Сколько можно?») не в счёт."""
    return turn["role"] == "c" and "?" in turn["text"] and not RHETORIC.search(norm(turn["text"]))


def extract(turns: list[dict]) -> dict:
    """Факты разговора со ссылками на реплики."""
    f = {"questions": [], "amounts": {}, "commitment": None, "advice": None, "ident": None,
         "promo": [], "after_promo": [], "activation": [], "existing_client": None,
         "already_tried": None, "app_number": None, "specific_time": [], "vague_time": [], "summary": []}
    for i, t in enumerate(turns):
        x = norm(t["text"])
        if is_question(t):
            f["questions"].append({"turn": t["id"], "index": i, "kind": question_kind(t["text"])})
        if t["role"] == "o":
            a = amounts(t["text"])
            if a:
                f["amounts"][t["id"]] = a
            if f["commitment"] is None and any(ACTION.search(sn) and not sn.rstrip().endswith("?") for sn in SENT.split(x)):
                f["commitment"] = i
            if f["advice"] is None and ADVICE.search(x):
                f["advice"] = i
            if f["ident"] is None and IDENT.search(x) and ("?" in t["text"] or ASK.search(x)):
                f["ident"] = i
            if PROMO.search(x) or any(v in catalog_promo_prices() for v in a):
                f["promo"].append(i)
            if AFTER_PROMO.search(x) and a:
                f["after_promo"].append(i)
            if ACTIVATION.search(x) and a:
                f["activation"].append(i)
            if APP_NUMBER.search(x):
                f["app_number"] = i
            if SPECIFIC_TIME.search(x):
                f["specific_time"].append(i)
            if VAGUE_TIME.search(x):
                f["vague_time"].append(i)
            if SUMMARY.search(x):
                f["summary"].append(i)
        else:
            prev = turns[i - 1] if i > 0 else None
            if (f["commitment"] is None and prev and prev["role"] == "o" and "?" in prev["text"]
                    and AGREE.match(x) and VISIT.search(SENT.split(norm(prev["text"]).strip())[-1])):
                f["commitment"] = i
            if f["existing_client"] is None and EXISTING.search(x):
                f["existing_client"] = i
            if f["already_tried"] is None and ALREADY_TRIED.search(x) and i > 0:
                f["already_tried"] = i
            if f["ident"] is None and IDENT.search(x) and i > 0 and turns[i - 1]["role"] == "o" and "?" in turns[i - 1]["text"]:
                f["ident"] = i
    return f


def catalog_promo_prices() -> set[int]:
    from .data import catalog
    return {t["promo"] for t in catalog()["tariffs"]}


def catalog_numbers() -> set[int]:
    from .data import catalog
    c = catalog()
    nums = set()
    for t in c["tariffs"]:
        nums |= {t["promo"], t["afterPromo"], t.get("afterPromoAnnual", t["afterPromo"]), t["activation"]}
    nums |= {e["price"] for e in c["equipment"]}
    return nums

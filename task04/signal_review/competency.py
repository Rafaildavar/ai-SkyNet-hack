"""Компетенции оператора по чек-листу организаторов: балл 1–7 по индикаторам.

Каждый найденный индикатор (положительный или отрицательный) ссылается на реплики.
Балл ставится по таблице из чек-листа: только положительные → 7 или 6; один отрицательный → 5;
отрицательных несколько, но меньше положительных → 4; отрицательных больше → 3; только
отрицательные → 2; не продемонстрирован → 1. То, что по записи не наблюдается (поведение после
звонка, состояние тела), не оценивается: балл пустой, руководитель ставит его сам.
"""
import re

from . import client as client_mod
from . import nlp
from . import voice as voice_mod
from .data import load

FILLERS = re.compile(r"\b(ну|вот|как бы|типа|в общем|в целом|условно|то есть|короче|значит|собственно)\b")
NEG_LEX = re.compile(r"не получится|невозможно|к сожалению|\bнету\b|не совсем|проблем|никак")
JOIN = re.compile(r"понима|соглас|хороший вопрос|действительно|конечно|отлично|верно")
EXAMPLE = re.compile(r"например|представьте|как будто|словно|до \d+ устройств|фильм|сериал|кино|онлайн[- ]игр|созвон")
COMPARE = re.compile(r"чем (вы|у|в)|гораздо|выгоднее|дешевле|как у|по сравнению")
SEQUENCE = re.compile(r"сначала|затем|потом|после этого|таким образом|перед этим|после проведения|только после")
TECH = re.compile(r"мастер|техник|провед[её]т|кабел|настро|подключит|приед|личн\w* кабинет")
REASON = re.compile(r"потому|поэтому|так как|выгодн|прослужит|не нужно|удобн")
THANKS = re.compile(r"спасибо|благодар")
GOODBYE = re.compile(r"хорошего дня|всего доброго|до свидания|хорошего вечера|рад[аы]? помочь")
SPEEDS = re.compile(r"скайн[эе]т\s*(1000|400|100)\b|(?<!порты на )\b(1000|400|100)\s*(?:мбит|мегабит)")
GIGA = re.compile(r"гигабит")


def meta() -> list[dict]:
    return load("checklist.json")["competencies"]


def scale(pos: int, neg: int, expected: int) -> int:
    if pos == 0 and neg == 0:
        return 1
    if neg == 0:
        return 7 if pos >= expected else 6 if expected - pos <= 2 else 5
    if pos == 0:
        return 2
    if neg == 1 and pos > neg:
        return 5
    if pos > neg:
        return 4
    return 3


def ind(text, turns=()):
    return {"text": text, "turns": [t for t in turns if t]}


def run(turns: list[dict], steps: list[dict], client: dict, rule_findings: list[dict], audio: dict | None = None,
        topic: str | None = None) -> dict:
    S = {s["id"]: s for s in steps}
    ops = [t for t in turns if t["role"] == "o"]
    N = {t["id"]: nlp.norm(t["text"]) for t in turns}
    feats = (audio or {}).get("features") or []
    vth = voice_mod.thresholds()
    _dl = voice_mod.deltas(feats) if len(feats) == len(turns) else []
    dlo = {turns[i]["id"]: d for i, d in enumerate(_dl) if turns[i]["role"] == "o"}
    fo = {turns[i]["id"]: f for i, f in enumerate(feats) if i < len(turns) and turns[i]["role"] == "o"}
    oid = lambda rx: [t["id"] for t in ops if rx.search(N[t["id"]])]
    st = lambda sid: S.get(sid, {}).get("status")
    ev = lambda sid: S.get(sid, {}).get("evidence", [])
    res = {}

    def merge(items):
        out = {}
        for x in items:  # одинаковые индикаторы склеиваем, реплики объединяем
            out.setdefault(x["text"], {"text": x["text"], "turns": []})["turns"] += [t for t in x["turns"] if t not in out[x["text"]]["turns"]]
        return list(out.values())

    def put(cid, pos, neg, expected, note="", basis="текст", observed=True):
        pos, neg = merge(pos), merge(neg)
        res[cid] = {"pos": pos, "neg": neg, "expected": expected, "note": note, "basis": basis,
                    "score": scale(len(pos), len(neg), expected) if observed else None}

    # K1 Приветствие
    pos, neg = [], []
    if st("S1") in ("done", "partial"):
        pos.append(ind("Поприветствовал", ev("S1")[:1]))
    if ops and nlp.INTRO_HINT.search(N[ops[0]["id"]]):
        pos.append(ind("Назвался и назвал компанию", [ops[0]["id"]]))
    else:
        neg.append(ind("Не представился", [ops[0]["id"]] if ops else []))
    if ops and "?" in ops[0]["text"]:
        pos.append(ind("Сразу вовлёк клиента вопросом", [ops[0]["id"]]))
    if st("S2") == "missing":
        neg.append(ind("Не назвал цель звонка", ev("S2")))
    else:
        pos.append(ind("Назвал цель звонка", ev("S2")))
    basis = "текст"
    if ops and ops[0]["id"] in fo:
        f = fo[ops[0]["id"]]
        basis = "текст + голос"
        if (f.get("z_energy") or 0) >= 0 and (f.get("f0Range") or 0) >= 40:
            pos.append(ind("Голос в приветствии уверенный и живой (громкость и интонация выше его обычных)", [ops[0]["id"]]))
        if (f.get("rate") or 0) > 7.5:
            neg.append(ind(f"Торопится: {f['rate']} слога в секунду", [ops[0]["id"]]))
    put("K1", pos, neg, 5, basis=basis)

    # K2 Потребности
    pos, neg = [], []
    if st("S3") == "done":
        pos.append(ind("Уточняет детали подключения (адрес)", ev("S3")))
    if st("S4") == "done":
        pos.append(ind("Задаёт вопросы о задачах клиента", ev("S4")))
        pos.append(ind("Направляющие вопросы о сценариях использования", ev("S4")[:1]))
    elif st("S4") == "partial":
        pos.append(ind("Задал вопрос о задачах клиента", ev("S4")))
        neg.append(ind("Уточняющих вопросов мало: не спросил про число устройств и людей", ev("S4")))
    elif st("S4") != "na":
        neg.append(ind("Не задаёт вопросов о задачах клиента", []))
    needs = client.get("needs", [])
    echo = []
    for n in needs:
        for tid in n["turns"]:
            i = next(k for k, t in enumerate(turns) if t["id"] == tid)
            nxt = next((t for t in turns[i + 1:] if t["role"] == "o"), None)
            if nxt and nlp.stems(" ".join(nxt["text"].split()[:8])) & nlp.stems(turns[i]["text"]):
                echo.append(nxt["id"])
    if echo:
        pos.append(ind("Резюмирует потребность словами клиента", echo[:2]))
    if needs and st("S5") == "done":
        pos.append(ind("Сложилась картина, какой продукт нужен и почему", ev("S5")))
    put("K2", pos, neg, 5)

    # K3 Презентация
    pos, neg = [], []
    if st("S5") == "missing":
        neg.append(ind("Ничего не предложил", []))
    else:
        pos.append(ind("Назвал подходящий тариф", ev("S5")[:1]))
        speeds = offered(ops)
        if len(speeds) <= 2:
            pos.append(ind("Не больше двух тарифов за раз", ev("S5")[:1]))
        else:
            neg.append(ind(f"Перечислил {len(speeds)} тарифа без привязки к задачам", ev("S5")))
        if st("S5") == "done":
            pos.append(ind("Свойство → выгода для клиента", ev("S5")))
        if any(n["id"] == "games" for n in needs) and speeds == {100}:
            neg.append(ind("Для игр предложил только 100 Мбит/с без внешнего IP", ev("S5")))
        elif needs:
            pos.append(ind("Понятно, почему клиенту нужен именно этот тариф", ev("S5")[:1]))
    if st("S5") == "na":
        put("K3", [], [], 0, note="Сервисное обращение: презентации тарифа не было и не требовалось.", observed=False)
    else:
        put("K3", pos, neg, 4)

    # K4 Возражения
    objs = client.get("objections", [])
    if not objs:
        put("K4", [ind("Возражений не было")], [], 1, note="Возражений не было: по чек-листу это положительный индикатор.")
    else:
        pos, neg = [], []
        names = {"agree": "Присоединение к возражению", "ask": "Уточнил, что стоит за возражением",
                 "argue": "Довод с позиции потребности", "lead": "Завершил направляющим вопросом"}
        for k, label in names.items():
            hit = [o for o in objs if o["steps"][k]]
            if hit:
                pos.append(ind(label, [x for o in hit for x in (o["turn"], o["reply"])]))
            else:
                neg.append(ind("Нет шага: " + label.lower(), [x for o in objs for x in (o["turn"], o["reply"])]))
        for o in objs:
            if o["handled"] <= 1:
                neg.append(ind(f"Возражение «{o['label']}» оставлено почти без отработки", [o["turn"], o["reply"]]))
        put("K4", pos, neg, 4)

    # K5 Завершение
    pos, neg = [], []
    tail = ops[-3:]
    tail_ids = [t["id"] for t in tail]
    s9 = S.get("S9", {})
    if st("S9") == "missing":
        neg.append(ind("Нет итога разговора", tail_ids[-1:]))
    else:
        txt = s9.get("note", "")
        if "тариф" in txt.split("Не повторены")[0]:
            pos.append(ind("Резюмирует тариф", s9["evidence"]))
        if "стоимость" in txt.split("Не повторены")[0]:
            pos.append(ind("Называет стоимость в итоге", s9["evidence"]))
        if "дата и время" in txt.split("Не повторены")[0]:
            pos.append(ind("Называет дату и время подключения в итоге", s9["evidence"]))
        if "Не повторены" in txt:
            neg.append(ind("В итоге не повторены: " + txt.split("Не повторены: ")[1], s9["evidence"]))
    if any(THANKS.search(N[t]) for t in tail_ids):
        pos.append(ind("Благодарит", [t for t in tail_ids if THANKS.search(N[t])][:1]))
    if any(GOODBYE.search(N[t]) for t in tail_ids):
        pos.append(ind("Позитивное завершение", [t for t in tail_ids if GOODBYE.search(N[t])][:1]))
    put("K5", pos, neg, 5)

    # K6 Эмпатия
    pos, neg = [], []
    joins = oid(JOIN)
    if joins:
        pos.append(ind("Присоединяется к словам клиента", joins[:3]))
    if echo:
        pos.append(ind("Повторяет и перефразирует слова клиента", echo[:2]))
    confused = [s for s in client.get("states", []) if re.search(r"не понял|не поняла|не совсем|почему", N[s["turn"]])]
    for s in confused:
        nxt = next((t for t in turns[s["index"] + 1:] if t["role"] == "o"), None)
        if nxt:
            pos.append(ind("Пояснил, когда клиент не понял", [s["turn"], nxt["id"]]))
    if [t for t in ops if "?" in t["text"]]:
        pos.append(ind("Задаёт уточняющие вопросы", [t["id"] for t in ops if "?" in t["text"]][:3]))
    # Ответ на вопросы клиента оценивается только в C3 — здесь не дублируем
    interrupts = [turns[i]["id"] for i, f in enumerate(feats) if i < len(turns) and turns[i]["role"] == "o" and f.get("interrupt")]
    if interrupts:
        neg.append(ind("Перебивает клиента", interrupts))
    put("K6", pos, neg, 5, basis="текст + голос" if feats else "текст")

    # K7 Управление и фокус
    pos, neg = [], []
    oq = [t["id"] for t in ops if "?" in t["text"]]
    cq = [t["id"] for t in turns if nlp.is_question(t)]
    lead = [t["id"] for t in ops if t["text"].strip().endswith("?")]
    if len(oq) >= len(cq):
        pos.append(ind(f"Ведёт разговор вопросами ({len(oq)} у оператора против {len(cq)} у клиента)", oq[:3]))
    else:
        neg.append(ind(f"Разговор ведёт клиент: у клиента {len(cq)} вопросов, у оператора {len(oq)}", cq[:3]))
    if lead:
        pos.append(ind("Подводит к следующему шагу направляющим вопросом", lead[-2:]))
    mono = client.get("dynamics", {}).get("monologues", [])
    long_no_q = [m for m in mono if not next(t for t in turns if t["id"] == m["turn"])["text"].strip().endswith("?")]
    if long_no_q:
        neg.append(ind("Длинный монолог без вопроса клиенту: " + ", ".join(f"{m['turn']} ({m['sec']} с)" for m in long_no_q),
                       [m["turn"] for m in long_no_q]))
    put("K7", pos, neg, 2, basis="текст + голос" if feats else "текст")

    # K8 Визуализация
    pos, neg = [], []
    ex, cmp_ = oid(EXAMPLE), oid(COMPARE)
    if ex:
        pos.append(ind("Примеры из жизни клиента", ex[:2]))
    if cmp_:
        pos.append(ind("Сравнения со знакомым", cmp_[:2]))
    if oid(re.compile(r"у вас (будет|месяц)|вы сможете|можете (смотреть|использовать)")):
        pos.append(ind("Описывает, как это будет у клиента", oid(re.compile(r"у вас (будет|месяц)|вы сможете|можете (смотреть|использовать)"))[:2]))
    if not pos:
        neg.append(ind("Только сухие факты, без образов", [t["id"] for t in ops][:2]))
    if st("S5") == "na" and not pos:
        put("K8", [], [], 0, note="Сервисное обращение: образы и примеры не требовались.", observed=False)
    else:
        put("K8", pos, neg, 3)

    # K9 Убедительность
    pos, neg = [], []
    if oid(SEQUENCE):
        pos.append(ind("Последовательная логика («сначала… затем…», «таким образом»)", oid(SEQUENCE)[:2]))
    if oid(TECH):
        pos.append(ind("Проговаривает, как пройдёт подключение", oid(TECH)[:2]))
    if oid(REASON):
        pos.append(ind("Аргументы с причиной и выгодой", oid(REASON)[:2]))
    if not pos:
        neg.append(ind("Нет аргументов и решений", []))
    put("K9", pos, neg, 3)

    # K10 Грамотная речь
    pos, neg = [], []
    words = sum(len(t["text"].split()) for t in ops) or 1
    fill = [(t["id"], len(FILLERS.findall(N[t["id"]]))) for t in ops]
    per100 = sum(n for _, n in fill) / words * 100
    if per100 > 3:
        neg.append(ind(f"Слова-паразиты: {per100:.1f} на 100 слов («ну», «вот», «в целом», «условно», «то есть»)",
                       [i for i, n in sorted(fill, key=lambda x: -x[1]) if n][:3]))
    else:
        pos.append(ind("Мало слов-паразитов"))
    neg_lex = oid(NEG_LEX)
    if len(neg_lex) >= 2:
        neg.append(ind("Отрицательная лексика («нету», «не совсем», «к сожалению»)", neg_lex[:3]))
    else:
        pos.append(ind("Позитивная лексика"))
    basis = "текст"
    if fo:
        basis = "текст + голос"
        rates = [f["rate"] for f in fo.values() if f.get("rate") and f["speech"] >= 3]
        rng = [f["f0Range"] for f in fo.values() if f.get("f0Range")]
        if rates:
            r = sorted(rates)[len(rates) // 2]
            fast = [k for k, f in fo.items() if (f.get("rate") or 0) > 7.5 and f["speech"] >= 3]
            if r > 7:
                neg.append(ind(f"Быстрый темп: в среднем {r:.1f} слога в секунду", fast[:3]))
            elif fast:
                neg.append(ind("Местами торопится (больше 7,5 слога в секунду)", fast[:3]))
            else:
                pos.append(ind(f"Ровный темп: {r:.1f} слога в секунду"))
        if rng:
            m = sorted(rng)[len(rng) // 2]
            (pos if m >= 40 else neg).append(ind(f"{'Интонирует' if m >= 40 else 'Монотонно'}: размах тона около {m:.0f} Гц"))
        ov = client.get("operatorVoice") or {}
        if ov.get("observed"):
            if ov["even"]:
                pos.append(ind(f"Голос ровный и спокойный: разброс громкости {ov['std']} дБ, без скачков"))
            else:
                if ov.get("angryTurns"):
                    neg.append(ind("В голосе оператора раздражение (нейросеть GigaAM-Emo)", ov["angryTurns"]))
                if ov.get("spikeTurns"):
                    neg.append(ind(f"Скачки громкости: громче своего среднего на {vth['op_db_spike']:.0f}+ дБ", ov["spikeTurns"]))
                if ov["std"] is not None and ov["std"] > vth["op_db_std"]:
                    neg.append(ind(f"Громкость неровная: разброс {ov['std']} дБ"))
    put("K10", pos, neg, 4, basis=basis)

    # K11 Стрессоустойчивость: только если клиент давил
    pressure = [s for s in client.get("states", []) if s["state"] in ("раздражён",)]
    if not pressure:
        put("K11", [], [], 0, note="Клиент не давил: компетенция в этом звонке не проявлялась.", basis="голос", observed=False)
    else:
        pos, neg = [], []
        for s in pressure:
            nxt = next((t for t in turns[s["index"] + 1:] if t["role"] == "o"), None)
            if not nxt:
                continue
            dd = dlo.get(nxt["id"], {})
            if (dd.get("dDb") or 0) >= vth["op_db_spike"]:
                neg.append(ind(f"Повысил голос в ответ на давление ({dd['dDb']:+.0f} дБ к своему среднему)", [s["turn"], nxt["id"]]))
            elif NEG_LEX.search(N[nxt["id"]]) or re.search(r"вы сами|вы же|я же говорил", N[nxt["id"]]):
                neg.append(ind("Оценочное суждение в ответ клиенту", [s["turn"], nxt["id"]]))
            elif client_mod.JUSTIFY.search(N[nxt["id"]]):
                neg.append(ind("Оправдывается загрузкой вместо конкретного шага", [s["turn"], nxt["id"]]))
            else:
                pos.append(ind("Сохранил манеру при давлении", [s["turn"], nxt["id"]]))
                if client_mod.CONCRETE.search(N[nxt["id"]]):
                    pos.append(ind("Ответил на раздражение конкретным шагом и сроком", [s["turn"], nxt["id"]]))
        put("K11", pos, neg, 2, basis="текст + голос" if fo else "текст",
            note="Поведение после звонка и состояние тела по записи не видны: дополняет руководитель.")

    # K12 Аналитическое мышление — по одному звонку не оценивается
    put("K12", [], [], 0, note="По одному звонку не оценивается: руководитель ставит балл по серии разборов.", basis="серия звонков", observed=False)

    out = []
    for c in meta():
        r = res[c["id"]]
        out.append({"id": c["id"], "name": c["name"], "score": r["score"], "localScore": r["score"], "pos": r["pos"], "neg": r["neg"],
                    "note": r["note"] or c.get("observable", ""), "basis": r["basis"], "source": "правила"})
    scored = [c["score"] for c in out if c["score"] is not None]
    return {"items": out, "avg": round(sum(scored) / len(scored), 1) if scored else None, "profit": profit(client, turns, topic)}


def offered(ops: list[dict]) -> set[int]:
    """Какие скорости тарифов оператор предлагал (по названию тарифа или «N Мбит/с», «гигабит»)."""
    sp = set()
    for t in ops:
        x = nlp.norm(t["text"])
        sp |= {int(a or b) for a, b in SPEEDS.findall(x)}
        if GIGA.search(x):
            sp.add(1000)
    return sp


def profit(client: dict, turns: list[dict], topic: str | None = None) -> dict:
    """Профит 0/1: можно ли было подключить клиента или продать больше, если тема звучала."""
    oc = client.get("outcome", {}).get("code")
    needs = {n["id"] for n in client.get("needs", [])}
    speeds = offered([t for t in turns if t["role"] == "o"])
    if oc == "resolved":
        return {"value": 1, "reason": "Сервисный вопрос решён, продажа в звонке не требовалась."}
    if oc in ("refused", "thinking", "unknown"):
        return {"value": 0, "reason": "Клиент не подключён: " + client["outcome"]["label"].lower() + ". Проверьте, были ли отработаны возражения."}
    if ("games" in needs or "devices" in needs) and speeds and max(speeds) <= 100:
        return {"value": 0, "reason": "Клиент говорил об играх или многих устройствах, а тариф выше 100 Мбит/с не предложен."}
    return {"value": 1, "reason": "Подключение назначено, доп. продукты по прозвучавшим темам предложены (роутер)."
            if "equipment" in needs else "Подключение назначено, упущенной выгоды не видно."}

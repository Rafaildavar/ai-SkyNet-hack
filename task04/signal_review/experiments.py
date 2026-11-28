"""A/B-тесты подходов по типам клиентов.

Скрипт продаж менеджеры выполняют частично, поэтому «скрипт A против скрипта B» ничего не покажет. Тестируем один
подход — фразу или предложение — для одного типа клиента: хочет уйти; проблемы со связью, но уходить не хочет;
считает, что дорого; новое подключение.

- Тест заводят, запускают и завершают только супервайзер или РОП. Менеджер сам скрипт не меняет, но удачные фразы
  сильных менеджеров система находит в разборах («Находки менеджеров»); такую фразу проверяют на остальных,
  автор в тесте не участвует, победа засчитывается ему.
- Деление: каждый менеджер работает в обоих вариантах блоками по 2–3 дня, половина отдела начинает с A.
- Сбор: каждый разобранный звонок сам попадает во все идущие тесты, где совпали менеджер, дата и тип клиента.
  По разбору — была ли ситуация, применена ли фраза, ближайший итог, раздражение клиента (защитная метрика).
- Анализ: воронка по вариантам; главная оценка — все, кому назначен вариант, с разбивкой по менеджеру и циклу A+B
  (Мантель — Хензель); эффект самой фразы — главная оценка, делённая на разницу в применении; «только где применили» —
  справочно. Объём — от заранее зафиксированной базы, смотрим один раз при наборе объёма.
Работает без внешних библиотек. Демо-тесты собраны симуляцией на уровне событий и помечены."""
import json
import math
import random
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import NormalDist, median

from . import data

STATE = Path(__file__).resolve().parent.parent / "experiments" / "state.json"
ND = NormalDist()
ROLES = {"supervisor": "супервайзер", "rop": "РОП"}
METRICS = {"next_step": "Подключение назначено или обращение решено (заявка, смена условий)",
           "stayed": "Клиент остался: обращение решено, подключение или согласие без отказа"}
CHURN = r"(растор\w*|перейд[уём]\w*|уйду|ухожу|отключ[иа]т[ье]с\w*|отказ[ыа]ва\w*|к другому провайдеру)"
STRONG_STEPS = {"S3": "выявление потребностей", "S5": "предложение", "S6": "ответ на возражение", "S8": "следующий шаг", "S9": "завершение"}


class Forbidden(Exception):
    pass


class Invalid(Exception):
    pass


def library() -> dict:
    return data.load("approaches.json")


def segments() -> dict:
    return library()["segments"]


def _empty():
    return {"experiments": [], "events": [], "standards": [], "credits": []}


def load() -> dict:
    try:
        d = json.loads(STATE.read_text("utf-8"))
    except (OSError, ValueError):
        d = _empty()
    for k, v in _empty().items():
        d.setdefault(k, v)
    return d


X = load()


def save():
    STATE.parent.mkdir(exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(X, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(STATE)


def reset(state: dict | None = None):
    global X
    X = state or _empty()


# ---------- статистика ----------

def need_per_arm(p1: float, p2: float, alpha=0.05, power=0.8) -> int:
    p2 = min(max(p2, 0.001), 0.999)
    if abs(p2 - p1) < 1e-9:
        return 10 ** 9
    za, zb = ND.inv_cdf(1 - alpha / 2), ND.inv_cdf(power)
    pb = (p1 + p2) / 2
    return math.ceil((za * math.sqrt(2 * pb * (1 - pb)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (p1 - p2) ** 2)


def stratified(strata: list) -> dict:
    """Разница долей B − A по Мантелю — Хензелю и тест Кохрана — Мантеля — Хензеля.
    strata: [(успехов B, n B, успехов A, n A)]; страты, где есть только один вариант, не участвуют."""
    s = [(b, nb, a, na) for b, nb, a, na in strata if nb and na]
    if not s:
        return {"diff": None, "ci": None, "p": None, "strata": 0}
    w = [nb * na / (nb + na) for b, nb, a, na in s]
    d = sum(wi * (b / nb - a / na) for wi, (b, nb, a, na) in zip(w, s)) / sum(w)
    var = sum(wi ** 2 * ((b / nb) * (1 - b / nb) / nb + (a / na) * (1 - a / na) / na) for wi, (b, nb, a, na) in zip(w, s)) / sum(w) ** 2
    o = e = v = 0.0
    for b, nb, a, na in s:
        n, m = nb + na, b + a
        o += b
        e += nb * m / n
        v += nb * na * m * (n - m) / (n * n * (n - 1)) if n > 1 else 0
    chi = (abs(o - e) - 0.5) ** 2 / v if v > 0 else 0.0
    se = math.sqrt(max(var, 1e-12))
    return {"diff": round(d, 4), "ci": [round(d - 1.96 * se, 4), round(d + 1.96 * se, 4)], "p": round(math.erfc(math.sqrt(chi / 2)), 4), "strata": len(s)}


# ---------- звонок → тип клиента, фраза, итог ----------

def segment(dialog: dict, analysis: dict) -> str | None:
    client = " ".join(t["text"] for t in dialog["turns"] if t["role"] == "c").lower()
    if re.search(CHURN, client):
        return "leaving"
    topic = analysis.get("topic")
    return next((k for k, s in segments().items() if topic in s["topics"]), None)


def _stems(text: str) -> list:
    return [w[:5] for w in re.findall(r"[а-яёa-z0-9]+", text.lower()) if len(w) >= 4]


def phrase_used(turns: list, phrase: str, keywords: list | None = None) -> dict:
    """Применена ли фраза: в одной реплике оператора ≥ 60% значимых слов фразы (по основам) или все ключевые слова."""
    want = [k[:5].lower() for k in keywords] if keywords else sorted(set(_stems(phrase)))
    best, turn = 0.0, None
    for t in turns:
        if t["role"] != "o" or not want:
            continue
        have = set(_stems(t["text"]))
        cov = sum(w in have for w in want) / len(want)
        if cov > best:
            best, turn = cov, t
    used = best >= (1.0 if keywords else 0.6)
    return {"used": used, "turn": turn["id"] if used and turn.get("id") else None, "quote": turn["text"] if used else None, "coverage": round(best, 2)}


def success(analysis: dict, metric: str) -> bool:
    code = analysis["client"]["outcome"]["code"]
    return code in (("connect", "resolved", "agreed") if metric == "stayed" else ("connect", "resolved"))


def irritated(analysis: dict) -> bool:
    states = analysis["client"]["states"]
    return any(s["state"] == "раздражён" for s in states[len(states) // 2:])


# ---------- расписание ----------

def _d(s):
    return date.fromisoformat(s) if isinstance(s, str) else s


def order(exp: dict) -> dict:
    """Половина менеджеров начинает с A, половина с B; кто именно — случайно, но воспроизводимо."""
    ms = list(exp["managers"])
    random.Random(exp["id"]).shuffle(ms)
    return {m: ("A", "B") if i % 2 == 0 else ("B", "A") for i, m in enumerate(ms)}


def arm_of(exp: dict, manager: str, day) -> dict | None:
    if manager not in exp["managers"] or not exp.get("start"):
        return None
    i = (_d(day) - _d(exp["start"])).days
    if not 0 <= i < exp["days"]:
        return None
    block = i // exp["blockDays"]
    return {"arm": order(exp)[manager][block % 2], "block": block, "cycle": block // 2}


def schedule(exp: dict) -> dict:
    if not exp.get("start"):
        return {"days": [], "rows": []}
    days = [(_d(exp["start"]) + timedelta(i)).isoformat() for i in range(exp["days"])]
    return {"days": days, "rows": [{"manager": m, "arms": [arm_of(exp, m, d)["arm"] for d in days]} for m in exp["managers"]]}


# ---------- сбор ----------

def ingest(dialog: dict, analysis: dict, day: str | None = None, source: str = "разбор звонка") -> list:
    """Вызывается после разбора: звонок сам попадает во все подходящие идущие тесты."""
    if not day and re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", str(dialog.get("date", ""))):
        dd, mm, yy = dialog["date"].split(".")
        day = f"{yy}-{mm}-{dd}"
    out, day = [], day or date.today().isoformat()
    seg = segment(dialog, analysis)
    for exp in X["experiments"]:
        a = exp["status"] == "running" and arm_of(exp, dialog.get("operator", ""), day)
        if not a or seg not in exp["segments"]:
            continue
        b = phrase_used(dialog["turns"], exp["variants"]["B"]["phrase"], exp["variants"]["B"].get("keywords"))
        ev = {"exp": exp["id"], "call": dialog["id"], "manager": dialog["operator"], "date": day, **a, "segment": seg,
              "situation": True, "applied": b["used"], "turn": b["turn"], "quote": b["quote"], "success": success(analysis, exp["metric"]),
              "guardrail": irritated(analysis), "crm": None, "source": source}
        old = next((e for e in X["events"] if e["exp"] == exp["id"] and e["call"] == dialog["id"]), None)
        if old != ev:
            X["events"] = [e for e in X["events"] if e is not old] + [ev]
            out.append(ev)
    if out:
        save()
    return out


def simulate(exp: dict, calls_per_day: int = 100, true_effect: float = 0.10, seed: int = 1, upto: int | None = None) -> int:
    """Демо: дни звонков отдела на уровне событий (без расшифровок). У менеджеров разный уровень и разное
    применение фразы; эффект для тех, кто применил, задан здесь и показан в карточке теста."""
    rnd = random.Random(f"{exp['id']}-{seed}")
    share = exp.get("sim", {}).get("share") or 1.0
    X["events"] = [e for e in X["events"] if e["exp"] != exp["id"]]
    k = 0
    for m in exp["managers"]:
        skill, adh = rnd.uniform(-0.1, 0.1), rnd.uniform(0.45, 0.95)
        for i in range(upto or exp["days"]):
            day = (_d(exp["start"]) + timedelta(i)).isoformat()
            a = arm_of(exp, m, day)
            for _ in range(calls_per_day):
                if rnd.random() > share:
                    continue
                k += 1
                applied = rnd.random() < (adh if a["arm"] == "B" else 0.04)
                ok = rnd.random() < min(0.97, max(0.02, exp["baseline"] + skill + (true_effect if applied else 0)))
                X["events"].append({"exp": exp["id"], "call": f"SIM-{exp['id']}-{k:05d}", "manager": m, "date": day, **a,
                                    "segment": exp["segments"][0], "situation": True, "applied": applied, "turn": None, "quote": None,
                                    "success": ok, "guardrail": rnd.random() < 0.05, "crm": None, "source": "симуляция"})
    exp["sim"] = {"share": share, "trueEffect": true_effect, "callsPerDay": calls_per_day,
                  "note": "Учебные данные: звонки сгенерированы, эффект фразы задан в симуляции"}
    save()
    return k


# ---------- анализ ----------

def analyze(exp: dict) -> dict:
    ev = [e for e in X["events"] if e["exp"] == exp["id"] and e["situation"]]
    arms = {}
    for arm in ("A", "B"):
        xs = [e for e in ev if e["arm"] == arm]
        n = len(xs)
        arms[arm] = {"n": n, **{k: sum(e[k] for e in xs) for k in ("applied", "success", "guardrail")}}
        arms[arm]["rates"] = {k: round(arms[arm][k] / n, 3) if n else None for k in ("applied", "success", "guardrail")}

    def by_strata(key):
        st = {}
        for e in ev:
            s = st.setdefault((e["manager"], e["cycle"]), {"A": [0, 0], "B": [0, 0]})
            s[e["arm"]][0] += e[key]
            s[e["arm"]][1] += 1
        return st

    st = by_strata("success")
    main = stratified([(v["B"][0], v["B"][1], v["A"][0], v["A"][1]) for v in st.values()])
    guard = stratified([(v["B"][0], v["B"][1], v["A"][0], v["A"][1]) for v in by_strata("guardrail").values()])
    gap = (arms["B"]["rates"]["applied"] or 0) - (arms["A"]["rates"]["applied"] or 0)
    phrase_effect = round(main["diff"] / gap, 3) if main["diff"] is not None and gap >= 0.15 else None
    app = [e for e in ev if e["arm"] == "B" and e["applied"]]
    ctl = [e for e in ev if e["arm"] == "A" and not e["applied"]]
    per_protocol = round(sum(e["success"] for e in app) / len(app) - sum(e["success"] for e in ctl) / len(ctl), 3) if app and ctl else None
    need = need_per_arm(exp["baseline"], exp["baseline"] + exp["minEffect"] * exp["expectedAdherence"])
    have = min(arms["A"]["n"], arms["B"]["n"])
    per_day = have / (len({e["date"] for e in ev}) or 1)
    warnings = []
    if arms["B"]["n"] and gap < 0.3:
        warnings.append(f"Фразу в варианте B применяют лишь на {round(gap * 100)} п.п. чаще, чем в A: тест почти не проверяет фразу. Сначала тренировка.")
    if any(not (v["A"][1] and v["B"][1]) for v in st.values()) and main["strata"] < len(exp["managers"]):
        warnings.append("Не у всех менеджеров прошёл полный цикл A + B.")
    if have < need:
        left = math.ceil((need - have) / per_day) if per_day else None
        status, verdict = "collecting", f"Идёт сбор: {have} из {need} звонков на вариант" + (f", ещё около {left} дн." if left else "")
    elif main["p"] < 0.05 and main["diff"] > 0 and not (guard["p"] is not None and guard["p"] < 0.05 and guard["diff"] > 0):
        status, verdict = "b_wins", "B лучше: фраза повышает итог, раздражение клиентов не выросло"
    elif main["p"] < 0.05 and main["diff"] < 0:
        status, verdict = "a_wins", "A лучше: фраза вредит, оставить как было"
    elif guard["p"] is not None and guard["p"] < 0.05 and guard["diff"] > 0:
        status, verdict = "guardrail", "Итог выше, но клиенты чаще раздражаются: не внедрять"
    else:
        status, verdict = "no_diff", "Разницы не видно: эффект меньше заложенного минимума"
    managers = []
    for m in exp["managers"]:
        row = {"manager": m}
        for arm in ("A", "B"):
            xs = [e for e in ev if e["manager"] == m and e["arm"] == arm]
            row[arm] = {"n": len(xs), "success": round(sum(e["success"] for e in xs) / len(xs), 3) if xs else None,
                        "applied": round(sum(e["applied"] for e in xs) / len(xs), 3) if xs else None}
        managers.append(row)
    return {"arms": arms, "itt": main, "guardrailTest": guard, "appliedGap": round(gap, 3), "phraseEffect": phrase_effect, "perProtocol": per_protocol,
            "needPerArm": need, "havePerArm": have, "perDayPerArm": round(per_day, 1), "status": status, "verdict": verdict, "warnings": warnings,
            "managers": managers, "sources": sorted({e["source"] for e in ev}),
            "examples": [{"call": e["call"], "turn": e["turn"], "manager": e["manager"], "quote": e["quote"], "success": e["success"]} for e in ev if e["quote"]][:6]}


def team_base() -> dict:
    """База для планирования из выборки команды: доля успеха и поток по типу клиента в отделе, который его ведёт."""
    team = data.load("team.json")
    out = {}
    for k, s in segments().items():
        calls = [c for c in team["calls"] if c["topic"] in s["topics"]]
        if not calls:
            continue
        dept = max({c["dept"] for c in calls}, key=lambda d: sum(c["dept"] == d for c in calls))
        dept_calls = [c for c in team["calls"] if c["dept"] == dept]
        out[k] = {"baseline": round(sum(c["success"] for c in calls) / len(calls), 3), "dept": dept,
                  "share": round(sum(c["topic"] in s["topics"] for c in dept_calls) / len(dept_calls), 3),
                  "managers": [m["name"] for m in team["managers"] if m["dept"] == dept]}
    return out


def plan(managers: int = 12, calls_per_day: int = 100, min_effect: float = 0.10, adherence: float = 0.7, block_days: int = 2) -> list:
    """Сколько дней нужно тесту по каждому типу клиента при таком потоке звонков."""
    out, base = [], team_base()
    for k, s in segments().items():
        b = base.get(k)
        if not b:
            continue
        per_day_arm = managers * calls_per_day * b["share"] / 2
        need = need_per_arm(b["baseline"], b["baseline"] + min_effect * adherence)
        days = max(math.ceil(need / per_day_arm), 2 * block_days)
        days = math.ceil(days / (2 * block_days)) * 2 * block_days
        out.append({"segment": k, "name": s["name"], "share": b["share"], "baseline": b["baseline"], "perDay": round(per_day_arm * 2),
                    "needPerArm": need, "days": days, "fitsWeek": days <= 7})
    return out


# ---------- находки менеджеров и вклад ----------

def eligibility(manager: str) -> dict:
    """Чью фразу проверяем: доля успешных звонков не ниже медианы своего отдела и не меньше 20 звонков в выборке."""
    team = data.load("team.json")
    dept = next((m["dept"] for m in team["managers"] if m["name"].startswith(manager.rstrip("."))), None)
    rates = {}
    for c in team["calls"]:
        if c["dept"] == dept:
            rates.setdefault(c["manager"], []).append(c["success"])
    me = next((v for k, v in rates.items() if k.startswith(manager.rstrip("."))), None)
    if not me:
        return {"eligible": False, "why": "нет звонков в выборке команды"}
    med = median(sum(v) / len(v) for v in rates.values())
    rate = sum(me) / len(me)
    ok = len(me) >= 20 and rate >= med
    return {"eligible": ok, "rate": round(rate, 3), "median": round(med, 3), "calls": len(me),
            "why": f"успешных звонков {round(rate * 100)}% при медиане отдела {round(med * 100)}%, звонков {len(me)}"
                   + ("" if ok else " — нужно не ниже медианы и от 20 звонков")}


def innovations(analyses: dict, min_words: int = 5, per_manager: int = 3) -> list:
    """Фразы, которые разбор отметил как сильные (шаг скрипта выполнен, возражение отработано на 3) в успешных
    звонках менеджера и которых нет у других. Звонки, где полная цена не названа до согласия (C4), не учитываются.
    Это кандидаты: работает ли фраза, а не совпала с лёгким клиентом, покажет тест на других менеджерах."""
    dialogs = [d for d in data.dialogs() if d["id"] in analyses]
    out = []
    for m in sorted({d["operator"] for d in dialogs}):
        el = eligibility(m)
        mine = [d for d in dialogs if d["operator"] == m]
        others = [d for d in dialogs if d["operator"] != m]
        found = []
        for d in mine:
            a = analyses[d["id"]]
            if not success(a, "next_step") or any(f["criterion"] == "C4" and f["verdict"] == "miss" for f in a["findings"]):
                continue
            turns = {t["id"]: t for t in d["turns"]}
            strong = [(ref, STRONG_STEPS[s["id"]]) for s in a["script"]["steps"] if s["id"] in STRONG_STEPS and s["status"] == "done" for ref in s["evidence"]]
            for o in a["client"]["objections"]:
                if o["type"] != "anger" and o["handled"] >= 3:
                    ids = list(turns)
                    nxt = next((turns[i] for i in ids[ids.index(o["turn"]) + 1:] if turns[i]["role"] == "o"), None) if o["turn"] in turns else None
                    if nxt:
                        strong.append((nxt["id"], "ответ на возражение"))
            for ref, where in strong:
                t = turns.get(ref)
                if not t or t["role"] != "o" or len(set(_stems(t["text"]))) < min_words:
                    continue
                if any(phrase_used([{"role": "o", "text": f["phrase"]}], t["text"])["used"] for f in found):
                    continue
                if any(phrase_used(o["turns"], t["text"])["used"] for o in others):
                    continue
                seg = segment(d, a)
                found.append({"manager": m, "phrase": t["text"], "where": where, "segment": seg, "segmentName": segments().get(seg, {}).get("name", "—"),
                              "call": d["id"], "turn": t["id"], "eligible": el["eligible"], "why": el["why"],
                              "inTests": any((e.get("origin") or {}).get("manager") == m and e["variants"]["B"]["phrase"] == t["text"] for e in X["experiments"])})
        out += found[:per_manager]
    return sorted(out, key=lambda x: not x["eligible"])


# ---------- проверка дизайна и паспорт теста ----------

PRICE = re.compile(r"(\d[\d\s]*\d|\d)\s*(?:₽|руб)", re.I)


def allowed_prices() -> set:
    cat = data.catalog()
    vals = set()
    for t in cat["tariffs"]:
        vals |= {t[k] for k in ("promo", "afterPromo", "activation", "afterPromoAnnual") if t.get(k)}
        if t.get("afterPromoAnnual") and t.get("afterPromo"):
            diff = t["afterPromo"] - t["afterPromoAnnual"]
            vals |= {diff, diff * 12, t["afterPromoAnnual"] * 12}
    vals |= {e["price"] for e in cat["equipment"]}
    return {v for v in vals if v}


def check_phrase(phrase: str) -> list:
    """Фраза не должна обещать условий, которых нет в данных SkyNet: суммы — только из каталога, без процентов и
    неподтверждённых условий (компенсация, аренда, пауза договора и т. п.)."""
    low, errors = phrase.lower(), []
    for stem, name in library().get("unconfirmed", {}).get("terms", {}).items():
        if stem in low:
            errors.append(f"«{name}» — такого условия нет в данных SkyNet. Подтвердите у SkyNet и добавьте в каталог, потом тестируйте")
    if re.search(r"\d+\s*%", phrase):
        errors.append("проценты: в каталоге нет скидок в процентах, назовите сумму в рублях из каталога")
    allowed = allowed_prices()
    for m in PRICE.finditer(phrase):
        v = int(re.sub(r"\s", "", m.group(1)))
        if v not in allowed:
            errors.append(f"{v} ₽ нет в каталоге: допустимы {', '.join(str(x) for x in sorted(allowed))}")
    return errors


def planned_per_arm(exp: dict) -> int:
    share = (team_base().get(exp["segments"][0]) or {}).get("share", 1.0)
    return int(len(exp["managers"]) * exp["callsPerDay"] * share * exp["days"] / 2)


def design_checks(exp: dict) -> dict:
    """Что мешает тесту дать честный ответ. Ошибки не дают запустить тест, предупреждения показываются аналитику."""
    errors, warnings = list(check_phrase(exp["variants"]["B"]["phrase"])), []
    if len(exp.get("hypothesis", "").strip()) < 15:
        errors.append("нет гипотезы: одной фразой — почему этот подход должен сработать именно для этого типа клиента")
    if len(exp["managers"]) < 4:
        errors.append(f"менеджеров {len(exp['managers'])}: нужно не меньше 4, чтобы половина начинала с A, половина с B")
    elif len(exp["managers"]) % 2:
        warnings.append("нечётное число менеджеров: варианты получат неравный поток в первом блоке")
    if exp["days"] % (2 * exp["blockDays"]):
        warnings.append(f"длительность {exp['days']} дн. не кратна циклу A + B ({2 * exp['blockDays']} дн.): последний цикл неполный")
    need = need_per_arm(exp["baseline"], exp["baseline"] + exp["minEffect"] * exp["expectedAdherence"])
    planned = planned_per_arm(exp)
    if planned < need:
        per_day = max(planned / exp["days"], 1e-9)
        days = math.ceil(need / per_day / (2 * exp["blockDays"])) * 2 * exp["blockDays"]
        errors.append(f"за {exp['days']} дн. наберётся ~{planned} звонков на вариант из нужных {need}: увеличьте срок до {days} дн. "
                      f"или минимальный эффект")
    for o in X["experiments"]:
        if o["id"] == exp["id"] or o["status"] != "running" or not set(o["segments"]) & set(exp["segments"]):
            continue
        shared = set(o["managers"]) & set(exp["managers"])
        o_end = _d(o["start"]) + timedelta(o["days"])
        e_start = _d(exp.get("start") or date.today().isoformat())
        if shared and e_start < o_end:
            errors.append(f"пересекается с {o['id']} «{o['title']}»: те же клиенты и менеджеры ({', '.join(sorted(shared))}) до {o_end.isoformat()}. "
                          "Два теста на одних клиентах смешают эффекты")
    return {"errors": errors, "warnings": warnings, "needPerArm": need, "plannedPerArm": planned}


def passport(exp: dict) -> dict:
    """Что именно проверяем и откуда берётся каждая цифра. Фиксируется при запуске и дальше не меняется."""
    seg = segments()[exp["segments"][0]]
    base = team_base().get(exp["segments"][0], {})
    end = (_d(exp["start"]) + timedelta(exp["days"] - 1)).isoformat() if exp.get("start") else None
    need = need_per_arm(exp["baseline"], exp["baseline"] + exp["minEffect"] * exp["expectedAdherence"])
    return {
        "hypothesis": exp["hypothesis"],
        "who": f"{seg['name']}: {seg['how']}. Тип определяется по теме обращения ({', '.join(seg['topics'])}) и словам об уходе",
        "control": exp["variants"]["A"]["text"], "treatment": exp["variants"]["B"]["phrase"],
        "metric": METRICS[exp["metric"]] + ". Источник: итог клиента в разборе звонка (client.outcome)",
        "guardrail": "Клиент раздражён во второй половине разговора. Источник: состояния клиента в разборе (client.states)",
        "applied": "Фраза B считается сказанной, если в одной реплике оператора есть ≥ 60% её значимых слов или все ключевые слова",
        "unit": f"Менеджер × блок по {exp['blockDays']} дн.; каждый менеджер в обоих вариантах, половина отдела начинает с A",
        "baseline": f"{round(exp['baseline'] * 100)}% — {('учебная выборка team.json, отдел ' + base['dept']) if base else 'допущение'}; заменить замером первой недели",
        "size": f"{need} звонков на вариант, чтобы заметить +{round(exp['minEffect'] * 100)} п.п. при применении фразы в {round(exp['expectedAdherence'] * 100)}% звонков",
        "dates": f"{exp.get('start')} — {end}" if end else "не запущен",
        "decision": "Смотрим один раз после набора объёма или в последний день. B побеждает, если главная оценка > 0 при p < 0,05 "
                    "и раздражение клиентов не выросло значимо. Иначе остаётся A",
        "sources": "Звонки — разборы из ленты и загруженные записи; CRM (подключение, удержание) — подключается на пилоте",
    }


# ---------- жизненный цикл ----------

def _role(role):
    if role not in ROLES:
        raise Forbidden("Тесты заводят и запускают супервайзер или РОП. Фраза менеджера попадает в тест через «Находки менеджеров».")


def _get(eid):
    e = next((x for x in X["experiments"] if x["id"] == eid), None)
    if not e:
        raise Invalid("Нет такого теста")
    return e


def create(body: dict) -> dict:
    _role(body.get("role"))
    segs = body.get("segments") or []
    if not segs or any(s not in segments() for s in segs):
        raise Invalid(f"Тип клиента: {', '.join(segments())}")
    phrase = str(body.get("phrase", "")).strip()
    keywords = [k.strip() for k in body.get("keywords") or [] if k.strip()] or None
    if len(_stems(phrase)) < 2 and not keywords:
        raise Invalid("Фраза слишком короткая, чтобы найти её в разговоре: добавьте ключевые слова")
    bad = check_phrase(phrase)
    if bad:
        raise Invalid("Фраза не прошла проверку: " + "; ".join(bad))
    block, days = int(body.get("blockDays", 2)), int(body.get("days", 6))
    if block not in (1, 2, 3) or days < 2 * block:
        raise Invalid("Блок 1–3 дня, тест не короче одного цикла A + B")
    base = team_base().get(segs[0], {})
    managers = body.get("managers") or base.get("managers") or []
    origin = None
    if body.get("originManager"):
        el = eligibility(body["originManager"])
        if not el["eligible"]:
            raise Invalid(f"{body['originManager']}: {el['why']}")
        # автор и так говорит свою фразу в обоих вариантах — в тесте он размыл бы разницу
        managers = [m for m in managers if not m.startswith(body["originManager"].rstrip("."))]
        origin = {"manager": body["originManager"], "call": body.get("originCall"), "eligibility": el}
    e = {"id": f"AB-{len(X['experiments']) + 1:03d}", "title": str(body.get("title") or "Без названия")[:120],
         "hypothesis": str(body.get("hypothesis", ""))[:500], "segments": segs,
         "variants": {"A": {"text": str(body.get("control") or "как работаем сейчас")[:300]}, "B": {"phrase": phrase[:500], "keywords": keywords}},
         "metric": segments()[segs[0]]["metric"], "baseline": base.get("baseline", 0.5), "minEffect": float(body.get("minEffect", 0.10)),
         "expectedAdherence": float(body.get("expectedAdherence", 0.7)), "blockDays": block, "days": days, "managers": managers, "origin": origin,
         "callsPerDay": int(body.get("callsPerDay", 100)),
         "log": [{"at": datetime.now().isoformat(timespec="minutes"), "who": str(body.get("author") or ROLES[body["role"]])[:80], "action": "создал тест"}],
         "author": str(body.get("author") or ROLES[body["role"]])[:80], "role": body["role"],
         "created": datetime.now().isoformat(timespec="minutes"), "status": "draft", "start": None}
    X["experiments"].append(e)
    save()
    return e


def start(eid: str, body: dict) -> dict:
    _role(body.get("role"))
    e = _get(eid)
    if e["status"] != "draft":
        raise Invalid("Тест уже запущен или завершён")
    e["start"] = body.get("day") or date.today().isoformat()
    chk = design_checks(e)
    if chk["errors"]:
        e["start"] = None
        raise Invalid("Тест нельзя запустить: " + "; ".join(chk["errors"]))
    e.update(status="running", startedBy=body.get("author"))
    e["passport"] = passport(e)
    e.setdefault("log", []).append({"at": datetime.now().isoformat(timespec="minutes"), "who": body.get("author") or ROLES[body["role"]],
                                    "action": f"запустил с {e['start']}, паспорт зафиксирован"})
    save()
    return e


def finish(eid: str, body: dict) -> dict:
    _role(body.get("role"))
    e = _get(eid)
    r = analyze(e)
    e.update(status="finished", finished=datetime.now().isoformat(timespec="minutes"), finishedBy=body.get("author"),
             result={k: r[k] for k in ("status", "verdict", "itt", "phraseEffect")})
    e.setdefault("log", []).append({"at": e["finished"], "who": body.get("author") or ROLES[body["role"]], "action": "завершил: " + r["verdict"]})
    if r["status"] == "b_wins":
        author = (e.get("origin") or {}).get("manager")
        for s in e["segments"]:
            X["standards"].append({"segment": s, "phrase": e["variants"]["B"]["phrase"], "exp": e["id"], "effect": r["itt"]["diff"], "author": author})
        if author:
            names = ", ".join(segments()[s]["name"] for s in e["segments"])
            X["credits"].append({"manager": author, "exp": e["id"], "phrase": e["variants"]["B"]["phrase"], "effect": r["itt"]["diff"],
                                 "testedOn": len(e["managers"]), "at": e["finished"],
                                 "text": f"Фраза стала стандартом для типа «{names}»: {round(r['itt']['diff'] * 100, 1)} п.п. к итогу у других менеджеров"})
    save()
    return e


def today(manager: str, day: str | None = None) -> list:
    day = day or date.today().isoformat()
    out = []
    for e in X["experiments"]:
        a = e["status"] == "running" and arm_of(e, manager, day)
        if a:
            out.append({"exp": e["id"], "title": e["title"], "segments": [segments()[s]["name"] for s in e["segments"]], "arm": a["arm"],
                        "do": f"Используйте фразу: «{e['variants']['B']['phrase']}»" if a["arm"] == "B"
                        else f"Работайте как обычно ({e['variants']['A']['text']}), фразу из теста не используйте"})
    return out


def seed_demo():
    """Чистая копия: два учебных теста на неделю в отделах поддержки и удержания по 100 звонков на менеджера."""
    if X["experiments"]:
        return
    base = team_base()
    for seg, title, phrase, effect, hyp, days, upto in (
            ("tech_loyal", "Точный срок и обещание перезвонить при проблемах со связью",
             "Ставлю заявку в приоритет: мастер придёт завтра с 10 до 12 и позвонит за час, а в 12:30 я сам проверю и перезвоню вам", 0.09,
             "Клиент, который не хочет уходить, легче соглашается на решение, если слышит точный срок и знает, что менеджер сам проконтролирует заявку (плейбук, СВАТ)", 8, None),
            ("leaving", "Годовая оплата вместо ухода", "Давайте посчитаем годовую оплату: будет 700 рублей в месяц вместо 750, а тариф останется тот же", 0.07,
             "Часть клиентов уходит из-за цены: годовая оплата (700 ₽ вместо 750 ₽, каталог и звонок D-2001) снимает причину без смены тарифа", 8, 5)):
        e = create({"role": "supervisor", "author": "Супервайзер", "segments": [seg], "title": title, "phrase": phrase, "hypothesis": hyp,
                    "days": days, "blockDays": 2, "minEffect": 0.10})
        start(e["id"], {"role": "rop", "author": "РОП", "day": "2026-11-23"})
        e["sim"] = {"share": base[seg]["share"]}
        simulate(e, 100, effect, upto=upto)


def view(e: dict) -> dict:
    segs = segments()
    return e | {"segmentNames": [segs[s]["name"] for s in e["segments"]], "metricName": METRICS.get(e["metric"], e["metric"]),
                "analysis": analyze(e), "schedule": schedule(e), "checks": design_checks(e) if e["status"] == "draft" else None,
                "passportView": e.get("passport") or (passport(e) if e["status"] == "draft" else None)}


def state(analyses: dict | None = None) -> dict:
    segs = segments()
    return {"experiments": [view(e) for e in X["experiments"][::-1]], "segments": segs, "standards": X["standards"],
            "credits": X["credits"], "plan": plan(), "base": team_base(), "innovations": innovations(analyses or {}),
            "managers": [m["name"] for m in data.load("team.json")["managers"]]}

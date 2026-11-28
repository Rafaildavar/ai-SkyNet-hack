"""Субагент «Клиент»: что хочет клиент, в каком он состоянии, насколько вовлечён и как его убедить.

Вход: реплики и, если разговор пришёл записью, признаки голоса от audio.py.
Без записи состояние оценивается только по тексту, и это прямо указывается.
Все выводы ссылаются на номера реплик; пороги — прозрачные правила, которые калибруются в пилоте
по решениям руководителей (подтвердил или снял вывод).
"""
import re

from . import nlp
from . import sentiment as sentiment_mod
from . import voice as voice_mod
from .data import catalog, load

INTEREST = re.compile(r"\bхочу\b|давайте|подойд|интересн|согласн|удобно|отлично|\bхорошо\b|устраивает|оформля|беру")
HESITATE = re.compile(r"наверное|думаю|не знаю|подумаю|не уверен|\bну\b|может быть|вроде|в принципе")
NEGATIVE = re.compile(r"дорог|не нужно|не надо|плохо|не устраивает|отключ|расторг|жалоб|долго|опять|сколько можно|ужас|безобраз|не понял|не поняла|не совсем")
QWORD = re.compile(r"\bсколько\b|\bпочему\b|\bкак\b|\bесть ли\b|подскажите|\bа если\b|\bкогда\b|\bзачем\b")
DIRECTING_Q = re.compile(r"\?\s*$")
ARGUMENT = re.compile(r"потому|поэтому|выгодн|удобн|зато|дело в том|так как|то есть|прослужит|не нужно|достаточно|подойд")
CONNECT = re.compile(r"мастер|техник|подключ|визит|приед|слот")
THINKING = re.compile(r"подумаю|посоветуюсь|не сейчас|позже|перезвоню")
REFUSE = re.compile(r"не буду|не надо|откажусь|не интересно|нет,? спасибо,? не")
CONCRETE = re.compile(r"оформ|мастер|завтра|сегодня|в течение|с \d{1,2} до \d{1,2}|перерасч|проверю|перезвоню|приоритет|заявк\w* \d")
JUSTIFY = re.compile(r"у нас (сейчас )?много|все заняты|не от нас|это не к нам|такие правила|ничего не могу|не моя|мы не виноваты|не я решаю")
MONOLOGUE_SEC = 30


def playbook() -> dict:
    return load("playbook.json")


def _f(audio, i):
    if not audio:
        return None
    feats = audio.get("features") or []
    return feats[i] if i < len(feats) else None


def turn_states(turns: list[dict], audio: dict | None) -> list[dict]:
    """Состояние и вовлечённость клиента в каждой его реплике."""
    pb = playbook()
    out = []
    feats = (audio or {}).get("features") or []
    dl = voice_mod.deltas(feats) if len(feats) == len(turns) else None
    for i, t in enumerate(turns):
        if t["role"] != "c":
            continue
        x = nlp.norm(t["text"])
        words = len(t["text"].split())
        f = _f(audio, i)
        q = "?" in t["text"] or bool(QWORD.search(x))
        interest, hes, neg = bool(INTEREST.search(x)), bool(HESITATE.search(x)), bool(NEGATIVE.search(x))
        obj = next((k for k, o in pb["objections"].items() if re.search(o["pattern"], x)), None)
        if obj == "rent" and not re.search(r"почему|нет|не ", x):
            obj = None  # вопрос «есть аренда?» — это интерес, а не возражение
        e, why = 50.0, []
        if q:
            e += 15; why.append("задаёт вопрос")
        if interest:
            e += 10; why.append("слова интереса или согласия")
        e += min(15, words)
        if hes:
            e -= 12; why.append("сомнение в словах")
        if words <= 3 and not interest and not q:
            e -= 10; why.append("короткий ответ")
        voice, vc = [], {"label": "нет данных", "level": 0, "why": [], **(dl[i] if dl else {})}
        if f:
            vc = {**voice_mod.classify(dl[i]), **dl[i]}
            if vc["level"]:
                voice.append(vc["label"] + ": " + ", ".join(vc["why"]))
            e += 8 * vc["level"] if not neg else 0  # восклицание без негатива — живой интерес
            if f.get("latency") is not None and f["latency"] >= 2.5:
                e -= 10; voice.append(f"пауза перед ответом {f['latency']:.1f} с")
            if f.get("interrupt"):
                voice.append("перебивает оператора")
        e = max(0, min(100, round(e)))
        loud = bool(f) and vc["level"] == 1
        if obj == "anger" or vc.get("angry") or (neg and not obj and (not f or loud or f.get("interrupt"))):
            state = "раздражён"
        elif obj:
            state = "возражает"
        elif hes and not interest:
            state = "сомневается" if vc["level"] != -1 else "подавлен, неуверен"
        elif interest and vc["level"] == -1:
            state = "соглашается без энтузиазма"
        elif vc["level"] == -1 and not interest:
            state = "подавлен, неуверен"
        elif interest or (q and e >= 60):
            state = "заинтересован"
        elif e < 40:
            state = "отстранён"
        else:
            state = "спокоен"
        out.append({"turn": t["id"], "index": i, "engagement": e, "state": state, "objection": obj,
                    "why": why + voice, "byVoice": bool(f), "voice": vc})
    return out


def needs(turns: list[dict]) -> list[dict]:
    pb = playbook()["needs"]
    found = {}
    for t in turns:
        if t["role"] != "c":
            continue
        x = nlp.norm(t["text"])
        for k, n in pb.items():
            if re.search(n["pattern"], x):
                found.setdefault(k, {"id": k, "label": n["label"], "turns": [], "argument": n["argument"]})["turns"].append(t["id"])
    return list(found.values())


def objections(turns: list[dict], states: list[dict]) -> list[dict]:
    """Возражения клиента и как оператор их отработал (СВАТ: присоединение, уточнение, довод, направляющий вопрос)."""
    pb = playbook()["objections"]
    res = []
    for s in states:
        if not s["objection"]:
            continue
        i = s["index"]
        reply = next((turns[j] for j in range(i + 1, len(turns)) if turns[j]["role"] == "o"), None)
        steps = {"agree": False, "ask": False, "argue": False, "lead": False}
        if reply:
            x = nlp.norm(reply["text"])
            steps["agree"] = bool(re.search(r"понима|соглас|действительно|хороший вопрос|да,|верно|конечно", x))
            steps["ask"] = bool(re.search(r"подскажите|уточните|назовите|расскажите|какой|какая|что именно|правильно ли", x))
            steps["argue"] = bool(ARGUMENT.search(x)) if s["objection"] != "anger" else bool(CONCRETE.search(x)) and not JUSTIFY.search(x)
            steps["lead"] = bool(DIRECTING_Q.search(reply["text"].strip()))
        res.append({"type": s["objection"], "label": pb[s["objection"]]["label"], "turn": s["turn"],
                    "reply": reply["id"] if reply else None, "steps": steps, "handled": sum(steps.values())})
    return res


def persuasion(found_needs: list[dict], objs: list[dict], turns: list[dict]) -> list[dict]:
    """План «как убедить» по каждому возражению: фразы по СВАТ с аргументом от потребности клиента."""
    pb = playbook()["objections"]
    cat = catalog()
    t100 = cat["tariffs"][0]
    need_arg = found_needs[0]["argument"] if found_needs else "подбираем тариф под ваши задачи"
    if len(found_needs) > 1:
        need_arg += ", а " + found_needs[1]["argument"]
    fill = {"afterPromo": f"{t100.get('afterPromo')} ₽ в месяц, при годовой оплате {t100.get('afterPromoAnnual', t100.get('afterPromo'))}", "needArg": need_arg, "promoDeadline": "30 ноября"}
    plan, seen = [], set()
    types = [o["type"] for o in objs] or (["price"] if any(n["id"] == "price" for n in found_needs) else [])
    for k in types:
        if k in seen:
            continue
        seen.add(k)
        o = pb[k]
        plan.append({"type": k, "label": o["label"], "agree": o["agree"], "ask": o["ask"],
                     "argue": o["argue"].format(**fill), "lead": o["lead"],
                     "turn": next((x["turn"] for x in objs if x["type"] == k), None)})
    return plan


def outcome(turns: list[dict]) -> dict:
    """Итог звонка для бизнеса."""
    last_c = [nlp.norm(t["text"]) for t in turns if t["role"] == "c"][-4:]
    op_txt = [nlp.norm(t["text"]) for t in turns if t["role"] == "o"]
    has_slot = any(nlp.SPECIFIC_TIME.search(x) and CONNECT.search(x) for x in op_txt)
    agreed = any(INTEREST.search(x) for x in last_c + [nlp.norm(t["text"]) for t in turns if t["role"] == "c"][-8:])
    if any(REFUSE.search(x) for x in last_c):
        return {"code": "refused", "label": "Отказ"}
    if any(THINKING.search(x) for x in last_c):
        return {"code": "thinking", "label": "Клиент думает: нужен повторный контакт"}
    resolved = any(re.search(r"готово|перенес[её]н|переоформля|оформлю заявку|заявк\w* оформлен|визит перенес", x) for x in op_txt[-3:])
    if has_slot and agreed:
        return {"code": "connect", "label": "Подключение назначено"}
    if resolved:
        return {"code": "resolved", "label": "Обращение обработано: заявка оформлена или условия изменены"}
    if agreed:
        return {"code": "agreed", "label": "Клиент согласен, дата не зафиксирована"}
    return {"code": "unknown", "label": "Итог не ясен"}


def call_dynamics(turns: list[dict], states: list[dict], audio: dict | None) -> dict:
    """Кто говорит, длинные монологи оператора, где падает вовлечённость."""
    if audio and audio.get("features"):
        dur = [(f["end"] - f["start"]) for f in audio["features"]]
        talk = audio.get("talk") or {}
        share = round(talk.get("c", 0) / max(1, talk.get("c", 0) + talk.get("o", 0)) * 100)
    else:
        dur = [len(t["text"].split()) / 2.3 for t in turns]  # ~2,3 слова в секунду
        cw = sum(len(t["text"].split()) for t in turns if t["role"] == "c")
        share = round(cw / max(1, sum(len(t["text"].split()) for t in turns)) * 100)
    mono = [{"turn": turns[i]["id"], "sec": round(d)} for i, d in enumerate(dur) if turns[i]["role"] == "o" and d >= MONOLOGUE_SEC]
    drops = []
    for a, b in zip(states, states[1:]):
        if b["engagement"] - a["engagement"] <= -20:
            op_between = [turns[j]["id"] for j in range(a["index"] + 1, b["index"]) if turns[j]["role"] == "o"]
            drops.append({"from": a["turn"], "to": b["turn"], "delta": b["engagement"] - a["engagement"], "after": op_between})
    half = len(states) // 2
    trend = (round(sum(s["engagement"] for s in states[half:]) / max(1, len(states) - half)
                   - sum(s["engagement"] for s in states[:half]) / max(1, half)) if len(states) >= 4 else 0)
    return {"clientShare": share, "monologues": mono, "drops": drops, "trend": trend,
            "backchannels": (audio or {}).get("backchannels", {}).get("c")}


def analyze(turns: list[dict], audio: dict | None = None) -> dict:
    states = turn_states(turns, audio)
    found = needs(turns)
    objs = objections(turns, states)
    dyn = call_dynamics(turns, states, audio)
    out = outcome(turns)
    idx = round(sum(s["engagement"] for s in states) / len(states)) if states else None
    risks, actions = [], []
    rp = {r["when"]: r["action"] for r in playbook()["retention"]}
    price_sensitive = any(n["id"] == "price" for n in found) or any(o["type"] == "price" for o in objs)
    if price_sensitive and out["code"] in ("connect", "agreed"):
        risks.append("Клиент чувствителен к цене: риск отказа, когда закончится акция.")
        actions.append(rp["promo_price_sensitive"])
    if any(n["id"] == "equipment" for n in found) and re.search(r"свой|с собой|собой", " ".join(nlp.norm(t["text"]) for t in turns if t["role"] == "c")):
        actions.append(rp["own_router"])
    if dyn["monologues"]:
        risks.append(f"Монологи оператора дольше {MONOLOGUE_SEC} с: {', '.join(m['turn'] + ' (' + str(m['sec']) + ' с)' for m in dyn['monologues'])}. Клиент в это время молчит.")
        actions.append(rp["low_engagement"])
    if out["code"] == "thinking":
        actions.append(rp["thinking"])
    if any(s["state"] == "соглашается без энтузиазма" for s in states):
        risks.append("Согласие прозвучало тише обычного: возможна уступка, а не решение.")
        actions.append(rp["quiet_agree"])
    if any(o["type"] == "cancel" for o in objs):
        actions.append(rp["cancel"])
    weak = [o for o in objs if o["handled"] < 3]
    if weak:
        risks.append("Возражения отработаны не полностью: " + ", ".join(f"{o['label']} ({o['turn']})" for o in weak) + ".")
    tone = sentiment_mod.analyze(turns)
    by_turn = {r["turn"]: r for r in tone["turns"]}
    for st in states:
        if st["turn"] in by_turn:
            st["tone"] = {k: by_turn[st["turn"]][k] for k in ("label", "score", "confidence")}
    if tone["trend"] == "ухудшилось" and tone["worst"]:
        risks.append(f"Настрой клиента по словам ухудшился к концу разговора, самый негативный момент — {tone['worst']['turn']}.")
    goal = "; ".join(n["label"].lower() for n in found) or "не прозвучало явно"
    feats = (audio or {}).get("features") or []
    op = voice_mod.operator_evenness(feats, voice_mod.deltas(feats), None) if len(feats) == len(turns) else {"observed": False}
    if op.get("observed"):
        op["spikeTurns"] = [turns[i]["id"] for i in op["spikes"]]
        op["dropTurns"] = [turns[i]["id"] for i in op["drops"]]
        op["angryTurns"] = [turns[i]["id"] for i in op.get("angry", [])]
    return {"engagement": idx, "states": states, "mood": voice_mod.dialog_mood(states), "sentiment": tone, "operatorVoice": op, "needs": found, "goal": goal, "objections": objs,
            "persuasion": persuasion(found, objs, turns), "dynamics": dyn, "outcome": out,
            "risks": risks, "actions": actions, "byVoice": bool(audio and audio.get("features"))}

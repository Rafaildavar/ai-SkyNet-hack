"""Мета-агент: собирает выводы субагентов в итоговый разбор.

Вердикты и баллы считают NLP-правила и ML (воспроизводимо). LLM, если подключена, только определяет
тему обращения и суть диалога.

Режимы:
  local  — только NLP/ML-субагенты (правила, факты, тема). Работает без интернета и без LLM.
  llm    — только LLM-субагент.
  hybrid — правила и тема + LLM, которой правила передаются как контекст.

Правило арбитража: вывод правила с binding=True (опирается на порядок реплик, суммы, номера) нельзя
перевернуть LLM. LLM добавляет смысловые критерии, объяснения и примеры фраз. Если субагент
недоступен, мета-агент не гадает: помечает «нужна проверка» и пишет, что не оценивалось.
"""
from . import client, competency, llm, nlp, rules, script, topics
from .data import crit_map, topics_week

VERDICTS = {"miss", "partial", "check", "ok"}
CONF = {"высокая", "средняя", "низкая"}
SEMANTIC = {"C2", "C7"}
TOPIC_MIN_CONFIDENCE = 0.3


def ground(raw: list[dict], turns: list[dict], source: str) -> tuple[list[dict], int]:
    """Проверка опоры: ссылки на несуществующие реплики отбрасываются, вывод без единой реплики
    становится «нужна проверка», критерии вне чек-листа отбрасываются."""
    ids = {t["id"] for t in turns}
    cm = crit_map()
    out, off = [], 0
    for f in raw:
        if not isinstance(f, dict) or f.get("criterion") not in cm:
            off += 1
            continue
        ev = [str(x) for x in f.get("evidence", []) if str(x) in ids]
        cx = [str(x) for x in f.get("context", []) if str(x) in ids and str(x) not in ev]
        dropped = len(f.get("evidence", [])) + len(f.get("context", [])) - len(ev) - len(cx)
        verdict = f.get("verdict") if f.get("verdict") in VERDICTS else "check"
        conf = f.get("confidence") if f.get("confidence") in CONF else "средняя"
        no_basis = not ev
        if no_basis:
            verdict, conf = "check", "низкая"
        out.append({**f, "evidence": ev, "context": cx, "verdict": verdict, "confidence": conf, "noBasis": no_basis,
                    "dropped": dropped, "source": f.get("source", source), "binding": bool(f.get("binding")),
                    "title": str(f.get("title") or "Без названия"), "reasoning": str(f.get("reasoning") or ""),
                    "suggestion": str(f.get("suggestion") or ""), "betterPhrase": str(f.get("betterPhrase") or "")})
    return out, off


# ---------- узлы разбора: их вызывает и analyze() по порядку, и граф LangGraph (signal_review/graph.py) ----------

def node_facts(turns: list[dict]) -> dict:
    """Факты C3–C5: NLP-правила, проверка опоры на реплики."""
    raw, _facts = rules.run(turns)
    findings, _ = ground(raw, turns, "правило")
    return {"findings": findings}


def node_topic(turns: list[dict], mode: str) -> dict:
    """Тема: ML-классификатор; в режиме hybrid — LLM (запасной вариант — ML). Вердиктов LLM не ставит."""
    topic_list = topics_week()["topics"]
    notes = []
    tp = topics.predict(turns)
    topic, conf, src = tp["topic"], tp["confidence"], tp["model"]
    about, mode_used = None, "local"
    if mode in ("llm", "hybrid"):
        if not llm.configured():
            notes.append("LLM не настроена: тема определена ML-классификатором.")
        else:
            try:
                res = llm.topic(turns, topic_list)
                if res.get("topic") in topic_list:
                    ml = (topic, conf)
                    topic, conf, src = res["topic"], res.get("confidence"), "LLM"
                    if ml[0] != topic:
                        notes.append(f"ML-классификатор предлагал «{ml[0]}» ({ml[1]}), LLM — «{topic}».")
                about = str(res.get("about") or "") or None
                mode_used = "hybrid"
            except Exception as e:  # сеть, лимиты, не-JSON
                notes.append(f"LLM недоступна ({e}): тема определена ML-классификатором.")
    if conf is not None and conf < TOPIC_MIN_CONFIDENCE:
        notes.append(f"Тема определена неуверенно ({conf}): проверьте её.")
    return {"topic": {"topic": topic, "confidence": conf, "model": src, "about": about, "mode": mode_used}, "notes": notes}


def sure_topic(t: dict) -> str | None:
    return t["topic"] if (t["confidence"] is None or t["confidence"] >= TOPIC_MIN_CONFIDENCE) else None


def node_client(turns: list[dict], audio: dict | None) -> dict:
    """Клиент: что хочет, состояние и вовлечённость (голос + слова), возражения, как убедить, риски."""
    return {"client": client.analyze(turns, audio)}


def node_script(turns: list[dict], cl: dict, t: dict) -> dict:
    """Скрипт S1–S9 с репликами-основаниями."""
    return {"steps": script.run(turns, nlp.extract(turns), cl["objections"], sure_topic(t), cl["needs"])}


def node_competency(turns: list[dict], steps: list[dict], cl: dict, findings: list[dict], audio: dict | None, t: dict) -> dict:
    """Компетенции K1–K12 по чек-листу жюри (1–7) и профит."""
    return {"comp": competency.run(turns, steps, cl, findings, audio, sure_topic(t))}


def node_assemble(mode: str, t: dict, notes: list[str], findings: list[dict], cl: dict, steps: list[dict], comp: dict, audio: dict | None) -> dict:
    """Итоговый разбор: сводка, номера выводов, заметки, единый формат ответа API."""
    notes = list(notes)
    bad = [f for f in findings if f["verdict"] in ("miss", "partial")]
    summary = (f"Найдено замечаний: {len(bad)}. " + "; ".join(sorted({f['title'] for f in bad}))[:400]) if bad else "Замечаний не найдено."
    for i, f in enumerate(findings, 1):
        f["id"] = f"F{i}"
    if t.get("about"):
        cl["goalLLM"] = t["about"]
    if not cl["byVoice"]:
        notes.append("Состояние клиента оценено только по тексту: для оценки по голосу загрузите запись.")
    conf = t["confidence"]
    return {"mode": t["mode"], "requestedMode": mode, "topic": t["topic"], "topicConfidence": conf, "topicModel": t["model"],
            "topicUncertain": conf is not None and conf < TOPIC_MIN_CONFIDENCE,
            "summary": summary, "findings": findings, "notes": notes, "llmModel": llm.model_name() if t["mode"] == "hybrid" else None,
            "client": cl, "script": {"steps": steps, **script.completion(steps)}, "competencies": comp,
            "audio": {k: audio[k] for k in ("duration", "stereo", "asr", "talk", "notes") if k in audio} if audio else None}


def analyze(dialog: dict, mode: str = "local") -> dict:
    """Разбор звонка: узлы по порядку (тот же путь, что граф LangGraph, без зависимостей)."""
    turns, audio = dialog["turns"], dialog.get("audio")
    t = node_topic(turns, mode)
    facts = node_facts(turns)
    cl = node_client(turns, audio)["client"]
    steps = node_script(turns, cl, t["topic"])["steps"]
    comp = node_competency(turns, steps, cl, facts["findings"], audio, t["topic"])["comp"]
    return node_assemble(mode, t["topic"], t["notes"], facts["findings"], cl, steps, comp, audio)

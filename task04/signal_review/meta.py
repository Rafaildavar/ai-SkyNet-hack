"""Мета-агент: собирает выводы субагентов в итоговый разбор.

Режимы:
  local  — только NLP/ML-субагенты (правила, факты, тема). Работает без интернета и без LLM.
  llm    — только LLM-субагент.
  hybrid — правила и тема + LLM, которой правила передаются как контекст.

Правило арбитража: вывод правила с binding=True (опирается на порядок реплик, суммы, номера) нельзя
перевернуть LLM. LLM добавляет смысловые критерии, объяснения и примеры фраз. Если субагент
недоступен, мета-агент не гадает: помечает «нужна проверка» и пишет, что не оценивалось.
"""
from . import llm, rules, topics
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


def arbitrate(rule_f: list[dict], llm_f: list[dict]) -> tuple[list[dict], int]:
    by_crit = {}
    for f in rule_f:
        by_crit.setdefault(f["criterion"], []).append(f)
    final, conflicts = list(rule_f), 0
    for f in llm_f:
        mine = by_crit.get(f["criterion"], [])
        hard = [r for r in mine if r["binding"] and r["verdict"] != "check"]
        if hard:
            if any(r["verdict"] != f["verdict"] for r in hard):
                conflicts += 1
            for r in hard:  # LLM обогащает вывод правила, но не меняет вердикт
                r["suggestion"] = r["suggestion"] or f["suggestion"]
                r["betterPhrase"] = r["betterPhrase"] or f["betterPhrase"]
                r["source"] = "правило + LLM"
            continue
        if mine and all(r["verdict"] == "check" for r in mine):
            final = [x for x in final if x not in mine]  # правило не уверено, решает смысловая проверка
        final.append({**f, "source": "LLM"})
    return final, conflicts


def analyze(dialog: dict, mode: str = "local") -> dict:
    turns = dialog["turns"]
    topic_list = topics_week()["topics"]
    notes = []
    tp = topics.predict(turns)
    topic, topic_conf, topic_src = tp["topic"], tp["confidence"], tp["model"]

    rule_f, llm_f, summary, conflicts = [], [], "", 0
    if mode in ("local", "hybrid"):
        raw, _facts = rules.run(turns)
        rule_f, _ = ground(raw, turns, "правило")
    if mode in ("llm", "hybrid"):
        if not llm.configured():
            notes.append("LLM не настроена: разбор выполнен только локальными субагентами.")
            mode_used = "local"
            if not rule_f:
                raw, _ = rules.run(turns)
                rule_f, _ = ground(raw, turns, "правило")
        else:
            try:
                res = llm.analyze(turns, topic_list, rule_f if mode == "hybrid" else None)
                llm_f, off = ground(res.get("findings", []), turns, "LLM")
                if off:
                    notes.append(f"Отброшено выводов LLM вне критериев: {off}.")
                summary = str(res.get("summary", ""))
                if mode == "llm" and res.get("topic") in topic_list:
                    topic, topic_conf, topic_src = res["topic"], None, "LLM"
            except Exception as e:  # сеть, лимиты, не-JSON
                notes.append(f"LLM недоступна ({e}). Показан разбор локальных субагентов.")
                if not rule_f:
                    raw, _ = rules.run(turns)
                    rule_f, _ = ground(raw, turns, "правило")
    mode_used = mode if (mode == "local" or llm_f) else "local"

    if mode_used == "hybrid":
        findings, conflicts = arbitrate(rule_f, llm_f)
        if conflicts:
            notes.append(f"LLM спорила с фактами правил в {conflicts} выводах: оставлены вердикты правил.")
    elif mode_used == "llm":
        findings = llm_f
    else:
        findings = rule_f
        notes.append("Смысловые критерии (C2 выявление потребности, C7 тон) без LLM оцениваются только в явных случаях.")

    if topic_conf is not None and topic_conf < TOPIC_MIN_CONFIDENCE:
        notes.append(f"Тема определена неуверенно ({topic_conf}): проверьте её.")
    if not summary:
        bad = [f for f in findings if f["verdict"] in ("miss", "partial")]
        summary = (f"Найдено замечаний: {len(bad)}. " + "; ".join(sorted({f['title'] for f in bad}))[:400]) if bad else "Замечаний не найдено."
    for i, f in enumerate(findings, 1):
        f["id"] = f"F{i}"
    return {"mode": mode_used, "requestedMode": mode, "topic": topic, "topicConfidence": topic_conf, "topicModel": topic_src,
            "topicUncertain": topic_conf is not None and topic_conf < TOPIC_MIN_CONFIDENCE,
            "summary": summary, "findings": findings, "notes": notes, "llmModel": llm.model_name() if llm_f else None}

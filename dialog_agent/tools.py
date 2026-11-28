"""Инструменты чтения. Область профиля и источник результата устанавливает сервер."""
import re
from dataclasses import dataclass
from pathlib import Path

from training_service.courses import COURSES, CRITERIA

ROOT = Path(__file__).resolve().parents[1]
VERDICT = {"ok": "выполнено", "partial": "частично", "miss": "пропуск"}
STATUS = {"reviewed": "разбор сохранён", "pending": "на проверке", "clean": "без ошибок"}
ACTIONS = {"confirm": "подтвердил замечание", "edit": "уточнил замечание", "dismiss": "снял замечание"}
STEP = {"done": "зачтено", "ready": "доступно", "review": "на проверке", "retry": "пересдача", "locked": "откроется позже"}


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    text: str
    route: str
    turns: tuple = ()
    note: str = ""  # Комментарий руководителя остаётся на сервере и в интерфейсе.


def words(text):
    return {w[:5] for w in re.findall(r"[а-яёa-z0-9]+", text.lower().replace("ё", "е")) if len(w) > 2}


def rank(sources, query):
    terms = words(query)
    def relevance(s):
        return 3 * len(terms & words(s.title)) + len(terms & words(s.text))
    return sorted(sources, key=relevance, reverse=True)


def guide(query):
    files = [("guide", ROOT / "training_service/README.md", "home")]
    for key, filename in [("script", "simplified-call-script.md"), ("checklist", "call-quality-checklist.md"), ("playbook", "sales-playbook.md"), ("literature", "sales-literature.md")]:
        path = ROOT / "materials" / filename
        if path.is_file():
            files.append((key, path, "material/" + key))
    sources = [Source("grading", "Как рассчитывается итоговая оценка по критериям",
                      "Код берёт худший вердикт по каждому затронутому критерию, учитывает его вес и переводит результат в баллы из 100. "
                      "Полное выполнение даёт весь вес, частичное — половину, пропуск — ноль. После решения руководителя итог пересчитывается.", "history")]
    for key, path, route in files:
        if key != "guide":
            sections = re.split(r"(?m)^#{1,3} (.+)$", path.read_text(encoding="utf-8"))
            for i, (heading, body) in enumerate(zip(sections[1::2], sections[2::2])):
                body = body.strip().replace("**", "")
                if body and not body.startswith("ФИО"):
                    sources.append(Source(f"{key}.{i}", heading.strip(), body[:2500], route))
            continue
        title = ""
        for i, paragraph in enumerate(re.split(r"\n\s*\n", path.read_text(encoding="utf-8"))):
            if paragraph.startswith("#"):
                title = paragraph.strip("# ")
            elif title and not paragraph.startswith("```"):
                sources.append(Source(f"{key}.{i}", title, paragraph.strip()[:2500], route))
    # В открытой методике точное название компетенции важнее общих слов вопроса.
    matching_sections = [s for s in sources if not s.id.startswith("guide.") and s.id != "grading"
                         and words(s.title) and words(s.title) <= words(query)]
    ordered = rank(matching_sections, query) + [s for s in rank(sources, query) if s not in matching_sections]
    # Просят книги — сначала список литературы, затем остальная методика по теме вопроса.
    if re.search(r"книг|литератур|почитать", query, re.I):
        ordered = [s for s in ordered if s.id.startswith("literature.")] + [s for s in ordered if not s.id.startswith("literature.")]
    return ordered[:5]


def courses(query):
    trainer = re.search(r"тренаж[её]р|тренировочн.{0,5} диалог", query, re.I)
    quiz = re.search(r"тест|зач[её]тн.{0,5} кейс", query, re.I)
    kind = "trainer" if trainer and not quiz else "quiz" if quiz and not trainer else None
    cards = [Source("course." + k, c["title"], f'{("Тренажёр" if c["kind"] == "trainer" else "Тест")} «{c["title"]}» · {c["minutes"]} мин. {c["description"]}',
                    c["kind"]) for k, c in COURSES.items() if not kind or c["kind"] == kind]
    return rank(cards, query)


def criteria(query):
    cards = []
    for k, (name, weight) in CRITERIA.items():
        tips = dict.fromkeys(s["advice"] for c in COURSES.values() for s in c["steps"] if s["criterion"] == k)
        cards.append(Source(k, f"{k} · {name}", f"{k} — {name}. Вес критерия — {weight}. " + " ".join(tips), "trainer"))
    codes = re.findall(r"\b[CС][1-7]\b", query.upper().replace("С", "C"))
    return [c for c in cards if c.id in codes] or rank(cards, query)


def progress(store, person, query):
    attempts = [a for a in store.list() if a["person"] == person]
    cards = []
    if hasattr(store, "programs"):
        for p in store.programs():
            if p["person"] != person or p["closed"]:
                continue
            steps = ". ".join(f'{s["title"]} — {STEP[s["state"]]}' for s in p["steps"])
            cards.append(Source(f'program.{p["id"]}', p["title"], f'{p["title"]}. Срок {p["due"]}. {steps}', "program"))
    if hasattr(store, "skills") and re.search("навык|повтор|практик", query, re.I):
        for s in store.skills(person, attempts):
            if s["count"] or s["source"]:
                cards.append(Source("skill." + s["code"], s["title"],
                                    f'{s["code"]} · {s["title"]}. Выполнено: {s["count"]}. Следующее повторение: {s["due"] or "доступно сейчас"}.',
                                    "skill/" + s["code"]))
    journal = [f'{COURSES[a["course"]]["title"]} — {a["score"]}/100, {STATUS[a["status"]]} ({a["created"][:10]}).'
               for a in attempts[:10]]
    cards.append(Source("history", "Мои попытки", f"Завершено попыток: {len(attempts)}. " + " ".join(journal), "history"))
    return rank(cards, query)[:5]


def finding_sources(analysis, review, route):
    turns = {t["id"]: t for t in analysis["turns"]}
    decisions = {d["id"]: d for d in (review or {}).get("decisions", [])}
    cards = []
    for f in analysis["findings"]:
        decision = decisions.get(f["id"], {})
        refs = tuple(dict.fromkeys(t for t in [*f["evidence"], decision.get("turn")] if t in turns))
        if not refs:
            continue
        focus = decision.get("turn") if decision.get("turn") in refs else refs[-1]
        quote = turns[focus]
        status = decision.get("verdict", f["verdict"])
        action = ACTIONS.get(decision.get("action"))
        title = f'{f["criterion"]} · {f["title"]} · {focus}'
        summary = f'{title} — {VERDICT[status]}.'
        if action:
            summary += f" Руководитель {action}."
        context = [f'{t} · {turns[t]["role"]}: «{turns[t]["text"]}»' for t in refs if t != focus]
        if context:
            summary += "\n" + "\n".join(context) + "\n"
        summary += f'\n{quote["role"]}, {focus}: «{quote["text"]}»'
        annotated = decision.get("coaching") or f
        if decision.get("action") != "dismiss":
            summary += f'\n\n{annotated["advice"]}\nНапример: «{annotated["example"]}»'
        checks = [f'{c["label"]}: {c["answer"]} (ожидалось {c["expected"]})' for c in f.get("checks", []) if c["verdict"] != "ok"]
        if checks and status != "ok":
            summary += " Проверка полей: " + ". ".join(checks) + "."
        cards.append((status, Source(f["id"], title, summary, route, refs, decision.get("comment", ""))))
    cards.sort(key=lambda pair: {"miss": 0, "partial": 1, "ok": 2}[pair[0]])
    return [s for _, s in cards]


def result_sources(attempt, skill, route):
    if skill:
        finding = dict(skill, id="F1", evidence=[t["id"] for t in skill["turns"]])
        return finding_sources(dict(findings=[finding], turns=skill["turns"]), None, route)
    if not attempt:
        return []
    analysis = attempt["analysis"]
    findings = finding_sources(analysis, attempt["review"], route)
    summary = f'Оценка по правилам — {analysis["score"]}/100. '
    if attempt["review"]:
        summary += f'После решения руководителя — {attempt["score"]}/100.'
    else:
        summary += f'Статус попытки — {STATUS[attempt["status"]]}.'
    return findings + [Source("score", "Оценка попытки", summary, route)]

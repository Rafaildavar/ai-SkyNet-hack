"""Один ход диалога: выбор инструмента → чтение → ответ → проверка источников."""
import re
from functools import lru_cache
from typing import TypedDict

from . import prompts, tools
from .provider import ModelError

TOOLS = {"guide", "courses", "criteria", "progress", "exercise", "result", "handoff", "outside", "clarify"}
FIXED = {
    "clarify": "Что именно разобрать: задание, критерий или вашу попытку? Для разбора ошибки откройте результат в «Моих попытках».",
    "outside": "Я помогаю с обучением в SkyNet Signal. Какой раздел платформы или учебную ситуацию вы хотите разобрать?",
    "handoff": "Обратитесь к своему руководителю и укажите название попытки и номер реплики. Руководитель может открыть её в «Журнале команды» и принять решение по замечанию.",
}
NEED_RESULT = "Откройте завершённую попытку в «Моих попытках» и задайте вопрос в её разборе. Так я смогу сослаться на ваш ответ и показать пример фразы."
REF = re.compile(r"(?<!\w)[TТ]\d+\b", re.I)
CRITERION = re.compile(r"\b[CС][1-7]\b", re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
SALES = r"книг|литератур|продаж|продава|продать|стил[ьяе]|возражен|литератур|почитать|изучить|материал|методичк|сват|аргумент|удержа|потребност|раздраж|злой|агресс|груб|успоко|приветств|презентац|эмпати|убед|скрипт|чек.?лист|дорого"
RULES = [
    ("handoff", r"передай.{0,20}(человек|руководител)|позови|хочу.{0,12}(человек|руководител)|измени.{0,12}(оценк|балл)|сними.{0,12}замечан"),
    ("result", r"мо[яйиюе].{0,12}(ошиб|балл|оценк|ответ)|разбор.{0,8}попыт|почему.{0,15}(балл|сниз|пропуск|частич)|как.{0,12}(лучше|ответить)|другую фразу|реплик[ауе]|ошибк"),
    ("progress", r"подтян|улучш|прокача|слаб.{0,12}мест|над чем.{0,12}работ|что.{0,10}(учить|пройти|делать дальше)"),
    ("guide", SALES),
    ("progress", r"мои попытки|мой прогресс|мо[ияей].{0,12}(программ|назнач|срок|попыт)|сколько.{0,14}попыт|следующ.{0,12}(шаг|задани|повтор)|что.{0,10}(дальше|назначено)"),
    ("criteria", r"критери|вес|\b[cс][1-7]\b"),
    ("courses", r"тренаж[ёе]р|каталог|какие.{0,15}(тест|курс|сценари)|длительност|сколько минут"),
    ("guide", r"платформ|академи|обучени|зач[её]т|руководител|провер|журнал|тест|интерфейс|пересда|оценк|методик|скрипт|чек-лист|сохран|профил|аттестац|адаптац|профилактик|балл|навык"),
]


class State(TypedDict, total=False):
    question: str
    history: list
    page: str
    store: object
    person: str
    model: object
    attempt: dict
    skill: dict
    route: str
    exercise: object
    private: bool
    tool: str
    query: str
    sources: list
    draft: dict
    mode: str
    reason: str
    result: dict


def local_plan(s):
    question = s["question"].lower()
    if s["history"] and not (REF.search(question) or CRITERION.search(question)) and re.fullmatch(
            r"(а |и )?(ещ[её].{0,35}|подробнее.{0,20}|поясни(те)?.{0,15}|можно (короче|иначе)|другими словами)[?.! ]*", question):
        last = s["history"][-1]
        return last["tool"], last["query"][-300:] + " " + question
    if (s["attempt"] or s["skill"]) and (REF.search(question) or CRITERION.search(question) or
            re.search("балл|оценк|замечани|вердикт|удачн|получил|фраз|пример|не так|ошиб|неправ|надо было|правильн|лучше|исправ|почему|иначе|по-другому|что я|где я", question)):
        if not re.search("измени|сними|передай", question):
            return "result", question
    if s.get("exercise") and re.search("задани|вопрос|ответ|услови|шаг|сделать|заполн|выбр|здесь", question):
        return "exercise", question
    if (s["page"] == "program" and re.search("программ|срок|назнач|следующ|мой|меня", question)) or re.search(
            "у меня.{0,24}(программ|назнач)|какой.{0,10}срок.{0,15}(назнач|обуч)", question):
        return "progress", question
    if re.search("сколько.{0,40}попыт|количеств.{0,24}попыт", question):
        return "progress", question
    if re.search("рассчит|рассчиты|считает|считают|начисл", question) and re.search("оценк|балл", question):
        return "guide", question
    for tool, pattern in RULES:
        if re.search(pattern, question):
            return tool, question
    if s["history"] and re.search("ещ[её]|подробнее|почему|пример|поясни|снова|иначе|короче|об этом|другими", question):
        last = s["history"][-1]
        return last["tool"], last["query"] + " " + question
    if question.strip(" ?.!") in {"почему", "помоги", "привет", "что делать", "не понял", "объясни", "поясни"} or (
            len(question.split()) <= 6 and re.search(r"\bэто\b|\bэтим\b|\bтут\b|\bздесь\b", question)):
        return "clarify", question
    # Прежде чем отказать, ищем ответ в методике: вопрос о работе продавца без ключевых слов всё равно может в ней быть.
    from .tools import guide as _guide, words as _words
    best = _guide(question)[:1]
    if best and len(_words(question) & (_words(best[0].title) | _words(best[0].text))) >= 2:
        return "guide", question
    return "outside", question


def conversation(s):
    return dict(question=s["question"], page=s["page"], hasResult=bool(s["attempt"] or s["skill"]),
                activeExercise=bool(s.get("exercise")), history=s["history"])


def plan(s):
    tool, query = local_plan(s)
    local = dict(tool=tool, query=query[-480:], mode="local", reason="")
    if s["private"] or not s["model"].key:
        return local | {"reason": "Закрытый контекст звонка" if s["private"] else "Модель отключена"}
    question = s["question"].lower()
    if tool == "result" and not (s["attempt"] or s["skill"]) and re.search("у меня|мо[йяиюе]|почему.{0,15}пропуск", question):
        return local | {"reason": "Нужна открытая попытка"}
    if tool == "exercise" and re.search("что.{0,24}(сделать|спрашивает|заполнить|требуется)", question):
        return local | {"reason": "Текущий вопрос из задания"}
    if tool == "clarify":
        return local | {"reason": "Уточняющий вопрос"}
    # Для однозначного запроса хватает одного обращения к LLM: источник определяется приложением.
    # Вопросы о продажах сразу идут в методичку — так ход тратит один запрос к провайдеру и реже упирается в лимит (HTTP 429).
    scoring = tool == "guide" and re.search("рассчит|рассчиты|считает|считают|начисл", question)
    sales = tool == "guide" and re.search(SALES, question)
    if scoring or sales or (tool == "criteria" and CRITERION.search(question)):
        return local | {"mode": "llm"}
    try:
        raw = s["model"].chat(prompts.PLAN, conversation(s))
        if not isinstance(raw.get("tool"), str) or raw["tool"] not in TOOLS or not isinstance(raw.get("query"), str):
            raise ModelError("некорректный выбор источника")
        return dict(tool=raw["tool"], query=raw["query"][:320], mode="llm", reason="")
    except ModelError as exc:
        return local | {"reason": str(exc)}


def retrieve(s):
    tool, query = s["tool"], (s["question"] + " " + s["query"])
    if tool == "exercise":
        sources = [s["exercise"]] if s.get("exercise") else []
    elif tool == "progress":
        sources = tools.progress(s["store"], s["person"], query)
    elif tool == "result":
        sources = tools.result_sources(s["attempt"], s["skill"], s["route"])
        refs = {r.upper().replace("Т", "T") for r in (REF.findall(s["question"]) or REF.findall(s["query"]))}
        if refs:
            sources = [src for src in sources if refs <= set(src.turns)]
        elif re.search("балл|оценк|сч[её]т", query, re.I):
            sources.sort(key=lambda src: src.id != "score")
        else:
            code = CRITERION.search(query)
            if code:
                sources = [src for src in sources if code[0].upper().replace("С", "C") in src.title]
    elif tool in {"guide", "courses", "criteria"}:
        sources = getattr(tools, tool)(s["question"] if tool == "courses" and re.search("тренаж[ёе]р|тест", s["question"], re.I) else query)
    else:
        sources = []
    return {"sources": sources}


def compose(s):
    if s["mode"] == "local" or not s["sources"]:
        return {"draft": {}}
    sources = [{"id": src.id, "title": src.title, "text": src.text, "turns": src.turns} for src in s["sources"]]
    try:
        draft = s["model"].chat(prompts.ANSWER, conversation(s) | dict(tool=s["tool"], sources=sources))
        return {"draft": draft}
    except ModelError as exc:
        return {"draft": {}, "mode": "local", "reason": str(exc)}


def permitted(text, sources):
    facts = " ".join(src.text + " " + src.title for src in sources)
    refs = {ref for src in sources for ref in src.turns}
    return (isinstance(text, str) and len(text) <= 1800 and
            all(r.upper().replace("Т", "T") in refs for r in REF.findall(text)) and
            set(NUMBER.findall(text)) <= set(NUMBER.findall(facts)) and
            not re.search(r"https?://|www\.", text, re.I))


def verify(s):
    tool, mode, reason = s["tool"], s["mode"], s["reason"]
    lookup = {src.id: src for src in s["sources"]}
    selected = list(lookup.values())[:1]
    if tool == "courses":
        selected = list(lookup.values())[:6]
    text = FIXED.get(tool, "")
    if tool == "result" and not lookup:
        text = ("В этом разборе нет вывода с такой ссылкой. Уточните номер реплики или критерий."
                if s["attempt"] or s["skill"] else NEED_RESULT)
    if lookup and mode == "llm":
        draft = s["draft"]
        ids = draft.get("sources")
        if isinstance(ids, list) and 0 < len(ids) <= 7 and all(isinstance(k, str) and k in lookup for k in ids):
            cited = list(dict.fromkeys(ids))
            cards = [lookup[k] for k in cited]
            answer = draft.get("answer")
            example = draft.get("example", "")
            if permitted(answer, cards) and permitted(example, cards) and answer.strip():
                selected = cards
                if tool == "result":
                    text = "\n\n".join(c.text for c in cards)
                    # Официальный результат и персональное решение отображаются дословно.
                    # Свободное пояснение помогает с общением, но не объявляет оценок.
                    grading = r"выполн|пропуск|частичн|балл|оценк|вердикт|руководител|снят|подтвержд|зач[её]т"
                    if (any(c.turns for c in cards) and not any("снял замечание" in c.text for c in cards)
                            and len(answer.strip()) > 24 and not re.search(grading, answer, re.I)):
                        text = answer.strip() + "\n\n" + text
                    if example.strip() and all("снял замечание" not in c.text for c in cards):
                        text += "\n\nЕщё один вариант: «" + example.strip(" «»") + "»"
                else:
                    text = answer.strip()
            else:
                mode, reason = "local", "текст модели не прошёл проверку"
        elif tool != "result" and ids == [] and permitted(draft.get("answer"), []) and draft["answer"].strip().endswith("?"):
            selected, text = [], draft["answer"].strip()
        else:
            mode, reason = "local", "неверные ссылки модели"
    if not text:
        text = "\n\n".join(c.text for c in selected) or FIXED["clarify"]
    for c in selected:
        if c.note:
            text += "\n\nКомментарий руководителя: " + c.note
    citations = [dict(id=c.id, title=c.title, route=c.route, turns=list(c.turns)) for c in selected]
    if tool in {"guide", "criteria", "courses", "exercise"}:
        for citation, source in zip(citations, selected):
            citation["excerpt"] = source.text
    return {"result": dict(answer=text, sources=citations, tool=tool, mode=mode, reason=reason)}


NODES = (("plan", plan), ("retrieve", retrieve), ("compose", compose), ("verify", verify))


@lru_cache(maxsize=1)
def build():
    try:
        from langgraph.graph import END, START, StateGraph
    except ModuleNotFoundError as exc:
        if exc.name != "langgraph":
            raise
        return None
    builder = StateGraph(State)
    previous = START
    for name, node in NODES:
        builder.add_node(name, node)
        builder.add_edge(previous, name)
        previous = name
    builder.add_edge(previous, END)
    return builder.compile()


def run(state):
    graph = build()
    if graph is not None:
        from langsmith import tracing_context
        with tracing_context(enabled=False):
            return graph.invoke(state)
    for _, node in NODES:
        state = state | node(state)
    return state

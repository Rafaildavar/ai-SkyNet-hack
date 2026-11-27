"""Агентная система разбора звонка как граф LangGraph (+ трассировка Langfuse, если заданы ключи).

    audio? ─▶ topic ─▶ facts ─▶ client ─▶ script ─▶ competency ─▶ assemble ─▶ END
       │                                  (тема LLM/ML)  (C3–C5)  (голос+текст) (S1–S9) (K1–K12)

Узлы вызывают те же функции, что meta.analyze(), поэтому результат графа совпадает с обычным путём
(проверяет tests/test_graph.py). Если запись передана путём (audio_path), первым идёт узел audio:
распознавание, роли, признаки голоса и эмоции. Без записи граф стартует с темы.

LangGraph и Langfuse необязательны: без них работает meta.analyze(). Langfuse включается переменными
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY и LANGFUSE_HOST (или LANGFUSE_BASE_URL) — каждый узел
становится отдельным шагом трассы с входом, выходом и временем.

    from signal_review import graph
    result = graph.run({"turns": turns}, mode="local")           # разбор расшифровки
    result = graph.run(audio_path="call.mp3", mode="hybrid")       # разбор записи
"""
import os
from functools import lru_cache
from typing import Any, TypedDict

from . import audio as audio_mod
from . import data, meta


class State(TypedDict, total=False):
    mode: str
    audio_path: str
    turns: list
    audio: Any
    topic: dict
    notes: list
    findings: list
    client: dict
    steps: list
    comp: dict
    result: dict


def n_audio(s: State) -> dict:
    p = audio_mod.process(s["audio_path"])
    return {"turns": data.prepare_turns(p["turns"]), "audio": p["audio"]}


def n_topic(s: State) -> dict:
    return meta.node_topic(s["turns"], s.get("mode", "local"))


def n_facts(s: State) -> dict:
    return meta.node_facts(s["turns"])


def n_client(s: State) -> dict:
    return meta.node_client(s["turns"], s.get("audio"))


def n_script(s: State) -> dict:
    return meta.node_script(s["turns"], s["client"], s["topic"])


def n_competency(s: State) -> dict:
    return meta.node_competency(s["turns"], s["steps"], s["client"], s["findings"], s.get("audio"), s["topic"])


def n_assemble(s: State) -> dict:
    return {"result": meta.node_assemble(s.get("mode", "local"), s["topic"], s.get("notes", []), s["findings"], s["client"],
                                         s["steps"], s["comp"], s.get("audio"))}


NODES = [("topic", n_topic), ("facts", n_facts), ("client", n_client), ("script", n_script),
         ("competency", n_competency), ("assemble", n_assemble)]


def available() -> bool:
    try:
        import langgraph  # noqa: F401
        return True
    except ImportError:
        return False


@lru_cache
def build():
    """Компилирует граф. Узел audio подключается условным переходом от START."""
    from langgraph.graph import END, START, StateGraph
    g = StateGraph(State)
    g.add_node("audio", n_audio)
    for name, fn in NODES:
        g.add_node(name, fn)
    g.add_conditional_edges(START, lambda s: "audio" if s.get("audio_path") else "topic", {"audio": "audio", "topic": "topic"})
    g.add_edge("audio", "topic")
    for (a, _), (b, _) in zip(NODES, NODES[1:]):
        g.add_edge(a, b)
    g.add_edge("assemble", END)
    return g.compile()


def tracing_config(run_name: str = "skynet-signal-review") -> dict:
    """Конфиг с колбэком Langfuse, если заданы ключи; иначе пустой (трассировки нет, разбор тот же)."""
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        return {"run_name": run_name}
    try:
        from langfuse.langchain import CallbackHandler
    except ImportError:
        return {"run_name": run_name}
    return {"run_name": run_name, "callbacks": [CallbackHandler()]}


def run(dialog: dict | None = None, mode: str = "local", audio_path: str | None = None) -> dict:
    """Разбор через граф; без LangGraph — тем же путём через meta.analyze()."""
    if not available():
        if audio_path:
            p = audio_mod.process(audio_path)
            dialog = {"turns": data.prepare_turns(p["turns"]), "audio": p["audio"]}
        return meta.analyze(dialog, mode)
    state: State = {"mode": mode}
    if audio_path:
        state["audio_path"] = audio_path
    else:
        state["turns"], state["audio"] = dialog["turns"], dialog.get("audio")
    return build().invoke(state, config=tracing_config())["result"]


def mermaid() -> str:
    """Схема графа для README/презентации (из скомпилированного графа)."""
    return build().get_graph().draw_mermaid()

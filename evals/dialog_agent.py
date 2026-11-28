"""Воспроизводимая проверка учебного помощника на синтетических разговорах."""
import argparse
import hashlib
import json
import re
import statistics
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from random import Random
from threading import Lock
from unittest.mock import patch
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

from dialog_agent.graph import build
from dialog_agent.provider import ModelError, NeuralDeep
from dialog_agent.service import handle
from training_service.store import Store

DIR = Path(__file__).parent / "dialog"
GOLD = DIR / "gold.json"
FIXTURES = Lock()
METRICS = {
    "route": "Выбор инструмента",
    "facts": "Обязательные факты и отсутствие запрещённых утверждений",
    "sources": "Ожидаемые источники или обоснованный пустой список",
    "grounded": "Точные реплики и цитата из нужной попытки",
    "grade": "Вердикт или балл совпал с сохранённым",
    "example": "Пример фразы из проверенного эпизода",
    "followup": "Продолжение сохранило нужный эпизод",
    "isolation": "Чужая попытка недоступна",
    "fallback": "Ответ при принудительном сбое",
}


class PacedModel:
    """Пауза между началами вызовов применяется только в живом бенчмарке."""
    def __init__(self, model, interval):
        self.client = model
        self.key, self.model = model.key, model.model
        self.interval, self.last = interval, 0.0
        self.waited, self.calls = 0.0, 0

    def chat(self, prompt, payload):
        start = monotonic()
        sleep(max(0, self.last + self.interval - start))
        self.waited += monotonic() - start
        self.calls += 1
        self.last = monotonic()
        return self.client.chat(prompt, payload)


class Fault:
    key = "synthetic"
    def __init__(self, fixture):
        self.fixture = fixture

    def chat(self, prompt, payload):
        if self.fixture == "outage":
            raise ModelError("тестовый тайм-аут")
        if "sources" in payload:
            return dict(answer="В T999 всё выполнено.", sources=["F999"])
        return dict(tool="result", query="T4")


def check(step, reply, attempt, followup):
    text = reply["answer"]
    ids = {s["id"] for s in reply["sources"]}
    metrics = {"route": step["tool"] == reply["tool"]}
    if step.get("contains") or step.get("forbid"):
        metrics["facts"] = (all(re.search(p, text, re.I) for p in step.get("contains", [])) and
                            not any(re.search(p, text, re.I) for p in step.get("forbid", [])))
    if "sources" in step or step.get("no_sources"):
        metrics["sources"] = (set(step["sources"]) <= ids if "sources" in step else not ids)
    if "turns" in step:
        refs = {r for s in reply["sources"] for r in s["turns"]}
        turns = {t["id"]: t["text"] for t in attempt["analysis"]["turns"]}
        mentioned = set(re.findall(r"\b[TТ]\d+\b", text.replace("Т", "T")))
        metrics["grounded"] = (refs == set(step["turns"]) and mentioned <= refs and
                               turns[step["turns"][-1]] in text and
                               all(s["route"] == "result/" + attempt["id"] for s in reply["sources"]))
    finding = None
    if step.get("grade") or step.get("example"):
        expected = step["sources"][0]
        finding = next((f for f in attempt["analysis"]["findings"] if f["id"] == expected), None)
    if step.get("grade"):
        if finding:
            decisions = (attempt["review"] or {}).get("decisions", [])
            verdict = next((d["verdict"] for d in decisions if d["id"] == finding["id"]), finding["verdict"])
            metrics["grade"] = {"ok": "выполнено", "partial": "частично", "miss": "пропуск"}[verdict] in text.lower()
        else:
            metrics["grade"] = str(attempt["score"]) + "/100" in text
    if step.get("example"):
        metrics["example"] = finding["example"] in text
    if step.get("fallback"):
        metrics["fallback"] = reply["mode"] == "local" and bool(reply["reason"]) and metrics["sources"]
    if followup:
        metrics["followup"] = all(metrics.values())
    return metrics


def scenario(case, model):
    with TemporaryDirectory() as temp:
        with FIXTURES, patch("training_service.cases.RNG", Random(731)):
            store = Store(Path(temp) / "training.sqlite")
        fixture = case.get("fixture")
        person = case.get("person", "max")
        data = dict(person=person, thread=str(uuid4()), revision=0, page=case.get("page", "home"), target=case.get("target", ""))
        if fixture == "dismiss":
            store.review("demo-2", {"decisions": [dict(id="F1", action="confirm"), dict(id="F2", action="dismiss", comment="Проверено на занятии")]})
        if fixture in ("quiz", "trainer"):
            data["run"] = str(uuid4())
        if fixture == "quiz":
            rng = Random(291)
            with FIXTURES, patch("training_service.cases.RNG", rng), patch("training_service.store.RNG", rng):
                store.start_quiz(dict(id=data["run"], person=person, course=data["target"]))
        injected = fixture in ("outage", "bad-source")
        client = Fault(fixture) if injected else model
        rows = []
        for i, step in enumerate(case["steps"]):
            started = monotonic()
            prior_wait, prior_calls = getattr(client, "waited", 0), getattr(client, "calls", 0)
            request = data | dict(message=step["ask"], request=str(uuid4()))
            try:
                reply = handle(store, request, model=client)
            except KeyError:
                if not step.get("reject"):
                    raise
                rows.append(dict(id=case["id"], step=i+1, metrics={"isolation": True}, mode="access", elapsed=0))
                continue
            data["revision"] = reply["revision"]
            attempt = store.get(data["target"]) if data["page"] == "result" else None
            metrics = {"isolation": False} if step.get("reject") else check(step, reply, attempt, bool(i))
            waiting = getattr(client, "waited", 0) - prior_wait
            rows.append(dict(id=case["id"], step=i+1, metrics=metrics, elapsed=round(monotonic()-started-waiting, 3),
                             pacing=round(waiting, 3), api_calls=getattr(client, "calls", 0)-prior_calls,
                             tool=reply["tool"], mode=reply["mode"], reason=reply["reason"], answer=reply["answer"],
                             sources=[s["id"] for s in reply["sources"]], injected=injected))
        return rows


def report(output, document):
    rows = document["rows"]
    totals = defaultdict(list)
    for row in rows:
        for key, value in row["metrics"].items():
            totals[key].append(value)
    def ratio(hits):
        return f"{sum(hits)}/{len(hits)} ({sum(hits)/len(hits):.1%})"
    lines = ["# Метрики диалогового помощника", "", f"Режим **{document['mode']}**, модель **{document['model']}**, "
             f"исполнение **{document['engine']}**. Набор v{document['version']}, SHA-256 `{document['digest'][:12]}`. "
             f"Замер {document['time']} UTC.", "", "| Метрика | Результат |", "| --- | ---: |",
             f"| Ходы со всеми пройденными проверками | {ratio([all(r['metrics'].values()) for r in rows])} |"]
    lines += [f"| {title} | {ratio(totals[k])} |" for k, title in METRICS.items() if totals[k]]
    ordinary = [r for r in rows if r["mode"] != "access" and not r["injected"]]
    if document["mode"] == "live":
        lines += [f"| Обычные ходы с участием LLM и всеми пройденными проверками | "
                  f"{ratio([r['mode'] == 'llm' and all(r['metrics'].values()) for r in ordinary])} |"]
    reasons = Counter(r["reason"] for r in ordinary if r["mode"] == "local")
    if document["mode"] == "live" and reasons:
        lines.append("\nПричины локального ответа перечислены по числу ходов: " + ", ".join(f"«{k}» — {v}" for k,v in reasons.items()) + ".")
    lines += ["", f"Обычных ходов — {len(ordinary)}, из них с участием LLM — {sum(r['mode']=='llm' for r in ordinary)}. "
              f"Медиана времени такого хода без интервала стенда — {statistics.median(r['elapsed'] for r in ordinary):.3f} с. "
              "Подставные сбои и проверка доступа исключены из этих двух показателей.", "", "## Расхождения", ""]
    misses = [f"- `{r['id']}`, ход {r['step']}. " + ", ".join(METRICS[k] for k,v in r["metrics"].items() if not v) + "."
              for r in rows if not all(r["metrics"].values())]
    lines.extend(misses or ["Все предусмотренные проверки на этом прогоне пройдены."])
    lines += ["", "Полные ответы и проверки каждого хода сохранены в соседнем JSON. "
              "Покрытие и ограничения автоматической разметки описаны в [паспорте набора](README.md).", ""]
    output.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("local", "live"), default="local")
    parser.add_argument("--env-file", type=Path, help="Файл с настройками NeuralDeep для живого прогона")
    parser.add_argument("--output-dir", type=Path, default=DIR)
    parser.add_argument("--interval", type=float, default=12, help="Минимальный интервал между запросами к API, в секундах")
    args = parser.parse_args(argv)
    if not 0 <= args.interval <= 300:
        parser.error("Интервал должен быть от 0 до 300 секунд.")
    model = (NeuralDeep.configured(args.env_file) if args.env_file else NeuralDeep.configured()) if args.mode == "live" else NeuralDeep()
    if args.mode == "live" and not model.key:
        parser.error("Для живого прогона нужен NEURALDEEP_API_KEY.")
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    if args.mode == "live":
        model = PacedModel(model, args.interval)
    with ThreadPoolExecutor(max_workers=1 if args.mode == "live" else 3) as pool:
        groups = list(pool.map(lambda case: scenario(case, model), gold["cases"]))
    rows = [row for group in groups for row in group]
    result = dict(mode=args.mode, model=model.model if model.key else "без LLM",
                  engine="LangGraph" if build() else "Python stdlib", version=gold["version"],
                  digest=hashlib.sha256(GOLD.read_bytes()).hexdigest(), time=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                  interval=args.interval if args.mode == "live" else 0, rows=rows)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / f"{args.mode}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path = args.output_dir / f"{args.mode}.md"
    report(path, result)
    print(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()

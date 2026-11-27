"""Сравнение режимов с эталонной разметкой: local (тема — ML) и hybrid (тема — LLM; вердикты везде от правил).

Запуск: python -m signal_review.evaluate
Режимы llm и hybrid считаются, только если настроена LLM (LLM_BASE_URL).
"""
import sys

from . import llm, meta
from .data import criteria, dialogs, gold

RANK = {"miss": 0, "partial": 1, "check": 2, "ok": 3}


def verdicts(analysis: dict) -> dict:
    out = {}
    for f in analysis["findings"]:
        c, v = f["criterion"], f["verdict"]
        if c not in out or RANK[v] < RANK[out[c]]:
            out[c] = v
    return out


def run(modes: list[str]) -> str:
    labels = gold()["labels"]
    ds = dialogs()
    lines = ["| Режим | Тема верно | " + " | ".join(c["id"] for c in criteria()) + " | Всего |", "|---" * (len(criteria()) + 3) + "|"]
    for mode in modes:
        per = {c["id"]: [0, 0, 0] for c in criteria()}  # верно, всего в эталоне, не оценено
        topic_ok = 0
        for d in ds:
            a = meta.analyze(d, mode)
            v = verdicts(a)
            lab = labels[d["id"]]
            topic_ok += a["topic"] == lab["topic"]
            for c in per:
                if c not in lab:
                    continue
                per[c][1] += 1
                if c not in v or v[c] == "check":
                    per[c][2] += 1
                elif v[c] == lab[c]:
                    per[c][0] += 1
        cells = [f"{p[0]}/{p[1]}" + (f" ({p[2]} н/о)" if p[2] else "") if p[1] else "—" for p in per.values()]
        tot = sum(p[0] for p in per.values()), sum(p[1] for p in per.values())
        lines.append(f"| {mode} | {topic_ok}/{len(ds)} | " + " | ".join(cells) + f" | {tot[0]}/{tot[1]} |")
    lines.append("")
    lines.append("Ячейка: совпало с эталоном / оценок в эталоне; н/о — не оценено или «нужна проверка».")
    return "\n".join(lines)


if __name__ == "__main__":
    modes = ["local"] + (["hybrid"] if llm.configured() else [])
    if not llm.configured():
        print("LLM не настроена: считаю только локальный режим. Для сравнения задайте LLM_BASE_URL, LLM_API_KEY, LLM_MODEL.\n", file=sys.stderr)
    print(run(modes))

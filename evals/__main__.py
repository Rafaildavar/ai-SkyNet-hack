"""Запуск из корня проекта: python -m evals --version local-v1"""
import argparse
import hashlib
import json
import platform
import re
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from task04.signal_review import data

from .analytics import heldout_suite
from .benchmark import benchmark, load_cases
from .reporting import write_file
from .training import grading_suite

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def suite_id(cases):
    # Меняется при изменении задач, эталонов и проверок. Версии продукта сравниваются на одном наборе.
    docs = {d["id"]: d["turns"] for d in data.dialogs()}
    contract = {"cases": cases, "topics": data.topics_week()["topics"],
                "heldout": data.load("heldout.json"),
                "dev": [(docs[i], data.gold()["labels"][i]) for i in cases["development_dialogs"]]}
    digest = hashlib.sha256(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode())
    for file in ("benchmark.py", "metrics.py", "reviews.py", "ml.py", "agents.py", "analytics.py", "training.py"):
        digest.update((ROOT / file).read_bytes())
    return digest.hexdigest()[:12]


def counts(row):
    return f"{row['right']}/{row['total']}"


def passed(rows):
    return f"{sum(row['pass'] for row in rows)}/{len(rows)}"


def leaderboard(reports):
    lines = ["# SkyNet Signal · результаты на учебных данных", ""]
    for suite in sorted({r["suite"] for r in reports}):
        group = [r for r in reports if r["suite"] == suite]
        lines += [f"## Набор `{suite}`", "",
                  "| Версия | Классификатор тем | Темы, верно | Macro-F1 | C3–C5¹ | Все вердикты¹ | Сценарии с репликами | Сохранение в SQLite |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for r in group:
            t, v = r["topics"], r["verdicts"]
            models = sorted({trial["model"] for row in t["cases"] for trial in row["trials"] if trial["model"]})
            lines.append(f"| {r['version']} | {', '.join(models) or '—'} | {counts(t['accuracy'])} | {t['macro_f1']:.3f} | "
                         f"{counts(v['critical'])} | {counts(v['all'])} | {passed(r['anchors'])} | {passed(r['reviews'])} |")
        dialogs = len({row["dialog"] for row in group[0]["verdicts"]["cases"]})
        n_topics = len(group[0]["topics"]["cases"])
        lines += ["", f"¹ Вердикты проверены на разговорах из набора разработки ({dialogs}). "
                  f"Для классификации тем использован отдельный учебный набор ({n_topics} обращений).", "",
                  "| Версия | Recall нарушений C3–C5 | Precision нарушений C3–C5 | Карточки с валидными ссылками | Инварианты | Пустой агент, вердикты |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for r in group:
            v, p = r["verdicts"], r["policies"]
            lines.append(f"| {r['version']} | {counts(v['violation_recall'])} | {counts(v['violation_precision'])} | "
                         f"{counts(v['grounding'])} | {sum(p.values())}/{len(p)} | {counts(r['null']['verdicts'])} |")
        if all("heldout" in r for r in group):
            lines += ["", "| Версия | Отложенные поля | Recall C3–C5 на отложенных | Оценивание обучения | Наставник |",
                      "| --- | ---: | ---: | ---: | --- |"]
            for r in group:
                mentor = "пройден" if r["policies"].get("mentor_trace") else (
                    "сбой" if "mentor_trace" in r["policies"] else "модуль отсутствует")
                lines.append(f"| {r['version']} | {counts(r['heldout']['agreement'])} | "
                             f"{counts(r['heldout']['critical_recall'])} | {passed(r['training_grading'])} | {mentor} |")
        lines += ["", "### Расхождения по контрольным сценариям", ""]
        failures = {}
        for r in group:
            for row in r["anchors"]:
                if not row["pass"]:
                    key = (row["id"], row["description"], row["expected"], row["actual"], ", ".join(row["refs"]))
                    failures.setdefault(key, []).append(r["version"])
        for (key, desc, expected, actual, refs), versions in failures.items():
            lines.append(f"- `{key}` ({', '.join(versions)}). {desc} Эталон `{expected}` ({refs}), результат `{actual}`.")
        if not failures:
            lines.append("Все контрольные сценарии прошли.")
        lines.append("")
        for r in group:
            if r["repeats"] > 1:
                k = r["repeats"]
                est = r["topics"]["stability"][str(k)]
                lines.append(f"{r['version']}, число попыток на тему — {k}. pass@{k} = {est['any']:.1%}, pass^{k} = {est['all']:.1%}.")
    return "\n".join(lines).rstrip() + "\n"


def checks(report):
    result = {f"тема/{r['id']}": r["expected"] == r["trials"][0]["prediction"] for r in report["topics"]["cases"]}
    for row in report["topics"]["cases"]:
        for i, trial in enumerate(row["trials"][1:], start=2):
            result[f"тема/{row['id']}/{i}"] = trial["prediction"] == row["expected"]
    result.update({f"эталон/{r['dialog']}/{r['criterion']}": r["expected"] == r["actual"]
                   for r in report["verdicts"]["cases"]})
    result.update({f"разбор/{did}": did not in report["analysis_errors"]
                   for did in {r["dialog"] for r in report["verdicts"]["cases"]}})
    for name in ("anchors", "reviews"):
        result.update({f"{name}/{r['id']}": r["pass"] for r in report[name]})
    result.update({f"heldout/{r['id']}/{r['field']}": r["pass"] for r in report.get("heldout", {}).get("cases", [])})
    result.update({f"training/{r['id']}": r["pass"] for r in report.get("training_grading", [])})
    if "heldout" in report:
        held = report["heldout"]
        result["heldout/ссылки"] = held["grounding"]["rate"] == 1 and not held["errors"]
    result.update(report["policies"])
    evidence = report["verdicts"]["grounding"]
    result["ссылки"] = evidence["right"] == evidence["total"] and evidence["total"] > 0
    result["пустой агент"] = all(m["right"] == 0 and m["total"] > 0 for m in report["null"].values())
    return result


def run():
    if sys.argv[1:2] == ["dialog"]:
        from .dialog_agent import main
        return main(sys.argv[2:])
    if sys.argv[1:2] == ["probe"]:
        from .probe import main
        return main(sys.argv[2:])
    if sys.argv[1:2] == ["pilot"]:
        from .pilot import main
        return main(sys.argv[2:])
    if sys.argv[1:2] == ["text"]:
        from .text import main
        return main(sys.argv[2:])
    if sys.argv[1:2] == ["system"]:
        from .system import main
        return main(sys.argv[2:])
    parser = argparse.ArgumentParser(description="Бенчмарки SkyNet Signal. Дополнительные команды: system, probe, pilot, dialog, text (у каждой есть --help).")
    parser.add_argument("command", choices=("run", "board"), nargs="?", default="run")
    parser.add_argument("--version", default="local", help="Метка строки лидерборда и имя JSON.")
    parser.add_argument("--out", type=Path, default=RESULTS, help="Каталог отчётов.")
    parser.add_argument("--topic-mode", choices=("local", "hybrid"), default="local")
    parser.add_argument("--repeats", type=int, default=1, help="Число независимых попыток на тему.")
    parser.add_argument("--baseline", type=Path, help="Сравнить с JSON той же серии. Регрессия даёт код 1.")
    parser.add_argument("--strict", action="store_true", help="Код 1 при любом несовпадении с учебным эталоном.")
    args = parser.parse_args()
    if args.command == "board":
        reports = []
        for path in sorted(args.out.glob("*.json")):
            try:
                item = json.loads(path.read_text("utf-8"))
            except (ValueError, OSError) as exc:
                parser.error(f"Не удалось прочитать отчёт {path}: {exc}")
            if isinstance(item, dict) and {"suite", "topics", "verdicts", "version"} <= item.keys():
                reports.append(item)
        if not reports:
            parser.error("Сначала выполните прогон в выбранный каталог.")
        board = leaderboard(reports)
        write_file(args.out / "leaderboard.md", board)
        print(board, end="")
        return 0
    if not re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,80}", args.version) or args.repeats < 1:
        parser.error("Укажите положительное число прогонов и метку версии из букв, цифр, дефиса или подчёркивания.")
    cases = load_cases()
    suite = suite_id(cases)
    report_path = args.out / f"{args.version}.json"
    old = None
    if args.baseline:
        if args.baseline.resolve() == report_path.resolve():
            parser.error("Для сравнения укажите новую метку версии, чтобы сохранить эталонный отчёт.")
        try:
            old = json.loads(args.baseline.read_text("utf-8"))
        except (ValueError, OSError) as exc:
            parser.error(f"Не удалось прочитать эталонный отчёт: {exc}")
        if not isinstance(old, dict) or (old.get("suite"), old.get("topic_mode"), old.get("repeats")) != (suite, args.topic_mode, args.repeats):
            parser.error("Разные наборы, режимы тем или число повторов. Перезапустите обе версии на одной серии.")
    try:
        result = benchmark(cases, args.topic_mode, args.repeats)
        result["heldout"] = heldout_suite(data.load("heldout.json")["dialogs"])
        result["training_grading"] = grading_suite()
        result["unavailable"] = [] if "mentor_trace" in result["policies"] else ["training_service.agents"]
    except (ValueError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")
    try:
        sklearn_version = version("scikit-learn")
    except PackageNotFoundError:
        sklearn_version = None
    report = {"version": args.version, "suite": suite, "data": "учебные", "topic_mode": args.topic_mode,
              "repeats": args.repeats, "python": platform.python_version(), "scikit_learn": sklearn_version, **result}
    write_file(report_path, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(f"{report_path}\nТемы {counts(report['topics']['accuracy'])}, macro-F1 {report['topics']['macro_f1']:.3f}. "
          f"Вердикты {counts(report['verdicts']['all'])}, сценарии {passed(report['anchors'])}, "
          f"сохранение {passed(report['reviews'])}.")
    print(f"Отложенные поля {counts(result['heldout']['agreement'])}, оценивание обучения {passed(result['training_grading'])}.")
    if result["unavailable"]:
        print("Отсутствующие компоненты: " + ", ".join(result["unavailable"]))
    if old:
        previous, current = checks(old), checks(report)
        lost = [key for key in previous if previous[key] and not current.get(key)]
        if lost:
            print("Перестали проходить проверки: " + ", ".join(lost))
            return 1
        print("Ранее проходившие проверки сохранены.")
    if args.strict:
        failed = [name for name, passed_check in checks(report).items() if not passed_check]
        if failed:
            print("Не пройдены: " + ", ".join(failed))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

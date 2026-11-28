"""CLI для воспроизводимого обновления финансовых метрик."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .agent import run_agent
from .model import ROOT
from .provider import ChatModel
from .tools import FinanceTools, snapshot

DEFAULT_OUTPUT = Path(__file__).with_name("metrics.json")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_snapshot(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        temporary_path = Path(temp) / "snapshot.json"
        temporary_path.write_bytes(content)
        if path.exists():
            temporary_path.chmod(path.stat().st_mode & 0o777)
        temporary_path.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overrides", type=Path, help="JSON с замерами пилота и их источником")
    parser.add_argument("--demo-team", type=Path, help="JSON с учебными звонками в формате team.json")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT, help="путь к итоговому JSON")
    parser.add_argument("--check", action="store_true", help="проверить актуальность JSON без записи")
    parser.add_argument("--agent", "--ask", nargs="?", metavar="ВОПРОС",
                        const="Каковы годовой эффект, текущие годовые затраты и месяц окупаемости в базовом сценарии?",
                        help="запустить LLM-агента с вопросом о расчёте")
    args = parser.parse_args(argv)
    try:
        if any(path and path.resolve() == args.output.resolve() for path in (args.overrides, args.demo_team)):
            raise ValueError("Вход и выход должны быть разными файлами")
        overrides = read_json(args.overrides) if args.overrides else None
        if args.overrides and overrides is None:
            raise ValueError("Пустой замер: укажите объект с полями source и values")
        team = read_json(args.demo_team) if args.demo_team else None
        if args.demo_team and team is None:
            raise ValueError("В учебной выборке нужен объект с массивом calls")
        analysis = None
        if args.agent is not None:
            if not args.agent.strip():
                raise ValueError("Введите вопрос или укажите --agent без текста для сводки")
            tools = FinanceTools(args.agent, overrides, team)
            analysis = run_agent(tools, ChatModel.configured(ROOT))
            report = tools.report
        else:
            report = snapshot(overrides, team)
        content = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if args.check:
            if not args.output.exists() or args.output.read_bytes() != content:
                print(f"Требуется пересчёт: {args.output}", file=sys.stderr)
                return 1
        else:
            write_snapshot(args.output, content)
    except (OSError, ValueError, OverflowError, SyntaxError) as exc:
        parser.exit(2, f"Ошибка финансового расчёта: {exc}\n")
    if analysis is not None:
        print(json.dumps(analysis, ensure_ascii=False, indent=2, allow_nan=False))
    print(f"{'Проверен' if args.check else 'Сохранён'} {args.output}", file=sys.stderr if analysis else sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())

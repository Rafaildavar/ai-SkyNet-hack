"""CLI для воспроизводимого обновления финансовых метрик."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .calls import demo_estimates
from .model import build_report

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
    args = parser.parse_args(argv)
    try:
        if any(path and path.resolve() == args.output.resolve() for path in (args.overrides, args.demo_team)):
            raise ValueError("Вход и выход должны быть разными файлами")
        overrides = read_json(args.overrides) if args.overrides else None
        if args.overrides and overrides is None:
            raise ValueError("Пустой замер: укажите объект с полями source и values")
        report = build_report(overrides)
        if args.demo_team:
            report["callEstimates"] = demo_estimates(read_json(args.demo_team), report["baseUnitEconomics"])
        content = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if args.check:
            if not args.output.exists() or args.output.read_bytes() != content:
                print(f"Требуется пересчёт: {args.output}", file=sys.stderr)
                return 1
        else:
            write_snapshot(args.output, content)
    except (OSError, ValueError, OverflowError, SyntaxError) as exc:
        parser.exit(2, f"Ошибка финансового расчёта: {exc}\n")
    print(f"{'Проверен' if args.check else 'Сохранён'} {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

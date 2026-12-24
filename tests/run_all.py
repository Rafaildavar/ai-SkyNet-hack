"""Все автотесты проекта одной командой: наборы идут параллельно, в конце таблица.

    python tests/run_all.py
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUITES = {
    "Сервис оценки звонков": (["-m", "unittest", "signal_service.tests.test_service", "signal_service.tests.test_autonomy"], ROOT),
    "Разбор звонка и рабочее место РОПа": (["-m", "unittest", "discover", "-s", "tests"], ROOT / "task04"),
    "Академия и помощник": (["-m", "unittest", "discover", "-s", "tests"], ROOT),
    "Проверочные наборы (evals)": (["-m", "unittest", "discover", "-s", "evals", "-t", "."], ROOT),
    "Финансовый агент": (["-m", "unittest", "finance_agent.test_finance", "finance_agent.test_agent"], ROOT),
    "Сквозная проверка системы": (["-m", "evals.system"], ROOT),
}


def main() -> int:
    runs = {n: subprocess.Popen([sys.executable, *a], cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for n, (a, d) in SUITES.items()}
    bad = 0
    for name, p in runs.items():
        out = p.communicate()[0]
        n = re.search(r"Ran (\d+) tests?", out)
        bad += p.returncode != 0
        print(f"{'ок  ' if p.returncode == 0 else 'СБОЙ'}  {name}" + (f": {n[1]} тестов" if n else ""), flush=True)
        if p.returncode:
            print(out[-3000:])
    print("Всё прошло" if not bad else f"Наборов со сбоем: {bad}")
    return bad


if __name__ == "__main__":
    sys.exit(main())

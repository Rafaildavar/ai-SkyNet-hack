"""Автономный пересчёт экономики по источникам из docs/finance."""

import ast
import math
import operator
import re
from pathlib import Path

from docs.finance.params import FACTS, P, SCEN

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "docs/finance/build_model.py"
SCENARIOS = ("conservative", "base", "optimistic")

# Коды совпадают со строками листа «Расчёт». Все суммы в исходных рублях.
UNITS = {
    "E1": "RUB/year", "E2": "RUB/year", "E3": "RUB/year", "E4": "RUB/year",
    "E5": "RUB/year", "E_tot": "RUB/year", "E_cash": "RUB/year",
    "rev_tot": "RUB/year", "qa_cost": "RUB/year", "team_E": "RUB/year",
    "C_infra": "RUB/year", "C_ops": "RUB/year", "C_run": "RUB/year",
    "C_impl": "RUB", "C_y1": "RUB", "cost_min": "RUB/min",
    "be_conn": "connections/month", "be_conn_mgr": "connections/manager/month",
    "be_uplift": "fraction", "e2_mgr": "connections/manager/month",
    "e_share_profit": "fraction", "e_share_rev": "fraction",
}
OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub,
              ast.Mult: operator.mul, ast.Div: operator.truediv}


def evaluate(node, values):
    """Арифметика CALC и графика разгона. Неопределённое отношение даёт None."""
    match node:
        case ast.Constant(value=value) if type(value) in (int, float):
            return value
        case ast.List(elts=items):
            return [evaluate(item, values) for item in items]
        case ast.Name(id=name):
            if name not in values:
                raise ValueError(f"Неизвестная ссылка в финансовой модели: {name}")
            return values[name]
        case ast.BinOp(left=left, op=op, right=right) if type(op) in OPERATIONS:
            a, b = evaluate(left, values), evaluate(right, values)
            if a is None or b is None or (isinstance(op, ast.Div) and b == 0):
                return None
            return OPERATIONS[type(op)](a, b)
        case ast.Compare(left=left, ops=[ast.Gt()], comparators=[right]):
            a, b = evaluate(left, values), evaluate(right, values)
            return None if a is None or b is None else a > b
        case ast.Call(func=ast.Name(id="IF"), args=[condition, yes, no], keywords=[]):
            test = evaluate(condition, values)
            return None if test is None else evaluate(yes if test else no, values)
        case ast.Call(func=ast.Name(id="MAX"), args=args, keywords=[]) if args:
            numbers = [evaluate(arg, values) for arg in args]
            return None if None in numbers else max(numbers)
        case _:
            raise ValueError(f"Неподдерживаемое выражение в {MODEL.name}: {ast.unparse(node)}")


def read_model():
    # Генератор при импорте создаёт Excel и записывает файлы. Читаем только
    # две декларации данных, чтобы брать те же формулы без запуска генератора.
    tree = ast.parse(MODEL.read_text(encoding="utf-8"))
    definitions = {stmt.targets[0].id: stmt.value for stmt in tree.body
                   if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name)}
    if not {"CALC", "ramp"} <= definitions.keys():
        raise ValueError("В build_model.py не найдены формулы CALC или график ramp")
    formulas = {}
    for row in ast.literal_eval(definitions["CALC"]):
        if row[1] is None:  # заголовок раздела книги
            continue
        key, label, template, _ = row
        expression = re.sub(r"\{(\w+)\}", r"\1", template.removeprefix("="))
        formulas[key] = (label.strip(), ast.parse(expression, mode="eval").body)
    if missing := UNITS.keys() - formulas.keys():
        raise ValueError(f"В модели отсутствуют метрики: {', '.join(sorted(missing))}")
    ramp = evaluate(definitions["ramp"], {})
    if not isinstance(ramp, list) or len(ramp) < 12 or not all(0 <= n <= 1 for n in ramp):
        raise ValueError("График разгона должен содержать доли эффекта минимум за год")
    return formulas, ramp


def validate_overrides(document):
    """Замеры пилота задаются с источником и применяются во всех трёх сценариях."""
    if not isinstance(document, dict) or set(document) != {"source", "values"}:
        raise ValueError("В файле замеров нужны поля source и values")
    source, changes = document["source"], document["values"]
    if not isinstance(source, str) or not source.strip() or not isinstance(changes, dict):
        raise ValueError("Укажите источник замеров строкой и объект values с числами")
    units = {row[0]: row[3] for row in FACTS} | {row[0]: row[2] for row in P}
    for key, value in changes.items():
        if key not in units:
            raise ValueError(f"Неизвестный код замера: {key}")
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key}: требуется конечное неотрицательное число")
        if (units[key].startswith("доля") or units[key] == "п.п.") and value > 1:
            raise ValueError(f"{key}: доля должна лежать в диапазоне от 0 до 1")
        if key in {"F13", "F17", "P02", "P06", "P07", "P12", "P14", "P15"} and value == 0:
            raise ValueError(f"{key}: для расчёта требуется значение больше нуля")
    return changes


def cash_flow(annual_effect, running_cost, implementation, ramp):
    balance = 0
    payback = None
    annual_cost = running_cost + implementation
    for month, share in enumerate(ramp, 1):
        balance += (annual_effect * share - running_cost) / 12
        if month == 1:
            balance -= implementation
        if payback is None and balance >= 0:
            payback = month
        if month == 12:
            net = balance
    return {"net12": round(net, 2), "roi12": round(net / annual_cost, 6) if annual_cost else None,
            "pb": payback}


def build_report(overrides=None):
    changes = {} if overrides is None else validate_overrides(overrides)
    formulas, ramp = read_model()
    definitions = {key: {"label": formulas[key][0], "unit": unit} for key, unit in UNITS.items()}
    definitions.update({
        "be_conn_mgr": {"label": "Дополнительные подключения на менеджера в месяц для безубыточности", "unit": UNITS["be_conn_mgr"]},
        "e2_mgr": {"label": "Прогноз дополнительных подключений на менеджера в месяц", "unit": UNITS["e2_mgr"]},
        "net12": {"label": "Чистый эффект первого года с пилотом и разгоном", "unit": "RUB"},
        "roi12": {"label": "ROI первого года с пилотом и разгоном", "unit": "ratio"},
        "pb": {"label": "Первый месяц с неотрицательным накопленным эффектом", "unit": "month"},
    })
    scenarios = {}
    base = {}
    for index, scenario in enumerate(SCENARIOS):
        values = {row[0]: row[2] for row in FACTS}
        values.update({row[0]: row[3 + index] if row[0] in SCEN else row[4] for row in P})
        values.update(changes)
        for key, (_, expression) in formulas.items():
            values[key] = evaluate(expression, values)
        if values["E_tot"] is None:
            raise ValueError(f"В сценарии {scenario} недостаточно данных для эффекта. Проверьте объём разговоров и нормы времени")
        metrics = {}
        for key, unit in UNITS.items():
            precision = 2 if unit.startswith("RUB") else 6
            metrics[key] = round(values[key], precision) if values[key] is not None else None
        metrics.update(cash_flow(values["E_tot"], values["C_run"], values["C_impl"], ramp))
        scenarios[scenario] = metrics
        if scenario == "base":
            base = values
    unit_economics = {
        "newConnectionYearRub": base["P24"],
        "retainedCustomerRub": round(base["P02"] * base["P31"], 2),
        "retentionMonths": base["P31"],
        "repeatSupportCallCostRub": round(base["P09"] * base["cost_op_min"], 2),
    }
    tariffs = {fid: {"label": name, "rubPerMonth": base[fid], "source": source,
                     "reference": link, "date": date}
               for fid, name, _, _, source, link, date in FACTS if fid in {"F05", "F06"}}
    for key in tariffs.keys() & changes.keys():
        tariffs[key].update(source=overrides["source"], reference=None, date=None)
    return {
        "schemaVersion": 1, "kind": "model_estimate", "currency": "RUB",
        "sources": ["docs/finance/params.py", "docs/finance/build_model.py", "docs/business-case.md"],
        "overrides": overrides, "paybackHorizonMonths": len(ramp), "metricDefinitions": definitions,
        "scenarios": scenarios, "baseUnitEconomics": unit_economics, "referenceTariffs": tariffs,
    }


def explain(keys=("E1", "E2", "E3", "E4", "E5")):
    """Расшифровка статей эффекта для интерфейса: формула строки CALC, промежуточные строки и вводные
    params.py со значением в каждом сценарии и обоснованием. Те же формулы, что в Excel-модели."""
    formulas, _ = read_model()
    facts = {row[0]: {"label": row[1], "unit": row[3], "why": row[4]} for row in FACTS}
    params = {row[0]: {"label": row[1], "unit": row[2], "why": row[6]} for row in P}
    values = []
    for index, _ in enumerate(SCENARIOS):
        v = {row[0]: row[2] for row in FACTS}
        v.update({row[0]: row[3 + index] if row[0] in SCEN else row[4] for row in P})
        for key, (_, expression) in formulas.items():
            v[key] = evaluate(expression, v)
        values.append(v)

    def names(node):
        return list(dict.fromkeys(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id not in ("IF", "MAX")))

    out = {}
    for key in keys:
        steps, inputs, seen = [], {}, set()

        def walk(name):
            if name in seen:
                return
            seen.add(name)
            if name in formulas:
                label, expression = formulas[name]
                for dep in names(expression):
                    walk(dep)
                text = ast.unparse(expression)
                for dep in names(expression):
                    lab = formulas[dep][0] if dep in formulas else (params.get(dep) or facts.get(dep) or {}).get("label", dep)
                    text = re.sub(rf"\b{dep}\b", f"«{lab}»", text)
                steps.append({"id": name, "label": label, "formula": text.replace("*", "×").replace("/", "÷"),
                              "values": {s: values[i][name] for i, s in enumerate(SCENARIOS)}})
            elif name in params or name in facts:
                meta = params.get(name) or facts[name]
                inputs[name] = {**meta, "values": {s: values[i][name] for i, s in enumerate(SCENARIOS)},
                                "kind": "допущение" if name in params else "факт"}
        walk(key)
        out[key] = {"steps": steps, "inputs": inputs}
    return out

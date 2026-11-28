"""Инструменты агента. Полные значения и источники остаются в локальном отчёте."""

import math
import re
from functools import cached_property

from docs.finance.params import FACTS, P, SCEN

from .calls import demo_estimates
from .model import SCENARIOS, build_report


def snapshot(overrides=None, team=None):
    report = build_report(overrides)
    if team is not None:
        report["callEstimates"] = demo_estimates(team, report["baseUnitEconomics"])
    return report


def function(name, description, properties):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(properties),
                           "additionalProperties": False}}}


def strings(items):
    return {"type": "array", "items": items, "minItems": 1, "maxItems": 8}


FACT_ROWS = {r[0]: r for r in FACTS}
PARAM_ROWS = {r[0]: r for r in P}


def question_numbers(question):
    """Числа пользователя с русской десятичной запятой, тысячами и процентами."""
    pattern = (r"(?<![\w.,+−-])([+−-]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?)"
               r"\s*(тысяч[а-я]*|тыс\.?|миллион[а-я]*|млн\.?|%|п\.\s*п\.)?")
    for raw, scale in re.findall(pattern, question.lower()):
        number = float("".join(raw.split()).replace(",", ".").replace("−", "-"))
        if scale.startswith(("тыс", "мил")) or scale.startswith("млн"):
            number *= 1000 if scale.startswith("тыс") else 1000000
        elif scale:
            number /= 100
        yield number


class FinanceTools:
    def __init__(self, question, overrides=None, team=None):
        self.question = question
        self.overrides = overrides
        self.team = team
        self.evidence = {}

    @cached_property
    def report(self):
        return snapshot(self.overrides, self.team)

    @cached_property
    def baseline(self):
        return build_report()

    def schemas(self):
        metric = {"type": "string", "enum": list(self.report["metricDefinitions"])}
        select = {"scenario": {"type": "string", "enum": list(SCENARIOS)}, "metrics": strings(metric)}
        parameter = {"type": "string", "enum": list(PARAM_ROWS)}
        tools = [
            function("get_metrics", "Показатели выбранного сценария с текущими замерами.", select),
            function("largest_effect", "Какая из пяти статей даёт наибольший годовой эффект. При равенстве вернёт все максимумы.",
                     {"scenario": select["scenario"]}),
            function("get_input", "Значение и источник факта F или допущения P в сценарии.",
                     {"scenario": select["scenario"], "code": {"type": "string", "enum": list(FACT_ROWS | PARAM_ROWS)}}),
            function("simulate", "Что будет, если заменить одно допущение числом из вопроса. Проценты передавай долей.",
                     {**select, "parameter": parameter, "value": {"type": "number"}}),
            function("finish", "Ответить ссылками refs из результатов инструментов, в порядке ответа.",
                     {"refs": strings({"type": "string"})}),
            function("unavailable", "Запрошенных сведений нет среди доступных инструментов.", {}),
        ]
        if self.overrides:
            tools.append(function("compare_pilot", "Сравнить исходный прогноз с замерами из файла пилота.", select))
        if self.team is not None:
            tools.append(function("call_coverage", "Учебные звонки: подытог упущенной выручки и покрытие оценки.", {}))
        return tools

    def run(self, name, args):
        if name == "call_coverage":
            row = self.report["callEstimates"]["summary"]
            result = {"calls.coverage": {"label": "Упущенная выручка в учебной выборке",
                      **row, "unit": "RUB", "source": "callEstimates.summary"}}
        elif name == "largest_effect":
            scenario = args["scenario"]
            values = self.report["scenarios"][scenario]
            levers = ("E1", "E2", "E3", "E4", "E5")
            maximum = max(values[key] for key in levers)
            result = self.metric_rows("get_metrics", {"scenario": scenario,
                                      "metrics": [key for key in levers if values[key] == maximum]})
        elif name == "get_input":
            code, scenario = args["code"], args["scenario"]
            if code in FACT_ROWS:
                _, label, value, unit, source, _, _ = FACT_ROWS[code]
            else:
                _, label, unit, low, base, high, source, _, _ = PARAM_ROWS[code]
                index = SCENARIOS.index(scenario) if code in SCEN else 1
                value = (low, base, high)[index]
            if self.overrides and code in self.overrides["values"]:
                source, value = self.overrides["source"], self.overrides["values"][code]
            result = {f"input.{scenario}.{code}": {"label": label, "value": value, "unit": unit,
                      "source": source, "code": code, "scenario": scenario}}
        else:
            result = self.metric_rows(name, args)
        self.evidence.update(result)
        # Провайдеру нужны адреса для выбора ответа, суммы подставляются локально.
        return {"refs": list(result)}

    def metric_rows(self, name, args):
        scenario = args["scenario"]
        current = self.report["scenarios"][scenario]
        before, after = None, current
        context = {}
        if name == "simulate":
            code, value = args["parameter"], args["value"]
            if value not in question_numbers(self.question):
                raise ValueError("Значение гипотезы должно встречаться в вопросе с учётом единиц")
            changes = {**(self.overrides or {}).get("values", {}), code: value}
            hypothetical = build_report({"source": "Гипотеза из вопроса", "values": changes})
            before, after = current, hypothetical["scenarios"][scenario]
            context["hypothesis"] = {"code": code, "label": PARAM_ROWS[code][1],
                                     "value": value, "unit": PARAM_ROWS[code][2]}
            normalized = int(value) if int(value) == value else value
            prefix = f"whatif.{code}.{normalized}"
        elif name == "compare_pilot":
            before = self.baseline["scenarios"][scenario]
            context["measurements"] = self.overrides
            prefix = "pilot"
        elif name == "get_metrics":
            prefix = "metric"
        else:
            raise ValueError("Неизвестный инструмент")
        result = {}
        for metric in args["metrics"]:
            row = {**self.report["metricDefinitions"][metric], **context, "scenario": scenario,
                   "value": after[metric], "source": f"scenarios.{scenario}.{metric}"}
            if metric == "pb":
                row["horizonMonths"] = self.report["paybackHorizonMonths"]
            if before is not None:
                row["before"] = before[metric]
                row["delta"] = (round(after[metric] - before[metric], 6)
                                if None not in (before[metric], after[metric]) else None)
            result[f"{prefix}.{scenario}.{metric}"] = row
        return result


def valid(value, schema):
    if "enum" in schema:
        return value in schema["enum"]
    match schema["type"]:
        case "object":
            props = schema["properties"]
            return isinstance(value, dict) and value.keys() == props.keys() and all(
                valid(value[key], item) for key, item in props.items())
        case "array":
            return (isinstance(value, list) and schema["minItems"] <= len(value) <= schema["maxItems"]
                    and all(valid(v, schema["items"]) for v in value))
        case "number":
            return type(value) in (int, float) and math.isfinite(value)
        case "string":
            return isinstance(value, str) and 0 < len(value) <= 120
    return False

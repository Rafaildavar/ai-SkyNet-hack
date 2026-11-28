"""Собирает учебные материалы для помощника Академии из данных рабочего места (task04/data).

Запуск: python -m dialog_agent.build_materials
Результат — materials/*.md: скрипт звонка, чек-лист качества и методичка продаж (СВАТ, возражения,
аргументы под потребности, удержание, подходы по типам клиентов). Инструмент guide ищет по разделам «## …»."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "task04" / "data"
OUT = ROOT / "materials"


def load(name):
    return json.loads((DATA / name).read_text("utf-8"))


def script(check):
    lines = ["# Упрощённый скрипт звонка", "",
             "Источник: чек-лист организаторов и упрощённый скрипт SkyNet. Шаги идут по порядку; шаг можно пропустить, только если он не нужен в этом звонке.", ""]
    extra = {"S6": "Как отрабатывать: техника СВАТ — Согласие (признать позицию клиента), Вопрос (что стоит за возражением), "
                   "Аргумент (от потребности клиента), Ток (направляющий вопрос к следующему шагу). Готовые ответы на частые возражения — в методичке продаж."}
    for s in check["script"]:
        lines += [f"## {s['id']} · {s['name']}", "", s["rule"] + "." + (" " + extra[s["id"]] if s["id"] in extra else ""), ""]
    p = check["profit"]
    lines += [f"## {p['name']}: итог звонка для компании", "", p["rule"], ""]
    return "\n".join(lines)


def checklist(check, criteria):
    lines = ["# Чек-лист качества звонка", "",
             "Каждая компетенция оценивается по шкале от 1 до 7 по положительным и отрицательным индикаторам.", "", "## Шкала оценки", ""]
    lines += [f"- {s['score']} — {s['rule']}" for s in check["scale"]] + [""]
    for k in check["competencies"]:
        lines += [f"## {k['id']} · {k['name']}", "", f"Канал: {k['channel']}.", "",
                  "Что делать (положительные индикаторы): " + "; ".join(k["positive"]) + ".", "",
                  "Чего избегать (отрицательные индикаторы): " + "; ".join(k["negative"]) + ".", ""]
    lines += ["## Критичные правила честных условий", ""]
    lines += [f"- {c['id']} · {c['name']} (вес {c['weight']}): {c['rule']}" for c in criteria] + [""]
    return "\n".join(lines)


def playbook(pb, appr):
    lines = ["# Методичка продаж: стиль, возражения и аргументы", "",
             "Что почитать продавцу SkyNet: эта методичка, упрощённый скрипт звонка и чек-лист качества в разделе материалов Академии. "
             "Всё составлено по реальным условиям каталога — скрывать цену или условия нельзя.", "",
             "## Стиль продаж", "",
             "Продаём через потребность клиента, а не через давление. Сначала присоединяемся к клиенту и задаём вопросы, затем предлагаем тариф "
             "с привязкой к тому, что клиент сказал, называем полную стоимость до согласия, отвечаем на каждый вопрос и в конце подводим итог. "
             "Короткие блоки условий, после каждого — вопрос клиенту («Как вам такой вариант?»), без длинных монологов.", "",
             "## Техника СВАТ для работы с возражениями", "", pb["note"], "",
             "Порядок: Согласие — признать позицию клиента; Вопрос — узнать, что стоит за возражением; Аргумент — от потребности клиента; "
             "Ток — направляющий вопрос к следующему шагу.", ""]
    for o in pb["objections"].values():
        lines += [f"## Возражение: {o['label']}", "",
                  f"Согласие: «{o['agree']}»", "", f"Вопрос: «{o['ask']}»", "", f"Аргумент: {o['argue']}", "", f"Ток: «{o['lead']}»", ""]
    lines += ["## Аргументы под потребности клиента", ""]
    lines += [f"- {n['label']}: {n['argument']}." for n in pb["needs"].values()] + [""]
    lines += ["## Как успокоить раздражённого клиента", ""] + [f"- {x}." for x in pb["deescalation"]] + [""]
    lines += ["## Удержание и повторный контакт", ""] + [f"- {r['action']}" for r in pb["retention"]] + [""]
    for seg in appr["segments"].values():
        offers = [o["text"] for o in seg["offers"] if o.get("status") == "confirmed"]
        if offers:
            lines += [f"## Тип клиента: {seg['name']}", "", f"Как узнать: {seg['how']}.", "",
                      "Что можно предложить (подтверждённые условия): " + "; ".join(offers) + ".", ""]
    return "\n".join(lines)


def main():
    check, pb, appr = load("checklist.json"), load("playbook.json"), load("approaches.json")
    OUT.mkdir(exist_ok=True)
    files = {"simplified-call-script.md": script(check), "call-quality-checklist.md": checklist(check, load("criteria.json")),
             "sales-playbook.md": playbook(pb, appr)}
    for name, text in files.items():
        (OUT / name).write_text(text, "utf-8")
        print(f"materials/{name}: {text.count(chr(10) + '## ')} разделов")


if __name__ == "__main__":
    main()

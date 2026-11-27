"""Учебная выборка звонков команды для дашбордов: 3 отдела, 12 менеджеров, 4 недели.

Каждая запись — то, что наш разбор (meta.analyze) выдаёт по звонку: шаги скрипта, баллы 1–7,
итог, завершение, полная цена до согласия, возражения и их отработка (СВАТ), нервный клиент и
реакция менеджера, вовлечённость клиента, профит. У менеджеров разные сильные и слабые стороны и
разная скорость роста после разборов, чтобы дашборды показывали реальные различия.
Данные учебные и помечены так в интерфейсе. Запуск: python tools/gen_team.py
"""
import json
import random
from pathlib import Path

R = random.Random(2911)
OUT = Path(__file__).resolve().parent.parent / "data" / "team.json"

DEPTS = {
    "sales": {"name": "Продажи (заявки с сайта)", "topics": ["Подключение и смена тарифа"] * 6 + ["Дорогой тариф"] * 2},
    "support": {"name": "Поддержка", "topics": ["Пропал интернет"] * 3 + ["Низкая скорость"] * 2 + ["Не работает роутер"] * 3},
    "retention": {"name": "Удержание", "topics": ["Отключение и расторжение"] * 4 + ["Дорогой тариф"] * 3},
}
# менеджер: отдел, базовый уровень, сильные и слабые компетенции, рост за неделю после разборов
MANAGERS = [
    ("Марина К.", "sales", 5.2, ["K1", "K8"], ["K4", "K5"], 0.20),
    ("Владислав Р.", "sales", 5.6, ["K2", "K3", "K9"], ["K4", "K10"], 0.15),
    ("Игорь С.", "sales", 4.6, ["K7"], ["K2", "K5", "K11"], 0.05),
    ("Анна Л.", "sales", 6.1, ["K2", "K3", "K5"], ["K8"], 0.10),
    ("Ольга Т.", "support", 4.9, ["K6"], ["K5", "K9"], 0.12),
    ("Денис В.", "support", 4.2, ["K9"], ["K6", "K11", "K5"], 0.02),
    ("Алексей П.", "support", 5.4, ["K6", "K11"], ["K7"], 0.18),
    ("Карина М.", "support", 5.0, ["K1"], ["K4", "K10"], 0.10),
    ("Сергей Н.", "retention", 5.5, ["K4", "K11"], ["K8"], 0.14),
    ("Юлия Ф.", "retention", 4.7, ["K6"], ["K4", "K3"], 0.20),
    ("Тимур А.", "retention", 5.8, ["K4", "K9"], ["K5"], 0.06),
    ("Екатерина Б.", "retention", 4.4, ["K1"], ["K11", "K6", "K4"], 0.08),
]
COMPS = [f"K{i}" for i in range(1, 11)]
OBJ = {"sales": ["price", "price", "think", "rent", "competitor", "doubt"], "support": ["quality", "quality", "doubt", "think"],
       "retention": ["cancel", "price", "competitor", "think", "quality"]}
RUB = {"sales": 9000, "support": 2500, "retention": 12000}  # ориентир годовой выручки клиента, ₽


def clamp(x, a, b):
    return max(a, min(b, x))


def call(i, m, week):
    name, dept, base, strong, weak, growth = m
    lvl = base + growth * (week - 1) * (1 if R.random() > .15 else 0)
    comp = {}
    for k in COMPS:
        v = lvl + (1.1 if k in strong else 0) - (1.6 if k in weak else 0) + R.gauss(0, .8)
        comp[k] = int(round(clamp(v, 1, 7)))
    angry = R.random() < (0.10 if dept == "sales" else 0.24 if dept == "support" else 0.30)
    if angry:
        comp["K11"] = int(round(clamp(lvl + (1.2 if "K11" in strong else 0) - (2 if "K11" in weak else 0) + R.gauss(0, 1), 1, 7)))
    q = sum(comp[k] for k in COMPS) / len(COMPS)  # общий уровень звонка
    p = lambda base_p: clamp(base_p + (q - 4.5) * .13 + R.gauss(0, .05), .02, .98)
    sales_like = dept in ("sales", "retention")
    steps = {}
    for s, bp in [("S1", .82), ("S2", .78), ("S3", .9), ("S4", .62), ("S5", .7), ("S6", .55), ("S7", .6), ("S8", .8), ("S9", .38)]:
        if not sales_like and s in ("S4", "S5"):
            steps[s] = None
            continue
        r = R.random()
        steps[s] = 1 if r < p(bp) else .5 if r < p(bp) + .2 else 0
    if steps["S9"] == 1 and comp["K5"] < 4:
        steps["S9"] = .5
    closing = "full" if steps["S9"] == 1 else "partial" if steps["S9"] == .5 else "none"
    objs = []
    for _ in range(R.choice([0, 1, 1, 2]) if sales_like else R.choice([0, 0, 1])):
        t = R.choice(OBJ[dept])
        h = int(clamp(round((comp["K4"] - 1) / 6 * 4 + R.gauss(0, .7)), 0, 4))
        objs.append({"type": t, "handled": h})
    if angry:
        objs.append({"type": "anger", "handled": int(clamp(round((comp["K11"] - 1) / 6 * 4 + R.gauss(0, .6)), 0, 4))})
    weak_obj = any(o["handled"] < 3 for o in objs)
    if dept == "support":
        outcome = "resolved" if R.random() < p(.78) else "callback"
    elif dept == "retention":
        outcome = "retained" if R.random() < p(.52) - (.12 if weak_obj else 0) else "churn"
    else:
        r = R.random()
        outcome = "connect" if r < p(.5) - (.12 if weak_obj else 0) else "think" if r < .82 else "refuse"
    success = outcome in ("connect", "resolved", "retained")
    c4 = R.random() < (p(.8) if sales_like else .97)
    eng0 = clamp(58 + (q - 4.5) * 6 + R.gauss(0, 7), 20, 92)
    mono = R.random() < clamp(.45 - (comp["K7"] - 4) * .1, .05, .8)
    slope = (4 if success else -6) + (q - 4.6) * 2 - (5 if mono else 0)  # неудачные звонки «гаснут» к середине
    curve = [round(clamp(eng0 + j * slope + (-(4 if mono and j == 2 else 0)) + R.gauss(0, 4), 5, 100)) for j in range(5)]
    angry_reaction = None
    if angry:
        angry_reaction = "kept" if comp["K11"] >= 5 else "dry" if comp["K11"] >= 3 else "raised"
    profit = 1 if success and (R.random() < p(.72)) else 0
    upsell_lost = success and profit == 0
    return {
        "id": f"C{i:04d}", "week": week, "dept": dept, "manager": name, "topic": R.choice(DEPTS[dept]["topics"]),
        "durationSec": int(clamp(R.gauss(260 if sales_like else 200, 70), 60, 720)), "outcome": outcome, "success": success,
        "steps": steps, "comp": comp, "compAvg": round(q, 2), "closing": closing, "fullPriceBeforeAgree": c4 if sales_like else None,
        "objections": objs, "angry": angry, "angryReaction": angry_reaction, "engagement": round(sum(curve) / 5), "engagementCurve": curve,
        "monologue": mono, "clientShare": round(clamp(38 + (comp["K7"] - 4) * 4 - (12 if mono else 0) + R.gauss(0, 6), 8, 60)),
        "quietAgree": success and R.random() < clamp(.25 - (q - 4.5) * .06, .03, .5),
        "profit": profit, "lostRub": (RUB[dept] if not success else RUB[dept] // 3 if upsell_lost else 0),
        "priceRisk": sales_like and success and (not c4 or R.random() < .25),
        "reviewed": R.random() < (.35 + week * .12), "ropAgree": R.random() < .84,
    }


def main():
    calls, i = [], 1
    for week in range(1, 5):
        for m in MANAGERS:
            for _ in range(R.randint(12, 18)):
                calls.append(call(i, m, week))
                i += 1
    # повтор той же ошибки через 2 недели после разбора: чем медленнее рост, тем чаще
    repeat = {m[0]: round(clamp(.55 - m[5] * 2 + R.gauss(0, .05), .08, .7), 2) for m in MANAGERS}
    out = {"note": "Учебная выборка: сгенерирована tools/gen_team.py (seed 2911), чтобы показать дашборды. В пилоте те же поля заполняет разбор реальных звонков.",
           "weeks": ["3–9 ноя", "10–16 ноя", "17–23 ноя", "24–27 ноя"],
           "depts": [{"id": k, "name": v["name"]} for k, v in DEPTS.items()],
           "managers": [{"name": m[0], "dept": m[1], "email": f"{m[0].split()[0].lower()}@example.skynet"} for m in MANAGERS],
           "repeatAfterReview": repeat, "calls": calls}
    names = {"Марина": "marina", "Владислав": "vladislav", "Игорь": "igor", "Анна": "anna", "Ольга": "olga", "Денис": "denis", "Алексей": "aleksey",
             "Карина": "karina", "Сергей": "sergey", "Юлия": "yulia", "Тимур": "timur", "Екатерина": "ekaterina"}
    for m in out["managers"]:
        m["email"] = names[m["name"].split()[0]] + "@example.com"
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(len(calls), "звонков →", OUT)


if __name__ == "__main__":
    main()

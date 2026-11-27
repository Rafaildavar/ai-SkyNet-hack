"""Сквозной прогон одной командой: запись звонка → разбор → письмо оператору.

    python tools/e2e.py звонок.mp3 [--mode local|hybrid] [--out папка]

Цепочка: ffmpeg → каналы/голоса → распознавание (GigaAM-v4, запасной whisper) → роли →
признаки голоса и эмоции (GigaAM-Emo + правило громкости) → факты C3–C5, скрипт S1–S9,
компетенции K1–K12 → клиент (что хочет, возражения, как убедить, риски) → письмо оператору.
Пишет review.json (полный разбор), report.md (для РОПа) и letter.txt (оператору); печатает сводку и время узлов.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from signal_review import audio, data, meta  # noqa: E402

WHO = {"o": "Оператор", "c": "Клиент"}
TIPS = {  # как улучшить: что делать и пример фразы (те же, что в интерфейсе)
    "K1": ("Начинать с имени, компании и цели звонка, затем вопрос клиенту.", "«Добрый день, SkyNet, меня зовут Марина. Звоню по вашей заявке — удобно две минуты?»"),
    "K2": ("Задавать минимум два вопроса о задачах: кто пользуется и для чего.", "«Кто дома будет пользоваться интернетом и для чего чаще всего?»"),
    "K3": ("Называть один-два тарифа и связывать свойство с выгодой клиента.", "«Для созвонов вдвоём и игр подойдёт 400 Мбит/с: никто никому не мешает».",),
    "K4": ("Отрабатывать возражение по СВАТ: согласиться, уточнить, аргументировать от потребности, направляющий вопрос.", "«Понимаю. Вы сравниваете с текущим провайдером? После акции 750 ₽, при годовой оплате 700 ₽. Записываю на завтра?»"),
    "K5": ("Заканчивать резюме: тариф, цена по акции и после, дата и время, адрес, оборудование.", "«Итак: 100 Мбит/с, 1300 ₽ за 4 месяца, затем 750 ₽; мастер завтра в 16:00; роутер свой. Всё верно?»"),
    "K6": ("Повторять слова клиента и присоединяться к его ситуации.", "«Понимаю, без интернета вечером работать неудобно. Давайте разберёмся».",),
    "K7": ("Не говорить дольше 30 секунд подряд: после блока условий — вопрос клиенту.", "«Как вам такой вариант?»"),
    "K8": ("Описывать, как это будет у клиента, с примерами из его жизни.", "«Вечером сериал, сын играет — и ничего не тормозит»."),
    "K9": ("Проговаривать подключение по шагам.", "«Мастер придёт завтра в 16:00, проведёт кабель, настроит роутер и покажет личный кабинет»."),
    "K10": ("Убрать «нету», «не совсем», «условно»; ровный темп и громкость.", "Вместо «аренды нету» — «роутер можно купить у техника или взять свой»."),
    "K11": ("С нервным клиентом: не оправдываться, признать проблему, дать шаг и срок.", "«Понимаю ваше раздражение. Оформляю выезд мастера на завтра с 10 до 12 и сам проверю заявку»."),
}


def letter(r: dict, operator: str = "Коллега") -> str:
    cp, cl = r["competencies"], r["client"]
    good = sorted([c for c in cp["items"] if c["score"] and c["score"] >= 6], key=lambda c: -c["score"])[:2]
    weak = sorted([c for c in cp["items"] if c["score"] is not None and c["score"] <= 4], key=lambda c: c["score"])[:2]
    facts = [f for f in r["findings"] if f["verdict"] in ("miss", "partial")][:1]
    L = [f"{operator}, добрый день!", "", "Разобрали ваш звонок. Коротко — что получилось и что попробовать в следующий раз.", ""]
    if good:
        L += ["Что получилось:"] + [f"• {c['name']} — {c['score']} из 7" for c in good] + [""]
    if weak or facts:
        L.append("Над чем поработать (не больше двух вещей):")
        for f in facts:
            L += [f"• {f['title']} (реплики {', '.join(f['evidence'])})"] + ([f"  {f['suggestion']}"] if f.get("suggestion") else [])
        for c in weak[: 2 - len(facts)]:
            t = TIPS.get(c["id"])
            L += [f"• {c['name']} — {c['score']} из 7" + (f": {c['neg'][0]['text']}" if c["neg"] else "")]
            if t:
                L += [f"  Что делать: {t[0]}", f"  Скажите так: {t[1]}"]
        L.append("")
    if cl["actions"]:
        L += ["С этим клиентом:"] + [f"• {a}" for a in cl["actions"][:2]] + [""]
    L += ["Давайте 10 минут послушаем звонок вместе и отрепетируем фразы.", "", "Руководитель отдела"]
    return "\n".join(x for x in L if x is not None)


def report(r: dict, turns: list[dict], timing: dict) -> str:
    cp, cl, sc = r["competencies"], r["client"], r["script"]
    L = [f"# Разбор звонка", "", f"Тема: {r['topic']} ({r['topicModel']}) · итог: {cl['outcome']['label']} · вовлечённость клиента {cl['engagement']}/100 · настрой: {cl['mood']}",
         f"Скрипт: {sc['done']} из {sc['total']} · компетенции: {cp['avg']} из 7 · профит: {cp['profit']['value']} · голос оператора: {cl['operatorVoice'].get('label', '—')}", "",
         "## Компетенции", "| Код | Компетенция | Балл | Минусы |", "|---|---|---|---|"]
    L += [f"| {c['id']} | {c['name']} | {c['score'] if c['score'] is not None else 'н/о'} | {'; '.join(n['text'] for n in c['neg'])} |" for c in cp["items"]]
    L += ["", "## Обязательные факты"] + [f"- {f['criterion']} {f['verdict']}: {f['title']} ({', '.join(f['evidence'])})" for f in r["findings"]]
    L += ["", "## Клиент", f"Хочет: {cl.get('goalLLM') or cl['goal']}"] + [f"- Риск: {x}" for x in cl["risks"]] + [f"- Действие: {x}" for x in cl["actions"]]
    L += ["", "## Расшифровка"] + [f"- {t['id']} {t['time']} {WHO[t['role']]}: {t['text']}" for t in turns]
    L += ["", "## Время узлов", ", ".join(f"{k}: {v} с" for k, v in timing.items())]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--mode", default="local", choices=["local", "hybrid"])
    ap.add_argument("--out", default="e2e_out")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    timing = {}
    t = time.time()
    p = audio.process(a.audio)
    timing["аудио (распознавание, роли, голос)"] = round(time.time() - t, 1)
    turns = data.prepare_turns(p["turns"])
    t = time.time()
    r = meta.analyze({"id": Path(a.audio).stem, "turns": turns, "audio": p["audio"]}, a.mode)
    timing["разбор (факты, скрипт, компетенции, клиент)"] = round(time.time() - t, 1)
    (out / "review.json").write_text(json.dumps({"turns": turns, "audio": p["audio"], "review": r}, ensure_ascii=False, indent=1), "utf-8")
    (out / "report.md").write_text(report(r, turns, timing), "utf-8")
    (out / "letter.txt").write_text(letter(r), "utf-8")
    cp, cl = r["competencies"], r["client"]
    print(f"Распознавание: {p['audio']['asr']} · {'стерео' if p['audio']['stereo'] else 'моно'} · {len(turns)} реплик")
    print(f"Тема: {r['topic']} · итог: {cl['outcome']['label']} · компетенции {cp['avg']} из 7 · скрипт {r['script']['done']}/{r['script']['total']}")
    print(f"Клиент: вовлечённость {cl['engagement']}/100, настрой «{cl['mood']}» · голос оператора: {cl['operatorVoice'].get('label', '—')}")
    print("Время:", ", ".join(f"{k} {v} с" for k, v in timing.items()))
    print(f"Файлы: {out}/review.json, {out}/report.md, {out}/letter.txt")


if __name__ == "__main__":
    main()

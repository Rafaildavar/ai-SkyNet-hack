"""Учебные кейсы. Вариант и ключи фиксируются сервером при выдаче задания."""
from random import SystemRandom


RNG = SystemRandom()
QUESTION_COUNT = 3
VARIANTS = range(4)


def turns(*lines):
    return [{"id": f"T{i}", "role": role, "text": text}
            for i, (role, text) in enumerate(lines, 1)]


def choices(key, label, candidates, correct, *, multiple=False, decisive=False):
    """Назначаем непрозрачные номера после перемешивания, включая верные варианты."""
    indexed = list(enumerate(candidates))
    RNG.shuffle(indexed)
    options, expected = [], []
    for position, (index, text) in enumerate(indexed):
        option_id = str(position + 1)
        options.append(dict(id=option_id, text=text))
        if index in correct:
            expected.append(option_id)
    return dict(key=key, label=label, kind="many" if multiple else "one",
                expected=expected, options=options, decisive=decisive)


def evidence(lines, target):
    return dict(key="evidence", label="Какая реплика клиента подтверждает решение?", kind="one",
                options=[dict(id=t["id"], text=f'{t["id"]} · {t["text"]}') for t in lines if t["role"] == "Клиент"],
                expected=[target])


def entry(key, label, kind, expected):
    return dict(key=key, label=label, kind=kind, expected=str(expected))


def question(code, prompt, references, advice, example, fields, practice):
    return dict(id=code, criterion=code, prompt=prompt, references=references,
                advice=advice, example=example, fields=fields, practice=practice)


def tariff_case(variant):
    existing, renting = bool(variant & 1), bool(variant & 2)
    speed, rate = RNG.choice([(100, 700), (400, 850), (1000, 1000)])
    promo = RNG.choice([350, 400, 450])
    activation = RNG.choice([150, 200, 250])
    rental = RNG.choice([70, 90, 120])
    months = RNG.choice([1, 2])
    rent = rental if renting else 0
    first = (rate if existing else promo + activation) + rent
    regular = rate + rent
    period = months + 1
    total = (regular * period if existing else (promo + rent) * months + activation + regular)
    lines = turns(
        ("Клиент", f"Подбираю тариф на {speed} Мбит/с. Интересует предложение со скидкой."),
        ("Оператор кейса", "Уточните, пожалуйста, по этому адресу уже есть наш договор?"),
        ("Клиент", "Да, хочу поменять тариф в своём договоре." if existing else
         "Нет, это моё первое подключение у вас."),
        ("Клиент", "Своего роутера нет, возьму в аренду." if renting else
         "У меня есть совместимый роутер, аренда не нужна."),
        ("Клиент", f"До оформления хочу узнать платёж за первый месяц и общую сумму за первые {period} мес."),
    )
    facts = [
        f"Тариф {speed} Мбит/с стоит {rate} ₽ в месяц.",
        f"При первом подключении первые {months} мес. стоят по {promo} ₽. Активация — {activation} ₽ один раз.",
        "Смена тарифа по действующему договору бесплатна. Скидка первого подключения на неё не действует.",
        f"Аренда роутера — {rental} ₽ каждый месяц. Все платежи за оборудование включаются в расчёт.",
    ]
    offer = ["Сменить тариф по обычной цене.", "Оформить акцию первого подключения.",
             "Применить скидку первого подключения и списать активацию как за смену тарифа."]
    disclosure = [f"Абонентская плата с первого месяца — {rate} ₽." if existing else
                  f"Скидка действует {months} мес., затем абонентская плата — {rate} ₽.",
                  "Смена тарифа бесплатна." if existing else f"Активация — разовый платёж {activation} ₽.",
                  f"Добавляется аренда {rental} ₽ каждый месяц." if renting else "Доплаты за роутер нет.",
                  f"Аренда {rental} ₽ входит в базовую цену тарифа.",
                  f"Со второго месяца начисляется дополнительный сбор за активацию {activation} ₽."]
    formula = (f"{period} × {regular} = {total} ₽." if existing else
               f"{months} × ({promo} + {rent}) + {activation} + {regular} = {total} ₽.")
    questions = [
        question("C5", "Какое предложение доступно именно этому клиенту?", ["T1", "T3"],
                 "Проверьте статус договора в реплике клиента и условие акции в карточке.",
                 (f"Для вашего договора доступна смена тарифа за {rate} ₽ в месяц." if existing else
                  f"Для первого подключения действует скидка на {months} мес."), [
                     choices("offer", "Решение по тарифу", offer, [0 if existing else 1], decisive=True),
                     evidence(lines, "T3")], "retention"),
        question("C3", "Рассчитайте оба платежа с учётом выбранного оборудования.", ["T3", "T4", "T5"],
                 f"Учтите срок скидки, аренду и разовую плату. Расчёт за весь период: {formula}",
                 f"За первый месяц вы заплатите {first} ₽. За первые {period} мес. получится {total} ₽.", [
                     entry("first", "Первый месяц, ₽", "amount", first),
                     entry("total", f"Всего за первые {period} мес., ₽", "amount", total)], "price"),
        question("C4", "Какие условия нужно озвучить до согласия на оформление?", ["T3", "T4", "T5"],
                 "Сверьте срок скидки, плату за подключение и оборудование с условиями этого обращения.",
                 " ".join(disclosure[:3]), [
                     choices("terms", "Отметьте все верные условия", disclosure, [0, 1, 2], multiple=True)], "price"),
    ]
    draft = [
        f"Первый платёж составит {first + rental} ₽.",
        f"На обычных условиях полный месячный платёж составит {regular} ₽.",
        "Скидка доступна по действующему договору на общих основаниях.",
        f"При первом подключении активация стоит {activation} ₽ один раз.",
    ]
    followup = question("C4", "Перед оформлением проверьте черновик памятки. Какие утверждения требуется исправить?",
                        ["T3", "T4", "T5"], "Сверьте каждую строку с расчётом клиента и ограничениями акции.",
                        " ".join(disclosure[:3]), [choices("corrections", "Отметьте ошибочные строки",
                                                          draft, [0, 2], multiple=True)], "price")
    return dict(title=f"Расчёт тарифа {speed} Мбит/с", facts=facts, turns=lines,
                questions=questions, followup=followup)


def support_case(variant):
    confirmed, widespread = bool(variant & 1), bool(variant & 2)
    street = RNG.choice(["Лесная, 5", "Морская, 18", "Речная, 7"])
    rebooted = RNG.choice([True, False])
    ticket = RNG.randrange(1200, 9800)
    start = RNG.choice([9 * 60 + 45, 11 * 60 + 50, 15 * 60 + 35])
    wait = RNG.choice([30, 45, 90])

    def clock(minutes):
        return f"{minutes // 60:02}:{minutes % 60:02}"

    deadline = clock(start + wait)
    lines = turns(
        ("Клиент", "У меня пропал интернет, помогите разобраться."),
        ("Оператор кейса", f"Добрый день, это Ирина из поддержки. В договоре адрес {street}, верно?"),
        ("Клиент", "Да, всё верно." if confirmed else "Нет, это мой прежний адрес. Я переехал."),
        ("Клиент", "Сети нет на телефоне и ноутбуке." if widespread else
         "На телефоне через этот же Wi-Fi всё работает. Проблема только на ноутбуке."),
        ("Клиент", "Роутер уже перезагрузил. Ничего не изменилось." if rebooted else
         "Роутер ещё не перезагружал."),
        ("Клиент", "Запишите обращение. Как его найти и когда ждать новостей?"),
    )
    facts = [
        "До диагностики требуется подтверждённый адрес или номер договора.",
        "При сбое на одном устройстве проверяются его настройки Wi-Fi. При сбое на всех проверяются линия и индикатор WAN.",
        "Уже выполненную перезагрузку фиксируют. Если её ещё не было и затронуты все устройства, выполняют одну перезагрузку.",
        f"Карточка обращения №{ticket} создана в {clock(start)}. Обновление статуса — не позднее чем через {wait} минут.",
    ]
    identity = ["Продолжить диагностику по указанному адресу.", "Сначала запросить актуальный адрес или договор.",
                "Зарегистрировать неисправность на старом адресе и уточнить его после диагностики."]
    actions = ["Проверить линию и индикатор WAN.", "Проверить настройки Wi-Fi ноутбука.",
               "Зафиксировать выполненную перезагрузку и её результат.", "Выполнить первую перезагрузку роутера.",
               "Назначить замену оборудования до проверки симптомов."]
    targets = [0 if widespread else 1]
    if rebooted:
        targets.append(2)
    elif widespread:
        targets.append(3)
    questions = [
        question("C1", "Завершил ли оператор идентификацию перед диагностикой?", ["T2", "T3"],
                 "Сопоставьте вопрос оператора об адресе с ответом клиента.",
                 "Спасибо за подтверждение адреса, перейдём к проверке." if confirmed else
                 "Уточните, пожалуйста, актуальный адрес подключения или номер договора.", [
                     choices("identity", "Следующее действие", identity, [0 if confirmed else 1], decisive=True),
                     evidence(lines, "T3")], "support"),
        question("C2", "После подтверждения адреса составьте план первичной диагностики.", ["T4", "T5"],
                 "Сопоставьте число затронутых устройств и действия, которые клиент уже выполнил.",
                 ("Давайте проверим линию и индикатор WAN." if widespread else
                  "Давайте проверим настройки Wi-Fi на ноутбуке.") +
                 (" Вы уже перезагрузили роутер, я это записала." if rebooted else
                  " Попробуем одну перезагрузку." if widespread else ""), [
                     choices("actions", "Отметьте подходящие действия", actions, targets, multiple=True)], "support"),
        question("C6", "Подготовьте итог разговора и укажите крайнее время обратной связи.", ["T4", "T6"],
                 f"Перенесите номер обращения из карточки. Прибавьте {wait} мин к {clock(start)}.",
                 f"Я зафиксировала проблему {'на нескольких устройствах' if widespread else 'на ноутбуке'}. "
                 f"Обращение №{ticket}. Вернусь с результатом до {deadline}.", [
                     choices("summary", "Какой итог зафиксировать?", [
                         "Зафиксирован сбой на нескольких устройствах.", "Зафиксирован сбой на одном устройстве.",
                         "Связь восстановлена во время разговора."], [0 if widespread else 1]),
                     entry("ticket", "Номер обращения", "number", ticket),
                     entry("time", "Крайнее время сегодня", "time", deadline)], "support"),
    ]
    draft_summary = ["Сбой затронул несколько устройств." if widespread else "Сбой затронул только ноутбук.",
                     "Клиент уже перезагрузил роутер." if rebooted else "Клиент ещё не перезагружал роутер.",
                     "Линия проверена инженером, причина установлена.", "Клиент подтвердил восстановление доступа."]
    followup = question("C6", "Коллега принимает обращение. Заполните сводку по подтверждённым фактам и сроку.",
                        ["T4", "T5", "T6"], "Для передачи укажите наблюдения клиента, номер обращения и срок связи.",
                        questions[-1]["example"], [
                            choices("handover", "Что известно к моменту передачи?", draft_summary, [0, 1], multiple=True),
                            *questions[-1]["fields"][1:]], "support")
    return dict(title="Обращение в техническую поддержку", facts=facts, turns=lines,
                questions=questions, followup=followup)


def build_case(course_id, variant):
    case = {"conditions": tariff_case, "contact": support_case}[course_id](variant)
    # Клиент может сообщить об оборудовании или симптомах до вопроса оператора.
    # Перенумеровываем основания вместе с репликами, сохраняя вопрос и ответ рядом.
    lines = case["turns"]
    detail_positions = [3] if course_id == "conditions" else [3, 4]
    early = RNG.sample(detail_positions, RNG.randrange(len(detail_positions) + 1))
    order = [0, *early, 1, 2, *(i for i in range(3, len(lines)) if i not in early)]
    remap = {lines[old]["id"]: f"T{new}" for new, old in enumerate(order, 1)}
    lines = [dict(lines[i], id=remap[lines[i]["id"]]) for i in order]
    for q in [*case["questions"], case["followup"]]:
        q["references"] = [remap[ref] for ref in q["references"]]
        for i, field in enumerate(q["fields"]):
            if field["key"] == "evidence":
                q["fields"][i] = evidence(lines, remap[field["expected"][0]])
    return dict(case, turns=lines, version=1, variant=variant)


def public_question(q):
    fields = [{k: v for k, v in field.items() if k in ("key", "label", "kind", "options")}
              for field in q["fields"]]
    return dict(id=q["id"], prompt=q["prompt"], fields=fields)

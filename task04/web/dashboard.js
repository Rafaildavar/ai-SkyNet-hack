/* Дашборд РОПа: C4 по локальным разборам расшифровок и учебная сводка из data/team.json.
   Без внешних библиотек: графики — inline SVG, работает без интернета.
   На главной — проблемы и примеры из расшифровок. Графики открываются в аналитике. */
(function () {
  const C = {green: "#6fb316", navy: "#050d33", blue: "#196dff", red: "#eb5656", amber: "#f2a100", grey: "#a3aaae", teal: "#14a3a3", violet: "#7b5cff"};
  const KN = {K1: "Приветствие", K2: "Потребности", K3: "Презентация", K4: "Возражения", K5: "Завершение", K6: "Эмпатия", K7: "Управление и фокус", K8: "Визуализация", K9: "Убедительность", K10: "Грамотная речь", K11: "Стрессоустойчивость"};
  const SN = {S1: "Приветствие", S2: "Цель звонка", S3: "Адрес", S4: "Потребности", S5: "Презентация", S6: "Возражения", S7: "Оборудование", S8: "Дата визита", S9: "Резюме"};
  const OBJ = {price: "Дорого / цена после акции", think: "«Подумаю»", rent: "Нет аренды", competitor: "У конкурента дешевле", doubt: "Сомнение в выгоде", quality: "Качество связи", cancel: "Хочу отключиться", anger: "Раздражение клиента"};
  const OUT = {connect: "подключение", think: "думает", refuse: "отказ", resolved: "решено", callback: "перезвон", retained: "удержан", churn: "ушёл"};
  // советы по компетенциям: что сделать, пример фразы, упражнение на неделю
  const TIP = {
    K1: ["Начинать с имени, компании и цели звонка, затем вопрос клиенту.", "«Добрый день, SkyNet, меня зовут Марина. Звоню по вашей заявке на подключение — удобно две минуты?»", "Запишите на диктофон 5 вариантов приветствия и выберите самый живой."],
    K2: ["Задавать минимум два вопроса о задачах: кто пользуется и для чего.", "«Расскажите, кто дома будет пользоваться интернетом и для чего чаще всего — работа, фильмы, игры?»", "В каждом звонке недели задайте два вопроса о задачах до названия тарифа."],
    K3: ["Называть один-два тарифа и связывать свойство с выгодой клиента.", "«Для созвонов вдвоём и игр сына подойдёт 400 Мбит/с: никто никому не будет мешать вечером».", "Для трёх тарифов подготовьте по фразе «свойство → выгода» под типичные задачи."],
    K4: ["Отрабатывать возражение по СВАТ: согласиться, уточнить, аргументировать от потребности, задать направляющий вопрос.", "«Понимаю, важно знать цену заранее. Вы сравниваете с текущим провайдером? После акции 750 ₽, при годовой оплате 700 ₽. Записываю на завтра?»", "Разберите 3 своих возражения этой недели и перепишите ответы по СВАТ."],
    K5: ["Заканчивать резюме: тариф, цена по акции и после, дата и время, адрес, оборудование.", "«Итак: тариф 100 Мбит/с, 1300 ₽ за 4 месяца, затем 750 ₽; мастер завтра в 16:00 на Лесную, 12; роутер берёте свой. Всё верно?»", "Сделайте шпаргалку-резюме из 5 пунктов и проговаривайте её в каждом звонке."],
    K6: ["Повторять слова клиента и присоединяться к его ситуации.", "«Понимаю, без интернета вечером работать неудобно. Давайте разберёмся прямо сейчас».", "В каждом звонке найдите момент, чтобы перефразировать слова клиента."],
    K7: ["Не говорить дольше 30 секунд подряд: после блока условий — вопрос клиенту.", "«Как вам такой вариант?» / «Что из этого для вас важнее?»", "Прослушайте свой самый длинный монолог и разбейте его вопросами."],
    K8: ["Описывать, как это будет у клиента, с примерами из его жизни.", "«Вечером вы смотрите сериал, сын играет, и ничего не тормозит — 400 Мбит/с хватает на всех».", "Подготовьте по одному образу для работы из дома, игр и кино."],
    K9: ["Проговаривать технологию по шагам: что будет сначала, что потом.", "«Мастер приедет завтра в 16:00, сначала проведёт кабель, затем настроит роутер и покажет личный кабинет».", "Опишите процесс подключения в 3 шагах и используйте в каждом звонке."],
    K10: ["Убрать «нету», «не совсем», «условно»; держать темп 5–6 слогов в секунду.", "Вместо «аренды нету» — «роутер можно купить у техника или взять свой».", "Отметьте 3 слова-паразита в своей записи и замените их."],
    K11: ["С нервным клиентом: не оправдываться и не повышать тон; признать проблему, назвать конкретный шаг и срок.", "«Понимаю ваше раздражение: два дня без интернета — это серьёзно. Я сейчас оформляю выезд мастера на завтра с 10 до 12 и сам проверю, что заявка ушла».", "Прослушайте запись нервного клиента и выпишите, где вы оправдывались вместо конкретного шага."]
  };
  const pct = x => Math.round(x * 100);
  const avg = a => a.length ? a.reduce((s, v) => s + v, 0) / a.length : 0;
  const f1 = x => (Math.round(x * 10) / 10).toString().replace(".", ",");
  const rub = x => Math.round(x).toLocaleString("ru-RU") + " ₽";
  const rubShort = x => x >= 1e6 ? f1(x / 1e6) + " млн ₽" : x >= 1e3 ? Math.round(x / 1e3) + " тыс. ₽" : rub(x);

  const plural = new Intl.PluralRules("ru");
  function count(n, one, few, many) {
    return n + " " + ({one, few, many}[plural.select(n)] || many);
  }
  const callNoun = n => ({one: "звонок", few: "звонка", many: "звонков"}[plural.select(n)] || "звонков");
  const callCount = n => n + " " + callNoun(n);
  const outOfCalls = n => `из ${n} ${plural.select(n) === "one" ? "звонка" : "звонков"}`;

  const zones = {
    red: "Зона риска", amber: "Требует внимания", green: "Сильный результат", grey: "Нет оценки"
  };
  function scoreZone(score) {
    if (!Number.isFinite(score)) return "grey";
    return score >= 5.4 ? "green" : score >= 4.8 ? "amber" : "red";
  }
  function checklistScore(calls) {
    const scores = calls.map(c => c.compAvg).filter(Number.isFinite);
    return scores.length ? avg(scores) : null;
  }
  function staffProfiles(names, calls) {
    return names.map(name => {
      const sample = calls.filter(c => c.manager === name);
      const score = checklistScore(sample);
      return {name, calls: sample, score, zone: scoreZone(score)};
    }).sort((a, b) => (a.score ?? Infinity) - (b.score ?? Infinity) || a.name.localeCompare(b.name, "ru"));
  }
  function staffOptions(profiles, selected, esc) {
    return profiles.map(p => `<option value="${esc(p.name)}" data-zone="${p.zone}" ${p.name === selected ? "selected" : ""}>${esc(p.name)} · ${zones[p.zone]}</option>`).join("");
  }
  function zoneOptions(selected) {
    return Object.entries(zones).map(([key, label]) => `<option value="zone:${key}" data-staff-group="${key}" data-zone="${key}" ${selected === key ? "selected" : ""}>${label}</option>`).join("");
  }
  function stepBreakdown(calls, step) {
    let full = 0, partial = 0, skipped = 0;
    for (const call of calls) {
      switch (call.steps?.[step]) {
        case 1: full++; break;
        case 0.5: partial++; break;
        case 0: skipped++; break;
      }
    }
    const missed = partial + skipped, n = full + missed;
    return {n, full, partial, skipped, missed, share: n ? missed / n : null};
  }
  function staffComparison(team, cs, st, dialogs, esc) {
    const roster = team.managers.filter(m => !st.dept || m.dept === st.dept);
    const profiles = staffProfiles(roster.map(m => m.name), cs);
    if (!profiles.length) return '<p class="empty">В отделе пока нет сотрудников.</p>';
    const dept = p => roster.find(m => m.name === p.name).dept;
    const left = profiles.find(p => p.name === st.staffLeft) || profiles[0];
    const others = profiles.filter(p => p !== left);
    const ranked = others.filter(p => p.score !== null)
      .sort((a, b) => Math.abs(b.score - left.score) - Math.abs(a.score - left.score));
    const right = others.find(p => p.name === st.staffRight) ||
      ranked.find(p => dept(p) === dept(left)) || ranked[0] || others[0];
    const byStep = profile => Object.fromEntries(Object.keys(SN).map(id => [id, stepBreakdown(profile.calls, id)]));
    const leftSteps = byStep(left), rightSteps = right && byStep(right);
    const chooser = (profile, steps, options, id, label) => {
      const d = team.depts.find(d => d.id === dept(profile));
      const examples = dialogs.filter(x => x.operator === profile.name && x.turns.length);
      const applicable = Object.values(steps).reduce((n, step) => n + step.n, 0);
      const missed = Object.values(steps).reduce((n, step) => n + step.missed, 0);
      return `<div class="staff-choice" data-zone="${profile.zone}">
        <label for="${id}">${label}</label>
        <select id="${id}" class="staff-select" data-zone="${profile.zone}">${staffOptions(options, profile.name, esc)}</select>
        <p>${esc(d?.name)} · ${callCount(profile.calls.length)} · ${profile.score === null ? "Нет оценки" : f1(profile.score) + " из 7"}</p>
        <p>Шаги с отклонением <strong>${applicable ? pct(missed / applicable) + "%" : "—"}</strong>${applicable ? " · " + missed + " из " + applicable : ""}</p>
        ${examples.length ? `<button type="button" class="staff-link" data-staff-calls="${esc(profile.name)}">Открыть примеры звонков (${examples.length})</button>` : '<small>В подборке нет расшифровок</small>'}
      </div>`;
    };
    const inputs = `<div class="staff-pair">${chooser(left, leftSteps, profiles, "staffLeft", "Сотрудник для разбора")}${right ? chooser(right, rightSteps, others, "staffRight", "Сравнить с") : ""}</div>`;
    if (!right) return inputs + '<p class="note">Для сравнения нужен второй сотрудник. Выберите другой отдел или все отделы.</p>';
    const rows = Object.entries(SN).map(([id, name]) => ({id, name, a: leftSteps[id], b: rightSteps[id]}));
    const comparable = rows.filter(r => r.a.n && r.b.n);
    const gap = r => Math.abs(pct(r.a.share) - pct(r.b.share));
    const widest = [...comparable].sort((x, y) => gap(y) - gap(x))[0];
    const common = comparable.filter(r => r.a.missed >= 2 && r.b.missed >= 2)
      .sort((x, y) => Math.min(y.a.share, y.b.share) - Math.min(x.a.share, x.b.share))[0];
    const cell = v => v.n ? `<b>${pct(v.share)}%</b><small>${v.missed} из ${v.n}</small>` : '<span class="note">Нет данных</span>';
    return inputs + `<section class="script-compare"><h3>Отклонения от скрипта</h3>
      <p class="note">Доля звонков, где шаг пропущен или выполнен частично. В расчёт входят только звонки, к которым применим шаг.</p>
      ${widest && gap(widest) > 0 ? `<p><strong>Что разобрать с сотрудником.</strong> Самый большой разрыв на шаге «${widest.name}» — ${gap(widest)} п. п. Чаще отклоняется ${esc(widest.a.share > widest.b.share ? left.name : right.name)}.</p>` : ""}
      ${common ? `<p><strong>Что проверить в скрипте.</strong> На шаге «${common.name}» отклонения есть у обоих — ${pct(common.a.share)}% и ${pct(common.b.share)}% звонков. Сопоставьте примеры перед изменением формулировки.</p>` : ""}
      <table aria-label="Отклонения по шагам скрипта"><thead><tr><th scope="col">Шаг скрипта</th><th scope="col">${esc(left.name)}</th><th scope="col">${esc(right.name)}</th></tr></thead>
      <tbody>${rows.map(r => `<tr><th scope="row"><small>${r.id}</small> ${r.name}</th><td>${cell(r.a)}</td><td>${cell(r.b)}</td></tr>`).join("")}</tbody></table>
    </section>`;
  }

  function agg(cs) {
    const n = cs.length || 1, sales = cs.filter(c => c.fullPriceBeforeAgree !== null), angry = cs.filter(c => c.angry);
    const objs = cs.flatMap(c => c.objections);
    const comp = {}; for (const k of Object.keys(KN)) { const v = cs.map(c => c.comp[k]).filter(Number.isFinite); comp[k] = v.length ? avg(v) : null; }
    const steps = {}, stepCounts = {};
    for (const id of Object.keys(SN)) {
      const counts = stepBreakdown(cs, id);
      stepCounts[id] = counts;
      steps[id] = counts.n ? (counts.full + counts.partial / 2) / counts.n : null;
    }
    return {n: cs.length, success: cs.filter(c => c.success).length / n, comp: checklistScore(cs), compK: comp, steps, stepCounts,
      closingFull: cs.filter(c => c.closing === "full").length / n, closingPartial: cs.filter(c => c.closing === "partial").length / n,
      c4: sales.length ? sales.filter(c => c.fullPriceBeforeAgree).length / sales.length : null, engagement: avg(cs.map(c => c.engagement)),
      profit: cs.filter(c => c.profit).length / n, angry: angry.length / n, angryN: angry.length, angryKept: angry.length ? angry.filter(c => c.angryReaction === "kept").length / angry.length : null,
      monologue: cs.filter(c => c.monologue).length / n, clientShare: avg(cs.map(c => c.clientShare)), quiet: cs.filter(c => c.quietAgree).length / n,
      lost: cs.reduce((s, c) => s + c.lostRub, 0), objN: objs.length, objOk: objs.length ? objs.filter(o => o.handled >= 3).length / objs.length : null,
      reviewed: cs.filter(c => c.reviewed).length / n, ropAgree: cs.some(c => c.reviewed) ? avg(cs.filter(c => c.reviewed).map(c => c.ropAgree ? 1 : 0)) : null};
  }

  // ---------- SVG-графики ----------
  function ring(v, label, color, sub) {
    const r = 34, L = 2 * Math.PI * r, val = Math.max(0, Math.min(1, v ?? 0));
    return `<figure class="ring"><svg viewBox="0 0 84 84" width="84" height="84" role="img" aria-label="${label}: ${v === null ? "нет данных" : pct(val) + "%"}"><circle cx="42" cy="42" r="${r}" fill="none" stroke="var(--soft)" stroke-width="9"/>${val > 0.005 ? `<circle cx="42" cy="42" r="${r}" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${(L * val).toFixed(1)} ${L.toFixed(1)}" transform="rotate(-90 42 42)"/>` : ""}<text x="42" y="47" text-anchor="middle" font-size="17" font-weight="800" fill="var(--ink)">${v === null ? "—" : pct(val) + "%"}</text></svg><figcaption>${label}${sub ? `<small>${sub}</small>` : ""}</figcaption></figure>`;
  }
  function donut(parts) {
    const total = parts.reduce((sum, p) => sum + p.v, 0);
    if (!total) return "";
    const totalLabel = count(total, "возражение", "возражения", "возражений");
    let offset = 0;
    const arcs = parts.map(p => {
      const share = p.v / total * 100;
      const arc = `<circle cx="60" cy="60" r="46" pathLength="100" fill="none" stroke="${p.color}"
        stroke-width="13" stroke-dasharray="${share} ${100 - share}" stroke-dashoffset="${-offset}"
        transform="rotate(-90 60 60)"/>`;
      offset += share;
      return arc;
    }).join("");
    return `<div class="donut"><svg viewBox="0 0 120 120" width="120" height="120" role="img" aria-label="${totalLabel}">
      ${arcs}<text x="60" y="63" text-anchor="middle" class="donut-total">${total}</text>
      <text x="60" y="80" text-anchor="middle" class="donut-unit">${totalLabel.split(" ")[1]}</text></svg>
      <ul class="legend">${parts.map(p => `<li><i style="background:${p.color}"></i><span>${p.label}</span><small>${p.v}</small><b>${pct(p.v / total)}%</b></li>`).join("")}</ul></div>`;
  }
  function hbars(rows, opt = {}) {
    const max = opt.max ?? Math.max(1, ...rows.map(r => r.v));
    return `<div class="hb">${rows.map(r => {
      const value = opt.fmt ? opt.fmt(r.v, r) : r.v;
      const width = Math.max(0, Math.min(100, r.v / max * 100));
      return `<div class="hbr"><span>${r.label}</span><div aria-hidden="true"><i style="width:${width}%;background:${r.color || C.green}"></i></div><b>${value}</b></div>`;
    }).join("")}</div>`;
  }
  function stacked(rows, colors, legend) {
    return `<ul class="legend inline">${legend.map((l, i) => `<li><i style="background:${colors[i]}"></i>${l}</li>`).join("")}</ul><div class="hb">${rows.map(r => { const t = r.parts.reduce((s, v) => s + v, 0);
      if (!t) return `<div class="hbr"><span>${r.label}</span><div></div><b>Нет данных</b></div>`;
      return `<div class="hbr"><span title="${r.label}">${r.label}</span><div class="stk">${r.parts.map((v, i) => `<i style="width:${(v / t * 100).toFixed(1)}%;background:${colors[i]}" title="${legend[i]}: ${pct(v / t)}%"></i>`).join("")}</div><b>${pct(r.parts[0] / t)}%</b></div>`; }).join("")}</div>`;
  }
  function breakdownTable({title, category, outcomes, result, rows}) {
    const heading = (label, color) => `<th scope="col"><i class="outcome-dot ${color}"></i>${label}</th>`;
    return `<table class="breakdown" role="table" aria-label="${title}"><thead><tr>
      <th scope="col">${category}</th><th scope="col">Распределение</th>
      ${outcomes.map(o => heading(o.label, o.color)).join("")}<th scope="col">Учтено</th><th scope="col">${result}</th>
      </tr></thead><tbody>${rows.map(r => {
        const n = r.parts.reduce((sum, value) => sum + value, 0);
        const segments = n ? r.parts.map((v, i) =>
          `<i class="${outcomes[i].color}" style="width:${100 * v / n}%"></i>`).join("") : "";
        return `<tr><th scope="row">${r.label}</th>
          <td class="distribution">${n ? `<div aria-hidden="true">${segments}</div>` : '<span>Нет применимых звонков</span>'}</td>
          ${r.parts.map((v, i) => `<td class="amount"><span class="mobile-label"><i class="outcome-dot ${outcomes[i].color}"></i>${outcomes[i].label}</span>${v}</td>`).join("")}
          <td class="amount"><span class="mobile-label">Учтено</span>${n}</td>
          <td class="result"><span class="mobile-label">${result}</span>${n ? pct(r.rate) + "%" : "—"}</td></tr>`;
      }).join("")}</tbody></table>`;
  }

  function objectionRows(calls, esc) {
    const counts = new Map();
    for (const call of calls) {
      for (const {type, handled} of call.objections) {
        if (!Number.isInteger(handled) || handled < 0 || handled > 4) continue;
        if (!counts.has(type)) counts.set(type, {review: 0, handled: 0});
        const bucket = counts.get(type);
        if (handled < 3) bucket.review++;
        else bucket.handled++;
      }
    }
    return Array.from(counts, ([type, {review, handled}]) => ({
      label: esc(OBJ[type] ?? type), parts: [review, handled], rate: review / (review + handled)
    }));
  }
  function objectionTable(rows, order) {
    if (!rows.length) return "";
    const byCount = (a, b) => b.parts[0] - a.parts[0] || b.rate - a.rate;
    const byRate = (a, b) => b.rate - a.rate || b.parts[0] - a.parts[0];
    return breakdownTable({
      title: "Возражения по качеству отработки", category: "Возражение", result: "Доля для разбора",
      outcomes: [{label: "Для разбора", color: "outcome-miss"}, {label: "Отработано", color: "outcome-ok"}],
      rows: [...rows].sort(order === "share" ? byRate : byCount)
    });
  }
  function lines(series, labels, {id, axis, selected, captions}) {
    const x = i => (i + 0.5) * 100 / labels.length;
    const y = v => 94 - v * 0.88;
    const ticks = [100, 75, 50, 25, 0];
    const patterns = ["", "8 4", "2 4"];
    const plots = series.map((s, k) => {
      const marks = s.pts.map((v, i) => {
        if (!Number.isFinite(v)) return "";
        const segment = i && Number.isFinite(s.pts[i - 1])
          ? `<line x1="${x(i - 1)}%" y1="${y(s.pts[i - 1])}%" x2="${x(i)}%" y2="${y(v)}%" stroke-width="2.5" stroke-dasharray="${patterns[k]}"/>` : "";
        return segment + `<circle cx="${x(i)}%" cy="${y(v)}%" r="3.5" fill="var(--card)" stroke-width="2"/>`;
      }).join("");
      return `<g stroke="${s.color}">${marks}</g>`;
    }).join("");
    const panels = labels.map((_, i) => `<div class="trend-reading" ${i === selected ? "" : "hidden"}>
      <p>${captions[i]}</p><dl>${series.map((s, k) => `<div><dt><i class="series-${k}" style="color:${s.color}"></i>${s.name}</dt>
        <dd>${Number.isFinite(s.pts[i]) ? Math.round(s.pts[i]) + `<small>${s.unit}</small>` : "—"}</dd></div>`).join("")}</dl></div>`).join("");
    return `<div class="trend-explorer" style="--ticks:${labels.length}">
      <div aria-live="polite" aria-atomic="true">${panels}</div>
      <div class="trend"><svg class="trend-scale" aria-hidden="true">${ticks.map(v => `<text x="100%" y="${y(v)}%" dy=".35em" text-anchor="end">${v}</text>`).join("")}</svg>
        <svg class="trend-plot" role="img" aria-label="${axis}. Шкала от 0 до 100.">
          ${ticks.map(v => `<line x1="0" x2="100%" y1="${y(v)}%" y2="${y(v)}%" stroke="var(--line)"/>`).join("")}${plots}</svg>
        <div class="trend-labels" role="radiogroup" aria-label="${axis}">${labels.map((label, i) =>
          `<label><input type="radio" name="${id}" value="${i}" ${i === selected ? "checked" : ""}><span>${label}</span></label>`).join("")}</div>
      </div></div>`;
  }
  function heat(profiles, esc) {
    const cols = Object.keys(KN);
    const band = v => v >= 6 ? "high" : v >= 5 ? "good" : v >= 4 ? "mid" : "low";
    return `<div class="scroll heat-scroll" tabindex="0" role="region" aria-label="Таблица компетенций с горизонтальной прокруткой">
      <table class="heat" aria-label="Средний балл по компетенциям от 1 до 7"><thead><tr><th scope="col">Менеджер</th>
        ${cols.map(k => `<th scope="col"><abbr title="${KN[k]}">${k}</abbr></th>`).join("")}</tr></thead>
        <tbody>${profiles.map(({m, a}) => `<tr><th scope="row">${esc(m)}</th>${cols.map(k => {
          const v = a.compK[k];
          return v === null ? '<td aria-label="Нет оценки">—</td>' : `<td class="${band(v)}" title="${KN[k]} · ${f1(v)} из 7">${f1(v)}</td>`;
        }).join("")}</tr>`).join("")}</tbody></table></div>
      <details class="heat-key"><summary>Обозначения компетенций</summary><dl>${cols.map(k => `<div><dt>${k}</dt><dd>${KN[k]}</dd></div>`).join("")}</dl></details>`;
  }
  function scatter(pts, xr, yr, xl, yl, quad) {
    if (!pts.length) return '<p class="note">Нет менеджеров с оценкой.</p>';
    const mx = avg(pts.map(p => p.x)), my = avg(pts.map(p => p.y));
    const left = 132, right = 588, top = 31;
    const sides = [pts.filter(p => p.x < mx), pts.filter(p => p.x >= mx)];
    const bottom = top + Math.max(230, ...sides.map(side => side.length * 20));
    const xmin = Math.min(xr[0], ...pts.map(p => p.x)), xmax = Math.max(xr[1], ...pts.map(p => p.x));
    const ymin = Math.min(yr[0], ...pts.map(p => p.y)), ymax = Math.max(yr[1], ...pts.map(p => p.y));
    const x = v => left + (v - xmin) / (xmax - xmin) * (right - left);
    const y = v => bottom - (v - ymin) / (ymax - ymin) * (bottom - top);
    const leaders = sides.map((side, i) => {
      const edge = i ? right + 7 : left - 7;
      let lastY = top - 20;
      return side.sort((a, b) => b.y - a.y).map((p, j) => {
        const labelY = Math.max(lastY + 20, Math.min(y(p.y), bottom - (side.length - 1 - j) * 20));
        lastY = labelY;
        return `<line x1="${x(p.x)}" y1="${y(p.y)}" x2="${edge}" y2="${labelY}" stroke="var(--control-line)" stroke-opacity=".65"/>
          <text x="${edge + (i ? 4 : -4)}" y="${labelY}" dy=".35em" text-anchor="${i ? "start" : "end"}" fill="var(--ink)">${p.label}</text>`;
      }).join("");
    }).join("");
    const groups = [
      [quad[0], pts.filter(p => p.x >= mx && p.y >= my)],
      ["Балл выше, успех ниже среднего", pts.filter(p => p.x >= mx && p.y < my)],
      ["Балл ниже, успех выше среднего", pts.filter(p => p.x < mx && p.y >= my)],
      [quad[1], pts.filter(p => p.x < mx && p.y < my)]
    ];
    return `<div class="scatter">
      <svg viewBox="0 0 720 ${bottom + 55}" class="chart scatter-plot" role="img" aria-label="${xl}, ${yl}">
        <rect x="${x(mx)}" y="${top}" width="${right - x(mx)}" height="${y(my) - top}" fill="${C.green}" opacity=".08"/>
        <rect x="${left}" y="${y(my)}" width="${x(mx) - left}" height="${bottom - y(my)}" fill="${C.red}" opacity=".08"/>
        <path d="M ${x(mx)} ${top} V ${bottom} M ${left} ${y(my)} H ${right}" fill="none" stroke="var(--control-line)" stroke-dasharray="4 4"/>
        <g fill="var(--mute)"><text x="${right}" y="${top - 12}" text-anchor="end">${quad[0]}</text>
          <text x="${left}" y="${bottom + 19}">${quad[1]}</text>
          <text x="360" y="${bottom + 46}" text-anchor="middle">${xl}</text>
          <text transform="translate(14 ${(top + bottom) / 2}) rotate(-90)" text-anchor="middle">${yl}</text></g>
        ${leaders}
        ${pts.map(p => `<circle cx="${x(p.x)}" cy="${y(p.y)}" r="5" fill="${p.color}"><title>${p.label}: ${f1(p.x)} · ${pct(p.y)}%</title></circle>`).join("")}
      </svg>
      <table class="scatter-values" aria-label="Навык и результат по менеджерам">
        <thead><tr><th scope="col">Менеджер</th><th scope="col">Балл</th><th scope="col">Успешные звонки</th></tr></thead>
        ${groups.filter(([, members]) => members.length).map(([name, members]) => `<tbody><tr><th class="scatter-zone" scope="rowgroup" colspan="3">${name}</th></tr>
          ${members.map(p => `<tr><th scope="row">${p.label}</th><td>${f1(p.x)}</td><td>${pct(p.y)}%</td></tr>`).join("")}</tbody>`).join("")}
      </table>
      <p class="note">Среднее по менеджерам в выборке — ${f1(mx)} из 7 и ${pct(my)}% успешных звонков.</p>
    </div>`;
  }
  function gauge(v, label, good = .8) {
    const a = Math.PI * (1 - Math.max(0, Math.min(1, v ?? 0))), cx = 70, cy = 70, r = 54, ex = cx + r * Math.cos(a), ey = cy - r * Math.sin(a);
    const color = v === null ? C.grey : v >= good ? C.green : v >= good - .15 ? C.amber : C.red;
    return `<figure class="gauge"><svg viewBox="0 0 140 84" width="140" height="84"><path d="M16 70 A54 54 0 0 1 124 70" fill="none" stroke="var(--soft)" stroke-width="12" stroke-linecap="round"/>${v === null ? "" : `<path d="M16 70 A54 54 0 0 1 ${ex.toFixed(1)} ${ey.toFixed(1)}" fill="none" stroke="${color}" stroke-width="12" stroke-linecap="round"/>`}<text x="70" y="66" text-anchor="middle" font-size="20" font-weight="800" fill="var(--ink)">${v === null ? "—" : pct(v) + "%"}</text></svg><figcaption>${label}</figcaption></figure>`;
  }
  function spark(pts, color) {
    const W = 120, H = 32, lo = Math.min(...pts), hi = Math.max(...pts), x = i => 4 + i * (W - 8) / Math.max(1, pts.length - 1), y = v => H - 4 - (v - lo) / (hi - lo || 1) * (H - 8);
    return `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}"><polyline fill="none" stroke="${color}" stroke-width="2.5" points="${pts.map((v, i) => x(i) + "," + y(v)).join(" ")}"/><circle cx="${x(pts.length - 1)}" cy="${y(pts.at(-1))}" r="3.5" fill="${color}"/></svg>`;
  }

  // ---------- движок проблем: что исправлять первым ----------
  function problems(cs, managers) {
    const by = m => cs.filter(c => c.manager === m);
    const mgrRank = (fn, fmt) => managers.map(m => ({m, v: fn(by(m))})).filter(x => x.v !== null && !isNaN(x.v)).sort((a, b) => b.v - a.v).slice(0, 4).map(x => `${x.m} — ${fmt(x.v)}`);
    const P = [];
    const notFull = cs.filter(c => c.closing !== "full");
    P.push({cat: "Скрипт и завершение", key: "closing", title: "Звонок заканчивается без полного резюме", n: notFull.length,
      impact: notFull.length * 1.0 + notFull.filter(c => !c.success).length * 1.5, fact: `${pct(notFull.length / cs.length)}% звонков без итога «тариф, цена, дата, адрес, оборудование»`,
      who: mgrRank(x => x.filter(c => c.closing !== "full").length / (x.length || 1), v => pct(v) + "%"), tip: TIP.K5});
    for (const k of Object.keys(KN)) {
      if (["K4", "K5", "K7", "K11"].includes(k)) continue;  // у них отдельные, более конкретные проблемы ниже
      const low = cs.filter(c => c.comp[k] !== undefined && c.comp[k] <= 3);
      if (!low.length) continue;
      P.push({cat: k === "K11" ? "Нервные клиенты" : k === "K4" ? "Возражения и отказы" : "Компетенции", key: k, title: `${KN[k]}: балл 3 и ниже`, n: low.length,
        impact: low.length * 1.1 + low.filter(c => !c.success).length * 1.2, fact: `Средний балл в выборке — ${f1(avg(cs.map(c => c.comp[k]).filter(v => v !== undefined)))} из 7`,
        who: mgrRank(x => { const v = x.map(c => c.comp[k]).filter(v => v !== undefined); return v.length ? 7 - avg(v) : null; }, v => f1(7 - v) + " из 7"), tip: TIP[k]});
    }
    const objBad = cs.filter(c => c.objections.some(o => o.type !== "anger" && o.handled < 3));
    P.push({cat: "Возражения и отказы", key: "obj", title: "Возражения отработаны не по СВАТ", n: objBad.length, impact: objBad.length * 1.2 + objBad.filter(c => !c.success).length * 2,
      fact: `Без успешного исхода — ${objBad.filter(c => !c.success).length} из ${objBad.length}`, who: mgrRank(x => x.filter(c => c.objections.some(o => o.type !== "anger" && o.handled < 3)).length / (x.length || 1), v => pct(v) + "%"), tip: TIP.K4});
    const angryBad = cs.filter(c => c.angry && c.angryReaction !== "kept");
    P.push({cat: "Нервные клиенты", key: "anger", title: "С нервным клиентом менеджер теряет манеру", n: angryBad.length, impact: angryBad.length * 2.2,
      fact: `${angryBad.filter(c => c.angryReaction === "raised").length} раз повысил тон, ${angryBad.filter(c => c.angryReaction === "dry").length} раз ответил сухо и формально`, who: mgrRank(x => { const a = x.filter(c => c.angry); return a.length ? a.filter(c => c.angryReaction !== "kept").length / a.length : null; }, v => pct(v) + "%"), tip: TIP.K11});
    const noPrice = cs.filter(c => c.fullPriceBeforeAgree === false);
    P.push({cat: "Цена и честность условий", key: "c4", title: "Полная цена не названа до согласия", n: noPrice.length, impact: noPrice.length * 2.4,
      fact: "Риск, что клиент уйдёт, увидев счёт после акции", who: mgrRank(x => { const s = x.filter(c => c.fullPriceBeforeAgree !== null); return s.length ? s.filter(c => !c.fullPriceBeforeAgree).length / s.length : null; }, v => pct(v) + "%"),
      tip: ["Называть цену после акции и сумму активации до вопроса «оформляем?».", "«По акции 325 ₽ в месяц первые 4 месяца, затем 750 ₽, а при годовой оплате 700 ₽. Для старта вносите 1300 ₽. Оформляем?»", "Добавьте цену после акции в свою фразу-презентацию тарифа."]});
    const mono = cs.filter(c => c.monologue);
    P.push({cat: "Вовлечённость клиента", key: "mono", title: "Монологи дольше 30 секунд: клиент выключается", n: mono.length, impact: mono.length * .9,
      fact: `Вовлечённость клиента ${Math.round(avg(mono.map(c => c.engagement)))} против ${Math.round(avg(cs.filter(c => !c.monologue).map(c => c.engagement)))} без монологов`, who: mgrRank(x => x.filter(c => c.monologue).length / (x.length || 1), v => pct(v) + "%"), tip: TIP.K7});
    const quiet = cs.filter(c => c.quietAgree);
    P.push({cat: "Вовлечённость клиента", key: "quiet", title: "Согласие без энтузиазма: риск неявки на подключение", n: quiet.length, impact: quiet.length * .8,
      fact: "Клиент согласился тише и короче обычного — подтвердите визит SMS и звонком накануне", who: mgrRank(x => x.filter(c => c.quietAgree).length / (x.length || 1), v => pct(v) + "%"),
      tip: ["После согласия задать открытый вопрос и подтвердить визит.", "«Отлично! Что для вас важно, чтобы мастер всё сделал за один визит?»", "В каждом закрытом звонке задайте один вопрос после согласия."]});
    const sorted = P.filter(p => p.n > 0).sort((a, b) => b.impact - a.impact);
    // три главные — из разных категорий, чтобы РОП видел разные рычаги, а не одну проблему трижды
    const top = [], seen = new Set();
    for (const p of sorted) if (top.length < 3 && !seen.has(p.cat)) { top.push(p); seen.add(p.cat); }
    return [...top, ...sorted.filter(p => !top.includes(p))];
  }

  function problemCard(p, matches, esc) {
    const examples = matches.get(p.key) || [];
    const link = (d, label) => `<a class="example-link" href="#review/${encodeURIComponent(d.id)}${d.turn ? "/" + encodeURIComponent(d.turn) : ""}" aria-label="${label} ${esc(d.id)} · ${esc(d.title)}${d.turn ? ", реплика " + esc(d.turn) : ""}">${label} ${esc(d.id)}</a>`;
    const [first, ...more] = examples;
    return `<article class="issue" data-problem="${esc(p.key)}">
      <div class="issue-text"><h3>${esc(p.title)}</h3><p>${esc(p.fact)}</p>
        <div class="issue-example">${first ? link(first, "Открыть пример") : '<span class="note">В расшифровках примера пока нет</span>'}</div></div>
      <div class="issue-volume"><strong>${p.n}</strong><span>${callNoun(p.n)}</span></div>
      <details class="issue-details"><summary>${more.length ? "Ещё примеры и рекомендации" : "Рекомендации"}</summary>
        ${more.length ? `<div class="example-list">${more.map(d => link(d, "Звонок")).join("")}</div>` : ""}
        <div class="lbl">Кого касается больше всего</div><div class="tags">${p.who.map(w => `<span class="tag">${esc(w)}</span>`).join("")}</div>
        <div class="lbl">Что сделать</div><p>${esc(p.tip[0])}</p><div class="lbl">Пример фразы</div><p class="phrase">${esc(p.tip[1])}</p>
        <div class="lbl">Упражнение на неделю</div><p>${esc(p.tip[2])}</p></details>
    </article>`;
  }

  // ---------- письмо менеджеру от РОПа ----------
  function letterForManager(m, team, rop) {
    const all = team.calls.filter(c => c.manager === m.name), wk = Math.max(...all.map(c => c.week));
    const cur = all.filter(c => c.week === wk), prev = all.filter(c => c.week === wk - 1);
    const a = agg(cur), b = agg(prev), teamA = agg(team.calls.filter(c => c.week === wk && c.dept === m.dept));
    const ks = Object.keys(KN).filter(k => a.compK[k] !== null).sort((x, y) => a.compK[y] - a.compK[x]);
    const best = ks[0], weak = ks.slice(-2).reverse().filter(k => a.compK[k] < 5.5);
    const first = m.name.split(" ")[0];
    const d = (x, y) => { const v = Math.round((x - y) * 100); return v > 0 ? `+${v} п.п.` : v < 0 ? `${v} п.п.` : "без изменений"; };
    const L = [`${first}, добрый день!`, "",
      `Разобрали ваши звонки за неделю ${team.weeks[wk - 1]} — ${cur.length} разговоров. Пишу коротко: что получается и на чём сфокусироваться на следующей неделе.`, "",
      "Что получается:",
      `• ${KN[best]} — ${f1(a.compK[best])} из 7, это одна из ваших сильных сторон.`,
      `• Успешных звонков ${pct(a.success)}% (${d(a.success, b.success)} к прошлой неделе; в среднем по отделу ${pct(teamA.success)}%).`];
    if (a.closingFull > teamA.closingFull) L.push(`• Резюме в конце звонка делаете чаще, чем отдел: ${pct(a.closingFull)}%.`);
    L.push("", "На чём сфокусироваться (не больше двух вещей):");
    (weak.length ? weak : [ks.at(-1)]).forEach((k, i) => { const t = TIP[k]; L.push(`${i + 1}. ${KN[k]} — сейчас ${f1(a.compK[k])} из 7.`, `   Что делать: ${t[0]}`, `   Попробуйте так: ${t[1]}`, `   Упражнение: ${t[2]}`); });
    const angry = cur.filter(c => c.angry);
    if (angry.length && angry.some(c => c.angryReaction !== "kept")) {
      L.push("", `Про нервных клиентов: на неделе было ${angry.length}, в ${angry.filter(c => c.angryReaction !== "kept").length} разговорах ответ получился сухим или на повышенных тонах. Это нормальная реакция, но клиенту важнее конкретный шаг, чем оправдания.`, `   ${TIP.K11[1]}`);
    }
    const objs = cur.flatMap(c => c.objections).filter(o => o.type !== "anger");
    if (objs.length) {
      const top = Object.entries(objs.reduce((s, o) => (s[o.type] = (s[o.type] || 0) + 1, s), {})).sort((x, y) => y[1] - x[1])[0];
      L.push("", `Чаще всего вы слышали возражение «${OBJ[top[0]]}» (${top[1]} раз). По СВАТ полностью отработано ${pct(objs.filter(o => o.handled >= 3).length / objs.length)}% возражений.`);
    }
    L.push("", "Цифры недели:", `• Полное резюме в конце: ${pct(a.closingFull)}% (${d(a.closingFull, b.closingFull)})`, `• Вовлечённость клиента: ${Math.round(a.engagement)} из 100`, `• Монологи дольше 30 с: ${pct(a.monologue)}% звонков`,
      "", "Предлагаю 15 минут на неделе: послушаем вместе один звонок и отрепетируем фразы. Напишите, когда удобно.", "", `${rop || "Руководитель отдела"}`);
    return {to: m.email, subject: `Разбор недели ${team.weeks[wk - 1]}: что получается и над чем поработаем`, body: L.join("\n")};
  }

  // ---------- рендер ----------
  function transcriptC4(sample, esc) {
    if (!sample) return "";
    const labels = {ok: "Выполнено", partial: "Частично", miss: "Нарушение"};
    const rows = Object.entries(labels).map(([verdict, label]) => {
      const calls = sample.calls.filter(call => call.verdict === verdict);
      if (!calls.length) return "";
      const links = calls.map(call =>
        `<a href="#review/${encodeURIComponent(call.id)}/C4" title="${esc(call.title)}" style="color:inherit;text-underline-offset:.18em;padding-block:3px">${esc(call.id)}</a>`
      ).join("");
      return `<tr><th scope="row"><span class="pill p-${verdict}">${label}</span></th>
        <td><div style="display:flex;flex-wrap:wrap;gap:2px 14px">${links}</div></td></tr>`;
    }).join("");
    const result = sample.assessed
      ? `<strong>${sample.passed} из ${sample.assessed} (${pct(sample.passed / sample.assessed)}%)</strong>`
      : "нет оценённых звонков";
    return `<section class="card" aria-labelledby="c4-title" style="display:flex;flex-wrap:wrap;gap:16px 32px;padding:18px;margin-bottom:22px">
      <div style="flex:1 1 22rem">
        <h2 id="c4-title">Цена до согласия</h2>
        <p style="margin:8px 0">Выполнение C4 по оценённым звонкам — ${result}.</p>
        <p class="note" style="margin:0">Проверяем, названы ли цена после акции и сумма активации до согласия клиента. В исходной подборке — ${count(sample.transcripts, "расшифровка", "расшифровки", "расшифровок")}.</p>
      </div>
      ${rows ? `<div style="flex:1 1 19rem"><table aria-label="Звонки в расчёте C4">
        <caption style="text-align:left;font-weight:700">Звонки в расчёте</caption><tbody>${rows}</tbody></table></div>` : ""}
    </section>`;
  }

  function analytics(team, cs, st, managers, A, openGroups, objections, esc) {
    const weeks = team.weeks.map(esc);
    const wk = i => team.calls.filter(c => c.week === i + 1 && (!st.dept || c.dept === st.dept));
    const W = weeks.map((_, i) => agg(wk(i)));
    const mA = managers.map(m => ({m, a: agg(cs.filter(c => c.manager === m))})).filter(x => x.a.n);
    const fail = cs.filter(c => !c.success), failObj = fail.flatMap(c => c.objections.map(o => o.type));
    const fo = Object.entries(failObj.reduce((s, t) => (s[t] = (s[t] || 0) + 1, s), {})).sort((a, b) => b[1] - a[1]);
    const objectionColors = {price: C.blue, anger: C.teal, competitor: C.violet, think: C.amber,
      rent: C.green, quality: C.red, cancel: "var(--control-line)", doubt: C.grey};
    const objectionOrder = st.objectionOrder || "count";
    const successful = cs.filter(c => c.success);
    const curve = sample => [0, 1, 2, 3, 4].map(i => sample.length ? avg(sample.map(c => c.engagementCurve[i])) : null);
    const curveLabels = ["Начало", "25%", "Середина", "75%", "Конец"];
    const weeklySeries = [
      {name: "Успешные звонки", unit: "%", color: "var(--brand2)", pts: W.map(w => w.n ? w.success * 100 : null)},
      {name: "Полное резюме", unit: "%", color: "var(--chart-blue)", pts: W.map(w => w.n ? w.closingFull * 100 : null)},
      {name: "Вовлечённость", unit: " / 100", color: "var(--chart-teal)", pts: W.map(w => w.n ? w.engagement : null)}
    ];
    const topics = [...new Set(cs.map(c => c.topic))].map(t => { const x = cs.filter(c => c.topic === t); return {t, n: x.length, s: x.filter(c => c.success).length / x.length}; }).sort((a, b) => a.s - b.s);
    const hist = [1, 2, 3, 4, 5, 6, 7].map(v => cs.reduce((s, c) => s + Object.values(c.comp).filter(x => x === v).length, 0));
    const scoreCount = hist.reduce((a, b) => a + b, 0);
    const worstStep = Object.entries(A.steps).filter(([, v]) => v !== null).sort((a, b) => a[1] - b[1])[0];
    const lowCell = mA.flatMap(({m, a}) => Object.entries(a.compK).map(([k, v]) => ({m, k, v})))
      .filter(x => x.v !== null).sort((a, b) => a.v - b.v)[0];
    const best = mA.filter(x => x.a.comp !== null).sort((a, b) => b.a.comp - a.a.comp), lostTop = [...mA].sort((a, b) => b.a.lost - a.a.lost);
    const card = (n, title, insight, body, wide) => `<article class="ig${wide ? " wide" : ""}" data-chart="${n}"><h3><a href="#analytics/${n}">${title}</a></h3><p class="insight">${insight}</p>${body}</article>`;
    const deptAg = team.depts.filter(d => !st.dept || d.id === st.dept).map(d => ({d, a: agg(cs.filter(c => c.dept === d.id))})).filter(x => x.a.n)
      .sort((a, b) => b.a.success - a.a.success);
    const groups = [
      ["Где команда теряет клиентов и выручку?", [
          card(2, "Динамика по неделям", st.week === "all" ? "Выберите неделю на графике." : "Для сравнения показаны все недели. Выберите неделю на графике.", lines(weeklySeries, weeks, {
            id: "trend-week", axis: "Неделя для сравнения показателей", selected: st.week === "all" ? weeks.length - 1 : Number(st.week) - 1,
            captions: W.map((w, i) => `${weeks[i]} · ${callCount(w.n)}${w.comp === null ? "" : " · средний балл " + f1(w.comp) + " из 7"}`)
          })),
          card(1, "Успешные звонки по отделам", "Доля успешных и число звонков в выборке", hbars(deptAg.map(({d, a}) => ({
            label: esc(d.name), v: a.success, n: a.n, color: "var(--brand2)"
          })), {max: 1, fmt: (v, r) => `<small>${Math.round(v * r.n)} из ${r.n}</small> ${pct(v)}%`})),
          card(9, "Возражения в неудачных звонках", fo.length ? `Доля от всех возражений. Неудачных звонков за период — ${fail.length}.`
            : fail.length ? "В неудачных звонках возражений не зафиксировано." : "Неудачных звонков нет.",
            donut(fo.map(([t, v]) => ({label: OBJ[t] || esc(t), v, color: objectionColors[t] || C.grey})))),
          ...(team.real ? [] : [card(14, "Упущенная выручка", `Всего ${rubShort(A.lost)} за период. Больше всего — ${esc(lostTop[0].m)} (${rub(lostTop[0].a.lost)}).`, hbars(lostTop.slice(0, 8).map(x => ({label: esc(x.m), v: x.a.lost, color: C.red})), {fmt: v => rubShort(v)}))]),  // суммы сделок появятся, когда CRM начнёт их отдавать
          card(18, "Темы обращений: где проседаем", `Хуже всего — «${esc(topics[0].t)}», ${pct(topics[0].s)}% успешных.`, hbars(topics.map(x => ({label: esc(x.t), v: x.s, color: x.s >= .7 ? C.green : x.s >= .55 ? C.amber : C.red, n: x.n})), {max: 1, fmt: (v, r) => `${pct(v)}% · ${r.n}`}))
      ]],
      ["Какие шаги скрипта пропускают?", [
          card(3, "Выполнение шагов скрипта", worstStep ? `Самый низкий балл у шага «${SN[worstStep[0]]}» — ${pct(worstStep[1])}%. В расчёт входят применимые звонки. Частичное выполнение даёт половину балла.` : "В выборке нет применимых шагов.",
            worstStep ? breakdownTable({
              title: "Выполнение шагов по числу применимых звонков", category: "Шаг скрипта", result: "Балл",
              outcomes: [{label: "Полностью", color: "outcome-ok"}, {label: "Частично", color: "outcome-partial"}, {label: "Пропущено", color: "outcome-miss"}],
              rows: Object.entries(SN).map(([id, name]) => {
                const {full, partial, skipped} = A.stepCounts[id];
                return {label: `<small>${id}</small> ${name}`, parts: [full, partial, skipped], rate: A.steps[id]};
              })
            }) : "", true),
          card(5, "Как менеджеры завершают диалог", `Полное резюме только в ${pct(A.closingFull)}% звонков; без итога — ${pct(1 - A.closingFull - A.closingPartial)}%.`, stacked(mA.sort((a, b) => b.a.closingFull - a.a.closingFull).map(x => ({label: esc(x.m), parts: [x.a.closingFull, x.a.closingPartial, 1 - x.a.closingFull - x.a.closingPartial]})), [C.green, C.amber, C.red], ["полное резюме", "частичное", "без итога"])),
          card(13, "Полная цена до согласия", A.c4 === null ? "В выбранной сводке нет звонков, к которым применим этот критерий." : "Ниже 80% — риск, что клиенты уйдут, увидев счёт после акции.", `<div class="rings">${deptAg.filter(x => x.a.c4 !== null).map(x => gauge(x.a.c4, esc(x.d.name))).join("")}</div>`)
      ]],
      ["Как менеджеры ведут сложные разговоры?", [
          card(8, "Какие возражения стоит разобрать", objections.length ? "Для разбора отобраны ответы, получившие меньше 3 из 4 баллов по СВАТ. В одном звонке может быть несколько возражений." : "В выборке нет оценённых возражений.",
            objections.length ? `<fieldset class="breakdown-order" id="objectionOrder"><legend>Сортировать случаи для разбора</legend>
              <label><input type="radio" name="objectionOrder" value="count"${objectionOrder === "count" ? " checked" : ""}>По числу случаев</label>
              <label><input type="radio" name="objectionOrder" value="share"${objectionOrder === "share" ? " checked" : ""}>По доле случаев</label>
            </fieldset><div id="objectionRows">${objectionTable(objections, objectionOrder)}</div>
            <details class="heat-key"><summary>Что оценивает СВАТ</summary><p>Четыре действия в ответе оператора дают по одному баллу каждое. Оператор признаёт возражение, задаёт уточняющий вопрос, приводит довод и предлагает следующий шаг вопросом.</p></details>` : "", true),
          card(10, "Нервные клиенты и реакция менеджера", A.angryN ? `Менеджер сохранил манеру общения в ${pct(A.angryKept)}% случаев.` : "В выборке нет звонков с нервными клиентами.", stacked(deptAg.map(x => { const a = cs.filter(c => c.dept === x.d.id && c.angry); return {label: esc(x.d.name), parts: ["kept", "dry", "raised"].map(r => a.filter(c => c.angryReaction === r).length)}; }), [C.green, C.amber, C.red], ["сохранил манеру", "сухо, формально", "повысил тон"])),
          card(11, "Вовлечённость клиента по ходу звонка", "Средний балл на пяти этапах разговора", lines([
            {name: "Успешные", unit: " / 100", color: "var(--brand2)", pts: curve(successful)},
            {name: "Неудачные", unit: " / 100", color: "var(--status-miss)", pts: curve(fail)}
          ], curveLabels, {id: "trend-stage", axis: "Этап разговора", selected: 2,
            captions: curveLabels.map(label => `${label} · ${successful.length} успешных / ${fail.length} неудачных`)
          })),
          card(12, "Монологи и доля речи клиента", `Монологи дольше 30 с — в ${pct(A.monologue)}% звонков; клиент говорит ${Math.round(A.clientShare)}% времени.`, hbars(mA.sort((a, b) => b.a.monologue - a.a.monologue).map(x => ({label: esc(x.m), v: x.a.monologue, color: x.a.monologue > .35 ? C.red : x.a.monologue > .2 ? C.amber : C.green, cs: x.a.clientShare})), {max: 1, fmt: (v, r) => `${pct(v)}% · ${Math.round(r.cs)}%`})),
          card(19, "Тихие согласия: риск неявки", `Клиент согласился без энтузиазма в ${pct(A.quiet)}% звонков — таким нужно подтверждение визита накануне.`, hbars(mA.sort((a, b) => b.a.quiet - a.a.quiet).slice(0, 8).map(x => ({label: esc(x.m), v: x.a.quiet, color: C.amber})), {max: 1, fmt: v => pct(v) + "%"}))
      ]],
      ["Кому нужна помощь с навыками?", [
          card(4, "Компетенции менеджеров", lowCell ? `Самый низкий балл у ${esc(lowCell.m)} по навыку «${KN[lowCell.k]}» — ${f1(lowCell.v)} из 7.` : "В выборке нет оценок.", heat([...mA].sort((x, y) => x.m.localeCompare(y.m, "ru")), esc), true),
          card(6, "Рейтинг менеджеров по чек-листу", best.length ? `Лидер — ${esc(best[0].m)} (${f1(best[0].a.comp)}), наименьший балл у ${esc(best.at(-1).m)} (${f1(best.at(-1).a.comp)}).` : "В выборке нет оценок.", hbars(best.map(x => ({label: esc(x.m), v: x.a.comp, color: C[scoreZone(x.a.comp)]})), {max: 7, fmt: f1}) + '<a class="example-link" href="#managers">Сравнить сотрудников по скрипту</a>'),
          card(7, "Навык × результат", "Если оба показателя выше среднего, стоит перенять опыт менеджера. Если оба ниже — начать с наставничества.", scatter(best.map(x => ({x: x.a.comp, y: x.a.success, label: esc(x.m), color: {sales: C.green, support: C.blue, retention: C.violet}[team.managers.find(m => m.name === x.m).dept]})), [3.5, 6.5], [0.3, 1], "средний балл компетенций", "успешные звонки", ["хвалить", "наставничество"]), true),
          card(17, "Распределение баллов 1–7", scoreCount ? `Баллов 3 и ниже — ${pct((hist[0] + hist[1] + hist[2]) / scoreCount)}% всех оценок.` : "В выборке нет оценок.", hbars(hist.map((v, i) => ({label: `${i + 1} ${["не продемонстрировано", "только отрицательные", "отрицательных больше", "есть отрицательные", "в основном положительные", "почти идеально", "в полной мере"][i]}`, v, color: i < 3 ? C.red : i < 4 ? C.amber : C.green}))))
      ]],
      ["Помогают ли разборы исправлять ошибки?", [
          ...(team.real ? [] : [card(15, "Повтор ошибки через 2 недели после разбора", "Учебный показатель по сотруднику за весь период. Высокая доля повторов помогает выбрать тему для встречи.", hbars(managers.map(m => ({label: esc(m), v: team.repeatAfterReview[m]})).sort((a, b) => b.v - a.v).map(r => ({...r, color: r.v > .4 ? C.red : r.v > .25 ? C.amber : C.green})), {max: 1, fmt: v => pct(v) + "%"}))]),  // для реальных звонков показателя пока нет
          card(16, "Охват разборами и доверие к агенту", A.ropAgree === null ? "В выборке пока нет разобранных звонков." : `Разобрано ${pct(A.reviewed)}% звонков. Руководитель согласен с выводами агента в ${pct(A.ropAgree)}% разборов.`, `<div class="rings">${gauge(A.reviewed, "звонков разобрано", .6)}${gauge(A.ropAgree, "согласие РОПа с агентом", .8)}</div>`)
      ]]
    ];
    return groups.map(([question, charts], i) =>
      `<details class="chart-group" data-group="${i}" ${openGroups.has(String(i)) ? "open" : ""}>
        <summary><strong>${question}</strong><span>${count(charts.length, "график", "графика", "графиков")}</span></summary>
        <div class="igrid">${charts.join("")}</div></details>`).join("");
  }

  function render(ctx) {
    const {team, esc, root, st, dialogs, analyses, showCharts, showStaff} = ctx;
    const weeks = team.weeks, last = weeks.length;
    let cs = team.calls.filter(c => (st.week === "all" || c.week === +st.week) && (!st.dept || c.dept === st.dept));
    const prevWeek = st.week === "all" ? last - 1 : +st.week - 1;
    const cur = st.week === "all" ? team.calls.filter(c => c.week === last && (!st.dept || c.dept === st.dept)) : cs;
    const prev = team.calls.filter(c => c.week === prevWeek && (!st.dept || c.dept === st.dept));
    const A = agg(cs), Ac = agg(cur), Ap = agg(prev);
    const managers = team.managers.filter(m => !st.dept || m.dept === st.dept).map(m => m.name);

    const currentWeek = weeks[prevWeek];
    const period = st.week === "all" ? `весь период (${count(last, "неделя", "недели", "недель")})` : currentWeek;
    const comparison = prev.length && cur.length
      ? `Изменения за ${currentWeek} по сравнению с ${weeks[prevWeek - 1]}.`
      : "Для сравнения нужны данные за обе недели.";
    const delta = (x, y, unit = "pp") => {
      if (y === null || x === null || !prev.length || !cur.length) return "";
      const raw = unit === "pp" ? (x - y) * 100 : x - y;
      const v = unit === "pt" ? Math.round(raw * 10) / 10 : Math.round(raw);
      if (!v) return "<em>без изменений</em>";
      const amount = unit === "pp" ? `${Math.abs(v)} п. п.` : f1(Math.abs(v));
      return `<em class="${v > 0 ? "up" : "down"}">${v > 0 ? "+" : "−"}${amount}</em>`;
    };
    const kpi = (label, val, d, hint) => `<div class="kpit" title="${esc(hint)}"><small>${label}</small><b>${val}</b>${d}</div>`;
    const transcripts = dialogs.filter(d => d.turns.length);
    const sample = cs.length === team.calls.length ? callCount(cs.length) : `${cs.length} ${outOfCalls(team.calls.length)}`;
    const filters = `<div class="filters"><label>Период<select id="dWeek"><option value="all" ${st.week === "all" ? "selected" : ""}>Все ${weeks.length} недели</option>${weeks.map((w, i) => `<option value="${i + 1}" ${st.week === String(i + 1) ? "selected" : ""}>Неделя ${w}</option>`).join("")}</select></label>
        <label>Отдел<select id="dDept"><option value="">Все отделы</option>${team.depts.map(d => `<option value="${d.id}" ${st.dept === d.id ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select></label></div>`;
    const heading = `<div class="dhead home-head"><div>${showCharts ? '<a class="example-link" href="#dash">К сводке</a>' : ""}
      <h2 ${showCharts ? 'id="analytics" tabindex="-1"' : showStaff ? 'id="staffTitle" tabindex="-1"' : ""}>${showStaff ? "Сравнение сотрудников" : showCharts ? "Аналитика команды" : "Главное сейчас"}</h2>
      <p>${team.real ? "Разобранные звонки из CRM" : "Учебная сводка"} — <b>${sample}</b>.${showCharts || showStaff ? "" : ` Отдельная подборка примеров — <b>${count(transcripts.length, "расшифровка", "расшифровки", "расшифровок")}</b>.`}</p>
      </div>${filters}</div>`;
    if (!cs.length) {
      root.innerHTML = heading + '<p class="empty">За выбранный период в этом отделе звонков нет.</p>';
      return;
    }
    if (showCharts) {
      const openGroups = root.querySelector(".chart-group")
        ? new Set([...root.querySelectorAll(".chart-group[open]")].map(el => el.dataset.group)) : new Set(["0"]);
      const objections = objectionRows(cs, esc);
      root.innerHTML = heading + analytics(team, cs, st, managers, A, openGroups, objections, esc);
      root.querySelector("#objectionOrder")?.addEventListener("change", event => {
        st.objectionOrder = event.target.value;
        root.querySelector("#objectionRows").innerHTML = objectionTable(objections, st.objectionOrder);
      });
      for (const chart of root.querySelectorAll(".trend-explorer")) {
        chart.addEventListener("change", event => {
          const index = Number(event.target.value);
          chart.querySelectorAll(".trend-reading").forEach((panel, i) => { panel.hidden = i !== index; });
        });
      }
      return;
    }
    if (showStaff) {
      root.innerHTML = heading + '<div class="staff-key"><strong>Средний балл по чек-листу</strong><span data-zone="red">Зона риска · ниже 4,8</span><span data-zone="amber">Требует внимания · от 4,8</span><span data-zone="green">Сильный результат · от 5,4</span></div>' + staffComparison(team, cs, st, dialogs, esc);
      return;
    }
    const matches = new Map();
    for (const d of transcripts) {
      const refs = d.pre?.problemTurns || analyses[d.id]?.problemTurns || {};
      for (const [key, turn] of Object.entries(refs)) {
        if (!matches.has(key)) matches.set(key, []);
        matches.get(key).push({id: d.id, title: d.title, turn});
      }
    }
    const P = problems(cs, managers);

    // отделы → менеджеры
    const deptBlocks = team.depts.filter(d => !st.dept || d.id === st.dept).map(d => {
      const dc = cs.filter(c => c.dept === d.id), da = agg(dc), dP = problems(dc, team.managers.filter(m => m.dept === d.id).map(m => m.name));
      const mgrs = team.managers.filter(m => m.dept === d.id).map(m => {
        const mc = dc.filter(c => c.manager === m.name), ma = agg(mc);
        const trend = weeks.map((_, i) => avg(team.calls.filter(c => c.manager === m.name && c.week === i + 1).map(c => c.compAvg)));
        const ks = Object.keys(KN).filter(k => ma.compK[k] !== null).sort((x, y) => ma.compK[y] - ma.compK[x]);
        const zone = scoreZone(ma.comp);
        return {m, ma, html: `<details class="mgr"><summary data-zone="${zone}"><span class="mname"><b>${esc(m.name)}</b><small>${callCount(mc.length)}${ma.comp === null ? "" : " · " + f1(ma.comp) + " из 7"}</small></span><strong class="staff-status">${zones[zone]}</strong>${spark(trend, trend.at(-1) >= trend[0] ? C.green : C.red)}<span class="mini">${mc.length ? pct(ma.success) + "% успех" : "—"}</span></summary>
          <div class="rings">${ring(ma.success, "Успешные звонки", C.green)}${ring(ma.closingFull, "Полное резюме", C.blue)}${ring(ma.c4, "Цена до согласия", C.navy)}${ring(ma.engagement / 100, "Вовлечённость клиента", C.teal)}${ring(ma.angryKept, "Спокойно с нервными", C.violet, ma.angryN + " звонков")}</div>
          <div class="two"><div><div class="lbl">Сильные стороны</div>${hbars(ks.slice(0, 3).map(k => ({label: KN[k], v: ma.compK[k], color: C.green})), {max: 7, fmt: f1})}</div>
          <div><div class="lbl">Зоны роста</div>${hbars(ks.slice(-3).reverse().map(k => ({label: KN[k], v: ma.compK[k], color: ma.compK[k] < 4 ? C.red : C.amber})), {max: 7, fmt: f1})}</div></div>
          ${team.real ? "" : `<p class="note">Повтор той же ошибки через 2 недели после разбора: ${pct(team.repeatAfterReview[m.name])}% · упущенная выручка: ${rub(ma.lost)}</p>`}
          <div class="acts"><button type="button" data-staff-compare="${esc(m.name)}">Сравнить по скрипту</button><button class="pri" data-letter="${esc(m.name)}">Письмо менеджеру от РОПа</button></div></details>`};
      }).sort((a, b) => (a.ma.comp ?? Infinity) - (b.ma.comp ?? Infinity));
      return `<details class="dept"><summary><span class="dname"><b>${esc(d.name)}</b><small>${dc.length} звонков · ${team.managers.filter(m => m.dept === d.id).length} менеджеров</small></span>
          <span class="dkpi"><span class="pillk ${da.success >= .7 ? "g" : da.success >= .55 ? "a" : "r"}">${pct(da.success)}% успех</span><span class="pillk">${f1(da.comp)} из 7</span><span class="pillk">${pct(da.closingFull)}% резюме</span></span></summary>
        <div class="rings">${ring(da.success, "Успешные звонки", C.green)}${ring(da.closingFull, "Полное резюме", C.blue)}${ring(da.c4, "Цена до согласия", C.navy)}${ring(da.engagement / 100, "Вовлечённость клиента", C.teal)}${ring(da.objOk, "Возражения по СВАТ", C.amber)}${ring(da.angryKept, "Спокойно с нервными", C.violet, da.angryN + " звонков")}</div>
        <details class="subd" open><summary><h4>Главное в отделе: ${Math.min(3, dP.length)} проблемы</h4></summary>${dP.slice(0, 3).map(p => problemCard(p, matches, esc)).join("")}</details>
        <details class="subd"><summary><h4>Компетенции отдела</h4></summary>${hbars(Object.keys(KN).filter(k => da.compK[k] !== null).map(k => ({label: KN[k], v: da.compK[k], color: da.compK[k] < 4.5 ? C.red : da.compK[k] < 5.3 ? C.amber : C.green})), {max: 7, fmt: f1})}</details>
        <details class="subd" open><summary><h4>Менеджеры (сначала те, кому нужна помощь)</h4></summary>${mgrs.map(x => x.html).join("")}</details></details>`;
    }).join("");

    // проблемы по категориям (всё, кроме главных трёх)
    const rest = P.slice(3), cats = [...new Set(rest.map(p => p.cat))];
    const catBlocks = cats.map(cat => { const ps = rest.filter(p => p.cat === cat); return `<details class="subd"><summary><h4>${esc(cat)} <span class="cnt">${ps.length}</span></h4></summary>${ps.map(p => problemCard(p, matches, esc)).join("")}</details>`; }).join("");

    root.innerHTML = `${heading}
      <section class="priorities" aria-label="Приоритетные проблемы">${P.slice(0, 3).map(p => problemCard(p, matches, esc)).join("") || '<p>В выбранной сводке проблем нет.</p>'}</section>
      ${rest.length ? `<details class="other-issues"><summary>Все остальные проблемы · ${rest.length}</summary>${catBlocks}</details>` : ""}
      <div class="summary-head"><h2>Показатели команды</h2><a class="example-link" href="#analytics">Аналитика · 19 графиков</a></div>
      <p class="note">Показатели за ${esc(period)}. ${esc(comparison)}</p>
      <div class="kpis6">${kpi("Успешные звонки", pct(A.success) + "%", delta(Ac.success, Ap.success), "Подключение, решённый вопрос или удержанный клиент")}${kpi("Средний балл", f1(A.comp) + "<small> / 7</small>", delta(Ac.comp, Ap.comp, "pt"), "Компетенции по чек-листу организаторов")}
        ${kpi("Правильное завершение", pct(A.closingFull) + "%", delta(Ac.closingFull, Ap.closingFull), "Полное резюме: тариф, цена, дата, адрес, оборудование")}${kpi("Цена до согласия в сводке", A.c4 === null ? "—" : pct(A.c4) + "%", delta(Ac.c4, Ap.c4), "Полная стоимость названа до «да»")}
        ${kpi("Вовлечённость клиента", Math.round(A.engagement) + "<small> / 100</small>", delta(Ac.engagement, Ap.engagement, "n"), "По голосу и словам клиента")}${team.real ? "" : kpi("Упущенная выручка", rubShort(A.lost), "<em>оценка за период</em>", "Оценка выручки по неудачным звонкам и непроданным допам")}</div>
      ${transcriptC4(team.transcriptC4, esc)}
      <section><h2 class="sec">Отделы</h2>${deptBlocks}</section>`;
  }

  window.Dashboard = {render, agg, letterForManager, staffProfiles, staffOptions, zoneOptions, TIP, KN};
})();

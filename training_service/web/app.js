"use strict";
const $ = (q, base = document) => base.querySelector(q);
const esc = value => String(value ?? "").replace(/[&<>"']/g, s => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[s]);
const paths = {
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    headset: '<path d="M4 14v-3a8 8 0 0 1 16 0v7a3 3 0 0 1-3 3h-4"/><rect x="3" y="11" width="4" height="7" rx="2"/><rect x="17" y="11" width="4" height="7" rx="2"/>',
    list: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M8 10l1 1 2-2m2 1h3m-8 6 1 1 2-2m2 1h3"/>',
    journal: '<path d="M6 3h14v18H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm2 0v18m3-13h6m-6 4h5"/>',
    wave: '<path d="M2 10v4m4-7v10m4-14v18m4-15v12m4-10v8m4-6v4"/>',
    wifi: '<path d="M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0m-11 4a6 6 0 0 1 8 0"/><circle cx="12" cy="20" r="1"/>',
    chat: '<path d="M21 12a8 8 0 0 1-8 8H9l-5 2 1-5a8 8 0 1 1 16-5Z"/><path d="M8 10h8m-8 4h5"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6l4 2"/>',
    play: '<path d="m8 4 12 8-12 8Z" fill="currentColor" stroke="none"/>',
    target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    chart: '<path d="M4 4v16h17M8 16v-4m5 4V9m5 7V6"/>',
    check: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    cal: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v5m10-5v5M3 11h18"/>',
    back: '<path d="m14 6-6 6 6 6"/>',
};
const icon = name => '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (paths[name] || '') + '</svg>';
const tile = (name, color) => '<span class="tile ' + color + '">' + icon(name) + '</span>';
const pill = (text, color = "") => '<span class="pill ' + color + '">' + esc(text) + '</span>';
const verdicts = { ok: "Выполнено", partial: "Частично", miss: "Пропуск" };
const statuses = { auto: "Разобрано", reviewed: "Уточнено руководителем", clean: "Без ошибок" };
// Цвет балла: от красного (0) к зелёному (100) — цвет означает только оценку
const scoreColor = n => `hsl(${Math.round(Math.max(0, Math.min(100, n)) * 1.3)} 85% 62%)`;
const kind = c => c.kind === "quiz" ? "Тест" : "Тренажёр";
const fmt = iso => new Intl.DateTimeFormat("ru", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
const areas = { home: ["Обзор", "grid"], trainer: ["Тренажёр", "headset"], quiz: ["Тесты", "list"], history: ["Мои попытки", "clock"], calls: ["Мои звонки", "wave"], journal: ["Журнал команды", "journal"] };
const tones = { price: "sage", support: "blue", retention: "lilac", conditions: "amber", contact: "blue" };
let model, courses, calls = null, me = null, person = null;
let run = JSON.parse(sessionStorage.getItem("signal.run") || "null");
let currentHash = "", generation = 0, saving = false;
let filters = { person: "all", status: "all" };
const main = $("#main");

const leader = () => me && me.role !== "manager";
async function api(path, data) {
    const headers = data ? { "Content-Type": "application/json" } : {};
    const token = sessionStorage.getItem("signal.academy");
    if (token) headers.Authorization = "Bearer " + token;
    const options = data ? { method: "POST", headers, body: JSON.stringify(data) } : { headers };
    const res = await fetch(path, options);
    const value = await res.json();
    if (!res.ok)
        throw Error(value.error || "Не удалось выполнить запрос.");
    return value;
}

function offline(on) {
    let b = $("#offline");
    if (on && !b) {
        b = document.createElement("p");
        b.id = "offline"; b.className = "offline"; b.setAttribute("role", "status");
        b.textContent = "Нет связи с сервером — показываем последние данные, обновим автоматически.";
        main.before(b);
    }
    if (!on && b) b.remove();
}
async function refresh() {
    [model, calls] = await Promise.all([api("/api/platform"), leader() ? null : api("/api/calls")]);
    offline(false);
    if (calls?.connected) $("#dataKind").textContent = "Ваши звонки из CRM";
    courses = Object.fromEntries(model.courses.map(c => [c.id, c]));
    $("#initials").textContent = me.name.split(" ").map(n => n[0]).join("").slice(0, 2);
    $("#meName").textContent = me.name;
    $("#meTitle").textContent = me.title;
    $("#profile").hidden = false;
}

function head(title, sub, side = "") {
    document.title = title + " · Signal Академия";
    return '<div class="page-head"><div><h1>' + esc(title) + '</h1>' + (sub ? '<p class="sub">' + esc(sub) + '</p>' : "") + '</div>' + side + '</div>';
}

function navigation(section) {
    $("#crumb").textContent = areas[section][0];
    $("#nav").innerHTML = (leader() ? '' : '<p class="nav-title">Обучение</p>') + Object.entries(areas).filter(([key]) => leader() ? key === "journal" : key !== "journal").map(([key, [label, img]]) => (key === "journal" ? '<p class="nav-title second">Команда</p>' : '') + '<a class="navlink ' + (key === section ? 'active' : '') + '" ' + (key === section ? 'aria-current="page"' : '') + ' href="#' + key + '">' + icon(img) + label + '</a>').join("");
    $("#sidebar").classList.remove("open");
    $("#menu").setAttribute("aria-expanded", "false");
}
const back = (route, title) => '<a class="back" href="#' + route + '">' + icon("back") + esc(title) + '</a>';
const link = (route, title, style = "dark", img = "") => '<a class="btn ' + style + '" href="#' + route + '">' + (img ? icon(img) : "") + esc(title) + '</a>';
const section = (title, route, label) => '<div class="section-line"><h2>' + esc(title) + '</h2>' + (route ? '<a href="#' + route + '">' + esc(label) + '</a>' : '') + '</div>';

function courseRow(c, detail, end, route) {
    return '<a class="row-link" href="#' + route + '">' + tile(c.icon, tones[c.id]) + '<div class="row-body"><h3>' + esc(c.title) + '</h3><p class="small">' + esc(detail) + '</p></div><span class="row-end">' + esc(end) + '</span></a>';
}

function attemptRow(a) {
    const c = courses[a.course], team = location.hash.startsWith("#journal");
    return '<a class="attempt-row" href="#' + (team ? 'review' : 'result') + '/' + a.id + '">' + tile(c.icon, tones[c.id]) + '<div class="row-body"><strong>' + esc(c.title) + '</strong><div class="small">' + esc(team ? model.people[a.person] + ' · ' : '') + fmt(a.created) + '</div></div>' + pill(statuses[a.status], 'green') + '<span class="score-num" style="--hc:' + scoreColor(a.score) + '">' + a.score + ' / 100</span></a>';
}

function home() {
    const mine = model.attempts.filter(a => a.person === person), featured = courses.price;
    const recs = [];
    for (const a of mine) {
        for (const p of a.practice) {
            if (!recs.some(r => r.p.course === p.course) && !mine.some(r => r.sourceAttempt === a.id && r.course === p.course && !r.errorCount))
                recs.push({ a, p });
        }
    }
    const date = new Intl.DateTimeFormat("ru", { day: "numeric", month: "long", weekday: "long" }).format(new Date());
    const stats = [
        ["check", "sage", mine.length, "Завершено попыток"],
        ["chart", "blue", mine.length ? Math.round(mine.reduce((n, a) => n + a.score, 0) / mine.length) : "—", "Средний балл"],
        ["target", "amber", recs.length, "Тем для отработки"],
    ];
    const wave = Array.from({ length: 64 }, (_, i) => '<i style="height:' + Math.round(5 + Math.abs(Math.sin(i * 1.32) * Math.cos(i * .34)) * 49) + 'px"></i>').join("");
    return head("Моё обучение", "Практика диалогов, проверка знаний и работа над ошибками.", '<span class="page-date">' + icon("cal") + date + '</span>') +
        '<section class="hero"><div class="hero-copy"><div class="eyebrow">' + icon("wave") + 'Сценарий тренажёра</div><h2>' + featured.title + '</h2><p>' + featured.description + '</p><div class="hero-actions">' + link("run/price", "Начать тренировку", "mint", "play") + '<span class="meta">' + icon("clock") + '5 мин</span></div></div><div class="art" aria-hidden="true"><div class="orbit"></div><div class="wave">' + wave + '</div><div class="headset"><i class="band"></i><i class="ear left"></i><i class="ear right"></i><i class="boom"></i></div></div></section>' +
        '<section class="stats" aria-label="Результаты сотрудника">' + stats.map(([img, color, n, label]) => '<div class="stat">' + tile(img, color) + '<div><strong>' + n + '</strong><small>' + label + '</small></div></div>').join("") + '</section>' +
        '<div class="duo"><section>' + section("Работа над ошибками", calls?.calls?.length && "calls", "Мои звонки") + '<div class="panel rows">' + (recs.length || calls?.tasks?.length ? callTasks() + recs.map(({ a, p }) => courseRow(courses[p.course], p.criterion + ' · ' + p.title, "Отработать", "run/" + p.course + "/" + a.id)).join("") : '<p class="empty">Здесь появятся тренировки по вашим ошибкам.</p>') + '</div></section><section>' + section("Проверка знаний", "quiz", "Все тесты") + '<div class="panel rows">' + model.courses.filter(c => c.kind === "quiz").map(c => courseRow(c, c.questionCount + ' вопроса · ' + c.minutes + ' мин', "Пройти", "run/" + c.id)).join("") + '</div></section></div>' +
        '<section class="block">' + section("Последние попытки", "history", "Весь журнал") + attemptList(mine.slice(0, 3)) + '</section>';
}

const states = { "повторяется": "red", "новое": "gold", "исправлено": "green" };
function callTasks() {
    return (calls?.tasks || []).map(t => courseRow(courses[t.course], "По звонкам: " + t.reasons.join("; "), t.done ? "Пройдено" : "Отработать", "run/" + t.course)).join("");
}

function callCard(c, open) {
    const f = c.feedback, said = q => q ? `<blockquote class="quote">${q.who === "вы" ? "Вы" : "Клиент"}: «${esc(q.text)}»</blockquote>` : "";
    return `<details class="panel call-card" ${open ? "open" : ""}><summary><span><strong>${esc(c.topic)}</strong><small>${fmt(c.date)} · звонок ${esc(c.external_id)}</small></span>
            ${f.score === null ? "" : `<span class="score-num" style="--hc:${scoreColor(f.score)}">${f.score} / 100</span>`}</summary>
        ${f.improve.length ? "<h3>Что исправить</h3>" + f.improve.map(x => `<div class="finding"><strong>${esc(x.title)}</strong>${said(x.quote)}<p>${esc([x.why, x.do].filter(Boolean).join(" "))}</p>
            ${x.phrase ? `<p class="small">Можно сказать так</p><p>«${esc(x.phrase)}»</p>` : ""}</div>`).join("") : "<p>Замечаний нет.</p>"}
        ${f.good.length ? "<h3>Что получилось</h3><ul>" + f.good.map(x => `<li>${esc(x.title)}: «${esc(x.quote.text)}»</li>`).join("") + "</ul>" : ""}
        ${f.tone.length ? "<h3>Голос</h3>" + f.tone.map(x => `<p>${esc(x)}</p>`).join("") : ""}
        ${f.advice.length ? `<h3>Совет</h3><p>${esc(f.advice[0].advice)}</p>` : ""}</details>`;
}

function myCalls() {
    const top = head("Мои звонки", "Разбор каждого звонка приходит сам. По следующим звонкам видно, что уже исправлено.");
    if (!calls?.connected) return top + '<p class="panel empty">Звонки из CRM пока не подключены.</p>';
    if (calls.error) return top + '<p class="panel empty">' + esc(calls.error) + '</p>';
    if (!calls.calls.length) return top + '<p class="panel empty">За последние 30 дней разобранных звонков нет.</p>';
    return top + (calls.topics.length ? section("Что меняется от звонка к звонку") + '<div class="panel rows">' + [...calls.topics.filter(t => t.state !== "исправлено").slice(0, 5), ...calls.topics.filter(t => t.state === "исправлено").slice(0, 3)].map(t => `<div class="call-topic"><div class="row-body"><h3>${esc(t.title)}</h3>
            <p class="small">${t.state === "исправлено" ? "Без этой ошибки последних звонков: " + t.clean_since : "Звонков с этой ошибкой: " + t.times}</p></div>${pill(t.state, states[t.state])}</div>`).join("") + '</div>' : "") +
        (calls.tasks.length ? '<section class="block">' + section("Задания по звонкам") + '<div class="panel rows">' + callTasks() + '</div></section>' : "") +
        '<section class="block">' + section("Разборы") + calls.calls.map((c, i) => callCard(c, !i)).join("") + '</section>';
}

function catalog(type) {
    return head(type === "quiz" ? "Тесты" : "Тренажёр", type === "quiz" ? "Разберите обращение по репликам клиента и условиям его кейса." : "Потренируйтесь вести разговор с клиентом от первого вопроса до следующего шага.") +
        '<div class="catalog">' + model.courses.filter(c => c.kind === type).map(c => '<article class="card"><div class="card-top">' + tile(c.icon, tones[c.id]) + pill(c.topic) + '</div><h2>' + esc(c.title) + '</h2><p>' + esc(c.description) + '</p><div class="meta">' + icon("clock") + c.minutes + ' мин · ' + (c.questionCount ?? c.steps.length) + (type === "quiz" ? ' вопроса' : ' шага') + '</div>' + link("run/" + c.id, type === "quiz" ? "Пройти тест" : "Начать тренировку", "dark", "play") + '</article>').join("") + '</div>';
}

function attemptList(list) {
    return '<div class="log-list">' + (list.length ? list.map(attemptRow).join("") : '<p class="panel empty">Попыток пока нет.</p>') + '</div>';
}

function journal(team) {
    const opts = (obj, val, all) => '<option value="all">' + all + '</option>' + Object.entries(obj).map(([id, n]) => '<option value="' + id + '" ' + (id === val ? 'selected' : '') + '>' + esc(n) + '</option>').join("");
    return head(team ? "Журнал команды" : "Мои попытки", team ? "Ответы сотрудников разобраны автоматически. Если не согласны с замечанием, его можно уточнить или снять." : "Откройте ответы, оценку и обратную связь по тренировке.") +
        (team ? '<div class="filters"><label>Сотрудник<select id="filterPerson">' + opts(model.people, filters.person, "Все сотрудники") + '</select></label><label>Статус<select id="filterStatus">' + opts(statuses, filters.status, "Все статусы") + '</select></label></div>' : '') +
        attemptList(model.attempts.filter(a => team ? (filters.person === "all" || filters.person === a.person) && (filters.status === "all" || filters.status === a.status) : a.person === person));
}

function saveRun() { if (run)
    sessionStorage.setItem("signal.run", JSON.stringify(run));
else
    sessionStorage.removeItem("signal.run"); }

function prepareRun(c, origin) {
    if (!run || run.course !== c.id || run.person !== person || run.sourceAttempt !== origin) {
        run = {course: c.id, person, sourceAttempt: origin, answers: [], id: crypto.randomUUID()};
        saveRun();
    }
}

function exercise(c) {
    const i = run.answers.length, step = c.steps[i];
    const prompt = n => n && c.steps[n - 1].followups.length ? c.steps[n - 1].followups[run.answers[n - 1]] : c.steps[n].prompt;
    const context = i ? '<details class="panel"><summary>Предыдущие реплики</summary>' + run.answers.map((a, n) => '<div class="turn"><strong>Клиент · T' + (2 * n + 1) + '</strong><p>' + esc(prompt(n)) + '</p></div><div class="turn"><strong>Сотрудник · T' + (2 * n + 2) + '</strong><p>' + esc(c.steps[n].options[a].text) + '</p></div>').join("") + '</details>' : '';
    return back(c.kind, "Все сценарии") + head(c.title, "Ведите диалог от имени сотрудника.") +
        '<div class="task"><div class="eyebrow">' + icon(c.icon) + kind(c) + ' · ' + c.topic + '</div><p class="small">' + "Шаг" + ' ' + (i + 1) + ' из ' + c.steps.length + '</p><div class="track"><span style="width:' + ((i + 1) / c.steps.length * 100) + '%"></span></div>' + context +
        '<div class="question"><h3>Клиент · T' + (2 * i + 1) + '</h3>' + esc(prompt(i)) + '</div><form id="answer"><fieldset class="choices"><legend>Как вы ответите?</legend>' + step.options.map(o => '<label class="option"><input required type="radio" name="answer" value="' + o.id + '"><span>' + esc(o.text) + '</span></label>').join("") + '</fieldset><p class="error" role="alert" id="actionError"></p><div class="actions"><button class="btn dark">' + (i + 1 === c.steps.length ? "Завершить и получить разбор" : "Ответить") + '</button></div></form></div>';
}

function caseFacts(facts) {
    return '<ul class="case-facts">' + facts.map(fact => '<li>' + esc(fact) + '</li>').join('') + '</ul>';
}

function caseField(field) {
    const name = esc(field.key);
    if (field.options) {
        const multiple = field.kind === "many";
        const options = field.options.map(option => `<label class="option">
            <input type="${multiple ? 'checkbox' : 'radio'}" name="${name}" value="${esc(option.id)}" ${multiple ? '' : 'required'}>
            <span>${esc(option.text)}</span></label>`).join('');
        return `<fieldset class="choices case-field"><legend>${esc(field.label)}</legend>${options}</fieldset>`;
    }
    const props = field.kind === 'time' ? 'type="time"' : 'type="text" inputmode="numeric" pattern="[0-9]{1,8}" maxlength="8"';
    return `<label class="field case-field">${esc(field.label)}<input name="${name}" ${props} required></label>`;
}

function caseExercise(course, test) {
    const lines = test.turns.map(t => `<div class="turn"><strong>${esc(t.id)} · ${esc(t.role)}</strong>
        <p>${esc(t.text)}</p></div>`).join('');
    return back('quiz', 'Все тесты') + head(course.title, test.title) + `
      <div class="case-layout">
        <aside class="panel case-context">
          <details open><summary>Карточка учебного кейса</summary>${caseFacts(test.facts)}</details>
          <details open><summary>Разговор с клиентом</summary>${lines}</details>
        </aside>
        <section class="task">
          <div class="eyebrow">${icon('list')} Вопрос ${test.index + 1} из ${test.total}</div>
          <div class="track"><span style="width:${100 * (test.index + 1) / test.total}%"></span></div>
          <h2>${esc(test.question.prompt)}</h2>
          <form id="case-answer">${test.question.fields.map(caseField).join('')}
            <p class="error" id="actionError" role="alert"></p><div class="actions">
            <button class="btn dark">${test.index + 1 === test.total ? 'Завершить и получить разбор' : 'Зафиксировать ответ'}</button>
          </div></form>
        </section>
      </div>`;
}

async function submitCase(event, test) {
    event.preventDefault();
    if (saving || !run) return;
    const form = event.target;
    const data = new FormData(form);
    const values = {};
    for (const field of test.question.fields) {
        if (field.kind === 'many') {
            values[field.key] = data.getAll(field.key);
            if (!values[field.key].length) {
                $('#actionError').textContent = 'Выберите хотя бы один вариант в поле «' + field.label + '».';
                form.elements.namedItem(field.key)[0].focus();
                return;
            }
        } else {
            values[field.key] = data.get(field.key);
        }
    }
    saving = true;
    $('button', form).disabled = true;
    try {
        const next = await api('/api/cases/' + run.id + '/answers', {
            person, index: test.index, answer: {question: test.question.id, values}
        });
        displayCase(next);
        main.focus();
        window.scrollTo(0, 0);
    } catch (error) {
        $('#actionError').textContent = error.message;
        $('button', form).disabled = false;
    } finally {
        saving = false;
    }
}

function displayCase(test) {
    if (test.attemptId) {
        run = null;
        saveRun();
        location.hash = 'result/' + test.attemptId;
        return;
    }
    main.innerHTML = caseExercise(courses[run.course], test);
    $('#case-answer').onsubmit = event => submitCase(event, test);
}

function checkDetails(finding) {
    if (!finding.checks) return '';
    return '<div class="case-checks"><p class="small">Первичная проверка по полям</p><p><strong>' + esc(finding.prompt) + '</strong></p>' +
        finding.checks.map(c => `<div class="case-check">
            <div>${pill(verdicts[c.verdict], c.verdict === 'ok' ? 'green' : 'gold')} ${esc(c.label)}</div>
            <p>Ответ сотрудника — ${esc(c.answer)}</p>
            ${c.decisive && c.verdict === "miss" ? "<p>Ошибка в основном решении даёт пропуск по критерию.</p>" : ""}
            ${c.verdict !== 'ok' && !c.missing ? '<p>Ожидалось — ' + esc(c.expected) + '</p>' : ''}
            ${c.missing?.length ? '<p>Пропущено — ' + esc(c.missing.join(' • ')) + '</p>' : ''}
            ${c.extra?.length ? '<p>Выбрано лишнее — ' + esc(c.extra.join(' • ')) + '</p>' : ''}
        </div>`).join('') + '</div>';
}

function findingState(finding, a) {
    const decision = a.review?.decisions.find(d => d.id === finding.id);
    const turnId = decision?.turn || finding.evidence.at(-1);
    const turn = a.analysis.turns.find(t => t.id === turnId && t.role === "Сотрудник");
    return {finding, decision, turn, verdict: decision?.verdict || finding.verdict};
}

function findingBox({finding: f, decision, turn, verdict: v}, a, team) {
    const turns = a.analysis.turns, ids = [...new Set([...f.evidence, ...(decision ? [decision.turn] : [])])];
    const tag = decision ? ({ confirm: "Подтверждено", edit: "Уточнено", dismiss: "Снято" })[decision.action] : "";
    let body = '<article class="panel finding"><div class="actions">' + pill(f.criterion) + ' ' + pill(verdicts[v], v === "ok" ? "green" : v === "miss" ? "red" : "gold") + (tag ? pill(tag) : '') + '</div><h3>' + esc(f.title) + '</h3>' +
        '<div class="evidence">Реплики ' + ids.map(id => '<button type="button" data-turn="' + esc(id) + '">' + esc(id) + '</button>').join("") + '</div>' +
        (turn ? '<blockquote class="quote">' + esc(turn.text) + '</blockquote>' : '');
    body += checkDetails(f);
    if (v !== "ok")
        body += '<p>' + esc(decision?.coaching?.advice || f.advice) + '</p><p class="small">Фраза для следующего разговора</p><p>«' + esc(decision?.coaching?.example || f.example) + '»</p>';
    if (decision?.comment)
        body += '<p class="small">Комментарий руководителя</p><p>' + esc(decision.comment) + '</p>';
    if (team && a.status === "auto" && f.verdict !== "ok") {
        body += '<fieldset class="form-part" data-finding="' + f.id + '"><label class="field">Решение руководителя<select required name="action"><option value="">Выберите решение</option><option value="confirm">Подтвердить</option><option value="edit">Уточнить</option><option value="dismiss">Снять</option></select></label>' +
            '<div class="edit-fields" hidden><label class="field">Уточнённый вердикт<select name="verdict">' + Object.entries(verdicts).map(([id, t]) => '<option value="' + id + '" ' + (id === v ? 'selected' : '') + '>' + t + '</option>').join("") + '</select></label>' +
            '<label class="field">Реплика сотрудника<select name="turn">' + turns.filter(t => t.role === 'Сотрудник').map(t => '<option value="' + t.id + '" ' + (t.id === turn?.id ? 'selected' : '') + '>' + t.id + ' · ' + esc(t.text) + '</option>').join("") + '</select></label></div>' +
            '<label class="field">Комментарий<textarea name="comment" maxlength="1500"></textarea></label></fieldset>';
    }
    if (!team && v !== "ok")
        body += '<div class="actions">' + link('run/' + f.practice + '/' + a.id, 'Отработать в тренажёре', 'quiet', 'headset') + '</div>';
    return body + '</article>';
}

function operatorFocus({finding, decision, turn, verdict}, a) {
    const coach = decision?.coaching || (!a.review && a.coach?.cards.find(c => c.id === finding.id && c.turn === turn?.id));
    const feedback = coach || finding;
    // Цитируем лишний пункт только из исходного ответа на этот вопрос.
    const excerpt = turn && turn.id === finding.evidence.at(-1) &&
        finding.checks?.flatMap(check => check.extra || []).find(text => turn.text.includes(text));
    const replyLabel = courses[a.course].kind === "quiz" ? (excerpt ? "Из вашего ответа" : "Ваш ответ") : "Ваша реплика";
    return `<section class="result-focus" data-focus="${esc(finding.id)}" aria-labelledby="focus-title">
        <div class="result-reply">
            <h2 id="focus-title">Что улучшить</h2>
            <p class="focus-criterion">${pill(verdicts[verdict], verdict === "miss" ? "red" : "gold")} ${esc(finding.title)}</p>
            ${turn ? `<button class="turn-reference" type="button" data-turn="${esc(turn.id)}">${replyLabel} · ${esc(turn.id)}</button>
                <blockquote>${esc(excerpt || turn.text)}</blockquote>` : ""}
        </div>
        <div class="result-example">
            <h2>${icon("chat")}Попробуйте сказать</h2>
            <blockquote>«${esc(feedback.example)}»</blockquote>
            <p class="phrase-advice">${esc(feedback.advice)}</p>
        </div>
        ${decision?.comment ? `<div class="result-comment"><strong>Комментарий руководителя</strong><p>${esc(decision.comment)}</p></div>` : ""}
    </section>`;
}

function operatorFeedback(a, score, passed, focus) {
    const strengths = passed.map(({finding, turn}) => `<li>${icon("check")}${turn ?
        `<button class="turn-reference" type="button" data-turn="${esc(turn.id)}" aria-label="${esc(finding.title)} · открыть ответ ${esc(turn.id)}">${esc(finding.title)}</button>` :
        esc(finding.title)}</li>`).join("");
    let lesson = "";
    if (focus) {
        lesson = operatorFocus(focus, a);
    } else {
        const success = passed.find(({finding, turn}) => turn && finding.verdict === "ok" && finding.example);
        if (success) {
            lesson = `<section class="result-keep"><div class="result-example">
                <h2>${icon("chat")}Фраза для следующего разговора</h2>
                <blockquote>«${esc(success.finding.example)}»</blockquote>
                <button class="turn-reference" type="button" data-turn="${esc(success.turn.id)}">Ваш ответ · ${esc(success.turn.id)}</button>
            </div></section>`;
        }
    }
    return `<div class="result-feedback">
            <div class="result-outcome">
                <div class="result-grade">${score}</div>
                <section class="result-strengths"><h2>Что получилось</h2>
                    ${strengths ? `<ul>${strengths}</ul>` : "<p>Пока нет полностью выполненных критериев.</p>"}
                </section>
            </div>
            ${lesson}
        </div>
        <div class="actions result-actions">
            ${focus ? link('run/' + focus.finding.practice + '/' + a.id, 'Отработать в тренажёре', 'dark', 'headset') : ""}
            ${link('run/' + a.course, 'Пройти ещё раз', 'quiet')}
        </div>`;
}

function result(a, team) {
    const c = courses[a.course];
    const items = a.analysis.findings.map(f => findingState(f, a));
    const problems = items.filter(item => item.verdict !== "ok");
    const passed = items.filter(item => item.verdict === "ok");
    const successes = passed.map(item => {
        if (item.decision) return findingBox(item, a, team);
        const f = item.finding;
        const links = f.evidence.map(id => `<button type="button" data-turn="${esc(id)}">${esc(id)}</button>`);
        return `<div class="turn"><strong>${esc(f.criterion)} · ${esc(f.title)}</strong>${checkDetails(f)}
            <div class="evidence">Реплики ${links.join("")}</div></div>`;
    });
    const findings = problems.map(f => findingBox(f, a, team)).join("") +
        (passed.length ? `<details class="panel" ${problems.length ? "" : "open"}>
            <summary>Выполненные критерии (${passed.length})</summary>${successes.join("")}</details>` : "") +
        (team && a.status === "auto" ?
            '<p id="actionError" class="error" role="alert"></p><button class="btn dark">Сохранить правку</button>' : "");
    const origin = a.sourceAttempt ? '<p class="note">Отработка замечания · <a class="text-link" href="#' +
        (team ? 'review' : 'result') + '/' + esc(a.sourceAttempt) + '">Исходная попытка</a></p>' : '';
    const header = back(team ? "journal" : "history", team ? "Журнал команды" : "Мои попытки") +
        head(c.title, model.people[a.person] + " · " + kind(c) + " · " + fmt(a.created));
    const score = `<div><strong class="score-hc" style="--hc:${scoreColor(a.score)}">${a.score}<small> / 100</small></strong>
        <p class="small">${a.review ? 'Итог руководителя · Исходная оценка ' + a.analysis.score : 'Оценка по учебным критериям'}</p></div>
        ${pill(statuses[a.status], "green")}`;
    const transcriptTitle = c.kind === "quiz" ? "Вопросы и ответы" : "Диалог";
    const transcript = (a.analysis.facts ? '<div class="panel case-summary"><h3>' + esc(a.analysis.caseTitle) + '</h3>' + caseFacts(a.analysis.facts) + '</div>' : '') +
        a.analysis.turns.map(t => '<div class="turn" tabindex="-1" id="turn-' + t.id + '"><strong>' + t.id + ' · ' + esc(t.role) + '</strong><p>' + esc(t.text) + '</p></div>').join("");
    const review = `<p class="small">${esc(a.analysis.source)}</p>
        ${a.analysis.followup ? '<p class="note">' + esc(a.analysis.followup) + '</p>' : ''}
        <form id="findings" class="stack">${findings}</form>`;
    if (!team) {
        const focus = problems.find(item => item.verdict === "miss") || problems[0];
        return `<div class="operator-result">${header}${operatorFeedback(a, score, passed, focus)}${origin}
            <div class="result-details">
                <details><summary>Разбор по критериям</summary>${review}</details>
                <details><summary>${transcriptTitle}</summary>${transcript}</details>
            </div></div>`;
    }
    return `${header}<div class="panel section-line">${score}</div>${origin}
        <div class="section-line block"><h2>Разбор попытки</h2></div>
        <div class="result block"><div>${review}</div>
            <aside class="panel"><h2>${transcriptTitle}</h2>${transcript}</aside>
        </div>`;
}

async function render(reloadList = false) {
    const id = ++generation;
    currentHash = location.hash || "#home";
    const [page, key, origin = null] = currentHash.slice(1).split("/");
    const team = page === "review";
    if (leader() ? !["journal", "review"].includes(page) : ["journal", "review"].includes(page)) {
        location.replace(leader() ? "#journal" : "#home");
        return;
    }
    const sectionKey = areas[page] ? page : team ? "journal" : page === "result" ? "history" : page === "run" && courses[key] ? courses[key].kind : "home";
    navigation(sectionKey);
    if (reloadList && ["home", "history", "journal", "calls"].includes(page)) {
        try {
            await refresh();
            if (id !== generation)
                return;
        }
        catch (error) {
            // Нет связи: показываем последние загруженные данные (или нули) и тихо повторяем запрос, без технической ошибки.
            if (id !== generation)
                return;
            offline(true);
            setTimeout(() => { if (id === generation) render(true); }, 4000);
        }
    }
    if (page === "run" && courses[key]) {
        if (origin && !model.attempts.some(a => a.id === origin && a.person === person && a.practice.some(p => p.course === key))) {
            main.innerHTML = back("home", "Моё обучение") + head("Тренировка недоступна", "Проверьте профиль сотрудника и исходную попытку.");
            return;
        }
        prepareRun(courses[key], origin);
        if (courses[key].kind === 'quiz') {
            main.innerHTML = '<p>Открываем ваш вариант теста…</p>';
            try {
                const test = await api('/api/cases', {id: run.id, course: key, person});
                if (id === generation) displayCase(test);
            } catch (error) {
                if (id === generation) main.innerHTML = back('quiz', 'Все тесты') +
                    '<p class="error">' + esc(error.message) + '</p><button class="btn" data-reload>Повторить</button>';
            }
        } else {
            main.innerHTML = exercise(courses[key]);
        }
    }
    else if (page === "result" || team) {
        main.innerHTML = '<p>Загрузка попытки…</p>';
        try {
            const a = await api("/api/attempts/" + encodeURIComponent(key));
            if (id !== generation)
                return;
            if (!team && a.person !== person) {
                location.replace("#history");
                return;
            }
            main.innerHTML = result(a, team);
            const tabs = $("#nav");
            if (!team && tabs.scrollWidth > tabs.clientWidth) {
                const active = $('[aria-current="page"]', tabs);
                tabs.scrollLeft = active.offsetLeft + (active.offsetWidth - tabs.clientWidth) / 2;
            }
            $("#findings").onsubmit = e => submitReview(e, a.id);
        }
        catch (e) {
            if (id === generation)
                main.innerHTML = back(sectionKey, areas[sectionKey][0]) + '<p class="error">' + esc(e.message) + '</p>';
        }
    }
    else if (page === "calls")
        main.innerHTML = myCalls();
    else if (page === "quiz" || page === "trainer")
        main.innerHTML = catalog(page);
    else if (page === "journal" || page === "history")
        main.innerHTML = journal(page === "journal");
    else
        main.innerHTML = home();
}

async function submitAnswer(event) {
    event.preventDefault();
    if (saving || !run)
        return;
    const value = Number(new FormData(event.target).get("answer"));
    if (run.answers.length + 1 < courses[run.course].steps.length) {
        run.answers.push(value);
        saveRun();
        await render();
        main.focus();
        return;
    }
    saving = true;
    const btn = $("button", event.target);
    btn.disabled = true;
    try {
        const attempt = await api("/api/attempts", { ...run, answers: [...run.answers, value] });
        await refresh();
        run = null;
        saveRun();
        location.hash = "result/" + attempt.id;
    }
    catch (e) {
        $("#actionError").textContent = e.message;
        btn.disabled = false;
    }
    finally {
        saving = false;
    }
}

async function submitReview(event, id) {
    event.preventDefault();
    if (saving)
        return;
    const decisions = [...event.target.querySelectorAll("[data-finding]")].map(box => ({
        id: box.dataset.finding, action: $('[name=action]', box).value, verdict: $('[name=verdict]', box).value,
        turn: $('[name=turn]', box).value, comment: $('[name=comment]', box).value,
    }));
    saving = true;
    const btn = $("button.btn", event.target);
    btn.disabled = true;
    try {
        await api("/api/attempts/" + id + "/review", { decisions });
        await refresh();
        await render();
        window.scrollTo(0, 0);
    }
    catch (e) {
        const msg = $("#actionError");
        if (msg)
            msg.textContent = e.message;
        btn.disabled = false;
    }
    finally {
        saving = false;
    }
}

async function allowLeave() {
    if (!run || !currentHash.startsWith("#run/"))
        return true;
    const dialog = $("#leave");
    if (dialog.open || saving)
        return false;
    dialog.returnValue = "stay";
    dialog.showModal();
    const result = await new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "leave"), { once: true }));
    if (result) {
        run = null;
        saveRun();
    }
    return result;
}
window.addEventListener("hashchange", async () => {
    if (!model)
        return;
    if (saving || !await allowLeave()) {
        history.replaceState(null, "", currentHash);
        return;
    }
    await render(true);
    window.scrollTo(0, 0);
});
$("#menu").onclick = () => $("#menu").setAttribute("aria-expanded", String($("#sidebar").classList.toggle("open")));
$("#logout").onclick = async () => {
    if (saving || !await allowLeave())
        return;
    await api("/api/logout", {}).catch(() => {});
    sessionStorage.removeItem("signal.academy");
    location.hash = "";
    location.reload();
};
main.addEventListener("submit", e => { if (e.target.id === "answer")
    submitAnswer(e); });
main.addEventListener("click", e => {
    if (e.target.closest("[data-reload]")) {
        render(true);
        return;
    }
    const b = e.target.closest("[data-turn]");
    if (b) {
        const t = document.getElementById("turn-" + b.dataset.turn);
        if (!t) return;
        const transcript = t.closest("details");
        if (transcript) transcript.open = true;
        t.focus();
        t.scrollIntoView({ block: "center" });
    }
});
main.addEventListener("change", e => {
    if (e.target.name === "action") {
        const box = e.target.closest("fieldset");
        $(".edit-fields", box).hidden = e.target.value !== "edit";
        $("textarea", box).required = ["edit", "dismiss"].includes(e.target.value);
    }
    else if (e.target.id === "filterPerson" || e.target.id === "filterStatus") {
        filters[e.target.id === "filterPerson" ? "person" : "status"] = e.target.value;
        main.innerHTML = journal(true);
    }
});
async function signIn() {
    if (sessionStorage.getItem("signal.academy")) {
        try { return await api("/api/me"); } catch (e) { sessionStorage.removeItem("signal.academy"); }
    }
    document.body.classList.add("signed-out");
    $("#login").hidden = false;
    $(".login-tabs").onclick = e => {
        const b = e.target.closest("[data-mode]");
        if (!b) return;
        $(".login-tabs").querySelectorAll("button").forEach(x => x.setAttribute("aria-selected", String(x === b)));
        $("#codeForm").hidden = b.dataset.mode !== "code";
        $("#passForm").hidden = b.dataset.mode !== "pass";
        $("#loginErr").textContent = "";
    };
    return new Promise(resolve => {
        const go = body => async e => {
            e.preventDefault();
            $("#loginErr").textContent = "";
            try {
                const j = await api("/api/login", body(e.target));
                sessionStorage.setItem("signal.academy", j.token);
                $("#login").hidden = true;
                document.body.classList.remove("signed-out");
                resolve(j.user);
            } catch (x) { $("#loginErr").textContent = x.message; }
        };
        $("#codeForm").onsubmit = go(f => ({ code: f.code.value }));
        $("#passForm").onsubmit = go(f => ({ login: f.username.value, password: f.password.value }));
    });
}
(async () => {
    try {
        me = await signIn();
        person = me.person;
        document.body.dataset.role = me.role;
        if (!leader()) {
            document.body.dataset.person = person;  // профиль для учебного помощника (dialog_agent/web/chat.js)
            $("#chat-open").hidden = false;
        }
        if (leader()) {
            // руководители проверяют обучение в своём рабочем месте: вкладка «Команда» → «Обучение команды»
            $("#initials").textContent = me.name.split(" ").map(n => n[0]).join("").slice(0, 2);
            $("#meName").textContent = me.name; $("#meTitle").textContent = me.title; $("#profile").hidden = false;
            $("#nav").innerHTML = "";
            main.innerHTML = head("Обучение команды — в рабочем месте", "Прохождение, средний балл, ошибки сотрудников и решения по попыткам собраны в SkyNet Signal во вкладке «Команда».") +
                '<div class="card"><p>Академия — учебная платформа для менеджеров. Вы видите ту же картину по своему ' + (me.role === "rop" ? "отделу продаж" : "отделу") + ' в рабочем месте руководителя.</p><p><a class="btn dark" href="http://127.0.0.1:8101/#training">Открыть «Обучение команды»</a></p></div>';
            return;
        }
        await refresh();
        await render();
    }
    catch (e) {
        main.innerHTML = head("Подключаемся к Академии…", "Сервер обучения пока не отвечает. Повторим через несколько секунд.") + '<button id="retry" class="btn">Повторить сейчас</button>';
        $("#retry").onclick = () => location.reload();
        setTimeout(() => location.reload(), 5000);
    }
})();

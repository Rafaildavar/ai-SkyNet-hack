"use strict";

(() => {
    const byId = id => document.getElementById(id);
    const panel = byId("academy-chat"), open = byId("chat-open"), form = byId("chat-form");
    const feed = byId("chat-feed"), input = byId("chat-question"), status = byId("chat-status");
    const choices = byId("chat-choices"), send = byId("chat-send");
    let generation = 0, session, revision, pending;

    function context() {
        const [page, target = "", number = ""] = (location.hash.slice(1).split("?")[0] || "home").split("/");
        const person = document.body.dataset.person || byId("person")?.value || "";
        const targetId = page === "skill-result" ? target + "/" + number : target;
        const result = ["result", "review", "skill-result"].includes(page);
        const scope = result ? (page === "review" ? "result" : page) + "/" + targetId : "general";
        const key = "signal.chat." + person + "." + scope;
        let thread = sessionStorage.getItem(key);
        if (!thread) {
            thread = crypto.randomUUID();
            sessionStorage.setItem(key, thread);
        }
        const run = JSON.parse(sessionStorage.getItem("signal.run") || "null");
        const active = page === "run" && run?.person === person && run.course === target;
        return {person, page, target: targetId, thread, ...(active ? {run: run.id, choices: run.answers} : {})};
    }

    async function request(path, data) {
        const headers = {"Content-Type": "application/json"};
        const token = sessionStorage.getItem("signal.academy");
        if (token) headers.Authorization = "Bearer " + token;
        const res = await fetch("/api/dialog/" + path, {method: "POST", headers, body: JSON.stringify(data)});
        const value = await res.json();
        if (!res.ok) throw Object.assign(new Error(value.error || "Не удалось открыть диалог."), {status: res.status});
        return value;
    }

    function element(tag, text, className) {
        const node = document.createElement(tag);
        node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function showTurn(ref) {
        const target = byId("turn-" + ref);
        if (!target) return;
        panel.close();
        const transcript = target.closest("details");
        if (transcript) transcript.open = true;
        target.focus();
        target.scrollIntoView({block: "center"});
    }

    function message(question, reply) {
        const pair = element("article", "", "chat-pair");
        pair.append(element("p", question, "chat-user"));
        const label = reply.mode === "local" ? "Помощник · локальный ответ" : "Помощник";
        pair.append(element("strong", label, "chat-speaker"), element("p", reply.answer, "chat-answer"));
        for (const source of reply.sources) {
            const row = element("div", "", "chat-source");
            if (source.turns.length) {
                row.append(element("span", source.title));
                for (const ref of source.turns) {
                    const jump = element("button", ref);
                    jump.type = "button";
                    jump.setAttribute("aria-label", "Открыть реплику " + ref);
                    jump.onclick = () => showTurn(ref);
                    row.append(jump);
                }
            } else if (source.excerpt) {
                const detail = element("details", "");
                detail.append(element("summary", source.title), element("p", source.excerpt));
                row.append(detail);
            } else {
                const link = element("a", source.title);
                link.href = "#" + source.route;
                link.onclick = () => panel.close();
                row.append(link);
            }
            pair.append(row);
        }
        feed.append(pair);
        feed.scrollTop = feed.scrollHeight;
    }

    function busy(value) {
        send.disabled = value;
        input.readOnly = value;
        choices.querySelectorAll("button").forEach(b => b.disabled = value);
    }

    async function load() {
        const current = ++generation;
        session = context();
        pending = null;
        revision = 0;
        feed.replaceChildren();
        choices.replaceChildren();
        const inResult = ["result", "review", "skill-result"].includes(session.page);
        byId("chat-context").textContent = inResult ? "По открытому разбору" : "По учебной платформе";
        byId("chat-start").hidden = true;
        const prompts = inResult ? ["Как улучшить мой ответ?", "Объясните мою оценку"] :
            ["Какие есть тренажёры?", "Где посмотреть мои попытки?"];
        for (const prompt of prompts) {
            const button = element("button", prompt);
            button.type = "button";
            button.onclick = () => { input.value = prompt; form.requestSubmit(); };
            choices.append(button);
        }
        busy(true);
        status.textContent = "Открываю переписку…";
        try {
            const data = await request("history", session);
            if (current !== generation) return;
            revision = data.revision;
            data.messages.forEach(item => message(item.question, item));
            byId("chat-start").hidden = !!revision;
            status.textContent = "";
            busy(false);
            input.focus({preventScroll: true});
        } catch (error) {
            if (current !== generation) return;
            status.textContent = error.message + " Закройте и снова откройте помощник.";
        }
    }

    open.onclick = () => {
        if (panel.open) { panel.close(); return; }
        if (matchMedia("(max-width: 650px)").matches) panel.showModal();
        else panel.show();
        open.setAttribute("aria-expanded", "true");
        input.value = "";
        load();
    };
    byId("chat-close").onclick = () => panel.close();
    // Разворот на всё окно: длинные разборы и списки удобнее читать широко. Выбор запоминается до закрытия вкладки.
    const expand = byId("chat-expand");
    const setFull = on => {
        panel.classList.toggle("chat-full", on);
        if (expand) {
            expand.setAttribute("aria-pressed", String(on));
            expand.setAttribute("aria-label", on ? "Свернуть помощник" : "Развернуть помощник на всё окно");
            expand.title = on ? "Свернуть" : "На всё окно";
        }
        sessionStorage.setItem("signal.chat.full", on ? "1" : "");
    };
    if (expand) expand.onclick = () => setFull(!panel.classList.contains("chat-full"));
    setFull(sessionStorage.getItem("signal.chat.full") === "1");
    panel.addEventListener("close", () => {
        generation++;
        open.setAttribute("aria-expanded", "false");
    });
    panel.addEventListener("keydown", event => {
        if (event.key === "Escape") { event.preventDefault(); panel.close(); open.focus(); }
    });
    window.addEventListener("hashchange", () => { if (panel.open) panel.close(); });
    byId("person")?.addEventListener("change", () => { if (panel.open) panel.close(); });
    input.onkeydown = event => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            if (!send.disabled) form.requestSubmit();
        }
    };
    form.onsubmit = async event => {
        event.preventDefault();
        const question = input.value.trim();
        session = context();
        if (!question || send.disabled) return;
        const current = generation;
        if (!pending || pending.message !== question) pending = {...session, revision, message: question, request: crypto.randomUUID()};
        busy(true);
        status.textContent = "Ищу ответ в материалах академии…";
        try {
            const reply = await request("message", pending);
            if (generation !== current) return;
            revision = reply.revision;
            pending = null;
            message(question, reply);
            byId("chat-start").hidden = true;
            input.value = "";
            status.textContent = "";
        } catch (error) {
            if (generation !== current) return;
            if (error.status === 409) { await load(); return; }
            status.textContent = error.message + " Попробуйте отправить ещё раз.";
        } finally {
            if (generation === current) { busy(false); input.focus(); }
        }
    };
})();

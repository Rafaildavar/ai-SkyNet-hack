/* Стеклянный выпадающий список вместо системного меню macOS.
   Настоящий <select> остаётся в разметке (формы, id, обработчики change работают как раньше), поверх рисуется кнопка и меню.
   Подхватывает списки, которые приложение рисует позже, и программную смену value. Цвет пункта — из data-zone, если он есть. */
(() => {
  if (window.GlassSelect) return;
  const done = new WeakMap();
  let open = null;

  const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  Object.defineProperty(HTMLSelectElement.prototype, "value", {
    get() { return desc.get.call(this); },
    set(v) { desc.set.call(this, v); done.get(this)?.sync(); },
    configurable: true,
  });
  const idx = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
  Object.defineProperty(HTMLSelectElement.prototype, "selectedIndex", {
    get() { return idx.get.call(this); },
    set(v) { idx.set.call(this, v); done.get(this)?.sync(); },
    configurable: true,
  });

  function close() {
    if (!open) return;
    open.menu.remove();
    open.btn.setAttribute("aria-expanded", "false");
    open.btn.classList.remove("gs-open");
    open = null;
  }

  function enhance(sel) {
    if (done.has(sel) || sel.multiple || sel.size > 1 || sel.closest("[data-native-select]")) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "gs-btn " + sel.className;
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    const label = sel.getAttribute("aria-label") || sel.closest("label")?.firstChild?.textContent?.trim();
    if (label) btn.setAttribute("aria-label", label);
    btn.innerHTML = '<span class="gs-val"></span><i aria-hidden="true"></i>';
    const full = !sel.offsetWidth || sel.offsetWidth >= sel.parentElement.clientWidth - 40 || getComputedStyle(sel).display === "block";
    if (!full) btn.style.width = Math.max(sel.offsetWidth, 120) + "px";
    sel.classList.add("gs-native");
    sel.tabIndex = -1;
    sel.setAttribute("aria-hidden", "true");
    sel.after(btn);

    const api = {
      sync() {
        const o = sel.options[sel.selectedIndex];
        btn.querySelector(".gs-val").textContent = o ? o.textContent : "";
        if (o?.dataset.zone) btn.dataset.zone = o.dataset.zone; else if (sel.dataset.zone) btn.dataset.zone = sel.dataset.zone; else delete btn.dataset.zone;
        btn.disabled = sel.disabled;
      },
    };
    done.set(sel, api);
    api.sync();
    new MutationObserver(() => api.sync()).observe(sel, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled", "data-zone", "selected"] });
    sel.addEventListener("change", () => api.sync());
    sel.addEventListener("invalid", () => { btn.classList.add("gs-invalid"); btn.focus(); });
    sel.addEventListener("change", () => btn.classList.toggle("gs-invalid", !sel.checkValidity()));

    const choose = o => {
      if (!o || o.disabled) return;
      if (sel.value !== o.value) {
        desc.set.call(sel, o.value);
        sel.dispatchEvent(new Event("input", { bubbles: true }));
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      }
      api.sync();
      close();
      btn.focus();
    };

    const show = () => {
      if (open?.btn === btn) return close();
      close();
      const menu = document.createElement("div");
      menu.className = "gs-menu";
      menu.setAttribute("role", "listbox");
      const items = [];
      const add = (o, parent) => {
        const it = document.createElement("div");
        it.className = "gs-opt";
        it.setAttribute("role", "option");
        it.textContent = o.textContent;
        if (o.dataset.zone) it.dataset.zone = o.dataset.zone;
        if (o.disabled) it.setAttribute("aria-disabled", "true");
        if (o.selected) it.setAttribute("aria-selected", "true");
        it.onmousedown = e => e.preventDefault();
        it.onclick = () => choose(o);
        it._opt = o;
        parent.append(it);
        items.push(it);
      };
      for (const child of sel.children) {
        if (child.tagName === "OPTGROUP") {
          const h = document.createElement("div");
          h.className = "gs-group";
          h.textContent = child.label;
          menu.append(h);
          [...child.children].forEach(o => add(o, menu));
        } else add(child, menu);
      }
      document.body.append(menu);
      const r = btn.getBoundingClientRect(), below = innerHeight - r.bottom - 12, above = r.top - 12;
      const up = below < 220 && above > below;
      menu.style.minWidth = r.width + "px";
      menu.style.left = Math.min(r.left, innerWidth - menu.offsetWidth - 8) + "px";
      menu.style.maxHeight = Math.max(160, Math.min(380, up ? above : below)) + "px";
      menu.style.top = (up ? r.top - Math.min(menu.offsetHeight, Math.max(160, Math.min(380, above))) - 6 : r.bottom + 6) + "px";
      let cur = Math.max(0, items.findIndex(i => i._opt.selected));
      const mark = n => {
        items[cur]?.classList.remove("gs-cur");
        cur = (n + items.length) % items.length;
        items[cur].classList.add("gs-cur");
        items[cur].scrollIntoView({ block: "nearest" });
      };
      mark(cur);
      btn.setAttribute("aria-expanded", "true");
      btn.classList.add("gs-open");
      open = { btn, menu, mark: d => mark(cur + d), pick: () => choose(items[cur]._opt), find: ch => {
        const n = items.findIndex((it, i) => i > cur && it.textContent.trim().toLowerCase().startsWith(ch));
        const m = n >= 0 ? n : items.findIndex(it => it.textContent.trim().toLowerCase().startsWith(ch));
        if (m >= 0) mark(m);
      } };
    };
    btn.addEventListener("click", show);
    btn.addEventListener("keydown", e => {
      if (!open || open.btn !== btn) {
        if (["ArrowDown", "ArrowUp", " ", "Enter"].includes(e.key)) { e.preventDefault(); show(); }
        return;
      }
      if (e.key === "ArrowDown") { e.preventDefault(); open.mark(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); open.mark(-1); }
      else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open.pick(); }
      else if (e.key === "Escape" || e.key === "Tab") { close(); }
      else if (e.key.length === 1) open.find(e.key.toLowerCase());
    });
  }

  const scan = root => (root.matches?.("select") ? [root] : root.querySelectorAll?.("select") || []).forEach(enhance);
  document.addEventListener("mousedown", e => { if (open && !open.menu.contains(e.target) && !open.btn.contains(e.target)) close(); });
  addEventListener("resize", close);
  addEventListener("scroll", e => { if (open && !open.menu.contains(e.target)) close(); }, true);
  const start = () => {
    scan(document);
    new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => n.nodeType === 1 && scan(n)))).observe(document.body, { childList: true, subtree: true });
  };
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
  window.GlassSelect = { enhance, close };
})();

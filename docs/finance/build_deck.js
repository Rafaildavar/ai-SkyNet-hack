const pptxgen = require("pptxgenjs");
const fs = require("fs");
const { applyTheme } = require("/root/.claude/skills/synced/6f0b0960-c30f-4208-97c8-1c43131f2530_6ff89598-8a4d-4915-bbac-e7b2c3c90f2b/pptx/scripts/apply_theme.js");
const D = JSON.parse(fs.readFileSync("/home/claude/finmodel/deckdata.json", "utf8"));
const V = D.v;
const b = (k) => V[k][1];               // базовый сценарий

const NAVY = "050D33", NAVY2 = "1B2A5C", GREEN = "6FB316", GREEN_D = "4E8A0C", BLUE = "196DFF",
  AMBER = "F2A100", RED = "EB5656", GREY = "6B7593", LIGHT = "F3F6FB", LINE = "D5DBE8", WHITE = "FFFFFF", PALE_G = "EAF5DC", PALE_B = "E6EFFF";
const THEME = { name: "SkyNet Signal Business", headFontFace: "Arial", bodyFontFace: "Calibri",
  colors: { dk1: NAVY, lt1: WHITE, dk2: NAVY2, lt2: LIGHT, accent1: GREEN, accent2: BLUE, accent3: AMBER, accent4: RED,
    accent5: GREY, accent6: "C9E8A2", hlink: BLUE, folHlink: GREY } };

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.author = "Agent Smith &amp; Co";
pres.company = "Agent Smith &amp; Co";
pres.title = "SkyNet Signal — бизнес-блок: экономика, развитие людей, рынок";
const W = 13.33, H = 7.5, M = 0.6;

const nf = (x, d = 0) => {
  const s = Math.abs(x).toFixed(d).split(".");
  s[0] = s[0].replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return (x < 0 ? "−" : "") + s.join(",");
};
const mln = (x, d = 1) => nf(x / 1e6, d);

pres.defineSlideMaster({ title: "TITLE_DARK", background: { color: NAVY }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: M, y: 2.2, w: W - 2 * M, h: 1.7, fontSize: 40, bold: true, color: WHITE, fontFace: "Arial", valign: "bottom", align: "left" }, text: "" } },
  { placeholder: { options: { name: "body", type: "body", x: M, y: 4.05, w: W - 2 * M, h: 1.4, fontSize: 18, color: "C9E8A2", valign: "top", align: "left" }, text: "" } },
] });
pres.defineSlideMaster({ title: "CONTENT", background: { color: WHITE }, objects: [
  { rect: { x: 0, y: 0, w: 0.16, h: H, fill: { color: GREEN }, line: { color: GREEN } } },
  { placeholder: { options: { name: "title", type: "title", x: M, y: 0.32, w: W - 2 * M, h: 0.7, fontSize: 24, bold: true, color: NAVY, fontFace: "Arial", valign: "middle", align: "left", margin: 0 }, text: "" } },
  { placeholder: { options: { name: "body", type: "body", x: M, y: 1.05, w: W - 2 * M, h: 0.45, fontSize: 15, color: GREY, valign: "top", align: "left", margin: 0 }, text: "" } },
  { text: { text: "SkyNet Signal · Agent Smith & Co · бизнес-блок", options: { x: M, y: H - 0.42, w: 6, h: 0.3, fontSize: 9, color: GREY, isTextBox: true, margin: 0 } } },
], slideNumber: { x: W - 1.0, y: H - 0.42, w: 0.5, h: 0.3, fontSize: 9, color: GREY } });

function txt(s, t, o) { s.addText(t, Object.assign({ isTextBox: true, margin: 0, fontFace: "Calibri", color: NAVY, fontSize: 13, valign: "top" }, o)); }
function box(s, x, y, w, h, fill, line, name) {
  s.addShape(pres.ShapeType.roundRect, { x, y, w, h, fill: { color: fill }, line: { color: line || fill, width: 1 }, rectRadius: 0.08, objectName: name });
}
function rect(s, x, y, w, h, fill, line) { s.addShape(pres.ShapeType.rect, { x, y, w, h, fill: { color: fill }, line: { color: line || fill, width: 0.75 } }); }
function src(s, t) { txt(s, t, { x: M, y: H - 0.78, w: W - 2 * M, h: 0.32, fontSize: 9, color: GREY, valign: "bottom" }); }
function stat(s, x, y, w, big, label, color, bigSize = 34) {
  txt(s, big, { x, y, w, h: 0.7, fontSize: bigSize, bold: true, color: color || NAVY, fontFace: "Arial", valign: "bottom" });
  txt(s, label, { x, y: y + 0.75, w, h: 0.7, fontSize: 12.5, color: GREY });
}
function arrowR(s, x, y, w, color) {
  s.addShape(pres.ShapeType.line, { x, y, w, h: 0, line: { color: color || GREY, width: 1.5, endArrowType: "triangle" } });
}
function dot(s, x, y, d, color) { s.addShape(pres.ShapeType.ellipse, { x: x - d / 2, y: y - d / 2, w: d, h: d, fill: { color }, line: { color: WHITE, width: 1.5 } }); }
function seg(s, x1, y1, x2, y2, color, dash) {
  const o = { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.max(Math.abs(x2 - x1), 0.001), h: Math.max(Math.abs(y2 - y1), 0.001),
    line: { color, width: 2.25, dashType: dash || "solid" } };
  if ((y2 < y1) !== (x2 < x1)) o.flipV = true;
  s.addShape(pres.ShapeType.line, o);
}
function addContent(section, title, sub) {
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  if (sub) s.addText(sub, { placeholder: "body" });
  return s;
}

// ================= 1. Титул =================
pres.addSection({ title: "Титул" });
let s = pres.addSlide({ masterName: "TITLE_DARK", sectionTitle: "Титул" });
txt(s, "ХАКАТОН SKYNET SIGNAL · ЗАДАЧА 04 · AGENT SMITH & CO", { x: M, y: 1.55, w: W - 2 * M, h: 0.4, fontSize: 13, color: GREEN, charSpacing: 3, bold: true });
s.addText("Экономика, развитие людей и рынок", { placeholder: "title" });
s.addText([
  { text: "Бизнес-блок SkyNet Signal: объём работы контакт-центра, финансовый эффект, путь клиента и сотрудника, кабинет и дашборды, сравнение с рынком", options: { breakLine: true } },
  { text: "Факты SkyNet: 1 000 звонков в поддержку в день; менеджер продаж — до 100 звонков в день по 2–3 минуты; команда — 12 менеджеров на супервайзера. Остальное — публичные данные и допущения с источниками.", options: { fontSize: 14, color: "A9B3CC" } },
], { placeholder: "body" });
s.addNotes("Этот блок дополняет основную презентацию: слайды можно переносить по одному.");

// ================= 2. SkyNet =================
pres.addSection({ title: "Масштаб" });
s = addContent("Масштаб", "SkyNet — крупный независимый провайдер Петербурга", "Публичные цифры и данные SkyNet, на которых построен весь расчёт");
const st = [["3,35 млрд ₽", "выручка 2025 года (СПАРК)", NAVY], ["375 млн ₽", "чистая прибыль 2025 года", NAVY], ["500+", "сотрудников (hh.ru)", NAVY], ["1 000", "звонков в поддержку в день — данные SkyNet", GREEN_D], ["до 100", "звонков в день у менеджера продаж, по 2–3 минуты — данные SkyNet", GREEN_D]];
st.forEach((a, i) => { const x = M + i * 2.45; box(s, x, 1.75, 2.3, 2.05, i > 2 ? PALE_G : LIGHT); stat(s, x + 0.2, 1.85, 1.95, a[0], a[1], a[2], 22); });
txt(s, "Растёт покупками локальных провайдеров", { x: M, y: 4.15, w: 8, h: 0.4, fontSize: 16, bold: true, fontFace: "Arial" });
const tl = [["2024", "«Кантри Онлайн»", "частный сектор на севере Ленобласти"], ["2025", "«Фартел»", "97 тыс. домовладений на юге Ленобласти"], ["2026", "«Перспектива»", "Выборгский район"], ["2026", "Rnet", "юг Петербурга"]];
s.addShape(pres.ShapeType.line, { x: M + 0.3, y: 4.95, w: 10.05, h: 0, line: { color: LINE, width: 3 } });
tl.forEach((a, i) => { const x = M + 0.3 + i * 3.35; dot(s, x, 4.95, 0.28, GREEN);
  txt(s, a[0], { x: x - 0.1, y: 5.15, w: 1, h: 0.3, fontSize: 13, bold: true, color: GREEN_D });
  txt(s, a[1], { x: x - 0.1, y: 5.45, w: 3.1, h: 0.3, fontSize: 14, bold: true });
  txt(s, a[2], { x: x - 0.1, y: 5.78, w: 3.1, h: 0.5, fontSize: 12, color: GREY }); });
txt(s, "После каждой покупки в контакт-центр приходят новые абоненты и сотрудники — их нужно быстро вывести на единый стандарт разговора.", { x: M, y: 6.25, w: W - 2 * M, h: 0.35, fontSize: 13, italic: true, color: NAVY2 });
src(s, "Источники: «Коммерсантъ» (kommersant.ru/doc/8735936, /doc/7940459), CNews, hh.ru/employer/373146. Данные SkyNet: 1 000 звонков в поддержку в день; до 100 звонков у менеджера продаж по 2–3 минуты.");

// ================= 3. Цепочка =================
s = addContent("Масштаб", `От выручки к разговорам: 1 000 × ${nf(b("k"), 2)} = ${nf(b("c_tot"))} в день`, "Продажи считаем от реальной нагрузки менеджеров; каждое звено — отдельная ячейка, её заменяет факт SkyNet в пилоте");
const chain = [
  ["3,35 млрд", "₽ выручки за 2025", "факт, СПАРК"],
  [`${nf(b("subs") / 1000)} тыс.`, "частных абонентов", "85% выручки B2C ÷ ARPU 700 ₽ × 12"],
  [`${nf(b("adds_mgr") / 1000, 1)} тыс.`, "подключений у менеджеров", "в год: 75% из 59,7 тыс. всех подключений"],
  [`${nf(b("sales_calls_yr") / 1000)} тыс.`, "разговоров продаж в год", "5% разговоров заканчиваются подключением"],
  [`${nf(b("c_tot"))}`, "разговоров в день", "поддержка + продажи + удержание"],
  [`${nf(b("m_yr") / 1e6, 2)} млн`, "минут в год", "поддержка 5, продажи 2,5, удержание 7 мин"],
];
const cw = 1.78, gap = 0.27;
chain.forEach((a, i) => { const x = M + i * (cw + gap);
  box(s, x, 1.8, cw, 2.05, i === 4 ? NAVY : (i === 0 ? LIGHT : PALE_B));
  const c = i === 4 ? WHITE : NAVY;
  txt(s, a[0], { x: x + 0.12, y: 1.92, w: cw - 0.24, h: 0.6, fontSize: 20, bold: true, fontFace: "Arial", color: i === 4 ? GREEN : c, align: "center", valign: "middle" });
  txt(s, a[1], { x: x + 0.12, y: 2.55, w: cw - 0.24, h: 0.5, fontSize: 13, bold: true, color: c, align: "center" });
  txt(s, a[2], { x: x + 0.12, y: 3.05, w: cw - 0.24, h: 0.7, fontSize: 10.5, color: i === 4 ? "C9D2E8" : GREY, align: "center" });
  if (i < chain.length - 1) arrowR(s, x + cw + 0.03, 2.82, gap - 0.06, GREY); });
txt(s, "Из чего состоят разговоры дня", { x: M, y: 4.2, w: 6, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial" });
s.addChart(pres.charts.BAR, [
  { name: "Поддержка", labels: ["Разговоры"], values: [b("c_sup")] },
  { name: "Продажи", labels: ["Разговоры"], values: [Math.round(b("c_sales"))] },
  { name: "Удержание", labels: ["Разговоры"], values: [Math.round(b("c_ret"))] },
], { x: M, y: 4.5, w: 8.2, h: 1.65, barDir: "bar", barGrouping: "stacked", chartColors: [NAVY, GREEN, AMBER],
  showValue: true, dataLabelPosition: "ctr", dataLabelFormatCode: "0", dataLabelColor: WHITE, dataLabelFontSize: 13, dataLabelFontBold: true, dataLabelFontFace: "+mn-lt",
  showLegend: true, legendPos: "b", legendFontSize: 11, legendFontFace: "+mn-lt", catAxisHidden: true, valAxisHidden: true,
  valGridLine: { style: "none" }, catGridLine: { style: "none" }, barGapWidthPct: 20 });
box(s, 9.1, 4.3, 3.63, 1.95, PALE_G);
txt(s, [{ text: `Коэффициент ${nf(b("k"), 2)}`, options: { bold: true, fontSize: 20, fontFace: "Arial", color: GREEN_D, breakLine: true } },
  { text: `к 1 000 звонков поддержки. Продажи — ${nf(b("c_sales_wd"))} разговоров в рабочий день. При изменении любого одного параметра — от ${nf(D.krange[0], 2)} до ${nf(D.krange[1], 2)}.`, options: { fontSize: 12, color: NAVY } }],
  { x: 9.3, y: 4.45, w: 3.25, h: 1.7 });
src(s, "Расчёт: skynet-signal-finmodel.xlsx, листы «Допущения», «Расчёт», «Чувствительность».");
s.addNotes("Тысяча звонков в поддержку — данные SkyNet. Продажи: менеджер делает до 100 звонков в день по 2–3 минуты, поэтому разговоров продаж больше, чем звонков в поддержку.");

// ================= 4. Штат =================
s = addContent("Масштаб", `На линии около ${nf(b("fte_tot") + b("sup_n"))} человек, из них ~${nf(b("fte_sales"))} менеджеров продаж`, "Менеджеров продаж считаем по реальной нагрузке: до 100 звонков в день по 2–3 минуты");
s.addChart(pres.charts.BAR, [{ name: "Ставок", labels: ["Поддержка", "Продажи", "Удержание", "Супервайзеры"],
  values: [b("fte_sup"), b("fte_sales"), b("fte_ret"), b("sup_n")].map((x) => Math.round(x)) }],
  { x: M, y: 1.65, w: 5.6, h: 4.3, barDir: "col", chartColors: [NAVY, GREEN, AMBER, BLUE], showValue: true, dataLabelPosition: "outEnd",
    dataLabelFontSize: 16, dataLabelFontBold: true, dataLabelColor: NAVY, dataLabelFontFace: "+mn-lt", catAxisLabelColor: NAVY, catAxisLabelFontSize: 13,
    catAxisLabelFontFace: "+mn-lt", valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: false,
    barGapWidthPct: 45, showTitle: true, title: "Ставок по функциям, базовая оценка", titleFontSize: 13, titleColor: GREY, titleFontFace: "+mn-lt" });
box(s, 6.6, 1.7, 6.13, 2.45, LIGHT);
txt(s, "Менеджер продаж SkyNet: один день", { x: 6.85, y: 1.82, w: 5.6, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial" });
[["до 100", "звонков в день — данные SkyNet; в среднем берём 80"], [`${nf(b("sales_min_shift"))} мин`, "разговоров за смену: 80 × 2,5 мин"], [`~${nf(b("sales_conn_month"))}`, "подключений в месяц"]].forEach((a, i) => {
  stat(s, 6.85 + i * 1.95, 2.2, 1.8, a[0], a[1], i === 2 ? GREEN_D : NAVY, 28); });
box(s, 6.6, 4.35, 6.13, 1.75, NAVY);
txt(s, [{ text: `Сейчас вручную разбирают ~${nf(b("cov") * 100, 0)}% разговоров.`, options: { bold: true, breakLine: true, color: WHITE, fontSize: 15 } },
  { text: `Чтобы слушать все, понадобилось бы ~${nf(b("qa_fte"))} проверяющих и ~${mln(b("qa_cost"), 0)} млн ₽ в год. SkyNet Signal разбирает 100% за ${mln(b("C_run"), 1)} млн ₽ в год.`, options: { color: "C9D2E8", fontSize: 13 } }],
  { x: 6.85, y: 4.5, w: 5.65, h: 1.5 });
txt(s, `Диапазон — ${nf(D.frange[0])}–${nf(D.frange[1])} менеджеров (${nf(D.frange[0] / 12, 1)}–${nf(D.frange[1] / 12, 1)} команды по 12), если менять по одному параметру: подключений на разговор, звонков в день, отток, ARPU.`, { x: M, y: 6.15, w: W - 2 * M, h: 0.35, fontSize: 12, italic: true, color: GREY });
src(s, "Данные SkyNet: до 100 звонков в день по 2–3 мин; 12 менеджеров на супервайзера (ТЗ). Допущения: 5% разговоров → подключение; поддержка 240, удержание 200 мин разговоров за смену; 225 смен в год. Ручная проверка: 150 минутных звонков в день на проверяющего (Т-Банк).");

// ================= 4b. Одна команда =================
s = addContent("Масштаб", `Команда из 12: ${nf(b("team_calls_month"))} разговоров в месяц, вручную слышат ~${nf(b("team_rev_month"))}`, "Типовая команда из ТЗ: супервайзер и 12 менеджеров продаж; в среднем по 80 разговоров в день");
function grid(x0, y0, cell, filled, colOn, colOff, title, sub) {
  txt(s, title, { x: x0, y: y0 - 0.62, w: 10 * cell, h: 0.34, fontSize: 15, bold: true, fontFace: "Arial" });
  txt(s, sub, { x: x0, y: y0 - 0.3, w: 10 * cell + 0.4, h: 0.28, fontSize: 11, color: GREY });
  for (let i = 0; i < 100; i++) { const r = Math.floor(i / 10), c = i % 10;
    s.addShape(pres.ShapeType.rect, { x: x0 + c * cell, y: y0 + r * cell, w: cell - 0.05, h: cell - 0.05, fill: { color: i < filled ? colOn : colOff }, line: { color: i < filled ? colOn : colOff } }); } }
grid(M, 2.35, 0.36, 1, RED, "E3E7F0", "Сейчас", `1 клетка = ${nf(b("team_calls_month") / 100)} разговоров; вручную — ~${nf(b("team_cov") * 100, 0)}%`);
grid(M + 4.05, 2.35, 0.36, 100, GREEN, "E3E7F0", "С SkyNet Signal", "агент разбирает все, человек решает по красным");
const tm = [[`${nf(b("team_calls_month"))}`, "разговоров команды в месяц", NAVY], [`${nf(b("team_min_month") / 1000)} тыс.`, "минут записи в месяц", NAVY],
  [`~${nf(b("team_conn_month"))}`, "подключений в месяц", NAVY], [`+${nf(b("team_extra_month"))}`, "подключений в месяц с разбором каждого звонка", GREEN_D],
  [`${mln(b("team_E"))} млн ₽`, "эффект одной команды в год, база", GREEN_D]];
tm.forEach((a, i) => { const y = 1.65 + i * 0.98; box(s, 8.45, y, 4.28, 0.88, i > 2 ? PALE_G : LIGHT);
  txt(s, a[0], { x: 8.62, y: y + 0.08, w: 1.9, h: 0.72, fontSize: 22, bold: true, fontFace: "Arial", color: a[2], valign: "middle" });
  txt(s, a[1], { x: 10.5, y: y + 0.08, w: 2.15, h: 0.72, fontSize: 12, color: GREY, valign: "middle" }); });
txt(s, `При 15% времени на прослушивание супервайзер успевает ~${nf(b("team_rev_month"))} разборов в месяц: 2,5 минуты слушает и 5 минут пишет обратную связь. Ошибка конкретного менеджера в конкретном звонке почти всегда остаётся незамеченной.`,
  { x: M, y: 6.05, w: 7.6, h: 0.6, fontSize: 12, italic: true, color: NAVY2 });
src(s, "Данные SkyNet: до 100 звонков в день по 2–3 мин; команда 12 человек (ТЗ). Допущения: 80 разговоров в среднем, 225 смен в год, 15% времени супервайзера на разбор, +4% к подключениям.");

// ================= 5. Эффект =================
pres.addSection({ title: "Экономика" });
s = addContent("Экономика", `Эффект ${mln(b("E_tot"))} млн ₽ в год в базовом сценарии`, "Считаем маржинальную прибыль за первый год и сэкономленное время, без длинного LTV");
const lev = [["E2. Подключения через менеджеров", b("E2"), `+4% = +${nf(b("e2_n"))} подключений, ${nf(b("e2_mgr"))} в месяц на менеджера`], ["E4. Удержание при отключении", b("E4"), `+2 п.п. удержанных = ${nf(b("e4_n"))} абонентов`],
  ["E3. Полная цена до согласия", b("E3"), `${nf(b("e3_n"))} абонентов не уходят после акции`], ["E1. Время супервайзеров", b("E1"), `${nf(b("e1_h"))} часов; в деньгах считаем половину`], ["E5. Повторные обращения", b("E5"), `${nf(b("e5_n") / 1000, 1)} тыс. звонков меньше; в деньгах — половина`]];
s.addChart(pres.charts.BAR, [{ name: "млн ₽", labels: lev.map((l) => l[0]), values: lev.map((l) => +(l[1] / 1e6).toFixed(1)) }],
  { x: M, y: 1.6, w: 7.3, h: 3.6, barDir: "bar", chartColors: [GREEN], showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0",
    dataLabelFontSize: 14, dataLabelFontBold: true, dataLabelColor: NAVY, dataLabelFontFace: "+mn-lt", catAxisLabelColor: NAVY, catAxisLabelFontSize: 13,
    catAxisLabelFontFace: "+mn-lt", catAxisOrientation: "maxMin", valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: false, barGapWidthPct: 40 });
lev.forEach((l, i) => txt(s, l[0].split(".")[0] + " · " + l[2], { x: M + 0.1, y: 5.25 + i * 0.27, w: 7.2, h: 0.26, fontSize: 11, color: GREY,
  bullet: false }));
const sc = [["Консервативный", b("E_tot") && V.E_tot[0], GREY], ["Базовый", V.E_tot[1], GREEN_D], ["Оптимистичный", V.E_tot[2], BLUE]];
sc.forEach((a, i) => { const y = 1.65 + i * 1.45; box(s, 8.3, y, 4.43, 1.3, i === 1 ? PALE_G : LIGHT);
  txt(s, a[0], { x: 8.5, y: y + 0.12, w: 2.2, h: 0.35, fontSize: 14, bold: true, color: a[2] });
  txt(s, `${mln(a[1])} млн ₽`, { x: 10.3, y: y + 0.1, w: 2.3, h: 0.55, fontSize: 26, bold: true, fontFace: "Arial", color: a[2], align: "right" });
  txt(s, ["все слабые допущения; время не в деньгах", "+4% подключений, +2 п.п. удержания", "+8% подключений, +4 п.п. удержания"][i], { x: 8.5, y: y + 0.72, w: 4.1, h: 0.45, fontSize: 11.5, color: GREY }); });
txt(s, `Базовый эффект — ${nf(b("e_share_profit") * 100, 1)}% чистой прибыли SkyNet и ${nf(b("e_share_rev") * 100, 2)}% выручки. Дополнительная и сохранённая выручка — ${mln(b("rev_tot"))} млн ₽.`,
  { x: 8.3, y: 6.0, w: 4.43, h: 0.6, fontSize: 11, italic: true, color: NAVY2 });
src(s, `Маржа с выручки (E2–E4) — ${mln(b("E_cash"))} млн ₽. Маржинальность 55%; выручка нового абонента за год 7 800 ₽ (3 мес по 325 ₽ + 9 мес по 750 ₽). Ориентиры: McKinsey — конверсия сервис→продажа до +50%; CEB — коучинг сокращает отставание от плана до 19%.`);
s.addNotes("Главный рычаг — подключения через менеджеров: +4%, то есть 3 подключения в месяц на менеджера из примерно 75. Это осторожнее отраслевых кейсов.");

// ================= 6. Окупаемость =================
s = addContent("Экономика", "Окупаемость на 4-м месяце с учётом пилота и разгона", "Месяц 1 — пилот без эффекта, месяцы 2–4 — разгон 33% / 67% / 100%");
const months = Array.from({ length: 18 }, (_, i) => String(i + 1));
s.addChart(pres.charts.LINE, [
  { name: "Оптимистичный", labels: months, values: D.pay.opt.slice(0, 18).map((x) => +x.toFixed(2)) },
  { name: "Базовый", labels: months, values: D.pay.base.slice(0, 18).map((x) => +x.toFixed(2)) },
  { name: "Консервативный", labels: months, values: D.pay.cons.slice(0, 18).map((x) => +x.toFixed(2)) },
], { x: M, y: 1.6, w: 7.4, h: 4.75, chartColors: [BLUE, GREEN, GREY], lineSize: 3, lineDataSymbol: "none",
  showLegend: true, legendPos: "b", legendFontSize: 11, legendFontFace: "+mn-lt", catAxisLabelFontSize: 11, valAxisLabelFontSize: 11,
  catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", catAxisLabelColor: GREY, valAxisLabelColor: GREY,
  valGridLine: { color: "E3E7F0", size: 0.5 }, catGridLine: { style: "none" }, valAxisLabelFormatCode: "0",
  showTitle: true, title: "Накопленный денежный поток, млн ₽, по месяцам", titleFontSize: 13, titleColor: GREY, titleFontFace: "+mn-lt",
  showCatAxisTitle: false });
box(s, 8.3, 1.65, 4.43, 2.0, LIGHT);
txt(s, "Затраты", { x: 8.5, y: 1.75, w: 4, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial" });
txt(s, [{ text: `${mln(b("C_run"))} млн ₽ в год`, options: { bold: true, fontSize: 22, fontFace: "Arial", breakLine: true } },
  { text: `сервер с GPU ${mln(b("C_infra"), 2)} + сопровождение ${mln(b("C_ops"), 2)} (0,5 ставки инженера)`, options: { fontSize: 12, color: GREY, breakLine: true } },
  { text: `+ ${mln(b("C_impl"))} млн ₽ разово: телефония, CRM, калибровка`, options: { fontSize: 12, color: GREY } }], { x: 8.5, y: 2.15, w: 4.05, h: 1.45 });
box(s, 8.3, 3.85, 4.43, 2.5, NAVY);
txt(s, "Точка безубыточности", { x: 8.5, y: 3.95, w: 4, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial", color: WHITE });
txt(s, [{ text: `+${nf(b("be_conn"))} подключение в месяц`, options: { bold: true, fontSize: 22, fontFace: "Arial", color: GREEN, breakLine: true } },
  { text: `на весь отдел продаж — это ${nf(b("be_conn_mgr"), 0)} на менеджера в месяц из ~${nf(b("sales_conn_month"))}, или +${nf(b("be_uplift") * 100, 1)}% к подключениям через менеджеров.`, options: { fontSize: 13, color: "C9D2E8", breakLine: true } },
  { text: "В консервативном сценарии эффект только покрывает текущие затраты — пилот первым делом меряет, в каком сценарии SkyNet.", options: { fontSize: 11.5, color: "A9B3CC" } }],
  { x: 8.5, y: 4.35, w: 4.05, h: 1.95 });
src(s, `Лист «Окупаемость» в skynet-signal-finmodel.xlsx. Базовый сценарий: ROI первого года ${nf(D.summary["ROI первого года"][1], 1)}x с учётом пилота и разгона.`);

// ================= 7. Чувствительность =================
s = addContent("Экономика", "Главный рычаг — подключения через менеджеров: их меряем первыми", "Как меняется годовой эффект, если один параметр уходит в крайнее значение, а остальные остаются базовыми, млн ₽");
const short = { P23: "Прирост подключений", P03: "Отток абонентов", P30: "Прирост удержания", P25: "Маржинальность", P05: "Доля продаж через менеджера",
  P38: "Время в деньгах", P26: "Продажи без полной цены", P02: "ARPU абонента" };
const sens = D.sens.filter((x) => short[x.id]).sort((a, c) => c.range - a.range);
s.addChart(pres.charts.BAR, [
  { name: "Хуже базы", labels: sens.map((x) => short[x.id]), values: sens.map((x) => +(x.lo - x.base).toFixed(1)) },
  { name: "Лучше базы", labels: sens.map((x) => short[x.id]), values: sens.map((x) => +(x.hi - x.base).toFixed(1)) },
], { x: M, y: 1.6, w: 8.2, h: 5.0, barDir: "bar", barGrouping: "stacked", chartColors: [RED, GREEN], showValue: true, dataLabelPosition: "inEnd",
  dataLabelFontSize: 11, dataLabelColor: WHITE, dataLabelFontBold: true, dataLabelFontFace: "+mn-lt", dataLabelFormatCode: "+0.0;−0.0",
  catAxisLabelFontSize: 12, catAxisLabelColor: NAVY, catAxisLabelFontFace: "+mn-lt", catAxisOrientation: "maxMin", catAxisLabelPos: "low",
  valAxisLabelFontSize: 10, valAxisLabelColor: GREY, valAxisLabelFontFace: "+mn-lt", valGridLine: { color: "E3E7F0", size: 0.5 }, catGridLine: { style: "none" },
  showLegend: true, legendPos: "b", legendFontSize: 11, legendFontFace: "+mn-lt", barGapWidthPct: 35 });
box(s, 9.15, 1.7, 3.58, 4.85, LIGHT);
txt(s, [{ text: `База: ${mln(b("E_tot"))} млн ₽`, options: { bold: true, fontSize: 18, fontFace: "Arial", breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: `Прирост подключений +1,5–8% даёт ${nf(sens[0].lo, 1)}–${nf(sens[0].hi, 1)} млн ₽.`, options: { fontSize: 13, breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: "Остальные параметры двигают итог не больше чем на ±3 млн ₽ каждый.", options: { fontSize: 13, breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: "В пилоте: команда с разборами против контрольной команды, A/B на одинаковых сменах.", options: { fontSize: 13, color: GREEN_D, bold: true } }],
  { x: 9.35, y: 1.9, w: 3.2, h: 4.5 });
src(s, "Лист «Чувствительность»: каждая строка — отдельный пересчёт всей модели.");

// ================= 8. Рынок =================
pres.addSection({ title: "Рынок" });
s = addContent("Рынок", "Тот же объём у вендоров РФ стоит 5–30 млн ₽ в год, у нас — 2,6", `${nf(b("m_month") / 1000)} тыс. минут разговоров в месяц; цена анализа за год, млн ₽`);
const vend = D.vend.slice().sort((a, c) => a.lo - c.lo);
const vx0 = 3.2, vx1 = 11.6, vmax = 32, rowH = 0.6, vy0 = 1.85;
const sx = (v) => vx0 + (v / vmax) * (vx1 - vx0);
[0, 10, 20, 30].forEach((t) => { s.addShape(pres.ShapeType.line, { x: sx(t), y: vy0 - 0.15, w: 0, h: rowH * vend.length + 0.1, line: { color: "E3E7F0", width: 0.75 } });
  txt(s, String(t), { x: sx(t) - 0.3, y: vy0 + rowH * vend.length, w: 0.6, h: 0.25, fontSize: 10, color: GREY, align: "center" }); });
vend.forEach((v, i) => { const y = vy0 + i * rowH; const ours = v.name.startsWith("SkyNet");
  txt(s, ours ? "SkyNet Signal" : v.name, { x: M, y: y, w: 2.5, h: 0.42, fontSize: 14, bold: ours, color: ours ? GREEN_D : NAVY, valign: "middle", align: "right" });
  const x1 = sx(v.lo), x2 = sx(Math.max(v.hi, v.lo + 0.15));
  s.addShape(pres.ShapeType.roundRect, { x: x1, y: y + 0.08, w: x2 - x1, h: 0.26, fill: { color: ours ? GREEN : BLUE }, line: { color: ours ? GREEN : BLUE }, rectRadius: 0.13 });
  const lab = v.lo === v.hi ? `${nf(v.lo, 1)} (пилот)` : `${nf(v.lo, 1)}–${nf(v.hi, 1)}`;
  txt(s, lab + (ours ? `  · база ${mln(b("C_run"))}` : ""), { x: x2 + 0.12, y: y, w: 3.2, h: 0.42, fontSize: 12.5, bold: true, color: ours ? GREEN_D : NAVY, valign: "middle" }); });
const diff = [["Чек-лист и тарифы SkyNet", "оценка по 9 шагам скрипта и 12 компетенциям, сверка цены с каталогом акций — а не общий шаблон"],
  ["Каждое замечание с репликой", "решение за руководителем; сотрудник видит фразу, пример и план развития"],
  ["Свой сервер", "записи с персональными данными не уходят в облако, нет оплаты за минуту"]];
diff.forEach((d, i) => { const x = M + i * 4.1; box(s, x, 5.65, 3.9, 1.0, i === 0 ? PALE_G : LIGHT);
  txt(s, [{ text: d[0], options: { bold: true, fontSize: 13, breakLine: true } }, { text: d[1], options: { fontSize: 11, color: GREY } }], { x: x + 0.15, y: 5.72, w: 3.6, h: 0.9 }); });
src(s, `Цены с сайтов Yandex SpeechSense (шкала по объёму, с НДС) и Mango Office на 28.11.2026; Речка, SalesAI, Сбер2В — командный обзор от 27.11.2026. Пилот Сбера — до 10 тыс. записей в месяц, у SkyNet ~${nf(b("c_yr") / 12 / 1000)} тыс. Наш диапазон — оптимистичные и консервативные затраты.`);

// ================= 9. CJM клиента =================
pres.addSection({ title: "CJM" });
s = addContent("CJM", "Путь клиента: где SkyNet теряет деньги и что ловит Signal", "Шесть разговоров жизненного цикла абонента; каждый рычаг финмодели привязан к этапу");
const stages = [
  ["Оставил заявку", "Сравнивает тарифы, ждёт звонка", "Долгий перезвон, нет цели звонка", "S1–S2 приветствие и цель", "E2"],
  ["Разговор с продажами", "Спрашивает цену, роутер, сроки", "Нет ответа на вопрос; цена после акции не названа", "C3 ответ на вопрос, C4 полная цена, K2–K4", "E2 · E3"],
  ["Визит и подключение", "Ждёт мастера, проверяет скорость", "Сорван визит: не подтвердили дату и адрес", "S3 адрес, S8 дата визита, S9 резюме", "E2"],
  ["Конец акции", "Видит счёт 750 ₽ вместо 325 ₽", "Сюрприз в счёте → уход", "C4 + риск «чувствителен к цене» → звонок до конца акции", "E3"],
  ["Проблема со связью", "Нет интернета — звонит в поддержку", "Не решили с первого раза → повторный звонок", "C3, K6 эмпатия, K11 деэскалация", "E5"],
  ["Хочет отключиться", "Звонит расторгнуть договор", "Уговаривают вместо решения причины", "K4 возражения, предложение тарифа", "E4"],
];
const gx = 2.25, gw = (W - M - gx) / 6, rows = [["Что делает", 2.95, 0.55], ["Где теряем", 3.55, 0.75], ["Что ловит Signal", 4.35, 0.85], ["Рычаг", 5.25, 0.35]];
stages.forEach((st, i) => { const x = gx + i * gw;
  s.addShape(pres.ShapeType.chevron, { x: x + 0.02, y: 1.62, w: gw - 0.04, h: 0.5, fill: { color: i % 2 ? NAVY2 : NAVY }, line: { color: WHITE } });
  txt(s, `${i + 1}. ${st[0]}`, { x: x + 0.22, y: 1.62, w: gw - 0.4, h: 0.5, fontSize: 11.5, bold: true, color: WHITE, valign: "middle", align: "center" }); });
txt(s, "Эмоция клиента", { x: M, y: 2.2, w: 1.6, h: 0.6, fontSize: 12, bold: true, color: GREY, valign: "middle" });
const emoNow = [0.1, 0.5, 0.7, -0.9, -0.8, -1.0], emoSig = [0.25, 0.8, 0.9, 0.2, 0.0, -0.3];
const ey = (e) => 2.55 - e * 0.32;
s.addShape(pres.ShapeType.line, { x: gx, y: 2.55, w: W - M - gx, h: 0, line: { color: LINE, width: 0.75, dashType: "dash" } });
for (let i = 0; i < 5; i++) { const xa = gx + (i + 0.5) * gw, xb = gx + (i + 1.5) * gw;
  seg(s, xa, ey(emoNow[i]), xb, ey(emoNow[i + 1]), RED); seg(s, xa, ey(emoSig[i]), xb, ey(emoSig[i + 1]), GREEN, "dash"); }
emoNow.forEach((e, i) => dot(s, gx + (i + 0.5) * gw, ey(e), 0.17, RED));
emoSig.forEach((e, i) => dot(s, gx + (i + 0.5) * gw, ey(e), 0.17, GREEN));
rows.forEach((r, ri) => { txt(s, r[0], { x: M, y: r[1], w: 1.6, h: r[2], fontSize: 12, bold: true, color: GREY, valign: "middle" });
  stages.forEach((st, i) => { const x = gx + i * gw;
    const fill = ri === 1 ? "FDECEC" : ri === 2 ? PALE_G : ri === 3 ? WHITE : LIGHT;
    rect(s, x + 0.03, r[1], gw - 0.06, r[2] - 0.05, fill, ri === 3 ? WHITE : fill);
    txt(s, st[ri + 1], { x: x + 0.1, y: r[1] + 0.03, w: gw - 0.2, h: r[2] - 0.1, fontSize: ri === 3 ? 13 : 10.5, bold: ri === 3, color: ri === 3 ? GREEN_D : NAVY, valign: "middle", align: ri === 3 ? "center" : "left" }); }); });
txt(s, [{ text: "● ", options: { color: RED } }, { text: "сейчас   ", options: { color: GREY } }, { text: "● ", options: { color: GREEN } }, { text: "с разбором каждого звонка (гипотеза пилота)", options: { color: GREY } }],
  { x: gx, y: 5.7, w: 8, h: 0.3, fontSize: 11 });
src(s, "Коды: C — обязательные факты, S — шаги скрипта, K — компетенции чек-листа. Рычаги E2–E5 — из финмодели. Эмоциональная кривая — иллюстрация гипотезы, а не замер.");

// ================= 10. Путь сотрудника =================
s = addContent("CJM", "Путь сотрудника: от ошибки до закрытой зоны за 2 недели", "Как одна и та же ошибка проходит через ручной контроль и через SkyNet Signal");
function lane(y, title, color, steps, fill) {
  txt(s, title, { x: M, y, w: 1.8, h: 1.3, fontSize: 15, bold: true, color, valign: "middle", fontFace: "Arial" });
  const x0 = 2.45, sw = (W - M - x0) / steps.length;
  steps.forEach((t, i) => { const x = x0 + i * sw;
    const bw = sw - 0.22;
    s.addShape(pres.ShapeType.roundRect, { x, y, w: bw, h: 1.3, fill: { color: fill[i % fill.length] }, line: { color: fill[i % fill.length] }, rectRadius: 0.08 });
    if (i < steps.length - 1) arrowR(s, x + bw + 0.02, y + 0.65, 0.18, GREY);
    txt(s, [{ text: t[0], options: { bold: true, fontSize: 12, breakLine: true } }, { text: t[1], options: { fontSize: 10.5 } }],
      { x: x + 0.1, y: y + 0.06, w: bw - 0.2, h: 1.18, color: WHITE, valign: "middle", align: "center" }); }); }
lane(1.75, "Сейчас", RED, [["Звонок", "ошибка: цена после акции не названа"], ["Выборка ~1%", "супервайзер, скорее всего, звонок не услышит"], ["Через 1–2 недели", "если услышал: общий комментарий"], ["Общий тренинг", "для всех сразу, раз в квартал"], ["Повтор", "та же ошибка в следующих звонках"]], ["9AA3BC", "8A94B0", "7B85A3", "6B7593", RED]);
lane(3.3, "С Signal", GREEN_D, [["Звонок", "разбор агента за минуту, 100% звонков"], ["Супервайзер", "подтверждает замечание за 2 мин"], ["Кабинет", "реплика, что не так, пример фразы"], ["Тренировка", "микроурок и 3 повтора с ИИ-клиентом; цель недели"], ["Проверка", "агент считает в следующих звонках"], ["Зона закрыта", "≤ 2 недель, видно в кабинете"]], [NAVY, NAVY2, NAVY, NAVY2, NAVY, GREEN_D]);
const cmp = [["1% → 100%", "звонков разобрано"], ["7,5 → 2 мин", "на один разбор"], ["7 дней → 1", "до обратной связи"], ["≤ 20%", "повтор ошибки через 2 недели — цель пилота"]];
cmp.forEach((c, i) => { const x = M + i * 3.07; box(s, x, 4.9, 2.85, 1.45, i === 3 ? PALE_G : LIGHT); stat(s, x + 0.2, 4.9, 2.5, c[0], c[1], i === 3 ? GREEN_D : NAVY, 24); });
src(s, `Высвобожденное время (~${nf(b("e1_h"), 0)} ч в год, ~${nf(b("e1_h") / b("sup_n") / 47, 0)} ч в неделю на супервайзера) уходит на еженедельные 1:1 по 15 минут с каждым из 12 сотрудников — это 3 часа.`);

// ================= 11. Три уровня =================
pres.addSection({ title: "Развитие" });
s = addContent("Развитие", "Три уровня анализа — три роли: что видит каждый", "Диагностика идёт сверху вниз: сначала факты, потом скрипт, потом компетенции");
const lv = [["1. Факты", "C3–C5", "не знает → микроурок, квиз, в тот же день", RED],
  ["2. Скрипт", "S1–S9", "нет привычки → цель недели по одному шагу", AMBER],
  ["3. Компетенции", "K1–K12, 1–7", "не умеет → коучинг 1:1, тренажёр, 2–4 недели", BLUE]];
const roles = ["Сотрудник · кабинет", "Супервайзер · группа ~12", "РОП · отделы"];
const cells = [
  ["Замечание с репликой и примером фразы в тот же день; квиз по тарифам и акциям", "Очередь критичных звонков; подтвердить или снять за 2 мин", "Доля звонков с полной ценой до согласия по отделам; жалобы после акции"],
  ["Цель недели по одному шагу, памятка на экране, прогресс по дням", "Матрица «сотрудник × шаг», групповой разбор одного паттерна в неделю", "На каком шаге ломается разговор; A/B скрипта и новый стандарт"],
  ["Радар K1–K12 против медианы команды, план развития, тренажёр с ИИ-клиентом", "План развития и 1:1 по 15 мин раз в неделю; закрытие зон", "Слабейшая компетенция отдела; скорость закрытия зон по супервайзерам"]];
const lx = M, lw = 2.65, cx0 = lx + lw + 0.1, cwid = (W - M - cx0) / 3;
roles.forEach((r, j) => { const x = cx0 + j * cwid; rect(s, x + 0.04, 1.62, cwid - 0.08, 0.5, NAVY);
  txt(s, r, { x: x + 0.1, y: 1.62, w: cwid - 0.2, h: 0.5, fontSize: 13.5, bold: true, color: WHITE, align: "center", valign: "middle" }); });
lv.forEach((l, i) => { const y = 2.2 + i * 1.42;
  rect(s, lx, y, lw, 1.34, l[3]);
  txt(s, [{ text: l[0], options: { bold: true, fontSize: 16, fontFace: "Arial", breakLine: true } }, { text: l[1], options: { fontSize: 12, bold: true, breakLine: true } }, { text: l[2], options: { fontSize: 10.5 } }],
    { x: lx + 0.15, y: y + 0.08, w: lw - 0.3, h: 1.2, color: WHITE, valign: "middle" });
  cells[i].forEach((c, j) => { const x = cx0 + j * cwid; rect(s, x + 0.04, y, cwid - 0.08, 1.34, i % 2 ? WHITE : LIGHT, LINE);
    txt(s, c, { x: x + 0.18, y: y + 0.1, w: cwid - 0.36, h: 1.14, fontSize: 12, valign: "middle" }); }); });
src(s, "Пороги слабой зоны (старт, калибруются в пилоте): факт — 1 критичное нарушение; шаг скрипта — пропущен в ≥ 30% звонков; компетенция — ≤ 3,5 балла или на 1,5 ниже медианы команды (≥ 8 звонков).");

// ================= 12. Кабинет (макет) =================
s = addContent("Развитие", "Кабинет сотрудника: где я, что делаю сегодня, как растёт навык", "Макет интерфейса · данные условные");
box(s, M, 1.6, 3.6, 4.95, LIGHT);
txt(s, "Моя неделя", { x: M + 0.2, y: 1.7, w: 3, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial" });
[["Скрипт выполнен", "78%", "+6 п.п.", GREEN_D], ["Полная цена до согласия", "96%", "+4 п.п.", GREEN_D], ["Слабая зона: K4 Возражения", "3,8", "+0,4", AMBER]].forEach((k, i) => {
  const y = 2.15 + i * 1.12; box(s, M + 0.2, y, 3.2, 0.98, WHITE, LINE);
  txt(s, k[0], { x: M + 0.35, y: y + 0.08, w: 2.9, h: 0.3, fontSize: 11.5, color: GREY });
  txt(s, k[1], { x: M + 0.35, y: y + 0.38, w: 1.6, h: 0.5, fontSize: 24, bold: true, fontFace: "Arial", color: k[3] });
  txt(s, "▲ " + k[2] + " к прошлой неделе", { x: M + 1.65, y: y + 0.5, w: 1.7, h: 0.35, fontSize: 10.5, color: GREEN_D }); });
box(s, M + 0.2, 5.55, 3.2, 0.85, NAVY);
txt(s, [{ text: "Цель недели", options: { fontSize: 10.5, color: "A9B3CC", breakLine: true } }, { text: "На «дорого» — сначала вопрос «с чем сравниваете?»", options: { fontSize: 12, bold: true, color: WHITE } }], { x: M + 0.35, y: 5.6, w: 2.95, h: 0.78 });
const kl = ["K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "K9", "K10", "K11", "K12"];
s.addChart(pres.charts.RADAR, [
  { name: "Я", labels: kl, values: [5.5, 4.2, 5.0, 3.8, 4.8, 5.6, 4.4, 4.0, 4.6, 6.0, 5.0, 4.5] },
  { name: "Медиана команды", labels: kl, values: [5.2, 4.8, 4.9, 4.6, 4.9, 5.0, 4.7, 4.3, 4.5, 5.6, 4.8, 4.6] },
], { x: 4.35, y: 1.6, w: 4.4, h: 4.95, radarStyle: "standard", chartColors: [GREEN, "9AA3BC"], lineSize: 2.5, showLegend: true, legendPos: "b",
  legendFontSize: 11, legendFontFace: "+mn-lt", catAxisLabelFontSize: 11, catAxisLabelColor: NAVY, catAxisLabelFontFace: "+mn-lt", valAxisMinVal: 1, valAxisMaxVal: 7, valAxisLabelFontSize: 9,
  valAxisLabelColor: GREY, showTitle: true, title: "Профиль компетенций, 1–7", titleFontSize: 13, titleColor: GREY, titleFontFace: "+mn-lt" });
box(s, 8.95, 1.6, 3.78, 2.6, LIGHT);
txt(s, "План развития: K4 Возражения", { x: 9.15, y: 1.7, w: 3.5, h: 0.35, fontSize: 14, bold: true, fontFace: "Arial" });
[["Разбор 1:1", "готово", GREEN], ["Микроурок СВАТ", "готово", GREEN], ["Тренажёр с ИИ-клиентом", "2 из 3", AMBER], ["Цель недели в звонках", "идёт: 5 из 8", AMBER], ["Проверка через 14 дней", "впереди", "C3C9D9"]].forEach((p, i) => {
  const y = 2.15 + i * 0.4; dot(s, 9.3, y + 0.15, 0.2, p[2]);
  txt(s, p[0], { x: 9.5, y, w: 2.1, h: 0.32, fontSize: 11.5, valign: "middle" }); txt(s, p[1], { x: 11.5, y, w: 1.15, h: 0.32, fontSize: 10.5, color: GREY, align: "right", valign: "middle" }); });
box(s, 8.95, 4.35, 3.78, 2.2, WHITE, LINE);
txt(s, "Последний разбор · звонок 14:32", { x: 9.15, y: 4.45, w: 3.4, h: 0.3, fontSize: 12, bold: true });
txt(s, [{ text: "Клиент: «Дороговато у вас»", options: { italic: true, breakLine: true, color: NAVY } },
  { text: "Вы: «Это лучшая цена в городе»", options: { italic: true, breakLine: true, color: RED } },
  { text: "Лучше: «Понимаю. С чем сравниваете? В тариф уже входят Иви и ТВ — отдельно платить не нужно»", options: { breakLine: true, color: GREEN_D } }],
  { x: 9.15, y: 4.8, w: 3.45, h: 1.3, fontSize: 11 });
txt(s, "▶ переслушать 0:42   ·   не согласен", { x: 9.15, y: 6.15, w: 3.4, h: 0.3, fontSize: 10.5, color: BLUE });
src(s, "Сотрудник видит только свои данные и анонимную медиану команды. Рейтинга «худших» нет. Замечание без реплики не показывается.");

// ================= 13. Дашборды (макет) =================
s = addContent("Развитие", "Дашборды: от красного звонка к слабой зоне отдела", "Макет · данные условные");
txt(s, "Супервайзер: группа по трём уровням", { x: M, y: 1.6, w: 6.5, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial" });
const hm = [["Анна К.", 98, 82, 5.1, "—"], ["Игорь П.", 91, 64, 4.2, "S4 потребности"], ["Мария Л.", 100, 88, 5.4, "—"], ["Олег Т.", 84, 71, 3.6, "C4 цена"], ["Дина С.", 97, 58, 4.4, "S9 резюме"], ["Павел Р.", 95, 76, 3.4, "K4 возражения"], ["Ника В.", 99, 85, 4.9, "—"]];
const hx = [M, M + 1.55, M + 2.75, M + 3.95, M + 5.15], hw = [1.5, 1.15, 1.15, 1.15, 1.55];
["Сотрудник", "Факты, %", "Скрипт, %", "Компет., 1–7", "Зона в работе"].forEach((h, j) => { rect(s, hx[j], 2.0, hw[j] - 0.04, 0.42, NAVY);
  txt(s, h, { x: hx[j] + 0.05, y: 2.0, w: hw[j] - 0.14, h: 0.42, fontSize: 11, bold: true, color: WHITE, align: "center", valign: "middle" }); });
const col3 = (v, lo, hi) => v >= hi ? "D8EEC0" : v >= lo ? "FCE8B8" : "F9CFCF";
hm.forEach((r, i) => { const y = 2.46 + i * 0.47;
  r.forEach((v, j) => { let fill = i % 2 ? WHITE : LIGHT;
    if (j === 1) fill = col3(v, 95, 98); if (j === 2) fill = col3(v, 70, 80); if (j === 3) fill = col3(v, 3.6, 4.6);
    rect(s, hx[j], y, hw[j] - 0.04, 0.43, fill, WHITE);
    txt(s, j === 3 ? nf(v, 1) : String(v), { x: hx[j] + 0.05, y, w: hw[j] - 0.14, h: 0.43, fontSize: 11.5, align: j === 0 || j === 4 ? "left" : "center", valign: "middle", bold: j === 4 && v !== "—" }); }); });
txt(s, "РОП: отделы по трём уровням, % выполнения", { x: 7.35, y: 1.6, w: 5.4, h: 0.35, fontSize: 15, bold: true, fontFace: "Arial" });
s.addChart(pres.charts.BAR, [
  { name: "Факты", labels: ["Продажи", "Поддержка", "Удержание"], values: [93, 97, 90] },
  { name: "Скрипт", labels: ["Продажи", "Поддержка", "Удержание"], values: [71, 80, 64] },
  { name: "Компетенции", labels: ["Продажи", "Поддержка", "Удержание"], values: [66, 72, 58] },
], { x: 7.3, y: 1.95, w: 5.45, h: 2.85, barDir: "col", barGrouping: "clustered", chartColors: [RED, AMBER, BLUE], showValue: true, dataLabelPosition: "outEnd",
  dataLabelFontSize: 10, dataLabelColor: NAVY, dataLabelFontFace: "+mn-lt", catAxisLabelFontSize: 12, catAxisLabelColor: NAVY, catAxisLabelFontFace: "+mn-lt", valAxisHidden: true, valAxisMaxVal: 110,
  valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: true, legendPos: "b", legendFontSize: 10.5, legendFontFace: "+mn-lt", barGapWidthPct: 60 });
[["18%", "повтор ошибки через 2 недели"], ["23", "зоны закрыто за месяц"], ["86%", "выводов агента принято"]].forEach((k, i) => {
  const x = 7.35 + i * 1.82; box(s, x, 4.95, 1.72, 1.4, i === 0 ? PALE_G : LIGHT); stat(s, x + 0.15, 4.95, 1.5, k[0], k[1], i === 0 ? GREEN_D : NAVY, 24); });
txt(s, "Цвет — пороги слабой зоны: зелёный в норме, жёлтый на границе, красный — в план развития.", { x: M, y: 5.85, w: 6.5, h: 0.5, fontSize: 11, italic: true, color: GREY });
src(s, "Компетенции для РОПа переведены в % от максимума 7 баллов. В пилоте поля заполняет разбор реальных звонков SkyNet.");

// ================= 14. Киркпатрик =================
s = addContent("Развитие", "Как поймём, что развитие работает: четыре уровня Киркпатрика", "Главная метрика — поведение: исправил ли сотрудник ошибку в следующих звонках");
const kp = [["Результат", "конверсия лидов, удержание, отток после акции; группа пилота против контрольной", "+4% подключений", NAVY, 7.3],
  ["Поведение", "выполнение шага или критерия в звонках после разбора; повтор той же ошибки", "повтор ≤ 20%, зона закрыта ≤ 2 нед", GREEN_D, 8.3],
  ["Знание", "квиз по тарифам и условиям акций", "≥ 90% правильных", BLUE, 9.3],
  ["Реакция", "полезен ли разбор; доля оспоренных замечаний", "≥ 80% полезных, < 10% оспорено", "8A94B0", 10.2]];
kp.forEach((k, i) => { const w = k[4], x = M + (10.2 - w) / 2, y = 1.7 + i * 1.12;
  s.addShape(pres.ShapeType.rect, { x, y, w, h: 1.0, fill: { color: k[3] }, line: { color: WHITE, width: 2 } });
  txt(s, k[0], { x: x + 0.2, y, w: 1.9, h: 1.0, fontSize: 16, bold: true, fontFace: "Arial", color: WHITE, valign: "middle" });
  txt(s, k[1], { x: x + 1.95, y, w: w - 4.3, h: 1.0, fontSize: 11.5, color: WHITE, valign: "middle" });
  txt(s, k[2], { x: x + w - 2.25, y, w: 2.1, h: 1.0, fontSize: 12.5, bold: true, color: WHITE, valign: "middle", align: "right" }); });
box(s, 10.95, 1.7, 1.78, 4.36, PALE_G);
txt(s, [{ text: "Ориентиры бизнес-целей", options: { bold: true, breakLine: true, fontSize: 12.5 } }, { text: " ", options: { breakLine: true, fontSize: 6 } },
  { text: "слабейшая компетенция +0,5 балла за месяц", options: { breakLine: true } }, { text: " ", options: { breakLine: true, fontSize: 6 } },
  { text: "полная цена до согласия ≥ 95%", options: { breakLine: true } }, { text: " ", options: { breakLine: true, fontSize: 6 } },
  { text: "монологи > 30 с — в 2 раза реже", options: {} }], { x: 11.08, y: 1.85, w: 1.55, h: 4.1, fontSize: 11 });
src(s, "Модель Киркпатрика — стандарт оценки обучения. Коучинг вместе с обучением в 4 раза эффективнее одного обучения (CEB, сейчас Gartner).");

// ================= 15. Пилот =================
pres.addSection({ title: "Пилот" });
s = addContent("Пилот", "Пилот за 2 недели превращает допущения в факты SkyNet", "Одна команда из 12 менеджеров и контрольная команда; модель пересчитывается мгновенно");
[["Неделя 1", "Замер базы", "выгрузка телефонии и CRM; калибровка критериев на 30 звонках с супервайзером; конверсия, удержание, время разбора до внедрения"],
 ["Неделя 2", "Разборы и цели", "разбор каждого звонка; 1:1 и цели недели; сравнение с контрольной группой на тех же сменах"]].forEach((w, i) => {
  const y = 1.7 + i * 1.55; box(s, M, y, 5.9, 1.4, i ? PALE_G : LIGHT);
  txt(s, w[0], { x: M + 0.2, y: y + 0.12, w: 1.4, h: 0.4, fontSize: 13, bold: true, color: GREEN_D });
  txt(s, w[1], { x: M + 1.5, y: y + 0.1, w: 4.2, h: 0.4, fontSize: 16, bold: true, fontFace: "Arial" });
  txt(s, w[2], { x: M + 1.5, y: y + 0.52, w: 4.25, h: 0.85, fontSize: 11.5, color: GREY }); });
box(s, M, 4.9, 5.9, 1.6, NAVY);
txt(s, [{ text: "Критерии успеха", options: { bold: true, fontSize: 14, color: GREEN, breakLine: true } },
  { text: `подключений +${nf(b("be_uplift") * 100, 1)}% (1 в месяц на менеджера) — безубыточность`, options: { breakLine: true } },
  { text: "≥ 80% выводов агента принято супервайзером", options: { breakLine: true } },
  { text: "разбор: 7,5 → 2 минуты; повтор ошибки ≤ 20%", options: {} }], { x: M + 0.2, y: 5.0, w: 5.5, h: 1.45, fontSize: 12.5, color: WHITE });
txt(s, [{ text: "Что запросить у SkyNet", options: { bold: true, fontSize: 15, fontFace: "Arial" } }, { text: "   каждая строка заменяет допущение", options: { fontSize: 11, color: GREY } }], { x: 6.85, y: 1.7, w: 5.9, h: 0.35 });
[["Разговоры и длительность по линиям", `коэффициент ${nf(b("k"), 2)}`], ["Число менеджеров продаж и команд", `~${nf(b("fte_sales"))}, ${nf(b("teams_sales"), 0)} команды`], ["Подключения ÷ разговоры менеджеров", "5% на разговор"],
 ["Отток по месяцам и после акции", "1,3% в мес, +15 п.п."], ["Доля удержанных при отключении", "+2 п.п."], ["Часы супервайзера на прослушивание", "15% времени"], ["ARPU и переменные расходы", "700 ₽, маржа 55%"]].forEach((q, i) => {
  const y = 2.15 + i * 0.6; dot(s, 7.05, y + 0.22, 0.34, i % 2 ? NAVY2 : NAVY);
  txt(s, String(i + 1), { x: 6.88, y: y + 0.05, w: 0.34, h: 0.34, fontSize: 11, bold: true, color: WHITE, align: "center", valign: "middle" });
  txt(s, q[0], { x: 7.35, y, w: 3.6, h: 0.45, fontSize: 12.5, valign: "middle" });
  txt(s, q[1], { x: 10.9, y, w: 1.83, h: 0.45, fontSize: 11, color: GREY, align: "right", valign: "middle" }); });
src(s, "Подробно: business-case.md (обоснование), methodology-development.md (развитие сотрудников), skynet-signal-finmodel.xlsx (модель).");

(async () => {
  const out = "/home/claude/deck2/skynet-signal-business-block.pptx";
  await pres.writeFile({ fileName: out });
  await applyTheme(out, THEME);
  console.log("written", out);
})();

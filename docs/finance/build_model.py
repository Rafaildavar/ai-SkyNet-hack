import sys
sys.path.insert(0, "/home/claude/finmodel")
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from params import FACTS, P, SENS, SCEN, VENDORS, YANDEX_TIERS, FRIEND, FRIEND_RESULTS

OUT = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/finmodel/skynet-signal-finmodel.xlsx"
F = "Arial"
BLUE = Font(name=F, color="0000FF"); GREEN = Font(name=F, color="008000")
BOLD = Font(name=F, bold=True); NORM = Font(name=F); TITLE = Font(name=F, bold=True, size=14)
HDR = Font(name=F, bold=True, color="FFFFFF"); HFILL = PatternFill("solid", fgColor="050D33")
SFILL = PatternFill("solid", fgColor="E8F3DC"); YEL = PatternFill("solid", fgColor="FFFF00")
TOT = PatternFill("solid", fgColor="DDE8FF")
thin = Side(style="thin", color="BFBFBF"); BOX = Border(bottom=thin)
FMT = {"rub": '#,##0;(#,##0);"-"', "int": '#,##0;(#,##0);"-"', "num1": '#,##0.0;(#,##0.0);"-"',
       "num2": '#,##0.00;(#,##0.00);"-"', "num0": '#,##0', "pct": '0%;(0%);"-"', "pct1": '0.0%;(0.0%);"-"',
       "pct2": '0.00%;(0.00%);"-"', "pp": '0.0%;(0.0%);"-"', "x": '0.0"x";(0.0"x");"-"', "mln": '#,##0.0;(#,##0.0);"-"'}
KEY = {"P02","P03","P06","P07","P23","P24","P25","P26","P30","P20","P38"}

wb = Workbook()
def style_all(ws):
    for row in ws.iter_rows():
        for c in row:
            if c.font is None or c.font.name != F:
                c.font = Font(name=F, bold=c.font.bold if c.font else False, color=c.font.color if c.font else None, size=c.font.size if c.font else 11)

def header(ws, r, vals):
    for i, v in enumerate(vals, 1):
        c = ws.cell(r, i, v); c.font = HDR; c.fill = HFILL; c.alignment = Alignment(wrap_text=True, vertical="center")

# ---------- Факты ----------
wf = wb.active; wf.title = "Факты"
wf["A1"] = "Публичные факты о SkyNet и рынке"; wf["A1"].font = TITLE
wf["A2"] = "Синие значения — числа из источников. Тестовые данные команды (task04/data/team.json) в расчёте не используются."; wf["A2"].font = NORM
header(wf, 4, ["ID", "Показатель", "Значение", "Ед.", "Источник", "Ссылка", "Дата"])
FROW = {}
for i, (fid, name, val, unit, src, url, date) in enumerate(FACTS):
    r = 5 + i; FROW[fid] = r
    wf.cell(r, 1, fid).font = NORM; wf.cell(r, 2, name).font = NORM
    c = wf.cell(r, 3, val); c.font = BLUE
    c.number_format = FMT["pct2"] if isinstance(val, float) and val < 1 else FMT["rub"]
    for j, v in enumerate([unit, src, url, date], 4):
        wf.cell(r, j, v).font = NORM; wf.cell(r, j).alignment = Alignment(wrap_text=True, vertical="top")
for col, w in zip("ABCDEFG", [6, 48, 16, 14, 52, 50, 11]): wf.column_dimensions[col].width = w
wf.freeze_panes = "A5"

# ---------- Допущения ----------
wa = wb.create_sheet("Допущения")
wa["A1"] = "Допущения модели: три сценария"; wa["A1"].font = TITLE
wa["A2"] = ("Синий шрифт — вводимые значения. Жёлтая заливка — ключевые допущения: заменить данными SkyNet в первую неделю пилота. "
            "Консервативный столбец всегда даёт меньший эффект или большие затраты. Сценарии меняют только параметры эффекта и затрат решения (столбец I = «Да»); "
            "параметры масштаба SkyNet во всех сценариях базовые, их диапазон проверяется на листе «Чувствительность». п.п. показаны в процентах (1,5% = 1,5 п.п.)."); wa["A2"].font = NORM
wa["A2"].alignment = Alignment(wrap_text=True); wa.row_dimensions[2].height = 60
header(wa, 4, ["ID", "Параметр", "Ед.", "Консервативный / низкий", "Базовый", "Оптимистичный / высокий", "Обоснование и источник", "Что запросить у SkyNet", "Меняется в сценариях"])
PROW = {}
for i, (pid, name, unit, lo, base, hi, why, ask, fmt) in enumerate(P):
    r = 5 + i; PROW[pid] = r
    wa.cell(r, 1, pid).font = NORM; wa.cell(r, 2, name).font = NORM; wa.cell(r, 3, unit).font = NORM
    for j, v in enumerate([lo, base, hi], 4):
        c = wa.cell(r, j, v); c.font = BLUE; c.number_format = FMT[fmt]
        if pid in KEY: c.fill = YEL
    for j, v in enumerate([why, ask], 7):
        c = wa.cell(r, j, v); c.font = NORM; c.alignment = Alignment(wrap_text=True, vertical="top")
    wa.cell(r, 2).alignment = Alignment(wrap_text=True, vertical="top")
    c = wa.cell(r, 9, "Да" if pid in SCEN else "Нет"); c.font = BLUE; c.alignment = Alignment(horizontal="center", vertical="top")
for col, w in zip("ABCDEFGHI", [6, 44, 10, 15, 13, 15, 70, 32, 12]): wa.column_dimensions[col].width = w
wa.freeze_panes = "D5"

# ---------- Расчёт ----------
wc = wb.create_sheet("Расчёт")
wc["A1"] = "Расчёт объёма звонков, штата и финансового эффекта"; wc["A1"].font = TITLE
wc["A2"] = "Все ячейки — формулы. Столбцы C–E — сценарии; F и дальше — тест чувствительности: один параметр в крайнем значении, остальные базовые."; wc["A2"].font = NORM
pname = {p[0]: p[1] for p in P}
cases = [("Консервативный", 1, "", ""), ("Базовый", 2, "", ""), ("Оптимистичный", 3, "", "")]
for pid in SENS:
    cases.append((f"{pid} ↓", 2, pid, "L")); cases.append((f"{pid} ↑", 2, pid, "H"))
CC = {}  # case index -> column letter
wc.cell(3, 1, "Код").font = BOLD; wc.cell(3, 2, "Показатель / кейс").font = BOLD
wc.cell(4, 2, "Индекс сценария").font = NORM; wc.cell(5, 2, "Тест: параметр").font = NORM; wc.cell(6, 2, "Тест: значение (L — консерв., H — оптим.)").font = NORM
for k, (nm, idx, tp, tv) in enumerate(cases):
    col = 3 + k; CC[k] = L(col)
    c = wc.cell(3, col, nm); c.font = HDR; c.fill = HFILL; c.alignment = Alignment(wrap_text=True, horizontal="center")
    wc.cell(4, col, idx).font = BLUE; wc.cell(5, col, tp).font = BLUE; wc.cell(6, col, tv).font = BLUE
row = 8
wc.cell(row, 2, "Параметры кейса (из листа «Допущения»)").font = BOLD; wc.cell(row, 2).fill = SFILL
row += 1
ROW = {}
for (pid, name, unit, lo, base, hi, why, ask, fmt) in P:
    rd = PROW[pid]; ROW[pid] = row
    wc.cell(row, 1, pid).font = NORM; wc.cell(row, 2, f"{name}, {unit}").font = NORM
    for k in range(len(cases)):
        X = CC[k]
        f = (f'=IF({X}$5=$A{row},IF({X}$6="L",Допущения!$D${rd},Допущения!$F${rd}),'
             f'IF(Допущения!$I${rd}="Да",INDEX(Допущения!$D${rd}:$F${rd},1,{X}$4),Допущения!$E${rd}))')
        c = wc.cell(row, 3 + k, f); c.font = GREEN; c.number_format = FMT[fmt]
    row += 1

CALC = [
 ("1. Абонентская база", None),
 ("subs","Частных абонентов (оценка)","={F01}*{P01}/({P02}*12)","int"),
 ("adds","Новых подключений в год","={subs}*({P03}*12+{P04})","int"),
 ("adds_mgr","  из них оформлено менеджерами продаж","={adds}*{P05}","int"),
 ("churn_yr","Уходят за год","={subs}*{P03}*12","int"),
 ("2. Разговоры", None),
 ("sales_calls_yr","Разговоров менеджеров продаж в год","={adds_mgr}/{P06}","int"),
 ("c_sup","Поддержка в день (вводная SkyNet)","={F04}","int"),
 ("c_sales","Продажи в день, в среднем по году","={sales_calls_yr}/{F13}","int"),
 ("c_sales_wd","Продажи в рабочий день","={c_sales}*{F13}/{P15}","int"),
 ("c_ret","Отключение и удержание в день","={churn_yr}*{P08}/{F13}","int"),
 ("c_tot","Всего разговоров в день","={c_sup}+{c_sales}+{c_ret}","int"),
 ("k","Коэффициент к 1 000 звонков поддержки","={c_tot}/{F04}","num2"),
 ("c_yr","Разговоров в год","={c_tot}*{F13}","int"),
 ("3. Минуты разговоров", None),
 ("m_sup","Поддержка, мин/день","={c_sup}*{P09}","int"),
 ("m_sales","Продажи, мин/день","={c_sales}*{P10}","int"),
 ("m_ret","Удержание, мин/день","={c_ret}*{P11}","int"),
 ("m_day","Всего, мин/день","={m_sup}+{m_sales}+{m_ret}","int"),
 ("m_month","Всего, мин/мес","={m_day}*{F13}/12","int"),
 ("m_yr","Всего, мин/год","={m_day}*{F13}","int"),
 ("m_sales_yr","  из них продажи, мин/год","={m_sales}*{F13}","int"),
 ("aht","Средняя длительность разговора, мин","={m_day}/{c_tot}","num1"),
 ("4. Штат (оценка)", None),
 ("fte_sales","Менеджеров продаж, ставок","={sales_calls_yr}/({P07}*{P15})","num1"),
 ("teams_sales","  команд по 12 человек","={fte_sales}/{F17}","num1"),
 ("sales_min_shift","Минут разговоров менеджера за смену","={P07}*{P10}","int"),
 ("sales_conn_month","Подключений на менеджера продаж в месяц","={adds_mgr}/{fte_sales}/12","int"),
 ("fte_sup","Операторов поддержки, ставок","={m_sup}*{F13}/({P12}*{P15})","num1"),
 ("fte_ret","Специалистов удержания, ставок","={m_ret}*{F13}/({P14}*{P15})","num1"),
 ("fte_tot","Всего на линии, ставок","={fte_sup}+{fte_sales}+{fte_ret}","num1"),
 ("sup_n","Супервайзеров, ставок (12 человек на одного)","={fte_tot}/{F17}","num1"),
 ("share_staff","Линия и супервайзеры в штате SkyNet","=({fte_tot}+{sup_n})/{F03}","pct"),
 ("5. Стоимость времени", None),
 ("cost_sup_h","Час супервайзера с взносами, ₽","={P18}*(1+{P19})*12/({P15}*8)","rub"),
 ("cost_op_min","Минута разговора оператора поддержки с взносами, ₽","={P17}*(1+{P19})*12/({P15}*{P12})","num1"),
 ("qa_fte","Справочно: слушать 100% вручную, ставок проверяющих","={m_day}/{F10}*{F13}/{P15}","num1"),
 ("qa_cost","Справочно: стоимость ручной проверки 100%, ₽/год","={qa_fte}*{P17}*(1+{P19})*12","rub"),
 ("6. Эффект за год, ₽", None),
 ("rev_n","Разборов вручную в год сейчас","={P20}*{sup_n}*{P15}*8*60/({aht}+{P21})","int"),
 ("cov","Охват ручным разбором сейчас","={rev_n}/{c_yr}","pct2"),
 ("e1_h","Высвобождено часов супервайзеров","={rev_n}*({aht}+{P21}-{P22})/60","int"),
 ("e1_full","Стоимость высвобожденного времени","={e1_h}*{cost_sup_h}","rub"),
 ("E1","E1. Время супервайзеров (в деньгах)","={e1_full}*{P38}","rub"),
 ("e2_n","Дополнительных подключений","={adds_mgr}*{P23}","int"),
 ("e2_mgr","  на менеджера в месяц","={e2_n}/{fte_sales}/12","num1"),
 ("e2_rev","Дополнительная выручка","={e2_n}*{P24}","rub"),
 ("E2","E2. Подключения через менеджеров (маржа)","={e2_rev}*{P25}","rub"),
 ("e3_n","Не ушли после акции, клиентов","={adds_mgr}*MAX({P26}-{P27},0)*{P28}","int"),
 ("e3_rev","Сохранённая выручка","={e3_n}*{F05}*{P29}","rub"),
 ("E3","E3. Полная цена до согласия (маржа)","={e3_rev}*{P25}","rub"),
 ("e4_n","Удержано дополнительно, клиентов","={churn_yr}*{P08}*{P30}","int"),
 ("e4_rev","Сохранённая выручка","={e4_n}*{P02}*{P31}","rub"),
 ("E4","E4. Удержание при отключении (маржа)","={e4_rev}*{P25}","rub"),
 ("e5_n","Меньше повторных звонков в год","={c_sup}*{F13}*{P32}*{P33}","int"),
 ("e5_full","Стоимость сэкономленного времени операторов","={e5_n}*{P09}*{cost_op_min}","rub"),
 ("E5","E5. Повторные обращения (в деньгах)","={e5_full}*{P38}","rub"),
 ("E_tot","Эффект всего, ₽/год","={E1}+{E2}+{E3}+{E4}+{E5}","rub"),
 ("E_cash","  из них маржа с выручки (E2–E4)","={E2}+{E3}+{E4}","rub"),
 ("rev_tot","Справочно: дополнительная и сохранённая выручка","={e2_rev}+{e3_rev}+{e4_rev}","rub"),
 ("7. Затраты, ₽", None),
 ("C_infra","Инфраструктура в год","={P34}*12","rub"),
 ("C_ops","Сопровождение в год","={P35}*{P36}*(1+{P19})*12","rub"),
 ("C_run","Затраты в год","={C_infra}+{C_ops}","rub"),
 ("C_impl","Внедрение (разово)","={P37}","rub"),
 ("C_y1","Затраты первого года","={C_run}+{C_impl}","rub"),
 ("8. Итог", None),
 ("net_y1","Чистый эффект года при полном эффекте с первого месяца, ₽","={E_tot}-{C_y1}","rub"),
 ("roi_y1","ROI года при полном эффекте с первого месяца","={net_y1}/{C_y1}","x"),
 ("payback","Простая окупаемость: затраты 1 года / месячный эффект, мес","=IF({E_tot}>0,{C_y1}/({E_tot}/12),0)","num1"),
 ("cost_min","Наша стоимость минуты анализа, ₽","={C_run}/{m_yr}","num2"),
 ("be_conn","Безубыточность: доп. подключений в месяц","={C_run}/({P24}*{P25})/12","int"),
 ("be_conn_mgr","  то же на одного менеджера продаж","={be_conn}/{fte_sales}","num1"),
 ("be_uplift","Безубыточность: прирост подключений через менеджеров","={C_run}/({P24}*{P25})/{adds_mgr}","pct1"),
 ("e_share_profit","Эффект к чистой прибыли SkyNet","={E_tot}/{F02}","pct1"),
 ("e_share_rev","Эффект к выручке SkyNet","={E_tot}/{F01}","pct2"),
 ("9. Одна команда: 12 менеджеров и супервайзер", None),
 ("team_calls_month","Разговоров команды в месяц","={F17}*{P07}*{P15}/12","int"),
 ("team_min_month","Минут разговоров команды в месяц","={team_calls_month}*{P10}","int"),
 ("team_rev_month","Ручных разборов в месяц сейчас","={P20}*{P15}*8/12*60/({P10}+{P21})","int"),
 ("team_cov","Охват разбором в команде сейчас","={team_rev_month}/{team_calls_month}","pct2"),
 ("team_share","Доля команды в продажах","={F17}/{fte_sales}","pct"),
 ("team_conn_month","Подключений команды в месяц","={adds_mgr}*{team_share}/12","int"),
 ("team_extra_month","Дополнительных подключений команды в месяц","={e2_n}*{team_share}/12","num1"),
 ("team_E","Эффект одной команды, ₽/год","=({E2}+{E3})*{team_share}+{team_rev_month}*12*({P10}+{P21}-{P22})/60*{cost_sup_h}*{P38}","rub"),
]
row += 1
for item in CALC:
    if item[1] is None:
        wc.cell(row, 2, item[0]).font = BOLD
        for k in range(len(cases) + 2): wc.cell(row, 1 + k).fill = SFILL
        row += 1; continue
    key, label, tmpl, fmt = item
    ROW[key] = row
    wc.cell(row, 1, key).font = NORM; wc.cell(row, 2, label).font = BOLD if key.startswith(("E", "C_run", "net", "roi", "payback")) else NORM
    for k in range(len(cases)):
        X = CC[k]
        m = {pid: f"{X}{ROW[pid]}" for pid in ROW}
        m.update({fid: f"Факты!$C${FROW[fid]}" for fid in FROW})
        c = wc.cell(row, 3 + k, tmpl.format(**m)); c.font = NORM; c.number_format = FMT[fmt]
        if key in ("E_tot", "net_y1", "C_y1"): c.fill = TOT; c.font = BOLD
    row += 1
wc.column_dimensions["A"].width = 14; wc.column_dimensions["B"].width = 52
for k in range(len(cases)): wc.column_dimensions[CC[k]].width = 14
wc.row_dimensions[3].height = 30
wc.freeze_panes = "C7"

# ---------- Сводка ----------
ws = wb.create_sheet("Сводка", 0)
ws["A1"] = "SkyNet Signal: оценка объёма и финансового эффекта для SkyNet"; ws["A1"].font = TITLE
ws["A2"] = ("Факты SkyNet: 1 000 звонков в поддержку в день; менеджер продаж — до 100 звонков в день по 2–3 минуты; команда — 12 менеджеров на супервайзера (ТЗ). "
            "Публичные данные: выручка, прибыль, штат, тарифы. Остальное — допущения с источниками на листе «Допущения». "
            "Тестовые данные команды источником не являются. Модель Никиты — на листе «Модель Никиты» для сравнения.")
ws["A2"].font = NORM; ws["A2"].alignment = Alignment(wrap_text=True, vertical="top"); ws.merge_cells("A2:E2"); ws.row_dimensions[2].height = 64
header(ws, 4, ["Показатель", "Ед.", "Консервативный", "Базовый", "Оптимистичный"])
SUM = [
 ("Масштаб", None),
 ("subs","Частных абонентов","абонентов",1,"int"), ("adds","Новых подключений в год","шт.",1,"int"),
 ("c_tot","Разговоров в день, в среднем","шт.",1,"int"), ("k","Коэффициент к 1 000 звонков поддержки","x",1,"num2"),
 ("c_sales_wd","  из них продажи в рабочий день","шт.",1,"int"),
 ("m_yr","Минут разговоров в год","млн мин",1e6,"num2"),
 ("fte_sales","Менеджеров продаж","ставок",1,"num1"), ("teams_sales","  команд по 12 человек","шт.",1,"num1"),
 ("sales_min_shift","Минут разговоров менеджера за смену","мин",1,"int"), ("sales_conn_month","Подключений на менеджера в месяц","шт.",1,"int"),
 ("fte_tot","Всего на линии","ставок",1,"num1"), ("sup_n","Супервайзеров","ставок",1,"num1"),
 ("cov","Охват ручным разбором сейчас","%",1,"pct2"),
 ("qa_fte","Слушать 100% вручную: нужно проверяющих","ставок",1,"num1"),
 ("qa_cost","Стоимость ручной проверки 100%","млн ₽/год",1e6,"mln"),
 ("Эффект за год", None),
 ("E2","E2. Подключения через менеджеров (маржа)","млн ₽",1e6,"mln"), ("E4","E4. Удержание при отключении (маржа)","млн ₽",1e6,"mln"),
 ("E3","E3. Полная цена до согласия (маржа)","млн ₽",1e6,"mln"), ("E1","E1. Время супервайзеров (в деньгах)","млн ₽",1e6,"mln"),
 ("E5","E5. Повторные обращения (в деньгах)","млн ₽",1e6,"mln"), ("E_tot","Эффект всего","млн ₽",1e6,"mln"),
 ("E_cash","  из них маржа с выручки","млн ₽",1e6,"mln"),
 ("e2_mgr","Доп. подключений на менеджера в месяц","шт.",1,"num1"),
 ("rev_tot","Справочно: дополнительная и сохранённая выручка","млн ₽",1e6,"mln"),
 ("Затраты и окупаемость", None),
 ("C_run","Затраты в год","млн ₽",1e6,"mln"), ("C_y1","Затраты первого года с внедрением","млн ₽",1e6,"mln"),
 ("net12","Чистый эффект первого года с пилотом и разгоном","млн ₽",None,"mln"), ("roi12","ROI первого года","x",None,"x"), ("pb","Окупаемость с пилотом и разгоном (лист «Окупаемость»)","мес",None,"int"),
 ("cost_min","Наша стоимость минуты анализа","₽/мин",1,"num2"),
 ("be_conn","Безубыточность: доп. подключений в месяц","шт.",1,"int"), ("be_conn_mgr","  на одного менеджера продаж","шт./мес",1,"num1"),
 ("be_uplift","Безубыточность: прирост подключений через менеджеров","%",1,"pct1"), ("e_share_profit","Эффект к чистой прибыли SkyNet","%",1,"pct1"),
 ("Одна команда (12 менеджеров + супервайзер)", None),
 ("team_calls_month","Разговоров в месяц","шт.",1,"int"), ("team_min_month","Минут в месяц","мин",1,"int"),
 ("team_rev_month","Ручных разборов в месяц сейчас","шт.",1,"int"), ("team_cov","Охват разбором сейчас","%",1,"pct2"),
 ("team_extra_month","Доп. подключений в месяц","шт.",1,"num1"),
 ("team_E","Эффект команды","млн ₽/год",1e6,"mln"),
]
r = 5; SROW = {}
for it in SUM:
    if it[1] is None:
        ws.cell(r, 1, it[0]).font = BOLD
        for j in range(1, 6): ws.cell(r, j).fill = SFILL
        r += 1; continue
    key, label, unit, div, fmt = it; SROW[key] = r
    ws.cell(r, 1, label).font = BOLD if key in ("E_tot", "net12", "pb") else NORM; ws.cell(r, 2, unit).font = NORM
    for j, X in enumerate([CC[0], CC[1], CC[2]]):
        if key == "pb":
            f = f"=Окупаемость!{'CGK'[j]}4"
        elif key == "net12":
            f = f"=Окупаемость!{'EIM'[j]}18"
        elif key == "roi12":
            f = f"=Окупаемость!{'EIM'[j]}18/SUM(Окупаемость!{'DHL'[j]}7:{'DHL'[j]}18)"
        else:
            f = f"=Расчёт!{X}{ROW[key]}" + (f"/{int(div)}" if div != 1 else "")
        c = ws.cell(r, 3 + j, f); c.font = GREEN; c.number_format = FMT[fmt]
        if key in ("E_tot", "net12"): c.fill = TOT
    r += 1
ws.column_dimensions["A"].width = 50; ws.column_dimensions["B"].width = 11
for col in "CDE": ws.column_dimensions[col].width = 16
ch = BarChart(); ch.type = "bar"; ch.style = 10; ch.title = "Эффект по рычагам, базовый сценарий, млн ₽/год"
ch.y_axis.title = "млн ₽"; ch.legend = None
data = Reference(ws, min_col=4, min_row=SROW["E2"], max_row=SROW["E5"]); cats = Reference(ws, min_col=1, min_row=SROW["E2"], max_row=SROW["E5"])
ch.add_data(data, titles_from_data=False); ch.set_categories(cats)
ch.roundedCorners = False; ch.x_axis.delete = False; ch.y_axis.delete = False; ch.title.overlay = False
ch.height = 8; ch.width = 18
ws.add_chart(ch, "G4")

# ---------- Чувствительность ----------
wsn = wb.create_sheet("Чувствительность")
wsn["A1"] = "Чувствительность эффекта: один параметр в крайнем значении, остальные базовые"; wsn["A1"].font = TITLE
header(wsn, 3, ["ID", "Параметр", "Консерв. значение", "Базовое", "Оптим. значение", "Эффект при консерв., млн ₽", "Эффект базовый, млн ₽", "Эффект при оптим., млн ₽", "Размах, млн ₽", "Менеджеров продаж при консерв.", "Менеджеров продаж при оптим."])
fmtmap = {p[0]: p[8] for p in P}
for i, pid in enumerate(SENS):
    rr = 4 + i; kL = 3 + 2 * i; kH = kL + 1; rd = PROW[pid]
    wsn.cell(rr, 1, pid).font = NORM; wsn.cell(rr, 2, pname[pid]).font = NORM
    for j, col in enumerate("DEF"):
        c = wsn.cell(rr, 3 + j, f"=Допущения!{col}{rd}"); c.font = GREEN; c.number_format = FMT[fmtmap[pid]]
    for j, X in enumerate([CC[kL], CC[1], CC[kH]]):
        c = wsn.cell(rr, 6 + j, f"=Расчёт!{X}{ROW['E_tot']}/1000000"); c.font = GREEN; c.number_format = FMT["mln"]
    c = wsn.cell(rr, 9, f"=ABS(H{rr}-F{rr})"); c.font = NORM; c.number_format = FMT["mln"]
    for j, X in enumerate([CC[kL], CC[kH]]):
        c = wsn.cell(rr, 10 + j, f"=Расчёт!{X}{ROW['fte_sales']}"); c.font = GREEN; c.number_format = FMT["num1"]
wsn.column_dimensions["A"].width = 6; wsn.column_dimensions["B"].width = 48
for col in "CDEFGHIJK": wsn.column_dimensions[col].width = 15
wsn["A2"] = "Каждая строка — отдельный расчёт на листе «Расчёт»: один параметр в крайнем значении, все остальные базовые."; wsn["A2"].font = NORM
wsn.row_dimensions[3].height = 45

# ---------- Конкуренты ----------
wk = wb.create_sheet("Конкуренты")
wk["A1"] = "Сколько стоил бы анализ того же объёма у вендоров речевой аналитики РФ"; wk["A1"].font = TITLE
wk["A3"] = "Минут разговоров в месяц (базовый сценарий)"; wk["A3"].font = NORM
wk["C3"] = f"=Расчёт!{CC[1]}{ROW['m_month']}"; wk["C3"].font = GREEN; wk["C3"].number_format = FMT["int"]
wk["A4"] = "Шкала Yandex SpeechSense, ₽/мин с НДС (до … минут в месяц)"; wk["A4"].font = BOLD
header(wk, 5, ["Порог, мин/мес", "Цена, ₽/мин", "Минут в ступени", "Стоимость, ₽/мес"])
prev = 0
for i, (cap, price) in enumerate(YANDEX_TIERS):
    rr = 6 + i
    wk.cell(rr, 1, cap if cap < 10**11 else "и выше").font = BLUE; wk.cell(rr, 1).number_format = FMT["int"]
    wk.cell(rr, 2, price).font = BLUE; wk.cell(rr, 2).number_format = "0.0000"
    upper = f"A{rr}" if cap < 10**11 else "$C$3"
    lower = "0" if i == 0 else f"A{rr-1}"
    wk.cell(rr, 3, f"=MAX(0,MIN($C$3,{upper})-{lower})").number_format = FMT["int"]
    wk.cell(rr, 4, f"=C{rr}*B{rr}").number_format = FMT["rub"]
ty0, ty1 = 6, 6 + len(YANDEX_TIERS) - 1
rr = ty1 + 2
header(wk, rr, ["Вендор", "Тарификация", "Цена от, ₽/мин", "Цена до, ₽/мин", "Абонплата, ₽/мес", "В год от, млн ₽", "В год до, млн ₽", "Источник"])
rr += 1; VROW = {}
for (name, model, lo, hi, fix, src) in VENDORS:
    VROW[name] = rr
    wk.cell(rr, 1, name).font = NORM; wk.cell(rr, 2, model).font = NORM
    if name.startswith("Yandex"):
        wk.cell(rr, 3, f"=IFERROR(INDEX(B{ty0}:B{ty1},MATCH(TRUE,INDEX(A{ty0}:A{ty1-1}>=C3,0),0)),B{ty1})").number_format = "0.00"
        wk.cell(rr, 4, f"=SUM(D{ty0}:D{ty1})/$C$3").number_format = "0.00"
    else:
        wk.cell(rr, 3, lo).font = BLUE; wk.cell(rr, 4, hi).font = BLUE
        wk.cell(rr, 3).number_format = "0.00"; wk.cell(rr, 4).number_format = "0.00"
    wk.cell(rr, 5, fix).font = BLUE; wk.cell(rr, 5).number_format = FMT["rub"]
    wk.cell(rr, 6, f"=($C$3*C{rr}+E{rr})*12/1000000").number_format = FMT["mln"]
    wk.cell(rr, 7, f"=($C$3*D{rr}+E{rr})*12/1000000").number_format = FMT["mln"]
    wk.cell(rr, 8, src).font = NORM
    rr += 1
VROW["ours"] = rr
wk.cell(rr, 1, "SkyNet Signal (наш)").font = BOLD; wk.cell(rr, 2, "свой сервер + сопровождение, без оплаты за минуту").font = NORM
for col_i, X in ((3, CC[2]), (4, CC[0])):
    c = wk.cell(rr, col_i, f"=Расчёт!{X}{ROW['C_run']}/(Расчёт!{CC[1]}{ROW['m_yr']})"); c.font = GREEN; c.number_format = "0.00"
wk.cell(rr, 5, 0).font = BLUE
c = wk.cell(rr, 6, f"=Расчёт!{CC[2]}{ROW['C_run']}/1000000"); c.font = GREEN; c.number_format = FMT["mln"]
c = wk.cell(rr, 7, f"=Расчёт!{CC[0]}{ROW['C_run']}/1000000"); c.font = GREEN; c.number_format = FMT["mln"]
wk.cell(rr, 8, "Лист «Расчёт», затраты в год: оптимистичный и консервативный сценарии").font = NORM
for j in range(1, 9): wk.cell(rr, j).fill = TOT
wk.cell(rr + 2, 1, "Yandex: «от» — вся месячная выработка по цене её ступени, «до» — прогрессивно по ступеням. Т-Банк публикует тарифы в PDF (бесплатно до 500 мин), Gong/Observe.AI — тарификация за пользователя в $, в РФ не сравнивались.").font = NORM
for col, w in zip("ABCDEFGH", [26, 46, 14, 14, 16, 15, 15, 60]): wk.column_dimensions[col].width = w

# ---------- Окупаемость ----------
wp = wb.create_sheet("Окупаемость", 2)
wp["A1"] = "Окупаемость по месяцам: месяц 1 — пилот без эффекта, месяцы 2–4 — разгон"; wp["A1"].font = TITLE
wp["A2"] = "Доля эффекта по месяцам — вводимая (синяя). Внедрение оплачивается в месяце 1, сопровождение и сервер — каждый месяц."; wp["A2"].font = NORM
wp["A3"] = "Сценарий"; wp["A4"] = "Месяц окупаемости"; wp["A3"].font = BOLD; wp["A4"].font = BOLD
scn = [("Консервативный", CC[0], "B"), ("Базовый", CC[1], "F"), ("Оптимистичный", CC[2], "J")]
header(wp, 6, ["Месяц", "Доля эффекта"] + [f"{n}: {h}" for n, _, _ in scn for h in ("эффект, млн ₽", "затраты, млн ₽", "накоплено, млн ₽")][:0])
hdrs = ["Месяц", "Доля эффекта"]
for n, _, _ in scn: hdrs += [f"{n}: эффект, млн ₽", "затраты, млн ₽", "накоплено, млн ₽", ""]
header(wp, 6, hdrs[:-1])
ramp = [0, 1/3, 2/3] + [1] * 21
for i in range(24):
    r = 7 + i; m = i + 1
    wp.cell(r, 1, m).font = NORM
    c = wp.cell(r, 2, ramp[i]); c.font = BLUE; c.number_format = FMT["pct"]
    for k, (n, X, _) in enumerate(scn):
        c0 = 3 + 4 * k
        e = wp.cell(r, c0, f"=Расчёт!{X}{ROW['E_tot']}/12/1000000*$B{r}")
        cst = wp.cell(r, c0 + 1, f"=Расчёт!{X}{ROW['C_run']}/12/1000000" + (f"+Расчёт!{X}{ROW['C_impl']}/1000000" if m == 1 else ""))
        prev = f"{L(c0+2)}{r-1}" if m > 1 else "0"
        cum = wp.cell(r, c0 + 2, f"={prev}+{L(c0)}{r}-{L(c0+1)}{r}")
        for cc in (e, cst, cum): cc.number_format = '#,##0.00;(#,##0.00);"-"'; cc.font = GREEN if cc is not cum else NORM
for k, (n, X, _) in enumerate(scn):
    c0 = 3 + 4 * k; col = L(c0 + 2)
    wp.cell(3, c0, n).font = BOLD
    c = wp.cell(4, c0, f'=IFERROR(INDEX($A$7:$A$30,MATCH(TRUE,INDEX({col}7:{col}30>=0,0),0)),"> 24")')
    c.font = BOLD; c.fill = TOT; c.number_format = "0"
wp.column_dimensions["A"].width = 22; wp.column_dimensions["B"].width = 13
for j in range(3, 15): wp.column_dimensions[L(j)].width = 14
wp.freeze_panes = "C7"

# ---------- Гипотезы друга ----------
wg = wb.create_sheet("Модель Никиты")
wg["A1"] = "Модель Никиты: допущения рядом с данными SkyNet и базовой моделью"; wg["A1"].font = TITLE
wg["A2"] = ("Файл Никиты SkyNet_Signal_economics.xlsx — гипотезы автора, а не данные компании. Числа ниже — для сравнения, источником для расчёта не служат. "
            "Колонка C — значение в файле Никиты; D — факт SkyNet или базовое значение этой модели.")
wg["A2"].font = NORM; wg["A2"].alignment = Alignment(wrap_text=True, vertical="top"); wg.merge_cells("A2:E2"); wg.row_dimensions[2].height = 45
header(wg, 4, ["Показатель", "", "У Никиты (гипотеза)", "SkyNet / эта модель", "Комментарий"])
fmtF = {"int": FMT["int"], "pct": FMT["pct"], "pct1": FMT["pct1"], "rub": FMT["rub"], "txt": "@"}
fmtD = {"P07": FMT["int"], "team_calls_month": FMT["int"], "P20": FMT["pct"], "cov": FMT["pct2"], "P06": FMT["pct1"], "P23": '+0%;-0%', "P02": FMT["rub"],
        "P25": FMT["pct"], "P03": FMT["pct1"], "P38": FMT["pct"], "P34": FMT["rub"], "P35": '0.0" ставки"', "P37": FMT["rub"]}
pidrow = PROW
for i, (label, fv, ff, ours, com) in enumerate(FRIEND):
    r = 5 + i
    wg.cell(r, 1, label).font = NORM
    c = wg.cell(r, 3, fv); c.font = BLUE; c.number_format = fmtF[ff]
    kind, key = ours.split(":", 1)
    if kind == "fact":
        c = wg.cell(r, 4, f"=Факты!$C${FROW[key]}"); c.font = GREEN; c.number_format = FMT["int"]
    elif kind == "calc":
        c = wg.cell(r, 4, f"=Расчёт!{CC[1]}{ROW[key]}"); c.font = GREEN; c.number_format = fmtD.get(key, FMT["num1"])
    else:
        c = wg.cell(r, 4, key); c.font = NORM
    c = wg.cell(r, 5, com); c.font = NORM; c.alignment = Alignment(wrap_text=True, vertical="top")
    wg.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
    wg.row_dimensions[r].height = 32 if len(com) < 90 else 46
r0 = 5 + len(FRIEND) + 1
wg.cell(r0, 1, "Результат модели Никиты при его допущениях (одна команда)").font = BOLD
for j in range(1, 6): wg.cell(r0, j).fill = SFILL
for i, (label, v) in enumerate(FRIEND_RESULTS):
    r = r0 + 1 + i
    wg.cell(r, 1, label).font = NORM
    c = wg.cell(r, 3, v); c.font = BLUE; c.number_format = FMT["rub"] if v > 100 else '0.0'
r = r0 + 1 + len(FRIEND_RESULTS)
wg.cell(r, 1, "Эффект одной команды в этой модели, ₽/год").font = NORM
c = wg.cell(r, 4, f"=Расчёт!{CC[1]}{ROW['team_E']}"); c.font = GREEN; c.number_format = FMT["rub"]
wg.cell(r + 2, 1, "Что взяли у Никиты: разделение «время» и «деньги» (P38), разгон эффекта по месяцам, отдельный расчёт одной команды.").font = NORM
wg.cell(r + 3, 1, "Где расходимся: поток звонков (8 против до 100 в день по данным SkyNet), доля уникальных лидов, цена сервера и сопровождения.").font = NORM
for col, w in zip("ABCDE", [46, 2, 18, 22, 80]): wg.column_dimensions[col].width = w
wg.freeze_panes = "A5"
wb.save(OUT)
import json; json.dump({"ROW": ROW, "CC": CC, "SROW": SROW, "VROW": VROW, "cases": [c[0] for c in cases]}, open("/home/claude/finmodel/layout.json", "w"), ensure_ascii=False)
print("saved", OUT)

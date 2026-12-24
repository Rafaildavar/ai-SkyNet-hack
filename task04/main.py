"""SkyNet Signal · задача 04. Сервер рабочего места руководителя.

Запуск: python main.py  →  http://localhost:8000
Без LLM работает локальный режим (NLP + ML). Для гибридного режима задайте в окружении или в .env:
LLM_BASE_URL, LLM_API_KEY, LLM_MODEL (любая OpenAI-совместимая модель, в том числе локальная).
"""
import json
import os
import re
import smtplib
import tempfile
from email.message import EmailMessage
from email.utils import formataddr
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent


def load_env(path: Path = ROOT / ".env") -> None:
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()

from signal_review import abtest, audio, auth, data, experiments, graph, llm, meta, service, voice  # noqa: E402  (после загрузки .env)
from signal_review.evaluate import verdicts

import sys  # noqa: E402
sys.path.insert(0, str(ROOT.parent))  # finance_agent лежит в корне репозитория
from finance_agent.agent import run_agent as finance_run  # noqa: E402
from finance_agent.model import ROOT as FIN_ROOT, explain as finance_explain  # noqa: E402
from finance_agent.provider import ChatModel as FinanceModel  # noqa: E402
from finance_agent.tools import FinanceTools, snapshot as finance_snapshot  # noqa: E402

WEB = ROOT / "web"
REVIEWS = ROOT / "reviews"
REVIEWS.mkdir(exist_ok=True)
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
MODES = {"local", "hybrid", "llm"}
MAX_AUDIO = 50 * 1024 * 1024


def transcript_c4(dialogs: list[dict]) -> dict:
    """Один звонок — один вердикт C4 из предварительного локального разбора."""
    transcripts = [d for d in dialogs if d["turns"]]
    calls = []
    for dialog in transcripts:
        verdict = verdicts(dialog["pre"]).get("C4")
        if verdict in {"ok", "partial", "miss"}:
            calls.append({"id": dialog["id"], "title": dialog["title"],
                          "verdict": verdict})
    return {"transcripts": len(transcripts), "assessed": len(calls),
            "passed": sum(c["verdict"] == "ok" for c in calls), "calls": calls}


def finance_team() -> dict:
    return json.loads((ROOT / "data" / "team.json").read_text("utf-8"))


def finance_view() -> dict:
    """Финансовый снимок для вкладки «Экономика»: сценарии, единицы и оценка учебных звонков."""
    report = finance_snapshot(None, finance_team())
    report["agent"] = {"configured": FinanceModel.configured(FIN_ROOT) is not None}
    report["explain"] = finance_explain()  # «как посчитано»: формулы и вводные каждой статьи эффекта
    return report


def finance_ask(question: str) -> dict:
    """FinAgent v2: вопрос руководителя → инструменты расчёта → ответ со ссылками на вводные."""
    tools = FinanceTools(question, None, finance_team())
    return finance_run(tools, FinanceModel.configured(FIN_ROOT))


def problem_turns(analysis: dict, turns: list[dict]) -> dict:
    """Для каждой проблемы сохраняем одну реплику, найденную разбором в этом звонке."""
    valid = {t["id"] for t in turns}
    examples = {}

    def record(key, references):
        turn = next((ref for ref in references if ref in valid), None)
        if turn:
            examples.setdefault(key, turn)

    for step in analysis["script"]["steps"]:
        if step["id"] == "S9" and step["status"] in {"partial", "missing"}:
            record("closing", step["evidence"])
    for finding in analysis["findings"]:
        if finding["criterion"] == "C4" and finding["verdict"] in {"partial", "miss"}:
            record("c4", finding["evidence"])
    client = analysis["client"]
    for objection in client["objections"]:
        if objection["type"] != "anger" and objection["handled"] < 3:
            record("obj", [objection["turn"]])
    for monologue in client["dynamics"]["monologues"]:
        record("mono", [monologue["turn"]])
    for state in client["states"]:
        if state["state"] == "соглашается без энтузиазма":
            record("quiet", [state["turn"]])
    for item in analysis["competencies"]["items"]:
        negative_turns = [turn for indicator in item["neg"] for turn in indicator["turns"]]
        if item["id"] == "K11":
            record("anger", negative_turns)
        elif item["score"] is not None and item["score"] <= 3:
            record(item["id"], negative_turns)
            # Оценка за звонок бывает без отдельной реплики (например, вопрос не задан).
            examples.setdefault(item["id"], None)
    return examples


def real_dialogs(ws: dict) -> list[dict]:
    """Звонки из сервиса оценки в том же виде, что и учебные диалоги: разбор уже сделан, здесь только показ."""
    out = []
    for d in ws["dialogs"]:
        pre, turns = d.pop("analysis"), data.prepare_turns(d["turns"])
        out.append({**d, "turns": turns, "recorded": True, "pre": {
            "topic": pre["topic"], "topicUncertain": pre["topicUncertain"], "findings": pre["findings"], "problemTurns": problem_turns(pre, turns),
            "engagement": pre["client"]["engagement"], "outcome": pre["client"]["outcome"]["label"],
            "comp": pre["competencies"]["avg"], "script": pre["script"]["pct"]}})
    return out


def api_data(user: dict) -> dict:
    cat, tw = data.catalog(), data.topics_week()
    ds, pres = [], {}
    ws = service.workspace(user) if service.configured() else None
    for d in data.dialogs(include_experiments=True):
        pre = meta.analyze(d, "local")  # предварительный локальный разбор для ленты «по исключениям»
        pres[d["id"]] = pre
        experiments.ingest(d, pre)  # разобранный звонок сам попадает в идущие A/B-тесты по своему типу клиента
        ds.append({k: d[k] for k in ("id", "title", "operator", "date", "channel", "turns")} |
                  {"recorded": bool(d.get("audio")),
                   "pre": {"topic": pre["topic"], "topicUncertain": pre["topicUncertain"], "findings": pre["findings"],
                           "problemTurns": problem_turns(pre, d["turns"]),
                           "engagement": pre["client"]["engagement"], "outcome": pre["client"]["outcome"]["label"],
                           "comp": pre["competencies"]["avg"], "script": pre["script"]["pct"]}})
    if ws:  # подключены реальные звонки: учебные диалоги и выборку к ним не подмешиваем
        ds = real_dialogs(ws)
    return {
        "criteria": data.criteria(), "catalog": cat["tariffs"], "equipment": cat["equipment"],
        "promoRules": cat["promoRules"], "sourceNote": cat["source"],
        "topics": tw["topics"], "week": tw["week"],
        "experiments": [abtest.summarize(e) for e in data.load("experiments.json")["experiments"]],
        "abtests": experiments.state(pres),
        "dialogs": ds,
        "llm": {"configured": llm.configured(), "model": llm.model_name() if llm.configured() else None},
        "checklist": data.checklist(), "business": data.load("business.json"), "audio": audio.available(),
        "team": {**(ws["team"] if ws else data.load("team.json")), "transcriptC4": transcript_c4(ds)},
        "voice": voice.thresholds(), "mail": {"configured": mail_configured(), "from": os.environ.get("SMTP_FROM", "")},
    }


EMAIL = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def mail_configured() -> bool:
    return all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"))


def send_mail(to: str, subject: str, body: str, sender_name: str = "") -> None:
    """Письмо менеджеру от имени РОПа через SMTP организации. Настройки — в .env (SMTP_*)."""
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name or os.environ.get("SMTP_FROM_NAME", ""), os.environ["SMTP_FROM"]))
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    port = int(os.environ.get("SMTP_PORT", 465))
    if port == 465:
        with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], port, timeout=30) as s:
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=30) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)


TRAINING_URL = os.environ.get("TRAINING_URL", "http://127.0.0.1:8091")


def training_scope(u: dict) -> dict:
    """Кого руководитель видит в обучении: РОП — всех менеджеров, супервайзер — только своего отдела."""
    accounts = json.loads(auth.ACCOUNTS.read_text("utf-8"))
    return {a["person"]: {"name": a["name"], "dept": a["dept"]} for a in accounts
            if a["role"] == "manager" and a.get("person") and (u["role"] == "rop" or a["dept"] == u["dept"])}


def training_call(path: str, body: dict | None = None):
    from urllib.request import Request, urlopen
    req = Request(TRAINING_URL + path, data=json.dumps(body).encode() if body is not None else None,
                  headers={"Content-Type": "application/json"} if body is not None else {})
    with urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def training_summary(u: dict) -> dict:
    scope = training_scope(u)
    platform = training_call("/api/platform")
    attempts = [training_call(f"/api/attempts/{a['id']}") for a in platform["attempts"] if a["person"] in scope]
    return {"people": scope, "courses": [{k: c.get(k) for k in ("id", "title", "kind")} for c in platform["courses"]], "attempts": attempts,
            "scope": "все отделы" if u["role"] == "rop" else u["dept"]}


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # интерфейс меняется часто: браузер всегда берёт свежие index.html, js и css, фото и шрифты кэшируются
        if not self.path.split("?")[0].endswith((".jpg", ".png", ".woff2")):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def length(self) -> int:
        try:
            return max(0, int(self.headers.get("Content-Length", 0)))
        except ValueError:
            return -1

    def read_json(self) -> dict:
        n = self.length()
        if n < 0:
            raise ValueError("некорректный Content-Length")
        return json.loads(self.rfile.read(n) or b"{}")

    def lead(self) -> dict | None:
        """Супервайзер или РОП. Остальным отвечает 401: звонки и разборы — не публичные данные."""
        u = auth.user(self.headers)
        if u and u["role"] != "manager":
            return u
        self.send_json(401, {"error": "Войдите как супервайзер или РОП"})
        return None

    def mail_allowed(self) -> bool:
        """Письма от имени РОПа: только с этого компьютера или с общим токеном MAIL_TOKEN (заголовок X-Mail-Token)."""
        token = os.environ.get("MAIL_TOKEN")
        if token and self.headers.get("X-Mail-Token") == token:
            return True
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self):
        if self.path.startswith("/api/ab/today"):
            q = parse_qs(urlparse(self.path).query)
            return self.send_json(200, experiments.today(q.get("manager", [""])[0], q.get("day", [None])[0]))
        if self.path == "/api/me":
            u = auth.user(self.headers)
            return self.send_json(200, u) if u else self.send_json(401, {"error": "нужно войти"})
        if self.path == "/api/training":
            u = auth.user(self.headers)
            if not u or u["role"] == "manager":
                return self.send_json(401, {"error": "Обучение команды видят супервайзер и РОП"})
            try:
                return self.send_json(200, training_summary(u))
            except OSError:
                return self.send_json(502, {"error": "Академия не отвечает: запустите python -m training_service"})
        if self.path == "/api/finance":
            u = auth.user(self.headers)
            if not u or u["role"] == "manager":
                return self.send_json(401, {"error": "Экономику пилота видят супервайзер и РОП"})
            try:
                return self.send_json(200, finance_view())
            except (OSError, ValueError, SyntaxError) as e:
                return self.send_json(500, {"error": f"Не удалось собрать финансовый снимок: {e}"})
        if self.path == "/api/data":
            u = self.lead()
            if not u:
                return None
            try:
                return self.send_json(200, api_data(u))
            except service.Down as e:
                return self.send_json(502, {"error": str(e)})
        if self.path == "/api/reviews":
            if not self.lead():
                return None
            out = []
            for p in sorted(REVIEWS.glob("*.json")):
                try:
                    out.append(json.loads(p.read_text("utf-8")))
                except (OSError, ValueError):
                    print(f"Пропущен повреждённый разбор: {p.name}")
            return self.send_json(200, out)
        return super().do_GET()

    def do_POST(self):
        if self.path == "/api/transcribe":
            return self.transcribe() if self.lead() else None
        try:
            body = self.read_json()
            if self.path == "/api/login":
                got = auth.login(body.get("login", ""), body.get("password", ""))
                if not got:
                    return self.send_json(401, {"error": "Неверный логин или пароль"})
                return self.send_json(200, {"token": got[0], "user": got[1]})
            if self.path == "/api/logout":
                auth.logout(self.headers)
                return self.send_json(200, {"ok": True})
            t = re.fullmatch(r"/api/training/attempts/([\w-]{1,64})/review", self.path)
            if t:
                u = auth.user(self.headers)
                if not u or u["role"] == "manager":
                    return self.send_json(401, {"error": "Решение по попытке сохраняет руководитель"})
                scope = training_scope(u)
                try:
                    att = training_call(f"/api/attempts/{t.group(1)}")
                    if att["person"] not in scope:
                        return self.send_json(403, {"error": "Сотрудник не из вашего отдела"})
                    decisions = [{**d, "comment": (d.get("comment") or "").strip()} for d in body.get("decisions", [])]
                    return self.send_json(200, training_call(f"/api/attempts/{t.group(1)}/review", {"decisions": decisions, "reviewer": u["name"]}))
                except OSError as e:
                    code = getattr(e, "code", 502)
                    try:
                        msg = json.loads(e.read()).get("error")
                    except Exception:
                        msg = "Академия не отвечает"
                    return self.send_json(code, {"error": msg})
            m = re.fullmatch(r"/api/ab(?:/(AB-\d{3})/(start|finish))?", self.path)
            if m:
                u = auth.user(self.headers)
                if not u:
                    return self.send_json(401, {"error": "Войдите под своей учётной записью"})
                body = {**body, "role": u["role"], "author": u["name"]}  # должность и подпись — из учётки, не из формы
                try:
                    if not m.group(1):
                        return self.send_json(200, experiments.create(body))
                    return self.send_json(200, (experiments.start if m.group(2) == "start" else experiments.finish)(m.group(1), body))
                except experiments.Forbidden as e:
                    return self.send_json(403, {"error": str(e)})
                except (experiments.Invalid, ValueError) as e:
                    return self.send_json(400, {"error": str(e)})
            if self.path == "/api/finance/ask":
                u = auth.user(self.headers)
                if not u or u["role"] == "manager":
                    return self.send_json(401, {"error": "Финансового агента спрашивают супервайзер и РОП"})
                question = str(body.get("question", "")).strip()
                if not question or len(question) > 1000:
                    return self.send_json(400, {"error": "Введите вопрос до 1000 символов"})
                return self.send_json(200, finance_ask(question))
            if self.path == "/api/analyze":
                u = self.lead()
                if not u:
                    return None
                if service.configured() and service.CALL_ID.fullmatch(str(body.get("dialogId", ""))):
                    if not service.allowed(u, body["dialogId"]):
                        return self.send_json(403, {"error": "Звонок не из вашего отдела"})
                    got = service.analysis(body["dialogId"])
                    turns = service.call(f"/v1/calls/{body['dialogId']}/transcript")["turns"]
                    return self.send_json(200, {**got, "problemTurns": problem_turns(got, turns)})
                mode = body.get("mode", "local")
                if mode not in MODES:
                    return self.send_json(400, {"error": "неизвестный режим"})
                if body.get("dialogId"):
                    d = next((x for x in data.dialogs(include_experiments=True) if x["id"] == body["dialogId"]), None)
                    if not d:
                        return self.send_json(404, {"error": "диалог не найден"})
                else:
                    turns = [t for t in body.get("turns", []) if t.get("role") in ("o", "c") and str(t.get("text", "")).strip()]
                    if len(turns) < 2:
                        return self.send_json(400, {"error": "нужно хотя бы две реплики"})
                    d = {"id": "custom", "turns": data.prepare_turns(turns)}
                    au = body.get("audio")
                    if isinstance(au, dict) and len(au.get("features", [])) == len(turns):
                        d["audio"] = au
                analysis = graph.run(d, mode)
                analysis["problemTurns"] = problem_turns(analysis, d["turns"])
                if body.get("dialogId"):
                    experiments.ingest(d, analysis)
                return self.send_json(200, analysis)
            if self.path == "/api/send-mail":
                if not self.lead():
                    return None
                if not self.mail_allowed():
                    return self.send_json(403, {"error": "Отправка писем разрешена только с компьютера, где запущен сервер"})
                if not mail_configured():
                    return self.send_json(400, {"error": "Почта не настроена: заполните SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM в .env"})
                to, subj, text = str(body.get("to", "")).strip(), str(body.get("subject", "")).strip(), str(body.get("body", ""))
                if not EMAIL.match(to) or not subj or not text.strip() or len(text) > 20000:
                    return self.send_json(400, {"error": "Проверьте адрес, тему и текст письма"})
                send_mail(to, subj, text, str(body.get("fromName", ""))[:120])
                return self.send_json(200, {"ok": True})
            if self.path == "/api/reviews":
                u = self.lead()
                if not u:
                    return None
                if not SAFE_ID.match(str(body.get("id", ""))):
                    return self.send_json(400, {"error": "bad id"})
                if service.configured() and service.CALL_ID.fullmatch(str(body.get("dialogId", ""))):
                    if not service.allowed(u, body["dialogId"]):
                        return self.send_json(403, {"error": "Звонок не из вашего отдела"})
                    service.save_review(u, body)
                tmp = REVIEWS / f".{body['id']}.tmp"
                tmp.write_text(json.dumps(body, ensure_ascii=False, indent=2), "utf-8")
                tmp.replace(REVIEWS / f"{body['id']}.json")  # атомарно: недописанный файл не появится
                return self.send_json(200, {"ok": True})
            return self.send_json(404, {"error": "not found"})
        except service.Down as e:
            return self.send_json(502, {"error": str(e)})
        except Exception as e:
            return self.send_json(500, {"error": str(e)})


    def transcribe(self):
        """Запись звонка → реплики с ролями и признаки голоса. Файл обрабатывается локально и удаляется."""
        av = audio.available()
        if not av["ffmpeg"] or not av["asr"]:
            return self.send_json(400, {"error": "Для записей нужны ffmpeg и mlx-whisper или faster-whisper (см. README)"})
        n = self.length()
        if not 0 < n <= MAX_AUDIO:
            return self.send_json(400, {"error": "Файл пустой или больше 50 МБ"})
        suffix = Path(self.headers.get("X-Filename", "call.mp3")).suffix.lower()
        if suffix not in {".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac", ".aac", ".webm"}:
            suffix = ".mp3"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(self.rfile.read(n))
            tmp = f.name
        try:
            return self.send_json(200, audio.process(tmp))
        except Exception as e:
            return self.send_json(500, {"error": f"Не удалось разобрать запись: {e}"})
        finally:
            os.unlink(tmp)


if __name__ == "__main__":
    experiments.seed_demo()  # на чистой копии — два учебных A/B-теста
    port = int(os.environ.get("PORT", 8000))
    mode = f"гибрид с {llm.model_name()}" if llm.configured() else "локальный (NLP + ML, без LLM)"
    print(f"SkyNet Signal: http://localhost:{port}  режим: {mode}")
    host = os.environ.get("HOST", "127.0.0.1")  # по умолчанию только этот компьютер; HOST=0.0.0.0 — показать в сети
    print(f"Слушаю {host}:{port}" + ("  (доступ из сети: отправка писем только с этого компьютера или с MAIL_TOKEN)" if host != "127.0.0.1" else ""))
    ThreadingHTTPServer((host, port), Handler).serve_forever()

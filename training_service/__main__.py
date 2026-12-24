"""Запуск: python -m training_service"""
import argparse
import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from dialog_agent.service import handle as dialog_request

from . import auth, calls
from .analysis import public_course
from .courses import COURSES, PEOPLE
from .store import Store, Conflict

WEB = Path(__file__).parent / "web"
ASSETS = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/glass.css": "glass.css", "/logo.svg": "logo.svg", "/bg.jpg": "../../task04/web/bg.jpg", "/glass-select.js": "../../task04/web/glass-select.js", "/glass-select.css": "../../task04/web/glass-select.css"}


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, value):
        self.send_content(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/dialog/chat.js", "/dialog/chat.css"):
            target = WEB.parents[1] / "dialog_agent" / "web" / path.rsplit("/", 1)[1]
            self.send_content(200, target.read_bytes(), mimetypes.guess_type(target.name)[0])
        elif path in ASSETS:
            target = WEB / ASSETS[path]
            self.send_content(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or "text/plain")
        elif path == "/api/me":
            u = auth.user(self.headers)
            self.json(200, u) if u else self.json(401, {"error": "Нужно войти."})
        elif path == "/api/platform":
            self.json(200, dict(people=PEOPLE, courses=[public_course(c) for c in COURSES.values()],
                                attempts=self.server.store.list()))
        elif path == "/api/calls":
            u = auth.user(self.headers)
            if u and u["role"] == "manager":  # разбор звонков видит только сам сотрудник
                self.json(200, calls.view(u["person"], self.server.store.list()))
            else:
                self.json(401, {"error": "Разбор звонков доступен сотруднику после входа."})
        elif path.startswith("/api/attempts/"):
            try:
                self.json(200, self.server.store.get(path.split("/", 3)[-1]))
            except KeyError:
                self.json(404, {"error": "Попытка не найдена."})
        else:
            self.json(404, {"error": "Страница не найдена."})

    def do_POST(self):
        path = urlsplit(self.path).path.strip("/").split("/")
        if self.headers.get_content_type() != "application/json":
            self.json(415, {"error": "Ожидается JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 64000:
                raise ValueError("Недопустимый размер запроса.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Ожидается объект JSON.")
            if path == ["api", "login"]:
                got = auth.login_code(data.get("code", "")) if data.get("code") else auth.login(data.get("login", ""), data.get("password", ""))
                if got:
                    self.json(200, {"token": got[0], "user": got[1]})
                else:
                    self.json(401, {"error": "Неверный код или пароль."})
                return
            if path == ["api", "logout"]:
                auth.logout(self.headers)
                self.json(200, {"ok": True})
                return
            u = auth.user(self.headers)
            if u and u["role"] == "manager":
                data["person"] = u["person"]  # менеджер проходит обучение только под своим профилем
                if path[-1:] == ["review"]:
                    self.json(403, {"error": "Разбор попыток сохраняет руководитель."})
                    return
            if path in (["api", "dialog", "message"], ["api", "dialog", "history"]):
                if not u or u["role"] != "manager":
                    self.json(401, {"error": "Помощник доступен сотруднику после входа по личному коду."})
                    return
                self.json(200, dialog_request(self.server.store, data, history=path[-1] == "history"))
                return
            if path == ["api", "cases"]:
                self.json(200, self.server.store.start_quiz(data))
            elif len(path) == 4 and path[:2] == ["api", "cases"] and path[-1] == "answers":
                self.json(200, self.server.store.answer_quiz(path[2], data))
            elif path == ["api", "attempts"]:
                self.json(201, self.server.store.submit(data))
            elif len(path) == 4 and path[:2] == ["api", "attempts"] and path[-1] == "review":
                self.json(200, self.server.store.review(path[2], data))
            else:
                self.json(404, {"error": "Маршрут не найден."})
        except Conflict as exc:
            self.json(409, {"error": str(exc)})
        except KeyError:
            self.json(404, {"error": "Попытка не найдена."})
        except (ValueError, RecursionError) as exc:
            self.json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description="Учебная платформа SkyNet Signal")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--db", type=Path, default=Path(__file__).parent / "state" / "training.sqlite3")
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.store = Store(args.db)
        print(f"SkyNet Signal · http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()

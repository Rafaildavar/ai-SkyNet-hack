"""Проверка контрактов доступного экземпляра SkyNet через два штатных GET-запроса."""
import argparse
from http.client import HTTPException
import json
import os
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .reporting import write_file

ROUTES = {"analytics": "/api/data", "training": "/api/platform"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def contract(platform, body):
    if not isinstance(body, dict):
        return False
    if platform == "training":
        courses = body.get("courses")
        return (isinstance(courses, list) and bool(courses) and isinstance(body.get("attempts"), list)
                and all(isinstance(c, dict) and isinstance(c.get("id"), str) for c in courses))
    team = body.get("team")
    panel = team.get("transcriptC4") if isinstance(team, dict) else None
    return (isinstance(body.get("dialogs"), list) and isinstance(body.get("criteria"), list)
            and isinstance(panel, dict) and isinstance(panel.get("calls"), list)
            and type(panel.get("assessed")) is int and panel["assessed"] == len(panel["calls"]))


def probe(platform, base, timeout):
    url = urlsplit(base)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Укажите базовый HTTP(S)-адрес сервиса без реквизитов, параметров и фрагмента.")
    headers = {"Accept": "application/json"}
    token = os.getenv(f"EVALS_{platform.upper()}_TOKEN")
    if token:
        if url.scheme != "https" and url.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Для передачи токена нужен HTTPS (кроме этого компьютера).")
        headers["Authorization"] = f"Bearer {token}"
    request = Request(base.rstrip("/") + ROUTES[platform], headers=headers)
    result = {"route": ROUTES[platform], "status": "fail"}
    start = monotonic()
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            result["http_status"] = response.status
            raw = response.read(32 * 1024 * 1024 + 1)
            if len(raw) > 32 * 1024 * 1024:
                result["error"] = "response_too_large"
            elif response.status == 200 and contract(platform, json.loads(raw)):
                result["status"] = "pass"
            else:
                result["error"] = "contract"
    except HTTPError as exc:
        result.update(http_status=exc.code, error="http")
        exc.close()
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        result["error"] = type(exc).__name__
    result["elapsed_ms"] = round((monotonic() - start) * 1000, 2)
    return result


def main(argv):
    parser = argparse.ArgumentParser(prog="python -m evals probe", description=__doc__)
    parser.add_argument("--analytics-url", required=True)
    parser.add_argument("--training-url", required=True)
    parser.add_argument("--timeout", type=int, default=10, help="Сетевой тайм-аут одного запроса в секундах (1–120).")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 120:
        parser.error("Сетевой тайм-аут должен быть от 1 до 120 секунд.")
    try:
        services = {s: probe(s, getattr(args, f"{s}_url"), args.timeout) for s in ROUTES}
    except ValueError as exc:
        parser.error(str(exc))
    passed = all(s["status"] == "pass" for s in services.values())
    report = {"schema": 1, "status": "pass" if passed else "fail", "services": services}
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        write_file(args.output, text)
    print(text, end="")
    return 0 if passed else 1

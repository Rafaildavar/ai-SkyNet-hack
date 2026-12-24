"""Учебная CRM для проверки интеграции: список звонков, записи и приём оценок. Реальную CRM она заменяет только в тестах.

    python -m signal_service.tools.mock_crm          порт 8095, токен из CRM_TOKEN

Записи синтезируются голосом macOS (say, Milena) по учебным диалогам: клиент — тот же голос, но ниже тоном. Дальше телефонный
канал 8 кГц μ-law и шум. Реплики раздражённого клиента делаются громче на 9 дБ — по ним видно, ловит ли сервис интонацию.
"""
import re
import json
import os
import subprocess
import tempfile
import wave
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

from .. import config
from .bench_denoise import SR, mix, phone

DIR = config.REPO / ".models" / "mock_calls"
LOUD = {"D-1060": 9}  # на сколько дБ громче обычного звучат выбранные реплики клиента
LOUD_TURNS = {"D-1060": [2, 6]}
CALLS = [("crm-1001", "D-1042", "Марина К.", "m-1", "Продажи", "stereo", None), ("crm-1002", "D-1055", "Анна Орлова", "m-2", "Продажи", "stereo", ("гул", 10)),
         ("crm-1003", "D-1060", "Ольга Т.", "m-3", "Поддержка", "stereo", ("линия", 5)), ("crm-1004", "D-1047", "Марина К.", "m-1", "Продажи", "mono", ("линия", 10))]
GOT: list[dict] = []


def say(text: str, client: bool) -> np.ndarray:
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["say", "-v", "Milena", "-r", "185", "-o", f"{t}/a.aiff", re.sub("[«»\"]", "", text)], check=True)  # кавычки say читает вслух
        # клиент: тон ниже на ~4 полутона, темп прежний
        fx = ["-af", "asetrate=22050*0.8,aresample=16000,atempo=1.25"] if client else ["-ar", "16000"]
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f"{t}/a.aiff", *fx, "-ac", "1", "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def noise(kind: str, n: int, rng) -> np.ndarray:
    if kind == "линия":
        return .3 * rng.standard_normal(n) + .5 * np.sin(2 * np.pi * 400 * np.arange(n) / SR) + .4 * np.sin(2 * np.pi * 50 * np.arange(n) / SR)
    out = np.zeros(n)
    for i, line in enumerate(["Добрый день, компания, чем могу помочь", "Да, конечно, сейчас посмотрю по адресу", "Заявку оформила, ожидайте звонка", "Подскажите номер договора"]):
        v = np.tile(say(line, i % 2 == 1), 60)
        out += np.roll(np.resize(v, n), i * 7919)
    return out


def render(did: str, mode: str, dirt, dest: Path, turns: list[dict] | None = None) -> None:
    ds = json.loads((config.REPO / "task04" / "data" / "dialogs.json").read_text("utf-8"))
    d = {"turns": turns} if turns else next(x for x in (ds if isinstance(ds, list) else ds["dialogs"]) if x["id"] == did)
    rng, tracks, pos = np.random.default_rng(3), {"o": [], "c": []}, 0
    for i, t in enumerate(d["turns"], 1):
        x = say(t["text"], t["role"] == "c")
        x *= .12 / (np.sqrt((x ** 2).mean()) + 1e-9) * (10 ** (LOUD[did] / 20) if i in LOUD_TURNS.get(did, []) and t["role"] == "c" else 1) * (.6 if did in LOUD else 1)
        tracks[t["role"]].append((pos, x))
        pos += len(x) + int(SR * .6)
    ch = []
    for r in "oc":
        y = np.zeros(pos, np.float32)
        for p, x in tracks[r]:
            y[p:p + len(x)] += x
        ch.append(y)
    if mode == "mono":
        ch = [ch[0] + ch[1]]
    peak = max(np.abs(c).max() for c in ch)
    out = []
    for c in ch:
        if dirt:
            speech = c[np.abs(c) > .01]
            nz = noise(dirt[0], len(c), rng)
            c = c + nz * np.sqrt((speech ** 2).mean() / (nz ** 2).mean() / 10 ** (dirt[1] / 10))
        k = np.abs(c).max() / peak  # phone() выравнивает пик, а разницу каналов надо сохранить
        out.append(phone(c.astype(np.float32)) * k)
    m = np.stack(out, 1)[::2]
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(m.shape[1])
        w.setsampwidth(2)
        w.setframerate(SR // 2)
        w.writeframes((np.clip(m / max(1, np.abs(m).max()), -1, 1) * 32000).astype("<i2").tobytes())


def prepare() -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    for ext, did, *_, mode, dirt in CALLS:
        p = DIR / f"{ext}.wav"
        if not p.exists():
            render(did, mode, dirt, p)


def items() -> list[dict]:
    now = datetime.now(timezone.utc)
    return [{"id": e, "started_at": (now - timedelta(hours=2, minutes=7 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"), "manager": {"id": mid, "name": m}, "department": dep,
             "direction": "out", "client": {"id": f"cl-{i}"}, "recording_url": f"/api/calls/{e}/recording", "operator_channel": 0 if mode == "stereo" else None}
            for i, (e, _, m, mid, dep, mode, _) in enumerate(CALLS)] + [{"id": "crm-1005", "started_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "manager": {"id": "m-1", "name": "Марина К."},
                                                                      "department": "Продажи", "recording_url": None}]  # запись ещё не загружена


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, body, ct="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def ok(self):
        t = os.environ.get("CRM_TOKEN")
        return not t or self.headers.get("Authorization") == f"Bearer {t}"

    def do_GET(self):
        u = urlparse(self.path)
        if not self.ok():
            return self.out(401, {"error": "token"})
        if u.path == "/api/calls":
            k = int(parse_qs(u.query).get("cursor", ["0"])[0])
            its = items()
            return self.out(200, {"items": its[k:k + 2], "next_cursor": str(k + 2) if k + 2 < len(its) else None})
        if u.path == "/received":
            return self.out(200, GOT)
        p = DIR / f"{u.path.split('/')[3]}.wav" if u.path.endswith("/recording") else None
        return self.out(200, p.read_bytes(), "audio/wav") if p and p.name in {f"{c[0]}.wav" for c in CALLS} else self.out(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if self.path != "/hook" and not self.ok():  # у событий своя проверка — подпись
            return self.out(401, {"error": "token"})
        GOT.append({"path": self.path, "headers": {k: v for k, v in self.headers.items() if k.startswith("X-")}, "body": body})
        return self.out(200, {"ok": True})


if __name__ == "__main__":
    prepare()
    print("Учебная CRM: http://127.0.0.1:8095", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8095), H).serve_forever()

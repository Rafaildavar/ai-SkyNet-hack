"""Запуск всего одной командой: модели очистки, API, обработчик, рабочее место РОПа и Академия менеджеров.

    python -m signal_service.run            CRM из signal_service/crm.json (без него — приём только через API)
    python -m signal_service.run --demo     учебная CRM с четырьмя записями, отдельная база (macOS)

Остановка — Ctrl+C. Порты: API_PORT (8090), PORT рабочего места (8101), ACADEMY_PORT (8091).
"""
import os
import shutil
import signal
import socket
import subprocess
import sys
import time

import httpx

from . import api, config, crm, db, llm

DEMO = "--demo" in sys.argv


def choose_provider() -> str:
    """Первый запуск: берём локальную модель, если она скачана в Ollama, иначе только правила."""
    p = llm.providers().get("local")
    try:
        names = [m["name"] for m in httpx.get(p["url"].rstrip("/") + "/api/tags", timeout=3).json()["models"]]
        return "local" if p["model"] in names or p["model"] + ":latest" in names else "rules"
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return "rules"


def main() -> None:
    api_port, web_port = os.environ.get("API_PORT", "8090"), os.environ.get("PORT", "8101")
    academy_port = os.environ.get("ACADEMY_PORT", "8091")
    if not shutil.which("ffmpeg"):
        sys.exit("Нужен ffmpeg: brew install ffmpeg или apt install ffmpeg")
    if DEMO and not shutil.which("say"):
        sys.exit("--demo озвучивает звонки голосом macOS. На Linux настройте signal_service/crm.json или отправьте файл через API")
    for port in [api_port, web_port, academy_port] + (["8095"] if DEMO else []):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", int(port))) == 0:
                sys.exit(f"Порт {port} занят: остановите прошлый запуск или задайте API_PORT / PORT / ACADEMY_PORT")
    if DEMO:  # учебные звонки не смешиваются с настоящими
        config.STATE = config.STATE / "demo"
        os.environ |= {"SIGNAL_STATE": str(config.STATE), "SIGNAL_CRM_CONFIG": str(config.ROOT / "crm.json.example"), "CRM_TOKEN": "demo",
                       "SIGNAL_WEBHOOK_URL": "", "SIGNAL_WEBHOOK_SECRET": ""}
    subprocess.run([sys.executable, "-m", "signal_service.tools.fetch_models"], cwd=config.REPO, check=True)
    db.init()
    if db.get("settings") is None:
        db.save_settings({"provider": config.env("SIGNAL_PROVIDER") or choose_provider()})
    if not any(k["name"] == "admin" for k in db.get("keys", {}).values()):
        print("Ключ администратора (показывается один раз, сохраните):", api.add_key("admin", ["admin"]))
    web_env = {**os.environ, "SIGNAL_SERVICE_URL": f"http://127.0.0.1:{api_port}", "SIGNAL_SERVICE_KEY": api.add_key("workspace", ["read", "review"]), "PORT": web_port}
    jobs = [([sys.executable, "-m", "uvicorn", "signal_service.api:app", "--host", "127.0.0.1", "--port", api_port, "--log-level", "warning"], config.REPO, None),
            ([sys.executable, "main.py"], config.REPO / "task04", web_env), ([sys.executable, "-m", "signal_service.worker"], config.REPO, None),
            ([sys.executable, "-m", "training_service", "--port", academy_port, *(["--db", str(config.STATE / "training.sqlite3")] if DEMO else [])], config.REPO,
             {**web_env, "SIGNAL_SERVICE_KEY": api.add_key("academy", ["read"])})]
    if DEMO:
        jobs.insert(0, ([sys.executable, "-m", "signal_service.tools.mock_crm"], config.REPO, None))
    procs, fell = [], {}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        for cmd, cwd, env in jobs:
            procs.append(subprocess.Popen(cmd, cwd=cwd, env=env))
            if DEMO and len(procs) == 1:
                print("Готовлю учебные записи, первый раз около минуты…", flush=True)
                while procs[0].poll() is None:
                    with socket.socket() as s:
                        if s.connect_ex(("127.0.0.1", 8095)) == 0:
                            break
                    time.sleep(1)
        print(f"\nРабочее место РОПа: http://127.0.0.1:{web_port}\nАкадемия:           http://127.0.0.1:{academy_port}\nAPI и описание:     http://127.0.0.1:{api_port}/docs\n"
              f"Оценивает: {db.settings()['provider']}. CRM: {'учебная' if DEMO else 'настроена' if crm.load() else 'не настроена, звонки через API'}. Остановить: Ctrl+C\n", flush=True)
        while True:  # упавший процесс поднимаем сами: пауза растёт от 2 с до минуты, после 10 минут работы счёт заново
            time.sleep(1)
            for i, p in enumerate(procs):
                if p.poll() is None:
                    continue
                n, at = fell.get(i, (0, 0.0))
                n = 1 if time.time() - at > 600 else n + 1
                pause = min(60, 2 ** n)
                fell[i] = (n, time.time() + pause)
                print(f"Процесс остановился (код {p.returncode}): {' '.join(map(str, p.args[1:4]))}. Запускаю снова через {pause} с", flush=True)
                time.sleep(pause)
                cmd, cwd, env = jobs[i]
                procs[i] = subprocess.Popen(cmd, cwd=cwd, env=env)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(10)


if __name__ == "__main__":
    main()

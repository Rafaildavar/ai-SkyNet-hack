"""Запуск всего одной командой: модели очистки, API, обработчик, рабочее место РОПа и Академия менеджеров.

    python -m signal_service.run            CRM из signal_service/crm.json (без него — приём только через API)
    python -m signal_service.run --demo     учебная CRM с четырьмя записями, отдельная база (macOS)

Пока работает, сам следит за сервисом: поднимает упавшие процессы, раз в сутки копирует базу, повреждённую базу восстанавливает
из копии, о сбоях сообщает администратору (alert.py). Запуск после перезагрузки компьютера: python -m signal_service.autostart.

Остановка — Ctrl+C. Порты: API_PORT (8090), PORT рабочего места (8101), ACADEMY_PORT (8091).
"""
import logging
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time

import httpx

from . import alert, api, backup, config, crm, db, llm

log = logging.getLogger("signal")
DEMO = "--demo" in sys.argv
NAMES = {"uvicorn": "API", "main.py": "рабочее место РОПа", "signal_service.worker": "обработчик", "training_service": "Академия"}
EVERY = 60  # с: как часто проверяем сервис
FROZEN = 600  # с: обработчик столько не подаёт признаков жизни — перезапускаем
OFTEN = 3  # столько падений подряд — уже не случайность, сообщаем


def choose_provider() -> str:
    """Первый запуск: берём локальную модель, если она скачана в Ollama, иначе только правила."""
    p = llm.providers().get("local")
    try:
        names = [m["name"] for m in httpx.get(p["url"].rstrip("/") + "/api/tags", timeout=3).json()["models"]]
        return "local" if p["model"] in names or p["model"] + ":latest" in names else "rules"
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return "rules"


def guard() -> None:
    """Перед стартом: повреждённая база заменяется последней исправной копией. Без копии не запускаемся, чтобы не начать с пустой базы молча."""
    lock = db.hold(alone=True)
    try:
        bad = backup.damaged()
        if not bad:
            return
        if not lock:
            sys.exit("База повреждена, но её держит другой процесс сервиса. Остановите его и запустите снова")
        try:
            copy, aside = backup.restore(only=bad)
        except (backup.Damaged, FileNotFoundError) as e:
            alert.last_words(f"База повреждена, сервис остановлен: {e}")
            sys.exit(f"База повреждена ({', '.join(bad)}), восстановить не из чего: {e}")
        alert.tell(f"База была повреждена, вернул копию {copy.name}. Звонки после неё заберу из CRM. Прежний файл: {aside.name}")
    finally:
        if lock:
            lock.close()


class Watch(threading.Thread):
    """Раз в минуту: копия базы, если пора, и проверка, всё ли в порядке."""

    def __init__(self, falls: dict):
        super().__init__(daemon=True)
        self.falls, self.failed, self.tried, self.silent = falls, None, 0.0, 0
        self.stop, self.damaged, self.hung = threading.Event(), threading.Event(), threading.Event()

    def frozen(self) -> bool:
        """Две проверки подряд: после сна компьютера отметка тоже старая, но обработчик её сразу обновит."""
        beat = config.STATE / "worker.beat"
        self.silent = self.silent + 1 if beat.exists() and time.time() - beat.stat().st_mtime > FROZEN else 0
        return self.silent >= 2

    def extra(self) -> dict:
        now = time.time()
        out = {f"fall {name}": (f"{name} не запускается: падений подряд {n}", 0) for name, (n, at) in list(self.falls.items()) if n >= OFTEN and now - at < 600}
        if self.failed:
            out["backup"] = (f"Копия базы не сделана: {self.failed}", 0)
        return out

    def once(self) -> None:
        if backup.due() and time.time() - self.tried > 3600:
            self.tried = time.time()
            try:
                log.info("копия базы: %s", backup.save().name)
                self.failed = None
            except (backup.Damaged, OSError, sqlite3.Error) as e:
                self.failed = str(e)
                if backup.damaged():
                    self.damaged.set()
        alert.check(self.extra())
        if "db" in alert.load()["open"] and backup.damaged():
            self.damaged.set()
        elif alert.stuck(alert.STUCK) or self.frozen():
            self.silent = 0
            self.hung.set()

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                self.once()
            except Exception:  # присмотр не должен закончиться из-за одной ошибки
                log.exception("проверка сервиса")
            self.stop.wait(EVERY)


def halt(procs: list) -> None:
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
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
                       "SIGNAL_WEBHOOK_URL": "", "SIGNAL_WEBHOOK_SECRET": "", "SIGNAL_ALERT_URL": "", "SIGNAL_BACKUP_DIR": "",
                       "ACADEMY_DB": str(config.STATE / "training.sqlite3")}
    if subprocess.run([sys.executable, "-m", "signal_service.tools.fetch_models"], cwd=config.REPO).returncode:
        log.warning("модели проверить не удалось, возможно, нет сети. Продолжаю с теми, что уже скачаны")
    guard()
    _busy = db.hold()  # пока работаем, восстановление вручную откажется менять базу
    db.init()
    if db.get("settings") is None:
        db.save_settings({"provider": config.env("SIGNAL_PROVIDER") or choose_provider()})
    if not any(k["name"] == "admin" for k in db.get("keys", {}).values()):
        print("Ключ администратора (показывается один раз, сохраните):", api.add_key("admin", ["admin"]))
    web_env = {**os.environ, "SIGNAL_SERVICE_URL": f"http://127.0.0.1:{api_port}", "SIGNAL_SERVICE_KEY": api.add_key("workspace", ["read", "review"]), "PORT": web_port}
    jobs = [([sys.executable, "-m", "uvicorn", "signal_service.api:app", "--host", "127.0.0.1", "--port", api_port, "--log-level", "warning"], config.REPO, None),
            ([sys.executable, "main.py"], config.REPO / "task04", web_env), ([sys.executable, "-m", "signal_service.worker"], config.REPO, None),
            ([sys.executable, "-m", "training_service", "--port", academy_port, "--db", str(backup.bases()["training.sqlite3"])], config.REPO,
             {**web_env, "SIGNAL_SERVICE_KEY": api.add_key("academy", ["read"])})]
    if DEMO:
        jobs.insert(0, ([sys.executable, "-m", "signal_service.tools.mock_crm"], config.REPO, None))
    procs, falls = [], {}
    watch = Watch(falls)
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
        alert.started()
        watch.start()
        while True:  # упавший процесс поднимаем сами: пауза растёт от 2 с до минуты, после 10 минут работы счёт заново
            time.sleep(1)
            if watch.damaged.is_set():
                log.warning("база повреждена: останавливаю процессы и восстанавливаю её из копии")
                halt(procs)
                _busy.close()
                guard()
                _busy = db.hold()
                db.init()
                procs[:] = [subprocess.Popen(cmd, cwd=cwd, env=env) for cmd, cwd, env in jobs]
                watch.tried, watch.failed = 0.0, None
                watch.damaged.clear()
            if watch.hung.is_set():  # этап завис: звонок вернётся в очередь, когда истечёт аренда
                watch.hung.clear()
                log.warning("обработчик завис, перезапускаю")
                (config.STATE / "worker.beat").unlink(missing_ok=True)
                next(p for p in procs if "signal_service.worker" in p.args).kill()
            for i, p in enumerate(procs):
                if p.poll() is None:
                    continue
                name = next((v for k, v in NAMES.items() if k in p.args), "учебная CRM")
                n, at = falls.get(name, (0, 0.0))
                n = 1 if time.time() - at > 600 else n + 1
                pause = min(60, 2 ** n)
                falls[name] = (n, time.time() + pause)
                log.warning("остановился процесс «%s» (код %s), запускаю снова через %s с", name, p.returncode, pause)
                time.sleep(pause)
                cmd, cwd, env = jobs[i]
                procs[i] = subprocess.Popen(cmd, cwd=cwd, env=env)
    except KeyboardInterrupt:
        pass
    finally:
        watch.stop.set()
        halt(procs)


if __name__ == "__main__":
    main()

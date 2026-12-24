"""Запуск сервиса вместе с компьютером: systemd на Linux, launchd на Mac.

    python -m signal_service.autostart                показать файл настройки, ничего не меняя
    sudo .venv/bin/python -m signal_service.autostart install    Linux: включить (работает от имени того, кто вызвал sudo)
    python -m signal_service.autostart install        Mac: включить, сервис запускается после входа в систему
    … remove                                          выключить и убрать файл настройки

Сначала один раз запустите python -m signal_service.run и сохраните ключ администратора: он показывается только при первом запуске.
"""
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from . import config

NAME, LABEL = "skynet-signal", "ru.skynet.signal"
UNIT = Path(f"/etc/systemd/system/{NAME}.service")
MAC = sys.platform == "darwin"


def path_env() -> str:
    """При запуске без пользователя путь короткий: добавляем папку, где нашёлся ffmpeg."""
    ff = shutil.which("ffmpeg")
    return ":".join(dict.fromkeys(([str(Path(ff).parent)] if ff else []) + ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))


def python() -> str:
    return os.path.abspath(sys.executable)  # не resolve: ссылка .venv/bin/python и включает окружение


def systemd(user: str) -> str:
    esc = lambda s: str(s).replace("%", "%%")
    word = lambda s: '"' + esc(s).replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$") + '"'
    return f"""[Unit]
Description=SkyNet Signal: оценка звонков
Wants=network-online.target
After=network-online.target ollama.service
StartLimitIntervalSec=0

[Service]
User={user}
WorkingDirectory={esc(config.REPO)}
Environment={word("PATH=" + path_env())}
ExecStart={word(python())} -u -m signal_service.run
Restart=always
RestartSec=10
KillMode=mixed
TimeoutStopSec=60
UMask=0077

[Install]
WantedBy=multi-user.target
"""


def launchd(label: str = LABEL) -> bytes:
    out = str(Path.home() / "Library" / "Logs" / f"{label}.log")
    return plistlib.dumps({"Label": label, "ProgramArguments": [python(), "-u", "-m", "signal_service.run"], "WorkingDirectory": str(config.REPO),
                           "EnvironmentVariables": {"PATH": path_env()}, "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10, "ExitTimeOut": 60,
                           "Umask": 0o077, "StandardOutPath": out, "StandardErrorPath": out})


def call(*cmd: str, check: bool = True) -> None:
    subprocess.run(cmd, check=check)


def mac(turn_on: bool) -> None:
    f, home = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist", f"gui/{os.getuid()}"
    closed = [d for d in ("Desktop", "Documents", "Downloads") if config.REPO.is_relative_to(Path.home() / d)]
    if turn_on and closed:
        sys.exit(f"macOS не даёт фоновым программам читать папку {closed[0]}. Перенесите проект, например в {Path.home() / 'skynet'}, и повторите")
    if f.exists():
        call("launchctl", "bootout", f"{home}/{LABEL}", check=False)
    if turn_on:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(launchd())
        call("launchctl", "bootstrap", home, str(f))
        print(f"Включено: {f}\nЖурнал: ~/Library/Logs/{LABEL}.log")
    else:
        f.unlink(missing_ok=True)
        print("Выключено")


def linux(turn_on: bool) -> None:
    if os.geteuid():
        sys.exit("Нужны права администратора: повторите через sudo")
    if turn_on:
        user = os.environ.get("SUDO_USER") or ""
        if user in ("", "root"):
            sys.exit("Запускайте через sudo от обычного пользователя: под root сервис не работает")
        UNIT.write_text(systemd(user), "utf-8")
        call("systemctl", "daemon-reload")
        call("systemctl", "enable", "--now", NAME)
        print(f"Включено: {UNIT}\nСостояние: systemctl status {NAME}\nЖурнал: journalctl -u {NAME} -f")
    else:
        call("systemctl", "disable", "--now", NAME, check=False)
        UNIT.unlink(missing_ok=True)
        call("systemctl", "daemon-reload")
        print("Выключено")


if __name__ == "__main__":
    what = sys.argv[1:]
    if what in (["install"], ["remove"]):
        (mac if MAC else linux)(what == ["install"])
    elif not what:
        print(launchd().decode() if MAC else systemd(os.environ.get("SUDO_USER") or os.environ.get("USER") or "signal"))
    else:
        sys.exit(__doc__)

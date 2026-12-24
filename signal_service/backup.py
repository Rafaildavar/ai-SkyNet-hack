"""Копии базы: раз в сутки, хранятся за 7 последних дней, восстановление одной командой.

    python -m signal_service.backup                              сделать копию сейчас
    python -m signal_service.backup list                         какие копии есть
    python -m signal_service.backup restore                      вернуть последнюю исправную
    python -m signal_service.backup restore 2026-12-25_030000    вернуть выбранную

В копии две базы: звонки с оценками и данные Академии. Аудио, .env и crm.json в неё не входят. В расшифровках есть личные данные,
поэтому папка доступна только владельцу. Текущая база при восстановлении не удаляется, а переносится в папку replaced-….
"""
import gzip
import json
import re
import shutil
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from . import config, db

HOUR = 3  # ночью нагрузка меньше
NAME = re.compile(r"\d{4}-\d\d-\d\d_\d{6}")  # чужие папки на диске для копий не трогаем


class Damaged(Exception):
    pass


def bases() -> dict[str, Path]:
    return {"signal.sqlite3": config.STATE / "signal.sqlite3",
            "training.sqlite3": Path(config.env("ACADEMY_DB") or config.REPO / "training_service" / "state" / "training.sqlite3")}


def folder() -> Path:
    return Path(config.env("SIGNAL_BACKUP_DIR") or config.STATE / "backup")


def copies() -> list[Path]:
    return sorted(p for p in folder().glob("*") if NAME.fullmatch(p.name)) if folder().exists() else []


def info(copy: Path) -> dict:
    try:
        return json.loads((copy / "info.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def check(path: Path) -> None:
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=30)) as c:
            got = c.execute("PRAGMA quick_check(1)").fetchone()[0]
    except sqlite3.OperationalError as e:
        if "locked" in str(e) or "unable to open" in str(e):  # занята или нет доступа, но не повреждена
            raise
        got = str(e)
    except sqlite3.DatabaseError as e:
        got = str(e)
    if got != "ok":
        raise Damaged(f"{path.name}: {got}"[:200])


def damaged() -> list[str]:
    """Какие базы повреждены. Пустой или отсутствующий файл — новая база, а не поломка."""
    bad = []
    for name, p in bases().items():
        if p.exists() and p.stat().st_size:
            try:
                check(p)
            except Damaged:
                bad.append(name)
    return bad


def due(now: float | None = None) -> bool:
    """Пора, если после последних трёх часов ночи копии ещё не было. Простоявший ночью сервер сделает её сразу после включения."""
    now = now or time.time()
    t = time.localtime(now)
    night = time.mktime((t.tm_year, t.tm_mon, t.tm_mday - (t.tm_hour < HOUR), HOUR, 0, 0, 0, 0, -1))
    got = copies()
    return not got or time.mktime(time.strptime(got[-1].name, "%Y-%m-%d_%H%M%S")) < night


def save() -> Path:
    with db.hold(alone=True, name="backup", wait=True):  # ночная копия и копия по команде не мешают друг другу
        return _save()


def _save() -> Path:
    while (folder() / time.strftime("%Y-%m-%d_%H%M%S")).exists():
        time.sleep(.2)
    live = {n: p for n, p in bases().items() if p.exists() and p.stat().st_size}
    root, name = folder(), time.strftime("%Y-%m-%d_%H%M%S")
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < 1.5 * sum(p.stat().st_size for p in live.values()):
        raise OSError("для копии базы не хватает места на диске")
    for old in root.glob("*.part"):  # остатки копии, прерванной выключением
        if NAME.fullmatch(old.stem):
            shutil.rmtree(old)
    part = root / f"{name}.part"
    part.mkdir(mode=0o700)
    try:
        for n, src in live.items():
            raw = part / n
            with closing(sqlite3.connect(f"{src.resolve().as_uri()}?mode=rw", uri=True, timeout=30)) as a, closing(sqlite3.connect(raw)) as b:
                a.backup(b)  # снимок целиком, работа сервиса не останавливается
                b.execute("PRAGMA journal_mode=DELETE")
                calls = b.execute("SELECT COUNT(*) FROM calls").fetchone()[0] if n == "signal.sqlite3" else None
            check(raw)
            with raw.open("rb") as f, gzip.open(part / f"{n}.gz", "wb", 5) as z:
                shutil.copyfileobj(f, z, 1 << 20)
            raw.unlink()
            if calls is not None:
                (part / "info.json").write_text(json.dumps({"calls": calls}), "utf-8")
        part.rename(root / name)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    prune()
    return root / name


def prune() -> None:
    """Старые копии удаляются по дням. Если звонков в базе вдруг стало вдвое меньше, не удаляем ничего: возможно, нужна именно старая копия."""
    got = copies()
    if shrunk(got):
        return
    keep = sorted({p.name[:10] for p in got})[-int(config.env("SIGNAL_BACKUP_DAYS") or 7):]
    for p in got:
        if p.name[:10] not in keep:
            shutil.rmtree(p)


def shrunk(got: list[Path]) -> bool:
    return bool(got) and max(info(p).get("calls", 0) for p in got) > 2 * info(got[-1]).get("calls", 0)


def restore(name: str | None = None, only: list[str] | None = None) -> tuple[Path, Path]:
    """→ (из какой копии, куда отложена прежняя база). Без имени — последняя исправная копия, повреждённые пропускаются."""
    here = [p for p in copies() if name in (None, p.name)]
    if not here:
        raise FileNotFoundError(f"копии {name or ''} нет в {folder()}".replace("  ", " "))
    why = None
    for copy in reversed(here):
        todo = {n: p for n, p in bases().items() if (copy / f"{n}.gz").exists() and (only is None or n in only)}
        fresh = {n: p.with_name(p.name + ".restore") for n, p in todo.items()}
        try:
            for n, tmp in fresh.items():
                tmp.parent.mkdir(parents=True, exist_ok=True)
                tmp.unlink(missing_ok=True)
                with gzip.open(copy / f"{n}.gz") as z, tmp.open("wb") as f:
                    shutil.copyfileobj(z, f, 1 << 20)
                check(tmp)
        except (Damaged, OSError, EOFError) as e:  # подставляем базу, только когда вся копия проверена
            for tmp in fresh.values():
                tmp.unlink(missing_ok=True)
            why = e
            continue
        if not todo or only and set(only) - set(todo):
            continue
        aside = config.STATE / time.strftime("replaced-%Y-%m-%d_%H%M%S")
        aside.mkdir(parents=True, mode=0o700)
        for n, p in todo.items():
            for tail in ("", "-wal", "-shm"):  # журнал от старой базы испортил бы новую
                old = p.with_name(p.name + tail)
                if old.exists():
                    shutil.move(old, aside / old.name)
            fresh[n].replace(p)
        return copy, aside
    raise Damaged(f"исправной копии нет: {why or 'в них нет нужной базы'}")


def main(args: list[str]) -> None:
    if args[:1] == ["restore"] and len(args) <= 2:
        lock = db.hold(alone=True)
        if not lock:
            sys.exit("Сервис работает. Остановите его и повторите: восстановление поверх живой базы её испортит")
        with lock:
            try:
                copy, aside = restore(*args[1:])
            except (Damaged, FileNotFoundError) as e:
                sys.exit(str(e))
        print(f"Восстановлено из {copy.name}. Прежняя база: {aside}\nЗапустите сервис: звонки после этой копии он снова заберёт из CRM.")
    elif args == ["list"]:
        for p in copies():
            print(p.name, f"звонков {info(p).get('calls', '?')}, {sum(f.stat().st_size for f in p.iterdir()) / 1e6:.1f} МБ")
        print("папка:", folder())
    elif not args:
        print("готово:", save())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

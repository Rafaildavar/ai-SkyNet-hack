"""Исходящие адреса и подпись. Ссылка на запись приходит извне, поэтому скачиваем только с разрешённых узлов:
иначе через поле audio_url сервис можно заставить ходить по внутренней сети."""
import hashlib
import hmac
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import config

MAX_AUDIO = int(config.env("SIGNAL_MAX_AUDIO_MB", "200")) * 1024 * 1024


class Refused(ValueError):
    """Адрес или файл не разрешён, повторять бесполезно."""


def origin(url: str) -> tuple:
    u = urlsplit(url)
    return u.scheme, u.hostname, u.port or {"http": 80, "https": 443}.get(u.scheme)


def allowed_origins(crm: dict | None) -> set:
    extra = [x.strip() for x in config.env("SIGNAL_AUDIO_ORIGINS", "").split(",") if x.strip()]
    return {origin(x) for x in extra + ([crm["base_url"]] if crm else [])}


def download(url: str, dest: Path, crm: dict | None) -> str:
    """Скачивает запись, возвращает sha256. Переадресации не выполняем: они обходят список узлов."""
    if origin(url) not in allowed_origins(crm):
        raise Refused("узел записи не в списке SIGNAL_AUDIO_ORIGINS")
    from .crm import headers
    # токен CRM отдаём только самой CRM
    hd = headers(crm) if crm and origin(url) == origin(crm["base_url"]) else {}
    h, size, tmp = hashlib.sha256(), 0, dest.with_suffix(".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.stream("GET", url, headers=hd, timeout=60, follow_redirects=False) as r:
            if r.status_code != 200:
                raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
            with open(tmp, "wb") as f:
                for b in r.iter_bytes():
                    size += len(b)
                    if size > MAX_AUDIO:
                        raise Refused("запись больше допустимого размера")
                    h.update(b)
                    f.write(b)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return h.hexdigest()


def sign(secret: str, body: bytes, ts: int | None = None) -> dict:
    """Подпись исходящих событий: HMAC-SHA256 от «время.тело». Время в подписи не даёт повторить старое событие."""
    ts = ts or int(time.time())
    return {"X-Signal-Timestamp": str(ts), "X-Signal-Signature": "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()}

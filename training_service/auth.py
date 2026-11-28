"""Вход сотрудников по логину и паролю. Учётки — task04/data/accounts.json (пароли хранятся как PBKDF2-хэш).
Должность берётся из учётки, а не выбирается в интерфейсе: от неё зависят права и оформление."""
import hashlib
import hmac
import json
import secrets
from pathlib import Path

ACCOUNTS = Path(__file__).resolve().parents[1] / "task04" / "data" / "accounts.json"  # общие учётки с рабочим местом руководителя
TITLES = {"supervisor": "Супервайзер", "rop": "Руководитель отдела продаж", "manager": "Менеджер по продажам"}
_sessions: dict[str, dict] = {}


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(8)
    return f"{salt}${hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 120_000).hex()}"


def public(acc: dict) -> dict:
    return {k: acc.get(k) for k in ("login", "name", "role", "dept", "person")} | {"title": TITLES.get(acc["role"], acc["role"])}


def login(name: str, password: str) -> tuple[str, dict] | None:
    accounts = json.loads(ACCOUNTS.read_text("utf-8"))
    acc = next((a for a in accounts if a["login"] == str(name).strip().lower()), None)
    if not acc:
        hash_password(password)  # то же время ответа, что и для существующего логина
        return None
    salt, _ = acc["password"].split("$", 1)
    if not hmac.compare_digest(hash_password(str(password), salt), acc["password"]):
        return None
    token = secrets.token_urlsafe(24)
    _sessions[token] = public(acc)
    return token, _sessions[token]


def login_code(code: str) -> tuple[str, dict] | None:
    """Личный код сотрудника для входа в Академию: без логина, только для менеджеров."""
    code = str(code).strip()
    for acc in json.loads(ACCOUNTS.read_text("utf-8")):
        if acc.get("code"):
            salt, _ = acc["code"].split("$", 1)
            if hmac.compare_digest(hash_password(code, salt), acc["code"]):
                token = secrets.token_urlsafe(24)
                _sessions[token] = public(acc)
                return token, _sessions[token]
    return None


def user(headers) -> dict | None:
    token = (headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    return _sessions.get(token)


def logout(headers) -> None:
    _sessions.pop((headers.get("Authorization") or "").removeprefix("Bearer ").strip(), None)

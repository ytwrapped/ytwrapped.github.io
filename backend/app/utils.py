from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

YEAR = 2026
MAX_HANDLE_LEN = 100

_HANDLE_RE = re.compile(r"^[\w.\-]{1,100}$", re.UNICODE)
_CHANNEL_ID_RE = re.compile(r"^UC[\w-]{20,30}$")


class InvalidHandle(ValueError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def day_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).date().isoformat()


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def age_seconds(value: str | None) -> float | None:
    dt = parse_dt(value)
    if not dt:
        return None
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())


def normalize_input(raw: str) -> tuple[str, str, str]:
    """Возвращает (kind, value, handle_norm). kind: handle | id.

    Никаких сетевых запросов: только разбор строки. Ссылки на сторонние
    домены отклоняются, чтобы исключить SSRF.
    """
    text = (raw or "").strip()
    if not text:
        raise InvalidHandle("Введи хэндл канала или ссылку.")
    if len(text) > 300:
        raise InvalidHandle("Слишком длинная ссылка или хэндл.")

    value = text
    if "://" in text or text.lower().startswith(("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")):
        target = text if "://" in text else "https://" + text
        parsed = urlparse(target)
        host = (parsed.netloc or "").lower().split("@")[-1].split(":")[0]
        if host not in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
            raise InvalidHandle("Нужна ссылка именно на YouTube-канал.")
        path = parsed.path.strip("/")
        if not path:
            qs = parse_qs(parsed.query)
            if "channel_id" in qs:
                value = qs["channel_id"][0]
            else:
                raise InvalidHandle("В ссылке нет хэндла канала.")
        else:
            parts = [p for p in path.split("/") if p]
            if parts[0] == "channel" and len(parts) > 1:
                value = parts[1]
            elif parts[0].startswith("@"):
                value = parts[0]
            elif parts[0] in {"c", "user"} and len(parts) > 1:
                value = parts[1]
            else:
                value = parts[0]
        value = value.strip().strip("/")

    value = unicodedata.normalize("NFC", value).strip()
    value = value.lstrip("@").strip()

    if _CHANNEL_ID_RE.fullmatch(value) and not text.startswith("@"):
        return "id", value, "id:" + value.casefold()

    if not _HANDLE_RE.fullmatch(value):
        raise InvalidHandle("Хэндл может содержать буквы, цифры, точку, дефис и подчёркивание.")
    norm = value.casefold()
    return "handle", value, norm


def safe_handle(value: str) -> str:
    value = unicodedata.normalize("NFC", value or "").strip().lstrip("@")
    if not _HANDLE_RE.fullmatch(value):
        raise InvalidHandle("Некорректный хэндл.")
    return value


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def clean_meta(meta: dict | None) -> dict:
    """Убирает из метаданных всё, что похоже на секрет или содержимое CSV."""
    if not meta:
        return {}
    banned = ("password", "passwd", "token", "secret", "api_key", "apikey", "csv", "content", "payload")
    out: dict = {}
    for key, value in list(meta.items())[:20]:
        k = str(key)[:60]
        if any(b in k.lower() for b in banned):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            if isinstance(value, str):
                value = value[:200]
            out[k] = value
        elif isinstance(value, list):
            out[k] = [str(x)[:80] for x in value[:30]]
        elif isinstance(value, dict):
            nested = {}
            for nk, nv in list(value.items())[:10]:
                if any(b in str(nk).lower() for b in banned):
                    continue
                if isinstance(nv, (str, int, float, bool)) or nv is None:
                    nested[str(nk)[:60]] = str(nv)[:160] if isinstance(nv, str) else nv
            out[k] = nested
    try:
        return json.loads(json.dumps(out, ensure_ascii=False))
    except Exception:
        return {}


def human_int(value: int, one: str, few: str, many: str) -> str:
    n = abs(int(value)) % 100
    k = n % 10
    if n > 10 and n < 20:
        return many
    if k > 1 and k < 5:
        return few
    if k == 1:
        return one
    return many

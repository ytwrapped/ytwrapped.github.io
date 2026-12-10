from __future__ import annotations

import hashlib
from typing import Any

from .config import Settings
from .db import Database
from .utils import clean_meta, now_iso

ALLOWED_EVENT_TYPES = {
    "recap_request",
    "generation_start",
    "generation_ok",
    "generation_error",
    "recap_open",
    "cache_hit",
    "csv_import_ok",
    "csv_import_error",
    "youtube_error",
    "quota_exceeded",
    "recap_update",
    "recap_delete",
    "cache_clear",
    "admin_login",
    "admin_login_failed",
    "settings_change",
    "backend_start",
    "backend_stop",
    "import_saved",
    "import_delete",
    "backup_created",
    "backup_error",
    "queue_full",
    "rate_limited",
}

LEVELS = {"info", "warn", "error"}


def hash_ip(ip: str, settings: Settings) -> str:
    return hashlib.sha256((settings.ip_hash_salt + "|" + (ip or "")).encode("utf-8")).hexdigest()[:20]


def log_event(
    db: Database,
    settings: Settings,
    type_: str,
    level: str = "info",
    cid: str | None = None,
    handle: str | None = None,
    ip: str | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    if type_ not in ALLOWED_EVENT_TYPES:
        type_ = "generation_error"
    if level not in LEVELS:
        level = "info"
    db.run(
        "INSERT INTO events(ts, level, type, cid, handle, ip_hash, meta_json) VALUES(?,?,?,?,?,?,?)",
        (
            now_iso(),
            level,
            type_,
            (cid or None),
            (handle or None)[:120] if handle else None,
            hash_ip(ip or "", settings) if ip else None,
            db.json(clean_meta(meta)),
        ),
    )

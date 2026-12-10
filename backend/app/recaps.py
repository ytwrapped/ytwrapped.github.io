from __future__ import annotations

import copy
import secrets
import uuid
from datetime import timedelta
from typing import Any

from .db import Database
from .errors import NotFound
from .settings_service import RuntimeSettings
from .utils import now_iso, parse_dt, sha256

ALLOWED_METRICS = {"views", "hours", "subs"}


class RecapStore:
    def __init__(self, db: Database, runtime: RuntimeSettings):
        self.db = db
        self.runtime = runtime

    # ---------- поиск ----------
    def resolve_cid(self, handle_norm: str) -> str | None:
        row = self.db.one("SELECT cid FROM handle_aliases WHERE handle_norm=?", (handle_norm,))
        if row:
            return row["cid"]
        row = self.db.one(
            "SELECT cid FROM channels WHERE handle_norm=? ORDER BY updated_at DESC LIMIT 1",
            (handle_norm,),
        )
        return row["cid"] if row else None

    def channel(self, cid: str) -> dict | None:
        row = self.db.one("SELECT * FROM channels WHERE cid=?", (cid,))
        return dict(row) if row else None

    def recap_row(self, cid: str) -> dict | None:
        row = self.db.one("SELECT * FROM recaps WHERE cid=?", (cid,))
        return dict(row) if row else None

    def payload(self, cid: str) -> dict | None:
        row = self.recap_row(cid)
        if not row:
            return None
        data = self.db.load_json(row["payload_json"], None)
        if not isinstance(data, dict):
            return None
        data.pop("csv", None)
        data.pop("private", None)
        return data

    def fresh(self, row: dict | None) -> bool:
        if not row:
            return False
        updated = parse_dt(row.get("updated_at") or row.get("data_as_of"))
        if not updated:
            return False
        ttl = max(1, min(self.runtime.int("cache_ttl_hours"), 720))
        return (parse_dt(now_iso()) - updated).total_seconds() < ttl * 3600

    def is_public(self, cid: str) -> bool:
        channel = self.channel(cid)
        return bool(channel and not channel["hidden"] and self.recap_row(cid))

    # ---------- открытия ----------
    def touch_open(self, cid: str) -> None:
        self.db.run(
            "UPDATE channels SET opens=opens+1, last_open_at=? WHERE cid=?",
            (now_iso(), cid),
        )

    # ---------- сохранение ----------
    def save(self, handle_norm: str, payload: dict, api_calls: int, generation_ms: int) -> None:
        cid = payload.get("cid")
        if not cid:
            raise ValueError("payload without cid")
        now = now_iso()
        handle = payload.get("handle") or ("@" + handle_norm)
        handle_n = handle.lstrip("@").casefold()
        raw = self.db.json(payload)
        size = len(raw.encode("utf-8"))
        data_as_of = ((payload.get("meta") or {}).get("data_as_of") or now)

        existing_channel = self.db.one("SELECT created_at, csv_used, csv_metrics, hidden FROM channels WHERE cid=?", (cid,))
        created_at = existing_channel["created_at"] if existing_channel else now
        csv_used = int(existing_channel["csv_used"]) if existing_channel else 0
        csv_metrics = existing_channel["csv_metrics"] if existing_channel else "[]"
        hidden = int(existing_channel["hidden"]) if existing_channel else 0

        self.db.run(
            "INSERT INTO channels(cid, handle, handle_norm, name, avatar, subs, created_at, updated_at, "
            "generation_requests, csv_used, csv_metrics, data_size, status, hidden, generation_ms, api_calls, error_count) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(cid) DO UPDATE SET handle=excluded.handle, handle_norm=excluded.handle_norm, "
            "name=excluded.name, avatar=excluded.avatar, subs=excluded.subs, updated_at=excluded.updated_at, "
            "data_size=excluded.data_size, status='ready', generation_ms=excluded.generation_ms, "
            "api_calls=excluded.api_calls, error_count=0",
            (
                cid,
                handle,
                handle_n,
                payload.get("name") or "Без названия",
                payload.get("avatar") or "",
                int(payload.get("subs") or 0),
                created_at,
                now,
                0,
                csv_used,
                csv_metrics,
                size,
                "ready",
                hidden,
                generation_ms,
                api_calls,
                0,
            ),
        )

        existing_recap = self.db.one("SELECT created_at FROM recaps WHERE cid=?", (cid,))
        recap_created = existing_recap["created_at"] if existing_recap else now
        self.db.run(
            "INSERT INTO recaps(cid, payload_json, data_as_of, created_at, updated_at, size_bytes, status) "
            "VALUES(?,?,?,?,?,?, 'ready') "
            "ON CONFLICT(cid) DO UPDATE SET payload_json=excluded.payload_json, data_as_of=excluded.data_as_of, "
            "updated_at=excluded.updated_at, size_bytes=excluded.size_bytes, status='ready'",
            (cid, raw, data_as_of, recap_created, now, size),
        )
        self.db.run(
            "INSERT INTO handle_aliases(handle_norm, cid, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(handle_norm) DO UPDATE SET cid=excluded.cid, updated_at=excluded.updated_at",
            (handle_n, cid, now),
        )
        self.db.run(
            "INSERT INTO handle_aliases(handle_norm, cid, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(handle_norm) DO UPDATE SET cid=excluded.cid, updated_at=excluded.updated_at",
            (handle_norm, cid, now),
        )

    def mark_error(self, cid: str | None) -> None:
        if not cid:
            return
        self.db.run(
            "UPDATE channels SET error_count=error_count+1, status='error' WHERE cid=?",
            (cid,),
        )

    # ---------- приватные расширенные версии ----------
    def create_private(self, cid: str, metrics: dict[str, int], metrics_present: list[str]) -> tuple[str, str, str]:
        public = self.payload(cid)
        if not public:
            raise NotFound("Сначала создай публичные итоги канала.")
        channel = self.channel(cid)
        clean: dict[str, int] = {}
        for key, value in metrics.items():
            if key in ALLOWED_METRICS and isinstance(value, int) and 0 < value <= 10**13:
                clean[key] = value
        if not clean:
            raise NotFound("Нет показателей для сохранения.")
        payload = copy.deepcopy(public)
        payload["csv"] = clean
        payload["private"] = True
        meta = payload.setdefault("meta", {})
        meta["extended"] = True
        meta["extended_at"] = now_iso()
        meta["extended_note"] = "Расширенные показатели импортированы из файла YouTube Studio. Это не подтверждённая YouTube публичная статистика."
        raw = self.db.json(payload)
        token = secrets.token_urlsafe(32)
        rec_id = uuid.uuid4().hex
        now = now_iso()
        self.db.run(
            "INSERT INTO private_recaps(id, cid, token_hash, payload_json, metrics_json, created_at, updated_at, size_bytes) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (rec_id, cid, sha256(token), raw, self.db.json(sorted(clean)), now, now, len(raw.encode("utf-8"))),
        )
        current = set(self.db.load_json(channel["csv_metrics"], []) if channel else [])
        current.update(clean)
        self.db.run(
            "UPDATE channels SET csv_used=1, csv_metrics=? WHERE cid=?",
            (self.db.json(sorted(current)), cid),
        )
        return token, rec_id, now

    def get_private(self, token: str) -> dict | None:
        if not token or len(token) > 200:
            return None
        row = self.db.one("SELECT * FROM private_recaps WHERE token_hash=? AND hidden=0", (sha256(token),))
        if not row:
            return None
        payload = self.db.load_json(row["payload_json"], None)
        if not isinstance(payload, dict):
            return None
        self.db.run(
            "UPDATE private_recaps SET opens=opens+1, last_open_at=? WHERE id=?",
            (now_iso(), row["id"]),
        )
        return {
            "recap": payload,
            "meta": {
                "id": row["id"],
                "created_at": row["created_at"],
                "opens": int(row["opens"]) + 1,
                "metrics": self.db.load_json(row["metrics_json"], []),
                "extended": True,
            },
        }

    def delete_private(self, token: str) -> bool:
        if not token:
            return False
        cur = self.db.run("DELETE FROM private_recaps WHERE token_hash=?", (sha256(token),))
        return cur.rowcount > 0

    def private_count(self, cid: str) -> int:
        row = self.db.one("SELECT COUNT(*) AS n FROM private_recaps WHERE cid=?", (cid,))
        return int(row["n"]) if row else 0

    # ---------- удаление и очистка ----------
    def delete_channel(self, cid: str) -> None:
        self.db.run("DELETE FROM private_recaps WHERE cid=?", (cid,))
        self.db.run("DELETE FROM recaps WHERE cid=?", (cid,))
        self.db.run("DELETE FROM handle_aliases WHERE cid=?", (cid,))
        self.db.run("DELETE FROM channels WHERE cid=?", (cid,))

    def clear_cache(self, cid: str) -> None:
        self.db.run("DELETE FROM recaps WHERE cid=?", (cid,))
        self.db.run("UPDATE channels SET status='stale' WHERE cid=?", (cid,))

    def cleanup(self) -> dict[str, int]:
        now = parse_dt(now_iso())
        ttl_cut = (now - timedelta(hours=max(1, min(self.runtime.int("cache_ttl_hours"), 720)))).isoformat(timespec="seconds")
        retention_cut = (now - timedelta(days=max(1, min(self.runtime.int("retention_days"), 30)))).isoformat(timespec="seconds")
        log_cut = (now - timedelta(days=max(1, self.runtime.int("log_retention_days")))).isoformat(timespec="seconds")
        stale = self.db.run("DELETE FROM recaps WHERE updated_at < ?", (ttl_cut,)).rowcount
        private = self.db.run("DELETE FROM private_recaps WHERE updated_at < ?", (retention_cut,)).rowcount
        events = self.db.run("DELETE FROM events WHERE ts < ?", (log_cut,)).rowcount
        sessions = self.db.run("DELETE FROM admin_sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),)).rowcount
        jobs = self.db.run(
            "DELETE FROM jobs WHERE status IN ('done','error') AND created_at < ?",
            ((now - timedelta(days=7)).isoformat(timespec="seconds"),),
        ).rowcount
        self.runtime.touch_cleanup()
        return {"stale_recaps": stale, "private_recaps": private, "events": events, "sessions": sessions, "jobs": jobs}

    def data_size(self) -> int:
        row = self.db.one("SELECT COALESCE(SUM(size_bytes),0) AS s FROM recaps")
        return int(row["s"] if row else 0)

    def public_url(self, handle: str) -> str:
        base = (self.runtime.get("public_site_url") or self.runtime.settings.public_site_url).rstrip("/")
        return f"{base}/{handle.lstrip('@')}"

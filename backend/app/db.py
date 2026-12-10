from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from .utils import now_iso


class Database:
    """Небольшая обёртка над sqlite3: WAL, один процесс, сериализованные записи."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def connect(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=10000")
        return self._conn

    def init(self, migrations_dir: Path) -> None:
        with self._lock:
            conn = self.connect()
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            scripts = sorted(Path(migrations_dir).glob("*.sql"))
            for idx, script in enumerate(scripts, start=1):
                if idx <= version:
                    continue
                conn.executescript(script.read_text(encoding="utf-8"))
                conn.execute(f"PRAGMA user_version={idx}")
                conn.commit()

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.connect().execute(sql, tuple(params)).fetchone()

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.connect().execute(sql, tuple(params)).fetchall())

    def run(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            conn = self.connect()
            cur = conn.execute(sql, tuple(params))
            conn.commit()
            return cur

    def executemany(self, sql: str, values: list[tuple]) -> None:
        with self._lock:
            conn = self.connect()
            conn.executemany(sql, values)
            conn.commit()

    def set_setting(self, key: str, value: str) -> None:
        self.run(
            "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, now_iso()),
        )

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def get_settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.all("SELECT key, value FROM settings")}

    @staticmethod
    def json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def load_json(value: str | None, default: Any) -> Any:
        if not value:
            return default
        try:
            return json.loads(value)
        except Exception:
            return default

    def size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            if p.exists():
                total += p.stat().st_size
        return total

    def backup(self, dest: Path) -> Path:
        """Согласованная копия через sqlite3 backup API (безопасно при WAL)."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            src = self.connect()
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            if tmp.exists():
                tmp.unlink()
            out = sqlite3.connect(str(tmp))
            try:
                src.backup(out)
                out.commit()
            finally:
                out.close()
            tmp.replace(dest)
        return dest

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

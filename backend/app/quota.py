from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo

    PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    PACIFIC = timezone(timedelta(hours=-8))

from .db import Database


def quota_day() -> str:
    return datetime.now(PACIFIC).date().isoformat()


def quota_reset_at() -> str:
    now = datetime.now(PACIFIC)
    nxt = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), PACIFIC)
    return nxt.isoformat(timespec="seconds")


class QuotaTracker:
    """Локальная оценка расхода квоты YouTube Data API.

    Google не отдаёт остаток квоты через API, поэтому это именно расчёт:
    единицы списываются по типам методов и хранятся в SQLite.
    """

    def __init__(self, db: Database, daily_limit: int = 10_000):
        self.db = db
        self.daily_limit = daily_limit
        self._day = quota_day()
        self._used = 0
        self._loaded = False

    def _load(self, day: str) -> int:
        row = self.db.one("SELECT COALESCE(SUM(units),0) AS u FROM api_usage WHERE day=?", (day,))
        return int(row["u"] if row else 0)

    def _rollover(self) -> None:
        today = quota_day()
        if today != self._day:
            self._day = today
            self._used = self._load(today)
            self._loaded = True
        elif not self._loaded:
            self._used = self._load(today)
            self._loaded = True

    @property
    def used(self) -> int:
        self._rollover()
        return self._used

    @property
    def remaining(self) -> int:
        return max(0, self.daily_limit - self.used)

    def check(self, units: int = 1) -> None:
        if self.remaining < units:
            from .errors import QuotaExceeded

            raise QuotaExceeded()

    def record(self, method: str, units: int, ok: bool = True) -> None:
        self._rollover()
        self._used += units
        self.db.run(
            "INSERT INTO api_usage(day, method, units, requests, errors) VALUES(?,?,?,?,?) "
            "ON CONFLICT(day, method) DO UPDATE SET "
            "units=units+excluded.units, requests=requests+excluded.requests, errors=errors+excluded.errors",
            (self._day, method, units, 1, 0 if ok else 1),
        )

    def today(self) -> dict:
        self._rollover()
        rows = self.db.all("SELECT method, units, requests, errors FROM api_usage WHERE day=? ORDER BY units DESC", (self._day,))
        return {
            "day": self._day,
            "used": self.used,
            "limit": self.daily_limit,
            "remaining": self.remaining,
            "reset_at": quota_reset_at(),
            "methods": [dict(r) for r in rows],
            "requests": sum(int(r["requests"]) for r in rows),
            "errors": sum(int(r["errors"]) for r in rows),
        }

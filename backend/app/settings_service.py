from __future__ import annotations

from typing import Any

from .config import Settings
from .db import Database
from .utils import now_iso

SECTION_LABELS: dict[str, str] = {
    "intro": "Начало года",
    "first-last": "Первый и последний ролик",
    "numbers": "Год в цифрах",
    "calendar": "Календарь публикаций",
    "rhythm": "Твой ритм",
    "top-videos": "Топ-10 роликов",
    "words": "Слова года",
    "viewers": "Самые активные зрители",
    "achievements": "Достижения",
    "author-type": "Тип автора",
    "records": "Рекорды",
    "next-year": "Что дальше",
    "poster": "Итоговая карточка",
}

DEFAULTS: dict[str, str] = {
    "maintenance": "0",
    "maintenance_message": "Идёт обновление сервиса. Итоги скоро вернутся.",
    "generation_enabled": "1",
    "recap_open_enabled": "1",
    "csv_enabled": "1",
    "max_parallel": "2",
    "max_queue": "20",
    "cache_ttl_hours": "24",
    "retention_days": "30",
    "log_retention_days": "30",
    "notice": "",
    "disabled_sections": "[]",
    "rate_generate_per_ip_hour": "12",
    "rate_import_per_ip_hour": "10",
    "rate_events_per_ip_hour": "60",
    "youtube_daily_quota": "10000",
    "public_site_url": "",
}


def seed(db: Database, settings: Settings) -> None:
    defaults = dict(DEFAULTS)
    defaults["max_parallel"] = str(settings.max_parallel)
    defaults["max_queue"] = str(settings.max_queue)
    defaults["cache_ttl_hours"] = str(settings.cache_ttl_hours)
    defaults["retention_days"] = str(min(settings.data_retention_days, 30))
    defaults["log_retention_days"] = str(settings.log_retention_days)
    defaults["youtube_daily_quota"] = str(settings.daily_quota)
    defaults["public_site_url"] = settings.public_site_url
    existing = db.get_settings()
    for key, value in defaults.items():
        if key not in existing:
            db.set_setting(key, value)


class RuntimeSettings:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    def all(self) -> dict[str, str]:
        values = dict(DEFAULTS)
        values.update(self.db.get_settings())
        return values

    def get(self, key: str) -> str:
        return self.db.get_setting(key, DEFAULTS.get(key, ""))

    def int(self, key: str) -> int:
        try:
            return int(self.get(key))
        except ValueError:
            return int(DEFAULTS.get(key, "0"))

    def bool(self, key: str) -> bool:
        return self.get(key).strip().lower() in {"1", "true", "yes", "on"}

    def sections(self) -> list[str]:
        raw = self.get("disabled_sections")
        try:
            import json

            data = json.loads(raw)
            if isinstance(data, list):
                return [x for x in data if x in SECTION_LABELS][:20]
        except Exception:
            pass
        return []

    def public(self) -> dict[str, Any]:
        return {
            "year": self.settings.year,
            "maintenance": {
                "enabled": self.bool("maintenance"),
                "message": self.get("maintenance_message")[:300],
            },
            "generation_enabled": self.bool("generation_enabled"),
            "recap_open_enabled": self.bool("recap_open_enabled"),
            "csv_enabled": self.bool("csv_enabled"),
            "disabled_sections": self.sections(),
            "notice": self.get("notice")[:500],
            "cache_ttl_hours": self.int("cache_ttl_hours"),
            "data_retention_days": min(self.int("retention_days"), 30),
            "site_url": self.get("public_site_url") or self.settings.public_site_url,
        }

    def update(self, changes: dict[str, Any]) -> dict[str, str]:
        allowed = {
            "maintenance",
            "maintenance_message",
            "generation_enabled",
            "recap_open_enabled",
            "csv_enabled",
            "max_parallel",
            "max_queue",
            "cache_ttl_hours",
            "retention_days",
            "log_retention_days",
            "notice",
            "disabled_sections",
            "rate_generate_per_ip_hour",
            "rate_import_per_ip_hour",
            "rate_events_per_ip_hour",
            "youtube_daily_quota",
            "public_site_url",
        }
        for key, value in changes.items():
            if key not in allowed:
                continue
            if isinstance(value, bool):
                text = "1" if value else "0"
            elif isinstance(value, list):
                import json

                text = json.dumps(value, ensure_ascii=False)
            elif value is None:
                continue
            else:
                text = str(value).strip()
            self.db.set_setting(key, text[:2000])
        return self.all()

    def touch_cleanup(self) -> None:
        self.db.set_setting("last_cleanup_at", now_iso())

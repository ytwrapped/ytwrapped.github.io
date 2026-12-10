from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # python-dotenv не обязателен в тестах
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:  # pragma: no cover
    pass

BASE_DIR = Path(__file__).resolve().parent.parent
YEAR = 2026


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "")
    values = [x.strip().rstrip("/") for x in raw.split(",") if x.strip()]
    site = os.getenv("PUBLIC_SITE_URL", "").strip().rstrip("/")
    if site:
        values.append(site)
    if os.getenv("ENV", "development") != "production":
        values += ["http://localhost:8899", "http://127.0.0.1:8899", "http://localhost:8000", "http://127.0.0.1:8000"]
    return sorted(set(values))


@dataclass
class Settings:
    env: str = "development"
    year: int = YEAR
    db_path: Path = BASE_DIR / "data" / "recap.sqlite3"
    migrations_dir: Path = BASE_DIR / "migrations"
    admin_dir: Path = BASE_DIR / "admin"
    log_dir: Path = BASE_DIR / "logs"
    backup_dir: Path = BASE_DIR / "backups"
    youtube_api_key: str = ""
    admin_password_hash: str = ""
    session_cookie_name: str = "recap_admin"
    cookie_secure: bool = False
    session_ttl_hours: int = 12
    public_site_url: str = "http://localhost:8899"
    public_api_url: str = "http://localhost:8000"
    allowed_origins: list[str] = field(default_factory=_origins)
    cache_ttl_hours: int = 24
    data_retention_days: int = 30
    log_retention_days: int = 30
    max_parallel: int = 2
    max_queue: int = 20
    daily_quota: int = 10_000
    ip_hash_salt: str = ""
    version: str = "1.0.0"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.getenv("ENV", "development").strip().lower()
        default_secure = env == "production"
        site = os.getenv("PUBLIC_SITE_URL", "http://localhost:8899").strip().rstrip("/")
        api = os.getenv("PUBLIC_API_URL", "http://localhost:8000").strip().rstrip("/")
        salt = os.getenv("IP_HASH_SALT", "").strip()
        if not salt:
            salt = "dev-only-salt-change-me"
        return cls(
            env=env,
            db_path=Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "recap.sqlite3"))),
            migrations_dir=Path(os.getenv("MIGRATIONS_DIR", str(BASE_DIR / "migrations"))),
            admin_dir=Path(os.getenv("ADMIN_DIR", str(BASE_DIR / "admin"))),
            log_dir=Path(os.getenv("LOG_DIR", str(BASE_DIR / "logs"))),
            backup_dir=Path(os.getenv("BACKUP_DIR", str(BASE_DIR / "backups"))),
            youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
            admin_password_hash=os.getenv("ADMIN_PASSWORD_HASH", "").strip(),
            session_cookie_name=os.getenv("SESSION_COOKIE_NAME", "recap_admin").strip() or "recap_admin",
            cookie_secure=_env_bool("COOKIE_SECURE", default_secure),
            session_ttl_hours=_env_int("SESSION_TTL_HOURS", 12),
            public_site_url=site,
            public_api_url=api,
            allowed_origins=_origins(),
            cache_ttl_hours=_env_int("CACHE_TTL_HOURS", 24),
            data_retention_days=min(_env_int("DATA_RETENTION_DAYS", 30), 30),
            log_retention_days=_env_int("LOG_RETENTION_DAYS", 30),
            max_parallel=max(1, _env_int("MAX_PARALLEL_GENERATIONS", 2)),
            max_queue=max(1, _env_int("MAX_QUEUE", 20)),
            daily_quota=max(100, _env_int("YOUTUBE_DAILY_QUOTA", 10_000)),
            ip_hash_salt=salt,
            version=os.getenv("APP_VERSION", "1.0.0"),
        )

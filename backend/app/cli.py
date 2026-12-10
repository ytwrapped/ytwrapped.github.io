from __future__ import annotations

import argparse
import getpass
import secrets

from .auth import hash_password
from .config import Settings
from .db import Database
from .settings_service import seed


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube Wrapped 2026 backend helper")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("hash-password", help="Сгенерировать Argon2id-хэш пароля администратора")
    sub.add_parser("init-db", help="Создать/обновить SQLite-схему")
    sub.add_parser("secret", help="Сгенерировать случайный секрет")
    args = parser.parse_args()

    if args.command == "hash-password":
        password = getpass.getpass("Новый пароль администратора: ")
        again = getpass.getpass("Повтори пароль: ")
        if password != again:
            raise SystemExit("Пароли не совпадают.")
        print(hash_password(password))
    elif args.command == "init-db":
        settings = Settings.from_env()
        db = Database(settings.db_path)
        db.init(settings.migrations_dir)
        seed(db, settings)
        print(f"База готова: {settings.db_path}")
    elif args.command == "secret":
        print(secrets.token_urlsafe(48))


if __name__ == "__main__":
    main()

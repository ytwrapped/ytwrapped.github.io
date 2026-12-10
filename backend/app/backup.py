from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from .db import Database


def main() -> None:
    parser = argparse.ArgumentParser(description="Безопасное резервное копирование SQLite (WAL)")
    parser.add_argument("database", help="Путь к recap.sqlite3")
    parser.add_argument("destination", nargs="?", help="Куда сохранить копию")
    args = parser.parse_args()
    db_path = Path(args.database)
    if not db_path.exists():
        print(f"База не найдена: {db_path}", file=sys.stderr)
        raise SystemExit(1)
    if args.destination:
        dest = Path(args.destination)
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        dest = db_path.parent / "backups" / f"recap-{stamp}.sqlite3"
    db = Database(db_path)
    db.backup(dest)
    db.close()
    print(dest)


if __name__ == "__main__":
    main()

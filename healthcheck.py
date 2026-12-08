"""Docker healthcheck — verifies configured bot database is accessible."""

from __future__ import annotations

import os
import sqlite3
import sys


def resolve_db_path() -> str:
    env_db = os.getenv("DB_PATH", "").strip()
    if env_db:
        return env_db
    return "/app/data/tarot.db" if os.path.isdir("/app/data") else "data/tarot.db"


def main() -> int:
    db_path = resolve_db_path()
    if not os.path.exists(db_path):
        print(f"healthcheck failed: database not found at {db_path}", file=sys.stderr)
        return 1

    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        try:
            con.execute("SELECT 1 FROM users LIMIT 1")
        finally:
            con.close()
        return 0
    except Exception as e:
        print(f"healthcheck failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

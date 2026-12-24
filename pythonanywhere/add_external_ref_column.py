"""One-time additive migration for qarzfy_admin.db.

Run only after creating and verifying a separate SQLite backup.
"""
import sqlite3
from pathlib import Path

DB_PATH = Path("/home/HasanJaylovov/mysite/qarzfy_admin.db")


def main() -> None:
    if not DB_PATH.is_file():
        raise SystemExit(f"Database not found: {DB_PATH}")

    connection = sqlite3.connect(DB_PATH, timeout=15)
    try:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(stores)").fetchall()
        }
        if "external_ref" not in columns:
            connection.execute("ALTER TABLE stores ADD COLUMN external_ref TEXT")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_stores_external_ref "
            "ON stores(external_ref) WHERE external_ref IS NOT NULL"
        )
        connection.commit()
        print("OK: external_ref column and unique partial index are ready.")
    finally:
        connection.close()


if __name__ == "__main__":
    main()

"""Apply db/migrations/*.sql, in order, to the database in DATABASE_URL_DIRECT.

Each file runs once, in its own transaction, and is recorded in schema_migrations.
Running the script again applies only what is new. See docs/neon-setup.md.
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"
_LOCK_ID = 7_301_966  # arbitrary: two runs at once wait for each other


class MigrationError(Exception):
    """A migration that must not be applied."""


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode()).hexdigest()


def migrate(url: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply the pending migrations and return their file names."""
    if "-pooler." in str(conninfo_to_dict(url).get("host", "")):
        # The lock below belongs to a session, which the pooler does not keep.
        raise MigrationError("use Neon's direct connection string, not the pooled one")
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise MigrationError(f"no migration found in {directory}")

    applied: list[str] = []
    with psycopg.connect(url, autocommit=True, connect_timeout=15) as conn:
        conn.execute("select pg_advisory_lock(%s)", (_LOCK_ID,))
        conn.execute(
            "create table if not exists schema_migrations ("
            "name text primary key, checksum text not null, "
            "applied_at timestamptz not null default now())"
        )
        done = dict(conn.execute("select name, checksum from schema_migrations").fetchall())
        missing = done.keys() - {file.name for file in files}
        if missing:
            raise MigrationError(f"applied but no longer in the repository: {sorted(missing)}")
        for file in files:
            # read_text turns CRLF into LF, so the checksum is the same on Windows.
            sql = file.read_text(encoding="utf-8")
            if file.name in done:
                if done[file.name] != _checksum(sql):
                    raise MigrationError(f"{file.name} was edited after it was applied")
                continue
            with conn.transaction():
                conn.execute(sql)
                conn.execute(
                    "insert into schema_migrations (name, checksum) values (%s, %s)",
                    (file.name, _checksum(sql)),
                )
            applied.append(file.name)
    return applied


def main() -> int:
    url = os.environ.get("DATABASE_URL_DIRECT", "").strip()
    if not url:
        print("DATABASE_URL_DIRECT is not set", file=sys.stderr)
        return 1
    try:
        applied = migrate(url)
    except (MigrationError, psycopg.Error) as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        return 1
    print("Applied: " + ", ".join(applied) if applied else "Nothing to apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Tests of db/migrations and scripts/migrate.py against a real Postgres."""
from __future__ import annotations

import psycopg
import pytest
from psycopg.types.json import Jsonb

from scripts import migrate as migrate_module
from scripts.migrate import MIGRATIONS_DIR, MigrationError, migrate

ALL_FILES = sorted(file.name for file in MIGRATIONS_DIR.glob("*.sql"))


def add_user(conn, email="a@example.com"):
    return conn.execute(
        'insert into "user" (name, email, "emailVerified") values (%s, %s, true) returning id',
        ("", email),
    ).fetchone()[0]


def add_simulation(conn, user_id, share_token=None) -> None:
    conn.execute(
        "insert into simulations (user_id, inputs, result, share_token) values (%s, %s, %s, %s)",
        (user_id, Jsonb({}), Jsonb({}), share_token),
    )


class TestRunner:
    def test_applies_every_file_once(self, empty_db):
        assert migrate(empty_db) == ALL_FILES
        assert migrate(empty_db) == []

    def test_failed_file_leaves_nothing_behind(self, empty_db, tmp_path):
        (tmp_path / "001_ok.sql").write_text("create table one (id int);")
        (tmp_path / "002_bad.sql").write_text("create table two (id int); select 1/0;")
        with pytest.raises(psycopg.errors.DivisionByZero):
            migrate(empty_db, tmp_path)
        with psycopg.connect(empty_db) as conn:
            assert conn.execute("select to_regclass('two')").fetchone()[0] is None
            names = conn.execute("select name from schema_migrations").fetchall()
        assert names == [("001_ok.sql",)]

    def test_edited_file_is_refused(self, empty_db, tmp_path):
        file = tmp_path / "001_a.sql"
        file.write_text("create table one (id int);")
        migrate(empty_db, tmp_path)
        file.write_text("create table one (id bigint);")
        with pytest.raises(MigrationError, match="edited"):
            migrate(empty_db, tmp_path)

    def test_line_endings_do_not_count_as_an_edit(self, empty_db, tmp_path):
        file = tmp_path / "001_a.sql"
        file.write_bytes(b"create table one (id int);\n")
        migrate(empty_db, tmp_path)
        file.write_bytes(b"create table one (id int);\r\n")
        assert migrate(empty_db, tmp_path) == []

    def test_removed_file_is_refused(self, empty_db, tmp_path):
        (tmp_path / "001_a.sql").write_text("select 1;")
        (tmp_path / "002_b.sql").write_text("select 1;")
        migrate(empty_db, tmp_path)
        (tmp_path / "001_a.sql").unlink()
        with pytest.raises(MigrationError, match="no longer"):
            migrate(empty_db, tmp_path)

    def test_pooled_url_is_refused(self):
        with pytest.raises(MigrationError, match="direct"):
            migrate("postgresql://u:p@ep-x-pooler.eu-central-1.aws.neon.tech/db")

    def test_empty_directory_is_refused(self, tmp_path):
        with pytest.raises(MigrationError, match="no migration"):
            migrate("postgresql://localhost/db", tmp_path)

    def test_missing_url_exits_with_an_error(self, monkeypatch, capsys):
        monkeypatch.delenv("DATABASE_URL_DIRECT", raising=False)
        assert migrate_module.main() == 1
        assert "DATABASE_URL_DIRECT" in capsys.readouterr().err


class TestSchema:
    def test_deleting_a_user_deletes_their_rows(self, db):
        user_id = add_user(db)
        add_simulation(db, user_id)
        db.execute("insert into user_preferences (user_id) values (%s)", (user_id,))
        db.execute('delete from "user" where id = %s', (user_id,))
        assert db.execute("select count(*) from simulations").fetchone()[0] == 0
        assert db.execute("select count(*) from user_preferences").fetchone()[0] == 0

    def test_rows_need_an_existing_user(self, db):
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            add_simulation(db, "00000000-0000-0000-0000-000000000000")

    def test_share_token_is_unique_but_optional(self, db):
        user_id = add_user(db)
        add_simulation(db, user_id)
        add_simulation(db, user_id)
        add_simulation(db, user_id, "token")
        with pytest.raises(psycopg.errors.UniqueViolation):
            add_simulation(db, user_id, "token")

    @pytest.mark.parametrize("rate", ["0", "1", "1.5", "-0.03", "3%", ""])
    def test_invalid_target_rate_is_refused(self, db, rate):
        user_id = add_user(db)
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute(
                "insert into rate_alerts (user_id, country, target_rate) values (%s, 'FR', %s)",
                (user_id, rate),
            )


class TestRoles:
    @pytest.mark.parametrize(
        ("role", "statement"),
        [
            ("credit_api", 'select id, email from "user"'),
            ("credit_api", "select * from simulations"),
            ("credit_api", "delete from rate_alerts"),
            ("credit_web", 'select * from "user"'),
            ("credit_web", 'select * from "jwks"'),
            ("credit_web", 'delete from "session"'),
        ],
    )
    def test_allowed(self, db, role, statement):
        db.execute(f"set role {role}")
        db.execute(statement)

    @pytest.mark.parametrize(
        ("role", "statement"),
        [
            ("credit_api", 'select * from "user"'),
            ("credit_api", 'delete from "user"'),
            ("credit_api", 'select * from "session"'),
            ("credit_api", 'select "privateKey" from "jwks"'),
            ("credit_api", "create table intruder (id int)"),
            ("credit_api", "delete from schema_migrations"),
            ("credit_web", "select * from simulations"),
            ("credit_web", "select * from api_keys"),
            ("credit_web", "create table intruder (id int)"),
        ],
    )
    def test_refused(self, db, role, statement):
        db.execute(f"set role {role}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(statement)

    def test_api_role_can_insert_rows_for_a_user(self, db):
        user_id = add_user(db)
        db.execute("set role credit_api")
        add_simulation(db, user_id)

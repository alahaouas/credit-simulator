"""Every SQL query of the API.

Rows come back as plain JSON types: ids as ``str`` and timestamps as ISO-8601 ``str`` in
UTC. There is no row level security, so each query on a user's data filters by
``user_id``; tests/db/test_repo.py checks that one user cannot reach another's rows.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

logger = logging.getLogger(__name__)

_CONNECT_TIMEOUT_SECONDS = 10
_SIMULATION_COLUMNS = (
    "id, user_id, created_at, inputs, result, schedule, "
    "name, tags, share_token, share_token_expires_at"
)
_META_COLUMNS = frozenset({"name", "tags"})

# Amounts are stored as text, sometimes in exponent form ("1E+5"), which is how Python
# prints some Decimals. Missing or non-numeric values count as 0.
_STATS_SQL = r"""
with per_row as (
  select
    case when result -> 'plan' ->> 'monthly_installment' ~ '^-?\d+(\.\d+)?([eE][+-]?\d+)?$'
      then (result -> 'plan' ->> 'monthly_installment')::numeric else 0 end as installment,
    case when result ->> 'loan_duration_months' ~ '^-?\d+$'
      then (result ->> 'loan_duration_months')::integer else 0 end as duration,
    case when result ->> 'loan_principal' ~ '^-?\d+(\.\d+)?([eE][+-]?\d+)?$'
      then (result ->> 'loan_principal')::numeric else 0 end as principal,
    case when result ->> 'down_payment' ~ '^-?\d+(\.\d+)?([eE][+-]?\d+)?$'
      then (result ->> 'down_payment')::numeric else 0 end as down_payment
  from simulations
  where user_id = %s
)
select
  count(*) as total_count,
  round(avg(installment), 2)::text as avg_monthly_installment,
  (sum(duration) / nullif(count(*), 0))::integer as avg_loan_duration_months,
  round(sum(principal), 2)::text as total_principal,
  round(avg(down_payment), 2)::text as avg_down_payment
from per_row
"""


def connect(url: str) -> psycopg.Connection:
    """Open a connection, trying twice: Neon can refuse the first one while it wakes up."""
    for last_try in (False, True):
        try:
            return psycopg.connect(
                url,
                autocommit=True,
                connect_timeout=_CONNECT_TIMEOUT_SECONDS,
                # Neon's pooler gives each transaction another server connection, where a
                # statement prepared earlier may not exist.
                prepare_threshold=None,
                row_factory=dict_row,
            )
        except psycopg.OperationalError:
            if last_try:
                raise
            logger.warning("database connection failed, trying once more")
    raise AssertionError("unreachable")  # pragma: no cover


def _plain(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if isinstance(value, UUID):
            value = str(value)
        elif isinstance(value, datetime):
            value = value.astimezone(UTC).isoformat()
        out[key] = value
    return out


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


class Repo:
    """Database access for one request.

    The connection opens at the first query, so a request that needs no data (an
    anonymous simulation) neither wakes the database nor depends on it.
    """

    def __init__(self, connect: Callable[[], psycopg.Connection]) -> None:
        self._connect = connect
        self._conn: psycopg.Connection | None = None

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _all(self, query, params: tuple = ()) -> list[dict]:
        if self._conn is None:
            self._conn = self._connect()
        cursor = self._conn.execute(query, params)
        return [_plain(row) for row in cursor.fetchall()] if cursor.description else []

    def _one(self, query, params: tuple = ()) -> dict | None:
        rows = self._all(query, params)
        return rows[0] if rows else None

    def check(self) -> None:
        """Raise unless the database answers and the API may read its tables."""
        self._all("select 1 from simulations limit 1")

    # ── Sign-in ──────────────────────────────────────────────────────────────

    def list_signing_keys(self) -> list[dict]:
        """Public keys of the tokens issued by Better Auth, which owns this table."""
        return self._all(
            'select "id", "publicKey" from "jwks" '
            'where "expiresAt" is null or "expiresAt" > now() - interval \'1 day\''
        )

    # ── Simulations ──────────────────────────────────────────────────────────

    def save_simulation(
        self, user_id: str, *, inputs: dict, result: dict, schedule: list | None
    ) -> None:
        self._all(
            "insert into simulations (user_id, inputs, result, schedule) values (%s, %s, %s, %s)",
            (user_id, Jsonb(inputs), Jsonb(result), None if schedule is None else Jsonb(schedule)),
        )

    def list_simulations(
        self, user_id: str, *, limit: int, search: str | None = None, before: str | None = None
    ) -> list[dict]:
        """Newest first. *search* matches part of the name, or a whole tag."""
        query = (
            "select id, created_at, inputs, result, name, tags, share_token, "
            "share_token_expires_at from simulations where user_id = %s"
        )
        params: list = [user_id]
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            query += " and (name ilike %s or %s::text = any(tags))"
            params += [f"%{escaped}%", search]
        if before:
            query += " and created_at < %s"
            params.append(before)
        query += " order by created_at desc limit %s"
        params.append(limit)
        return self._all(query, tuple(params))

    def get_simulation(self, user_id: str, sim_id: str) -> dict | None:
        if not _is_uuid(sim_id):
            return None
        return self._one(
            f"select {_SIMULATION_COLUMNS} from simulations where id = %s and user_id = %s",
            (sim_id, user_id),
        )

    def update_simulation_meta(self, user_id: str, sim_id: str, changes: dict) -> dict | None:
        """Set ``name`` and/or ``tags``, and return the updated row."""
        if not changes or not changes.keys() <= _META_COLUMNS:
            raise ValueError(f"cannot update columns {sorted(changes)}")
        if not _is_uuid(sim_id):
            return None
        assignments = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(column)) for column in changes
        )
        query = sql.SQL(
            "update simulations set {} where id = %s and user_id = %s returning "
            + _SIMULATION_COLUMNS
        ).format(assignments)
        return self._one(query, (*changes.values(), sim_id, user_id))

    def delete_simulation(self, user_id: str, sim_id: str) -> bool:
        if not _is_uuid(sim_id):
            return False
        return bool(
            self._one(
                "delete from simulations where id = %s and user_id = %s returning id",
                (sim_id, user_id),
            )
        )

    def simulation_stats(self, user_id: str) -> dict:
        """Totals and averages; every field but ``total_count`` is None without simulations."""
        row = self._one(_STATS_SQL, (user_id,))
        assert row is not None  # an aggregate always returns one row
        return row

    # ── Share links ──────────────────────────────────────────────────────────

    def set_share_token(
        self, user_id: str, sim_id: str, token: str | None, expires_at: str | None
    ) -> bool:
        if not _is_uuid(sim_id):
            return False
        return bool(
            self._one(
                "update simulations set share_token = %s, share_token_expires_at = %s "
                "where id = %s and user_id = %s returning id",
                (token, expires_at, sim_id, user_id),
            )
        )

    def find_shared_simulation(self, token: str) -> dict | None:
        """The simulation behind a share link, whoever owns it. The caller checks the expiry."""
        return self._one(
            "select id, created_at, name, result, share_token_expires_at "
            "from simulations where share_token = %s",
            (token,),
        )

    # ── Preferences ──────────────────────────────────────────────────────────

    def get_preferences(self, user_id: str) -> dict | None:
        return self._one(
            "select default_country, default_optimization_preference, currency_display "
            "from user_preferences where user_id = %s",
            (user_id,),
        )

    def save_preferences(
        self,
        user_id: str,
        *,
        default_country: str,
        default_optimization_preference: str,
        currency_display: str,
    ) -> None:
        self._all(
            "insert into user_preferences (user_id, default_country, "
            "default_optimization_preference, currency_display) values (%s, %s, %s, %s) "
            "on conflict (user_id) do update set "
            "default_country = excluded.default_country, "
            "default_optimization_preference = excluded.default_optimization_preference, "
            "currency_display = excluded.currency_display, updated_at = now()",
            (user_id, default_country, default_optimization_preference, currency_display),
        )

    # ── API keys ─────────────────────────────────────────────────────────────

    def use_api_key(self, key_hash: str) -> str | None:
        """Return the owner of the key and record its use, or None for an unknown key."""
        row = self._one(
            "update api_keys set last_used_at = now() where key_hash = %s returning user_id",
            (key_hash,),
        )
        return row["user_id"] if row else None

    def list_api_keys(self, user_id: str) -> list[dict]:
        return self._all(
            "select id, name, key_prefix, created_at, last_used_at from api_keys "
            "where user_id = %s order by created_at desc",
            (user_id,),
        )

    def count_api_keys(self, user_id: str) -> int:
        row = self._one("select count(*) as n from api_keys where user_id = %s", (user_id,))
        return row["n"] if row else 0

    def create_api_key(self, user_id: str, *, name: str, key_hash: str, key_prefix: str) -> dict:
        row = self._one(
            "insert into api_keys (user_id, name, key_hash, key_prefix) values (%s, %s, %s, %s) "
            "returning id, name, key_prefix, created_at",
            (user_id, name, key_hash, key_prefix),
        )
        assert row is not None  # insert ... returning gives the row, or raises
        return row

    def delete_api_key(self, user_id: str, key_id: str) -> bool:
        if not _is_uuid(key_id):
            return False
        return bool(
            self._one(
                "delete from api_keys where id = %s and user_id = %s returning id",
                (key_id, user_id),
            )
        )

    # ── Rate alerts ──────────────────────────────────────────────────────────

    def list_alerts(self, user_id: str) -> list[dict]:
        return self._all(
            "select id, country, target_rate, active, created_at, last_notified_at "
            "from rate_alerts where user_id = %s order by created_at desc",
            (user_id,),
        )

    def count_alerts(self, user_id: str) -> int:
        row = self._one("select count(*) as n from rate_alerts where user_id = %s", (user_id,))
        return row["n"] if row else 0

    def create_alert(self, user_id: str, *, country: str, target_rate: str) -> dict:
        row = self._one(
            "insert into rate_alerts (user_id, country, target_rate) values (%s, %s, %s) "
            "returning id, country, target_rate, active, created_at, last_notified_at",
            (user_id, country, target_rate),
        )
        assert row is not None  # insert ... returning gives the row, or raises
        return row

    def delete_alert(self, user_id: str, alert_id: str) -> bool:
        if not _is_uuid(alert_id):
            return False
        return bool(
            self._one(
                "delete from rate_alerts where id = %s and user_id = %s returning id",
                (alert_id, user_id),
            )
        )

    # ── Daily alert job (api/jobs/rate_alerts.py), for all users ─────────────

    def list_due_alerts(self, cooldown: timedelta) -> list[dict]:
        """Active alerts not notified during the *cooldown*, with their owner's address."""
        return self._all(
            "select a.id, a.country, a.target_rate, a.last_notified_at, u.email "
            'from rate_alerts a join "user" u on u.id = a.user_id '
            "where a.active and (a.last_notified_at is null or a.last_notified_at < now() - %s) "
            "order by a.created_at",
            (cooldown,),
        )

    def claim_alert(self, alert_id: str, cooldown: timedelta) -> bool:
        """Mark the alert as notified. False when another run did it first."""
        return bool(
            self._one(
                "update rate_alerts set last_notified_at = now() where id = %s and active "
                "and (last_notified_at is null or last_notified_at < now() - %s) returning id",
                (alert_id, cooldown),
            )
        )

    def release_alert(self, alert_id: str, last_notified_at: str | None) -> None:
        """Undo claim_alert after a failed email, so that the next run tries again."""
        self._all(
            "update rate_alerts set last_notified_at = %s where id = %s",
            (last_notified_at, alert_id),
        )

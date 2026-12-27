"""Tests of api/repo.py against a real Postgres, as the restricted ``credit_api`` role."""
from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from api.db import get_repo
from api.main import app
from api.repo import Repo, connect
from api.tokens import clear_keys
from tests.api.conftest import BASE, SIGNING_KEY_ROW, make_token

UNKNOWN_ID = "99999999-9999-9999-9999-999999999999"
RESULT = {
    "loan_duration_months": 240,
    "loan_principal": "268800.00",
    "down_payment": "60000.00",
    "plan": {"monthly_installment": "1500.00"},
}


@pytest.fixture
def repo(db, empty_db):
    def connect_as_api():
        conn = connect(empty_db)
        conn.execute("set role credit_api")
        return conn

    instance = Repo(connect_as_api)
    yield instance
    instance.close()


def _add_user(db, email: str) -> str:
    row = db.execute(
        'insert into "user" (name, email, "emailVerified") values (%s, %s, true) returning id',
        ("", email),
    ).fetchone()
    return str(row[0])


@pytest.fixture
def alice(db):
    return _add_user(db, "alice@example.com")


@pytest.fixture
def bob(db):
    return _add_user(db, "bob@example.com")


def save(repo, user_id, result=RESULT, **meta) -> str:
    """Save a simulation and return its id."""
    repo.save_simulation(user_id, inputs={"country": "FR"}, result=result, schedule=None)
    sim_id = repo.list_simulations(user_id, limit=1)[0]["id"]
    if meta:
        repo.update_simulation_meta(user_id, sim_id, meta)
    return sim_id


def test_check_reads_as_the_api_role(repo):
    repo.check()


def test_signing_keys_leave_out_the_long_expired(db, repo):
    for key_id, expires in (("1", "null"), ("2", "now() - interval '1 hour'"), ("3", "now() - interval '2 days'")):
        db.execute(
            'insert into "jwks" ("id", "publicKey", "privateKey", "createdAt", "expiresAt") '
            f"values (%s, 'public', 'secret', now(), {expires})",
            (UNKNOWN_ID[:-1] + key_id,),
        )
    rows = repo.list_signing_keys()
    assert {row["id"][-1] for row in rows} == {"1", "2"}
    assert all(row.keys() == {"id", "publicKey"} for row in rows)


class TestSimulations:
    def test_round_trip_gives_plain_json_types(self, repo, alice):
        schedule = [{"month": 1, "principal": "10.00"}]
        repo.save_simulation(alice, inputs={"a": "é"}, result=RESULT, schedule=schedule)
        listed = repo.list_simulations(alice, limit=10)
        row = repo.get_simulation(alice, listed[0]["id"])
        assert UUID(row["id"]) and row["user_id"] == alice
        assert datetime.fromisoformat(row["created_at"]).utcoffset() == timedelta(0)
        assert (row["inputs"], row["result"], row["schedule"]) == ({"a": "é"}, RESULT, schedule)
        assert (row["name"], row["tags"], row["share_token"]) == (None, [], None)
        assert "schedule" not in listed[0]

    def test_newest_first_and_pages_do_not_overlap(self, repo, alice):
        ids = [save(repo, alice) for _ in range(5)]
        first = repo.list_simulations(alice, limit=2)
        second = repo.list_simulations(alice, limit=10, before=first[-1]["created_at"])
        assert [row["id"] for row in first + second] == ids[::-1]

    @pytest.mark.parametrize(
        ("search", "expected"),
        [
            ("BRUSSELS", {"flat"}),       # part of the name, any case
            ("primary", {"flat"}),        # a whole tag
            ("prim", set()),              # not part of a tag
            ("two words", {"house"}),     # a tag with a space
            ("a_b", {"house"}),           # _ is not a wildcard
            ("100%", set()),              # nor is %
            ("\\", set()),
            ("x' or '1'='1", set()),
        ],
    )
    def test_search(self, repo, alice, search, expected):
        ids = {
            save(repo, alice, name="Brussels flat", tags=["primary"]): "flat",
            save(repo, alice, name="House a_b", tags=["two words"]): "house",
            save(repo, alice, name="axb 100 euros"): "other",
        }
        found = repo.list_simulations(alice, limit=10, search=search)
        assert {ids[row["id"]] for row in found} == expected

    def test_update_changes_only_the_given_columns(self, repo, alice):
        sim_id = save(repo, alice, name="old", tags=["t"])
        assert repo.update_simulation_meta(alice, sim_id, {"name": None})["tags"] == ["t"]
        updated = repo.update_simulation_meta(alice, sim_id, {"tags": []})
        assert (updated["name"], updated["tags"]) == (None, [])

    @pytest.mark.parametrize("changes", [{}, {"user_id": "x"}, {"name": "x", "result": {}}])
    def test_update_refuses_other_columns(self, repo, alice, changes):
        with pytest.raises(ValueError, match="cannot update"):
            repo.update_simulation_meta(alice, save(repo, alice), changes)

    def test_delete(self, repo, alice):
        sim_id = save(repo, alice)
        assert repo.delete_simulation(alice, sim_id) is True
        assert repo.delete_simulation(alice, sim_id) is False
        assert repo.get_simulation(alice, sim_id) is None


class TestStats:
    def test_no_simulations(self, repo, alice):
        assert repo.simulation_stats(alice) == {
            "total_count": 0,
            "avg_monthly_installment": None,
            "avg_loan_duration_months": None,
            "total_principal": None,
            "avg_down_payment": None,
        }

    def test_exact_totals_with_exponents_and_missing_values(self, repo, alice, bob):
        save(repo, alice)
        save(repo, alice, {**RESULT, "loan_principal": "1E+5", "loan_duration_months": 121})
        save(repo, alice, {"loan_principal": "abc", "plan": None})
        save(repo, bob)
        assert repo.simulation_stats(alice) == {
            "total_count": 3,
            "avg_monthly_installment": "1000.00",
            "avg_loan_duration_months": 120,
            "total_principal": "368800.00",
            "avg_down_payment": "40000.00",
        }


class TestShareLinks:
    def test_share_find_and_revoke(self, repo, alice):
        sim_id = save(repo, alice, name="shared")
        expires_at = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        assert repo.find_shared_simulation("tok") is None
        assert repo.set_share_token(alice, sim_id, "tok", expires_at) is True
        found = repo.find_shared_simulation("tok")
        assert found == {
            "id": sim_id,
            "created_at": found["created_at"],
            "name": "shared",
            "result": RESULT,
            "share_token_expires_at": expires_at,
        }
        assert repo.set_share_token(alice, sim_id, None, None) is True
        assert repo.find_shared_simulation("tok") is None


class TestPreferences:
    def test_insert_then_update(self, repo, alice):
        assert repo.get_preferences(alice) is None
        for country in ("FR", "DE"):
            preferences = {
                "default_country": country,
                "default_optimization_preference": "balanced",
                "currency_display": "code",
            }
            repo.save_preferences(alice, **preferences)
            assert repo.get_preferences(alice) == preferences


class TestApiKeys:
    def test_create_use_and_delete(self, repo, alice):
        created = repo.create_api_key(alice, name="ci", key_hash="hash", key_prefix="csim_ab")
        assert repo.list_api_keys(alice) == [{**created, "last_used_at": None}]
        assert repo.count_api_keys(alice) == 1
        assert repo.use_api_key("other") is None
        assert repo.use_api_key("hash") == alice
        assert repo.list_api_keys(alice)[0]["last_used_at"] is not None
        assert repo.delete_api_key(alice, created["id"]) is True
        assert repo.use_api_key("hash") is None


class TestAlerts:
    def test_create_list_and_delete(self, repo, alice):
        created = repo.create_alert(alice, country="FR", target_rate="0.0000001")
        assert created["target_rate"] == "0.0000001"
        assert (created["active"], created["last_notified_at"]) == (True, None)
        assert repo.list_alerts(alice) == [created]
        assert repo.count_alerts(alice) == 1
        assert repo.delete_alert(alice, created["id"]) is True
        assert repo.list_alerts(alice) == []


class TestDueAlerts:
    COOLDOWN = timedelta(days=7)

    @pytest.fixture
    def due(self, db, repo, alice):
        """An alert of Alice's, and a function that sets how long ago it was notified."""
        alert_id = repo.create_alert(alice, country="FR", target_rate="0.03")["id"]

        def notified(interval):
            db.execute(
                "update rate_alerts set last_notified_at = now() - %s::interval where id = %s",
                (interval, alert_id),
            )

        return alert_id, notified

    def test_lists_never_notified_and_past_the_cooldown(self, repo, due):
        alert_id, notified = due
        (row,) = repo.list_due_alerts(self.COOLDOWN)
        assert row == {
            "id": alert_id,
            "country": "FR",
            "target_rate": "0.03",
            "last_notified_at": None,
            "email": "alice@example.com",
        }
        notified("6 days")
        assert repo.list_due_alerts(self.COOLDOWN) == []
        notified("8 days")
        assert len(repo.list_due_alerts(self.COOLDOWN)) == 1

    def test_inactive_alerts_are_left_alone(self, db, repo, due):
        db.execute("update rate_alerts set active = false")
        assert repo.list_due_alerts(self.COOLDOWN) == []
        assert repo.claim_alert(due[0], self.COOLDOWN) is False

    def test_only_one_run_can_claim(self, repo, due):
        assert repo.claim_alert(due[0], self.COOLDOWN) is True
        assert repo.claim_alert(due[0], self.COOLDOWN) is False

    @pytest.mark.parametrize("interval", [None, "8 days"])
    def test_released_alert_is_due_again_as_before(self, repo, due, interval):
        alert_id, notified = due
        if interval:
            notified(interval)
        before = repo.list_due_alerts(self.COOLDOWN)
        repo.claim_alert(alert_id, self.COOLDOWN)
        repo.release_alert(alert_id, before[0]["last_notified_at"])
        assert repo.list_due_alerts(self.COOLDOWN) == before


class TestOwnership:
    """Bob must not see, change or delete anything of Alice's."""

    def test_every_method_taking_a_user_is_covered(self):
        takes_user = {
            name
            for name, method in inspect.getmembers(Repo, inspect.isfunction)
            if "user_id" in inspect.signature(method).parameters
        }
        creates_own_rows = {"save_simulation", "save_preferences", "create_api_key", "create_alert"}
        source = inspect.getsource(self.test_other_user_reaches_nothing)
        assert {name for name in takes_user - creates_own_rows if f"repo.{name}(bob" not in source} == set()

    def test_other_user_reaches_nothing(self, repo, alice, bob):
        sim_id = save(repo, alice, name="private")
        key_id = repo.create_api_key(alice, name="k", key_hash="h", key_prefix="p")["id"]
        alert_id = repo.create_alert(alice, country="FR", target_rate="0.03")["id"]
        repo.save_preferences(
            alice,
            default_country="FR",
            default_optimization_preference="balanced",
            currency_display="code",
        )
        before = repo.get_simulation(alice, sim_id)

        assert repo.list_simulations(bob, limit=10) == []
        assert repo.list_simulations(bob, limit=10, search="private") == []
        assert repo.get_simulation(bob, sim_id) is None
        assert repo.update_simulation_meta(bob, sim_id, {"name": "stolen"}) is None
        assert repo.delete_simulation(bob, sim_id) is False
        assert repo.simulation_stats(bob)["total_count"] == 0
        assert repo.set_share_token(bob, sim_id, "tok", None) is False
        assert repo.get_preferences(bob) is None
        assert repo.list_api_keys(bob) == []
        assert repo.count_api_keys(bob) == 0
        assert repo.delete_api_key(bob, key_id) is False
        assert repo.list_alerts(bob) == []
        assert repo.count_alerts(bob) == 0
        assert repo.delete_alert(bob, alert_id) is False

        assert repo.get_simulation(alice, sim_id) == before
        assert repo.count_api_keys(alice) == repo.count_alerts(alice) == 1


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "", "1; drop table simulations"])
def test_malformed_ids_match_nothing(repo, alice, bad_id):
    assert repo.get_simulation(alice, bad_id) is None
    assert repo.update_simulation_meta(alice, bad_id, {"name": "x"}) is None
    assert repo.delete_simulation(alice, bad_id) is False
    assert repo.set_share_token(alice, bad_id, "tok", None) is False
    assert repo.delete_api_key(alice, bad_id) is False
    assert repo.delete_alert(alice, bad_id) is False


def test_connection_opens_at_the_first_query_and_is_reused(empty_db):
    opened = []

    def counting_connect():
        opened.append(connect(empty_db))
        return opened[-1]

    repo = Repo(counting_connect)
    repo.close()  # nothing to close yet
    assert opened == []
    for _ in range(2):
        with pytest.raises(psycopg.errors.UndefinedTable):
            repo.count_alerts(UNKNOWN_ID)
    assert len(opened) == 1
    repo.close()
    assert opened[0].closed


class TestThroughTheApi:
    """The whole path of a signed-in user: route, repo, response model, database."""

    @pytest.fixture
    def client(self, db, repo, alice):
        db.execute(
            'insert into "jwks" ("id", "publicKey", "privateKey", "createdAt") '
            "values (%s, %s, 'unused', now())",
            (SIGNING_KEY_ROW["id"], SIGNING_KEY_ROW["publicKey"]),
        )
        clear_keys()
        app.dependency_overrides[get_repo] = lambda: repo
        yield TestClient(app, headers={"Authorization": f"Bearer {make_token(sub=alice)}"})
        app.dependency_overrides.clear()
        clear_keys()

    def test_history(self, client):
        saved = client.post("/api/simulate", json={**BASE, "include_schedule": True}).json()
        (item,) = client.get("/api/simulations").json()["items"]
        url = f"/api/simulations/{item['id']}"
        detail = client.get(url).json()
        assert detail["result"] == saved["result"]
        assert detail["schedule"] == saved["schedule"]
        assert client.patch(url, json={"name": "n", "tags": ["t"]}).json()["name"] == "n"
        assert len(client.get("/api/simulations?search=t").json()["items"]) == 1
        assert client.get("/api/simulations/stats").json()["total_count"] == 1

        token = client.post(f"{url}/share").json()["share_token"]
        assert client.post(f"{url}/share").json()["share_token"] == token
        assert client.get("/api/simulations").json()["items"][0]["share_token"] == token
        assert client.get(f"/api/share/{token}").json()["id"] == item["id"]
        assert client.delete(f"{url}/share").status_code == 204
        assert client.get(f"/api/share/{token}").status_code == 404

        assert client.get("/api/simulations/not-a-uuid").status_code == 404
        assert client.delete(url).status_code == 204
        assert client.get(url).status_code == 404

    def test_pages_follow_the_cursor(self, client, repo, alice):
        ids = [save(repo, alice) for _ in range(3)]
        first = client.get("/api/simulations?limit=2").json()
        second = client.get(
            "/api/simulations", params={"limit": 2, "cursor": first["next_cursor"]}
        ).json()
        assert [row["id"] for row in first["items"] + second["items"]] == ids[::-1]
        assert second["next_cursor"] is None

    def test_values_the_database_refuses_are_a_422(self, client, repo, alice):
        url = f"/api/simulations/{save(repo, alice)}"
        assert client.patch(url, json={"name": "a\u0000b"}).status_code == 422
        assert client.get("/api/share/a%00b").status_code == 422
        params = {"cursor": "9999-12-31T23:59:59-23:59"}
        assert client.get("/api/simulations", params=params).status_code == 422
        assert client.get("/api/simulations", params={"cursor": "2026-W01-1"}).status_code == 200

    def test_api_key_signs_in(self, client):
        key = client.post("/api/keys", json={"name": "ci"}).json()["key"]
        with_key = TestClient(app, headers={"X-Api-Key": key})
        (listed,) = with_key.get("/api/keys").json()
        assert listed["last_used_at"] is not None
        assert client.delete(f"/api/keys/{listed['id']}").status_code == 204
        assert with_key.get("/api/keys").status_code == 401

    def test_alerts_and_preferences(self, client):
        alert = client.post("/api/alerts", json={"country": "FR", "target_rate": "0.03"}).json()
        assert client.get("/api/alerts").json() == {"alerts": [alert]}
        assert client.delete(f"/api/alerts/{alert['id']}").status_code == 204
        assert client.get("/api/preferences").json()["default_country"] == "BE"
        client.put("/api/preferences", json={"default_country": "FR"})
        assert client.get("/api/preferences").json()["default_country"] == "FR"

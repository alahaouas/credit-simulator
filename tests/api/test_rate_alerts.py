"""Tests for the daily alert job, its endpoint and the SMTP mailer."""
from __future__ import annotations

import re
import smtplib
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api import mailer
from api.jobs import rate_alerts
from api.main import app
from credit_simulator.fetcher import FetchError

client = TestClient(app)
URL = "/api/internal/rate-alerts/run"
SECRET = {"x-cron-secret": "cron-secret"}
SMTP = {
    "SMTP_HOST": "smtp.example",
    "SMTP_USER": "user",
    "SMTP_PASSWORD": "password",
    "EMAIL_FROM": "Credit Simulator <no-reply@example.com>",
}


def alert(alert_id="a1", country="FR", target="0.0300", email="a@example.com", last=None) -> dict:
    return {
        "id": alert_id,
        "country": country,
        "target_rate": target,
        "last_notified_at": last,
        "email": email,
    }


@pytest.fixture
def configured(monkeypatch):
    for name, value in {**SMTP, "CRON_SECRET": "cron-secret"}.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def sent(monkeypatch):
    """Emails that would have been sent, as (address, subject, text)."""
    emails = []
    monkeypatch.setattr(rate_alerts, "send_email", lambda *email: emails.append(email))
    return emails


@pytest.fixture
def rates(monkeypatch):
    """Live rates by country; a missing one fails."""
    current = {"FR": Decimal("0.03")}

    def live_rate(country, *, allow_stale=True):
        assert allow_stale is False
        if country not in current:
            raise FetchError("source down")
        return current[country]

    monkeypatch.setattr(rate_alerts, "live_rate", live_rate)
    return current


class TestAccess:
    @pytest.mark.parametrize("headers", [{}, {"x-cron-secret": "wrong"}, {"x-cron-secret": "é"}])
    def test_wrong_secret_is_refused(self, configured, repo, headers):
        encoded = {name: value.encode() for name, value in headers.items()}
        assert client.post(URL, headers=encoded).status_code == 401
        repo.list_due_alerts.assert_not_called()

    @pytest.mark.parametrize("value", [None, "", "  "])
    def test_everybody_is_refused_without_a_configured_secret(self, monkeypatch, repo, value):
        monkeypatch.delenv("CRON_SECRET", raising=False)
        if value is not None:
            monkeypatch.setenv("CRON_SECRET", value)
        assert client.post(URL).status_code == 401
        assert client.post(URL, headers={"x-cron-secret": ""}).status_code == 401

    def test_missing_email_settings_are_an_error_and_claim_nothing(self, monkeypatch, configured, repo):
        monkeypatch.delenv("SMTP_PASSWORD")
        assert client.post(URL, headers=SECRET).status_code == 503
        repo.claim_alert.assert_not_called()

    def test_not_in_the_public_documentation(self):
        assert URL not in client.get("/api/openapi.json").json()["paths"]


class TestJob:
    @pytest.fixture(autouse=True)
    def _setup(self, configured, rates, repo):
        repo.claim_alert.return_value = True

    def run(self) -> dict:
        response = client.post(URL, headers=SECRET)
        assert response.status_code == 200
        return response.json()

    def test_emails_when_the_rate_is_at_or_below_the_target(self, repo, sent):
        repo.list_due_alerts.return_value = [
            alert("equal", target="0.03"),
            alert("above-target", target="0.0299999"),
            alert("below-target", target="0.035", email="b@example.com"),
        ]
        assert self.run() == {"checked": 3, "sent": 2, "failed": 0, "countries_without_rate": []}
        assert [email[0] for email in sent] == ["a@example.com", "b@example.com"]
        assert sent[1][1] == "Rate alert: FR mortgage rate is now 3.00%"
        assert "Your target: 3.50%" in sent[1][2]

    def test_no_alerts(self, repo, sent):
        repo.list_due_alerts.return_value = []
        assert self.run() == {"checked": 0, "sent": 0, "failed": 0, "countries_without_rate": []}

    def test_alert_taken_by_another_run_is_not_sent_again(self, repo, sent):
        repo.list_due_alerts.return_value = [alert()]
        repo.claim_alert.return_value = False
        assert self.run()["sent"] == 0
        assert sent == []

    def test_failed_email_is_released_and_does_not_stop_the_others(self, monkeypatch, repo, caplog):
        def send_email(to, subject, text):
            if to == "bad@example.com":
                raise smtplib.SMTPRecipientsRefused({to: (550, b"unknown")})

        monkeypatch.setattr(rate_alerts, "send_email", send_email)
        before = "2026-01-01T00:00:00+00:00"
        repo.list_due_alerts.return_value = [alert("bad", email="bad@example.com", last=before), alert("good")]
        result = self.run()
        assert (result["sent"], result["failed"]) == (1, 1)
        repo.release_alert.assert_called_once_with("bad", before)
        assert "bad@example.com" not in caplog.text

    def test_country_without_a_rate_is_reported_and_the_others_continue(self, repo, sent):
        repo.list_due_alerts.return_value = [alert("de", country="DE"), alert("fr")]
        result = self.run()
        assert (result["sent"], result["countries_without_rate"]) == (1, ["DE"])

    def test_stops_when_out_of_time(self, monkeypatch, repo, sent):
        monkeypatch.setattr(rate_alerts, "_TIME_BUDGET_SECONDS", -1)
        repo.list_due_alerts.return_value = [alert()]
        assert self.run()["sent"] == 0
        repo.claim_alert.assert_not_called()


class TestMailer:
    @pytest.fixture
    def smtp(self, monkeypatch):
        classes = {name: MagicMock() for name in ("SMTP", "SMTP_SSL")}
        for name, fake in classes.items():
            fake.return_value.__enter__.return_value = fake.return_value
            monkeypatch.setattr(mailer.smtplib, name, fake)
        return classes

    def test_port_465_is_encrypted_from_the_start(self, configured, smtp):
        mailer.send_email("a@example.com", "Subject", "Text")
        connection = smtp["SMTP_SSL"].return_value
        assert smtp["SMTP_SSL"].call_args.args == ("smtp.example", 465)
        connection.login.assert_called_once_with("user", "password")
        message = connection.send_message.call_args.args[0]
        assert (message["To"], message["From"]) == ("a@example.com", SMTP["EMAIL_FROM"])
        smtp["SMTP"].assert_not_called()

    def test_other_ports_are_encrypted_before_the_password_is_sent(self, monkeypatch, configured, smtp):
        monkeypatch.setenv("SMTP_PORT", "587")
        mailer.send_email("a@example.com", "Subject", "Text")
        calls = [call[0] for call in smtp["SMTP"].return_value.method_calls]
        assert calls.index("starttls") < calls.index("login") < calls.index("send_message")

    def test_line_break_in_a_header_is_refused(self, configured, smtp):
        with pytest.raises(ValueError, match="Header values"):
            mailer.send_email("a@example.com\nBcc: b@example.com", "Subject", "Text")


def test_workflow_calls_this_endpoint():
    workflow = Path(__file__).parents[2] / ".github" / "workflows" / "rate-alerts.yml"
    paths = re.findall(r"%/\}(/api/\S+)\"", workflow.read_text(encoding="utf-8"))
    assert paths == [URL]

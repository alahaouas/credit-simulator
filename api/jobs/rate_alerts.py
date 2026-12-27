"""Daily job: email the users whose target rate has been reached. See docs/rate-alerts.md."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

from credit_simulator.fetcher import FetchError

from ..mailer import send_email
from ..rate_cache import live_rate
from ..repo import Repo

logger = logging.getLogger(__name__)

# 7 days, less an hour: runs are a day apart but never to the second, and one that starts
# slightly early would otherwise wait another day.
COOLDOWN = timedelta(days=7) - timedelta(hours=1)
# Vercel stops a function after 300 s. What is left is done by the next run.
_TIME_BUDGET_SECONDS = 240


def _fetch(country: str) -> Decimal | None:
    try:
        # Not an old rate: the email says it is the current one.
        return live_rate(country, allow_stale=False)
    except FetchError as exc:
        logger.warning("no rate for %s: %s", country, exc)
        return None


def _percent(rate: Decimal) -> str:
    return f"{rate * 100:.2f}%"


def run(repo: Repo) -> dict:
    """Send the emails that are due and return the counts."""
    deadline = time.monotonic() + _TIME_BUDGET_SECONDS
    alerts = repo.list_due_alerts(COOLDOWN)
    countries = sorted({alert["country"] for alert in alerts})
    # In parallel: the ECB can take over 20 s to answer each request.
    with ThreadPoolExecutor(max_workers=max(1, len(countries))) as pool:
        rates = dict(zip(countries, pool.map(_fetch, countries), strict=True))

    sent = failed = 0
    for alert in alerts:
        rate, target = rates[alert["country"]], Decimal(alert["target_rate"])
        if rate is None or rate > target:
            continue
        if time.monotonic() > deadline:
            logger.warning("out of time, the other alerts wait for the next run")
            break
        # Claimed before sending: two runs at once must not email the same person twice.
        if not repo.claim_alert(alert["id"], COOLDOWN):
            continue
        try:
            send_email(
                alert["email"],
                f"Rate alert: {alert['country']} mortgage rate is now {_percent(rate)}",
                f"Your rate alert for {alert['country']} has been triggered.\n\n"
                f"Current rate: {_percent(rate)}\n"
                f"Your target: {_percent(target)}\n\n"
                "Sign in to Credit Simulator to run a new simulation with this rate, "
                "or to delete the alert.\n",
            )
            sent += 1
        except Exception as exc:
            # One address that fails must not stop the others. Type only: the message can
            # contain the address.
            logger.error("alert %s: email failed: %s", alert["id"], type(exc).__name__)
            failed += 1
            repo.release_alert(alert["id"], alert["last_notified_at"])
    return {
        "checked": len(alerts),
        "sent": sent,
        "failed": failed,
        "countries_without_rate": [country for country in countries if rates[country] is None],
    }

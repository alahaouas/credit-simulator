# Rate alerts

A user sets a country and a target rate on `/alerts`. Once a day, a job emails those whose target has been reached.

## How it runs

1. The workflow **Rate alerts** (`.github/workflows/rate-alerts.yml`) calls `POST /api/internal/rate-alerts/run` at 09:00 UTC, with the secret `CRON_SECRET` in the `x-cron-secret` header. It can also be started by hand from the Actions tab.
2. The API (`api/jobs/rate_alerts.py`) lists the active alerts that were not notified in the last 7 days, and gets the rate of each country from the [cache or the source](runtime-rates.md#live-rates-in-the-web-app).
3. When the rate is at or below the target, it marks the alert as notified, then sends the email. If the email fails, it puts the previous date back, so the next run tries again.

An old rate is never used: the email says that it is the current one. A country whose source does not answer waits for the next run.

## Result

```json
{"checked": 5, "sent": 2, "failed": 0, "countries_without_rate": []}
```

The workflow fails when `failed` is not 0, and shows a warning when a country has no rate. Its log is public, so the answer never contains an address; the API's own log has the ids of the alerts that failed.

| Answer | Cause |
|---|---|
| `401` | `CRON_SECRET` is missing in Vercel, or differs from the one in GitHub |
| `503` | The email settings or the database are missing, or the database does not answer |

## Rules to keep

- **Mark before sending.** Two runs at once would otherwise email the same person twice.
- **No retry in the workflow.** curl also retries a timeout, with the first run still going.

The settings are in [deployment.md](deployment.md).

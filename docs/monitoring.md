# Monitoring: being told when something is down

Two addresses for an uptime service (Hyperping, UptimeRobot or similar). They answer `GET` with `200` and `{"status": "ok"}`, or an error status.

| Address | Checks | How often |
|---|---|---|
| `/api/health` | The API runs. No database, no Redis | Every 5 minutes |
| `/api/health/database` | The database answers one small read. Also fails when Redis is down, because the route is rate limited | **Once an hour, not more** |

Also watch `/` every 5 minutes, for the website itself. Alert after two failures in a row, so that one slow start does not send an email.

## Why the database is checked only once an hour

After the move to Neon, the database stops after 5 minutes without a query. A check every 5 minutes would keep it running all month: about 180 compute hours at the smallest size, and the free plan has 100. Once an hour costs about 15.

The hourly read also keeps the current Supabase project active.

## What these checks do not cover

- Sign-in emails that do not arrive. After the move to Neon, `/api/auth/ok` says that the sign-in service runs, but not that emails leave.
- Wrong results with a `200` status, such as an old interest rate.

## Security

The answers never say why a check failed; the reason is in the Vercel logs. `/api/health/database` accepts 10 calls a minute per address.

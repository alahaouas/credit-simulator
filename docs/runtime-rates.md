# Runtime rate refresh — `credit-simulator rates`

Country mortgage rates are bundled with the package in `profiles.py` (see the
BE block dated **2026-05**). When market rates shift, you can override them at
runtime — without reinstalling or rebuilding the package — via the
`credit-simulator rates` subcommand group.

Overrides persist to the same `~/.credit_simulator/preferences.json` file the
interactive simulator already uses, so a subsequent simulator run automatically
picks them up via `preferences.apply_to_store`.

## Surface

```text
credit-simulator rates set    <COUNTRY> <FIELD> <VALUE>
credit-simulator rates show   [COUNTRY]
credit-simulator rates clear  <COUNTRY> [FIELD]
credit-simulator rates list
credit-simulator rates path
```

### Refreshable fields

| Field                     | Meaning                              |
|---------------------------|--------------------------------------|
| `annual_rate_average`     | Market-average annual interest rate  |
| `annual_rate_best`        | Best-profile annual interest rate    |
| `insurance_rate_average`  | Market-average annual insurance rate |
| `insurance_rate_best`     | Best-profile annual insurance rate   |

Regulatory fields (`purchase_tax_rate`, `max_debt_ratio`, `max_loan_duration_months`,
`min_down_payment_ratio`) are **not** refreshable via this command — they require
a code change.

### Validation

Set operations enforce the same invariants the interactive simulator does:

- `best ≤ average` for annual rates.
- `best ≤ average` for insurance rates.
- `COUNTRY` must be one of the supported country codes (see
  [docs/requirements.md](requirements.md#country-profiles)).

A value violating these is rejected with a non-zero exit code and an error
message; the persisted file is left unchanged.

## Examples

Refresh the Belgian best annual rate to 3.10%:

```pwsh
credit-simulator rates set BE annual_rate_best 0.0310
```

Inspect the effective rates after the override:

```pwsh
credit-simulator rates show BE
```

List every persisted override:

```pwsh
credit-simulator rates list
```

Clear a single field, or every override for a country:

```pwsh
credit-simulator rates clear BE annual_rate_best
credit-simulator rates clear BE
```

Locate the config file:

```pwsh
credit-simulator rates path
```

## Behavioural notes

- **Decimal format.** `VALUE` is parsed via `Decimal()`. Both `0.0310` and
  `0,0310` are accepted. Percent notation (`3.10%`) is **not** parsed; pass the
  raw decimal fraction.
- **Decimal precision.** Values round-trip exactly: `0.0320` stored is
  `Decimal("0.0320")` loaded.
- **Static fallback.** Clearing an override restores the bundled value for that
  field — there is no second-level fallback.
- **`last_updated_date`.** Currently reflects the bundled date only;
  `rates set` does **not** stamp a new date.  Future enhancement.
- **i18n.** The `rates` subcommands output English only; the interactive
  simulator remains EN/FR.

## Where this lives in the code

| File                              | Role                                     |
|-----------------------------------|------------------------------------------|
| [`src/credit_simulator/rate_cli.py`](../src/credit_simulator/rate_cli.py)        | Click subcommand group (`set`, `show`, `clear`, `list`, `path`) |
| [`src/credit_simulator/preferences.py`](../src/credit_simulator/preferences.py)  | `save_overrides_only()` writes the JSON; `apply_to_store()` restores it |
| [`src/credit_simulator/profiles.py`](../src/credit_simulator/profiles.py)        | `SessionProfileStore` enforces the `best ≤ average` invariant during `set` |
| [`tests/unit/test_rate_cli.py`](../tests/unit/test_rate_cli.py)                  | Unit tests for every subcommand          |

## Live rates in the web app

`POST /api/profiles/{country}/refresh` fetches the market average from the ECB (FR, DE, ES, IT, PT), the Bank of England (GB) or FRED (US). The sources publish weekly or monthly, so `api/rate_cache.py` caches the result:

- **Under 12 hours old:** served from the cache, without calling the source.
- **Source fails:** the last rate fetched within 7 days is returned; without one, the endpoint answers 422.
- **Where:** in the process, and in the rate limiter's Redis (`RATE_LIMIT_STORAGE_URL` or `REDIS_URL`) so that all serverless instances share it. If Redis fails, the source is called directly.

The ECB was measured taking 5 to 22 seconds to answer, so it gets its own timeout, `ECB_TIMEOUT_SECONDS` in `config.py` (3 s to connect, 35 s to read). Keep the total under `RATE_REFRESH_TIMEOUT_MS` in `web/lib/api.ts` (45 s). When a country moves to another series, bump `_KEY_PREFIX` so that old values are not reused.

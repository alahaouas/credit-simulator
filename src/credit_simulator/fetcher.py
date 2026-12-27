"""Online rate fetcher — ECB / Bank of England / FRED (§5.4).

Only fetches annual_rate for the 'average' quality.
All fetches are user-triggered (no background polling).
"""
from __future__ import annotations

import functools
import os
from decimal import Decimal, InvalidOperation

import requests

from .config import ECB_TIMEOUT_SECONDS as _ECB_TIMEOUT
from .config import FETCH_TIMEOUT_SECONDS as _TIMEOUT

# The Bank of England answers 403 to the default python-requests User-Agent.
_HEADERS = {"User-Agent": "mortgage-rate-fetcher/1.0"}

# ECB country codes that use the MIR series
# Note: BE is excluded — the ECB MIR endpoint for Belgium is unreliable;
# use the manually maintained static rate in profiles.py instead.
_ECB_COUNTRIES = frozenset({"FR", "DE", "ES", "IT", "PT"})

# All country codes that have an online live-rate source (ECB / BoE / FRED).
LIVE_RATE_COUNTRIES = _ECB_COUNTRIES | frozenset({"GB", "US"})


def has_live_source(country: str) -> bool:
    """Return True if *country* has a configured online rate fetcher."""
    return country.upper() in LIVE_RATE_COUNTRIES


# ECB Data Portal endpoint template
# Series: MIR.M.{CC}.B.A2C.P.R.A.2250.EUR.N
# monthly · country · new business · housing loans · initial rate fixation > 10y · annualised agreed rate · households · EUR
_ECB_URL = (
    "https://data-api.ecb.europa.eu/service/data/MIR/"
    "M.{cc}.B.A2C.P.R.A.2250.EUR.N"
    "?lastNObservations=1&format=jsondata"
)

# Bank of England — monthly quoted 5-year fixed residential mortgage rate (75% LTV)
_BOE_SERIES = "IUMBV42"

# FRED — 30-year fixed mortgage rate
_FRED_SERIES = "MORTGAGE30US"
_FRED_URL = "https://api.stlouisfed.org/fred/series/observations"


class FetchError(Exception):
    """Raised when an online rate fetch fails for any reason."""


@functools.cache
def fetch_rate(country: str) -> Decimal:
    """Fetch the latest average annual mortgage rate for *country*.

    Returns the rate as a Decimal fraction (e.g. 0.035 for 3.5%).
    Raises FetchError on any error (network, parsing, missing data).
    """
    code = country.upper()
    if code in _ECB_COUNTRIES:
        return _fetch_ecb(code)
    elif code == "GB":
        return _fetch_boe()
    elif code == "US":
        return _fetch_fred()
    else:
        raise FetchError(
            f"No online data source configured for country '{code}'. "
            "Please update the rate manually."
        )


def _fetch_ecb(country_code: str) -> Decimal:
    url = _ECB_URL.format(cc=country_code)
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=_ECB_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise FetchError(f"ECB API request failed: {exc}") from exc

    try:
        data = resp.json()
        # ECB JSON-stat-2 format: dataSets[0].series["0:0:0:0:0:0:0:0:0:0:0"].observations
        series = data["dataSets"][0]["series"]
        # There should be exactly one series key
        series_key = next(iter(series))
        observations = series[series_key]["observations"]
        # lastNObservations=1 → only one observation
        obs_key = next(iter(observations))
        value = observations[obs_key][0]  # annualised rate in percent
        if value is None:
            raise FetchError(f"ECB returned null value for {country_code}.")
        # ECB returns percentage (e.g. 3.5), convert to fraction
        rate = Decimal(str(value)) / Decimal("100")
        return rate
    except (KeyError, IndexError, StopIteration, TypeError) as exc:
        raise FetchError(f"Failed to parse ECB response for {country_code}: {exc}") from exc


def _fetch_boe() -> Decimal:
    """Fetch GB fixed-rate mortgage benchmark from Bank of England.

    Uses the BoE Statistics API (series IUMBV42 — 5-year fixed mortgage, 75% LTV).
    """
    url = (
        "https://www.bankofengland.co.uk/boeapps/database/_iadb-FromShowColumns.asp"
        f"?csv.x=yes&Datefrom=01/Jan/2024&Dateto=now&SeriesCodes={_BOE_SERIES}&CSVF=TN&UsingCodes=Y"
    )
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise FetchError(f"Bank of England API request failed: {exc}") from exc

    try:
        lines = resp.text.strip().splitlines()
        if len(lines) < 2:
            raise FetchError("No data returned from Bank of England.")
        # Locate the rate column by header name, not by position.
        header = [h.strip() for h in lines[0].split(",")]
        try:
            rate_col = header.index(_BOE_SERIES)
        except ValueError as err:
            raise FetchError(
                f"Expected column '{_BOE_SERIES}' not found in BoE CSV header: {header}"
            ) from err
        last_value = None
        for line in lines[1:]:
            parts = line.split(",")
            if len(parts) > rate_col and parts[rate_col].strip():
                last_value = parts[rate_col].strip()
        if last_value is None:
            raise FetchError("No data returned from Bank of England.")
        # BoE returns percentage
        rate = Decimal(last_value) / Decimal("100")
        return rate
    except FetchError:
        raise
    except (IndexError, ValueError, InvalidOperation) as exc:
        raise FetchError(f"Failed to parse Bank of England response: {exc}") from exc


def _fetch_fred() -> Decimal:
    """Fetch US 30-year fixed mortgage rate from FRED."""
    api_key = os.environ.get("FRED_API_KEY")
    if not api_key:
        raise FetchError(
            "FRED_API_KEY environment variable is not set. "
            "Get a free key at https://fred.stlouisfed.org/docs/api/api_key.html"
        )
    params = {
        "series_id": _FRED_SERIES,
        "api_key": api_key,
        "file_type": "json",
        "sort_order": "desc",
        "limit": 1,
    }
    try:
        resp = requests.get(_FRED_URL, params=params, timeout=_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException:
        # Use a generic error message and suppress the exception chain to avoid leaking the API key
        # which might be present in the original exception's URL.
        raise FetchError(
            "FRED API request failed. Please check your network connection and API key."
        ) from None

    try:
        data = resp.json()
        observations = data["observations"]
        if not observations:
            raise FetchError("FRED returned no observations.")
        value_str = observations[0]["value"]
        if value_str == ".":
            raise FetchError("FRED returned missing value ('.').")
        rate = Decimal(value_str) / Decimal("100")
        return rate
    except (KeyError, IndexError, ValueError, InvalidOperation) as exc:
        raise FetchError(f"Failed to parse FRED response: {exc}") from exc

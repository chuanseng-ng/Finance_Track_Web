"""User configuration, and conversion of other currencies to the home currency."""

from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path
from typing import Any

import requests
from flask import has_request_context, session

from setup.config import config_file_key, load_yaml_config
from setup.home_currency import home_currency
from setup.setup_db import read_db

logger = logging.getLogger(__name__)

# (connect, read) timeouts for the exchange-rate API, in seconds.
_HTTP_TIMEOUT = (3, 7)

# Rate cache: (currency, home currency) -> (rate, monotonic expiry).
RATE_CACHE_TTL_SECONDS = 6 * 60 * 60
_RATE_CACHE: dict[tuple[str, str], tuple[float, float]] = {}
_RATE_CACHE_LOCK = threading.Lock()

# Memoized get_api_url(): (config file key, url). Recomputed when the file's
# (mtime, size) changes, so a cached None is distinguishable from "not cached".
_API_URL_CACHE: tuple[tuple[int, int] | None, str | None] | None = None

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "cfg" / "user_config.yaml"

_DEFAULT_BUDGET_ALERT_THRESHOLD = 90.0

# schema_meta key of an account's own alert address.
ALERT_EMAIL_KEY = "alert_email"

# Active ISO 4217 currency codes (includes territorial codes from exchangerate-api)
ISO_4217_CODES = frozenset(
    {
        "AED",
        "AFN",
        "ALL",
        "AMD",
        "ANG",
        "AOA",
        "ARS",
        "AUD",
        "AWG",
        "AZN",
        "BAM",
        "BBD",
        "BDT",
        "BGN",
        "BHD",
        "BIF",
        "BMD",
        "BND",
        "BOB",
        "BRL",
        "BSD",
        "BTN",
        "BWP",
        "BYN",
        "BZD",
        "CAD",
        "CDF",
        "CHF",
        "CLP",
        "CNY",
        "COP",
        "CRC",
        "CUP",
        "CVE",
        "CZK",
        "DJF",
        "DKK",
        "DOP",
        "DZD",
        "EGP",
        "ERN",
        "ETB",
        "EUR",
        "FJD",
        "FKP",
        "FOK",
        "GBP",
        "GEL",
        "GGP",
        "GHS",
        "GIP",
        "GMD",
        "GNF",
        "GTQ",
        "GYD",
        "HKD",
        "HNL",
        "HTG",
        "HUF",
        "IDR",
        "ILS",
        "IMP",
        "INR",
        "IQD",
        "IRR",
        "ISK",
        "JEP",
        "JMD",
        "JOD",
        "JPY",
        "KES",
        "KGS",
        "KHR",
        "KID",
        "KMF",
        "KRW",
        "KWD",
        "KYD",
        "KZT",
        "LAK",
        "LBP",
        "LKR",
        "LRD",
        "LSL",
        "LYD",
        "MAD",
        "MDL",
        "MGA",
        "MKD",
        "MMK",
        "MNT",
        "MOP",
        "MRU",
        "MUR",
        "MVR",
        "MWK",
        "MXN",
        "MYR",
        "MZN",
        "NAD",
        "NGN",
        "NIO",
        "NOK",
        "NPR",
        "NZD",
        "OMR",
        "PAB",
        "PEN",
        "PGK",
        "PHP",
        "PKR",
        "PLN",
        "PYG",
        "QAR",
        "RON",
        "RSD",
        "RUB",
        "RWF",
        "SAR",
        "SBD",
        "SCR",
        "SDG",
        "SEK",
        "SGD",
        "SHP",
        "SLE",
        "SLL",
        "SOS",
        "SRD",
        "SSP",
        "STN",
        "SYP",
        "SZL",
        "THB",
        "TJS",
        "TMT",
        "TND",
        "TOP",
        "TRY",
        "TTD",
        "TVD",
        "TWD",
        "TZS",
        "UAH",
        "UGX",
        "USD",
        "UYU",
        "UZS",
        "VES",
        "VND",
        "VUV",
        "WST",
        "XAF",
        "XCD",
        "XDR",
        "XOF",
        "XPF",
        "YER",
        "ZAR",
        "ZMW",
        "ZWL",
    }
)


# Offered first in the currency drop-downs (the server accepts any ISO 4217
# code; an edit dialog adds a row's other code as an extra option).
COMMON_CURRENCIES: tuple[str, ...] = (
    "SGD",
    "USD",
    "EUR",
    "GBP",
    "JPY",
    "CNY",
    "HKD",
    "TWD",
    "KRW",
    "MYR",
    "THB",
    "IDR",
    "PHP",
    "VND",
    "INR",
    "AUD",
    "NZD",
    "CAD",
    "CHF",
)


def currency_choices() -> list[str]:
    """The codes the currency drop-downs offer: the home currency, then the rest."""
    home = home_currency()
    return [home, *(code for code in COMMON_CURRENCIES if code != home)]


def is_supported_currency(code: str) -> bool:
    """Return True if code is a recognised ISO 4217 currency code."""
    return bool(code) and code.upper() in ISO_4217_CODES


def _load_config() -> dict[str, Any]:
    """Return user_config.yaml as a dict (empty dict if absent).

    Cached on the file's (mtime, size), so edits are picked up without a restart.
    """
    return load_yaml_config(_CONFIG_PATH)


def cfg_setup() -> tuple[str | None, bool]:
    """Function to map yaml file's user-config to parameters"""
    config = _load_config()
    if not config:
        logger.info(
            "user_config.yaml not found: amounts are stored without currency conversion"
        )
        return None, True

    error_bypass = bool(config["error_bypass"])
    api_key_raw = config["api_key"]
    api_key = str(api_key_raw) if api_key_raw else None

    if api_key:
        return api_key, error_bypass
    if error_bypass:
        logger.warning(
            "No exchange-rate API key in user_config.yaml (create one at "
            "exchangerate-api.com; never commit it). error_bypass is enabled: "
            "amounts are stored without conversion."
        )
        return None, error_bypass
    raise ValueError("API Key is empty in user_config.yaml!")


def get_api_url(reload: bool = False) -> str | None:
    """Return the exchangerate-api base URL or None if no API key is configured.

    Memoized on user_config.yaml's (mtime, size): an edited file is picked up
    on the next call without a restart. ``reload=True`` forces a re-read.
    """
    global _API_URL_CACHE  # pylint: disable=global-statement
    key = config_file_key(_CONFIG_PATH)
    if _API_URL_CACHE is None or reload or _API_URL_CACHE[0] != key:
        api_key, _ = cfg_setup()
        url = (
            f"https://v6.exchangerate-api.com/v6/{api_key}/latest/" if api_key else None
        )
        _API_URL_CACHE = (key, url)
    return _API_URL_CACHE[1]


def get_budget_alert_threshold() -> float:
    """Return the budget-alert threshold percent (default 90, clamped to 1-100)."""
    raw = _load_config().get("budget_alert_threshold", _DEFAULT_BUDGET_ALERT_THRESHOLD)
    try:
        threshold = float(raw)
    except (TypeError, ValueError):
        return _DEFAULT_BUDGET_ALERT_THRESHOLD
    return min(max(threshold, 1.0), 100.0)


def email_available() -> bool:
    """True when the server can send email at all."""
    return bool(str(_load_config().get("smtp_host") or "").strip())


def alert_email() -> str:
    """The signed-in account's own alert address, or "" when it has set none."""
    with read_db() as conn:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = ?", (ALERT_EMAIL_KEY,)
        ).fetchone()
    return str(row[0]) if row else ""


def get_smtp_config() -> dict[str, Any] | None:
    """Return SMTP settings for email alerts, or None when email is not configured.

    Email is considered disabled unless both ``smtp_host`` and ``alert_email_to``
    are set in user_config.yaml. That address belongs to the configured logins:
    an account's alerts go to the address in its own settings, or nowhere.
    """
    config = _load_config()
    host = str(config.get("smtp_host") or "").strip()
    if has_request_context() and "account_id" in session:
        to_addr = alert_email()
    else:
        to_addr = str(config.get("alert_email_to") or "").strip()
    if not host or not to_addr:
        return None

    try:
        port = int(config.get("smtp_port") or 587)
    except (TypeError, ValueError):
        port = 587

    user = str(config.get("smtp_user") or "").strip()
    from_addr = str(config.get("smtp_from") or "").strip() or user or to_addr
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": str(config.get("smtp_password") or ""),
        "from_addr": from_addr,
        "to_addr": to_addr,
    }


# Use exchangerate-api.com for exchange rate data
def _get_home_rate(api_url: str, currency: str, home: str) -> float | None:
    """Return the cached or freshly fetched ``currency`` -> ``home`` rate, or None.

    Network failures are logged by exception class only: the API key is part
    of the URL path, so the URL (and any traceback quoting it) is never logged.
    """
    now = time.monotonic()
    with _RATE_CACHE_LOCK:
        cached = _RATE_CACHE.get((currency, home))
        if cached is not None and cached[1] > now:
            return cached[0]

    try:
        response = requests.get(api_url + currency, timeout=_HTTP_TIMEOUT)
    except requests.RequestException as exc:
        logger.warning("Currency conversion request failed: %s", type(exc).__name__)
        return None
    if response.status_code != 200:
        logger.warning(
            "Currency conversion returned HTTP %s for %s",
            response.status_code,
            currency,
        )
        return None
    try:
        rates = response.json().get("conversion_rates", {})
        rate = float(rates[home])
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.warning("Currency conversion response unusable: %s", type(exc).__name__)
        return None
    if not math.isfinite(rate) or rate <= 0:
        logger.warning("Currency conversion returned an invalid %s rate", home)
        return None

    with _RATE_CACHE_LOCK:
        _RATE_CACHE[(currency, home)] = (
            rate,
            time.monotonic() + RATE_CACHE_TTL_SECONDS,
        )
    return rate


def clear_rate_cache() -> None:
    """Drop all cached exchange rates (used by tests)."""
    with _RATE_CACHE_LOCK:
        _RATE_CACHE.clear()


def convert_to_sgd(
    api_url: str, cost: float | int | str, currency: str
) -> float | None:
    """Convert ``cost`` to the home currency, or return None if conversion fails.

    Rates are cached per currency for ``RATE_CACHE_TTL_SECONDS``.
    """
    currency = currency.upper()
    home = home_currency()
    if currency == home:
        return float(cost)
    rate = _get_home_rate(api_url, currency, home)
    if rate is None:
        return None
    return float(cost) * rate


def to_sgd(cost: float | int | str, currency: str) -> float | None:
    """Convert ``cost`` to the home currency, or pass it through without an API key.

    The single conversion path for every write route. Like the ``*_sgd`` columns,
    it is named after the default home currency. Without an API key the
    amount is taken as home currency (``error_bypass``). Returns None when a configured
    conversion fails; routes map that to a 502.
    """
    api_url = get_api_url()
    if not api_url:
        return float(cost)
    return convert_to_sgd(api_url, cost, currency)

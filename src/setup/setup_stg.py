"""Module to setup user configuration and convert other currencies to SGD"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests
import yaml

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "cfg" / "user_config.yaml"

_DEFAULT_BUDGET_ALERT_THRESHOLD = 90.0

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


def is_supported_currency(code: str) -> bool:
    """Return True if code is a recognised ISO 4217 currency code."""
    return bool(code) and code.upper() in ISO_4217_CODES


def _load_config() -> dict[str, Any]:
    """Read user_config.yaml and return it as a dict (empty dict if absent)."""
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
    except FileNotFoundError:
        return {}
    return config if isinstance(config, dict) else {}


def cfg_setup() -> tuple[str | None, bool]:
    """Function to map yaml file's user-config to parameters"""
    config = _load_config()
    if not config:
        print("user_config.yaml not found: defaulting to SGD (no currency conversion)")
        return None, True

    error_bypass = bool(config["error_bypass"])
    api_key_raw = config["api_key"]
    api_key = str(api_key_raw) if api_key_raw else None

    if not api_key:
        # TODO: Move messages to pop-up # pylint: disable=fixme
        print(
            "Create personal API key at exchangerate-api.com"
            " and input to user_config.yaml"
        )
        print("Do not upload personal API key!")
        if error_bypass:
            print("Error Bypass enabled: Defaulting to using SGD")
            return None, error_bypass
        else:
            raise ValueError("API Key is empty in user_config.yaml!")
    else:
        return api_key, error_bypass


def get_api_url() -> str | None:
    """Return the exchangerate-api base URL or None if no API key is configured."""
    api_key, _ = cfg_setup()
    if api_key:
        return f"https://v6.exchangerate-api.com/v6/{api_key}/latest/"
    return None


def get_budget_alert_threshold() -> float:
    """Return the budget-alert threshold percent (default 90, clamped to 1-100)."""
    raw = _load_config().get("budget_alert_threshold", _DEFAULT_BUDGET_ALERT_THRESHOLD)
    try:
        threshold = float(raw)
    except (TypeError, ValueError):
        return _DEFAULT_BUDGET_ALERT_THRESHOLD
    return min(max(threshold, 1.0), 100.0)


def get_smtp_config() -> dict[str, Any] | None:
    """Return SMTP settings for email alerts, or None when email is not configured.

    Email is considered disabled unless both ``smtp_host`` and ``alert_email_to``
    are set in user_config.yaml.
    """
    config = _load_config()
    host = str(config.get("smtp_host") or "").strip()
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
def convert_to_sgd(
    api_url: str, cost: float, currency: str
) -> float | None:  # pragma: no cover
    """Function to convert other currencies to SGD"""

    if currency == "SGD":
        return float(cost)

    curr_url = api_url + currency
    response = requests.get(curr_url, timeout=100)
    if response.status_code == 200:
        rates: dict[str, float] = response.json().get("conversion_rates", {})
        sgd_rate = rates.get("SGD")
        if sgd_rate:
            return float(cost) * sgd_rate

    return None

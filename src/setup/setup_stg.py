"""Module to setup user configuration and convert other currencies to SGD"""

from pathlib import Path

import requests
import yaml

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "cfg" / "user_config.yaml"


def cfg_setup():
    """Function to map yaml file's user-config to parameters"""
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
    except FileNotFoundError:
        print("user_config.yaml not found: defaulting to SGD (no currency conversion)")
        return None, True

    error_bypass = config["error_bypass"]
    api_key = config["api_key"]

    if not api_key:
        # TODO: Move messages to pop-up # pylint: disable=fixme
        print(
            "Create personal API key at exchangerate-api.com and input to user_config.yaml"
        )
        print("Do not upload personal API key!")
        if error_bypass:  # pylint: disable=no-else-return
            print("Error Bypass enabled: Defaulting to using SGD")
            return None, error_bypass
        else:
            raise ValueError("API Key is empty in user_config.yaml!")
    else:
        return api_key, error_bypass


def get_api_url():
    """Return the exchangerate-api base URL or None if no API key is configured."""
    api_key, _ = cfg_setup()
    if api_key:
        return f"https://v6.exchangerate-api.com/v6/{api_key}/latest/"
    return None


# Use exchangerate-api.com for exchange rate data
def convert_to_sgd(api_url, cost, currency):  # pragma: no cover
    """Function to convert other currencies to SGD"""

    if currency == "SGD":
        return cost

    curr_url = api_url + currency
    response = requests.get(curr_url, timeout=100)
    if response.status_code == 200:
        rates = response.json().get("conversion_rates", {})
        sgd_rate = rates.get("SGD")
        if sgd_rate:
            return float(cost) * sgd_rate

    return None

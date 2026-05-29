"""This module contains tests for the setup_stg module."""

from unittest.mock import mock_open, patch

import pytest

from setup.setup_stg import (
    cfg_setup,
    get_api_url,
    get_budget_alert_threshold,
    get_smtp_config,
)


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_cfg_setup_with_valid_api_key(mock_safe_load, mock_file):
    """Test cfg_setup with a valid API key."""
    mock_safe_load.return_value = {"error_bypass": False, "api_key": "valid_api_key"}
    api_key, error_bypass = cfg_setup()
    if api_key != "valid_api_key":
        error_msg = "API Key should be 'valid_api_key'!"  # pragma: no cover
        raise AssertionError(error_msg)
    if error_bypass is True:
        error_msg = "API Key should not be empty!"  # pragma: no cover
        raise AssertionError(error_msg)


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_cfg_setup_with_missing_api_key_and_error_bypass(mock_safe_load, mock_file):
    """Test cfg_setup with a missing API key and error_bypass enabled."""
    mock_safe_load.return_value = {"error_bypass": True, "api_key": ""}
    api_key, error_bypass = cfg_setup()
    if api_key is not None:
        error_msg = "API Key should be None!"  # pragma: no cover
        raise AssertionError(error_msg)
    if error_bypass is False:
        error_msg = "Error bypass should be True!"  # pragma: no cover
        raise AssertionError(error_msg)


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_cfg_setup_with_missing_api_key_and_no_error_bypass(mock_safe_load, mock_file):
    """Test cfg_setup with a missing API key and error_bypass disabled."""
    mock_safe_load.return_value = {"error_bypass": False, "api_key": ""}
    with pytest.raises(ValueError, match="API Key is empty in user_config.yaml!"):
        cfg_setup()


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_get_api_url_with_key(mock_safe_load, mock_file):
    """Test get_api_url returns a URL when an API key is configured."""
    mock_safe_load.return_value = {"error_bypass": False, "api_key": "testkey"}
    url = get_api_url()
    assert url == "https://v6.exchangerate-api.com/v6/testkey/latest/"


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_get_api_url_without_key(mock_safe_load, mock_file):
    """Test get_api_url returns None when no API key is configured."""
    mock_safe_load.return_value = {"error_bypass": True, "api_key": ""}
    url = get_api_url()
    assert url is None


@patch("builtins.open", side_effect=FileNotFoundError)
def test_cfg_setup_with_missing_config_file(mock_file):
    """Test cfg_setup falls back to SGD mode when user_config.yaml is absent."""
    api_key, error_bypass = cfg_setup()
    assert api_key is None
    assert error_bypass is True


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_budget_alert_threshold_from_config(mock_safe_load, mock_file):
    """get_budget_alert_threshold returns the configured value."""
    mock_safe_load.return_value = {"budget_alert_threshold": 75}
    assert get_budget_alert_threshold() == 75.0


@patch("builtins.open", side_effect=FileNotFoundError)
def test_budget_alert_threshold_default(mock_file):
    """get_budget_alert_threshold defaults to 90 when config is absent."""
    assert get_budget_alert_threshold() == 90.0


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_budget_alert_threshold_clamped(mock_safe_load, mock_file):
    """Out-of-range / invalid threshold values are clamped or defaulted."""
    mock_safe_load.return_value = {"budget_alert_threshold": 250}
    assert get_budget_alert_threshold() == 100.0
    mock_safe_load.return_value = {"budget_alert_threshold": "oops"}
    assert get_budget_alert_threshold() == 90.0


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_get_smtp_config_disabled(mock_safe_load, mock_file):
    """get_smtp_config returns None when host or recipient is missing."""
    mock_safe_load.return_value = {"smtp_host": "", "alert_email_to": "a@b.com"}
    assert get_smtp_config() is None
    mock_safe_load.return_value = {
        "smtp_host": "smtp.example.com",
        "alert_email_to": "",
    }
    assert get_smtp_config() is None


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_get_smtp_config_populated(mock_safe_load, mock_file):
    """get_smtp_config returns a settings dict when host + recipient are set."""
    mock_safe_load.return_value = {
        "smtp_host": "smtp.example.com",
        "smtp_port": 2525,
        "smtp_user": "user@example.com",
        "smtp_password": "secret",
        "smtp_from": "alerts@example.com",
        "alert_email_to": "me@example.com",
    }
    cfg = get_smtp_config()
    assert cfg is not None
    assert cfg["host"] == "smtp.example.com"
    assert cfg["port"] == 2525
    assert cfg["from_addr"] == "alerts@example.com"
    assert cfg["to_addr"] == "me@example.com"


@patch("builtins.open", new_callable=mock_open)
@patch("setup.setup_stg.yaml.safe_load")
def test_get_smtp_config_from_addr_fallback(mock_safe_load, mock_file):
    """from_addr falls back to the user, then the recipient, when unset."""
    mock_safe_load.return_value = {
        "smtp_host": "smtp.example.com",
        "smtp_user": "user@example.com",
        "alert_email_to": "me@example.com",
    }
    cfg = get_smtp_config()
    assert cfg is not None
    assert cfg["from_addr"] == "user@example.com"

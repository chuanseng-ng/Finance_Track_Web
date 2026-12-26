"""This module contains tests for the setup_stg module."""

import logging
from unittest.mock import MagicMock, mock_open, patch

import pytest
import requests

from setup.setup_stg import (
    RATE_CACHE_TTL_SECONDS,
    cfg_setup,
    clear_rate_cache,
    convert_to_sgd,
    get_api_url,
    get_budget_alert_threshold,
    get_smtp_config,
    to_sgd,
)


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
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
@patch("setup.config.yaml.safe_load")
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
@patch("setup.config.yaml.safe_load")
def test_cfg_setup_with_missing_api_key_and_no_error_bypass(mock_safe_load, mock_file):
    """Test cfg_setup with a missing API key and error_bypass disabled."""
    mock_safe_load.return_value = {"error_bypass": False, "api_key": ""}
    with pytest.raises(ValueError, match="API Key is empty in user_config.yaml!"):
        cfg_setup()


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
def test_get_api_url_with_key(mock_safe_load, mock_file):
    """Test get_api_url returns a URL when an API key is configured."""
    mock_safe_load.return_value = {"error_bypass": False, "api_key": "testkey"}
    url = get_api_url(reload=True)
    assert url == "https://v6.exchangerate-api.com/v6/testkey/latest/"


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
def test_get_api_url_without_key(mock_safe_load, mock_file):
    """Test get_api_url returns None when no API key is configured."""
    mock_safe_load.return_value = {"error_bypass": True, "api_key": ""}
    url = get_api_url(reload=True)
    assert url is None


@patch("builtins.open", side_effect=FileNotFoundError)
def test_cfg_setup_with_missing_config_file(mock_file):
    """Test cfg_setup falls back to SGD mode when user_config.yaml is absent."""
    api_key, error_bypass = cfg_setup()
    assert api_key is None
    assert error_bypass is True


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
def test_budget_alert_threshold_from_config(mock_safe_load, mock_file):
    """get_budget_alert_threshold returns the configured value."""
    mock_safe_load.return_value = {"budget_alert_threshold": 75}
    assert get_budget_alert_threshold() == 75.0


@patch("builtins.open", side_effect=FileNotFoundError)
def test_budget_alert_threshold_default(mock_file):
    """get_budget_alert_threshold defaults to 90 when config is absent."""
    assert get_budget_alert_threshold() == 90.0


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
def test_budget_alert_threshold_clamped(mock_safe_load, mock_file):
    """Out-of-range / invalid threshold values are clamped or defaulted."""
    mock_safe_load.return_value = {"budget_alert_threshold": 250}
    assert get_budget_alert_threshold() == 100.0
    mock_safe_load.return_value = {"budget_alert_threshold": "oops"}
    assert get_budget_alert_threshold() == 90.0


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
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
@patch("setup.config.yaml.safe_load")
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
@patch("setup.config.yaml.safe_load")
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


@patch("builtins.open", new_callable=mock_open)
@patch("setup.config.yaml.safe_load")
def test_get_api_url_is_memoized(mock_safe_load, mock_file):
    """get_api_url caches the YAML read; reload=True re-reads it."""
    mock_safe_load.return_value = {"error_bypass": False, "api_key": "first"}
    assert get_api_url(reload=True).endswith("/first/latest/")
    mock_safe_load.return_value = {"error_bypass": False, "api_key": "second"}
    assert get_api_url().endswith("/first/latest/")
    assert get_api_url(reload=True).endswith("/second/latest/")


# --- convert_to_sgd (exchange-rate API, mocked) ---------------------------

_API = "https://v6.exchangerate-api.com/v6/SECRETKEY/latest/"


@pytest.fixture
def fresh_rate_cache():
    """Start and end each conversion test with an empty rate cache."""
    clear_rate_cache()
    yield
    clear_rate_cache()


def _response(status=200, payload=None):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = payload if payload is not None else {}
    return resp


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_success(mock_get, fresh_rate_cache):
    """A 200 with an SGD rate converts and uses the short (3, 7) timeout."""
    mock_get.return_value = _response(payload={"conversion_rates": {"SGD": 1.5}})
    assert convert_to_sgd(_API, 10, "EUR") == pytest.approx(15.0)
    mock_get.assert_called_once_with(_API + "EUR", timeout=(3, 7))


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_sgd_passthrough(mock_get, fresh_rate_cache):
    """SGD never hits the network."""
    assert convert_to_sgd(_API, "12.5", "SGD") == 12.5
    mock_get.assert_not_called()


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_non_200(mock_get, fresh_rate_cache):
    """A non-200 response yields None and is not cached."""
    mock_get.return_value = _response(status=500)
    assert convert_to_sgd(_API, 10, "EUR") is None
    assert convert_to_sgd(_API, 10, "EUR") is None
    assert mock_get.call_count == 2


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_timeout_logs_class_only(mock_get, fresh_rate_cache, caplog):
    """A timeout returns None and the log never contains the URL / API key."""
    mock_get.side_effect = requests.Timeout(f"timed out: {_API}EUR")
    with caplog.at_level(logging.DEBUG, logger="setup.setup_stg"):
        assert convert_to_sgd(_API, 10, "EUR") is None
    assert "Timeout" in caplog.text
    assert "SECRETKEY" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_connection_error(mock_get, fresh_rate_cache):
    """Any RequestException is handled, not raised."""
    mock_get.side_effect = requests.ConnectionError("boom")
    assert convert_to_sgd(_API, 10, "USD") is None


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_missing_sgd_rate(mock_get, fresh_rate_cache):
    """A 200 without an SGD rate yields None."""
    mock_get.return_value = _response(payload={"conversion_rates": {"USD": 1.0}})
    assert convert_to_sgd(_API, 10, "EUR") is None


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_bad_json(mock_get, fresh_rate_cache):
    """A malformed body or a non-positive rate yields None."""
    mock_get.return_value = _response()
    mock_get.return_value.json.side_effect = ValueError("not json")
    assert convert_to_sgd(_API, 10, "EUR") is None
    mock_get.return_value = _response(payload={"conversion_rates": {"SGD": 0}})
    assert convert_to_sgd(_API, 10, "EUR") is None


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_cache_hit(mock_get, fresh_rate_cache):
    """A second conversion within the TTL reuses the cached rate."""
    mock_get.return_value = _response(payload={"conversion_rates": {"SGD": 2.0}})
    assert convert_to_sgd(_API, 1, "usd") == pytest.approx(2.0)
    assert convert_to_sgd(_API, 3, "USD") == pytest.approx(6.0)
    assert mock_get.call_count == 1


@patch("setup.setup_stg.requests.get")
def test_convert_to_sgd_cache_expires(mock_get, fresh_rate_cache, monkeypatch):
    """After the TTL the rate is fetched again."""
    mock_get.return_value = _response(payload={"conversion_rates": {"SGD": 2.0}})
    clock = [1000.0]
    monkeypatch.setattr("setup.setup_stg.time.monotonic", lambda: clock[0])
    convert_to_sgd(_API, 1, "USD")
    clock[0] += RATE_CACHE_TTL_SECONDS + 1
    convert_to_sgd(_API, 1, "USD")
    assert mock_get.call_count == 2


def test_to_sgd_without_api_key(monkeypatch):
    """With no API key configured the amount is treated as SGD."""
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: None)
    assert to_sgd("7.25", "EUR") == 7.25


def test_to_sgd_with_api_key(monkeypatch):
    """With an API key, to_sgd delegates to convert_to_sgd."""
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: _API)
    monkeypatch.setattr("setup.setup_stg.convert_to_sgd", lambda u, c, cur: 99.0)
    assert to_sgd(1, "EUR") == 99.0


# --- mtime-keyed config cache ---------------------------------------------


def test_config_is_cached_until_file_changes(tmp_path, monkeypatch):
    """The YAML is parsed once per (mtime, size); an edit is picked up."""
    import os

    import setup.config as config
    import setup.setup_stg as stg

    path = tmp_path / "user_config.yaml"
    path.write_text("budget_alert_threshold: 70\n", encoding="utf-8")
    monkeypatch.setattr(stg, "_CONFIG_PATH", path)
    config.clear_config_cache()
    with patch("setup.config.yaml.safe_load", wraps=config.yaml.safe_load) as mock_load:
        assert get_budget_alert_threshold() == 70.0
        assert get_budget_alert_threshold() == 70.0
        assert mock_load.call_count == 1
        path.write_text("budget_alert_threshold: 55\n", encoding="utf-8")
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        assert get_budget_alert_threshold() == 55.0
        assert mock_load.call_count == 2
    config.clear_config_cache()


def test_get_api_url_follows_config_edits(tmp_path, monkeypatch):
    """get_api_url re-reads user_config.yaml when the file changes."""
    import os

    import setup.config as config
    import setup.setup_stg as stg

    path = tmp_path / "user_config.yaml"
    path.write_text("api_key: one\nerror_bypass: false\n", encoding="utf-8")
    monkeypatch.setattr(stg, "_CONFIG_PATH", path)
    config.clear_config_cache()
    assert get_api_url().endswith("/one/latest/")
    path.write_text("api_key: two2\nerror_bypass: false\n", encoding="utf-8")
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert get_api_url().endswith("/two2/latest/")
    config.clear_config_cache()


def test_load_yaml_config_non_mapping_is_empty(tmp_path):
    """A YAML file that is not a mapping yields {}; the result is a copy."""
    import setup.config as config

    path = tmp_path / "c.yaml"
    path.write_text("- a\n- b\n", encoding="utf-8")
    assert config.load_yaml_config(path) == {}
    path.write_text("k: 1\n", encoding="utf-8")
    first = config.load_yaml_config(path)
    first["k"] = 99
    assert config.load_yaml_config(path) == {"k": 1}
    config.clear_config_cache()


def test_load_yaml_config_unreadable_raises_clear_error(tmp_path, monkeypatch):
    """An unreadable config raises one clear error, not a bare PermissionError."""
    import setup.config as config

    path = tmp_path / "user_config.yaml"
    path.write_text("k: 1\n")
    config.clear_config_cache()

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("builtins.open", denied)
    with pytest.raises(config.ConfigUnreadableError, match="permission denied"):
        config.load_yaml_config(path)

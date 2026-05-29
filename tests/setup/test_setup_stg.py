"""This module contains tests for the setup_stg module."""

from unittest.mock import mock_open, patch

import pytest

from setup.setup_stg import cfg_setup, get_api_url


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

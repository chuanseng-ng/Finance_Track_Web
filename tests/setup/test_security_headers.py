"""Tests for the baseline security headers."""

from setup.security_headers import CONTENT_SECURITY_POLICY


def _assert_baseline(response):
    assert response.headers["Content-Security-Policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "same-origin"


def test_html_pages_get_headers_and_no_store(logged_in_client):
    response = logged_in_client.get("/")
    assert response.status_code == 200
    _assert_baseline(response)
    assert response.headers["Cache-Control"] == "no-store"


def test_login_page_and_redirects_get_headers(client):
    _assert_baseline(client.get("/login"))
    _assert_baseline(client.get("/"))  # redirect to login


def test_json_responses_are_no_store(client):
    response = client.get("/healthz")
    _assert_baseline(response)
    assert response.headers["Cache-Control"] == "no-store"


def test_vendor_asset_keeps_its_cache_policy(logged_in_client):
    response = logged_in_client.get("/vendor/plotly.min.js")
    assert response.status_code == 200
    _assert_baseline(response)
    assert "immutable" in response.headers["Cache-Control"]


def test_static_asset_is_not_forced_no_store(logged_in_client):
    response = logged_in_client.get("/static/theme.js")
    assert response.status_code == 200
    assert response.headers.get("Cache-Control") != "no-store"
    response.close()

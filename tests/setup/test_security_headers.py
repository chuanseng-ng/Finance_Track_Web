"""Tests for the baseline security headers and the nonce-based CSP."""

import re
from pathlib import Path

import pytest
from plotly.offline import get_plotlyjs

from setup.security_headers import (
    BASE_DIRECTIVES,
    SCRIPT_CDN_ORIGINS,
    STYLE_CDN_ORIGINS,
    build_csp,
)

_BASE_HTML = Path(__file__).resolve().parents[2] / "src" / "templates" / "base.html"

_NONCE_RE = re.compile(r"'nonce-([A-Za-z0-9_-]+)'")


def _directives(response) -> dict[str, list[str]]:
    """Parse the response's CSP header into {directive: [sources]}."""
    policy = response.headers["Content-Security-Policy"]
    parsed: dict[str, list[str]] = {}
    for part in policy.split(";"):
        name, *values = part.split()
        parsed[name] = values
    return parsed


def _header_nonce(response) -> str:
    match = _NONCE_RE.search(response.headers["Content-Security-Policy"])
    assert match, response.headers["Content-Security-Policy"]
    return match.group(1)


def _assert_baseline(response):
    policy = response.headers["Content-Security-Policy"]
    assert policy.startswith(BASE_DIRECTIVES)
    assert policy == build_csp(_header_nonce(response))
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
    assert response.get_json() == {"status": "ok"}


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


# --- strict script-src -------------------------------------------------------


def test_script_src_is_strict(client):
    directives = _directives(client.get("/login"))
    script_src = directives["script-src"]
    assert script_src[0] == "'self'"
    assert script_src[1].startswith("'nonce-")
    assert script_src[2:] == list(SCRIPT_CDN_ORIGINS)
    assert "'unsafe-inline'" not in script_src
    assert "'unsafe-eval'" not in script_src
    assert not any(s.startswith("'sha") for s in script_src)
    assert directives["script-src-attr"] == ["'none'"]
    # The pre-existing directives are kept.
    assert directives["frame-ancestors"] == ["'none'"]
    assert directives["base-uri"] == ["'self'"]
    assert directives["form-action"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]


# --- strict style-src --------------------------------------------------------


def test_style_src_is_strict(client):
    directives = _directives(client.get("/login"))
    style_src = directives["style-src"]
    assert style_src[0] == "'self'"
    assert style_src[1].startswith("'nonce-")
    assert style_src[2:] == list(STYLE_CDN_ORIGINS)
    assert "'unsafe-inline'" not in style_src
    assert "'unsafe-hashes'" not in style_src
    assert directives["style-src-attr"] == ["'none'"]


def test_script_and_style_share_the_request_nonce(client):
    directives = _directives(client.get("/login"))
    assert directives["script-src"][1] == directives["style-src"][1]


def test_plotly_style_elements_are_precreated():
    """Every <style> plotly.js would create itself is pre-created with the nonce.

    plotly.js only creates a <style> when no element with its id exists; one it
    creates is blocked by style-src. A plotly upgrade that adds or renames such
    an id fails here instead of in the browser.
    """
    bundle = get_plotlyjs()
    assert bundle.count('createElement("style")') == 2, "plotly style creation changed"
    ids = {"plotly.js-style-global"}
    ids |= set(
        re.findall(
            r'getElementById\("([0-9a-f]{64})"\)\)\{'
            r'var \w+=document\.createElement\("style"\)',
            bundle,
        )
    )
    assert len(ids) == 2, ids
    assert '"plotly.js-style-"+' in bundle
    base = _BASE_HTML.read_text(encoding="utf-8")
    for style_id in ids:
        assert (
            f'<style id="{style_id}" nonce="{{{{ csp_nonce() }}}}"></style>' in base
        ), style_id


def test_nonce_differs_per_request(client):
    nonces = {_header_nonce(client.get("/login")) for _ in range(5)}
    assert len(nonces) == 5
    assert all(len(n) >= 22 for n in nonces)  # >= 128 bits, base64url


@pytest.mark.parametrize(
    "path",
    ["/", "/expenses", "/budgets", "/recurring", "/plot_expenditure"],
)
def test_page_nonce_matches_header(logged_in_client, path):
    response = logged_in_client.get(path)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    page_nonces = set(re.findall(r'<(?:script|style)[^>]*\snonce="([^"]+)"', html))
    assert page_nonces == {_header_nonce(response)}


def test_login_page_nonce_matches_header(client):
    response = client.get("/login")
    html = response.get_data(as_text=True)
    assert f'nonce="{_header_nonce(response)}"' in html


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/expenses",
        "/budgets",
        "/recurring",
        "/deleted",
        "/plot_expenditure",
        "/plot_category_breakdown",
        "/plot_custom_expenditure?start_date=2025-01-01&end_date=2025-02-01",
    ],
)
def test_pages_have_no_inline_handlers_or_unnonced_scripts(logged_in_client, path):
    _assert_page_csp_clean(logged_in_client.get(path))


@pytest.mark.parametrize(
    "path",
    [
        "/admin/dashboard",
        "/admin/categories",
        "/admin/edit_table",
        "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31",
    ],
)
def test_admin_pages_are_csp_clean(admin_client, path):
    _assert_page_csp_clean(admin_client.get(path))


def test_login_page_is_csp_clean(client):
    _assert_page_csp_clean(client.get("/login"))


def test_admin_login_page_is_csp_clean(logged_in_client):
    """Shown to a non-admin (an admin is sent on to the dashboard)."""
    _assert_page_csp_clean(logged_in_client.get("/admin/login?next=/upload_excel"))


def _assert_page_csp_clean(response):
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert not re.search(r"<[^>]+\son[a-z]+\s*=", html), "inline event handler"
    assert "javascript:" not in html
    nonce = _header_nonce(response)
    for tag in re.findall(r"<script\b[^>]*>", html):
        allowed = (
            " src=" in tag
            or f'nonce="{nonce}"' in tag
            or 'type="application/json"' in tag
        )
        assert allowed, f"script would be blocked by CSP: {tag}"
    assert not re.search(r"<[^>]+\sstyle\s*=", html), "inline style attribute"
    for tag in re.findall(r"<style\b[^>]*>", html):
        assert f'nonce="{nonce}"' in tag, (
            f"style element would be blocked by CSP: {tag}"
        )


def test_route_set_csp_is_not_overridden(app):
    @app.route("/_custom_csp")
    def _custom_csp():
        return "ok", 200, {"Content-Security-Policy": "default-src 'none'"}

    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["logged_in"] = True
        response = c.get("/_custom_csp")
    assert response.headers["Content-Security-Policy"] == "default-src 'none'"

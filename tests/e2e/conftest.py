"""End-to-end browser test fixtures (pytest-playwright).

The app runs in-process on a free localhost port (werkzeug ``make_server`` in a
thread) with a temporary ``FINANCE_DB_DIR`` and a temporary ``user_config.yaml``
that has no exchange-rate API key, so currency conversion is offline (amounts
are stored as SGD).

Local-only knobs (unset in CI):

- ``E2E_CHROMIUM_PATH``: launch this Chromium binary instead of the one
  ``playwright install`` downloads.
- ``E2E_CDN_DIR``: a ``node_modules``-style directory holding ``bootstrap``,
  ``jquery``, ``datatables.net`` and ``datatables.net-dt``; requests to their
  CDNs are served from it (Google Fonts get empty CSS). Use it where the CDNs
  are unreachable.

These tests are deselected by default (``-m 'not e2e'`` in pyproject); run them
with ``pytest -m e2e tests/e2e`` or ``make e2e``.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import (
    BrowserContext,
    ConsoleMessage,
    Dialog,
    Page,
    Route,
    expect,
)
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

USERNAME = "e2e-admin"
PASSWORD = "e2e-password"

expect.set_options(timeout=10_000)


@pytest.fixture(scope="session")
def live_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Start the real app on a free localhost port; yield its base URL."""
    root = tmp_path_factory.mktemp("e2e")
    data_dir = root / "data"
    data_dir.mkdir()
    config = root / "user_config.yaml"
    # No api_key + error_bypass: every amount is stored as SGD, no HTTP calls.
    config.write_text(
        'api_key: ""\nerror_bypass: true\nbudget_alert_threshold: 90\n',
        encoding="utf-8",
    )

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("FINANCE_DB_DIR", str(data_dir))
        mp.setenv("FINANCE_ADMIN_USERNAME", USERNAME)
        mp.setenv("FINANCE_ADMIN_PASSWORD_HASH", generate_password_hash(PASSWORD))
        mp.delenv("FINANCE_ADMIN_PASSWORD", raising=False)
        mp.setenv("FINANCE_ALLOW_REMOTE", "false")
        mp.setenv("FLASK_SECRET_KEY", "e2e-secret-key")

        # Point every config reader at the temp YAML so a developer's own
        # src/cfg/user_config.yaml (API key, SMTP, threshold) never leaks in.
        import routes.admin_routes as admin_routes
        import setup.auth as auth
        import setup.setup_stg as setup_stg

        mp.setattr(setup_stg, "_CONFIG_PATH", config)
        mp.setattr(setup_stg, "_API_URL_CACHE", None)
        mp.setattr(auth, "_CONFIG_PATH", str(config))
        mp.setattr(admin_routes, "CONFIG_PATH", str(config))
        admin_routes._CREDENTIALS_CACHE.clear()

        from main import create_app

        app = create_app()
        server = make_server("127.0.0.1", 0, app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=10)
            admin_routes._CREDENTIALS_CACHE.clear()


@pytest.fixture(scope="session")
def base_url(live_server: str) -> str:
    """Override pytest-playwright's base_url so page.goto('/x') hits the app."""
    return live_server


@pytest.fixture(scope="session")
def browser_type_launch_args(
    browser_type_launch_args: dict[str, Any],
) -> dict[str, Any]:
    """Use a preinstalled Chromium when E2E_CHROMIUM_PATH is set."""
    path = os.environ.get("E2E_CHROMIUM_PATH")
    if path:
        return {**browser_type_launch_args, "executable_path": path}
    return browser_type_launch_args


# --- Optional CDN routing (local runs without CDN access) -------------------

_FONT_HOSTS = re.compile(r"^https://fonts\.(googleapis|gstatic)\.com/")
_JSDELIVR = re.compile(r"^https://cdn\.jsdelivr\.net/npm/([^@/]+)@[^/]+/([^?#]+)")
_JQUERY = re.compile(r"^https://code\.jquery\.com/jquery-[\d.]+(\.min)?\.js")
_DATATABLES = re.compile(r"^https://cdn\.datatables\.net/[\d.]+/(js|css)/([^?#]+)")

_CONTENT_TYPES = {".js": "application/javascript", ".css": "text/css"}


def _local_cdn_path(cdn_dir: Path, url: str) -> Path | None:
    """Map a CDN URL to a file in a node_modules-style directory, or None."""
    if m := _JSDELIVR.match(url):
        return cdn_dir / m.group(1) / m.group(2)
    if m := _JQUERY.match(url):
        return cdn_dir / "jquery" / "dist" / f"jquery{m.group(1) or ''}.js"
    if m := _DATATABLES.match(url):
        package = "datatables.net" if m.group(1) == "js" else "datatables.net-dt"
        return cdn_dir / package / m.group(1) / m.group(2)
    return None


def _route_cdn(cdn_dir: Path) -> Any:
    def handler(route: Route) -> None:
        url = route.request.url
        if _FONT_HOSTS.match(url):
            route.fulfill(status=200, content_type="text/css", body="")
            return
        path = _local_cdn_path(cdn_dir, url)
        if path is None or not path.is_file():
            route.fulfill(status=404, body=f"E2E_CDN_DIR has no copy of {url}")
            return
        route.fulfill(
            status=200,
            content_type=_CONTENT_TYPES.get(path.suffix, "application/octet-stream"),
            body=path.read_bytes(),
        )

    return handler


@pytest.fixture
def context(context: BrowserContext) -> BrowserContext:
    """pytest-playwright's context, plus CDN routing when E2E_CDN_DIR is set."""
    cdn_dir = os.environ.get("E2E_CDN_DIR")
    if cdn_dir:
        pattern = re.compile(
            r"^https://(cdn\.jsdelivr\.net|code\.jquery\.com|cdn\.datatables\.net"
            r"|fonts\.googleapis\.com|fonts\.gstatic\.com)/"
        )
        context.route(pattern, _route_cdn(Path(cdn_dir)))
    return context


# --- Page fixtures -----------------------------------------------------------


# Re-log every CSP violation event to the console so the "console" listener
# below sees it even where Chromium does not log one itself (e.g. eval).
_CSP_REPORTER = """
document.addEventListener('securitypolicyviolation', function (e) {
    console.error('Content Security Policy violation: ' + e.violatedDirective
        + ' blocked ' + (e.blockedURI || 'inline') + ' at '
        + e.sourceFile + ':' + e.lineNumber);
});
"""


def watch_csp(page: Page) -> list[str]:
    """Collect *page*'s Content-Security-Policy violations into a list.

    Chromium logs a blocked script/handler/eval to the console as an error
    mentioning "Content Security Policy"; the init script adds one console
    error per ``securitypolicyviolation`` event as a second signal.
    """
    violations: list[str] = []

    def on_console(msg: ConsoleMessage) -> None:
        if "Content Security Policy" in msg.text:
            violations.append(f"{page.url}: {msg.text}")

    page.on("console", on_console)
    page.add_init_script(_CSP_REPORTER)
    return violations


@pytest.fixture
def page(page: Page) -> Iterator[Page]:
    """pytest-playwright's page; fails the test on any uncaught page JS error
    or any Content-Security-Policy violation.

    Every dialog (alert/confirm) is accepted automatically; tests that check
    a dialog's text wrap the triggering action in ``page.expect_event("dialog")``.
    """
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(f"{page.url}: {exc}"))
    csp_violations = watch_csp(page)

    def accept(dialog: Dialog) -> None:
        dialog.accept()

    page.on("dialog", accept)
    yield page
    assert errors == [], f"Uncaught JS errors on the page: {errors}"
    assert csp_violations == [], f"Content-Security-Policy violations: {csp_violations}"


def login(page: Page, username: str = USERNAME, password: str = PASSWORD) -> None:
    """Log in through the /login form."""
    page.goto("/login")
    page.fill("#username", username)
    page.fill("#password", password)
    page.get_by_role("button", name="Login").click()


@pytest.fixture
def logged_in_page(page: Page) -> Page:
    """A page with an authenticated session, sitting on the dashboard."""
    login(page)
    expect(page).to_have_url(re.compile(r"/$"))
    return page

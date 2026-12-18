"""Baseline HTTP security headers added to every response.

Content-Security-Policy uses a strict ``script-src``: scripts load only from
this origin, from the exact CDN origins the templates use, or carry the
per-request nonce. There is no ``'unsafe-inline'``/``'unsafe-eval'`` and inline
event handlers (``onclick=`` and friends) are blocked by
``script-src-attr 'none'``.

Adding a script to a template:

- page logic goes in a file under ``src/static/`` loaded with
  ``<script src="{{ url_for('static', filename=...) }}">``; wire events with
  ``addEventListener`` / ``data-*`` attributes, never ``on*=`` attributes;
- a script that must stay inline (e.g. the blocking theme bootstrap in
  ``base.html``) carries ``nonce="{{ csp_nonce() }}"``;
- a new CDN needs its origin added to :data:`SCRIPT_CDN_ORIGINS`.

``style-src`` is equally strict: stylesheets load only from this origin, the
CDN origins in :data:`STYLE_CDN_ORIGINS`, or a ``<style>`` element carrying the
nonce, and ``style-src-attr 'none'`` blocks ``style="..."`` attributes in markup.
Setting styles from JavaScript through the CSSOM (``el.style.width = ...``,
jQuery ``.css()``, d3 ``.style()``) is not governed by CSP and keeps working.

Adding styles:

- put them in ``static/css/app.css`` (a class), never a ``style=`` attribute;
- a value only known at render time goes in a ``data-*`` attribute and is
  applied by the page's static script (e.g. ``data-pct`` progress bars in
  ``dashboard.js``);
- plotly.js injects its rules into ``<style id="plotly.js-style-global">``;
  ``base.html`` pre-creates that element with the nonce, so plotly fills it
  through ``insertRule`` instead of creating a blocked one;
- a new stylesheet CDN needs its origin added to :data:`STYLE_CDN_ORIGINS`.
"""

from __future__ import annotations

import secrets

from flask import Flask, Response, g

# Origins of the third-party scripts loaded by the templates: Bootstrap
# (base.html), jQuery and DataTables (edit_table.html). plotly.js is served
# from this origin (/vendor/plotly.min.js), so it is covered by 'self'.
SCRIPT_CDN_ORIGINS: tuple[str, ...] = (
    "https://cdn.jsdelivr.net",
    "https://code.jquery.com",
    "https://cdn.datatables.net",
)

# Origins of the third-party stylesheets: Bootstrap (base.html), DataTables
# (edit_table.html) and the Google Fonts CSS (base.html). Font files come from
# fonts.gstatic.com under font-src, which is not restricted.
STYLE_CDN_ORIGINS: tuple[str, ...] = (
    "https://cdn.jsdelivr.net",
    "https://cdn.datatables.net",
    "https://fonts.googleapis.com",
)

# Directives that do not depend on the request. frame-ancestors and
# X-Frame-Options stop clickjacking of the logged-in pages.
BASE_DIRECTIVES = (
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)

_STATIC_HEADERS: dict[str, str] = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def csp_nonce() -> str:
    """Return this request's CSP nonce, creating it on first use.

    Exposed to Jinja as ``csp_nonce()``; the same value goes into the
    response's Content-Security-Policy header.
    """
    nonce: str | None = g.get("csp_nonce")
    if nonce is None:
        nonce = secrets.token_urlsafe(16)
        g.csp_nonce = nonce
    return nonce


def build_csp(nonce: str) -> str:
    """Return the full Content-Security-Policy value for *nonce*."""
    script_src = " ".join(("'self'", f"'nonce-{nonce}'", *SCRIPT_CDN_ORIGINS))
    style_src = " ".join(("'self'", f"'nonce-{nonce}'", *STYLE_CDN_ORIGINS))
    return (
        f"{BASE_DIRECTIVES}; script-src {script_src}; script-src-attr 'none'; "
        f"style-src {style_src}; style-src-attr 'none'"
    )


def add_security_headers(response: Response) -> Response:
    """Set baseline security headers without overriding route-set values.

    HTML and JSON responses carry personal finance data, so unless a route set
    its own Cache-Control they are marked ``no-store`` (static and vendor
    assets keep their caching headers). ``no-store`` also keeps a page's
    nonce from being replayed out of a cache.
    """
    response.headers.setdefault("Content-Security-Policy", build_csp(csp_nonce()))
    for name, value in _STATIC_HEADERS.items():
        response.headers.setdefault(name, value)
    if "Cache-Control" not in response.headers and response.mimetype in (
        "text/html",
        "application/json",
    ):
        response.headers["Cache-Control"] = "no-store"
    return response


def init_security_headers(app: Flask) -> None:
    """Register the header hook and the ``csp_nonce()`` template global."""
    app.after_request(add_security_headers)
    app.add_template_global(csp_nonce, "csp_nonce")

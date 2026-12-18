"""Baseline HTTP security headers added to every response."""

from __future__ import annotations

from flask import Flask, Response

# frame-ancestors/X-Frame-Options stop clickjacking of the logged-in pages.
# A full script-src policy is not set: base.html has an inline theme script
# and Plotly figures render inline <script> blocks.
CONTENT_SECURITY_POLICY = (
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)

_STATIC_HEADERS: dict[str, str] = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def add_security_headers(response: Response) -> Response:
    """Set baseline security headers without overriding route-set values.

    HTML and JSON responses carry personal finance data, so unless a route set
    its own Cache-Control they are marked ``no-store`` (static and vendor
    assets keep their caching headers).
    """
    for name, value in _STATIC_HEADERS.items():
        response.headers.setdefault(name, value)
    if "Cache-Control" not in response.headers and response.mimetype in (
        "text/html",
        "application/json",
    ):
        response.headers["Cache-Control"] = "no-store"
    return response


def init_security_headers(app: Flask) -> None:
    """Register :func:`add_security_headers` on *app*."""
    app.after_request(add_security_headers)

"""Error pages: what a person sees when a page is missing or fails."""

from __future__ import annotations

from flask import Flask, jsonify, render_template
from flask.typing import ResponseReturnValue
from werkzeug.exceptions import HTTPException

from setup.auth import wants_json

_MESSAGES: dict[int, tuple[str, str]] = {
    400: ("That request didn't work", "Check what you entered and try again."),
    403: ("You can't open this page", "This page isn't available to you."),
    404: ("Page not found", "The address may be wrong, or the page has moved."),
    405: ("That page can't be opened directly", "Use the menu to get there instead."),
    500: (
        "Something went wrong",
        "The page could not be shown. Try again in a moment; "
        "the server log has the details.",
    ),
}


def error_page(status: int, message: str | None = None) -> ResponseReturnValue:
    """Render the styled error page; *message* replaces the usual explanation."""
    title, default = _MESSAGES.get(status, _MESSAGES[500 if status >= 500 else 400])
    return (
        render_template("error.html", title=title, message=message or default),
        status,
    )


def _http_error(err: HTTPException) -> ResponseReturnValue:
    # abort(response) and redirects carry their own reply (the localhost guard).
    if err.response is not None or err.code is None or err.code < 400:
        return err.get_response()
    if wants_json():
        return jsonify({"success": False, "error": err.description}), err.code
    return error_page(err.code)


def register_error_pages(app: Flask) -> None:
    """Use :func:`error_page` for every HTTP error without its own handler."""
    app.register_error_handler(HTTPException, _http_error)

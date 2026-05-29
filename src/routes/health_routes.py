"""Liveness check endpoint for Docker healthchecks and monitoring."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime

from flask import Blueprint, jsonify
from flask.typing import ResponseReturnValue

from setup.setup_db import get_db

health_bp = Blueprint("health", __name__)


@health_bp.route("/healthz")
def healthz() -> ResponseReturnValue:
    """Return 200 {"status": "ok"} when the DB is reachable, 503 otherwise."""
    try:
        with closing(get_db(datetime.now().year)) as conn:
            conn.execute("SELECT 1").fetchone()
    except Exception:  # pylint: disable=broad-except
        return jsonify({"status": "error"}), 503
    return jsonify({"status": "ok"})

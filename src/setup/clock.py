"""The app's idea of "now" and "today", in the user's time zone.

The server's own clock is often UTC (a Docker container, a NAS), so a plain
``datetime.now()`` there keeps showing last month or last year for hours
after midnight where the user lives. Every "what is today?" question in the
app goes through this module instead.

The zone, an IANA name such as ``Asia/Singapore``, comes from the first of:

1. ``FINANCE_TIMEZONE`` (env) or ``timezone`` in ``cfg/user_config.yaml``:
   an explicit setting always wins;
2. the browser's own zone, which the inline script in ``base.html`` stores in
   the :data:`COOKIE_NAME` cookie on every page;
3. :data:`DEFAULT_TIMEZONE` (the default home currency is SGD).

An unknown configured name is logged once and skipped; an unknown cookie
value is ignored.
"""

from __future__ import annotations

import logging
import os
from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import has_request_context, request

from setup.config import load_yaml_config
from setup.i18n import day_month

logger = logging.getLogger(__name__)

ENV_TIMEZONE = "FINANCE_TIMEZONE"
DEFAULT_TIMEZONE = "Asia/Singapore"
COOKIE_NAME = "ft_tz"
_MAX_NAME_LENGTH = 64

Source = Literal["setting", "browser", "default"]

_warned: set[str] = set()


def _zone(name: str) -> ZoneInfo | None:
    if not name or len(name) > _MAX_NAME_LENGTH:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _configured_name() -> str:
    env = (os.environ.get(ENV_TIMEZONE) or "").strip()
    if env:
        return env
    # Imported here: setup_stg pulls in requests, which this module's other
    # callers (setup_db) do not otherwise need at import time.
    from setup.setup_stg import _CONFIG_PATH

    value = load_yaml_config(_CONFIG_PATH).get("timezone")
    return value.strip() if isinstance(value, str) else ""


def resolve_timezone() -> tuple[ZoneInfo, Source]:
    """The time zone in use and where it came from (see the module doc)."""
    name = _configured_name()
    if name:
        zone = _zone(name)
        if zone is not None:
            return zone, "setting"
        if name not in _warned:
            _warned.add(name)
            logger.warning(
                "Unknown time zone %r (%s / timezone in user_config.yaml); ignoring it",
                name,
                ENV_TIMEZONE,
            )
    if has_request_context():
        zone = _zone((request.cookies.get(COOKIE_NAME) or "").strip())
        if zone is not None:
            return zone, "browser"
    return ZoneInfo(DEFAULT_TIMEZONE), "default"


def app_timezone() -> ZoneInfo:
    """The time zone "today" is measured in."""
    return resolve_timezone()[0]


def timezone_info() -> dict[str, str]:
    """``{"name": ..., "source": ...}`` for templates (admin dashboard)."""
    zone, source = resolve_timezone()
    return {"name": zone.key, "source": source}


def _utc_now() -> datetime:
    """The real clock (tests monkeypatch this)."""
    return datetime.now(timezone.utc)


def now() -> datetime:
    """The current wall-clock time in the app's time zone, as a naive datetime.

    Naive, like the ``datetime.now()`` it replaces, so it compares with the
    naive dates parsed from forms and the database.
    """
    return _utc_now().astimezone(app_timezone()).replace(tzinfo=None)


def today() -> date:
    """Today's date in the app's time zone."""
    return now().date()


def short_date(value: str | date | None) -> str:
    """Return ``"31 Dec"`` for ``"2026-12-31"`` (the filter ``short_date``).

    For lists already scoped to one month, where the year adds nothing. A
    value that is not an ISO date is returned unchanged.
    """
    if value is None:
        return ""
    try:
        day = value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return day_month(day)

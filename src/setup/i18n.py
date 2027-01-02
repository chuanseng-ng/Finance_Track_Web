"""Which language a page is shown in, and month names in that language.

Text is marked with ``gettext`` (``_`` in templates) in English; the catalogs
in ``src/translations/<code>/LC_MESSAGES`` translate it, and text without a
translation stays English. The language is the one picked in the language menu
(the :data:`COOKIE_NAME` cookie, set by ``static/locale.js``), else the first
of the browser's languages listed in :data:`LANGUAGES`, else English.
"""

from __future__ import annotations

from datetime import date

from babel import Locale
from babel.dates import format_date, format_skeleton, get_month_names
from flask import Flask, has_app_context, has_request_context, request
from flask_babel import Babel, get_locale, gettext

# Code (as in src/translations/) -> the language's own name, for the menu.
LANGUAGES: dict[str, str] = {"en": "English", "zh_Hans": "简体中文"}
COOKIE_NAME = "ft_lang"


def N_(message: str) -> str:
    """Mark *message* for the catalogs without translating it here."""
    return message


# Text used by the scripts in src/static: each ``t('...')`` there, word for
# word (tests/setup/test_i18n.py compares the two).
JS_MESSAGES = (
    N_("Undo"),
    N_("Close"),
    N_("Item"),
    N_("{item} deleted."),
    N_("Restored."),
    N_("Permanently deleted."),
    N_("Delete failed."),
    N_("Undo failed."),
    N_("Request failed."),
    N_("Request failed (HTTP {status})."),
    N_("Network error: could not reach the server."),
    N_("Saved."),
    N_("Saved, but the totals could not refresh. Reload the page to see them."),
    N_("Save failed."),
    N_("Update failed."),
    N_("Error: {message}"),
    N_("Saved. The expense moved to {year}."),
    N_("Category and amount are required."),
    N_("Enter an amount greater than zero."),
    N_("Budget alert"),
    N_("Over budget this month: {categories}"),
    N_(
        'Merge "{current}" into "{target}"?\n\nIts {uses} row(s) will move to '
        '"{target}" and "{current}" will leave the list. This cannot be undone.'
    ),
    N_("Search:"),
    N_("Show _MENU_ rows"),
    N_("Rows _START_ to _END_ of _TOTAL_"),
    N_("No rows"),
    N_("(filtered from _MAX_)"),
    N_("No matching rows"),
    N_(": sort ascending"),
    N_(": sort descending"),
    N_("First"),
    N_("Last"),
    N_("Next"),
    N_("Previous"),
    # Plotly's chart toolbar
    N_("Download plot as a PNG"),
    N_("Zoom"),
    N_("Pan"),
    N_("Zoom in"),
    N_("Zoom out"),
    N_("Autoscale"),
    N_("Reset axes"),
    N_("Double-click to zoom back out"),
)


def _select_locale() -> str | None:
    if not has_request_context():
        return None
    chosen = request.cookies.get(COOKIE_NAME)
    if chosen in LANGUAGES:
        return chosen
    # shortcut: compares the main language only (zh-TW gets zh_Hans); compare
    # scripts too once LANGUAGES has two variants of one language.
    for tag, _quality in request.accept_languages:
        for code in LANGUAGES:
            if tag.lower().split("-")[0] == code.split("_")[0]:
                return code
    return None


def init_i18n(app: Flask) -> None:
    """Set up Flask-Babel and the template helpers."""
    Babel(app, locale_selector=_select_locale)
    app.jinja_env.globals.update(
        languages=LANGUAGES,
        current_language=lambda: str(current_locale()),
        language_chosen=lambda: request.cookies.get(COOKIE_NAME) in LANGUAGES,
        js_messages=js_messages,
        month_options=month_options,
    )
    app.jinja_env.filters["month_name"] = month_name


def current_locale() -> Locale:
    """The language in use; English outside a request (startup, scripts)."""
    return get_locale() if has_app_context() else Locale("en")


def js_messages() -> dict[str, str]:
    """Translations for the scripts; empty in English, which they hold."""
    if current_locale().language == "en":
        return {}
    return {message: gettext(message) for message in JS_MESSAGES}


def month_year(day: date) -> str:
    """``"December 2026"``, in the current language."""
    return format_skeleton(
        "yMMMM", date(day.year, day.month, 1), locale=current_locale()
    )


def month_name(day: date) -> str:
    """``"December"``, in the current language (the filter ``month_name``)."""
    return str(get_month_names("wide", "stand-alone", current_locale())[day.month])


def month_abbr(month: int) -> str:
    """``"Dec"`` for 12, in the current language."""
    names = get_month_names("abbreviated", "stand-alone", current_locale())
    return str(names[month])


def month_options() -> list[tuple[str, str]]:
    """``("01", "Jan")`` to ``("12", "Dec")``, for month drop-downs."""
    return [(f"{month:02d}", month_abbr(month)) for month in range(1, 13)]


def day_month(day: date) -> str:
    """``"31 Dec"``, in the current language's own order."""
    locale = current_locale()
    day = date(day.year, day.month, day.day)
    if locale.language == "en":  # day first, as the app has always shown it
        return format_date(day, "d MMM", locale=locale)
    return format_skeleton("MMMd", day, locale=locale)

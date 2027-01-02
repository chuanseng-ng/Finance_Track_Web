"""Every text a person reads goes through the catalogs (setup/i18n.py)."""

import ast
import io
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from babel.messages.extract import DEFAULT_KEYWORDS, extract_from_dir
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

from setup import i18n
from setup.migrations import DEFAULT_CATEGORIES
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring, seed_salary
from tests.routes.test_accessibility import PAGES

SRC = Path(__file__).resolve().parents[2] / "src"


class _Marking:
    """A catalog that wraps each text, so text that skips it stands out."""

    def ugettext(self, text):
        return f"⟦{text}⟧"

    def ungettext(self, one, many, n):
        return f"⟦{one if n == 1 else many}⟧"


_ATTRIBUTES = {
    "aria-label",
    "title",
    "placeholder",
    "alt",
    "data-ft-confirm",
    "data-ft-label",
}
# What the test data, the currency codes and the calendar put on a page.
_DATA = re.compile(
    r"\b(Food|Lunch|Cafe|Subscription|Service|Online|[A-Z]{3}|English|mo|MB|KB"
    r"|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
    r"|January|February|March|April|June|July|August|September|October|November"
    r"|December|Asia/Singapore"
    # The admin grid's headings are the exported column names.
    r"|id|date|category|item|location|price|currency|price_sgd)\b"
)


class _Unmarked(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.depth = 0
        self.skip = 0
        self.found = []
        self.feed(html)

    def _check(self, text, depth):
        outside = ""
        for char in text:
            depth += (char == "⟦") - (char == "⟧")
            outside += char if depth == 0 and char != "⟧" else " "
        for name in DEFAULT_CATEGORIES:
            outside = outside.replace(name, "")
        if re.search(r"[A-Za-z]{2}", _DATA.sub("", outside)):
            self.found.append(" ".join(text.split()))
        return depth

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style", "code", "pre")
        for name, value in attrs:
            if name in _ATTRIBUTES:
                self._check(value or "", 0)

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style", "code", "pre")

    def handle_data(self, data):
        if not self.skip:
            self.depth = self._check(data, self.depth)


@pytest.fixture
def marking(monkeypatch):
    monkeypatch.setattr("flask_babel.Domain.get_translations", lambda self: _Marking())


@pytest.fixture
def seeded(admin_client, monkeypatch):
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: None)
    seed_expense(admin_client, date="2025-01-05")
    seed_budget(admin_client)
    seed_recurring(admin_client)
    seed_salary(admin_client)
    admin_client.get("/expenses")
    return admin_client


@pytest.mark.parametrize(
    "path",
    [
        *PAGES,
        "/?month=2025-01",
        "/expenses?year=2025",
        "/recurring?show=all",
        "/budgets?year=2025",
        "/plot_category_breakdown?year=2025&month=01",
        "/plot_custom_expenditure?start_date=2025-02-01&end_date=2025-01-01",
        "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31",
        "/expenses?year=1",
    ],
)
def test_no_page_shows_unmarked_text(seeded, marking, path):
    html = seeded.get(path, follow_redirects=True).get_data(as_text=True)
    assert "⟦" in html
    assert _Unmarked(html).found == []


def test_login_pages_show_no_unmarked_text(client, marking):
    for path in ("/login", "/admin/login"):
        html = client.post(path, data={"username": "a", "password": "b"})
        assert _Unmarked(html.get_data(as_text=True)).found == []


_MESSAGE_CALLS = {"flash", "InvalidEdit", "_BadRequest", "_range_error"}


def _literal(node):
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def test_server_messages_are_marked():
    unmarked = []
    for folder in ("routes", "repository"):
        for path in (SRC / folder).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                texts = []
                if isinstance(node, ast.Call) and node.args:
                    name = getattr(node.func, "id", "")
                    if name in _MESSAGE_CALLS or name == "admin_login_redirect":
                        texts = node.args[:1]
                elif isinstance(node, ast.Dict):
                    texts = [
                        value
                        for key, value in zip(node.keys, node.values)
                        if getattr(key, "value", None) in ("error", "message")
                    ]
                unmarked += [f"{path.name}:{t.lineno}" for t in texts if _literal(t)]
    assert unmarked == []


_JS_STRING = r"'((?:[^'\\]|\\.)*)'"


def _scripts():
    for path in (SRC / "static").glob("*.js"):
        code = path.read_text(encoding="utf-8")
        # Comments hold apostrophes, which would upset the quote matching.
        code = re.sub(r"/\*.*?\*/|(?<![:'\"\\])//.*$", "", code, flags=re.M)
        yield path.name, code


def test_script_messages_match_the_server_list():
    used = {
        text.replace("\\n", "\n")
        for _name, code in _scripts()
        for text in re.findall(r"\bt\(" + _JS_STRING, code)
    }
    assert used == set(i18n.JS_MESSAGES)


def test_script_messages_are_marked():
    unmarked = [
        (name, text)
        for name, code in _scripts()
        for text in re.findall(r"(?<!\bt\()" + _JS_STRING, code)
        if re.fullmatch(r"[A-Z][a-z]+( .*)?[.:?!]", text)
    ]
    assert unmarked == []


@pytest.mark.parametrize(
    ("header", "cookie", "lang"),
    [
        ("zh-CN,zh;q=0.9,en;q=0.8", None, "zh-Hans"),
        ("en-GB,en;q=0.9,zh;q=0.8", None, "en"),
        ("fr-FR,fr;q=0.9", None, "en"),
        ("en-GB", "zh_Hans", "zh-Hans"),
        ("zh-CN", "../etc", "zh-Hans"),
        (None, None, "en"),
    ],
)
def test_language_follows_the_menu_then_the_browser(client, header, cookie, lang):
    if cookie:
        client.set_cookie(i18n.COOKIE_NAME, cookie)
    headers = {"Accept-Language": header} if header else {}
    html = client.get("/login", headers=headers).get_data(as_text=True)
    assert f'<html lang="{lang}"' in html
    assert ("data-ft-lang-chosen" in html) == (cookie in i18n.LANGUAGES)
    assert 'data-ft-language="zh_Hans"' in html


def test_months_in_the_page_language(logged_in_client):
    logged_in_client.set_cookie(i18n.COOKIE_NAME, "zh_Hans")
    html = logged_in_client.get("/?month=2025-01").get_data(as_text=True)
    assert "2025年1月" in html
    assert ">2月</option>" in logged_in_client.get("/expenses").get_data(as_text=True)


def _catalog(code):
    folder = SRC / "translations" / code / "LC_MESSAGES"
    with (folder / "messages.po").open("rb") as file:
        return read_po(file, locale=code), folder / "messages.mo"


_TRANSLATED = [code for code in i18n.LANGUAGES if code != "en"]
# %(name)s, %%, {name}, _TOTAL_ and HTML tags must survive translation.
_PLACEHOLDER = re.compile(r"%\(\w+\)s|%%|\{\w+\}|_[A-Z]+_|</?\w+[^>]*>|FINANCE_\w+")


@pytest.mark.parametrize("code", _TRANSLATED)
def test_every_text_is_translated(code):
    """`make translations` refreshes the catalog; then fill in the new texts."""
    texts = {
        message
        for _file, _line, message, _comments, _context in extract_from_dir(
            str(SRC),
            [("**.py", "python"), ("templates/**.html", "jinja2")],
            keywords={**DEFAULT_KEYWORDS, "lazy_gettext": None},
        )
    }
    catalog, _mo = _catalog(code)
    entries = {message.id: message for message in catalog if message.id}
    assert set(entries) == texts
    for message in entries.values():
        strings = (
            message.string if isinstance(message.string, tuple) else [message.string]
        )
        assert all(strings) and not message.fuzzy, message.id
        source = message.id[-1] if isinstance(message.id, tuple) else message.id
        for string in strings:
            assert set(_PLACEHOLDER.findall(string)) == set(
                _PLACEHOLDER.findall(source)
            ), message.id


@pytest.mark.parametrize("code", _TRANSLATED)
def test_compiled_catalog_is_current(code):
    catalog, mo = _catalog(code)
    compiled = io.BytesIO()
    write_mo(compiled, catalog)
    assert mo.read_bytes() == compiled.getvalue(), "run `make translations`"

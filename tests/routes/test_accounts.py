"""Accounts: each person reaches only their own data, and only while allowed."""

import sqlite3
from datetime import date
from unittest.mock import patch

import pytest
from werkzeug.security import generate_password_hash

from repository import accounts
from tests.db_import.test_db_import import mock_excel_file  # noqa: F401
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring, seed_salary
from tests.routes.test_accessibility import PAGES, _Page
from tests.setup.test_i18n import _Marking, _Unmarked

ADMIN = ("boss", "boss-password")
PASSWORD = "long-enough"
SECRET = "Admin-only-item"
SETTINGS = "/account/settings"


def _quick_hash(password):
    """A real but cheap hash; the default one is slow on purpose."""
    return generate_password_hash(password, method="pbkdf2:sha256:1")


@pytest.fixture(autouse=True)
def admin_login(monkeypatch):
    monkeypatch.setattr(accounts, "generate_password_hash", _quick_hash)
    creds = (ADMIN[0], _quick_hash(ADMIN[1]))
    with (
        patch("routes.admin_routes.get_admin_credentials", return_value=creds),
        patch(
            "routes.admin_routes.get_app_credentials",
            return_value=("everyday", _quick_hash("everyday-password")),
        ),
    ):
        yield


@pytest.fixture
def owner(admin_client):
    """The admin, with one row of each kind in their own data."""
    seed_expense(admin_client, item=SECRET, date="2025-01-05", price=777.77)
    seed_recurring(admin_client, item=SECRET, price=777.77)
    seed_budget(admin_client, category="Food", monthly_amount=777.77)
    seed_salary(admin_client, amount=7777.77, employer=SECRET)
    return admin_client


def _login(app, username, password=PASSWORD):
    client = app.test_client()
    resp = client.post("/login", data={"username": username, "password": password})
    return client, resp


@pytest.fixture
def ana(app, tmp_db_dir):
    accounts.add("Ana", PASSWORD, [])
    client, resp = _login(app, "ana")
    assert resp.status_code == 302
    return client


def _rows(path):
    with sqlite3.connect(path) as conn:
        return [
            conn.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("expenses", "recurring_expenses", "budgets", "salary")
        ]


def test_an_account_never_sees_another_persons_data(owner, ana):
    for path in [
        *PAGES,
        "/?month=2025-01",
        "/expenses?year=2025",
        "/recurring?show=all",
        "/budgets?year=2025",
        "/plot_category_breakdown?year=2025&month=01",
        "/export?year=2025&format=csv",
    ]:
        mine = owner.get(path, follow_redirects=True).get_data(as_text=True)
        theirs = ana.get(path, follow_redirects=True).get_data(as_text=True)
        assert SECRET not in theirs and "777.77" not in theirs, path
        if path in ("/expenses?year=2025", "/recurring?show=all", "/income"):
            assert SECRET in mine


def test_an_account_cannot_change_another_persons_data(owner, ana, tmp_db_dir):
    before = _rows(tmp_db_dir / "finance.db")
    edit = {"year": 2025, "column": "item", "value": "x"}
    assert ana.post("/expense/1/edit", json=edit).status_code == 404
    edit = {"year": 2025, "amount": 1, "currency": "SGD"}
    for url in (
        "/expense/1/delete",
        "/expense/1/restore",
        "/recurring/1/delete",
        "/recurring/1/restore",
        "/budgets/1/delete",
        "/budgets/1/restore",
        "/salary/1/edit",
        "/salary/1/delete",
        "/deleted/expense/1/purge",
    ):
        assert ana.post(url, json=edit).status_code == 404, url
    assert _rows(tmp_db_dir / "finance.db") == before


def test_two_accounts_keep_separate_data(app, ana, tmp_db_dir):
    accounts.add("Ben", PASSWORD, [])
    ben, _ = _login(app, "Ben")
    expense = {
        "date": "2025-01-05",
        "category": "Food",
        "item": "Ana-item",
        "location": "",
        "price": 5,
        "currency": "SGD",
    }
    assert ana.post("/add_expense", json=expense).status_code == 200
    assert "Ana-item" in ana.get("/expenses?year=2025").get_data(as_text=True)
    export = ana.get("/export?year=2025&format=csv").get_data(as_text=True)
    assert "Ana-item" in export
    assert "Ana-item" not in ben.get("/expenses?year=2025").get_data(as_text=True)
    assert len(list((tmp_db_dir / "users").iterdir())) == 2
    assert _rows(tmp_db_dir / "finance.db") == [[], [], [], []]


def test_an_account_has_no_admin_access(ana):
    for path in (
        "/admin/dashboard",
        "/admin/accounts",
        "/admin/edit_table",
    ):
        resp = ana.get(path)
        assert resp.status_code == 302 and "/admin/login" in resp.location, path
    for path in ("/admin/accounts", "/admin/accounts/x/password"):
        assert "/admin/login" in ana.post(path, data={"username": "x"}).location


def test_an_accounts_alerts_go_only_to_its_own_address(ana):
    today = date.today()
    budget = {"category": "Food", "monthly_amount": 10, "year": today.year}
    assert ana.post("/budgets", json=budget).status_code in (200, 201)
    ana.post(
        "/add_expense",
        json={
            "date": today.isoformat(),
            "category": "Food",
            "item": "x",
            "location": "",
            "price": 50,
            "currency": "SGD",
        },
    )
    config = {"smtp_host": "mail.test", "alert_email_to": "admin@example.com"}
    with (
        patch("setup.setup_stg._load_config", return_value=config),
        patch("setup.notify._open_secure_connection") as connect,
    ):
        assert "alert-danger" in ana.get("/").get_data(as_text=True)
        connect.assert_not_called()

        for bad in ("nope", "a@b.com, c@d.com", "a@b.com\nBcc: c@d.com", "<a@b.com>"):
            resp = ana.post(SETTINGS, data={"email": bad}, follow_redirects=True)
            assert "Enter one email address" in resp.get_data(as_text=True), bad
        ana.get("/")
        connect.assert_not_called()

        ana.post(SETTINGS, data={"email": " ana@example.com "})
        assert "ana@example.com" in ana.get(SETTINGS).get_data(as_text=True)
        ana.get("/")
        send = connect.return_value.__enter__.return_value.send_message
        (message,) = send.call_args.args
        assert message["To"] == "ana@example.com"
        assert "admin@example.com" not in str(message)


def test_an_account_manages_its_own_categories_and_currency(owner, ana, tmp_db_dir):
    page = "/admin/categories"
    ana.post(page, data={"name": "Ana-category"})
    assert "Ana-category" in ana.get(page).get_data(as_text=True)
    assert "Ana-category" not in owner.get(page).get_data(as_text=True)
    resp = ana.post("/admin/home_currency", data={"currency": "EUR"})
    assert resp.location == SETTINGS
    assert "<strong>EUR</strong>" in ana.get("/").get_data(as_text=True)
    assert "777.77" in owner.get("/expenses?year=2025").get_data(as_text=True)
    with sqlite3.connect(tmp_db_dir / "finance.db") as conn:
        sql = "SELECT value FROM schema_meta WHERE key = 'home_currency'"
        assert conn.execute(sql).fetchone() is None


def test_an_account_imports_excel_into_its_own_data(
    ana,
    tmp_db_dir,
    mock_excel_file,  # noqa: F811
):
    with mock_excel_file.open("rb") as book:
        ana.post("/upload_excel", data={"excel_file": (book, "book.xlsx")})
    assert "Groceries" in ana.get("/expenses?year=2023").get_data(as_text=True)
    assert _rows(tmp_db_dir / "finance.db") == [[], [], [], []]


def test_the_everyday_login_still_cannot_manage_the_shared_data(app):
    client, _ = _login(app, "everyday", "everyday-password")
    for path in ("/admin/categories", "/upload_excel"):
        assert "/admin/login" in client.get(path).location
    resp = client.post("/admin/home_currency", data={"currency": "EUR"})
    assert "/admin/login" in resp.location
    assert client.get(SETTINGS).status_code == 404


def test_admin_adds_resets_and_turns_off(app, admin_client):
    form = {"username": "  Cy  ", "password": PASSWORD}
    admin_client.post("/admin/accounts", data=form)
    (cy,) = accounts.list_accounts()
    assert cy.username == "Cy" and PASSWORD not in cy.password_hash
    client, _ = _login(app, "cy")
    assert client.get("/expenses").status_code == 200

    admin_client.post(f"/admin/accounts/{cy.id}/password", data={"password": "new" * 4})
    assert client.get("/expenses").status_code == 302  # signed out
    assert _login(app, "cy")[1].status_code == 200  # the old password fails
    client, resp = _login(app, "cy", "new" * 4)
    assert resp.status_code == 302

    admin_client.post(f"/admin/accounts/{cy.id}/active", data={"active": "0"})
    assert client.get("/expenses").status_code == 302
    assert _login(app, "cy", "new" * 4)[1].status_code == 200
    admin_client.post(f"/admin/accounts/{cy.id}/active", data={"active": "1"})
    assert _login(app, "cy", "new" * 4)[1].status_code == 302


@pytest.mark.parametrize(
    ("username", "password", "message"),
    [
        ("BOSS", PASSWORD, "is taken"),
        ("Everyday", PASSWORD, "is taken"),
        ("ANA", PASSWORD, "is taken"),
        ("dee", "short", "at least 8 characters"),
        ("   ", PASSWORD, "Enter a username"),
        ("x" * 51, PASSWORD, "at most 50 characters"),
    ],
)
def test_bad_new_accounts_are_refused(admin_client, username, password, message):
    accounts.add("Ana", PASSWORD, [])
    resp = admin_client.post(
        "/admin/accounts", data={"username": username, "password": password}
    )
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)
    assert len(accounts.list_accounts()) == 1


def test_changing_a_password_signs_out_other_devices(app, ana):
    other, _ = _login(app, "Ana")
    url = "/account/password"
    for form, message in (
        ({"current": "wrong", "password": "n" * 9, "repeat": "n" * 9}, "is wrong"),
        ({"current": PASSWORD, "password": "n" * 9, "repeat": "m" * 9}, "not match"),
        ({"current": PASSWORD, "password": "n", "repeat": "n"}, "at least 8"),
    ):
        resp = ana.post(url, data=form)
        assert resp.status_code == 400 and message in resp.get_data(as_text=True)
    assert other.get("/").status_code == 200
    form = {"current": PASSWORD, "password": "n" * 9, "repeat": "n" * 9}
    assert ana.post(url, data=form).status_code == 302
    assert ana.get("/").status_code == 200
    assert other.get("/").status_code == 302


def test_configured_logins_have_no_password_page(logged_in_client):
    assert logged_in_client.get("/account/password").status_code == 404


def test_own_login_does_not_reset_guesses_at_the_admin(app, ana):
    client = app.test_client()
    for _ in range(4):
        client.post("/login", data={"username": "boss", "password": "guess"})
    client.post("/login", data={"username": "ana", "password": PASSWORD})
    client.post("/login", data={"username": "boss", "password": "guess"})
    resp = client.post("/login", data={"username": ADMIN[0], "password": ADMIN[1]})
    assert resp.status_code == 429


def test_switching_login_switches_data(app, ana, owner):
    ana.post("/admin/login", data={"username": ADMIN[0], "password": ADMIN[1]})
    assert SECRET in ana.get("/expenses?year=2025").get_data(as_text=True)
    ana.get("/logout")
    ana.post("/login", data={"username": "ana", "password": PASSWORD})
    assert SECRET not in ana.get("/expenses?year=2025").get_data(as_text=True)
    assert ana.get("/admin/dashboard").status_code == 302


@pytest.mark.parametrize("path", ["/account/password", SETTINGS, "/admin/categories"])
def test_account_pages_are_labelled_and_translatable(ana, monkeypatch, path):
    config = {"smtp_host": "mail.test"}
    monkeypatch.setattr("setup.setup_stg._load_config", lambda: config)
    html = ana.get(path).get_data(as_text=True)
    page = _Page(html)
    assert page.h1 == 1
    assert all(f.get("id") in page.labels or f.get("aria-label") for f in page.fields)
    monkeypatch.setattr("flask_babel.Domain.get_translations", lambda self: _Marking())
    html = ana.get(path).get_data(as_text=True)
    # The person's own name is data, not text to translate.
    assert _Unmarked(html.replace("Ana", "")).found == []

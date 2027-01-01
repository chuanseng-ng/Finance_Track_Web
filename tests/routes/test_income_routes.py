"""The Income page: salary history with employer, and salary edits."""

import sqlite3
from contextlib import closing
from datetime import date, timedelta

from repository import salary as salary_repo
from repository.common import MAX_TEXT_LENGTH
from setup.migrations import MIGRATIONS
from tests.routes.conftest import seed_salary

_TODAY = date.today()


def _ago(days):
    return (_TODAY - timedelta(days=days)).isoformat()


def test_employer_is_stored(logged_in_client, tmp_db_dir):
    resp = seed_salary(logged_in_client, employer="  Acme Pte Ltd ")
    assert resp.status_code == 200
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute("SELECT employer FROM salary").fetchone()
    assert row == ("Acme Pte Ltd",)


def test_employer_is_optional(logged_in_client, tmp_db_dir):
    assert seed_salary(logged_in_client).status_code == 200
    assert salary_repo.list_salaries()[0].employer == ""


def test_employer_too_long(logged_in_client):
    resp = seed_salary(logged_in_client, employer="e" * (MAX_TEXT_LENGTH + 1))
    assert resp.status_code == 400
    assert "Employer must be at most" in resp.get_json()["error"]


def test_income_page_lists_current_and_previous(logged_in_client):
    seed_salary(logged_in_client, start_date=_ago(400), amount=4000, employer="OldCo")
    seed_salary(
        logged_in_client,
        start_date=_ago(30),
        amount=5200,
        currency="USD",
        employer="NewCo",
    )
    html = logged_in_client.get("/income").get_data(as_text=True)
    assert html.index("NewCo") < html.index("OldCo")  # newest first
    assert html.count('badge text-bg-success">Current') == 1
    current_row = html[html.index('data-employer="NewCo"') :]
    assert "Current" in current_row[: current_row.index("</tr>")]
    assert "5,200.00 USD" in html and "SGD 4,000.00" in html
    # The old salary ended the day before the new one started.
    assert _ago(31) in html
    assert 'id="current-salary-details"' in html


def test_income_page_empty(logged_in_client):
    html = logged_in_client.get("/income").get_data(as_text=True)
    assert "No salaries yet" in html
    assert "No salary is active today" in html


def test_income_needs_login(client):
    assert client.get("/income").status_code == 302


def test_dashboard_links_to_income_and_drops_salary_form(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)
    assert 'href="/income"' in html
    assert 'id="salary-form"' not in html


def test_edit_salary_sets_employer_and_amount(logged_in_client):
    seed_salary(logged_in_client, start_date=_ago(10), amount=3000)
    sid = salary_repo.list_salaries()[0].id
    resp = logged_in_client.post(
        f"/salary/{sid}/edit",
        json={"employer": "Initech", "amount": 3100.5, "currency": "EUR"},
    )
    assert resp.status_code == 200, resp.get_json()
    s = salary_repo.list_salaries()[0]
    assert (s.employer, s.ori_amount, s.currency, s.start_date) == (
        "Initech",
        3100.5,
        "EUR",
        _ago(10),
    )


def test_edit_salary_validation(logged_in_client):
    seed_salary(logged_in_client)
    sid = salary_repo.list_salaries()[0].id
    url = f"/salary/{sid}/edit"
    assert logged_in_client.post(url, json={"amount": 1}).status_code == 400
    assert (
        logged_in_client.post(url, json={"amount": 0, "currency": "SGD"}).status_code
        == 400
    )
    assert (
        logged_in_client.post(url, json={"amount": 1, "currency": "XYZ"}).status_code
        == 400
    )
    long = {"amount": 1, "currency": "SGD", "employer": "e" * (MAX_TEXT_LENGTH + 1)}
    assert logged_in_client.post(url, json=long).status_code == 400
    missing = logged_in_client.post(
        "/salary/9999/edit", json={"amount": 1, "currency": "SGD"}
    )
    assert missing.status_code == 404


def test_employer_migration_is_idempotent():
    """v6 adds salary.employer once; re-running it (user_version reset) is a
    no-op and existing rows keep a NULL employer."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE salary (id INTEGER PRIMARY KEY, start_date TEXT, "
        "end_date TEXT, amount INTEGER, ori_amount INTEGER, currency TEXT)"
    )
    conn.execute("INSERT INTO salary VALUES (1, '2024-01-01', '', 100, 100, 'SGD')")
    conn.commit()
    step = dict(MIGRATIONS)[6]
    cur = conn.cursor()
    step(cur)
    step(cur)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(salary)")]
    assert cols.count("employer") == 1
    assert conn.execute("SELECT employer FROM salary").fetchone() == (None,)


def test_delete_salary_reopens_the_one_before(logged_in_client):
    seed_salary(logged_in_client, start_date=_ago(400), amount=4000)
    seed_salary(logged_in_client, start_date=_ago(30), amount=5200)
    mistaken = salary_repo.list_salaries()[0].id
    assert f"/salary/{mistaken}/delete" in logged_in_client.get("/income").text
    url = f"/salary/{mistaken}/delete"
    assert logged_in_client.post(url, json={}).get_json()["success"] is True
    (left,) = salary_repo.list_salaries()
    assert left.is_current and left.end_date == ""
    assert logged_in_client.post(url, json={}).status_code == 404


def test_second_salary_on_the_same_day_is_refused(logged_in_client):
    seed_salary(logged_in_client, start_date=_ago(30))
    resp = seed_salary(logged_in_client, start_date=_ago(30))
    assert resp.status_code == 400
    assert "already starts on that date" in resp.get_json()["error"]

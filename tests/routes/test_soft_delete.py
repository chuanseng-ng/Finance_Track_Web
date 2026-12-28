"""Soft delete: delete hides a row from every read path; restore and purge."""

import csv
import io
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd
import pytest

from repository import budgets as budget_repo
from repository import common
from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from repository import trash as trash_repo
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring

_TODAY = date.today()
_YEAR = _TODAY.year
_MONTH = f"{_TODAY.month:02d}"
_DAY1 = f"{_YEAR}-{_MONTH}-01"


def _db(tmp_db_dir):
    return closing(sqlite3.connect(str(tmp_db_dir / "finance.db")))


def _id(tmp_db_dir, table, where="1=1"):
    with _db(tmp_db_dir) as conn:
        return conn.execute(f"SELECT MAX(id) FROM {table} WHERE {where}").fetchone()[0]


def _deleted_at(tmp_db_dir, table, row_id):
    with _db(tmp_db_dir) as conn:
        return conn.execute(
            f"SELECT deleted_at FROM {table} WHERE id = ?", (row_id,)
        ).fetchone()


def _spending(client):
    """The dashboard's "Current Month's Spending" figure, as rendered."""
    body = client.get("/").data.decode()
    marker = '<p class="metric-value"><span class="metric-unit">SGD</span>'
    start = body.index(marker) + len(marker)
    return float(body[start : body.index("<", start)])


def _set_clock(monkeypatch, moment):
    monkeypatch.setattr(common, "utc_now", lambda: moment)


# --- expenses ----------------------------------------------------------------


@pytest.fixture
def deleted_expense(logged_in_client, tmp_db_dir):
    """Seed a kept and a to-be-deleted expense this month; delete the latter."""
    seed_expense(logged_in_client, date=_DAY1, item="Kept", category="Food", price=10.0)
    seed_expense(logged_in_client, date=_DAY1, item="Gone", category="Toys", price=7.0)
    gone = _id(tmp_db_dir, "expenses", "item = 'Gone'")
    assert _spending(logged_in_client) == pytest.approx(17.0)
    resp = logged_in_client.post(f"/expense/{gone}/delete", json={"year": _YEAR})
    assert resp.status_code == 200
    assert resp.json["restore_url"] == f"/expense/{gone}/restore"
    return gone


def test_deleted_expense_hidden_from_dashboard_total(logged_in_client, deleted_expense):
    assert _spending(logged_in_client) == pytest.approx(10.0)


def test_deleted_expense_hidden_from_list(logged_in_client, deleted_expense):
    body = logged_in_client.get(f"/expenses?year={_YEAR}").data
    assert b"Kept" in body
    assert b"Gone" not in body
    # Its category no longer appears in the filter dropdown either (it is
    # still a listed category, so the edit dialog's drop-down offers it).
    filter_select = re.search(
        rb'<select id="f-category" name="category".*?</select>', body, re.S
    )
    assert filter_select is not None
    assert b"Toys" not in filter_select.group(0)


def test_deleted_expense_hidden_from_export(logged_in_client, deleted_expense):
    resp = logged_in_client.get(f"/export?year={_YEAR}&format=csv")
    rows = list(csv.DictReader(io.StringIO(resp.data.decode())))
    assert [r["item"] for r in rows] == ["Kept"]
    # The soft-delete column is internal: not exported.
    assert "deleted_at" not in rows[0]

    resp = logged_in_client.get(f"/export?year={_YEAR}&format=xlsx")
    df = pd.read_excel(io.BytesIO(resp.data))
    assert list(df["item"]) == ["Kept"]
    assert "deleted_at" not in df.columns


def test_deleted_expense_hidden_from_plot_aggregates(deleted_expense):
    assert expense_repo.category_totals(_YEAR, _MONTH) == [("Food", 10.0)]
    assert expense_repo.daily_totals(_YEAR, _MONTH) == [(1, 10.0)]
    assert expense_repo.monthly_totals(_YEAR) == [(_TODAY.month, 10.0)]
    assert expense_repo.range_daily_totals(_DAY1, _DAY1) == [(_DAY1, 10.0)]
    assert expense_repo.categories(_YEAR) == ["Food"]
    summary = expense_repo.month_summary(_YEAR, _MONTH)
    assert summary.total_sgd == 10.0
    assert summary.by_category == [("Food", 10.0)]
    assert summary.by_currency == [("SGD", 10.0, 10.0)]
    assert summary.by_category_currency == [("Food", "SGD", 10.0, 10.0)]


def test_deleted_expense_hidden_from_admin_grid(admin_client, deleted_expense):
    rows, columns = expense_repo.expenses_between(_YEAR, _DAY1, _DAY1)
    assert [r[3] for r in rows] == ["Kept"]
    assert "deleted_at" not in columns
    body = admin_client.get(
        f"/admin/edit_table?year={_YEAR}&start_date={_DAY1}&end_date={_DAY1}"
    ).data
    assert b"Kept" in body
    assert b"Gone" not in body


def test_deleted_expense_cannot_be_edited_or_deleted_again(
    logged_in_client, deleted_expense
):
    resp = logged_in_client.post(
        f"/expense/{deleted_expense}/edit",
        json={"year": _YEAR, "column": "item", "value": "x"},
    )
    assert resp.status_code == 404
    resp = logged_in_client.post(
        f"/expense/{deleted_expense}/delete", json={"year": _YEAR}
    )
    assert resp.status_code == 404


def test_restore_expense(logged_in_client, tmp_db_dir, deleted_expense):
    resp = logged_in_client.post(f"/expense/{deleted_expense}/restore")
    assert resp.status_code == 200
    assert resp.json == {"success": True, "id": deleted_expense, "type": "expense"}
    assert _deleted_at(tmp_db_dir, "expenses", deleted_expense) == (None,)
    assert _spending(logged_in_client) == pytest.approx(17.0)
    assert b"Gone" in logged_in_client.get(f"/expenses?year={_YEAR}").data
    # A live row cannot be restored again.
    resp = logged_in_client.post(f"/expense/{deleted_expense}/restore")
    assert resp.status_code == 404


def test_restore_unknown_ids_404(logged_in_client):
    for url in ("/expense/999/restore", "/recurring/999/restore"):
        resp = logged_in_client.post(url)
        assert resp.status_code == 404
        assert resp.json == {"error": "Record not found."}
    resp = logged_in_client.post("/budgets/999/restore")
    assert resp.status_code == 404
    assert resp.json == {"error": "Budget not found."}


def test_soft_delete_sets_utc_timestamp(logged_in_client, tmp_db_dir, monkeypatch):
    _set_clock(monkeypatch, datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc))
    seed_expense(logged_in_client, date=_DAY1)
    row_id = _id(tmp_db_dir, "expenses")
    logged_in_client.post(f"/expense/{row_id}/delete", json={"year": _YEAR})
    assert _deleted_at(tmp_db_dir, "expenses", row_id) == ("2026-03-04 05:06:07",)


def test_deleted_stamp_converts_to_utc():
    sgt = timezone(timedelta(hours=8))
    moment = datetime(2026, 1, 1, 8, 0, 0, tzinfo=sgt)
    assert common.deleted_stamp(moment) == "2026-01-01 00:00:00"
    assert common.deleted_stamp(datetime(2026, 1, 1)) == "2026-01-01 00:00:00"


# --- recurring ---------------------------------------------------------------


def test_recurring_delete_hidden_and_restore(logged_in_client, tmp_db_dir):
    seed_recurring(
        logged_in_client,
        start_date=_DAY1,
        end_date="",
        item="Streaming",
        price=12.0,
    )
    rec_id = _id(tmp_db_dir, "recurring_expenses")
    assert _spending(logged_in_client) == pytest.approx(12.0)

    resp = logged_in_client.post(f"/recurring/{rec_id}/delete", json={"year": _YEAR})
    assert resp.status_code == 200
    assert _spending(logged_in_client) == pytest.approx(0.0)
    assert recurring_repo.active_totals(_DAY1, _DAY1).total_sgd == 0.0
    assert recurring_repo.list_recurring() == []
    assert b"Streaming" not in logged_in_client.get("/recurring").data
    # Editing a deleted recurring row is a 404.
    resp = logged_in_client.post(
        f"/recurring/{rec_id}/edit",
        json={
            "year": _YEAR,
            "category": "c",
            "item": "i",
            "location": "l",
            "price": 1,
            "currency": "SGD",
        },
    )
    assert resp.status_code == 404

    resp = logged_in_client.post(f"/recurring/{rec_id}/restore")
    assert resp.status_code == 200
    assert resp.json == {"success": True, "id": rec_id, "type": "recurring"}
    assert _spending(logged_in_client) == pytest.approx(12.0)
    assert b"Streaming" in logged_in_client.get("/recurring").data


# --- budgets -----------------------------------------------------------------


@patch("routes.index_routes.get_smtp_config", return_value=None)
@patch("routes.index_routes.get_budget_alert_threshold", return_value=90.0)
def test_budget_delete_hides_list_and_alert_then_restore(
    _thresh, _smtp, logged_in_client, tmp_db_dir
):
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    seed_expense(logged_in_client, date=_DAY1, category="Food", price=95.0)
    alert = b"<strong>Budget alert:</strong>"
    assert alert in logged_in_client.get("/").data
    budget_id = _id(tmp_db_dir, "budgets")

    resp = logged_in_client.post(f"/budgets/{budget_id}/delete", json={"year": _YEAR})
    assert resp.status_code == 200
    assert alert not in logged_in_client.get("/").data
    assert budget_repo.list_budgets(_YEAR) == []
    assert f'id="brow-{budget_id}"'.encode() not in (
        logged_in_client.get(f"/budgets?year={_YEAR}").data
    )

    resp = logged_in_client.post(f"/budgets/{budget_id}/restore")
    assert resp.status_code == 200
    assert resp.json == {"success": True, "id": budget_id, "type": "budget"}
    assert budget_repo.list_budgets(_YEAR) == [(budget_id, "Food", 100.0)]
    assert alert in logged_in_client.get("/").data


def test_budget_readd_revives_deleted_row(logged_in_client, tmp_db_dir):
    """Re-adding a deleted (year, category) revives that row with the new amount."""
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    budget_id = _id(tmp_db_dir, "budgets")
    logged_in_client.post(f"/budgets/{budget_id}/delete", json={"year": _YEAR})
    assert [i.kind for i in trash_repo.list_deleted()] == ["budget"]

    resp = seed_budget(
        logged_in_client, category="Food", monthly_amount=250.0, year=_YEAR
    )
    assert resp.status_code == 200
    with _db(tmp_db_dir) as conn:
        assert conn.execute(
            "SELECT id, monthly_amount, deleted_at FROM budgets"
        ).fetchall() == [(budget_id, 25000, None)]
    assert budget_repo.list_budgets(_YEAR) == [(budget_id, "Food", 250.0)]
    assert trash_repo.list_deleted() == []
    # A stale Undo for the old delete finds nothing to restore.
    assert logged_in_client.post(f"/budgets/{budget_id}/restore").status_code == 404


def test_budget_same_category_other_year_is_independent(logged_in_client, tmp_db_dir):
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    first = _id(tmp_db_dir, "budgets")
    logged_in_client.post(f"/budgets/{first}/delete", json={"year": _YEAR})
    seed_budget(logged_in_client, category="Food", monthly_amount=50.0, year=_YEAR - 1)
    assert budget_repo.list_budgets(_YEAR - 1)[0][1:] == ("Food", 50.0)
    assert [i.id for i in trash_repo.list_deleted()] == [first]


# --- Recently deleted page, purge ---------------------------------------------


def test_deleted_page_lists_all_kinds(logged_in_client, tmp_db_dir, monkeypatch):
    seed_expense(logged_in_client, date=_DAY1, item="Lunch", location="Cafe")
    seed_recurring(logged_in_client, start_date=_DAY1, end_date="", item="Gym")
    seed_budget(logged_in_client, category="Travel", year=_YEAR)
    ids = {
        "expense": _id(tmp_db_dir, "expenses"),
        "recurring": _id(tmp_db_dir, "recurring_expenses"),
        "budget": _id(tmp_db_dir, "budgets"),
    }
    base = datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
    _set_clock(monkeypatch, base)
    logged_in_client.post(f"/expense/{ids['expense']}/delete", json={"year": _YEAR})
    _set_clock(monkeypatch, base + timedelta(minutes=1))
    logged_in_client.post(f"/recurring/{ids['recurring']}/delete", json={"year": _YEAR})
    _set_clock(monkeypatch, base + timedelta(minutes=2))
    logged_in_client.post(f"/budgets/{ids['budget']}/delete", json={"year": _YEAR})

    items = trash_repo.list_deleted()
    # Most recently deleted first.
    assert [(i.kind, i.id) for i in items] == [
        ("budget", ids["budget"]),
        ("recurring", ids["recurring"]),
        ("expense", ids["expense"]),
    ]
    assert items[2].description == "Lunch @ Cafe"
    assert items[1].when == f"{_DAY1} to open-ended"
    assert items[0].when == str(_YEAR)

    body = logged_in_client.get("/deleted").data.decode()
    assert "Recently Deleted" in body
    assert "Lunch @ Cafe" in body
    assert "Gym" in body
    assert "Travel" in body
    assert f'data-ft-restore="/expense/{ids["expense"]}/restore"' in body
    assert f'data-ft-restore="/recurring/{ids["recurring"]}/restore"' in body
    assert f'data-ft-restore="/budgets/{ids["budget"]}/restore"' in body
    assert f'data-ft-purge="/deleted/budget/{ids["budget"]}/purge"' in body
    # No inline event handlers (strict script-src CSP later).
    assert "onclick" not in body


def test_deleted_page_marks_up_utc_time_for_local_display(
    logged_in_client, tmp_db_dir, monkeypatch
):
    """deleted_at is emitted as an ISO-8601 UTC <time> with a readable fallback."""
    seed_expense(logged_in_client, date=_DAY1, item="Lunch")
    row_id = _id(tmp_db_dir, "expenses")
    _set_clock(monkeypatch, datetime(2026, 5, 1, 12, 34, 56, tzinfo=timezone.utc))
    logged_in_client.post(f"/expense/{row_id}/delete", json={"year": _YEAR})

    body = logged_in_client.get("/deleted").data.decode()
    assert (
        '<time datetime="2026-05-01T12:34:56Z" data-ft-localtime '
        'title="2026-05-01 12:34:56 UTC">2026-05-01 12:34:56 UTC</time>'
    ) in body
    assert "<th>Deleted</th>" in body
    assert '<script src="/static/localtime.js"></script>' in body


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        ("2026-05-01 12:34:56", "2026-05-01T12:34:56Z"),
        ("2026-05-01", None),
        ("", None),
        (None, None),
    ],
)
def test_deleted_at_iso(stamp, expected):
    assert common.deleted_at_iso(stamp) == expected


def test_deleted_page_empty(logged_in_client):
    body = logged_in_client.get("/deleted").data.decode()
    assert "Nothing has been deleted recently." in body
    assert 'id="ft-deleted-table" class="table-responsive d-none"' in body


def test_navbar_links_recently_deleted(logged_in_client):
    body = logged_in_client.get("/").data.decode()
    assert 'href="/deleted"' in body
    assert "/static/undo.js" in body


def test_purge_one_item(logged_in_client, tmp_db_dir):
    seed_expense(logged_in_client, date=_DAY1)
    row_id = _id(tmp_db_dir, "expenses")
    # A live row cannot be purged.
    resp = logged_in_client.post(f"/deleted/expense/{row_id}/purge")
    assert resp.status_code == 404
    logged_in_client.post(f"/expense/{row_id}/delete", json={"year": _YEAR})

    resp = logged_in_client.post(f"/deleted/expense/{row_id}/purge")
    assert resp.status_code == 200
    assert resp.json == {"success": True, "id": row_id, "type": "expense"}
    assert _deleted_at(tmp_db_dir, "expenses", row_id) is None
    assert logged_in_client.post(f"/expense/{row_id}/restore").status_code == 404


def test_purge_unknown_kind_404(logged_in_client):
    resp = logged_in_client.post("/deleted/salary/1/purge")
    assert resp.status_code == 404
    assert resp.json == {"error": "Unknown item type."}


def test_trash_repo_rejects_unknown_kind():
    with pytest.raises(ValueError):
        trash_repo.restore("salary", 1)


def test_purge_expired_respects_retention(logged_in_client, tmp_db_dir, monkeypatch):
    """Rows deleted more than RETENTION_DAYS ago are purged; newer ones stay."""
    for item in ("Old", "New"):
        seed_expense(logged_in_client, date=_DAY1, item=item)
    seed_recurring(logged_in_client, start_date=_DAY1, end_date="", item="OldRec")
    seed_budget(logged_in_client, category="OldBudget", year=_YEAR)
    old = _id(tmp_db_dir, "expenses", "item = 'Old'")
    new = _id(tmp_db_dir, "expenses", "item = 'New'")
    rec = _id(tmp_db_dir, "recurring_expenses")
    bud = _id(tmp_db_dir, "budgets")

    t0 = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    _set_clock(monkeypatch, t0)
    logged_in_client.post(f"/expense/{old}/delete", json={"year": _YEAR})
    logged_in_client.post(f"/recurring/{rec}/delete", json={"year": _YEAR})
    logged_in_client.post(f"/budgets/{bud}/delete", json={"year": _YEAR})
    _set_clock(monkeypatch, t0 + timedelta(days=10))
    logged_in_client.post(f"/expense/{new}/delete", json={"year": _YEAR})

    days = trash_repo.RETENTION_DAYS
    # Exactly at the retention boundary nothing is due yet.
    assert trash_repo.purge_expired(now=t0 + timedelta(days=days)) == 0
    assert len(trash_repo.list_deleted()) == 4

    assert trash_repo.purge_expired(now=t0 + timedelta(days=days, seconds=1)) == 3
    assert [(i.kind, i.id) for i in trash_repo.list_deleted()] == [("expense", new)]
    # Live rows are never purged.
    seed_expense(logged_in_client, date=_DAY1, item="Live")
    assert trash_repo.purge_expired(now=t0 + timedelta(days=1000)) == 1
    assert trash_repo.list_deleted() == []
    assert [r[3] for r in expense_repo.filtered_expenses(_YEAR)[0]] == ["Live"]


def test_dashboard_load_purges_expired(logged_in_client, tmp_db_dir, monkeypatch):
    seed_expense(logged_in_client, date=_DAY1)
    row_id = _id(tmp_db_dir, "expenses")
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    _set_clock(monkeypatch, t0)
    logged_in_client.post(f"/expense/{row_id}/delete", json={"year": _YEAR})

    _set_clock(monkeypatch, t0 + timedelta(days=trash_repo.RETENTION_DAYS - 1))
    logged_in_client.get("/")
    assert _deleted_at(tmp_db_dir, "expenses", row_id) is not None

    _set_clock(monkeypatch, t0 + timedelta(days=trash_repo.RETENTION_DAYS + 1))
    logged_in_client.get("/")
    assert _deleted_at(tmp_db_dir, "expenses", row_id) is None


def test_deleted_page_load_purges_expired(logged_in_client, tmp_db_dir, monkeypatch):
    seed_expense(logged_in_client, date=_DAY1, item="Ancient")
    row_id = _id(tmp_db_dir, "expenses")
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    _set_clock(monkeypatch, t0)
    logged_in_client.post(f"/expense/{row_id}/delete", json={"year": _YEAR})
    _set_clock(monkeypatch, t0 + timedelta(days=trash_repo.RETENTION_DAYS + 1))
    assert b"Ancient" not in logged_in_client.get("/deleted").data
    assert _deleted_at(tmp_db_dir, "expenses", row_id) is None


def test_startup_purges_expired(tmp_db_dir, monkeypatch):
    from main import create_app

    create_app()  # creates nothing: no database yet
    assert trash_repo.purge_expired() == 0
    expense_repo.add_expense(_DAY1, "Food", "x", "y", 1, "SGD", 1)
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    _set_clock(monkeypatch, t0)
    expense_repo.delete_expense(_YEAR, 1)
    _set_clock(monkeypatch, t0 + timedelta(days=trash_repo.RETENTION_DAYS + 1))
    create_app()
    assert _deleted_at(tmp_db_dir, "expenses", 1) is None


def test_purge_failure_does_not_break_dashboard(logged_in_client, monkeypatch, caplog):
    def boom(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(trash_repo, "purge_expired", boom)
    assert logged_in_client.get("/").status_code == 200
    assert "Purging expired soft-deleted rows failed" in caplog.text


def test_deleted_page_db_error_returns_500(logged_in_client, monkeypatch):
    def boom():
        raise sqlite3.DatabaseError("corrupt")

    monkeypatch.setattr(trash_repo, "list_deleted", boom)
    assert logged_in_client.get("/deleted").status_code == 500


def test_trash_functions_without_database(tmp_db_dir):
    """No finance.db yet: nothing to list, restore, purge; nothing is created."""
    assert trash_repo.list_deleted() == []
    assert trash_repo.restore("expense", 1) is False
    assert trash_repo.purge("budget", 1) is False
    assert trash_repo.purge_expired() == 0
    assert not (tmp_db_dir / "finance.db").exists()


# --- auth / CSRF on the new routes ---------------------------------------------

_NEW_POSTS = [
    "/expense/1/restore",
    "/recurring/1/restore",
    "/budgets/1/restore",
    "/deleted/expense/1/purge",
]


@pytest.mark.parametrize("url", ["/deleted", *_NEW_POSTS])
def test_new_routes_require_login(client, url):
    resp = client.get(url) if url == "/deleted" else client.post(url)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


@pytest.mark.parametrize("url", _NEW_POSTS)
def test_new_posts_require_csrf_token(app, url):
    app.config["WTF_CSRF_ENABLED"] = True
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["logged_in"] = True
    resp = client.post(url, json={})
    assert resp.status_code == 400
    # The app's CSRF error handler (not a route's own 400) answered.
    assert "Reload the page and try again" in resp.get_json()["error"]


def test_restore_url_rejects_unknown_kind(app):
    from routes.trash_routes import restore_url

    with app.test_request_context():
        with pytest.raises(ValueError):
            restore_url("salary", 1)


@pytest.mark.parametrize(
    ("url", "target"),
    [
        ("/deleted/expense/1/purge", "purge"),
        ("/expense/1/restore", "restore"),
        ("/recurring/1/restore", "restore"),
        ("/budgets/1/restore", "restore"),
    ],
)
def test_restore_and_purge_db_error_returns_500(
    logged_in_client, monkeypatch, url, target
):
    def boom(*_args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(trash_repo, target, boom)
    resp = logged_in_client.post(url)
    assert resp.status_code == 500
    assert resp.json == {"error": "An internal error has occurred!"}

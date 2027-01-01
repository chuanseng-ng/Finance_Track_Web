"""Integration tests for plot routes against a real SQLite DB."""

import sqlite3
from datetime import date
from unittest.mock import patch

from tests.routes.conftest import seed_expense, seed_recurring

_YEAR = date.today().year
_MONTH = f"{date.today().month:02d}"


def test_plot_expenditure_success(logged_in_client, tmp_db_dir):
    """GET /plot_expenditure renders the graph page with real DB data."""
    seed_expense(logged_in_client, date=f"{_YEAR}-{_MONTH}-01", price=100.0)
    response = logged_in_client.get("/plot_expenditure")
    assert response.status_code == 200
    assert b"Expenditure Plots" in response.data


def test_plot_expenditure_no_data(logged_in_client):
    """GET /plot_expenditure renders the page even with an empty expense table."""
    response = logged_in_client.get("/plot_expenditure")
    assert response.status_code == 200
    assert b"Expenditure Plots" in response.data


@patch(
    "repository.expenses.read_db",
    side_effect=sqlite3.DatabaseError("Mocked DB failure"),
)
def test_plot_expenditure_error(mock_get_db, logged_in_client):
    """GET /plot_expenditure returns 500 when DB raises."""
    response = logged_in_client.get("/plot_expenditure")
    assert response.status_code == 500
    assert "Something went wrong" in response.get_data(as_text=True)


def test_plot_custom_expenditure_success(logged_in_client):
    """GET /plot_custom_expenditure renders chart for a real date range."""
    seed_expense(logged_in_client, date="2025-03-01", price=150.0)
    response = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2025-03-01&end_date=2025-03-31"
    )
    assert response.status_code == 200


def test_plot_custom_expenditure_form(logged_in_client):
    """With no dates, Reports > Custom date range shows the form (this month)."""
    response = logged_in_client.get("/plot_custom_expenditure")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="custom-range-form"' in html
    assert "data-ft-plot" not in html


def test_plot_custom_expenditure_one_date_missing(logged_in_client):
    """Only one of the two dates is a 400."""
    response = logged_in_client.get("/plot_custom_expenditure?start_date=2025-01-01")
    assert response.status_code == 400
    assert "Choose both a From and a To date." in response.get_data(as_text=True)


@patch(
    "repository.expenses.read_db",
    side_effect=sqlite3.DatabaseError("Mocked DB failure"),
)
def test_plot_custom_expenditure_error(mock_read_db, logged_in_client):
    """GET /plot_custom_expenditure returns 500 when DB raises."""
    response = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2025-03-01&end_date=2025-03-02"
    )
    assert response.status_code == 500
    assert "Something went wrong" in response.get_data(as_text=True)


def test_plot_category_breakdown_with_data(logged_in_client, tmp_db_dir):
    """GET /plot_category_breakdown renders chart when expenses exist."""
    seed_expense(logged_in_client, date="2025-05-01", category="Food", price=120.0)
    response = logged_in_client.get("/plot_category_breakdown?year=2025&month=05")
    assert response.status_code == 200
    assert b"Category Breakdown" in response.data


def test_plot_category_breakdown_empty(logged_in_client):
    """GET /plot_category_breakdown renders empty-state chart."""
    response = logged_in_client.get("/plot_category_breakdown")
    assert response.status_code == 200
    assert b"Category Breakdown" in response.data


def test_plot_expenditure_month_filters_by_year(logged_in_client):
    """The daily series ignores a wrong-year row with the same month (#145)."""
    from tests.routes.test_index_routes import _MONTH, _YEAR, _insert_raw_expense

    _insert_raw_expense(f"{_YEAR}-{_MONTH}-02", 1234)
    _insert_raw_expense(f"{_YEAR - 1}-{_MONTH}-03", 987654)
    response = logged_in_client.get("/plot_expenditure")
    assert response.status_code == 200
    assert b"12.34" in response.data
    assert b"9876.54" not in response.data


def test_plot_category_breakdown_includes_recurring(logged_in_client, tmp_db_dir):
    """The month's recurring share is its own, labelled slice."""
    seed_recurring(
        logged_in_client,
        start_date=f"{_YEAR}-01-01",
        end_date="",
        category="Phone",
        price=30.0,
    )
    resp = logged_in_client.get(f"/plot_category_breakdown?year={_YEAR}&month={_MONTH}")
    assert resp.status_code == 200
    assert "Phone (recurring)" in resp.get_data(as_text=True)


def test_year_chart_includes_recurring_costs(logged_in_client):
    """Each month so far counts its recurring costs; the daily chart does not."""
    year = date.today().year
    seed_recurring(
        logged_in_client, start_date=f"{year}-01-01", end_date="", price=77.25
    )
    body = logged_in_client.get("/plot_expenditure").get_data(as_text=True)
    assert body.count('<td class="cell-num">77.25</td>') == date.today().month

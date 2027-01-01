"""Budgets page spend/progress and in-row edits; admin dashboard figures."""

from __future__ import annotations

import sqlite3
from datetime import date
from unittest.mock import patch

import pytest

from repository import budgets as budget_repo
from repository import system as system_repo
from routes.admin_routes import human_size
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring, seed_salary
from tests.routes.test_index_routes import _upload, _xlsx_bytes

THIS_YEAR = date.today().year


def test_progress_helper_colours_and_real_percent():
    rows = [(1, "Food", 100.0), (2, "Fun", 100.0), (3, "Rent", 100.0), (4, "Zero", 0)]
    entries = budget_repo.progress(rows, {"Food": 30, "Fun": 75, "Rent": 120.5})
    assert [e["color"] for e in entries] == [
        "bg-success",
        "bg-warning",
        "bg-danger",
        "bg-success",
    ]
    assert entries[2]["pct"] == 120.5  # not capped
    assert entries[3]["pct"] == 0  # no divide by zero
    assert entries[0]["id"] == 1 and entries[0]["spent"] == 30


def test_budgets_page_shows_this_months_spend(logged_in_client):
    today = date.today().isoformat()
    seed_budget(logged_in_client, category="Food", monthly_amount=50, year=THIS_YEAR)
    seed_expense(logged_in_client, category="Food", price=60, date=today)
    page = logged_in_client.get("/budgets").get_data(as_text=True)
    month_label = date.today().strftime("%B %Y")
    assert f"Spent in {month_label}" in page
    assert "SGD 60.00 of 50.00 (120.0%)" in page
    assert 'data-pct="120.0"' in page
    assert "bg-danger" in page
    assert 'class="ft-budget-edit d-none"' in page


def test_budgets_page_past_year_uses_december(logged_in_client):
    seed_budget(logged_in_client, category="Food", monthly_amount=100, year=2024)
    seed_expense(logged_in_client, category="Food", price=25, date="2024-12-03")
    seed_expense(logged_in_client, category="Food", price=99, date="2024-11-03")
    page = logged_in_client.get("/budgets?year=2024").get_data(as_text=True)
    assert "Spent in December 2024" in page
    assert "SGD 25.00 of 100.00 (25.0%)" in page


def test_budgets_year_arrows(logged_in_client):
    page = logged_in_client.get(f"/budgets?year={THIS_YEAR}").get_data(as_text=True)
    assert f"year={THIS_YEAR - 1}" in page and f"year={THIS_YEAR + 1}" in page
    nxt = logged_in_client.get(f"/budgets?year={THIS_YEAR + 1}").get_data(as_text=True)
    assert 'id="ft-year-next"' not in nxt
    assert "Spent in" not in nxt  # no budgets yet
    first = logged_in_client.get("/budgets?year=2000").get_data(as_text=True)
    assert 'id="ft-year-prev"' not in first


def test_inline_edit_upserts_the_same_row(logged_in_client):
    seed_budget(logged_in_client, category="Food", monthly_amount=50, year=2025)
    ((bid, _, _),) = budget_repo.list_budgets(2025)
    seed_budget(logged_in_client, category="Food", monthly_amount=75.5, year=2025)
    assert budget_repo.list_budgets(2025) == [(bid, "Food", 75.5)]


def test_admin_dashboard_figures(admin_client):
    seed_expense(admin_client, date="2025-01-05")
    seed_expense(admin_client, date="2025-03-09", item="Dinner")
    seed_recurring(admin_client)
    seed_salary(admin_client)
    seed_budget(admin_client, year=2025)
    page = admin_client.get("/admin/dashboard").get_data(as_text=True)
    assert 'id="stat-expenses">2' in page
    assert "(2025-01-05 to 2025-03-09)" in page
    assert 'id="stat-recurring">1<' in page
    assert 'id="stat-salaries">1<' in page
    assert 'id="stat-budgets">1<' in page
    assert "None recorded" in page
    assert ".backup finance-backup.db" in page
    assert 'id="stat-deleted">0<' in page


def test_admin_dashboard_counts_deleted(admin_client):
    seed_expense(admin_client)
    stats = system_repo.stats()
    with sqlite3.connect(stats.db_path) as conn:
        conn.execute("UPDATE expenses SET deleted_at = '2025-05-02 00:00:00'")
    stats = system_repo.stats()
    assert stats.expenses == 0 and stats.deleted == 1
    assert stats.db_bytes > 0


def test_stats_without_database(tmp_db_dir):
    stats = system_repo.stats()
    assert stats.expenses == 0 and stats.db_bytes == 0 and stats.last_import is None


def test_excel_import_records_its_time(admin_client):
    _upload(admin_client, _xlsx_bytes())
    stats = system_repo.stats()
    assert stats.last_import
    page = admin_client.get("/admin/dashboard").get_data(as_text=True)
    assert "data-ft-localtime" in page and "None recorded" not in page


def test_admin_dashboard_survives_db_error(admin_client):
    with patch.object(system_repo, "stats", side_effect=sqlite3.DatabaseError("x")):
        response = admin_client.get("/admin/dashboard")
    assert response.status_code == 200
    assert b"could not be read" in response.data


@pytest.mark.parametrize(
    ("n", "text"),
    [(512, "512 bytes"), (2048, "2 KB"), (3 * 1024 * 1024 + 400_000, "3.4 MB")],
)
def test_human_size(n, text):
    assert human_size(n) == text


def test_budgets_count_recurring_costs(logged_in_client):
    """A monthly subscription uses up its category's budget, on both pages."""
    seed_budget(logged_in_client, category="Fun", monthly_amount=100, year=THIS_YEAR)
    seed_expense(
        logged_in_client, category="Fun", price=10, date=date.today().isoformat()
    )
    seed_recurring(
        logged_in_client,
        category="Fun",
        price=30,
        start_date=f"{THIS_YEAR}-01-01",
        end_date="",
    )
    for path in ("/", "/budgets"):
        page = logged_in_client.get(path).get_data(as_text=True)
        assert "SGD 40.00 of 100.00 (40.0%)" in page, path


@pytest.mark.parametrize("path", ["/", "/budgets"])
def test_last_years_budgets_carry_over_with_a_notice(logged_in_client, path):
    seed_budget(
        logged_in_client, category="Food", monthly_amount=80, year=THIS_YEAR - 1
    )
    notice = f"Carried 1 budget over from {THIS_YEAR - 1}"
    page = logged_in_client.get(path).get_data(as_text=True)
    assert notice in page and "of 80.00" in page
    assert notice not in logged_in_client.get(path).get_data(as_text=True)

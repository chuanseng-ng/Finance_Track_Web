"""Year validation, read-only GETs and many years of data (issue #142)."""

from datetime import date

from tests.routes.conftest import seed_expense, seed_recurring

_YEAR = date.today().year


def _db_files(tmp_db_dir):
    return sorted(p.name for p in tmp_db_dir.glob("*.db"))


def test_dashboard_with_fifteen_years(logged_in_client, tmp_db_dir):
    """Recurring rows starting in 15 different years are all counted (this used
    to need one file per year and hit SQLite's 10-ATTACH limit)."""
    years = list(range(_YEAR - 15, _YEAR))
    for year in years:
        resp = seed_recurring(
            logged_in_client,
            start_date=f"{year}-01-01",
            end_date="",
            item=f"Sub{year}",
            price=1.0,
        )
        assert resp.status_code == 200
    assert _db_files(tmp_db_dir) == ["finance.db"]

    resp = logged_in_client.get("/")
    assert resp.status_code == 200
    # 15 open-ended recurring rows x SGD 1.00 each.
    assert b'<span class="metric-unit">SGD</span>15.00' in resp.data

    resp = logged_in_client.get("/recurring")
    assert resp.status_code == 200
    for year in years:
        assert f"Sub{year}".encode() in resp.data


def test_get_expenses_out_of_range_year_creates_no_file(logged_in_client, tmp_db_dir):
    """GET /expenses?year=1500 is rejected and creates no file."""
    before = _db_files(tmp_db_dir)
    resp = logged_in_client.get("/expenses?year=1500")
    assert resp.status_code == 302
    assert _db_files(tmp_db_dir) == before


def test_get_expenses_missing_valid_year_creates_no_file(logged_in_client, tmp_db_dir):
    """A valid year without data renders empty and creates no file."""
    before = _db_files(tmp_db_dir)
    resp = logged_in_client.get("/expenses?year=2019")
    assert resp.status_code == 200
    assert _db_files(tmp_db_dir) == before


def test_get_expenses_invalid_month_redirects(logged_in_client):
    """An invalid month is rejected like an invalid year."""
    resp = logged_in_client.get(f"/expenses?year={_YEAR}&month=13")
    assert resp.status_code == 302


def test_category_breakdown_odd_year(logged_in_client, tmp_db_dir):
    """GET /plot_category_breakdown?year=99999999 -> 400, no file created."""
    before = _db_files(tmp_db_dir)
    resp = logged_in_client.get("/plot_category_breakdown?year=99999999")
    assert resp.status_code == 400
    resp = logged_in_client.get("/plot_category_breakdown?year=2019&month=02")
    assert resp.status_code == 200
    resp = logged_in_client.get(f"/plot_category_breakdown?year={_YEAR}&month=13")
    assert resp.status_code == 400
    assert _db_files(tmp_db_dir) == before


def test_budgets_get_missing_year_creates_no_file(logged_in_client, tmp_db_dir):
    """GET /budgets for a year without a file is read-only."""
    before = _db_files(tmp_db_dir)
    assert logged_in_client.get("/budgets?year=2019").status_code == 200
    assert logged_in_client.get("/budgets?year=1500").status_code == 302
    assert _db_files(tmp_db_dir) == before


def test_custom_plot_long_range_is_allowed(logged_in_client, tmp_db_dir):
    """A multi-decade range renders (no year cap) and creates no extra files."""
    seed_expense(logged_in_client, date="2001-06-15", price=3.0)
    seed_expense(logged_in_client, date="2025-06-15", price=4.0)
    before = _db_files(tmp_db_dir)
    resp = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2000-01-01&end_date=2026-01-01"
    )
    assert resp.status_code == 200
    assert b"2001-06-15" in resp.data
    assert b"2025-06-15" in resp.data
    assert _db_files(tmp_db_dir) == before


def test_custom_plot_bad_ranges(logged_in_client):
    """Reversed or malformed dates return 400."""
    resp = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2025-03-02&end_date=2025-03-01"
    )
    assert resp.status_code == 400
    resp = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2025-13-01&end_date=2025-03-01"
    )
    assert resp.status_code == 400


def test_custom_plot_spans_years_without_creating_files(logged_in_client, tmp_db_dir):
    """A multi-year range sums across years, including years without data."""
    seed_expense(logged_in_client, date="2022-12-31", price=5.0)
    seed_expense(logged_in_client, date="2024-01-01", price=7.0)
    before = _db_files(tmp_db_dir)
    resp = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2020-01-01&end_date=2024-12-31"
    )
    assert resp.status_code == 200
    assert b"2022-12-31" in resp.data and b"2024-01-01" in resp.data
    assert _db_files(tmp_db_dir) == before


def test_write_routes_reject_out_of_range_years(logged_in_client, tmp_db_dir):
    """Edit/delete/add endpoints validate the year and never create files."""
    before = _db_files(tmp_db_dir)
    for url, body in [
        ("/expense/1/edit", {"column": "item", "value": "x", "year": 1500}),
        ("/expense/1/delete", {"year": 99999999}),
        ("/recurring/1/delete", {"year": 1500}),
        ("/budgets/1/delete", {"year": 1500}),
        ("/budgets", {"category": "Food", "monthly_amount": 5, "year": 1500}),
    ]:
        resp = logged_in_client.post(url, json=body)
        assert resp.status_code == 400, url
    resp = seed_expense(logged_in_client, date="1500-01-01")
    assert resp.status_code == 400
    resp = seed_recurring(logged_in_client, start_date="1500-01-01", end_date="")
    assert resp.status_code == 400
    assert _db_files(tmp_db_dir) == before


def test_write_routes_missing_rows_are_404(logged_in_client, tmp_db_dir):
    """Editing/deleting a row that does not exist in that year is a 404."""
    before = _db_files(tmp_db_dir)
    for url, body in [
        ("/expense/1/edit", {"column": "item", "value": "x", "year": 2019}),
        ("/expense/1/delete", {"year": 2019}),
        ("/recurring/1/delete", {"year": 2019}),
        ("/budgets/1/delete", {"year": 2019}),
    ]:
        resp = logged_in_client.post(url, json=body)
        assert resp.status_code == 404, url
    assert _db_files(tmp_db_dir) == before

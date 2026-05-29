"""Integration tests for export routes against a real SQLite DB."""

from tests.routes.conftest import seed_expense


def test_export_csv(logged_in_client):
    """GET /export?format=csv returns a CSV file with seeded data."""
    seed_expense(logged_in_client, date="2025-05-01", item="Lunch", price=10.0)
    seed_expense(
        logged_in_client, date="2025-05-02", item="Bus", category="Transport", price=2.5
    )

    response = logged_in_client.get("/export?year=2025&month=05&format=csv")
    assert response.status_code == 200
    assert response.content_type.startswith("text/csv")
    assert b"attachment" in response.headers.get("Content-Disposition", "").encode()
    body = response.data.decode()
    assert "id,date,category" in body
    assert "Lunch" in body
    assert "Bus" in body


def test_export_xlsx(logged_in_client):
    """GET /export?format=xlsx returns a valid XLSX workbook."""
    seed_expense(logged_in_client, date="2025-05-01", item="Lunch", price=10.0)

    response = logged_in_client.get("/export?year=2025&format=xlsx")
    assert response.status_code == 200
    assert "spreadsheetml" in response.content_type
    assert response.data[:4] == b"PK\x03\x04"


def test_export_csv_empty(logged_in_client):
    """GET /export?format=csv with no matching rows produces a header-only file."""
    response = logged_in_client.get("/export?year=2025&format=csv")
    assert response.status_code == 200
    body = response.data.decode()
    assert "id,date,category" in body
    lines = [ln for ln in body.splitlines() if ln.strip()]
    assert len(lines) == 1


def test_export_unsupported_format(logged_in_client):
    """GET /export with unsupported format returns 400."""
    response = logged_in_client.get("/export?year=2025&format=pdf")
    assert response.status_code == 400
    assert b"Unsupported format" in response.data


def test_export_invalid_year(logged_in_client):
    """GET /export with invalid year returns 400."""
    response = logged_in_client.get("/export?year=abc&format=csv")
    assert response.status_code == 400
    assert b"Invalid year" in response.data

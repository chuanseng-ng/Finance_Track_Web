"""Integration tests for export routes against a real SQLite DB."""

import csv
import io

import openpyxl
import pytest

from routes.export_routes import neutralize_formula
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


# ---------------------------------------------------------------------------
# Formula injection and parameter validation (#139)
# ---------------------------------------------------------------------------

_PAYLOADS = [
    '=HYPERLINK("http://evil.example","x")',
    "+1+1",
    "-2+3",
    "@SUM(A1:A2)",
    "\tTabbed",
    "\rReturn",
]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(p, "'" + p) for p in _PAYLOADS]
    + [("Lunch", "Lunch"), ("", ""), (-5.0, -5.0), (12, 12), (None, None)],
)
def test_neutralize_formula(value, expected):
    """Formula-leading strings are prefixed; other values pass through."""
    assert neutralize_formula(value) == expected


def _seed_payloads(client):
    for i, payload in enumerate(_PAYLOADS):
        seed_expense(
            client,
            date=f"2025-05-{i + 1:02d}",
            item=payload,
            location="=cmd|' /C calc'!A0",
            category="@Food",
        )


def test_export_csv_neutralizes_formulas(logged_in_client):
    """CSV cells that would start a formula are prefixed with a quote."""
    _seed_payloads(logged_in_client)
    response = logged_in_client.get("/export?year=2025&format=csv")
    assert response.status_code == 200
    rows = list(csv.reader(io.StringIO(response.data.decode(), newline="")))
    header, body = rows[0], rows[1:]
    item_idx = header.index("item")
    loc_idx = header.index("location")
    cat_idx = header.index("category")
    assert sorted(r[item_idx] for r in body) == sorted("'" + p for p in _PAYLOADS)
    for row in body:
        assert row[loc_idx] == "'=cmd|' /C calc'!A0"
        assert row[cat_idx] == "'@Food"
        for cell in row:
            assert not cell.startswith(("=", "+", "@", "\t", "\r"))


def test_export_xlsx_neutralizes_formulas(logged_in_client):
    """XLSX cells are written as quoted text, never as formulas."""
    _seed_payloads(logged_in_client)
    response = logged_in_client.get("/export?year=2025&format=xlsx")
    assert response.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(response.data))
    ws = wb.active
    header = [c.value for c in ws[1]]
    item_col = header.index("item")
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            assert cell.data_type != "f"
        assert str(row[item_col].value).startswith("'")


@pytest.mark.parametrize("month", ["0", "13", "abc", "1;x", "05.0", "-1", "123"])
def test_export_invalid_month(logged_in_client, month):
    """month must be an integer 1-12."""
    response = logged_in_client.get(f"/export?year=2025&month={month}&format=csv")
    assert response.status_code == 400
    assert b"Invalid month" in response.data


@pytest.mark.parametrize("year", ["999", "20250", "2025abc", "+2025", " 2025"])
def test_export_invalid_year_shapes(logged_in_client, year):
    """year must be exactly four digits."""
    response = logged_in_client.get(
        "/export", query_string={"year": year, "format": "csv"}
    )
    assert response.status_code == 400
    assert b"Invalid year" in response.data


@pytest.mark.parametrize(("month", "tag"), [("5", "_05"), ("05", "_05"), ("12", "_12")])
def test_export_filename_uses_validated_month(logged_in_client, month, tag):
    """The download filename is built from the validated month only."""
    response = logged_in_client.get(f"/export?year=2025&month={month}&format=csv")
    assert response.status_code == 200
    disposition = response.headers["Content-Disposition"]
    assert disposition == f"attachment; filename=expenses_2025{tag}.csv"

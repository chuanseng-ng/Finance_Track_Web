"""Tests for export_routes."""

from unittest.mock import patch

import pytest
from flask import Flask

from routes.export_routes import export_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__)
    app.secret_key = "test_secret_key"
    app.register_blueprint(export_bp)
    with app.test_client() as client:  # pylint: disable=redefined-outer-name
        yield client


_COLUMNS = [
    "id",
    "date",
    "category",
    "item",
    "location",
    "price",
    "currency",
    "price_sgd",
]
_ROWS = [
    (1, "2025-05-01", "Food", "Lunch", "Restaurant", 10.0, "SGD", 10.0),
    (2, "2025-05-02", "Transport", "Bus", "City", 2.5, "SGD", 2.5),
]


@patch("routes.export_routes._query_filtered_expenses")
# pylint: disable=redefined-outer-name
def test_export_csv(mock_filter, client):
    """CSV export returns correct headers and row data."""
    mock_filter.return_value = (_ROWS, _COLUMNS)

    response = client.get("/export?year=2025&month=05&format=csv")
    assert response.status_code == 200
    assert response.content_type.startswith("text/csv")
    assert b"attachment" in response.headers.get("Content-Disposition", "").encode()
    body = response.data.decode()
    assert "id,date,category" in body
    assert "Lunch" in body
    assert "Bus" in body


@patch("routes.export_routes._query_filtered_expenses")
# pylint: disable=redefined-outer-name
def test_export_xlsx(mock_filter, client):
    """XLSX export returns a valid zip-based workbook."""
    mock_filter.return_value = (_ROWS, _COLUMNS)

    response = client.get("/export?year=2025&format=xlsx")
    assert response.status_code == 200
    assert "spreadsheetml" in response.content_type
    assert response.data[:4] == b"PK\x03\x04"


@patch("routes.export_routes._query_filtered_expenses")
# pylint: disable=redefined-outer-name
def test_export_csv_empty(mock_filter, client):
    """CSV export with no matching rows produces a header-only file."""
    mock_filter.return_value = ([], _COLUMNS)

    response = client.get("/export?year=2025&format=csv")
    assert response.status_code == 200
    body = response.data.decode()
    assert "id,date,category" in body
    lines = [ln for ln in body.splitlines() if ln.strip()]
    assert len(lines) == 1


# pylint: disable=redefined-outer-name
def test_export_unsupported_format(client):
    """Unsupported format parameter returns 400."""
    response = client.get("/export?year=2025&format=pdf")
    assert response.status_code == 400
    assert b"Unsupported format" in response.data


# pylint: disable=redefined-outer-name
def test_export_invalid_year(client):
    """Invalid year returns 400."""
    response = client.get("/export?year=abc&format=csv")
    assert response.status_code == 400
    assert b"Invalid year" in response.data

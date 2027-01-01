"""Tests for the vendored plotly.js route and chart-page payload size."""

import gzip
from datetime import date

import plotly

from tests.routes.conftest import seed_expense

_YEAR = date.today().year
_MONTH = f"{date.today().month:02d}"
_PLOTLY_URL = b"/vendor/plotly.min.js?v=" + plotly.__version__.encode()


def test_vendor_plotly_served_without_login(client):
    """GET /vendor/plotly.min.js is exempt from the login gate and serves JS."""
    response = client.get("/vendor/plotly.min.js")
    assert response.status_code == 200
    assert response.mimetype == "application/javascript"
    assert len(response.data) > 1_000_000
    assert b"plotly.js v" in response.data[:2000]
    assert response.headers["ETag"]
    assert "max-age=31536000" in response.headers["Cache-Control"]


def test_vendor_plotly_conditional_get(client):
    """A matching If-None-Match returns 304 with no body."""
    etag = client.get("/vendor/plotly.min.js").headers["ETag"]
    response = client.get("/vendor/plotly.min.js", headers={"If-None-Match": etag})
    assert response.status_code == 304
    assert response.data == b""


def test_plot_expenditure_does_not_inline_plotly(logged_in_client):
    """/plot_expenditure stays small and loads plotly.js once from /vendor."""
    seed_expense(logged_in_client, date=f"{_YEAR}-{_MONTH}-01", price=100.0)
    response = logged_in_client.get("/plot_expenditure")
    assert response.status_code == 200
    assert len(response.data) < 200_000
    assert response.data.count(_PLOTLY_URL) == 1
    assert b"cdn.plot.ly" not in response.data
    assert b"#0b5d73" in response.data


def test_category_breakdown_loads_vendor_plotly(logged_in_client):
    """/plot_category_breakdown loads plotly.js from /vendor, not inline."""
    response = logged_in_client.get("/plot_category_breakdown")
    assert response.status_code == 200
    assert len(response.data) < 200_000
    assert response.data.count(_PLOTLY_URL) == 1


def test_dashboard_always_loads_plotly(logged_in_client):
    """The dashboard loads plotly.js even before it has a chart: a quick add
    swaps the first chart in without a reload (dashboard.js)."""
    response = logged_in_client.get("/")
    assert response.data.count(_PLOTLY_URL) == 1
    seed_expense(logged_in_client, date=f"{_YEAR}-{_MONTH}-01", price=10.0)
    response = logged_in_client.get("/")
    assert response.data.count(_PLOTLY_URL) == 1
    assert b"cdn.plot.ly" not in response.data


def test_non_chart_page_skips_plotly(logged_in_client):
    """Pages without charts do not load plotly.js."""
    response = logged_in_client.get("/expenses")
    assert response.status_code == 200
    assert b"/vendor/plotly.min.js" not in response.data


def test_chart_scripts_are_deferred_in_order(logged_in_client):
    """plotly.js, plots.js and theme.js load with defer, in that order."""
    response = logged_in_client.get("/plot_category_breakdown")
    body = response.data.decode()
    plotly_tag = f'<script src="{_PLOTLY_URL.decode()}" defer></script>'
    plots_tag = '<script src="/static/plots.js" defer></script>'
    theme_tag = '<script src="/static/theme.js" defer></script>'
    positions = [body.find(tag) for tag in (plotly_tag, plots_tag, theme_tag)]
    assert -1 not in positions, positions
    assert positions == sorted(positions)


def test_vendor_plotly_is_compressed_when_accepted(client):
    """Browsers get a gzip copy, under its own ETag."""
    plain = client.get("/vendor/plotly.min.js")
    packed = client.get("/vendor/plotly.min.js", headers={"Accept-Encoding": "gzip"})
    assert packed.headers["Content-Encoding"] == "gzip"
    assert "Accept-Encoding" in packed.headers["Vary"]
    assert packed.headers["ETag"] != plain.headers["ETag"]
    assert gzip.decompress(packed.data) == plain.data
    assert len(packed.data) < len(plain.data) / 2

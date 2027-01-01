"""Styled error pages, and JSON errors for the pages' own fetch calls."""

from unittest.mock import patch

import pytest


def test_unknown_page_is_a_styled_404(logged_in_client):
    resp = logged_in_client.get("/no-such-page")
    assert resp.status_code == 404
    assert "Page not found" in resp.text and "Go to the dashboard" in resp.text


def test_post_only_url_opened_directly(logged_in_client):
    resp = logged_in_client.get("/add_expense")
    assert resp.status_code == 405
    assert "directly" in resp.text


def test_fetch_gets_json_errors(logged_in_client):
    resp = logged_in_client.post("/no-such-page", json={})
    assert resp.status_code == 404
    assert resp.get_json()["success"] is False


def test_unhandled_exception_is_a_styled_500(app, logged_in_client):
    app.config["PROPAGATE_EXCEPTIONS"] = False
    with patch("routes.salary_routes.salary_repo.list_salaries", side_effect=OSError):
        resp = logged_in_client.get("/income")
    assert resp.status_code == 500
    assert "Something went wrong" in resp.text


@pytest.mark.parametrize(
    "query, message",
    [
        ("start_date=2025-02-01&end_date=2025-01-01", "must not be before"),
        ("start_date=nope&end_date=2025-01-01", "YYYY-MM-DD"),
    ],
)
def test_bad_date_range_keeps_the_form(logged_in_client, query, message):
    resp = logged_in_client.get(f"/plot_custom_expenditure?{query}")
    assert resp.status_code == 400
    assert message in resp.text and 'value="2025-01-01"' in resp.text


def test_bad_breakdown_month_is_a_page(logged_in_client):
    resp = logged_in_client.get("/plot_category_breakdown?year=2025&month=13")
    assert resp.status_code == 400
    assert "Go to the dashboard" in resp.text


def test_fetch_after_the_session_ended_says_so(client):
    resp = client.post("/add_expense", json={})
    assert resp.status_code == 401
    assert "session ended" in resp.get_json()["error"]


def test_login_returns_to_the_same_filtered_view(client):
    location = client.get("/expenses?year=2025&q=tea").headers["Location"]
    assert location.endswith("/login?next=/expenses?year%3D2025%26q%3Dtea")
    assert client.post("/upload_excel/fix").headers["Location"].endswith("?next=/")

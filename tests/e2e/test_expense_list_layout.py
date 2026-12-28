"""E2E: the expense list on a phone-sized screen, filters and row taps."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.ui import add_expense_via_dashboard, expense_row, open_expenses

pytestmark = pytest.mark.e2e


def test_phone_rows_are_two_lines_and_tap_opens_edit(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Kaya Toast", price="3.20", location="Kopitiam"
    )
    page.set_viewport_size({"width": 390, "height": 844})
    open_expenses(page)

    expect(page.locator(".ft-list thead")).to_be_hidden()
    row = expense_row(page, "Kaya Toast")
    item = row.locator(".cell-item").bounding_box()
    amount = row.locator(".cell-amount").bounding_box()
    date = row.locator(".cell-date").bounding_box()
    assert item and amount and date
    # Item and amount share the first line; the date starts the second.
    assert abs(item["y"] - amount["y"]) < 12
    assert date["y"] > item["y"] + item["height"] - 2
    # Nothing spills sideways off a phone screen.
    assert page.evaluate("document.documentElement.scrollWidth") <= 390

    row.locator(".cell-item").click()
    modal = page.locator("#editModal")
    expect(modal).to_be_visible()
    expect(modal.locator("#edit-item")).to_have_value("Kaya Toast")


def test_filters_apply_on_change(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Filter Bus", price="2.00", category="Transport"
    )
    open_expenses(page)
    expect(page.locator("#f-apply")).to_be_hidden()
    with page.expect_navigation():
        page.locator("#f-category").select_option("Transport")
    assert "category=Transport" in page.url
    expect(page.locator("#ft-list-summary")).to_contain_text("total")
    expect(expense_row(page, "Filter Bus")).to_have_count(1)

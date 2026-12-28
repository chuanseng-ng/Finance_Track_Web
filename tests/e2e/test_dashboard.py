"""E2E: the redesigned dashboard (month arrows, recent list, phone + button)."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.ui import add_expense_via_dashboard, today

pytestmark = pytest.mark.e2e


def test_month_arrows(logged_in_page: Page) -> None:
    page = logged_in_page
    page.goto("/")
    this_month = today().strftime("%B %Y")
    expect(page.locator("#ft-month-title")).to_have_text(this_month)
    page.locator("#ft-month-prev").click()
    expect(page).to_have_url(re.compile(r"\?month=\d{4}-\d{2}$"))
    expect(page.locator("#ft-month-title")).not_to_have_text(this_month)
    page.locator("#ft-month-next").click()
    expect(page.locator("#ft-month-title")).to_have_text(this_month)


def test_recent_list_updates_after_add(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Recent Muffin", price="2.80", on=today().isoformat()
    )
    expect(page.locator(".ft-recent-item", has_text="Recent Muffin")).to_be_visible()


def test_phone_plus_button_jumps_to_the_form(logged_in_page: Page) -> None:
    page = logged_in_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("/")
    fab = page.locator("#ft-fab")
    expect(fab).to_be_visible()
    fab.click()
    expect(page.locator("#item")).to_be_focused()
    expect(page.locator("#expense-form")).to_be_in_viewport()


def test_plus_button_hidden_on_desktop(logged_in_page: Page) -> None:
    page = logged_in_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto("/")
    expect(page.locator("#ft-fab")).to_be_hidden()

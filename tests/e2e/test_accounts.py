"""E2E: the admin adds a person, who signs in to an empty tracker of their own."""

from __future__ import annotations

import pytest
from playwright.sync_api import Browser, Page, expect

from tests.e2e.test_budgets_recurring_admin import admin_login
from tests.e2e.ui import today

pytestmark = pytest.mark.e2e


def test_add_an_account_and_sign_in(
    logged_in_page: Page, browser: Browser, base_url: str
) -> None:
    page = logged_in_page
    admin_login(page)
    page.goto("/admin/accounts")
    page.get_by_label("Username").fill("Robin")
    page.get_by_label("Password", exact=True).fill("robin-password")
    page.get_by_role("button", name="Add account").click()
    expect(page.locator('[data-account="Robin"]')).to_be_visible()

    context = browser.new_context(base_url=base_url)
    theirs = context.new_page()
    theirs.goto("/login")
    theirs.fill("#username", "robin")
    theirs.fill("#password", "robin-password")
    theirs.get_by_role("button", name="Login").click()
    theirs.goto(f"/expenses?year={today().year}")
    expect(theirs.locator("tr.ft-row-clickable")).to_have_count(0)
    theirs.locator("#nav-more").click()
    expect(theirs.get_by_role("link", name="Change password")).to_be_visible()
    expect(theirs.get_by_role("link", name="Admin")).to_have_count(0)
    theirs.get_by_role("link", name="Settings").click()
    theirs.get_by_label("Home currency").select_option("EUR")
    theirs.locator("#home-currency").get_by_role("button", name="Save").click()
    theirs.goto("/")
    expect(theirs.locator("#home-currency-hint")).to_contain_text("EUR")
    context.close()

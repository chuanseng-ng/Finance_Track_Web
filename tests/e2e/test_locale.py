"""E2E: dates and numbers in the browser's own format, and the device theme."""

from __future__ import annotations

import pytest
from playwright.sync_api import Browser, expect

from tests.e2e.conftest import login
from tests.e2e.ui import today

pytestmark = pytest.mark.e2e


def test_german_browser_in_dark_mode(browser: Browser, base_url: str) -> None:
    context = browser.new_context(
        base_url=base_url, locale="de-DE", color_scheme="dark"
    )
    page = context.new_page()
    try:
        login(page)
        expect(page.locator("html")).to_have_attribute("data-bs-theme", "dark")
        page.goto("/income")
        form = page.locator("#salary-form")
        form.locator("#salary_employer").fill("Format 1,234.50 E2E")
        form.locator("#salary_start_date").fill("2001-12-03")
        form.locator("#salary_amount").fill("4321.5")
        form.get_by_role("button", name="Add Salary").click()
        row = page.locator("#salary-table tbody tr", has_text="E2E").last
        expect(row).to_contain_text("SGD 4.321,50")
        expect(row).to_contain_text("3. Dez. 2001")
        # What the user typed is left alone.
        expect(row).to_contain_text("Format 1,234.50 E2E")
        # The button's choice wins over the device from then on.
        page.locator("#theme-toggle").click()
        page.goto(f"/?month={today():%Y-%m}")
        expect(page.locator("html")).to_have_attribute("data-bs-theme", "light")
    finally:
        context.close()

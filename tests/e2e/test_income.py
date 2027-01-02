"""E2E: the Income page (salary history with employer)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.ui import today

pytestmark = pytest.mark.e2e


def test_add_and_edit_salary(logged_in_page: Page) -> None:
    page = logged_in_page
    page.goto("/")
    page.get_by_role("link", name="Salary and income").click()
    expect(page.get_by_role("heading", name="Income", exact=True)).to_be_visible()

    start = (today() - timedelta(days=3)).isoformat()
    form = page.locator("#salary-form")
    form.locator("#salary_employer").fill("Globex E2E")
    form.locator("#salary_start_date").fill(start)
    form.locator("#salary_amount").fill("6100")
    form.locator("#salary_currency").select_option("SGD")
    form.get_by_role("button", name="Add Salary").click()

    row = page.locator("#salary-table tbody tr", has_text="Globex E2E")
    expect(row).to_contain_text("Current")
    expect(row).to_contain_text("SGD 6,100.00")
    expect(page.locator("#current-salary-details")).to_contain_text("Globex E2E")

    page.wait_for_load_state()  # the page reloaded: its scripts must be ready
    row.get_by_role("button", name="Edit").click()
    modal = page.locator("#editModal")
    expect(modal).to_be_visible()
    expect(modal.locator("#edit-start_date")).to_have_value(start)
    modal.locator("#edit-employer").fill("Globex Corp E2E")
    modal.locator("#edit-amount").fill("6200")
    modal.get_by_role("button", name="Save").click()
    row = page.locator("#salary-table tbody tr", has_text="Globex Corp E2E")
    expect(row).to_contain_text("SGD 6,200.00")


def test_add_salary_error_shows_in_the_form(logged_in_page: Page) -> None:
    page = logged_in_page
    page.goto("/income")
    form = page.locator("#salary-form")
    form.locator("#salary_start_date").fill("1999-01-01")
    form.locator("#salary_amount").fill("100")
    form.get_by_role("button", name="Add Salary").click()
    expect(form.get_by_role("alert")).to_contain_text("2000")


def test_delete_salary(logged_in_page: Page) -> None:
    page = logged_in_page
    page.goto("/income")
    form = page.locator("#salary-form")
    form.locator("#salary_employer").fill("Mistake E2E")
    form.locator("#salary_start_date").fill((today() - timedelta(days=90)).isoformat())
    form.locator("#salary_amount").fill("1")
    form.get_by_role("button", name="Add Salary").click()
    row = page.locator("#salary-table tbody tr", has_text="Mistake E2E")
    expect(row).to_be_visible()
    page.wait_for_load_state()  # the page reloaded: its scripts must be ready
    row.get_by_role("button", name="Delete salary").click()
    expect(row).to_have_count(0)

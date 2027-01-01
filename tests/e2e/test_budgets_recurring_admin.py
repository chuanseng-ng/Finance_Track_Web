"""E2E: budgets + alert banner, recurring expenses, and the admin edit grid."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import PASSWORD, USERNAME
from tests.e2e.ui import (
    add_expense_via_dashboard,
    ensure_category,
    expect_toast,
    this_month_day,
    today,
)

pytestmark = pytest.mark.e2e


def test_budget_and_alert_banner(logged_in_page: Page) -> None:
    page = logged_in_page
    ensure_category(page, "Gadgets")
    page.goto("/budgets")
    page.locator("#b-category").select_option("Gadgets")
    page.locator("#b-amount").fill("100")
    with page.expect_navigation():
        page.get_by_role("button", name="Save Budget").click()

    budget_row = page.locator("#budget-table-body tr", has_text="Gadgets")
    expect(budget_row).to_have_count(1)
    expect(budget_row).to_contain_text("100.00")

    # Not over the 90% threshold yet: no banner for Gadgets.
    page.goto("/")
    expect(page.locator(".alert-danger", has_text="Gadgets")).to_have_count(0)

    add_expense_via_dashboard(
        page, item="Headphones", price="95.00", category="Gadgets", location="Store"
    )
    page.goto("/")
    banner = page.locator(".alert-danger", has_text="Budget alert")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text("Gadgets: SGD 95.00 of 100.00 (95.0%)")

    # The Budgets page shows this month's spend, and the amount edits in place.
    page.goto("/budgets")
    row = page.locator("#budget-table-body tr", has_text="Gadgets")
    expect(row).to_contain_text("SGD 95.00 of 100.00 (95.0%)")
    bar = row.locator(".progress-bar")
    expect(bar).to_have_attribute("style", re.compile(r"width: 95%"))
    row.get_by_role("button", name="Edit amount").click()
    amount = row.locator(".ft-budget-input")
    expect(amount).to_be_focused()
    amount.fill("200")
    with page.expect_navigation():
        row.get_by_role("button", name="Save").click()
    row = page.locator("#budget-table-body tr", has_text="Gadgets")
    expect(row).to_contain_text("SGD 95.00 of 200.00 (47.5%)")
    expect(row.locator(".ft-budget-edit")).to_be_hidden()


def _recurring_row(page: Page, item: str) -> Locator:
    return page.locator("tbody tr").filter(
        has=page.locator("td.cell-item", has_text=re.compile(rf"^{item}$"))
    )


def test_recurring_add_edit_delete(logged_in_page: Page) -> None:
    page = logged_in_page
    ensure_category(page, "Streaming")
    start = f"{today().year}-01-01"

    page.goto("/recurring")
    form = page.locator("#recurring-form")
    page.locator("#add-recurring").evaluate("d => { d.open = true; }")
    form.locator("#start_date").fill(start)
    form.locator("#recurring_category").select_option("Streaming")
    form.locator("#recurring_item").fill("Music")
    form.locator("#recurring_location").fill("Online")
    form.locator("#recurring_price").fill("12")
    form.get_by_role("button", name="Add Recurring Expense").click()

    # The page reloads with the new row listed.
    row = _recurring_row(page, "Music")
    expect(row).to_have_count(1)
    expect(row.locator(".cell-start_date")).to_have_text(start)
    expect(row.locator(".cell-end_date")).to_have_text("—")
    expect(row.locator(".cell-price_sgd")).to_have_text("12.00")

    # Edit: new total over Jan this year - Mar next year (15 inclusive months)
    # -> 45 / 15 = 3.00/mo. (A row that has already ended would be hidden.)
    row.get_by_role("button", name="Edit").click()
    modal = page.locator("#editModal")
    expect(modal).to_be_visible()
    expect(modal.locator("#edit-start_date")).to_be_disabled()
    modal.locator("#edit-price").fill("45")
    modal.locator("#edit-end_date").fill(f"{today().year + 1}-03-31")
    with page.expect_navigation():
        modal.get_by_role("button", name="Save").click()

    row = _recurring_row(page, "Music")
    expect(row.locator(".cell-price")).to_have_text("45.00")
    expect(row.locator(".cell-end_date")).to_have_text(f"{today().year + 1}-03-31")
    expect(row.locator(".cell-price_sgd")).to_have_text("3.00")

    row.get_by_role("button", name="Delete").click()
    expect(row).to_have_count(0)
    page.reload()
    expect(_recurring_row(page, "Music")).to_have_count(0)


def _admin_login(page: Page) -> None:
    page.goto("/admin/login")
    page.fill("#username", USERNAME)
    page.fill("#password", PASSWORD)
    page.get_by_role("button", name="Login").click()
    expect(page.get_by_role("heading", name="Admin Dashboard")).to_be_visible()


def _open_grid(page: Page, year: int, start: str, end: str) -> None:
    page.goto("/admin/edit_table")
    page.locator("#year").fill(str(year))
    page.locator("#start_date").fill(start)
    page.locator("#end_date").fill(end)
    page.get_by_role("button", name="Submit").click()
    expect(
        page.get_by_role("heading", name=f"Edit Table for Year {year}")
    ).to_be_visible()
    # DataTables initialised (wraps the table and adds its search box).
    expect(page.locator("#editableTable_wrapper")).to_be_visible()


def _grid_row(page: Page, item: str) -> Locator:
    return page.locator("#editableTable tbody tr").filter(
        has=page.locator('td[data-column="item"]', has_text=re.compile(rf"^{item}$"))
    )


def test_admin_grid_edit_and_move(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(page, item="Stapler", price="7.00", location="Office")

    _admin_login(page)
    page.get_by_role("link", name="Edit Transactions Table").click()
    year = today().year
    start, end = f"{year}-01-01", f"{year}-12-31"
    _open_grid(page, year, start, end)

    row = _grid_row(page, "Stapler")
    expect(row).to_have_count(1)
    price_cell = row.locator('td[data-column="price"]')
    expect(price_cell).to_have_text("7.00")
    price_cell.fill("8.75")
    row.get_by_role("button", name="Save").click()
    expect_toast(page, "Saved.")

    page.reload()
    row = _grid_row(page, "Stapler")
    expect(row.locator('td[data-column="price"]')).to_have_text("8.75")
    expect(row.locator('td[data-column="price_sgd"]')).to_have_text("8.75")

    # Moving the date into the previous year moves the row out of this grid.
    prev_year = year - 1
    moved_date = f"{prev_year}-11-20"
    row.locator('td[data-column="date"]').fill(moved_date)
    row.get_by_role("button", name="Save").click()
    expect_toast(page, f"Saved. The expense moved to {prev_year}.")
    expect(row).to_have_count(0)
    page.reload()
    expect(_grid_row(page, "Stapler")).to_have_count(0)

    _open_grid(page, prev_year, f"{prev_year}-01-01", f"{prev_year}-12-31")
    moved = _grid_row(page, "Stapler")
    expect(moved).to_have_count(1)
    expect(moved.locator('td[data-column="date"]')).to_have_text(moved_date)
    expect(moved.locator('td[data-column="price"]')).to_have_text("8.75")


def test_dark_mode_persists_and_charts_render(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Pizza", price="20.00", on=this_month_day(), location="Diner"
    )

    page.goto("/")
    html = page.locator("html")
    expect(html).to_have_attribute("data-bs-theme", "light")
    # The dashboard's category donut is a Plotly chart.
    expect(page.locator(".js-plotly-plot").first).to_be_visible()

    page.locator("#theme-toggle").click()
    expect(html).to_have_attribute("data-bs-theme", "dark")
    assert page.evaluate("localStorage.getItem('theme')") == "dark"

    page.reload()
    expect(html).to_have_attribute("data-bs-theme", "dark")
    expect(page.locator("#theme-toggle")).to_have_attribute("aria-pressed", "true")

    page.goto("/plot_expenditure")
    expect(html).to_have_attribute("data-bs-theme", "dark")
    expect(page.locator(".js-plotly-plot").first).to_be_visible()
    # theme.js (deferred after plotly.js and plots.js) recoloured the charts.
    _wait_chart_font(page, "#c9d1d4")

    page.locator("#theme-toggle").click()
    expect(html).to_have_attribute("data-bs-theme", "light")
    _wait_chart_font(page, "#3d4853")
    page.reload()
    expect(html).to_have_attribute("data-bs-theme", "light")
    _wait_chart_font(page, "#3d4853")


def _wait_chart_font(page: Page, color: str) -> None:
    """Wait until every Plotly chart's layout font is *color* (theme relayout)."""
    page.wait_for_function(
        """color => {
            const plots = document.querySelectorAll('.js-plotly-plot');
            return plots.length > 0 && Array.from(plots).every(
                p => p.layout && p.layout.font && p.layout.font.color === color);
        }""",
        arg=color,
    )


def test_category_rename_onto_existing_name_merges_after_confirm(
    logged_in_page: Page,
) -> None:
    page = logged_in_page
    ensure_category(page, "MergeFrom")
    ensure_category(page, "MergeInto")
    add_expense_via_dashboard(page, item="Widget", price="4.00", category="MergeFrom")

    page.goto("/admin/categories")
    row = page.locator("tbody tr", has_text=re.compile(r"^\s*MergeFrom\b"))
    row.locator("input[name=name]").fill("mergeinto")
    with page.expect_event("dialog") as dialog_info:
        row.get_by_role("button", name="Rename").click()
    assert dialog_info.value.message.startswith('Merge "MergeFrom" into "MergeInto"?')

    expect(page.locator(".alert-success")).to_contain_text(
        "Merged into 'MergeInto' (1 row moved)."
    )
    expect(page.locator("td.cell-name", has_text="MergeFrom")).to_have_count(0)

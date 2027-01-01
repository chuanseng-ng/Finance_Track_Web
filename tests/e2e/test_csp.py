"""E2E: every page runs under the strict Content-Security-Policy.

The ``page`` fixture (conftest.py) already fails a test on any CSP violation;
these tests visit every page, in light and dark mode, and check that the
JavaScript that drives it actually ran (charts drawn, DataTables initialised,
theme toggle wired).
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import BrowserContext, Page, expect

from tests.e2e.conftest import PASSWORD, USERNAME, watch_csp
from tests.e2e.ui import (
    add_expense_via_dashboard,
    ensure_category,
    this_month_day,
    today,
)

pytestmark = pytest.mark.e2e


def _charts_drawn(page: Page, count: int) -> None:
    """Assert *count* Plotly charts rendered (plots.js ran newPlot)."""
    charts = page.locator(".js-plotly-plot")
    expect(charts).to_have_count(count)
    for i in range(count):
        expect(charts.nth(i).locator(".main-svg").first).to_be_visible()


def _visit_all_pages(page: Page) -> None:
    year = today().year

    page.goto("/")
    expect(page.locator("#budget-alerts-data")).to_have_count(1)
    _charts_drawn(page, 1)

    page.goto("/expenses")
    page.locator("[data-ft-edit]").first.click()
    expect(page.locator("#editModal")).to_be_visible()
    page.locator("#editModal").get_by_role("button", name="Cancel").click()
    expect(page.locator("#editModal")).to_be_hidden()

    page.goto("/budgets")
    expect(page.locator("#b-save")).to_be_visible()

    page.goto("/recurring")
    expect(
        page.get_by_role("heading", name="Active Recurring Expenses")
    ).to_be_visible()

    page.goto("/income")
    expect(page.get_by_role("heading", name="Income", exact=True)).to_be_visible()

    page.goto("/deleted")
    expect(page.get_by_role("heading", name="Recently Deleted")).to_be_visible()

    page.goto("/plot_expenditure")
    _charts_drawn(page, 2)

    page.goto("/plot_category_breakdown")
    _charts_drawn(page, 1)

    page.goto("/")
    page.locator("#nav-reports").click()
    page.get_by_role("link", name="Custom date range").click()
    page.locator("#custom_start_date").fill(f"{year}-01-01")
    page.locator("#custom_end_date").fill(f"{year}-12-31")
    page.get_by_role("button", name="Show").click()
    expect(page).to_have_url(re.compile(r"/plot_custom_expenditure\?"))
    _charts_drawn(page, 1)
    page.goto("/upload_excel")
    page.goto("/admin/categories")
    expect(page.locator("#new-category")).to_be_visible()
    page.goto("/upload_excel")
    page.goto(
        f"/admin/edit_table?year={year}&start_date={year}-01-01&end_date={year}-12-31"
    )
    expect(page.locator("#editableTable_wrapper")).to_be_visible()
    expect(page.locator("#editableTable .save-btn").first).to_be_visible()


def test_every_page_is_csp_clean_in_light_and_dark(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Noodles", price="9.50", on=this_month_day(), location="Stall"
    )

    page.goto("/admin/login")
    page.fill("#username", USERNAME)
    page.fill("#password", PASSWORD)
    page.get_by_role("button", name="Login").click()
    expect(page.get_by_role("heading", name="Admin Dashboard")).to_be_visible()
    page.goto("/admin/edit_table")

    html = page.locator("html")
    _visit_all_pages(page)
    expect(html).to_have_attribute("data-bs-theme", "light")

    page.goto("/")
    page.locator("#theme-toggle").click()
    expect(html).to_have_attribute("data-bs-theme", "dark")
    _visit_all_pages(page)
    expect(html).to_have_attribute("data-bs-theme", "dark")
    # The blocking (nonced) theme script applied dark before paint.
    expect(page.locator("#theme-toggle")).to_have_attribute("aria-pressed", "true")


def test_login_pages_are_csp_clean(page: Page) -> None:
    page.goto("/login")
    expect(page.get_by_role("button", name="Login")).to_be_visible()
    page.goto("/admin/login")
    expect(page.get_by_role("button", name="Login")).to_be_visible()
    page.locator("#theme-toggle").click()
    expect(page.locator("html")).to_have_attribute("data-bs-theme", "dark")


def test_csp_blocks_inline_script_and_handler(
    context: BrowserContext, live_server: str
) -> None:
    """The policy is enforced and the conftest detector sees violations."""
    page = context.new_page()
    violations = watch_csp(page)
    page.goto(f"{live_server}/login")

    blocked = page.evaluate(
        """() => {
            const s = document.createElement('script');
            s.textContent = 'window.__inlineRan = true;';
            document.body.appendChild(s);
            const b = document.createElement('button');
            b.setAttribute('onclick', 'window.__handlerRan = true;');
            document.body.appendChild(b);
            b.click();
            return {
                inlineRan: window.__inlineRan === true,
                handlerRan: window.__handlerRan === true,
            };
        }"""
    )
    assert blocked == {"inlineRan": False, "handlerRan": False}
    page.wait_for_timeout(200)
    joined = "\n".join(violations)
    assert "script-src-elem" in joined or "script-src" in joined, violations
    assert "script-src-attr" in joined, violations
    page.close()


def test_csp_blocks_inline_styles(context: BrowserContext, live_server: str) -> None:
    """style-src is enforced: un-nonced <style> and style="" are blocked."""
    page = context.new_page()
    violations = watch_csp(page)
    page.goto(f"{live_server}/login")

    applied = page.evaluate(
        """() => {
            const s = document.createElement('style');
            s.textContent = 'body { outline: 7px solid rgb(1, 2, 3); }';
            document.head.appendChild(s);
            const d = document.createElement('div');
            d.setAttribute('style', 'outline: 9px solid rgb(4, 5, 6);');
            document.body.appendChild(d);
            return {
                element: getComputedStyle(document.body).outlineWidth === '7px',
                attribute: getComputedStyle(d).outlineWidth === '9px',
            };
        }"""
    )
    assert applied == {"element": False, "attribute": False}
    page.wait_for_timeout(200)
    joined = "\n".join(violations)
    assert "style-src-elem" in joined or "style-src" in joined, violations
    assert "style-src-attr" in joined, violations
    page.close()


def test_progress_bars_and_charts_are_sized_without_style_attributes(
    logged_in_page: Page,
) -> None:
    """Widths/heights moved from style="" to data-* + CSSOM still apply."""
    page = logged_in_page
    ensure_category(page, "CspSnacks")
    page.goto("/budgets")
    page.locator("#b-category").select_option("CspSnacks")
    page.locator("#b-amount").fill("200")
    with page.expect_navigation():
        page.get_by_role("button", name="Save Budget").click()
    add_expense_via_dashboard(page, item="Chips", price="50", category="CspSnacks")

    page.goto("/")
    # The live server is shared across tests: pick this test's own budget.
    bar = page.locator(".ft-budget-row", has_text="CspSnacks").locator(
        ".progress-bar[data-pct]"
    )
    expect(bar).to_have_attribute("data-pct", "25.0")
    ratio = bar.evaluate(
        "b => b.getBoundingClientRect().width"
        " / b.parentElement.getBoundingClientRect().width"
    )
    assert abs(ratio - 0.25) < 0.02, ratio

    chart = page.locator("[data-ft-plot]").first
    expect(chart.locator(".main-svg").first).to_be_visible()
    box = chart.bounding_box()
    assert box is not None and box["height"] > 100 and box["width"] > 100, box
    # plotly's own CSS (injected into the pre-created, nonced <style>) applied:
    # the modebar is hidden until hover.
    rules = page.evaluate(
        "() => document.getElementById('plotly.js-style-global').sheet.cssRules.length"
    )
    assert rules > 0

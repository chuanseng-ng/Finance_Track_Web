"""E2E: the language menu, and charts and dates in the chosen language."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.ui import add_expense_via_dashboard, today

pytestmark = pytest.mark.e2e


def test_choose_chinese_and_back(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Dumplings", price="8.00", on=today().isoformat()
    )
    page.goto("/")
    page.locator("#nav-language").click()
    page.locator('[data-ft-language="zh_Hans"]').click()
    expect(page.locator("html")).to_have_attribute("lang", "zh-Hans")
    expect(page.locator("#ft-month-title")).to_have_text(
        f"{today().year}年{today().month}月"
    )
    # Dates, script messages and chart axes follow the choice.
    expect(page.locator(".ft-recent-date").first).to_have_text(
        re.compile(r"^\d+月\d+日$")
    )
    assert page.evaluate("window.FTLocale.t('Undo')") == "撤销"
    year = today().year - 1
    page.goto(f"/plot_custom_expenditure?start_date={year}-01-01&end_date={today()}")
    tick = page.locator(".xtick text").last
    expect(tick).to_have_text(re.compile(r"^\d{4}年\d+月$"))

    page.locator("#nav-language").click()
    page.locator('[data-ft-language="en"]').click()
    expect(page.locator("html")).to_have_attribute("lang", "en")

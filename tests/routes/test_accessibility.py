"""Structure every page needs for keyboard and screen-reader use."""

from html.parser import HTMLParser

import pytest

from tests.routes.conftest import seed_budget, seed_expense, seed_recurring, seed_salary

PAGES = [
    "/",
    "/expenses",
    "/recurring",
    "/income",
    "/budgets",
    "/plot_expenditure",
    "/plot_category_breakdown",
    "/plot_custom_expenditure",
    "/plot_custom_expenditure?start_date=2025-01-01&end_date=2025-02-01",
    "/deleted",
    "/upload_excel",
    "/admin/dashboard",
    "/admin/categories",
    "/admin/accounts",
    "/admin/edit_table",
    "/no-such-page",
]


class _Page(HTMLParser):
    """Collects headings, labels, fields and elements without a name."""

    def __init__(self, html):
        super().__init__()
        self.h1 = 0
        self.ids: set[str] = set()
        self.labels: set[str] = set()
        self.fields: list[dict[str, str | None]] = []
        self.unnamed_close = 0
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.ids.add(a.get("id") or "")
        self.h1 += tag == "h1"
        if tag == "label":
            self.labels.add(a.get("for") or "")
        if tag in ("input", "select") and a.get("type") != "hidden":
            self.fields.append(a)
        if "btn-close" in (a.get("class") or "") and not a.get("aria-label"):
            self.unnamed_close += 1


@pytest.mark.parametrize("path", PAGES)
def test_page_structure(logged_in_client, path):
    with logged_in_client.session_transaction() as sess:
        sess["admin_logged_in"] = True
    seed_expense(logged_in_client, date="2025-01-05")
    seed_budget(logged_in_client)
    seed_recurring(logged_in_client)
    seed_salary(logged_in_client)
    html = logged_in_client.get(path).get_data(as_text=True)
    page = _Page(html)
    assert page.h1 == 1
    assert "main" in page.ids and 'href="#main"' in html
    assert page.unnamed_close == 0
    unlabelled = [
        f
        for f in page.fields
        if f.get("id") not in page.labels and not f.get("aria-label")
    ]
    assert unlabelled == []


def test_charts_have_a_description_and_a_table(logged_in_client):
    for day, price in (("2025-01-05", 12.5), ("2025-01-09", 20)):
        seed_expense(logged_in_client, date=day, price=price)
    html = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2025-01-01&end_date=2025-02-01"
    ).get_data(as_text=True)
    summary = "Total SGD 32.50. Highest: 2025-01-09, SGD 20.00."
    assert f'role="img" aria-label="Bar chart. {summary}"' in html
    assert "Show as a table" in html and "<td>2025-01-05</td>" in html


def test_ranges_over_a_year_are_shown_by_month(logged_in_client):
    for day in ("2024-01-05", "2024-01-06", "2025-03-01"):
        seed_expense(logged_in_client, date=day, price=10)
    html = logged_in_client.get(
        "/plot_custom_expenditure?start_date=2024-01-01&end_date=2025-03-31"
    ).get_data(as_text=True)
    assert html.count("<td>2024-") == 12  # months without spending included
    assert "Highest: 2024-01, SGD 20.00." in html

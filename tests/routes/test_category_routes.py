"""Category drop-downs, the server-side check, and Admin > Categories."""

import re

from repository import categories as category_repo
from tests.routes.conftest import (
    ensure_category,
    seed_budget,
    seed_expense,
    seed_recurring,
)

_EXPENSE = {
    "date": "2025-05-01",
    "item": "Lunch",
    "location": "Cafe",
    "price": 10,
    "currency": "SGD",
}


def _select(page, select_id):
    match = re.search(rf'<select id="{select_id}".*?</select>', page, re.S)
    assert match is not None, f"no <select id={select_id}>"
    return match.group(0)


def _category_id(name):
    return next(c.id for c in category_repo.list_with_usage() if c.name == name)


def test_add_expense_refuses_an_unknown_category(logged_in_client):
    """The server checks the list too, so the drop-down cannot be bypassed."""
    resp = logged_in_client.post(
        "/add_expense", json={**_EXPENSE, "category": "Rockets"}
    )
    assert resp.status_code == 400
    assert "Unknown category 'Rockets'" in resp.json["error"]


def test_add_expense_stores_the_listed_spelling(logged_in_client):
    """'food' is stored as the listed 'Food'."""
    resp = logged_in_client.post("/add_expense", json={**_EXPENSE, "category": "food"})
    assert resp.status_code == 200
    page = logged_in_client.get("/expenses?year=2025").get_data(as_text=True)
    assert 'data-category="Food"' in page


def test_recurring_and_budgets_refuse_unknown_categories(logged_in_client):
    """Recurring add/edit and budget upserts use the same list."""
    resp = logged_in_client.post(
        "/add_recurring",
        json={
            "start_date": "2025-01-01",
            "end_date": "",
            "category": "Rockets",
            "item": "Fuel",
            "location": "Moon",
            "price": 10,
            "currency": "SGD",
        },
    )
    assert resp.status_code == 400

    seed_recurring(logged_in_client, category="Bills", end_date="")
    rows = logged_in_client.get("/recurring").get_data(as_text=True)
    rec_id = re.search(r'data-ft-delete="/recurring/(\d+)/delete"', rows).group(1)
    resp = logged_in_client.post(
        f"/recurring/{rec_id}/edit",
        json={
            "year": 2025,
            "category": "Rockets",
            "item": "Service",
            "location": "Online",
            "price": 10,
            "currency": "SGD",
            "end_date": "",
        },
    )
    assert resp.status_code == 400
    assert "Unknown category" in resp.json["error"]

    resp = logged_in_client.post(
        "/budgets", json={"category": "Rockets", "monthly_amount": 5, "year": 2025}
    )
    assert resp.status_code == 400


def test_edit_expense_to_an_unknown_category_is_refused(logged_in_client):
    seed_expense(logged_in_client, category="Food")
    page = logged_in_client.get("/expenses?year=2025").get_data(as_text=True)
    expense_id = re.search(r'data-ft-delete="/expense/(\d+)/delete"', page).group(1)
    resp = logged_in_client.post(
        f"/expense/{expense_id}/edit",
        json={"year": 2025, "fields": {"category": "Rockets"}},
    )
    assert resp.status_code == 400


def test_forms_render_the_category_list_as_drop_downs(logged_in_client):
    """Dashboard and Recurring add forms, budgets and both edit dialogs offer
    only the list."""
    ensure_category("Pet Care")
    pages = {
        "/": ("category",),
        "/budgets": ("b-category",),
        "/expenses": ("edit-category",),
        "/recurring": ("recurring_category", "edit-category"),
    }
    for path, select_ids in pages.items():
        page = logged_in_client.get(path).get_data(as_text=True)
        for select_id in select_ids:
            select = _select(page, select_id)
            assert '<option value="Pet Care">Pet Care</option>' in select, path
            assert '<option value="Food">Food</option>' in select, path


def test_empty_list_points_to_admin(logged_in_client):
    """With no categories the drop-down is disabled and says where to add them."""
    for c in category_repo.list_with_usage():
        category_repo.remove(c.id)
    page = logged_in_client.get("/").get_data(as_text=True)
    assert "disabled" in _select(page, "category")
    assert "No categories yet" in page
    assert 'href="/admin/categories"' in page


def test_admin_categories_requires_admin(logged_in_client):
    """The everyday login cannot manage categories; login returns to the page."""
    resp = logged_in_client.get("/admin/categories")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/admin/login?next=/admin/categories")
    resp = logged_in_client.post("/admin/categories", data={"name": "Sneaky"})
    assert resp.status_code == 302
    assert "Sneaky" not in category_repo.names()


def test_admin_adds_renames_and_removes_categories(admin_client):
    page = admin_client.get("/admin/categories").get_data(as_text=True)
    assert "Add a category" in page

    resp = admin_client.post(
        "/admin/categories", data={"name": " Pet  Care "}, follow_redirects=True
    )
    assert "Added category &#39;Pet Care&#39;." in resp.get_data(as_text=True)
    assert "Pet Care" in category_repo.names()

    resp = admin_client.post(
        "/admin/categories", data={"name": "pet care"}, follow_redirects=True
    )
    assert "already exists" in resp.get_data(as_text=True)

    seed_expense(admin_client, category="Pet Care", item="Kibble")
    pet_id = _category_id("Pet Care")
    resp = admin_client.post(
        f"/admin/categories/{pet_id}/remove", follow_redirects=True
    )
    assert "cannot be removed" in resp.get_data(as_text=True)

    resp = admin_client.post(
        f"/admin/categories/{pet_id}/rename",
        data={"name": "Pets"},
        follow_redirects=True,
    )
    assert "Renamed to &#39;Pets&#39; (1 row updated)." in resp.get_data(as_text=True)
    expenses = admin_client.get("/expenses?year=2025").get_data(as_text=True)
    assert 'data-category="Pets"' in expenses

    health_id = _category_id("Health")
    resp = admin_client.post(
        f"/admin/categories/{health_id}/remove", follow_redirects=True
    )
    assert "Removed category &#39;Health&#39;." in resp.get_data(as_text=True)
    assert "Health" not in category_repo.names()

    resp = admin_client.post("/admin/categories/99999/remove", follow_redirects=True)
    assert "no longer exists" in resp.get_data(as_text=True)
    resp = admin_client.post(
        "/admin/categories/99999/rename", data={"name": "X"}, follow_redirects=True
    )
    assert "no longer exists" in resp.get_data(as_text=True)


def test_admin_merges_a_category_into_another(admin_client):
    """Renaming onto a listed name merges; Remove on a used one says how."""
    seed_expense(admin_client, category="Transport", item="Bus")
    seed_budget(admin_client, category="Transport", monthly_amount=150, year=2025)
    seed_budget(admin_client, category="Food", monthly_amount=600, year=2025)
    transport_id = _category_id("Transport")

    page = admin_client.get("/admin/categories").get_data(as_text=True)
    assert 'data-ft-rename="Transport"' in page
    assert "/static/admin_categories.js" in page

    resp = admin_client.post(
        f"/admin/categories/{transport_id}/remove", follow_redirects=True
    )
    body = resp.get_data(as_text=True)
    assert "cannot be removed" in body
    assert "rename it to that category&#39;s name" in body

    resp = admin_client.post(
        f"/admin/categories/{transport_id}/rename",
        data={"name": "food"},
        follow_redirects=True,
    )
    body = resp.get_data(as_text=True)
    assert "Merged into &#39;Food&#39; (1 row moved)." in body
    assert "had a budget for 2025" in body
    assert "Transport" not in category_repo.names()
    expenses = admin_client.get("/expenses?year=2025").get_data(as_text=True)
    assert 'data-category="Food"' in expenses


def test_admin_dashboard_links_to_categories(admin_client):
    page = admin_client.get("/admin/dashboard").get_data(as_text=True)
    assert 'href="/admin/categories"' in page

"""The fixed category list: seeding (migration v5), validation and admin edits."""

import sqlite3
from contextlib import closing

import pytest

from repository import InvalidEdit, RecordNotFound
from repository import budgets as budget_repo
from repository import categories as category_repo
from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from setup.migrations import DEFAULT_CATEGORIES, seed_categories


def _db(tmp_db_dir):
    return closing(sqlite3.connect(str(tmp_db_dir / "finance.db")))


def _expense(category, item="Thing", date="2025-05-01"):
    expense_repo.add_expense(
        date=date,
        category=category,
        item=item,
        location="Shop",
        price=5,
        currency="SGD",
        price_sgd=5,
    )


def _expense_id(tmp_db_dir, item):
    with _db(tmp_db_dir) as conn:
        return conn.execute(
            "SELECT id FROM expenses WHERE item = ?", (item,)
        ).fetchone()[0]


def _ids(names):
    by_name = {c.name: c.id for c in category_repo.list_with_usage()}
    return [by_name[n] for n in names]


def test_fresh_database_lists_the_defaults(tmp_db_dir):
    """A new database (no categorised rows) starts with the default list."""
    assert category_repo.names() == sorted(DEFAULT_CATEGORIES, key=str.lower)


def test_seeding_uses_the_categories_rows_already_have(tmp_db_dir):
    """Upgrading a database with data lists its own categories (trimmed, one per
    case-insensitive name), not the defaults."""
    with _db(tmp_db_dir) as conn:
        conn.execute("CREATE TABLE expenses (id INTEGER PRIMARY KEY, category TEXT)")
        conn.execute("CREATE TABLE budgets (id INTEGER PRIMARY KEY, category TEXT)")
        conn.executemany(
            "INSERT INTO expenses (category) VALUES (?)",
            [("Food",), (" food ",), ("Travel",), ("",), (None,)],
        )
        conn.execute("INSERT INTO budgets (category) VALUES ('Gifts')")
        seed_categories(conn.cursor())
        names = [r[0] for r in conn.execute("SELECT name FROM categories")]
    assert sorted(names) == ["Food", "Gifts", "Travel"]


def test_seeding_is_idempotent(tmp_db_dir):
    """Re-running the step (a reset user_version) adds nothing new."""
    before = category_repo.names()
    with _db(tmp_db_dir) as conn:
        seed_categories(conn.cursor())
        seed_categories(conn.cursor())
        conn.commit()
    assert category_repo.names() == before


def test_canonical_matches_case_insensitively_and_rejects_unknown(tmp_db_dir):
    """A listed name in any case maps to its stored spelling; others are refused."""
    assert category_repo.canonical("  fOOd ") == "Food"
    with pytest.raises(InvalidEdit, match="Unknown category 'Rockets'"):
        category_repo.canonical("Rockets")
    for bad in ("", "   ", None, 3, "x" * 41, "Bad\x07Name"):
        with pytest.raises(InvalidEdit):
            category_repo.canonical(bad)


def test_add_cleans_the_name_and_refuses_duplicates(tmp_db_dir):
    """Names are trimmed with inner spaces collapsed; a duplicate in any case fails."""
    assert category_repo.add("  Pet   Care ") == "Pet Care"
    assert "Pet Care" in category_repo.names()
    with pytest.raises(InvalidEdit, match="already exists"):
        category_repo.add("pet care")


def test_rename_updates_every_row_that_uses_it(tmp_db_dir):
    """Expenses, recurring rows and budgets (live and deleted) follow a rename."""
    _expense("Food", item="Lunch")
    _expense("food", item="Snack")  # legacy spelling: matched case-insensitively
    _expense("Transport", item="Bus")
    recurring_repo.add_recurring(
        start_date="2025-01-01",
        end_date="",
        category="Food",
        item="Meal plan",
        location="Online",
        ori_price=30,
        currency="SGD",
        monthly_sgd=30,
    )
    budget_repo.upsert_budget(2025, "Food", 300)
    budget_repo.delete_budget(2025, budget_repo.list_budgets(2025)[0][0])

    (food_id,) = _ids(["Food"])
    name, renamed = category_repo.rename(food_id, "Groceries")
    assert (name, renamed) == ("Groceries", 4)

    with _db(tmp_db_dir) as conn:
        expense_cats = dict(conn.execute("SELECT item, category FROM expenses"))
        assert expense_cats == {
            "Lunch": "Groceries",
            "Snack": "Groceries",
            "Bus": "Transport",
        }
        assert conn.execute("SELECT category FROM recurring_expenses").fetchall() == [
            ("Groceries",)
        ]
        assert conn.execute("SELECT category FROM budgets").fetchall() == [
            ("Groceries",)
        ]
    assert "Groceries" in category_repo.names()
    assert "Food" not in category_repo.names()


def test_rename_allows_a_case_change_but_not_a_clash(tmp_db_dir):
    """'Food' -> 'FOOD' is fine; renaming onto another listed name is refused."""
    food_id, transport_id = _ids(["Food", "Transport"])
    assert category_repo.rename(food_id, "FOOD")[0] == "FOOD"
    with pytest.raises(InvalidEdit, match="already exists"):
        category_repo.rename(transport_id, "food")
    with pytest.raises(RecordNotFound):
        category_repo.rename(99999, "Anything")


def test_remove_only_unused_categories(tmp_db_dir):
    """A used category (even only by a deleted row) cannot be removed."""
    _expense("Food", item="Gone")
    expense_repo.delete_expense(2025, _expense_id(tmp_db_dir, "Gone"))
    food_id, health_id = _ids(["Food", "Health"])
    with pytest.raises(InvalidEdit, match="used by 1 row"):
        category_repo.remove(food_id)

    assert category_repo.remove(health_id) == "Health"
    assert "Health" not in category_repo.names()
    with pytest.raises(RecordNotFound):
        category_repo.remove(health_id)


def test_list_with_usage_counts_live_and_deleted_rows(tmp_db_dir):
    """The admin page's row count includes rows in Recently deleted."""
    _expense("Food", item="A")
    _expense("Food", item="B")
    expense_repo.delete_expense(2025, _expense_id(tmp_db_dir, "A"))
    uses = {c.name: c.uses for c in category_repo.list_with_usage()}
    assert uses["Food"] == 2
    assert uses["Other"] == 0


def test_changing_an_expense_category_must_use_a_listed_one(tmp_db_dir):
    """Edits may keep an unlisted legacy category, but not change to one."""
    _expense("Legacy Thing", item="Old")  # as an old database might hold
    row_id = _expense_id(tmp_db_dir, "Old")
    expense_repo.edit_expense(2025, row_id, {"category": "Legacy Thing", "item": "X"})
    with pytest.raises(InvalidEdit, match="Unknown category"):
        expense_repo.edit_expense(2025, row_id, {"category": "Rockets"})
    expense_repo.edit_expense(2025, row_id, {"category": "food"})
    with _db(tmp_db_dir) as conn:
        assert conn.execute("SELECT category FROM expenses").fetchone() == ("Food",)

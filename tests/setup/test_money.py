"""Unit tests for the integer-cents money helpers."""

import pytest

from setup.money import (
    MONEY_COLUMNS,
    format_money,
    from_cents,
    rows_money_to_dollars,
    to_cents,
    to_positive_cents,
)


def test_to_cents_basic():
    """Whole and fractional dollar amounts convert to integer cents."""
    assert to_cents(10) == 1000
    assert to_cents(10.0) == 1000
    assert to_cents(12.34) == 1234
    assert to_cents("0.05") == 5
    assert to_cents(0) == 0


def test_to_cents_rounds_half_up():
    """Sub-cent fractions round half-up to the nearest cent."""
    assert to_cents(10.005) == 1001
    assert to_cents(10.004) == 1000
    assert to_cents(0.015) == 2


def test_from_cents_basic():
    """Integer cents convert back to dollar floats; None is treated as zero."""
    assert from_cents(1000) == 10.0
    assert from_cents(1234) == 12.34
    assert from_cents(5) == 0.05
    assert from_cents(0) == 0.0
    assert from_cents(None) == 0.0


def test_round_trip():
    """to_cents then from_cents preserves cent-precision values."""
    for dollars in (0.0, 0.01, 9.99, 12.34, 5000.0, 8025.5):
        assert from_cents(to_cents(dollars)) == dollars


def test_rows_money_to_dollars_converts_named_columns():
    """Only MONEY_COLUMNS are converted; other columns and None are untouched."""
    columns = ["id", "category", "price", "currency", "price_sgd"]
    rows = [(1, "Food", 1234, "SGD", 1234), (2, "Bus", None, "SGD", 250)]
    out = rows_money_to_dollars(rows, columns)
    assert out == [[1, "Food", 12.34, "SGD", 12.34], [2, "Bus", None, "SGD", 2.5]]


def test_money_columns_excludes_threshold():
    """budget_alert_log.threshold is a percent and must not be treated as money."""
    assert "threshold" not in MONEY_COLUMNS
    assert "price" in MONEY_COLUMNS
    assert "monthly_amount" in MONEY_COLUMNS


@pytest.mark.parametrize(
    "bad",
    ["abc", "", "  ", None, True, "NaN", "nan", "Infinity", "-inf", "1e400", "1,000"],
)
def test_to_cents_rejects_malformed_or_non_finite(bad):
    """Malformed, non-finite or overflowing input raises ValueError (not
    decimal.InvalidOperation), so routes can return a 400."""
    with pytest.raises(ValueError):
        to_cents(bad)


def test_to_cents_accepts_numeric_strings():
    """Numeric strings (with surrounding whitespace) still convert."""
    assert to_cents(" 12.345 ") == 1235
    assert to_cents("-4.5") == -450


@pytest.mark.parametrize("bad", [0, "0", -1, "-0.01", "0.004"])
def test_to_positive_cents_rejects_non_positive(bad):
    """Amounts that round to <= 0 cents are rejected."""
    with pytest.raises(ValueError):
        to_positive_cents(bad)


def test_to_positive_cents_ok():
    """Positive amounts convert like to_cents."""
    assert to_positive_cents("0.005") == 1
    assert to_positive_cents(10) == 1000


@pytest.mark.parametrize(
    ("value", "shown"),
    [(4626.2, "4,626.20"), (0.5, "0.50"), (None, "0.00"), (-1234.5, "-1,234.50")],
)
def test_format_money_groups_thousands(value, shown):
    assert format_money(value) == shown

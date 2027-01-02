"""Tests for setup.charts (Plotly figures without inline JS, category donut)."""

import json
import re

import plotly.graph_objects as go

from setup.charts import (
    _tint,
    category_colours,
    category_pie,
    figure_html,
    spending_bars,
    spending_summary,
)


def _payload(html: str) -> dict:
    match = re.search(
        r'<script type="application/json" id="([^"]+)">(.*?)</script>', html, re.S
    )
    assert match
    return {"id": match.group(1), "fig": json.loads(match.group(2))}


def test_renders_div_and_json_data_block_without_executable_script():
    fig = go.Figure(go.Scatter(x=[1, 2], y=[3, 4]))
    html = str(figure_html(fig))
    data = _payload(html)
    div = re.search(
        r'<div id="([^"]+)" class="plotly-graph-div" data-ft-plot="([^"]+)"', html
    )
    assert div and div.group(2) == data["id"] == f"{div.group(1)}-data"
    assert data["fig"]["data"][0]["x"] == [1, 2]
    assert data["fig"]["config"] == {
        "responsive": True,
        "displaylogo": False,
        "showSendToCloud": False,
        "modeBarButtonsToRemove": ["select2d", "lasso2d"],
        "displayModeBar": "hover",
    }
    assert "Plotly.newPlot" not in html
    # Only the JSON block: no script the CSP would have to allow.
    assert re.findall(r"<script\b[^>]*>", html) == [
        f'<script type="application/json" id="{data["id"]}">'
    ]


def test_user_text_cannot_break_out_of_the_data_block():
    label = "</script><script>alert(1)</script><!--&"
    fig = go.Figure(go.Pie(labels=[label], values=[1]))
    fig.update_layout(title=label)
    html = str(figure_html(fig))
    assert html.count("</script>") == 1
    assert "<!--" not in html
    assert _payload(html)["fig"]["data"][0]["labels"] == [label]


def test_div_size_follows_layout_like_to_html():
    sized = str(figure_html(go.Figure(layout={"height": 300})))
    assert 'data-ft-height="300px" data-ft-width="100%"' in sized
    default = str(figure_html(go.Figure()))
    assert 'data-ft-height="100%" data-ft-width="100%"' in default


def test_div_ids_are_unique():
    fig = go.Figure()
    assert (
        _payload(str(figure_html(fig)))["id"] != _payload(str(figure_html(fig)))["id"]
    )


def test_category_pie_marks_recurring_slices():
    """Recurring slices are labelled, hatched, and share their category's colour."""
    pie = category_pie(
        [("Food", 30.0), ("Bills", 5.0)],
        [("Bills", 50.0)],
        {"Food": "JPY 100.00 → SGD 1.00"},
    )
    assert list(pie.labels) == ["Food", "Bills", "Bills (recurring)"]
    assert list(pie.values) == [30.0, 5.0, 50.0]
    colours = list(pie.marker.colors)
    # Three slices all touch each other, so "Bills (recurring)" cannot avoid
    # its everyday slice: it gets a lighter tint of Bills' colour.
    assert len(set(colours)) == 3
    assert colours[2] == _tint(colours[1], 0.45)
    assert list(pie.marker.pattern.shape) == ["", "", "/"]
    assert pie.customdata[0] == "JPY 100.00 → SGD 1.00"
    assert pie.customdata[2].startswith("Recurring")


def _ring_clashes(pie):
    """Pairs of neighbouring slices (the donut is a ring) with one colour."""
    colours = list(pie.marker.colors)
    labels = list(pie.labels)
    n = len(colours)
    return [
        (labels[i], labels[(i + 1) % n])
        for i in range(n)
        if n > 1 and colours[i] == colours[(i + 1) % n]
    ]


def test_category_pie_neighbours_never_share_a_colour_past_the_palette():
    """Twelve categories wrap the ten-colour palette without a clash."""
    daily = [(f"Cat {i}", float(100 - i)) for i in range(12)]
    pie = category_pie(daily)
    assert _ring_clashes(pie) == []


def test_category_pie_first_and_last_slices_differ():
    """Eleven slices: the last one touches the first and must differ from it."""
    daily = [(f"Cat {i}", float(100 - i)) for i in range(11)]
    colours = list(category_pie(daily).marker.colors)
    assert colours[-1] != colours[0]


def test_category_pie_keeps_recurring_off_its_own_everyday_slice():
    """A recurring slice moves so it does not sit next to its own category."""
    pie = category_pie(
        [("Food", 50.0), ("Bills", 30.0), ("Transport", 10.0)],
        [("Transport", 40.0), ("Food", 20.0)],
    )
    labels = list(pie.labels)
    n = len(labels)
    for i, label in enumerate(labels):
        if label.endswith(" (recurring)"):
            category = label.removesuffix(" (recurring)")
            assert category not in (labels[i - 1], labels[(i + 1) % n])
    assert _ring_clashes(pie) == []
    # Recurring slices still share their category's colour and are hatched.
    colours = dict(zip(labels, pie.marker.colors, strict=True))
    assert colours["Food (recurring)"] == colours["Food"]
    assert colours["Transport (recurring)"] == colours["Transport"]
    assert sorted(pie.values) == [10.0, 20.0, 30.0, 40.0, 50.0]


def test_category_pie_many_categories_with_recurring_has_no_clash():
    daily = [(f"Cat {i}", float(100 - i)) for i in range(14)]
    recurring = [(f"Cat {i}", 5.0) for i in range(0, 14, 3)] + [("Rent", 900.0)]
    pie = category_pie(daily, recurring)
    assert _ring_clashes(pie) == []


def test_category_colours_match_the_pie():
    """The dashboard's category list uses the same colours as the donut."""
    daily = [(f"Cat {i}", float(100 - i)) for i in range(12)]
    recurring = [("Cat 11", 5.0), ("Rent", 900.0)]
    pie = category_pie(daily, recurring)
    colours = category_colours(daily, recurring)
    for label, colour in zip(pie.labels, pie.marker.colors, strict=True):
        if not label.endswith(" (recurring)"):
            assert colours[label] == colour


def test_category_colours_up_to_ten_categories_all_differ():
    """With ten categories or fewer every category gets its own colour."""
    daily = [(f"Cat {i}", float(100 - i)) for i in range(8)]
    colours = category_colours(daily, [("Cat 7", 3.0), ("Rent", 900.0), ("Gym", 1)])
    assert len(colours) == 10
    assert len(set(colours.values())) == 10


def test_modebar_can_be_hidden():
    """modebar=False hides Plotly's toolbar (the dashboard's small donut)."""
    html = str(figure_html(go.Figure(), modebar=False))
    payload = _payload(html)["fig"]
    assert payload["config"]["displayModeBar"] is False


def test_spending_bars_start_at_zero_and_keep_empty_days():
    payload = _payload(str(spending_bars([(1, 5.0), (2, 0.0), (3, 7.5)])))["fig"]
    assert payload["data"][0]["type"] == "bar"
    assert payload["data"][0]["x"] == [1, 2, 3]
    assert payload["layout"]["yaxis"]["rangemode"] == "tozero"
    assert "title" not in payload["layout"]


def test_spending_summary_without_spending():
    assert spending_summary([(1, 0.0)]) == "No spending to show."

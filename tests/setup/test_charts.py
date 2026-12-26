"""Tests for setup.charts (Plotly figures without inline JS, category donut)."""

import json
import re

import plotly.graph_objects as go

from setup.charts import category_pie, figure_html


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
    assert data["fig"]["config"] == {"responsive": True}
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
    assert colours[1] == colours[2] != colours[0]
    assert list(pie.marker.pattern.shape) == ["", "", "/"]
    assert pie.customdata[0] == "JPY 100.00 → SGD 1.00"
    assert pie.customdata[2].startswith("Recurring")

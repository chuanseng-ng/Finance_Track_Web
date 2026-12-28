"""Embed Plotly figures without inline JavaScript.

``fig.to_html()`` emits an inline ``<script>Plotly.newPlot(...)</script>``,
which the strict Content-Security-Policy (see :mod:`setup.security_headers`)
blocks. :func:`figure_html` instead renders the chart ``<div>`` plus the figure
as a non-executable ``<script type="application/json">`` data block;
``static/plots.js`` finds each ``[data-ft-plot]`` div, sizes it from its
``data-ft-width``/``data-ft-height`` attributes (a ``style=`` attribute would be
blocked by ``style-src-attr 'none'``) and calls ``Plotly.newPlot`` with that
JSON.
"""

from __future__ import annotations

import uuid
from typing import Any

import plotly.graph_objects as go
from markupsafe import Markup
from plotly.io.json import to_json_plotly

# Characters that could end the <script> data block or open an HTML comment
# are written as JSON \u escapes (only ever found inside JSON strings, so the
# parsed value is unchanged).
_SCRIPT_SAFE = str.maketrans(
    {
        "<": "\\u003c",
        ">": "\\u003e",
        "&": "\\u0026",
        "\u2028": "\\u2028",
        "\u2029": "\\u2029",
    }
)


def _css_size(value: Any) -> str:
    """Return a CSS size: numbers become ``<n>px``, anything else ``100%``."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value}px"
    return "100%"


def figure_html(fig: go.Figure) -> Markup:
    """Return markup that renders *fig* through ``static/plots.js``.

    The ``<div>`` sizing follows ``fig.to_html(full_html=False)``: the layout's
    (or template's) width/height in px, else ``100%``. The chart is responsive,
    as with ``to_html``.
    """
    fig_dict = fig.to_dict()
    layout: dict[str, Any] = fig_dict.get("layout", {})
    template_layout: dict[str, Any] = layout.get("template", {}).get("layout", {})
    width = _css_size(layout.get("width", template_layout.get("width")))
    height = _css_size(layout.get("height", template_layout.get("height")))

    div_id = f"plot-{uuid.uuid4()}"
    payload = (
        '{"data":%s,"layout":%s,"config":{"responsive":true}}'
        % (to_json_plotly(fig_dict.get("data", [])), to_json_plotly(layout))
    ).translate(_SCRIPT_SAFE)
    return Markup(
        '<div id="{id}" class="plotly-graph-div" data-ft-plot="{id}-data"'
        ' data-ft-height="{h}" data-ft-width="{w}"></div>'
        '<script type="application/json" id="{id}-data">{payload}</script>'
    ).format(id=div_id, h=height, w=width, payload=Markup(payload))


# Plotly's default qualitative colours, so a category keeps one colour across
# its everyday and recurring slices.
_CATEGORY_COLOURS = (
    "#636efa",
    "#EF553B",
    "#00cc96",
    "#ab63fa",
    "#FFA15A",
    "#19d3f3",
    "#FF6692",
    "#B6E880",
    "#FF97FF",
    "#FECB52",
)

RECURRING_SUFFIX = " (recurring)"


def category_colours(categories: list[str]) -> dict[str, str]:
    """Colour per category, in first-seen order, as :func:`category_pie` uses."""
    colour: dict[str, str] = {}
    for category in categories:
        colour.setdefault(
            category, _CATEGORY_COLOURS[len(colour) % len(_CATEGORY_COLOURS)]
        )
    return colour


def category_pie(
    daily: list[tuple[str, float]],
    recurring: list[tuple[str, float]] | None = None,
    daily_hover: dict[str, str] | None = None,
) -> go.Pie:
    """Donut of spending by category: everyday expenses plus recurring.

    Recurring slices are labelled ``"<category> (recurring)"`` and hatched in
    their category's colour, so a recurring payment is never mistaken for a
    second everyday expense. *daily_hover* adds a line (e.g. per-currency
    amounts) to an everyday slice's tooltip.
    """
    recurring = recurring or []
    colour = category_colours([category for category, _ in [*daily, *recurring]])
    labels, values, colours, patterns, hover = [], [], [], [], []
    for category, value in daily:
        labels.append(category)
        values.append(value)
        colours.append(colour[category])
        patterns.append("")
        hover.append((daily_hover or {}).get(category) or "Everyday expenses")
    for category, value in recurring:
        labels.append(category + RECURRING_SUFFIX)
        values.append(value)
        colours.append(colour[category])
        patterns.append("/")
        hover.append("Recurring: this month's share")
    return go.Pie(
        labels=labels,
        values=values,
        hole=0.4,
        sort=False,
        # Percentages inside the slices only: outside labels for many small
        # slices squeeze the donut. Layouts set ``uniformtext`` (see
        # PIE_LAYOUT) so labels too small to read are hidden.
        textposition="inside",
        textinfo="label+percent",
        customdata=hover,
        # "overlay" keeps the slice's solid colour under light stripes, so
        # its label stays readable.
        marker={
            "colors": colours,
            "pattern": {
                "shape": patterns,
                "fillmode": "overlay",
                "fgcolor": "#ffffff",
                "fgopacity": 0.45,
                "size": 8,
            },
        },
        hovertemplate=(
            "<b>%{label}</b><br>SGD %{value:.2f}<br>%{customdata}<extra></extra>"
        ),
    )


# Layout for a category_pie. Slices carry their own names, so there is no
# legend (one entry per category *and* recurring category does not fit a
# dashboard card); labels too small to read are hidden and shown on hover.
# Pages explain the hatching in a caption (PIE_CAPTION).
PIE_LAYOUT: dict[str, Any] = {
    "uniformtext": {"minsize": 9, "mode": "hide"},
    "showlegend": False,
}

PIE_CAPTION = (
    "Hatched slices are recurring payments (this month's share). "
    "Hover over a slice for its amount."
)

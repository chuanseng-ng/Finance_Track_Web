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
from collections.abc import Sequence
from typing import Any

import plotly.graph_objects as go
from flask_babel import gettext, lazy_gettext
from markupsafe import Markup
from plotly.io.json import to_json_plotly

from setup.home_currency import home_currency
from setup.money import format_money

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


def figure_html(fig: go.Figure, *, modebar: bool = True, alt: str = "") -> Markup:
    """Return markup that renders *fig* through ``static/plots.js``.

    The ``<div>`` sizing follows ``fig.to_html(full_html=False)``: the layout's
    (or template's) width/height in px, else ``100%``. The chart is responsive,
    as with ``to_html``. ``modebar=False`` hides Plotly's toolbar (zoom,
    download), for small charts where it would only cover the figure. ``alt``
    describes the chart for screen readers, which cannot read the drawing.
    """
    fig_dict = fig.to_dict()
    layout: dict[str, Any] = fig_dict.get("layout", {})
    template_layout: dict[str, Any] = layout.get("template", {}).get("layout", {})
    width = _css_size(layout.get("width", template_layout.get("width")))
    height = _css_size(layout.get("height", template_layout.get("height")))

    div_id = f"plot-{uuid.uuid4()}"
    config: dict[str, Any] = {
        "responsive": True,
        "displaylogo": False,
        # "Share chart..." would upload the figures to Plotly's servers.
        "showSendToCloud": False,
        "modeBarButtonsToRemove": ["select2d", "lasso2d"],
        "displayModeBar": "hover" if modebar else False,
    }
    payload = (
        '{"data":%s,"layout":%s,"config":%s}'
        % (
            to_json_plotly(fig_dict.get("data", [])),
            to_json_plotly(layout),
            to_json_plotly(config),
        )
    ).translate(_SCRIPT_SAFE)
    return Markup(
        '<div id="{id}" class="plotly-graph-div" data-ft-plot="{id}-data"'
        ' data-ft-height="{h}" data-ft-width="{w}"{alt}></div>'
        '<script type="application/json" id="{id}-data">{payload}</script>'
    ).format(
        id=div_id,
        h=height,
        w=width,
        payload=Markup(payload),
        alt=Markup(' role="img" aria-label="{}"').format(alt) if alt else "",
    )


# Design-system accent (--ft-accent in static/css/app.css, light theme).
ACCENT_COLOR = "#0b5d73"

_DAY_MS = 24 * 60 * 60 * 1000


def spending_summary(rows: Sequence[tuple[Any, float]]) -> str:
    """One sentence with a chart's total and highest bar."""
    spent = [(name, amount) for name, amount in rows if amount]
    if not spent:
        return gettext("No spending to show.")
    name, highest = max(spent, key=lambda row: row[1])
    total = format_money(sum(amount for _, amount in spent))
    return gettext(
        "Total %(currency)s %(total)s. Highest: %(name)s, %(currency)s %(highest)s.",
        currency=home_currency(),
        total=total,
        name=name,
        highest=format_money(highest),
    )


def spending_bars(
    rows: Sequence[tuple[Any, float]], *, daily_dates: bool = False
) -> Markup:
    """Bar chart of ``(label, home-currency amount)`` rows, from zero, in order.

    *daily_dates*: the labels are ISO dates on a calendar axis, so days without
    a row show as gaps; each bar is a day wide however far apart they are.
    """
    home = home_currency()
    fig = go.Figure(
        go.Bar(
            x=[name for name, _ in rows],
            y=[amount for _, amount in rows],
            width=0.8 * _DAY_MS if daily_dates else None,
            marker={"color": ACCENT_COLOR, "cornerradius": 4},
            hovertemplate=f"<b>%{{x}}</b><br>{home} %{{y:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(
        xaxis={"type": "date" if daily_dates else "category"},
        yaxis={"title": home, "rangemode": "tozero"},
        margin={"t": 16, "r": 8},
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return figure_html(fig, alt=gettext("Bar chart.") + " " + spending_summary(rows))


# Category colours: a categorical palette checked for colour-blind and
# normal-vision separation between neighbouring colours (the first eight are
# a validated reference order; the last two extend it, also checked). A
# category keeps one colour across its everyday and recurring slices; which
# colour it gets is chosen so that no two neighbouring slices share one (see
# :func:`category_colours`).
_CATEGORY_COLOURS = (
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
    "#0aa5c2",
    "#a8651e",
)


def recurring_label(category: str) -> str:
    """Name of a category's recurring slice."""
    return gettext("%(category)s (recurring)", category=category)


# How far a recurring slice is lightened towards white when it cannot avoid
# touching its own category's everyday slice (e.g. a donut of only three
# slices, where every slice touches every other).
_RECURRING_TINT = 0.45


def _tint(colour: str, amount: float) -> str:
    """Return *colour* (``#rrggbb``) mixed *amount* of the way to white."""
    rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(c + (255 - c) * amount):02x}" for c in rgb)


def _slice_order(
    daily: list[tuple[str, float]], recurring: list[tuple[str, float]]
) -> list[tuple[str, float, bool]]:
    """Slices in drawing order as ``(category, value, is_recurring)``.

    Everyday slices come first, in the order given (largest first), then the
    recurring ones. A recurring slice that would sit next to its own
    category's everyday slice is moved to the latest gap where neither
    neighbour is that category, so the two do not merge into one block of
    colour. The donut is a ring: the last slice also touches the first.
    """
    order: list[tuple[str, float, bool]] = [(c, v, False) for c, v in daily]
    for category, value in recurring:
        n = len(order)
        position = n
        for gap in range(n, 0, -1):
            if category not in (order[gap - 1][0], order[gap % n][0]):
                position = gap
                break
        order.insert(position, (category, value, True))
    return order


def _neighbours(categories: list[str]) -> dict[str, set[str]]:
    """Each category's neighbouring categories around the ring of slices."""
    near: dict[str, set[str]] = {c: set() for c in categories}
    n = len(categories)
    if n > 1:
        for i, category in enumerate(categories):
            for other in (categories[i - 1], categories[(i + 1) % n]):
                if other != category:
                    near[category].add(other)
    return near


def category_colours(
    daily: list[tuple[str, float]], recurring: list[tuple[str, float]] | None = None
) -> dict[str, str]:
    """Colour per category, exactly as :func:`category_pie` draws them.

    Categories take the palette's colours in first-seen order, as before, so
    up to ten categories all differ. Past ten the palette wraps; a category
    whose turn colour is already on a neighbouring slice steps on to the next
    colour that is not. A category has at most four neighbours (two slices,
    two sides each) and the palette has ten colours, so neighbouring slices
    of different categories never match.
    """
    order = [c for c, _, _ in _slice_order(daily, recurring or [])]
    near = _neighbours(order)
    colour: dict[str, str] = {}
    size = len(_CATEGORY_COLOURS)
    for category in order:
        if category in colour:
            continue
        taken = {colour[o] for o in near[category] if o in colour}
        turn = len(colour)
        colour[category] = next(
            c
            for c in (_CATEGORY_COLOURS[(turn + i) % size] for i in range(size))
            if c not in taken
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
    second everyday expense. No two neighbouring slices share a colour (see
    :func:`category_colours`); where a recurring slice cannot avoid touching
    its own everyday slice, it is drawn in a lighter tint. *daily_hover* adds
    a line (e.g. per-currency amounts) to an everyday slice's tooltip.
    """
    recurring = recurring or []
    order = _slice_order(daily, recurring)
    colour = category_colours(daily, recurring)
    labels, values, colours, patterns, hover = [], [], [], [], []
    for i, (category, value, is_recurring) in enumerate(order):
        values.append(value)
        if not is_recurring:
            labels.append(category)
            colours.append(colour[category])
            patterns.append("")
            hover.append(
                (daily_hover or {}).get(category) or gettext("Everyday expenses")
            )
            continue
        labels.append(recurring_label(category))
        touches_own = len(order) > 1 and category in (
            order[i - 1][0],
            order[(i + 1) % len(order)][0],
        )
        colours.append(
            _tint(colour[category], _RECURRING_TINT)
            if touches_own
            else colour[category]
        )
        patterns.append("/")
        hover.append(gettext("Recurring: this month's share"))
    return go.Pie(
        labels=labels,
        values=values,
        hole=0.58,
        sort=False,
        # Percentages inside the slices only: outside labels for many small
        # slices squeeze the donut. Layouts set ``uniformtext`` (see
        # PIE_LAYOUT) so labels too small to read are hidden.
        textposition="inside",
        textinfo="label+percent",
        customdata=hover,
        # "overlay" keeps the slice's solid colour under light stripes, so
        # its label stays readable.
        # A thin line in the card's colour parts the slices (theme.js
        # repaints it for dark mode).
        marker={
            "colors": colours,
            "line": {"color": "#ffffff", "width": 2},
            "pattern": {
                "shape": patterns,
                "fillmode": "overlay",
                "fgcolor": "#ffffff",
                "fgopacity": 0.45,
                "size": 8,
            },
        },
        hovertemplate=(
            f"<b>%{{label}}</b><br>{home_currency()} %{{value:.2f}}"
            "<br>%{customdata}<extra></extra>"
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

PIE_CAPTION = lazy_gettext(
    "Hatched slices are recurring payments (this month's share). "
    "Hover over a slice for its amount."
)

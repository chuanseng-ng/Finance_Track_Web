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

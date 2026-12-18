// Draw the Plotly charts embedded by setup/charts.py:figure_html().
//
// Each chart is a <div data-ft-plot="<id>"> plus a non-executable
// <script type="application/json" id="<id>"> holding {data, layout, config}.
// Rendering from a static file (instead of fig.to_html()'s inline
// Plotly.newPlot script) keeps chart pages working under the strict
// Content-Security-Policy. base.html loads this before theme.js, so the
// charts exist when theme.js recolours them for the active theme.
(function () {
    'use strict';

    if (!window.Plotly) return;
    document.querySelectorAll('[data-ft-plot]').forEach(function (div) {
        var dataEl = document.getElementById(div.getAttribute('data-ft-plot'));
        if (!dataEl) return;
        var fig;
        try {
            fig = JSON.parse(dataEl.textContent);
        } catch (e) {
            return;
        }
        window.Plotly.newPlot(div, fig.data, fig.layout, fig.config);
    });
})();

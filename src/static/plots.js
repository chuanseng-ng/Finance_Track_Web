// Draw the Plotly charts embedded by setup/charts.py:figure_html().
//
// Each chart is a <div data-ft-plot="<id>"> plus a non-executable
// <script type="application/json" id="<id>"> holding {data, layout, config}.
// Rendering from a static file (instead of fig.to_html()'s inline
// Plotly.newPlot script) keeps chart pages working under the strict
// Content-Security-Policy. base.html loads plotly.js, this file and theme.js
// all with `defer`, so they run in that order once the document is parsed:
// the figure divs exist, Plotly is defined, and the charts exist when
// theme.js recolours them for the active theme.
//
// The div's size comes from data-ft-width / data-ft-height rather than a
// style="" attribute, which the CSP's style-src-attr 'none' blocks; setting
// it through the CSSOM here is not governed by CSP.
(function () {
    'use strict';

    // Draw every chart under `root` (default: the whole page). dashboard.js
    // calls it again after swapping in freshly rendered markup.
    function render(root) {
        if (!window.Plotly) return;
        (root || document).querySelectorAll('[data-ft-plot]').forEach(function (div) {
            var dataEl = document.getElementById(div.getAttribute('data-ft-plot'));
            if (!dataEl) return;
            div.style.width = div.getAttribute('data-ft-width') || '100%';
            div.style.height = div.getAttribute('data-ft-height') || '100%';
            var fig;
            try {
                fig = JSON.parse(dataEl.textContent);
            } catch (e) {
                return;
            }
            fig.layout.separators = window.FTLocale.separators;
            window.Plotly.newPlot(div, fig.data, fig.layout, fig.config);
        });
    }

    window.FTPlots = {render: render};
    render(document);
})();

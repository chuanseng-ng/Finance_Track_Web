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

    // Month names and date order on the axes, and the toolbar's tips, in the
    // page's language. Plotly writes a date from d3 codes such as '%b %-d'.
    function registerLocale() {
        var t = window.FTLocale.t;
        var lang = window.FTLocale.lang;
        function dateFormat(options) {
            var codes = {year: '%Y', month: '%b', day: '%-d'};
            options.timeZone = 'UTC';
            return new Intl.DateTimeFormat(lang, options).formatToParts(new Date(0))
                .map(function (part) {
                    // Chinese gives the month as a number, followed by its own "月".
                    if (part.type === 'month' && /^\d+$/.test(part.value)) return '%-m';
                    return codes[part.type] || part.value;
                }).join('');
        }
        function names(options, count, first) {
            options.timeZone = 'UTC';
            var format = new Intl.DateTimeFormat(lang, options);
            return Array.from({length: count}, function (_, i) {
                return format.format(options.month
                    ? Date.UTC(2023, i, 1) : Date.UTC(2023, 0, first + i));
            });
        }
        window.Plotly.register({
            moduleType: 'locale',
            name: 'ft',
            dictionary: {
                'Download plot as a PNG': t('Download plot as a PNG'),
                'Zoom': t('Zoom'),
                'Pan': t('Pan'),
                'Zoom in': t('Zoom in'),
                'Zoom out': t('Zoom out'),
                'Autoscale': t('Autoscale'),
                'Reset axes': t('Reset axes'),
                'Double-click to zoom back out': t('Double-click to zoom back out')
            },
            format: {
                months: names({month: 'long'}, 12),
                shortMonths: names({month: 'short'}, 12),
                days: names({weekday: 'long'}, 7, 1),  // 1 January 2023 is a Sunday
                shortDays: names({weekday: 'short'}, 7, 1),
                month: dateFormat({year: 'numeric', month: 'short'}),
                dayMonth: dateFormat({month: 'short', day: 'numeric'}),
                dayMonthYear: dateFormat({year: 'numeric', month: 'short', day: 'numeric'})
            }
        });
    }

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
            fig.config.locale = 'ft';
            fig.layout.separators = window.FTLocale.separators;
            window.Plotly.newPlot(div, fig.data, fig.layout, fig.config);
        });
    }

    window.FTPlots = {render: render};
    if (window.Plotly) registerLocale();
    render(document);
})();

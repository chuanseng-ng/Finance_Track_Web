// Light/dark theme toggle, persisted in localStorage, plus theme-aware
// recolouring of any embedded Plotly charts.
//
// The page-theme itself is applied by a blocking inline script in base.html's
// <head> (before paint) so there is no flash of light on a dark-mode reload.
// This file only handles the toggle button and the Plotly charts, which are
// rendered with transparent backgrounds server-side but need their font and
// grid colours adjusted to match the active theme.
(function () {
    'use strict';

    var root = document.documentElement;

    function currentTheme() {
        return root.getAttribute('data-bs-theme') === 'dark' ? 'dark' : 'light';
    }

    // The button shows a moon or a sun by CSS (keyed on data-bs-theme);
    // this keeps its pressed state in step for screen readers.
    function setIcon(theme) {
        var button = document.getElementById('theme-toggle');
        if (button) {
            button.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
        }
    }

    function plotlyColors(theme) {
        return theme === 'dark'
            ? { font: '#c9d1d4', grid: 'rgba(255, 255, 255, 0.1)', surface: '#161c21', accent: '#6cc4d1' }
            : { font: '#3d4853', grid: 'rgba(21, 32, 43, 0.08)', surface: '#ffffff', accent: '#0b5d73' };
    }

    // Recolour every embedded Plotly chart for the given theme. plotly.js is
    // only loaded (from /vendor/plotly.min.js, deferred, in base.html's <head>)
    // on pages that render charts, so pages without charts have no
    // window.Plotly and this is a no-op there. plotly.js and plots.js are
    // deferred ahead of this file, so they have run by DOMContentLoaded; retry
    // briefly anyway in case a chart div is still initialising.
    function restylePlots(theme, attempt) {
        attempt = attempt || 0;
        var divs = document.querySelectorAll('.plotly-graph-div');
        if (divs.length === 0) {
            return;
        }
        if (!window.Plotly || typeof window.Plotly.relayout !== 'function') {
            if (attempt < 20) {
                setTimeout(function () { restylePlots(theme, attempt + 1); }, 150);
            }
            return;
        }
        var c = plotlyColors(theme);
        divs.forEach(function (div) {
            window.Plotly.relayout(div, {
                paper_bgcolor: 'rgba(0, 0, 0, 0)',
                plot_bgcolor: 'rgba(0, 0, 0, 0)',
                'font.color': c.font,
                'xaxis.gridcolor': c.grid,
                'yaxis.gridcolor': c.grid,
                'xaxis.zerolinecolor': c.grid,
                'yaxis.zerolinecolor': c.grid,
                'font.family': getComputedStyle(document.body).fontFamily
            });
            function traces(type) {
                return (div.data || []).reduce(function (acc, trace, i) {
                    if (trace.type === type) acc.push(i);
                    return acc;
                }, []);
            }
            // Bars take the theme's accent (--ft-accent in app.css).
            var bars = traces('bar');
            if (bars.length) {
                window.Plotly.restyle(div, {'marker.color': c.accent, 'marker.line.width': 0}, bars);
            }
            // Donut slices are parted by a line in the panel's colour.
            var pies = traces('pie');
            if (pies.length) {
                window.Plotly.restyle(div, {'marker.line.color': c.surface}, pies);
            }
        });
    }

    function applyTheme(theme) {
        root.setAttribute('data-bs-theme', theme);
        setIcon(theme);
        restylePlots(theme);
    }

    // Until the user picks a theme with the button, follow the device's.
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function (e) {
        try {
            if (localStorage.getItem('theme')) return;
        } catch (err) { /* ignore */ }
        applyTheme(e.matches ? 'dark' : 'light');
    });

    // dashboard.js recolours charts it swaps in after a quick add.
    window.FTTheme = {
        restylePlots: function () { restylePlots(currentTheme()); }
    };

    document.addEventListener('DOMContentLoaded', function () {
        var theme = currentTheme();
        setIcon(theme);
        restylePlots(theme);

        var btn = document.getElementById('theme-toggle');
        if (btn) {
            btn.addEventListener('click', function () {
                var theme = currentTheme() === 'dark' ? 'light' : 'dark';
                try {
                    localStorage.setItem('theme', theme);
                } catch (e) { /* ignore */ }
                applyTheme(theme);
            });
        }
    });
})();

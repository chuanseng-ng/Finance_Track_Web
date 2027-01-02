// Show dates and numbers the way this browser's language writes them.
//
// The server writes ISO dates and 1,234.56 numbers; this rewrites, in place:
//   <time data-ft-date datetime="2026-12-31">   ("short" leaves the year out)
//   numbers inside .cell-num, .metric-value and [data-ft-num]
// Only put [data-ft-num] on text the app wrote, never on what a user typed.
// Editable cells keep the plain form, because their text is saved back.
(function () {
    'use strict';

    // The browser's own format, unless a different language was picked in the
    // menu: then the format follows the page.
    var root = document.documentElement;
    var lang = navigator.language || root.lang;
    if (root.hasAttribute('data-ft-lang-chosen') &&
            lang.split('-')[0] !== root.lang.split('-')[0]) lang = root.lang;

    // The scripts' text in the page's language: t('Hi {name}', {name: 'A'}).
    // Every text used is listed in setup/i18n.py (JS_MESSAGES).
    var messages = JSON.parse(document.getElementById('ft-messages').textContent);
    function t(text, values) {
        return (messages[text] || text).replace(/\{(\w+)\}/g, function (match, name) {
            return values && name in values ? values[name] : match;
        });
    }

    // The language menu: remember the choice for a year and show it.
    document.querySelectorAll('[data-ft-language]').forEach(function (button) {
        button.addEventListener('click', function () {
            document.cookie = 'ft_lang=' + button.getAttribute('data-ft-language') +
                '; path=/; max-age=31536000; SameSite=Lax' +
                (location.protocol === 'https:' ? '; Secure' : '');
            location.reload();
        });
    });

    var NUMBER = /\d{1,3}(?:,\d{3})*\.(\d{1,2})(?!\d)/g;

    function number(text) {
        return text.replace(NUMBER, function (match, decimals) {
            return Number(match.replace(/,/g, '')).toLocaleString(lang, {
                minimumFractionDigits: decimals.length,
                maximumFractionDigits: decimals.length
            });
        });
    }

    function date(el) {
        var iso = el.getAttribute('datetime');
        if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return;
        var day = new Date(iso + 'T00:00:00Z');
        if (isNaN(day.getTime())) return;
        el.textContent = day.toLocaleDateString(lang, el.getAttribute('data-ft-date') === 'short'
            ? {day: 'numeric', month: 'short', timeZone: 'UTC'}
            : {day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC'});
    }

    function apply(root) {
        root.querySelectorAll('time[data-ft-date]').forEach(date);
        root.querySelectorAll('.cell-num, .metric-value, [data-ft-num]').forEach(function (el) {
            if (el.closest('#editableTable')) return;
            el.childNodes.forEach(function (node) {
                if (node.nodeType === Node.TEXT_NODE) node.nodeValue = number(node.nodeValue);
            });
        });
    }

    // Decimal and thousands marks for Plotly's layout.separators.
    function separators() {
        var parts = new Intl.NumberFormat(lang, {numberingSystem: 'latn'}).formatToParts(12345678.9);
        var find = function (type, fallback) {
            var part = parts.find(function (p) { return p.type === type; });
            return part ? part.value : fallback;
        };
        return find('decimal', '.') + find('group', ',');
    }

    window.FTLocale = {t: t, lang: lang, apply: apply, separators: separators()};
    apply(document);
})();

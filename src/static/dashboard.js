// Dashboard (index.html): quick-add forms, the custom-range plot form, and the
// browser notification for budget alerts. Loaded as a static file so the page
// needs no inline script under the strict Content-Security-Policy.
(function () {
    'use strict';

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.content : '';

    function value(id) {
        return document.getElementById(id).value;
    }

    // POST `body()` as JSON to `url` when form `formId` is submitted, then
    // alert the server's reply. Success responses carry `message`, error
    // responses carry `error`; a non-JSON reply (e.g. a proxy error page) or a
    // network failure falls back to a generic message rather than "undefined".
    function bindQuickAdd(formId, url, body) {
        var form = document.getElementById(formId);
        if (!form) return;
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            fetch(url, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
                body: JSON.stringify(body())
            }).then(function (response) {
                return response.json().then(function (data) {
                    return data || {};
                }, function () {
                    return { error: 'Request failed (HTTP ' + response.status + ').' };
                });
            }, function () {
                return { error: 'Network error: could not reach the server.' };
            }).then(function (data) {
                alert(data.message || data.error || 'Request failed.');
            });
        });
    }

    bindQuickAdd('expense-form', '/add_expense', function () {
        return {
            date: value('date'),
            category: value('category'),
            item: value('item'),
            location: value('location'),
            price: value('price'),
            currency: value('currency')
        };
    });

    bindQuickAdd('recurring-form', '/add_recurring', function () {
        return {
            start_date: value('start_date'),
            end_date: value('end_date'),
            category: value('recurring_category'),
            item: value('recurring_item'),
            location: value('recurring_location'),
            price: value('recurring_price'),
            currency: value('recurring_currency')
        };
    });

    bindQuickAdd('salary-form', '/add_salary', function () {
        return {
            start_date: value('salary_start_date'),
            amount: value('salary_amount'),
            currency: value('salary_currency')
        };
    });

    var rangeForm = document.getElementById('custom-range-form');
    if (rangeForm) {
        rangeForm.addEventListener('submit', function (e) {
            e.preventDefault();
            var params = new URLSearchParams({
                start_date: value('custom_start_date'),
                end_date: value('custom_end_date')
            });
            window.location.href = '/plot_custom_expenditure?' + params.toString();
        });
    }

    // Browser notification for budget alerts. The in-page banner is the
    // always-visible fallback; this adds an OS-level notification when allowed.
    (function () {
        var dataEl = document.getElementById('budget-alerts-data');
        if (!dataEl || !('Notification' in window)) return;
        var alerts;
        try {
            alerts = JSON.parse(dataEl.textContent);
        } catch (e) {
            return;
        }
        if (!Array.isArray(alerts) || alerts.length === 0) return;

        // Fire at most once per browser session to avoid re-notifying on every
        // dashboard revisit. The banner still shows every load.
        var key = 'budgetAlertNotified';
        if (sessionStorage.getItem(key) === alerts.length.toString()) return;

        function show() {
            var names = alerts.map(function (a) { return a.category; }).join(', ');
            var plural = alerts.length === 1 ? 'category' : 'categories';
            new Notification('Budget alert', {
                body: alerts.length + ' ' + plural + ' over budget this month: ' + names
            });
            sessionStorage.setItem(key, alerts.length.toString());
        }

        if (Notification.permission === 'granted') {
            show();
        } else if (Notification.permission !== 'denied') {
            Notification.requestPermission().then(function (perm) {
                if (perm === 'granted') show();
            });
        }
    })();

    // Budget progress bars: the width comes from data-pct because the CSP's
    // style-src-attr 'none' blocks style="width: ..." in markup. Setting it
    // through the CSSOM is not governed by CSP.
    Array.prototype.forEach.call(
        document.querySelectorAll('.progress-bar[data-pct]'),
        function (bar) {
            var pct = parseFloat(bar.getAttribute('data-pct'));
            if (!isNaN(pct)) bar.style.width = Math.max(0, Math.min(pct, 100)) + '%';
        }
    );
})();

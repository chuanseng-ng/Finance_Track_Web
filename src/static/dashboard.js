// Dashboard (index.html): the Add an Expense form (results as toasts; the
// totals, donut, budget bars and recent list refresh in place), the phone
// "+" button, and the browser notification for budget alerts. Loaded as a static file so the page
// needs no inline script under the strict Content-Security-Policy.
(function () {
    'use strict';

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.content : '';

    function value(id) {
        return document.getElementById(id).value;
    }

    function toast(message, isError) {
        if (window.FTUndo) {
            if (isError) window.FTUndo.showError(message);
            else window.FTUndo.showToast(message, null);
        }
    }

    // Local (not UTC) date as YYYY-MM-DD, for the date inputs' default.
    function today() {
        var d = new Date();
        var pad = function (n) { return (n < 10 ? '0' : '') + n; };
        return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
    }

    function defaultDate() {
        var date = document.getElementById('date');
        if (date && !date.value) date.value = today();
    }

    // Size budget bars and colour the category legend under `root`. The CSP's
    // style-src-attr 'none' blocks style="..." in markup, so widths and
    // colours come from data-* attributes and are set through the CSSOM
    // (not governed by CSP). A bar's label shows the real percentage; its
    // width stops at 100%.
    function applyStyles(root) {
        root.querySelectorAll('.progress-bar[data-pct]').forEach(function (bar) {
            var pct = parseFloat(bar.getAttribute('data-pct'));
            if (!isNaN(pct)) bar.style.width = Math.max(0, Math.min(pct, 100)) + '%';
        });
        root.querySelectorAll('[data-ft-color]').forEach(function (el) {
            el.style.backgroundColor = el.getAttribute('data-ft-color');
        });
    }

    // Re-render the totals, donut, budget bars and recent list after a quick
    // add: fetch the dashboard again (same month) and swap in each of its
    // [data-ft-live] sections by id. While it runs, <body data-ft-refreshing>
    // is set (the browser tests wait on it). index.html always loads
    // plotly.js, so a month's first chart can draw.
    function refreshSummary() {
        if (!document.querySelector('[data-ft-live]')) return Promise.resolve();
        document.body.setAttribute('data-ft-refreshing', '');
        var url = window.location.pathname + window.location.search;
        return fetch(url, {credentials: 'same-origin'}).then(function (resp) {
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            return resp.text();
        }).then(function (html) {
            var doc = new DOMParser().parseFromString(html, 'text/html');
            document.querySelectorAll('[data-ft-live]').forEach(function (old) {
                var fresh = old.id && doc.getElementById(old.id);
                if (!fresh) return;
                var node = document.importNode(fresh, true);
                old.replaceWith(node);
                applyStyles(node);
                window.FTLocale.apply(node);
                if (window.FTPlots) window.FTPlots.render(node);
            });
            if (window.FTTheme) window.FTTheme.restylePlots();
        }).catch(function () {
            // The add worked; only the refresh failed.
            toast('Saved, but the totals could not refresh. Reload the page to see them.', true);
        }).then(function () {
            document.body.removeAttribute('data-ft-refreshing');
        });
    }

    // POST `body()` as JSON to `url` when form `formId` is submitted. Success
    // replies carry `message`, errors `error`; a non-JSON reply (e.g. a proxy
    // error page) or a network failure gets a generic message. An error stays
    // in the form, success is a toast; on success `afterSave(form, sent)` resets the form.
    function bindQuickAdd(formId, url, body, afterSave) {
        var form = document.getElementById(formId);
        if (!form) return;
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            var submit = form.querySelector('button[type="submit"]');
            if (submit) submit.disabled = true;
            window.FTForms.showFormError(form, '');
            var sent = body();
            fetch(url, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
                body: JSON.stringify(sent)
            }).then(function (response) {
                return response.json().then(function (data) {
                    data = data || {};
                    data.ok = response.ok && !data.error;
                    return data;
                }, function () {
                    return { error: 'Request failed (HTTP ' + response.status + ').' };
                });
            }, function () {
                return { error: 'Network error: could not reach the server.' };
            }).then(function (data) {
                if (submit) submit.disabled = false;
                if (!data.ok) {
                    window.FTForms.showFormError(form, data.error || 'Request failed.');
                    return;
                }
                toast(data.message || 'Saved.');
                afterSave(form, sent);
                refreshSummary();
            });
        });
    }

    // Keep Date, Category, Location and Currency for the next entry (often
    // the same day and shop); clear what changes every time.
    bindQuickAdd('expense-form', '/add_expense', function () {
        return {
            date: value('date'),
            category: value('category'),
            item: value('item'),
            location: value('location'),
            price: value('price'),
            currency: value('currency')
        };
    }, function (form, sent) {
        if (window.FTForms) window.FTForms.rememberItemCategory(sent.item, sent.category);
        document.getElementById('item').value = '';
        document.getElementById('price').value = '';
        document.getElementById('item').focus();
    });

    // The Clear buttons (type=reset) put back the defaults: today's date and
    // the remembered currency / category. reset fires before the fields
    // change, so apply them on the next tick.
    document.querySelectorAll('#expense-form').forEach(function (form) {
        form.addEventListener('reset', function () {
            setTimeout(function () {
                if (window.FTForms) window.FTForms.applyRemembered(form);
                defaultDate();
            }, 0);
        });
    });

    defaultDate();

    // Phones: the floating + button jumps to the form and focuses Item.
    var fab = document.getElementById('ft-fab');
    if (fab) {
        fab.addEventListener('click', function (e) {
            var form = document.getElementById('expense-form');
            if (!form) return;
            e.preventDefault();
            form.scrollIntoView({behavior: 'smooth', block: 'start'});
            document.getElementById('item').focus({preventScroll: true});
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

    applyStyles(document);
})();

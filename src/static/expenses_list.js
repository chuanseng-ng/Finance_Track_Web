// Expense list (expenses_list.html): the Edit modal. Each row's Edit button
// carries data-ft-edit and the row's <tr> holds the values as data-* fields;
// clicks are handled by delegation, so no inline handlers are needed.
(function () {
    'use strict';

    var t = window.FTLocale.t;

    // POST helper: returns the parsed JSON reply. A network failure or a
    // non-JSON body (e.g. a proxy error page) becomes an {error} object so the
    // caller always has a message to show instead of an unhandled rejection.
    async function fetchJSON(url, init) {
        var resp;
        try {
            resp = await fetch(url, init);
        } catch (e) {
            return {error: t('Network error: could not reach the server.')};
        }
        try {
            return (await resp.json()) || {};
        } catch (e) {
            return {error: t('Request failed (HTTP {status}).', {status: resp.status})};
        }
    }

    var modalEl = document.getElementById('editModal');
    if (!modalEl) return;
    var editModal = null;

    function modal() {
        if (!editModal) editModal = new bootstrap.Modal(modalEl);
        return editModal;
    }

    // Select the row's value in a <select> (category or currency): match it
    // case-insensitively; a value not in the list (a category no longer
    // listed, an uncommon currency) is added as an option so the row can
    // still be saved unchanged.
    function selectCategory(select, value) {
        var wanted = (value || '').trim().toLowerCase();
        var match = Array.prototype.find.call(select.options, function (o) {
            return o.value && o.value.toLowerCase() === wanted;
        });
        if (!match && wanted) {
            match = new Option(value.trim(), value.trim());
            select.add(match);
        }
        select.value = match ? match.value : '';
    }

    function openEditModal(row) {
        document.getElementById('edit-id').value = row.dataset.id;
        document.getElementById('edit-year').value = row.dataset.year;
        document.getElementById('edit-date').value = row.dataset.date;
        selectCategory(document.getElementById('edit-category'), row.dataset.category);
        document.getElementById('edit-item').value = row.dataset.item;
        document.getElementById('edit-location').value = row.dataset.location;
        document.getElementById('edit-price').value = row.dataset.price;
        selectCategory(document.getElementById('edit-currency'), row.dataset.currency);
        document.getElementById('edit-price_sgd').value = row.dataset.price_sgd;
        document.getElementById('edit-error').classList.add('d-none');
        modal().show();
    }

    async function saveEdit() {
        var csrfToken = document.querySelector('meta[name="csrf-token"]').content;
        var id = document.getElementById('edit-id').value;
        var year = document.getElementById('edit-year').value;
        var fields = {};
        ['date', 'category', 'item', 'location', 'price', 'currency'].forEach(function (col) {
            fields[col] = document.getElementById('edit-' + col).value;
        });
        var errEl = document.getElementById('edit-error');
        errEl.classList.add('d-none');

        // One request: the server re-converts price_sgd; if the date's year
        // changes, the row now lists under that year.
        var data = await fetchJSON('/expense/' + encodeURIComponent(id) + '/edit', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken},
            body: JSON.stringify({fields: fields, year: parseInt(year, 10)})
        });
        if (!data.success) {
            errEl.textContent = data.error || t('Save failed.');
            errEl.classList.remove('d-none');
            return;
        }
        // Reload so derived values (home-currency amount) and moved rows render correctly.
        window.location.reload();
    }

    // Edit opens from its button, or from a tap anywhere else on the row
    // (but not on the Delete button or a link).
    document.addEventListener('click', function (e) {
        if (!(e.target instanceof Element)) return;
        var btn = e.target.closest('[data-ft-edit]');
        if (btn) {
            openEditModal(btn.closest('tr'));
            return;
        }
        if (e.target.closest('button, a, input, select, label')) return;
        var row = e.target.closest('tr.ft-row-clickable');
        if (row) openEditModal(row);
    });

    // Filters apply as soon as a drop-down or the year changes; the search box
    // applies on Enter or when it loses focus with a new value. The Apply
    // button is only needed without JavaScript.
    var filterForm = document.getElementById('ft-filter-form');
    if (filterForm) {
        var apply = document.getElementById('f-apply');
        if (apply) apply.classList.add('d-none');
        ['f-year', 'f-month', 'f-category', 'f-q'].forEach(function (id) {
            var el = document.getElementById(id);
            if (!el) return;
            el.addEventListener('change', function () {
                if (id === 'f-year' && !el.checkValidity()) return;
                filterForm.requestSubmit();
            });
        });
    }
    document.getElementById('edit-save').addEventListener('click', saveEdit);
})();

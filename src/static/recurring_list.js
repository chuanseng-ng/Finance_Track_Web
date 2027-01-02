// Recurring list (recurring_list.html): the Edit modal. Each row's Edit button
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

    // Add a recurring expense; the page reloads to list it (an error shows
    // in the form and keeps what was typed).
    var addForm = document.getElementById('recurring-form');
    if (addForm) {
        addForm.addEventListener('submit', async function (e) {
            e.preventDefault();
            var submit = addForm.querySelector('button[type="submit"]');
            submit.disabled = true;
            window.FTForms.showFormError(addForm, '');
            var val = function (id) { return document.getElementById(id).value; };
            var data = await fetchJSON('/add_recurring', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content
                },
                body: JSON.stringify({
                    start_date: val('start_date'),
                    end_date: val('end_date'),
                    category: val('recurring_category'),
                    item: val('recurring_item'),
                    location: val('recurring_location'),
                    price: val('recurring_price'),
                    currency: val('recurring_currency')
                })
            });
            submit.disabled = false;
            if (data.error || !data.message) {
                window.FTForms.showFormError(addForm, data.error || t('Request failed.'));
                return;
            }
            window.location.reload();
        });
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
        document.getElementById('edit-start_date').value = row.dataset.start_date;
        document.getElementById('edit-end_date').value = row.dataset.end_date;
        selectCategory(document.getElementById('edit-category'), row.dataset.category);
        document.getElementById('edit-item').value = row.dataset.item;
        document.getElementById('edit-location').value = row.dataset.location;
        document.getElementById('edit-price').value = row.dataset.price;
        selectCategory(document.getElementById('edit-currency'), row.dataset.currency);
        document.getElementById('edit-error').classList.add('d-none');
        modal().show();
    }

    async function saveEdit() {
        var csrfToken = document.querySelector('meta[name="csrf-token"]').content;
        var id = document.getElementById('edit-id').value;
        var year = document.getElementById('edit-year').value;
        var errEl = document.getElementById('edit-error');
        errEl.classList.add('d-none');

        var payload = {
            year: parseInt(year, 10),
            end_date: document.getElementById('edit-end_date').value,
            category: document.getElementById('edit-category').value,
            item: document.getElementById('edit-item').value,
            location: document.getElementById('edit-location').value,
            price: document.getElementById('edit-price').value,
            currency: document.getElementById('edit-currency').value
        };

        var data = await fetchJSON('/recurring/' + encodeURIComponent(id) + '/edit', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken},
            body: JSON.stringify(payload)
        });
        if (!data.success) {
            errEl.textContent = data.error || t('Save failed.');
            errEl.classList.remove('d-none');
            return;
        }
        // Reload to reflect the converted amount.
        window.location.reload();
    }

    document.addEventListener('click', function (e) {
        var btn = e.target.closest('[data-ft-edit]');
        if (btn) openEditModal(btn.closest('tr'));
    });
    document.getElementById('edit-save').addEventListener('click', saveEdit);
})();

// Income page (income.html): the Add a Salary form and the salary Edit
// dialog. Both reload the page after a save, since a new salary also ends
// the one before it and changes which one is current.
(function () {
    'use strict';

    var t = window.FTLocale.t;

    function csrfToken() {
        var meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.content : '';
    }

    // POST JSON; a network failure or a non-JSON reply (e.g. a proxy error
    // page) becomes an {error} object so there is always a message to show.
    async function postJSON(url, body) {
        var resp;
        try {
            resp = await fetch(url, {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken()},
                body: JSON.stringify(body)
            });
        } catch (e) {
            return {error: t('Network error: could not reach the server.')};
        }
        try {
            var data = (await resp.json()) || {};
            if (!resp.ok && !data.error) data.error = t('Request failed (HTTP {status}).', {status: resp.status});
            return data;
        } catch (e) {
            return {error: t('Request failed (HTTP {status}).', {status: resp.status})};
        }
    }

    function value(id) {
        return document.getElementById(id).value;
    }

    var form = document.getElementById('salary-form');
    if (form) {
        form.addEventListener('submit', async function (e) {
            e.preventDefault();
            var submit = form.querySelector('button[type="submit"]');
            submit.disabled = true;
            window.FTForms.showFormError(form, '');
            var data = await postJSON('/add_salary', {
                employer: value('salary_employer'),
                start_date: value('salary_start_date'),
                amount: value('salary_amount'),
                currency: value('salary_currency')
            });
            submit.disabled = false;
            if (data.error) {
                window.FTForms.showFormError(form, data.error);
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

    // Select the row's currency, adding it as an option when it is not one
    // of the common ones.
    function selectCurrency(select, code) {
        code = code.trim().toUpperCase();
        if (!Array.prototype.some.call(select.options, function (o) { return o.value === code; })) {
            select.add(new Option(code, code));
        }
        select.value = code;
    }

    function openEditModal(row) {
        document.getElementById('edit-id').value = row.dataset.id;
        document.getElementById('edit-employer').value = row.dataset.employer;
        document.getElementById('edit-start_date').value = row.dataset.start_date;
        document.getElementById('edit-amount').value = row.dataset.amount;
        selectCurrency(document.getElementById('edit-currency'), row.dataset.currency);
        document.getElementById('edit-error').classList.add('d-none');
        modal().show();
    }

    async function saveEdit() {
        var errEl = document.getElementById('edit-error');
        errEl.classList.add('d-none');
        var id = value('edit-id');
        var data = await postJSON('/salary/' + encodeURIComponent(id) + '/edit', {
            employer: value('edit-employer'),
            amount: value('edit-amount'),
            currency: value('edit-currency')
        });
        if (!data.success) {
            errEl.textContent = data.error || t('Save failed.');
            errEl.classList.remove('d-none');
            return;
        }
        window.location.reload();
    }

    document.addEventListener('click', function (e) {
        var btn = e.target.closest('[data-ft-edit]');
        if (btn) openEditModal(btn.closest('tr'));
    });
    document.getElementById('edit-save').addEventListener('click', saveEdit);
})();

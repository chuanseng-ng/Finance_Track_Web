// Budgets page (budgets.html): the Add / Update Budget form, the in-row
// amount editor (the row's Edit button) and the progress bar widths. The
// page's year comes from the Save button's data-year attribute.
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

    var saveBtn = document.getElementById('b-save');
    if (!saveBtn) return;

    var year = parseInt(saveBtn.dataset.year, 10);

    // Bar widths come from data-pct (inline style= is blocked by the CSP);
    // the label keeps the real percentage, the width stops at 100%.
    document.querySelectorAll('.progress-bar[data-pct]').forEach(function (bar) {
        var pct = parseFloat(bar.getAttribute('data-pct'));
        if (!isNaN(pct)) bar.style.width = Math.max(0, Math.min(pct, 100)) + '%';
    });

    // POST /budgets upserts by category: the same call adds or changes one.
    function postBudget(category, amount) {
        var csrfToken = document.querySelector('meta[name="csrf-token"]').content;
        return fetchJSON('/budgets', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken},
            body: JSON.stringify({
                category: category,
                monthly_amount: parseFloat(amount),
                year: year
            })
        });
    }

    async function saveBudget() {
        var category = document.getElementById('b-category').value.trim();
        var monthlyAmount = document.getElementById('b-amount').value;
        var errEl = document.getElementById('b-error');
        errEl.classList.add('d-none');
        if (!category || !monthlyAmount) {
            errEl.textContent = t('Category and amount are required.');
            errEl.classList.remove('d-none');
            return;
        }
        var data = await postBudget(category, monthlyAmount);
        if (data.success) {
            location.reload();
        } else {
            errEl.textContent = data.error || t('Save failed.');
            errEl.classList.remove('d-none');
        }
    }

    // In-row edit: the Edit button swaps the amount for an input.
    function toggleEdit(row, editing) {
        row.querySelector('.ft-budget-amount').classList.toggle('d-none', editing);
        row.querySelector('.ft-budget-edit').classList.toggle('d-none', !editing);
        var input = row.querySelector('.ft-budget-input');
        if (editing) {
            input.value = row.dataset.amount;
            input.focus();
            input.select();
        }
    }

    var body = document.getElementById('budget-table-body');
    if (body) {
        body.addEventListener('click', function (e) {
            var row = e.target.closest('tr');
            if (!row) return;
            if (e.target.closest('[data-ft-edit]')) toggleEdit(row, true);
            else if (e.target.closest('[data-ft-cancel]')) toggleEdit(row, false);
        });
        body.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && e.target.classList.contains('ft-budget-input')) {
                toggleEdit(e.target.closest('tr'), false);
            }
        });
        body.addEventListener('submit', async function (e) {
            e.preventDefault();
            var row = e.target.closest('tr');
            var amount = row.querySelector('.ft-budget-input').value;
            if (!amount || parseFloat(amount) <= 0) {
                window.FTUndo.showError(t('Enter an amount greater than zero.'));
                return;
            }
            var data = await postBudget(row.dataset.category, amount);
            if (data.success) {
                location.reload();
            } else {
                window.FTUndo.showError(data.error || t('Save failed.'));
            }
        });
    }

    saveBtn.addEventListener('click', saveBudget);
})();

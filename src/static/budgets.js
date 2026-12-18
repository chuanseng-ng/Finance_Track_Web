// Budgets page (budgets.html): the Add / Update Budget form. The page's year
// comes from the Save button's data-year attribute.
(function () {
    'use strict';

    // POST helper: returns the parsed JSON reply. A network failure or a
    // non-JSON body (e.g. a proxy error page) becomes an {error} object so the
    // caller always has a message to show instead of an unhandled rejection.
    async function fetchJSON(url, init) {
        var resp;
        try {
            resp = await fetch(url, init);
        } catch (e) {
            return {error: 'Network error: could not reach the server.'};
        }
        try {
            return (await resp.json()) || {};
        } catch (e) {
            return {error: 'Request failed (HTTP ' + resp.status + ').'};
        }
    }

    var saveBtn = document.getElementById('b-save');
    if (!saveBtn) return;

    async function saveBudget() {
        var csrfToken = document.querySelector('meta[name="csrf-token"]').content;
        var category = document.getElementById('b-category').value.trim();
        var monthlyAmount = document.getElementById('b-amount').value;
        var errEl = document.getElementById('b-error');
        errEl.classList.add('d-none');
        if (!category || !monthlyAmount) {
            errEl.textContent = 'Category and amount are required.';
            errEl.classList.remove('d-none');
            return;
        }
        var data = await fetchJSON('/budgets', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken},
            body: JSON.stringify({
                category: category,
                monthly_amount: parseFloat(monthlyAmount),
                year: parseInt(saveBtn.dataset.year, 10)
            })
        });
        if (data.success) {
            location.reload();
        } else {
            errEl.textContent = data.error || 'Save failed.';
            errEl.classList.remove('d-none');
        }
    }

    saveBtn.addEventListener('click', saveBudget);
})();

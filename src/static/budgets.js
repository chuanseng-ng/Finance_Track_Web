// Budgets page (budgets.html): the Add / Update Budget form. The page's year
// comes from the Save button's data-year attribute.
(function () {
    'use strict';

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
        var resp = await fetch('/budgets', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken},
            body: JSON.stringify({
                category: category,
                monthly_amount: parseFloat(monthlyAmount),
                year: parseInt(saveBtn.dataset.year, 10)
            })
        });
        var data = await resp.json();
        if (data.success) {
            location.reload();
        } else {
            errEl.textContent = data.error || 'Save failed.';
            errEl.classList.remove('d-none');
        }
    }

    saveBtn.addEventListener('click', saveBudget);
})();

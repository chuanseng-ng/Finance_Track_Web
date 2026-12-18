// Soft delete with Undo, and the "Recently deleted" page actions.
//
// No inline event handlers: buttons carry data attributes and this file binds
// them by event delegation.
//
//   <button data-ft-delete="/expense/3/delete" data-ft-year="2025"
//           data-ft-confirm="Delete this expense?" data-ft-label="Expense">
//     POSTs {year} with the CSRF header, removes the button's <tr> and shows a
//     toast whose Undo button POSTs the response's restore_url and reloads.
//   <button data-ft-restore="/expense/3/restore">   (Recently deleted page)
//   <button data-ft-purge="/deleted/expense/3/purge" data-ft-confirm="...">
(function () {
    'use strict';

    function csrfToken() {
        var meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.content : '';
    }

    async function postJSON(url, body) {
        var resp = await fetch(url, {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken()},
            body: JSON.stringify(body || {})
        });
        var data = {};
        try { data = await resp.json(); } catch (e) { /* non-JSON error page */ }
        return {ok: resp.ok && data.success === true, data: data};
    }

    function toastContainer() {
        var el = document.getElementById('ft-toast-container');
        if (!el) {
            el = document.createElement('div');
            el.id = 'ft-toast-container';
            el.className = 'toast-container position-fixed bottom-0 end-0 p-3';
            document.body.appendChild(el);
        }
        return el;
    }

    // Show a toast with `message` and, when restoreUrl is given, an Undo button.
    function showToast(message, restoreUrl) {
        var toast = document.createElement('div');
        toast.className = 'toast ft-toast align-items-center';
        toast.setAttribute('role', 'status');
        toast.setAttribute('aria-live', 'polite');
        toast.setAttribute('aria-atomic', 'true');

        var row = document.createElement('div');
        row.className = 'd-flex align-items-center';
        var body = document.createElement('div');
        body.className = 'toast-body';
        body.textContent = message;
        row.appendChild(body);

        if (restoreUrl) {
            var undo = document.createElement('button');
            undo.type = 'button';
            undo.className = 'btn btn-sm btn-success ms-auto';
            undo.textContent = 'Undo';
            undo.setAttribute('data-ft-undo', restoreUrl);
            row.appendChild(undo);
        }
        var close = document.createElement('button');
        close.type = 'button';
        close.className = 'btn-close me-2 m-auto' + (restoreUrl ? ' ms-2' : '');
        close.setAttribute('data-bs-dismiss', 'toast');
        close.setAttribute('aria-label', 'Close');
        row.appendChild(close);
        toast.appendChild(row);

        toastContainer().appendChild(toast);
        toast.addEventListener('hidden.bs.toast', function () { toast.remove(); });
        if (window.bootstrap && window.bootstrap.Toast) {
            window.bootstrap.Toast.getOrCreateInstance(toast, {delay: 10000}).show();
        } else {
            toast.classList.add('show');
        }
        return toast;
    }

    async function onDelete(btn) {
        var question = btn.getAttribute('data-ft-confirm');
        if (question && !window.confirm(question)) return;
        var year = parseInt(btn.getAttribute('data-ft-year'), 10);
        var result = await postJSON(btn.getAttribute('data-ft-delete'), {year: year});
        if (!result.ok) {
            window.alert(result.data.error || 'Delete failed.');
            return;
        }
        var tr = btn.closest('tr');
        if (tr) tr.remove();
        var label = btn.getAttribute('data-ft-label') || 'Item';
        showToast(label + ' deleted.', result.data.restore_url);
    }

    async function onUndo(btn) {
        btn.disabled = true;
        var result = await postJSON(btn.getAttribute('data-ft-undo'));
        if (!result.ok) {
            btn.disabled = false;
            window.alert(result.data.error || 'Undo failed.');
            return;
        }
        // Reload so totals and the row's position render as before the delete.
        window.location.reload();
    }

    async function onRestoreOrPurge(btn, attr, doneMessage) {
        var question = btn.getAttribute('data-ft-confirm');
        if (question && !window.confirm(question)) return;
        btn.disabled = true;
        var result = await postJSON(btn.getAttribute(attr));
        if (!result.ok) {
            btn.disabled = false;
            window.alert(result.data.error || 'Request failed.');
            return;
        }
        var tr = btn.closest('tr');
        if (tr) {
            var tbody = tr.parentElement;
            tr.remove();
            if (tbody && !tbody.querySelector('tr')) {
                var empty = document.getElementById('ft-deleted-empty');
                if (empty) empty.classList.remove('d-none');
                var table = document.getElementById('ft-deleted-table');
                if (table) table.classList.add('d-none');
            }
        }
        showToast(doneMessage, null);
    }

    document.addEventListener('click', function (event) {
        var target = event.target;
        if (!(target instanceof Element)) return;
        var btn = target.closest('[data-ft-delete], [data-ft-undo], [data-ft-restore], [data-ft-purge]');
        if (!btn) return;
        event.preventDefault();
        if (btn.hasAttribute('data-ft-delete')) {
            onDelete(btn);
        } else if (btn.hasAttribute('data-ft-undo')) {
            onUndo(btn);
        } else if (btn.hasAttribute('data-ft-restore')) {
            onRestoreOrPurge(btn, 'data-ft-restore', 'Restored.');
        } else {
            onRestoreOrPurge(btn, 'data-ft-purge', 'Permanently deleted.');
        }
    });

    window.FTUndo = {showToast: showToast, postJSON: postJSON};
})();

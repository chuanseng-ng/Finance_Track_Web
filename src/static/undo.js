// Soft delete with Undo, and the "Recently deleted" page actions.
//
// No inline event handlers: buttons carry data attributes and this file binds
// them by event delegation.
//
//   <button data-ft-delete="/expense/3/delete" data-ft-year="2025"
//           data-ft-confirm="Delete this expense?" data-ft-label="Expense">
//     POSTs {year} with the CSRF header, takes the button's <tr> out of the
//     table (leaving an invisible placeholder where it was) and shows a toast
//     whose Undo button POSTs the response's restore_url and puts the same
//     <tr> back in place: no page reload, scroll position and filters kept.
//   <button data-ft-restore="/expense/3/restore">   (Recently deleted page)
//   <button data-ft-purge="/deleted/expense/3/purge" data-ft-confirm="...">
(function () {
    'use strict';

    var t = window.FTLocale.t;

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

    // Rows taken out by a delete, keyed by their toast's Undo button:
    // {row, placeholder}. The placeholder is a comment node, so it is
    // invisible to CSS and selectors but keeps the row's exact position.
    var removedRows = new WeakMap();

    // Show a toast with `message` and, when restoreUrl is given, an Undo button.
    // `removed` ({row, placeholder}) is the row the Undo button puts back.
    // `isError` styles it as an error and announces it assertively.
    function showToast(message, restoreUrl, removed, isError) {
        var toast = document.createElement('div');
        toast.className = 'toast ft-toast align-items-center' + (isError ? ' is-error' : '');
        toast.setAttribute('role', isError ? 'alert' : 'status');
        toast.setAttribute('aria-live', isError ? 'assertive' : 'polite');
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
            undo.textContent = t('Undo');
            undo.setAttribute('data-ft-undo', restoreUrl);
            if (removed) removedRows.set(undo, removed);
            row.appendChild(undo);
        }
        var close = document.createElement('button');
        close.type = 'button';
        close.className = 'btn-close me-2 m-auto' + (restoreUrl ? ' ms-2' : '');
        close.setAttribute('data-bs-dismiss', 'toast');
        close.setAttribute('aria-label', t('Close'));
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

    // An error toast: replaces alert() pop-ups, which block the page.
    function showError(message) {
        return showToast(message, null, null, true);
    }

    // The focused button just left the page: move on to the same kind of
    // button in `row`, or to the page content when the list is empty.
    function focusRow(row) {
        var target = (row && row.querySelector('[data-ft-delete], [data-ft-restore]')) ||
            document.getElementById('main');
        if (target) target.focus({preventScroll: true});
    }

    async function onDelete(btn) {
        var question = btn.getAttribute('data-ft-confirm');
        if (question && !window.confirm(question)) return;
        var year = parseInt(btn.getAttribute('data-ft-year'), 10);
        var result = await postJSON(btn.getAttribute('data-ft-delete'), {year: year});
        if (!result.ok) {
            showError(result.data.error || t('Delete failed.'));
            return;
        }
        // The delete changed other rows too (a salary's neighbour): redraw all.
        if (btn.hasAttribute('data-ft-reload')) {
            window.location.reload();
            return;
        }
        var removed = null;
        var tr = btn.closest('tr');
        if (tr) {
            var placeholder = document.createComment('ft-deleted-row');
            var next = tr.nextElementSibling || tr.previousElementSibling;
            tr.replaceWith(placeholder);
            focusRow(next);
            removed = {row: tr, placeholder: placeholder};
        }
        var label = btn.getAttribute('data-ft-label') || t('Item');
        showToast(t('{item} deleted.', {item: label}), result.data.restore_url, removed);
    }

    function hideToast(toast) {
        if (!toast) return;
        if (window.bootstrap && window.bootstrap.Toast) {
            window.bootstrap.Toast.getOrCreateInstance(toast).hide();
        } else {
            toast.remove();
        }
    }

    async function onUndo(btn) {
        btn.disabled = true;
        var result = await postJSON(btn.getAttribute('data-ft-undo'));
        if (!result.ok) {
            btn.disabled = false;
            showError(result.data.error || t('Undo failed.'));
            return;
        }
        var removed = removedRows.get(btn);
        if (!removed || !removed.placeholder.isConnected) {
            // The row's place in the page is gone (should not happen without a
            // navigation); fall back to re-rendering from the server.
            window.location.reload();
            return;
        }
        removedRows.delete(btn);
        removed.placeholder.replaceWith(removed.row);
        focusRow(removed.row);
        // Brief highlight so the reappearing row is easy to spot
        // (app.css; skipped under prefers-reduced-motion).
        removed.row.classList.remove('ft-row-restored');
        void removed.row.offsetWidth; // restart the animation on repeat undos
        removed.row.classList.add('ft-row-restored');
        removed.row.addEventListener('animationend', function () {
            removed.row.classList.remove('ft-row-restored');
        }, {once: true});
        hideToast(btn.closest('.toast'));
        showToast(t('Restored.'), null);
    }

    async function onRestoreOrPurge(btn, attr, doneMessage) {
        var question = btn.getAttribute('data-ft-confirm');
        if (question && !window.confirm(question)) return;
        btn.disabled = true;
        var result = await postJSON(btn.getAttribute(attr));
        if (!result.ok) {
            btn.disabled = false;
            showError(result.data.error || t('Request failed.'));
            return;
        }
        var tr = btn.closest('tr');
        if (tr) {
            var tbody = tr.parentElement;
            var next = tr.nextElementSibling || tr.previousElementSibling;
            tr.remove();
            focusRow(next);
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
            onRestoreOrPurge(btn, 'data-ft-restore', t('Restored.'));
        } else {
            onRestoreOrPurge(btn, 'data-ft-purge', t('Permanently deleted.'));
        }
    });

    window.FTUndo = {showToast: showToast, showError: showError, postJSON: postJSON};
})();

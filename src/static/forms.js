// Form conveniences shared by every page (loaded by base.html):
//
//   <select data-ft-remember-currency>  preselects the currency used last and
//                                       remembers a new choice.
//   <select data-ft-remember-category>  same for the category. When the form
//                                       also has an Item field (#item), the
//                                       category last used with that item
//                                       name is suggested as it is typed.
//
// Choices live in localStorage on this browser only; nothing is sent to the
// server. Without localStorage the selects keep their defaults.
(function () {
    'use strict';

    // Kept apart per account, for people who share a browser.
    var account = document.documentElement.getAttribute('data-ft-account');
    var suffix = account ? '.' + account : '';
    var CURRENCY_KEY = 'ft.lastCurrency' + suffix;
    var CATEGORY_KEY = 'ft.lastCategory' + suffix;
    var ITEM_CATEGORIES_KEY = 'ft.itemCategories' + suffix;
    var MAX_ITEMS = 300;

    function load(key) {
        try { return window.localStorage.getItem(key); } catch (e) { return null; }
    }

    function save(key, value) {
        try { window.localStorage.setItem(key, value); } catch (e) { /* ignore */ }
    }

    function loadItemCategories() {
        try {
            var map = JSON.parse(load(ITEM_CATEGORIES_KEY) || '{}');
            return map && typeof map === 'object' ? map : {};
        } catch (e) {
            return {};
        }
    }

    function itemKey(text) {
        return (text || '').trim().toLowerCase();
    }

    // Select `value` if the <select> offers it; returns whether it did.
    function choose(select, value) {
        if (!value) return false;
        var match = Array.prototype.find.call(select.options, function (o) {
            return o.value && o.value.toLowerCase() === value.toLowerCase();
        });
        if (match) select.value = match.value;
        return Boolean(match);
    }

    // Apply the remembered choices to the selects under `root`. Called on
    // load and again by dashboard.js after it clears a form.
    function applyRemembered(root) {
        (root || document).querySelectorAll('select[data-ft-remember-currency]').forEach(function (sel) {
            choose(sel, load(CURRENCY_KEY));
        });
        (root || document).querySelectorAll('select[data-ft-remember-category]').forEach(function (sel) {
            choose(sel, load(CATEGORY_KEY));
            sel.removeAttribute('data-ft-user-chosen');
        });
    }

    // Remember the item -> category pairing of a saved expense, so typing the
    // same item next time suggests its category.
    function rememberItemCategory(item, category) {
        var key = itemKey(item);
        if (!key || !category) return;
        var map = loadItemCategories();
        delete map[key]; // re-insert so it counts as the newest
        map[key] = category;
        var keys = Object.keys(map);
        for (var i = 0; i < keys.length - MAX_ITEMS; i++) delete map[keys[i]];
        save(ITEM_CATEGORIES_KEY, JSON.stringify(map));
        save(CATEGORY_KEY, category);
    }

    document.addEventListener('change', function (event) {
        var el = event.target;
        if (!(el instanceof HTMLSelectElement)) return;
        if (el.hasAttribute('data-ft-remember-currency') && el.value) save(CURRENCY_KEY, el.value);
        if (el.hasAttribute('data-ft-remember-category') && el.value) {
            save(CATEGORY_KEY, el.value);
            el.setAttribute('data-ft-user-chosen', '');
        }
    });

    // Suggest a category from the item name, unless the category was picked
    // by hand since the form was last cleared.
    document.addEventListener('input', function (event) {
        var el = event.target;
        if (!(el instanceof HTMLInputElement) || el.id !== 'item' || !el.form) return;
        var sel = el.form.querySelector('select[data-ft-remember-category]');
        if (!sel || sel.hasAttribute('data-ft-user-chosen')) return;
        var suggested = loadItemCategories()[itemKey(el.value)];
        if (suggested) choose(sel, suggested);
    });

    applyRemembered(document);

    // Dialogs opened from script do not hand focus back: return it to the
    // button that opened them.
    var opener = null;
    document.addEventListener('show.bs.modal', function () { opener = document.activeElement; });
    document.addEventListener('hidden.bs.modal', function () {
        if (opener && opener.isConnected) opener.focus({preventScroll: true});
        opener = null;
    });

    // Show `message` above the form's buttons, where it stays until the next
    // submit; an empty message clears it.
    function showFormError(form, message) {
        var el = form.querySelector('.ft-form-error');
        if (!el) {
            el = document.createElement('p');
            el.className = 'ft-form-error text-danger small mb-2';
            el.setAttribute('role', 'alert');
            var submit = form.querySelector('button[type="submit"]');
            var row = submit;
            while (row.parentElement !== form) row = row.parentElement;
            form.insertBefore(el, row);
        }
        el.textContent = message || '';
    }

    window.FTForms = {
        showFormError: showFormError,
        applyRemembered: applyRemembered,
        rememberItemCategory: rememberItemCategory
    };
})();

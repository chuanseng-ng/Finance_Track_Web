// Admin > Categories: confirm before a rename merges two categories.
//
// Each rename form carries data-ft-rename (its current name) and data-ft-uses
// (rows using it). Renaming onto another listed name (case-insensitive) merges
// the two on the server, which cannot be undone, so ask first.
(function () {
    'use strict';

    function key(name) {
        return name.trim().replace(/\s+/g, ' ').toLowerCase();
    }

    var forms = document.querySelectorAll('form[data-ft-rename]');
    var listed = {};
    forms.forEach(function (form) {
        var name = form.getAttribute('data-ft-rename');
        listed[key(name)] = name;
    });

    forms.forEach(function (form) {
        form.addEventListener('submit', function (event) {
            var current = form.getAttribute('data-ft-rename');
            var typed = form.querySelector('input[name="name"]').value;
            var target = listed[key(typed)];
            if (!target || key(target) === key(current)) return;
            var uses = form.getAttribute('data-ft-uses');
            var question = 'Merge "' + current + '" into "' + target + '"?\n\n' +
                'Its ' + uses + ' row(s) will move to "' + target + '" and "' +
                current + '" will leave the list. This cannot be undone.';
            if (!window.confirm(question)) event.preventDefault();
        });
    });
})();

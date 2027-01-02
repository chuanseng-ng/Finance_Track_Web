// Admin edit grid (edit_table.html): DataTables paging plus per-row Save.
// Needs jQuery and DataTables, which edit_table.html loads in <head>.
(function ($) {
    'use strict';

    var t = window.FTLocale.t;

    $.ajaxSetup({ headers: { 'X-CSRFToken': $('meta[name="csrf-token"]').attr('content') } });

    $(function () {
        $('#editableTable').DataTable({
            pageLength: 25,
            lengthMenu: [25, 50, 75, 100],
            language: {
                search: t('Search:'),
                lengthMenu: t('Show _MENU_ rows'),
                info: t('Rows _START_ to _END_ of _TOTAL_'),
                infoEmpty: t('No rows'),
                emptyTable: t('No rows'),
                infoFiltered: t('(filtered from _MAX_)'),
                zeroRecords: t('No matching rows'),
                aria: {
                    sortAscending: t(': sort ascending'),
                    sortDescending: t(': sort descending')
                },
                paginate: {
                    first: t('First'), last: t('Last'),
                    next: t('Next'), previous: t('Previous')
                }
            }
        });

        // Delegated so Save buttons on every DataTables page are bound.
        $('#editableTable').on('click', '.save-btn', function () {
            var rowId = $(this).data('id');
            var row = $(this).closest('tr');
            var fields = {};

            row.find('td[contenteditable="true"]').each(function () {
                fields[$(this).data('column')] = $(this).text().trim();
            });

            // One atomic edit per row, posted to this page's URL so the
            // year query parameter is kept.
            $.ajax({
                url: window.location.pathname + window.location.search,
                type: 'POST',
                contentType: 'application/json',
                data: JSON.stringify({ id: rowId, fields: fields })
            }).done(function (response) {
                if (response.success) {
                    window.FTUndo.showToast(response.moved
                        ? t('Saved. The expense moved to {year}.', {year: response.year})
                        : t('Saved.'));
                    if (response.moved) { row.remove(); }
                } else {
                    window.FTUndo.showError(t('Error: {message}', {message: response.error || t('Update failed.')}));
                }
            }).fail(function (xhr) {
                var error = xhr.responseJSON && xhr.responseJSON.error;
                window.FTUndo.showError(t('Error: {message}', {message: error || xhr.statusText || t('Request failed.')}));
            });
        });
    });
})(window.jQuery);

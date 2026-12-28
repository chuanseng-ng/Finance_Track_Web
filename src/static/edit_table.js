// Admin edit grid (edit_table.html): DataTables paging plus per-row Save.
// Needs jQuery and DataTables, which edit_table.html loads in <head>.
(function ($) {
    'use strict';

    $.ajaxSetup({ headers: { 'X-CSRFToken': $('meta[name="csrf-token"]').attr('content') } });

    $(function () {
        $('#editableTable').DataTable({
            pageLength: 25,
            lengthMenu: [25, 50, 75, 100]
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
                        ? 'Saved. The expense moved to ' + response.year + '.'
                        : 'Saved.');
                    if (response.moved) { row.remove(); }
                } else {
                    window.FTUndo.showError('Error: ' + (response.error || 'Update failed.'));
                }
            }).fail(function (xhr) {
                var error = xhr.responseJSON && xhr.responseJSON.error;
                window.FTUndo.showError('Error: ' + (error || xhr.statusText || 'Request failed.'));
            });
        });
    });
})(window.jQuery);

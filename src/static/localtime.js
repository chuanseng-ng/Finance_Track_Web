// Rewrite <time datetime="...Z" data-ft-localtime> elements (UTC timestamps
// rendered server-side, e.g. on the Recently deleted page) in the viewer's
// local time zone. The server-rendered "YYYY-MM-DD HH:MM:SS UTC" text stays as
// the no-JS fallback and as the element's title.
(function () {
    'use strict';

    function pad(n) {
        return (n < 10 ? '0' : '') + n;
    }

    // "2026-12-18 17:05:09 GMT+8": sortable like the stored stamp, plus the
    // viewer's UTC offset so the zone is unambiguous.
    function format(d) {
        var offset = -d.getTimezoneOffset();
        var sign = offset < 0 ? '-' : '+';
        var abs = Math.abs(offset);
        var zone = 'GMT' + sign + Math.floor(abs / 60) + (abs % 60 ? ':' + pad(abs % 60) : '');
        return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate())
            + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds())
            + ' ' + zone;
    }

    document.querySelectorAll('time[data-ft-localtime]').forEach(function (el) {
        var d = new Date(el.getAttribute('datetime'));
        if (isNaN(d.getTime())) return;
        el.textContent = format(d);
        el.classList.add('ft-localized');
    });
})();

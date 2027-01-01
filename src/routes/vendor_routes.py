"""Serve third-party JS bundled with installed Python packages.

plotly.js ships inside the ``plotly`` Python package. Serving that copy keeps
the browser library in lock-step with the Python figure generator and lets the
app work offline (LAN/NAS deployments with no CDN access) without committing
the multi-megabyte bundle to the repository.
"""

from __future__ import annotations

import gzip
import hashlib
from functools import lru_cache

import plotly
from flask import Blueprint, Response, request, url_for
from flask.typing import ResponseReturnValue
from plotly.offline import get_plotlyjs

vendor_bp = Blueprint("vendor", __name__)

PLOTLY_VERSION: str = plotly.__version__
_ONE_YEAR_SECONDS = 31_536_000


@lru_cache(maxsize=2)
def _plotly_js(gzipped: bool) -> tuple[bytes, str]:
    """Return the plotly.min.js bytes and their ETag, read once per process."""
    body = get_plotlyjs().encode("utf-8")
    if gzipped:
        body = gzip.compress(body, mtime=0)
    return body, hashlib.sha256(body).hexdigest()[:32]


@vendor_bp.route("/vendor/plotly.min.js")
def plotly_js() -> ResponseReturnValue:
    """Serve the plotly.js bundle from the installed plotly package."""
    gzipped = request.accept_encodings["gzip"] > 0
    body, etag = _plotly_js(gzipped)
    response = Response(body, mimetype="application/javascript")
    response.vary.add("Accept-Encoding")
    if gzipped:
        response.content_encoding = "gzip"
    response.set_etag(etag)
    response.cache_control.public = True
    response.cache_control.max_age = _ONE_YEAR_SECONDS
    # URL carries ?v=<plotly version>, so the content never changes under it.
    response.cache_control.immutable = True
    return response.make_conditional(request)


@vendor_bp.app_context_processor
def inject_plotly_js_url() -> dict[str, str]:
    """Expose the versioned plotly.js URL to every template."""
    return {"plotly_js_url": url_for("vendor.plotly_js", v=PLOTLY_VERSION)}

"""The design tokens in app.css meet WCAG AA contrast in both themes."""

import re
from pathlib import Path

import pytest

_CSS = Path(__file__).parents[2] / "src" / "static" / "css" / "app.css"


def _tokens(theme):
    css = _CSS.read_text(encoding="utf-8")
    block = re.search(
        r'\[data-bs-theme="%s"\] \{\s*(--ft-bg.*?)\n\}' % theme, css, re.S
    )
    assert block
    return dict(re.findall(r"--ft-([\w-]+): (#[0-9a-f]{6});", block.group(1)))


def _luminance(colour):
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts
    )
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    low, high = sorted((_luminance(a), _luminance(b)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_contrast(theme):
    t = _tokens(theme)
    text = ("text", "muted", "accent", "positive", "danger", "warning")
    for name in text:
        for surface in ("bg", "surface", "surface-2", "accent-soft"):
            assert _contrast(t[name], t[surface]) >= 4.5, (name, surface)
    assert _contrast(t["accent-contrast"], t["accent"]) >= 4.5
    for surface in ("bg", "surface"):
        assert _contrast(t["border-input"], t[surface]) >= 3, surface


def test_font_is_local_and_licensed(client):
    page = client.get("/login")
    assert "fonts.g" not in page.text
    assert "fonts.g" not in page.headers["Content-Security-Policy"]
    css = _CSS.read_text(encoding="utf-8")
    for url in re.findall(r'url\("\.\./(fonts/[^"]+)"\)', css):
        assert client.get(f"/static/{url}").data[:4] == b"wOF2"
    assert client.get("/static/fonts/OFL.txt").status_code == 200

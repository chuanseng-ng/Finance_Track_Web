"""The app icon: favicon/touch-icon links, the web manifest, and the files."""

import json
import re

import pytest

ICON_PATHS = [
    "/static/icons/icon.svg",
    "/static/icons/icon-32.png",
    "/static/icons/apple-touch-icon.png",
    "/static/site.webmanifest",
]


def _assert_icon_links(page):
    for path in ICON_PATHS:
        assert f'href="{path}"' in page


def test_login_page_links_the_icons_and_manifest(client):
    """The login page (no session yet) carries the favicon, touch icon and manifest."""
    _assert_icon_links(client.get("/login").get_data(as_text=True))


def test_app_pages_link_the_icons_and_use_the_navbar_mark(logged_in_client):
    """App pages link the icons too, and the navbar brand shows the icon."""
    page = logged_in_client.get("/").get_data(as_text=True)
    _assert_icon_links(page)
    assert 'class="brand-icon" src="/static/icons/icon.svg"' in page


@pytest.mark.parametrize("path", ICON_PATHS)
def test_icon_files_are_served_without_login(client, path):
    """Browsers fetch icons before (and without) a session: no login redirect."""
    resp = client.get(path)
    assert resp.status_code == 200
    assert resp.data


def test_manifest_icons_exist_and_match_their_sizes(client):
    """Each manifest icon is served, and each PNG is the size it claims."""
    manifest = json.loads(client.get("/static/site.webmanifest").data)
    assert manifest["start_url"] == "/"
    for icon in manifest["icons"]:
        data = client.get(f"/static/{icon['src']}").data
        assert data, icon["src"]
        if icon["type"] == "image/png":
            # PNG IHDR: width and height are big-endian u32 at bytes 16-24.
            width = int.from_bytes(data[16:20], "big")
            height = int.from_bytes(data[20:24], "big")
            assert f"{width}x{height}" == icon["sizes"]


def test_svg_icon_is_self_contained(client):
    """The SVG has no scripts or external references (it is shown in the README too)."""
    svg = client.get("/static/icons/icon.svg").get_data(as_text=True)
    assert svg.startswith("<svg")
    assert "<script" not in svg
    assert not re.search(r'(?:href|src)="(?!#)', svg)

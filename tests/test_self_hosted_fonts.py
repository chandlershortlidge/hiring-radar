"""The site's fonts come from the site itself, never from Google (HIR-641).

Loading Google Fonts sends every visitor's IP address to Google before they have agreed to
anything; German courts have treated that as a privacy breach.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
GOOGLE_FONT_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com")


def _page_sources():
    yield WEB / "index.html"
    for path in sorted((WEB / "src").rglob("*")):
        if path.suffix in {".js", ".jsx", ".css", ".html"}:
            yield path


@pytest.mark.parametrize("path", list(_page_sources()), ids=lambda p: str(p.relative_to(WEB)))
def test_no_page_source_names_a_google_font_host(path):
    text = path.read_text()
    for host in GOOGLE_FONT_HOSTS:
        assert host not in text, f"{path.relative_to(ROOT)} loads fonts from {host}"


def test_the_page_bundles_every_font_weight_it_used_from_google():
    entry = (WEB / "src" / "main.jsx").read_text()
    for family, weights in (
        ("ibm-plex-sans", (400, 500, 600, 700)),
        ("ibm-plex-mono", (400, 500, 600)),
    ):
        for weight in weights:
            assert f'import "@fontsource/{family}/{weight}.css";' in entry, (family, weight)

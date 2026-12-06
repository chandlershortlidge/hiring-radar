"""The robot visitor measures the home search box only after its fonts have arrived (HIR-645).

The robot visitor (web/e2e/site-watch.spec.js) checks that the home search box keeps the
same size whatever job family is picked: it measures the box once, then again after each
pick, and fails on any difference. Since HIR-641 the two typefaces ship with the site
instead of coming from Google, and on the live site they could still be arriving when the
first measurement was taken. The box was drawn in the stand-in font, about 90 pixels wider;
by the second measurement the real font had arrived, the sizes differed, the run failed and
the deploy was rolled back although the box never changed shape.

This test reads the spec and fails if that check takes its first measurement without first
waiting for the fonts. Does NOT run a browser; it only reads the test's source text.
"""

import re
from pathlib import Path

SPEC = Path(__file__).resolve().parent.parent / "web" / "e2e" / "site-watch.spec.js"
TITLE = "the home search box keeps one shape whatever family is picked"


def _body() -> str:
    src = SPEC.read_text()
    start = src.index(f'test("{TITLE}"')
    end = src.index("\n  });", start)
    return src[start:end]


def test_shape_check_waits_for_fonts_before_first_measurement():
    body = _body()
    first = body.index("const first = await shape()")
    before = body[:first]
    assert "document.fonts.load(" in before, (
        "the fonts the box uses must be asked for before the first measurement"
    )
    assert "document.fonts.ready" in before, (
        "the first measurement must wait for every font download to finish"
    )


def test_fonts_asked_for_are_the_ones_the_box_uses():
    before = _body().split("const first = await shape()")[0]
    # The fonts come from the box's own computed styles, so a later change of weight or size
    # in the stylesheet is still waited for.
    assert re.search(r'querySelectorAll\("\.qbar\.landing \.qb, \.qbar\.landing \.qb \*"\)', before)
    assert "getComputedStyle" in before

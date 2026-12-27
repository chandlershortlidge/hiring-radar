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


ROW_TITLE = "the home search box is one row at 1024px"


def _body(title: str = TITLE) -> str:
    src = SPEC.read_text()
    start = src.index(f'test("{title}"')
    end = src.index("\n  });", start)
    return src[start:end]


def _helper() -> str:
    src = SPEC.read_text()
    start = src.index("async function waitForBoxFonts(page)")
    end = src.index("\n}", start)
    return src[start:end]


def test_shape_check_waits_for_fonts_before_first_measurement():
    body = _body(TITLE)
    first = body.index("const first = await shape()")
    before = body[:first]
    assert "await waitForBoxFonts(page)" in before, (
        "the shape check must wait for fonts before its first measurement"
    )
    row_body = _body(ROW_TITLE)
    row_measure = row_body.index("getBoundingClientRect()")
    assert "await waitForBoxFonts(page)" in row_body[:row_measure], (
        "the 1024px row check must wait for fonts before measuring"
    )
    helper = _helper()
    assert "document.fonts.load(" in helper, (
        "the fonts the box uses must be asked for before the first measurement"
    )
    assert "document.fonts.ready" in helper, (
        "the first measurement must wait for every font download to finish"
    )


def test_fonts_asked_for_are_the_ones_the_box_uses():
    helper = _helper()
    # The fonts come from the box's and hero headline's own computed styles, so a later change
    # of weight or size in the stylesheet is still waited for.
    assert re.search(r'querySelectorAll\("\.qbar\.landing \.qb, \.qbar\.landing \.qb \*"\)', helper)
    assert re.search(r'querySelectorAll\("\.hero h1"\)', helper)
    assert "getComputedStyle" in helper

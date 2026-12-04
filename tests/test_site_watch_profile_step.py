"""The robot visitor's profile step waits for the market's counts before picking a skill (HIR-616).

The profile drawer draws its skill chips at once, in the skill list's own order, and only
reorders them by how often the market asks for each skill when those counts arrive. The
visitor's profile step clicks the first chip and then expects match pills on the job list.
Clicking before the counts arrived picked a rare skill no job on the first page asks for;
since HIR-604 a row covering none of its required skills shows no pill, so the step failed
after a deploy on a site that was working, and the deploy was rolled back.

The visitor only runs against the live site, after a deploy, so nothing at pull-request
time runs that step. This reads the spec's text and fails if the wait is gone. The drawer's
side of it (no count before the answer, the most-asked-for skill first after) is
web/src/ProfileDrawer.test.jsx.
"""

import re
from pathlib import Path

SPEC = Path(__file__).resolve().parent.parent / "web" / "e2e" / "site-watch.spec.js"
STEP = "the profile drawer opens, a skill can be added, fit numbers show"


def _step() -> str:
    src = SPEC.read_text()
    start = src.index(STEP)
    end = src.index("\n});", start)
    return src[start:end]


def test_the_profile_step_waits_for_a_count_on_the_first_chip_before_clicking_it():
    body = _step()
    wait = re.search(r'await expect\(skill\.locator\("small"\)\)\.toBeVisible\(\)', body)
    click = body.find("await skill.click()")
    assert wait, "the profile step no longer waits for the first chip's count before clicking it"
    assert click != -1, "the profile step no longer clicks the first chip; update this test"
    assert wait.start() < click, "the profile step clicks the first chip before its count shows"

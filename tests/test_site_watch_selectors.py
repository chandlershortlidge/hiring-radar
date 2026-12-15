"""Every part of the page the robot visitor looks for still exists (HIR-637).

The robot visitor (web/e2e/site-watch.spec.js) runs only against the live site, after a
deploy. When a redesign removes or renames a part of the page it looks for, it fails there,
and the deploy is rolled back although the site works. HIR-627 did exactly that on 4 Dec:
it replaced the band above the job list (`.strip`), removed the Connect banner over the
list (`.mcp`, `.mcp-go`) and renamed the "Market" tab to "Skill demand"; three deploys in a
row were rolled back.

So this test reads the spec the way tests/test_site_watch_names.py does (HIR-430) and fails
before the merge instead:

- every CSS class named in a `page.locator("...")` selector must be a class the dashboard
  sets (a token inside some `className` in web/src) or styles (web/src/styles.css);
- every exact name of a link or tab the visitor clicks must appear in web/src as text;
- a selector that pins classes to one tag (`pre.posting`) must match every element the
  dashboard draws with those classes. HIR-632 drew a job description with headings or bullets
  as a `<div class="posting marked">` and left the plain one a `<pre class="posting">`; the
  visitor still looked for `pre.posting`, so it failed whenever the job it opened had a
  marked-up description, and on 8 Dec every release rolled back on it (HIR-715).

Does NOT parse JavaScript. It scans string literals with regular expressions and a
balanced-brace reader, and fails loudly if it stops finding either side. A class built only
at runtime from a variable would be missed, so one is listed in DYNAMIC if it ever matters.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "web" / "e2e" / "site-watch.spec.js"
WEB = ROOT / "web" / "src"

# Classes set by code this scan can't see (none today). Name the reason beside each.
DYNAMIC: set[str] = set()


def _balanced(src: str, start: int) -> str:
    """The text inside the brackets opening at `start`, nesting included."""
    opener = src[start]
    closer = {"{": "}", "(": ")"}[opener]
    depth = 0
    for i in range(start, len(src)):
        if src[i] == opener:
            depth += 1
        elif src[i] == closer:
            depth -= 1
            if depth == 0:
                return src[start + 1 : i]
    raise AssertionError(f"unclosed {opener} at {start}")


def selector_classes(spec: str) -> set[str]:
    """The class names in every `locator("...")` selector of the spec."""
    out = set()
    for m in re.finditer(r"locator\(\s*([\"'])(.*?)\1", spec):
        sel = re.sub(r"\[[^\]]*\]", "", m.group(2))  # attribute tests hold no classes
        out.update(re.findall(r"\.(-?[A-Za-z_][\w-]*)", sel))
    return out


def dashboard_classes(files: dict[str, str]) -> set[str]:
    """Every class token the dashboard sets in a className, or styles in a .css file."""
    out = set()
    for name, src in files.items():
        if name.endswith(".css"):
            out.update(
                re.findall(r"\.(-?[A-Za-z_][\w-]*)", re.sub(r"/\*.*?\*/", "", src, flags=re.S))
            )
            continue
        for m in re.finditer(r"className=", src):
            i = m.end()
            value = (
                src[i + 1 : src.index(src[i], i + 1)]
                if src[i] in "\"'"
                else _balanced(src, i)
                if src[i] == "{"
                else ""
            )
            out.update(re.findall(r"[A-Za-z_][\w-]*", value))
    return out


def selector_tag_pins(spec: str) -> set[tuple[str, frozenset[str]]]:
    """(tag, classes) for every `tag.a.b` step of a `locator("...")` selector."""
    out = set()
    for m in re.finditer(r"locator\(\s*([\"'])(.*?)\1", spec):
        sel = re.sub(r"\[[^\]]*\]", "", m.group(2))
        for tag, classes in re.findall(
            r"(?<![\w.-])([a-z][a-z0-9]*)((?:\.-?[A-Za-z_][\w-]*)+)", sel
        ):
            out.add((tag, frozenset(re.findall(r"\.(-?[A-Za-z_][\w-]*)", classes))))
    return out


def dashboard_tags(files: dict[str, str], classes: set[str]) -> set[str]:
    """The elements the dashboard may give all of `classes`, read from each className's tag."""
    out = set()
    for name, src in files.items():
        if name.endswith(".css"):
            continue
        for m in re.finditer(r"className=", src):
            i = m.end()
            value = (
                src[i + 1 : src.index(src[i], i + 1)]
                if src[i] in "\"'"
                else _balanced(src, i)
                if src[i] == "{"
                else ""
            )
            if not set(classes) <= set(re.findall(r"[A-Za-z_][\w-]*", value)):
                continue
            tag = re.findall(r"<([A-Za-z][\w.]*)", src[: m.start()])
            assert tag, f"{name}: a className with no element before it"
            out.add(tag[-1])
    return out


def clicked_names(spec: str) -> set[str]:
    """Exact names of the links and tabs the visitor finds by role."""
    out = set()
    for m in re.finditer(r'getByRole\(\s*"(link|tab)"\s*,\s*\{([^}]*)\}', spec):
        name = re.search(r'name:\s*"([^"]*)"', m.group(2))
        if name and "exact: true" in m.group(2):
            out.add(name.group(1))
    return out


def _files() -> dict[str, str]:
    found = {
        str(p.relative_to(WEB)): p.read_text()
        for p in sorted(WEB.rglob("*"))
        if p.suffix in {".jsx", ".js", ".css"} and ".test." not in p.name
    }
    assert found, f"nothing read under {WEB}"
    return found


def _spec() -> str:
    assert SPEC.exists(), f"{SPEC} is gone; this test is pointing at the wrong file"
    return SPEC.read_text()


def test_every_class_the_robot_visitor_looks_for_exists_on_the_dashboard():
    missing = sorted(selector_classes(_spec()) - dashboard_classes(_files()) - DYNAMIC)
    assert missing == [], (
        f"the robot visitor looks for {missing}, which no part of the dashboard has any more: "
        "it would fail on the live site after the deploy and roll it back"
    )


def without_comments(src: str) -> str:
    """Code with its /* */ and // comments gone: a name a comment mentions is no control.
    A `//` after a colon or a quote is a URL, not a comment, and stays."""
    return re.sub(r"(?<![:\"'\w])//[^\n]*", "", re.sub(r"/\*.*?\*/", "", src, flags=re.S))


def test_every_link_the_robot_visitor_clicks_by_name_is_on_the_dashboard():
    text = "\n".join(without_comments(s) for s in _files().values())
    missing = sorted(
        n for n in clicked_names(_spec()) if f'"{n}"' not in text and f">{n}<" not in text
    )
    assert missing == [], (
        f"the robot visitor clicks a link named {missing}, which the dashboard no longer has"
    )


def test_the_readers_still_find_both_sides():
    """A silent zero on either side would make the checks above pass on nothing."""
    classes = selector_classes(_spec())
    assert {"hero", "jobs", "row", "tabs", "chart"} <= classes, classes
    assert {"hero", "jobs", "row", "tabs", "chart"} <= dashboard_classes(_files())
    assert clicked_names(_spec()), "no link found by its exact name in the spec"


def test_a_removed_class_is_caught():
    spec = 'await expect(page.locator(".strip .chip-filter")).toBeVisible();'
    dash = {"App.jsx": '<span className="chip-filter">x</span>'}
    assert selector_classes(spec) - dashboard_classes(dash) == {"strip"}


def test_a_name_only_a_comment_mentions_does_not_count():
    # HIR-627 renamed the "Market" tab; the word was left only in the comment explaining it.
    src = '// The second tab ("Market" told a job seeker nothing).\nconst T = "Skill demand"; const u = "https://x.dev//a";'
    kept = without_comments(src)
    assert '"Market"' not in kept and '"Skill demand"' in kept and "https://x.dev//a" in kept


def test_attribute_tests_and_template_classes_are_read_right():
    assert selector_classes("""page.locator('[role="alert"].panel', { hasText: "x" })""") == {
        "panel"
    }
    dash = {"A.jsx": '<main className={`main${onMarket ? " market" : ""}`} />'}
    assert {"main", "market"} <= dashboard_classes(dash)
    assert dashboard_classes({"s.css": "/* .gone */ .kept:hover { color: red; }"}) == {"kept"}


def test_a_class_the_robot_visitor_pins_to_a_tag_is_only_drawn_on_that_tag():
    files = _files()
    wrong = sorted(
        (tag + "".join(f".{c}" for c in sorted(classes)), sorted(drawn))
        for tag, classes in selector_tag_pins(_spec())
        if (drawn := dashboard_tags(files, classes)) - {tag}
    )
    assert wrong == [], (
        f"the robot visitor looks for {wrong}, but the dashboard also draws those classes on "
        "the other elements listed: when the page shows one of those it fails on the live "
        "site after the deploy and rolls it back. Name the classes without the tag."
    )


def test_the_job_description_is_found_in_both_of_its_forms():
    """HIR-715: plain is a <pre class="posting">, marked-up a <div class="posting marked">."""
    files = _files()
    drawn = dashboard_tags(files, {"posting"})
    assert {"pre", "div"} <= drawn, drawn
    spec = _spec()
    assert "posting" in selector_classes(spec), "the visitor no longer checks the description"
    assert not any("posting" in classes for _, classes in selector_tag_pins(spec))


def test_a_class_pinned_to_one_tag_of_two_is_caught():
    spec = 'await expect(page.locator("pre.posting")).not.toBeEmpty();'
    dash = {
        "A.jsx": '<pre className="posting">{t}</pre>',
        "B.jsx": '<div className="posting marked">{t}</div>',
    }
    assert selector_tag_pins(spec) == {("pre", frozenset({"posting"}))}
    assert dashboard_tags(dash, {"posting"}) == {"pre", "div"}
    assert selector_tag_pins('page.locator(".posting")') == set()
    # A tag with two classes is judged on the elements that carry both.
    assert selector_tag_pins('page.locator(".pane-head a.pill.connect")') == {
        ("a", frozenset({"pill", "connect"}))
    }
    dash = {"A.jsx": '<a className="pill connect" />', "B.jsx": '<span className="pill" />'}
    assert dashboard_tags(dash, {"pill", "connect"}) == {"a"}

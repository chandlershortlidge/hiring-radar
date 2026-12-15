"""Rules the title screens and the stored timestamps must keep for every input (HIR-494).

Job family is a title rule, and its bugs were titles filed in the wrong family: scientist
titles fell through to ai-engineer (HIR-452), and a gender tag or a seniority word must
never move a title from one family to another. The sales screen drops titles that sell
rather than build (HIR-246). And every stored timestamp has one shape, because they are
compared as text (HIR-209): a value in another shape sorts wrong without an error.
Markup around a posting's words never changes where it is placed, once cleaned (HIR-830).
"""

import html
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import example, given, strategies as st

from app import geo, ingest, scope
from app.html_text import clean_posting_text

ROLE_WORDS = (
    "AI",
    "ML",
    "Machine Learning",
    "Data Scientist",
    "Research",
    "Scientist",
    "Platform",
    "MLOps",
    "LLM",
    "Engineer",
    "Developer",
    "Applied",
    "Forward Deployed",
    "Software",
    "Backend",
    "GenAI",
    "Agent",
    "MLE",
    "Infra",
    "NLP",
    "Architect",
)
title_words = st.lists(st.sampled_from(ROLE_WORDS), min_size=1, max_size=5).map(" ".join)
titles = st.one_of(title_words, st.text(max_size=40))

SENIORITY = ("Senior ", "Lead ", "Senior Lead ", "SENIOR ", "lead ")
GENDER = (" (m/f/d)", " (m/w/d)", " (f/m/x)", " (all genders)", " (M/F/D)")


@given(titles)
@example("Senior Machine Learning Scientist")  # HIR-452: a scientist title, not ai-engineer
def test_every_title_gets_exactly_one_family_the_database_accepts(title):
    assert ingest.family_of(title) in scope.TRACKS


@given(titles, st.sampled_from(("",) + SENIORITY), st.sampled_from(("",) + GENDER))
@example("Applied Scientist", "Lead ", " (m/f/d)")
def test_a_seniority_word_or_gender_tag_never_changes_the_family(title, prefix, suffix):
    assert ingest.family_of(prefix + title + suffix) == ingest.family_of(title)


@given(title_words, title_words, st.sampled_from(("Engineer", "Engineering", "engineer")))
@example("Staff", "", "Engineer")  # HIR-823: was ai-engineer
def test_an_ai_deployment_engineer_is_forward_deployed_unless_on_the_edge(before, after, role):
    title = f"{before} AI Deployment {role} {after}"
    assert ingest.family_of(title) == "forward-deployed-engineer"
    # "edge" anywhere switches the deployment rule off: the title is filed by its other words
    plain = f"{before} Edge AI Rollout {role} {after}"
    assert ingest.family_of(f"{before} Edge AI Deployment {role} {after}") == ingest.family_of(
        plain
    )


@given(
    st.sampled_from(ingest.SALES_TITLE_PHRASES),
    st.sampled_from((str.lower, str.upper, str.title)),
    titles,
    titles,
)
@example("sales engineer", str.title, "AI", "(m/f/d)")
def test_a_title_naming_a_sales_role_is_never_in_scope(phrase, recase, before, after):
    assert not ingest.in_scope_title(f"{before} {recase(phrase)} {after}")


moments = st.datetimes(
    min_value=datetime(2000, 1, 1),
    max_value=datetime(2099, 12, 31),
    timezones=st.just(timezone.utc),
).map(lambda d: d.replace(microsecond=0))


@given(moments, moments)
def test_accepted_timestamps_sort_as_text_in_time_order(a, b):
    sa, sb = a.strftime(ingest.TIMESTAMP_FORMAT), b.strftime(ingest.TIMESTAMP_FORMAT)
    assert ingest.check_timestamp(sa) == sa and ingest.check_timestamp(sb) == sb
    assert (sa < sb) == (a < b) and (sa == sb) == (a == b)


def other_shapes(d: datetime) -> list[str]:
    return [
        d.isoformat(),
        d.isoformat().replace("+00:00", "Z") + "x",
        d.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        d.strftime("%Y-%m-%d"),
        d.strftime("%Y-%m-%d %H:%M:%SZ"),
        d.strftime("%Y-%m-%dT%H:%M:%S"),
        (d + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S+01:00"),
        d.strftime(ingest.TIMESTAMP_FORMAT) + "\n",
        " " + d.strftime(ingest.TIMESTAMP_FORMAT),
    ]


@given(moments, st.data())
def test_every_other_shape_of_a_timestamp_is_refused(d, data):
    shape = data.draw(st.sampled_from(other_shapes(d)))
    try:
        ingest.check_timestamp(shape)
    except ValueError:
        return
    raise AssertionError(f"accepted {shape!r}")


# Where the digits 0-9 start in three other scripts: Arabic-Indic, Persian, full-width.
# Python's regex digit class and int() both accept them.
OTHER_DIGITS = (0x0660, 0x06F0, 0xFF10)


@st.composite
def timestamp_shaped(draw) -> str:
    """A real moment in the stored layout, with some of its digits written in another
    script: the input a digit class in a regex lets through."""
    out = []
    for ch in draw(moments).strftime(ingest.TIMESTAMP_FORMAT):
        if ch.isdigit() and draw(st.booleans()):
            ch = chr(draw(st.sampled_from(OTHER_DIGITS)) + int(ch))
        out.append(ch)
    return "".join(out)


@pytest.mark.xfail(
    strict=True,
    reason="HIR-512: a timestamp written with Arabic-Indic or "
    "full-width digits is accepted, and sorts after every real one",
)
@given(timestamp_shaped())
@example("20٢6-11-07T15:42:00Z")
def test_whatever_is_accepted_is_in_the_one_shape(s):
    """Anything check_timestamp lets through writes back to itself through the one format,
    so it sorts with every other stored timestamp."""
    try:
        ingest.check_timestamp(s)
    except ValueError:
        return
    assert datetime.strptime(s, ingest.TIMESTAMP_FORMAT).strftime(ingest.TIMESTAMP_FORMAT) == s


PLACE_LINES = (
    "a relocation opportunity to Germany",
    "a flexible hybrid work model",
    "Join us remotely in the UK",
    "Work remotely from anywhere in Europe",
    "Our office is in Berlin",
    "We build agents",
)


@given(
    st.lists(st.sampled_from(PLACE_LINES), min_size=1, max_size=4),
    st.sampled_from(("strong", "span", "em", "a")),
    st.integers(0, 6),
    st.booleans(),
)
@example(list(PLACE_LINES[:2]), "strong", 0, False)  # HIR-830, job 1680: "to <strong>Germany"
def test_markup_around_the_words_never_changes_the_place(lines, tag, nth, escaped):
    """`nth` picks the word of each line, counted from its end, that sits inside the tag."""
    paras = []
    for line in lines:
        words = line.split()
        i = len(words) - 1 - nth % len(words)
        words[i] = f"<{tag}>{words[i]}</{tag}>"
        paras.append(f"<p>{' '.join(words)}</p>")
    markup = "".join(paras)
    text = clean_posting_text(html.escape(markup) if escaped else markup)
    plain = "\n\n".join(lines)
    assert geo.places_of("Remote", "AI Engineer", text) == geo.places_of(
        "Remote", "AI Engineer", plain
    )

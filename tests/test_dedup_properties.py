"""Rules duplicate detection must keep for every input, not just the ones we thought of.

Each test states one rule and Hypothesis generates the postings (HIR-333). The postings
are a mix of two kinds on purpose: free text, which finds the odd characters, and words
drawn from a small vocabulary, which is the only way two generated postings ever overlap
enough to reach the similarity and containment paths.

What "blank" means here: a posting with no title words and no text words, as dedup itself
sees words (letters a-z and digits). A posting with a title and no text is NOT blank to
dedup: an exact title match at the same company is a duplicate with no text at all, by
design (HIR-108), and `test_no_text_matches_only_on_the_exact_title` pins exactly that.
"""

from hypothesis import assume, example, given, strategies as st

from app import dedup

VOCAB = (
    "ai engineer senior python rag llm berlin team build agents data pipeline cloud "
    "aws docker kubernetes remote hybrid years experience we you our gmbh m w d und"
).split()
SPACES = (" ", "  ", "\n", "\t", "\r\n", " \n ")

free_text = st.text(max_size=60)
vocab_text = st.lists(st.sampled_from(VOCAB), max_size=90).map(" ".join)
text = st.one_of(free_text, vocab_text)
titles = st.one_of(st.text(max_size=30), st.lists(st.sampled_from(VOCAB), max_size=5).map(" ".join))
blank = st.text(alphabet=" \t\n-–·!?()/äöü", max_size=12)
posting = st.tuples(titles, text)


def is_blank(s: str) -> bool:
    return not dedup._words(s)


@st.composite
def respaced(draw, s: str) -> str:
    """`s` with every run of whitespace swapped for another, and padding at both ends."""
    gap = st.sampled_from(SPACES)
    parts = s.split()
    out = draw(st.sampled_from(("",) + SPACES))
    for i, part in enumerate(parts):
        out += part + (draw(gap) if i < len(parts) - 1 else "")
    return out + draw(st.sampled_from(("",) + SPACES))


RECASE = (str.upper, str.lower, str.swapcase, str.title, str.capitalize)


@given(posting, posting)
def test_the_answer_does_not_depend_on_order(a, b):
    (ta, xa), (tb, xb) = a, b
    assert dedup.similarity(xa, xb) == dedup.similarity(xb, xa)
    assert dedup.containment(xa, xb) == dedup.containment(xb, xa)
    assert dedup.is_same_posting(ta, xa, tb, xb) == dedup.is_same_posting(tb, xb, ta, xa)


@given(posting, st.sampled_from(("Acme GmbH", "logen.ai", "Über AG")))
def test_a_posting_is_a_duplicate_of_itself(p, company):
    title, body = p
    assume(not (is_blank(title) and is_blank(body)))
    assert dedup.is_same_posting(title, body, title, body)
    match = dedup.find_match(company, title, body, [dedup.Candidate(7, company, title, body)])
    assert match is not None and match.job_id == 7


@given(st.data(), posting)
def test_extra_whitespace_does_not_stop_a_posting_matching_itself(data, p):
    title, body = p
    assume(not (is_blank(title) and is_blank(body)))
    title2, body2 = data.draw(respaced(title)), data.draw(respaced(body))
    assert dedup.title_key(title2) == dedup.title_key(title)
    assert dedup.is_same_posting(title, body, title2, body2)


@given(posting, st.sampled_from(RECASE), st.sampled_from(RECASE))
@example(("", "0ß"), str.upper, str.upper)  # what the first sweep found: ß is SS in capitals
def test_letter_case_does_not_stop_a_posting_matching_itself(p, recase_title, recase_body):
    title, body = p
    assume(not (is_blank(title) and is_blank(body)))
    assert dedup.is_same_posting(title, body, recase_title(title), recase_body(body))


@given(
    posting,
    text,
    st.sampled_from(("mf", "fm", "mw", "wm")),
    st.sampled_from("dx"),
    st.sampled_from(RECASE),
)
def test_a_gender_tag_reads_the_same_with_and_without_slashes(p, other_body, pair, last, recase):
    """HIR-829: "(fmd)" is "(f/m/d)", for every title, letter order and capitalization."""
    title, body = p
    assume(not is_blank(title))
    letters = pair + last
    bare = f"{title} {recase(f'({letters})')}"
    slashed = f"{title} ({'/'.join(letters)})"
    assert dedup.title_key(bare) == dedup.title_key(slashed) == dedup.title_key(title)
    assert dedup.is_same_posting(bare, body, slashed, other_body)


@given(text, text)
def test_similarity_is_between_0_and_1(a, b):
    assert 0.0 <= dedup.similarity(a, b) <= 1.0
    assert 0.0 <= dedup.containment(a, b) <= 1.0
    match = dedup.find_match(
        "Acme", "AI Engineer", a, [dedup.Candidate(1, "Acme", "AI Engineer", b)]
    )
    assert match is not None and 0.0 <= match.similarity <= 1.0


@given(blank, blank, posting)
def test_a_blank_posting_is_never_a_duplicate(blank_title, blank_body, other):
    title, body = other
    assert not dedup.is_same_posting(blank_title, blank_body, title, body)
    assert not dedup.is_same_posting(title, body, blank_title, blank_body)
    assert not dedup.is_same_posting(blank_title, blank_body, blank_title, blank_body)
    assert (
        dedup.find_match("Acme", blank_title, blank_body, [dedup.Candidate(1, "Acme", title, body)])
        is None
    )
    assert (
        dedup.find_match("Acme", title, body, [dedup.Candidate(1, "Acme", blank_title, blank_body)])
        is None
    )


@given(titles, blank, posting)
def test_no_text_matches_only_on_the_exact_title(title, blank_body, other):
    """A posting with a title and no text is a duplicate of another only when the two titles
    normalize to the same thing: the one path that needs no text (HIR-108)."""
    other_title, other_body = other
    same_title = bool(dedup.title_key(title)) and dedup.title_key(title) == dedup.title_key(
        other_title
    )
    assert dedup.is_same_posting(title, blank_body, other_title, other_body) == same_title


@given(blank, posting, posting)
def test_a_posting_with_no_company_never_matches(blank_company, new, stored):
    cands = [dedup.Candidate(1, blank_company, *stored), dedup.Candidate(2, "Acme", *stored)]
    assert dedup.find_match(blank_company, *new, cands) is None


# --- The same company, however its name is written (HIR-494) ---------------------------
#
# Postings were stored twice because one company's name arrived spelled two ways: "Zeta
# Global" and "zetaglobal", "Control Risks" and "Control Risks Group Holdings Ltd" (HIR-250,
# open). Companies must match before any text is compared, so a name that reads as two
# companies hides every duplicate behind it.

NAME_WORDS = (
    "Zeta",
    "Global",
    "Control",
    "Risks",
    "Acme",
    "Botgenossen",
    "Caspar",
    "Health",
    "Über",
    "Logen.ai",
    "Deep",
    "Mind",
    "Data",
    "Labs",
)
KNOWN_SUFFIXES = (
    "GmbH",
    "AG",
    "SE",
    "Inc.",
    "Inc",
    "Ltd",
    "Ltd.",
    "LLC",
    "KG",
    "UG",
    "B.V.",
    "S.A.",
)
GROUP_SUFFIXES = ("Group Holdings", "Group Holdings Ltd", "GmbH & Co. KG", "Holding GmbH")

name = st.lists(st.sampled_from(NAME_WORDS), min_size=1, max_size=3, unique=True).map(" ".join)


@st.composite
def respelled(draw, base: str, suffixes: tuple[str, ...], gaps: tuple[str, ...] = SPACES) -> str:
    """`base` recased, every space between its words swapped for one of `gaps`, and maybe a
    legal suffix added, with or without a comma."""
    out = draw(st.sampled_from(RECASE))(base)
    words = out.split(" ")
    out = words[0] + "".join(draw(st.sampled_from(gaps)) + w for w in words[1:])
    if draw(st.booleans()):
        out += draw(st.sampled_from((" ", ", ", "  "))) + draw(st.sampled_from(suffixes))
    return out


@given(st.data(), name)
def test_case_whitespace_and_a_known_suffix_do_not_make_a_second_company(data, base):
    """What holds today: letter case, any whitespace between words, and the legal suffixes
    the duplicate check already knows."""
    a, b = data.draw(respelled(base, KNOWN_SUFFIXES)), data.draw(respelled(base, KNOWN_SUFFIXES))
    assert dedup.company_key(a) == dedup.company_key(b)


@given(st.data(), name)
def test_a_name_differing_only_in_case_spacing_or_legal_suffix_is_the_same_company(data, base):
    """The full rule: spaces dropped too, and the group and holding suffixes."""
    a = data.draw(respelled(base, KNOWN_SUFFIXES + GROUP_SUFFIXES, SPACES + ("",)))
    b = data.draw(respelled(base, KNOWN_SUFFIXES + GROUP_SUFFIXES, SPACES + ("",)))
    assert dedup.company_key(a) == dedup.company_key(b)


@given(st.tuples(name, titles, text), st.tuples(name, titles, text))
def test_the_duplicate_check_gives_the_same_answer_both_ways(a, b):
    """Whether B is a copy of A is the same question as whether A is a copy of B, with the
    company names in the comparison too."""
    (ca, ta, xa), (cb, tb, xb) = a, b
    ab = dedup.find_match(ca, ta, xa, [dedup.Candidate(1, cb, tb, xb)])
    ba = dedup.find_match(cb, tb, xb, [dedup.Candidate(1, ca, ta, xa)])
    assert (ab is None) == (ba is None)
    if ab is not None:
        assert ab.similarity == ba.similarity


@given(name, titles, blank, posting)
def test_a_retired_candidate_never_matches_without_text(company, title, blank_body, other):
    """HIR-1178: a retired copy cannot match on title alone, so a posting with no text never
    matches a retired candidate, even when the company and title are identical."""
    other_title, other_body = other
    assert (
        dedup.find_match(
            company,
            title,
            blank_body,
            [dedup.Candidate(1, company, other_title, other_body, retired=True)],
        )
        is None
    )

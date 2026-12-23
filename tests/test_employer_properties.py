"""Rules the employer name must keep for every input (HIR-539; property tests per HIR-494)."""

from hypothesis import example, given
from hypothesis import strategies as st

from app import dedup, employer

names = st.one_of(
    st.text(max_size=40),
    st.lists(
        st.sampled_from(
            (
                "Acme",
                "Robotics",
                "GmbH",
                "AI",
                "020",
                "Labs",
                "&",
                "gitlab",
                "LinkedIn",
                "Indeed",
                "StepStone",
                "Glassdoor",
                "ZipRecruiter",
                "Careers",
                "(old)",
                "via",
                "-",
            )
        ),
        min_size=1,
        max_size=5,
    ).map(" ".join),
)
texts = st.text(max_size=200)


@given(names)
@example("020 Cisco Systems, Inc.")
@example("Deliveroo ")
@example("SAP Careers")
@example("Talon.One LinkedIn Careers")
@example("Talon.One LinkedIn (old)")
@example("Talon.One LinkedIn LinkedIn")
def test_tidying_twice_changes_nothing(name):
    once = employer.clean_name(name)
    assert employer.clean_name(once) == once


@given(names, texts, st.sampled_from(("", " ", "  ", "\t")))
@example("Deliveroo", "Deliveroo is hiring", " ")
def test_spaces_around_the_name_never_change_the_result(name, text, pad):
    assert employer.employer_of(pad + name + pad, text) == employer.employer_of(name, text)


@given(names, texts)
def test_a_name_dedup_can_match_is_never_made_blank(name, text):
    # A job is never stored without a company (DECISIONS 2026-11-06).
    if dedup.company_key(employer.clean_name(name)):
        assert dedup.company_key(employer.employer_of(name, text))


@given(st.sampled_from(sorted(employer.REPOSTERS)), texts)
@example("primetime", "Join SportsTechJobs. Our client, LinkedIn is hiring.")
def test_the_answer_for_a_reposter_is_never_another_reposter(reposter, text):
    got = employer.employer_of(reposter, text)
    assert dedup.company_key(got) == reposter or not employer.is_reposter(got)


@given(
    st.sampled_from(("Acme Search", "Northgate Talent", "Big Wave Digital - USA")),
    st.sampled_from(("a startup", "an early-stage AI company", "a leading global trading firm")),
    st.sampled_from(("to hire a", "to recruit an", "to identify a", "seeking a", "looking for a")),
    st.sampled_from(("Senior", "Founding", "AI / ML", "Forward Deployed")),
    st.sampled_from(("Engineer", "Data Scientist", "Software Architect")),
)
def test_a_poster_hiring_for_an_unnamed_partner_is_always_marked(poster, client, verb, level, job):
    # HIR-811: however the partner, the verb and the job are worded, the recruiter is never
    # shown as the employer; and marking a marked name again changes nothing.
    text = f"We're partnering with {client} in New York {verb} {level} {job}."
    got = employer.employer_of(poster, text)
    assert employer.is_via(got)
    assert employer.employer_of(got, text) == got


@given(
    st.sampled_from(("AI", "Applied", "Enigma", "YER")),
    st.sampled_from(("", "We are hiring an ML Engineer. ", "Physics AI is the product. ")),
    st.sampled_from(("Acme", "Northgate Labs", "Applied Compute", "DeepRec")),
)
def test_a_short_name_is_never_changed_without_proof(name, text, other):
    # HIR-997: "AI", "Applied", "Enigma" and "YER" were a recruiter's or a longer name cut
    # short, but another company may carry them. Only the posting or its link may say so; a
    # link to another company never does.
    slug = other.lower().replace(" ", "-")
    url = f"https://www.linkedin.com/jobs/view/ml-engineer-at-{slug}-4500277446"
    assert employer.employer_of(name, text + f"Our customers include {other}.", url) == name


@given(
    st.sampled_from(("Docu Sketch", "Acme", "Northgate Labs", "Group One Trading")),
    st.sampled_from(sorted(employer.REPOSTERS - employer.ALSO_HIRES)),
)
def test_a_heading_glued_onto_the_name_never_doubles_it(name, reposter):
    # HIR-997: "About Docu SketchDocu Sketch, with its …" names Docu Sketch once.
    assert employer.employer_of(reposter, f"About {name}{name}, with its team.") == name


@given(
    st.sampled_from(sorted(employer.BORROWED_NAMES)),
    st.sampled_from(("Dialogue AI", "Northgate Labs", "Epic Games", "Anthropic")),
    st.sampled_from(("is seeking", "is hiring", "is looking for")),
    st.sampled_from(("", "We are growing. ", "About the role\n")),
)
def test_a_borrowed_name_changes_only_when_the_posting_opens_with_the_employer(
    borrowed, other, verb, before
):
    # HIR-1128: the employer named first takes the place of the board's name; named later in
    # the posting, or with the company's own name first, it changes nothing.
    name = borrowed.title()
    hire = f"{other} {verb} an AI Engineer."
    want = name if before else other
    assert employer.employer_of(name, before + hire) == want
    assert employer.employer_of(name, f"{name} {verb} an AI Engineer. {hire}") == name


@given(
    st.sampled_from(("Shield", "Tenex", "a16z", "Fortive", "Acme", "Advanced Micro Devices")),
    st.sampled_from(("Accruent", "AMD", "Northgate Labs", "Dialogue AI")),
    st.sampled_from(("is seeking", "is hiring", "is looking for")),
)
def test_any_other_name_survives_a_posting_that_opens_with_another(name, other, verb):
    # HIR-1128: a subsidiary or a short name opens a posting the same way.
    assert employer.employer_of(name, f"{other} {verb} an AI Engineer.") == name

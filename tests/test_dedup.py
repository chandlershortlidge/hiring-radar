import json
import pathlib

from app import dedup
from app.geo import active_city, city_of

# Real stored postings, exported verbatim from the production DB. Four are from HIR-113: two
# are the same Cloover posting stored twice (one source kept a shorter extract); two are
# different pplwise roles that share a recruiter's boilerplate. Two more are from HIR-108:
# the same BWI posting stored twice, once as Arbeitsagentur's own short auto-generated
# summary and once as the full scraped text — the case that forced the exact-title path.
# They are the cases that set the thresholds, so they are the cases that have to keep
# holding.
REAL = json.loads(
    (pathlib.Path(__file__).parent / "fixtures" / "dedup" / "real_cases.json").read_text(
        encoding="utf-8"
    )
)


def _case(name):
    c = REAL[name]
    return c["company"], c["title"], c["description_text"]


JD = """AI Engineer. Requirements: 3+ years Python, experience with LLM applications,
RAG pipelines and vector databases. Nice to have: Kubernetes, AWS. We are a Berlin startup
building agents for customer service teams across Europe."""
JD_REPOST = JD.replace("3+ years", "3+ years of")  # one-word edit
JD_OTHER = """Senior Data Engineer. Requirements: 5+ years SQL, Airflow, dbt, Snowflake.
Build pipelines for analytics. Berlin, hybrid."""


def test_company_key_strips_legal_suffixes_and_punctuation():
    assert dedup.company_key("logen.ai GmbH") == dedup.company_key("Logen AI")
    assert dedup.company_key("Acme, Inc.") == "acme"
    assert dedup.company_key(None) == ""


def test_a_posting_in_capitals_is_still_the_same_posting():
    """HIR-333, found by the generated-input tests (smallest failing input: the text "0ß"
    against its own upper-case form "0SS"). German capitals spell ß as SS, and the two used
    to normalize differently, so a title or a text in capitals missed its own original."""
    assert dedup.title_key("Großkundenbetreuer KI") == dedup.title_key("GROSSKUNDENBETREUER KI")
    assert dedup.company_key("Weiß & Söhne GmbH") == dedup.company_key("WEISS & SÖHNE GMBH")
    body = "Wir suchen Verstärkung für unser Team in der Hauptstraße: Python, RAG, große Sprachmodelle."
    assert dedup.similarity(body, body.upper()) == 1.0
    assert dedup.is_same_posting("Großkundenbetreuer KI", "x", "GROSSKUNDENBETREUER KI", "y")
    # Unchanged for everything else: plain letters and umlauts fold as lower() always did.
    assert (
        dedup.title_key("Senior AI Engineer Geschäftsführung")
        == "senior ai engineer gesch ftsf hrung"
    )


def test_title_key_strips_gender_tags():
    assert dedup.title_key("AI Engineer (m/w/d)") == "ai engineer"
    assert dedup.title_key("AI Engineer (f/m/x)") == dedup.title_key("AI Engineer (all genders)")
    assert dedup.title_key("Senior AI Engineer") != dedup.title_key("AI Engineer")


def test_a_gender_tag_without_slashes_is_still_a_gender_tag():
    """HIR-829: jobs 1910 and 1064, one Synera posting listed twice because one board wrote
    the tag without slashes. The texts given here share nothing, so the title alone decides."""
    assert dedup.title_key("Senior AI Engineer (fmd)") == "senior ai engineer"
    assert dedup.title_key("Senior AI Engineer (mwd)") == "senior ai engineer"
    stored = [dedup.Candidate(1064, "Synera", "Senior AI Engineer (fmd)", JD)]
    match = dedup.find_match("Synera", "Senior AI Engineer (f/m/d)", JD_OTHER, stored)
    assert match is not None and match.job_id == 1064
    # The rest of the title still has to match.
    assert dedup.find_match("Synera", "AI Engineer (f/m/d)", JD_OTHER, stored) is None


def test_three_letters_that_name_a_subject_are_not_a_gender_tag():
    # "(MDX)" is on a stored job (607). The others use the tag's own letters in another order,
    # or the tag's spelling with no brackets around it.
    for title in ("Engineer (MDX)", "Engineer (DFM)", "Engineer (FDM)", "Engineer (MD)"):
        assert dedup.title_key(title) != "engineer", title
    assert dedup.title_key("FMD Engineer") == "fmd engineer"


def test_similarity_is_high_for_reposts_and_low_for_other_roles():
    assert dedup.similarity(JD, JD) == 1.0
    assert dedup.similarity(JD, JD_REPOST) > 0.85
    assert dedup.similarity(JD, JD_OTHER) < 0.1
    assert dedup.similarity("", JD) == 0.0


def test_find_match_requires_same_company():
    cands = [
        dedup.Candidate(1, "Acme GmbH", "AI Engineer", JD),
        dedup.Candidate(2, "Other", "AI Engineer", JD),
    ]
    m = dedup.find_match("Acme", "AI Engineer", JD_REPOST, cands)
    assert m and m.job_id == 1 and m.similarity > 0.85
    assert dedup.find_match("Nobody", "AI Engineer", JD, cands) is None
    assert dedup.find_match(None, "AI Engineer", JD, cands) is None


def test_find_match_does_not_merge_different_roles_at_same_company():
    cands = [dedup.Candidate(1, "Acme", "Data Engineer", JD_OTHER)]
    assert dedup.find_match("Acme", "AI Engineer", JD, cands) is None


def test_find_match_picks_the_closest():
    cands = [
        dedup.Candidate(1, "Acme", "AI Engineer", JD_REPOST),
        dedup.Candidate(2, "Acme", "AI Engineer", JD),
    ]
    assert dedup.find_match("Acme", "AI Engineer", JD, cands).job_id == 2


def test_find_match_does_not_stop_scanning_after_a_company_mismatch():
    # A continue -> break mutation on the company check would make this the same
    # regression as a stopped loop: a true duplicate further down the candidate list
    # would be missed entirely because the scan never reaches it.
    cands = [
        dedup.Candidate(1, "Other Co", "AI Engineer", JD),
        dedup.Candidate(2, "Acme", "AI Engineer", JD_REPOST),
    ]
    m = dedup.find_match("Acme", "AI Engineer", JD, cands)
    assert m and m.job_id == 2


def test_find_match_does_not_stop_scanning_after_a_same_company_non_match():
    # Same regression, on the other `continue`: a same-company posting that is a
    # different role must not stop the scan before it reaches the real duplicate.
    cands = [
        dedup.Candidate(1, "Acme", "Data Engineer", JD_OTHER),
        dedup.Candidate(2, "Acme", "AI Engineer", JD_REPOST),
    ]
    m = dedup.find_match("Acme", "AI Engineer", JD, cands)
    assert m and m.job_id == 2


def test_find_match_honors_a_custom_similarity_threshold():
    # The default threshold (0.7) must not match these two different roles; a custom
    # threshold set at their measured similarity must -- proving the argument actually
    # reaches the comparison instead of being ignored in favor of the module default.
    sim = dedup.similarity(JD, JD_OTHER)
    # (Same level in both titles: another level would be refused on the title, HIR-776.)
    cands = [dedup.Candidate(1, "Acme", "Data Engineer", JD_OTHER)]
    assert dedup.find_match("Acme", "AI Engineer", JD, cands) is None
    assert dedup.find_match("Acme", "AI Engineer", JD, cands, threshold=sim) is not None


# --- the containment path (HIR-113) -------------------------------------------------------


def test_containment_sees_a_snippet_inside_a_full_posting_where_jaccard_cannot():
    _, _, snippet = _case("cloover_snippet")
    _, _, full = _case("cloover_full")
    # The real numbers that made this a bug: Jaccard sat just under the 0.7 threshold
    # because the union grows with the longer text, while the snippet is wholly contained.
    assert 0.6 < dedup.similarity(snippet, full) < dedup.THRESHOLD
    assert dedup.containment(snippet, full) == 1.0
    assert dedup.containment(full, snippet) == 1.0  # symmetric


def test_the_real_cloover_duplicate_now_merges():
    company, snippet_title, snippet = _case("cloover_snippet")
    _, full_title, full = _case("cloover_full")
    assert dedup.is_same_posting(snippet_title, snippet, full_title, full)
    cands = [dedup.Candidate(231, company, full_title, full)]
    m = dedup.find_match(company, snippet_title, snippet, cands)
    assert m and m.job_id == 231


def test_shared_boilerplate_does_not_merge_two_different_roles():
    # pplwise, a recruiter: these two postings reach containment 0.93 on boilerplate alone.
    # The title guard is the only thing keeping them apart, so this is the invariant's test.
    company, title_a, text_a = _case("pplwise_manufacturing")
    _, title_b, text_b = _case("pplwise_senior_ml")
    assert dedup.containment(text_a, text_b) > dedup.CONTAINED
    assert not dedup.is_same_posting(title_a, text_a, title_b, text_b)
    cands = [dedup.Candidate(88, company, title_b, text_b)]
    assert dedup.find_match(company, title_a, text_a, cands) is None


def test_identical_title_without_company_match_never_merges():
    # Title parity alone, without the same company, still never merges — the exact-title
    # path (HIR-108, below) only fires once company_key already matches.
    cands = [dedup.Candidate(1, "Other Co", "AI Engineer", JD)]
    assert dedup.find_match("Acme", "AI Engineer", JD, cands) is None


# --- the exact-title path (HIR-108) -------------------------------------------------------


def test_identical_company_and_title_merges_even_with_unrelated_text():
    # HIR-108: same company, byte-identical normalized title, text that shares nothing.
    # Unlike a merely *similar* title, an exact title_key match needs no text corroboration
    # — see is_same_posting's docstring for why (a feed can rewrite the stored text almost
    # completely without it being a different posting).
    cands = [dedup.Candidate(1, "Acme", "AI Engineer", JD_OTHER)]
    m = dedup.find_match("Acme", "AI Engineer", JD, cands)
    assert m and m.job_id == 1


def test_the_real_bwi_duplicate_now_merges_despite_near_zero_similarity():
    # The real pair that forced this rule: Arbeitsagentur stored its own short auto-generated
    # summary for job 106 and the full scraped posting for job 109, under the identical
    # title. The two texts share almost no wording, so neither Jaccard nor containment comes
    # anywhere close — only the exact title match catches it.
    company, summary_title, summary = _case("bwi_auto_summary")
    _, full_title, full = _case("bwi_full")
    assert summary_title == full_title
    assert dedup.similarity(summary, full) < 0.05
    assert dedup.containment(summary, full) < 0.2
    assert dedup.is_same_posting(summary_title, summary, full_title, full)
    cands = [dedup.Candidate(109, company, full_title, full)]
    m = dedup.find_match(company, summary_title, summary, cands)
    assert m and m.job_id == 109


def test_too_little_text_cannot_establish_identity():
    # A contained fragment shorter than MIN_CONTAINED shingles is not evidence, however
    # perfectly it sits inside the longer posting — otherwise a scrap of boilerplate would
    # pull unrelated roles together. The fragment's title is corroborating but deliberately
    # *not* byte-identical to the full posting's, so this isolates the containment path's own
    # guard from the exact-title path (HIR-108), which would otherwise short-circuit it.
    _, full_title, full = _case("cloover_full")
    fragment = " ".join(full.split()[:30])
    fragment_title = full_title + " (contract)"
    assert dedup.containment(fragment, full) == 1.0
    assert len(dedup.shingles(fragment)) < dedup.MIN_CONTAINED
    assert dedup.title_key(fragment_title) != dedup.title_key(full_title)
    assert not dedup.is_same_posting(fragment_title, fragment, full_title, full)


def test_a_blank_posting_is_never_treated_as_contained_in_another():
    assert dedup.containment("", JD) == 0.0
    assert dedup.containment(JD, "") == 0.0
    # A different title, so the result rests on the containment path rather than the
    # exact-title path (HIR-108), which would merge on title alone.
    cands = [dedup.Candidate(1, "Acme", "Senior Data Engineer", JD)]
    assert dedup.find_match("Acme", "AI Engineer", "", cands) is None


# The German copy of Cloover's posting (job 206 against job 76, HIR-117): the issue quotes
# its opening, the rest is a faithful translation of the English text's first paragraphs.
CLOOVER_DE_TITLE = "AI Engineering & Automation Specialist (vor Ort)"
CLOOVER_DE = """Ihre Rolle
Jedes interne Team bei Cloover, Ops, Energy, Sales, CS, Finance, hat Aufgaben, die
KI-Agenten schneller und besser erledigen können. Sie bauen die Systeme, mit denen das
passiert: Sie sprechen mit den Teams, finden die Arbeit, die sich für Agenten eignet, und
bringen sie in Produktion. Wir sind ein schnell wachsendes Unternehmen in Berlin und suchen
eine Person, die Verantwortung übernimmt. Ihre Aufgaben umfassen die Entwicklung von
Agenten mit Python und LLMs, die Anbindung an unsere Datenquellen sowie die Messung des
Erfolgs. Sie arbeiten eng mit dem Gründerteam zusammen und berichten direkt an den CTO.
Was Sie mitbringen: Erfahrung mit Python, mit der Entwicklung von LLM-Anwendungen und
die Freude daran, Prozesse für ein ganzes Unternehmen zu verbessern."""


def test_a_translated_posting_no_text_measure_can_see():
    # Both measures read near zero against the English original, which is why the text
    # paths cannot catch it and the translated-twin path exists (HIR-117).
    _, _, english = _case("cloover_full")
    assert dedup.similarity(english, CLOOVER_DE) < 0.05
    assert dedup.containment(english, CLOOVER_DE) < 0.1


def test_the_same_posting_in_german_and_english_merges():
    # Real titles: "(on-site)" on the English row, "(vor Ort)" on the German one.
    company, title, english = _case("cloover_snippet")
    assert dedup.language(english) == "en"
    assert dedup.language(CLOOVER_DE) == "de"
    assert dedup.title_key(title) != dedup.title_key(CLOOVER_DE_TITLE)
    assert dedup.title_core(title) == dedup.title_core(CLOOVER_DE_TITLE)
    cands = [dedup.Candidate(76, company, title, english)]
    assert dedup.find_match(company, CLOOVER_DE_TITLE, CLOOVER_DE, cands).job_id == 76
    # Either way round.
    back = [dedup.Candidate(206, company, CLOOVER_DE_TITLE, CLOOVER_DE)]
    assert dedup.find_match(company, title, english, back).job_id == 206


def test_a_translated_twin_still_needs_the_same_company():
    _, title, english = _case("cloover_snippet")
    cands = [dedup.Candidate(76, "Cloover", title, english)]
    assert dedup.find_match("Other GmbH", CLOOVER_DE_TITLE, CLOOVER_DE, cands) is None


def test_a_different_title_in_the_other_language_does_not_merge():
    # Same company, German and English, but a different role: the title has to match.
    _, _, english = _case("cloover_snippet")
    assert not dedup.is_same_posting(
        "Senior Data Engineer (vor Ort)",
        CLOOVER_DE,
        "AI Engineering & Automation Specialist (on-site)",
        english,
    )


def test_a_bracket_that_names_the_role_is_not_dropped():
    # Only a work-mode tag may differ. "(Marketing)" and "(Data Science)" are two roles.
    assert dedup.title_core("Werkstudent (Marketing)") != dedup.title_core(
        "Werkstudent (Data Science)"
    )
    _, _, english = _case("cloover_snippet")
    assert not dedup.is_same_posting(
        "Werkstudent (Data Science)", CLOOVER_DE, "Werkstudent (Marketing)", english
    )
    assert dedup.title_core("AI Engineer (Remote / Hybrid)") == dedup.title_core(
        "AI Engineer (Vollzeit)"
    )


def test_a_work_mode_tag_alone_does_not_merge_two_texts_in_one_language():
    # Same language, titles equal but for the tag, texts unrelated: two listings, not one.
    # A same-language pair has to show its likeness in the text.
    en_a = "We are looking for an engineer to join the team. " * 3 + JD
    en_b = "You will work with our data team on the platform for the business. " * 3 + JD_OTHER
    assert dedup.language(en_a) == dedup.language(en_b) == "en"
    assert not dedup.is_same_posting("AI Engineer (on-site)", en_a, "AI Engineer (remote)", en_b)


def test_too_little_text_has_no_language():
    assert dedup.language("") is None
    assert dedup.language("AI Engineer Berlin Python") is None
    # Half German, half English: no clear language, so no translated twin.
    _, _, english = _case("cloover_snippet")
    assert dedup.language(english[:400] + " " + CLOOVER_DE[:400]) is None


def test_the_commercetools_repost_with_an_edited_description_merges():
    # HIR-117's second case: commercetools jobs 2 and 16, same company, same title "AI
    # Engineer (m/f/x)", Jaccard 0.603 and containment 0.882 — under both text thresholds.
    # The exact-title path (HIR-108) merges it; this pins that it keeps doing so.
    edited = JD + (
        " We offer a hybrid setup, a learning budget, 30 days of holiday, a team"
        " offsite twice a year and a modern office in the city centre."
    )
    assert dedup.similarity(JD, edited) < dedup.THRESHOLD
    cands = [dedup.Candidate(2, "commercetools GmbH", "AI Engineer (m/f/x)", JD)]
    assert dedup.find_match("commercetools", "AI Engineer (m/f/x)", edited, cands).job_id == 2


# --- one employer under several names, and reposts by a job board (HIR-538) --------------


def test_a_company_name_split_only_by_case_or_spacing_is_one_company():
    # Audit pair 2789/1971: "Alexander Thamm" and "alexanderthamm".
    assert dedup.company_key("Alexander Thamm") == dedup.company_key("alexanderthamm")
    assert dedup.company_key("STATWORX GmbH") == dedup.company_key("statworx")


def test_legal_forms_and_country_branches_do_not_make_a_second_company():
    # Audit pair 2810/2805: "AWS EMEA SARL" and "Amazon Web Services".
    assert dedup.company_key("AWS EMEA SARL") == dedup.company_key("Amazon Web Services")
    assert dedup.company_key("Google Germany GmbH") == dedup.company_key("Google")
    assert dedup.company_key("OpenAI, Inc.") == dedup.company_key("openai")
    assert dedup.company_key("The Briefed") == dedup.company_key("Briefed")
    # Never down to nothing, and a bare legal form is still blank (HIR-207).
    assert dedup.company_key("Europe") == "europe"
    assert dedup.company_key("GmbH") == ""


def test_a_legal_or_branch_word_inside_a_name_is_kept():
    # Only the end of the name is trimmed: a different company is still a different company.
    assert dedup.company_key("Group Health") != dedup.company_key("Health")
    assert dedup.company_key("Deutschland Data") != dedup.company_key("Data")


def test_the_same_role_under_a_case_split_name_merges():
    _, title, full = _case("cloover_full")
    cands = [dedup.Candidate(1971, "Alexander Thamm", title, full)]
    m = dedup.find_match("alexanderthamm GmbH", title, full, cands)
    assert m and m.job_id == 1971


def test_an_aggregator_repost_under_its_own_name_merges():
    # Audit group 2674/455: the same posting stored under a job board's name ("The Briefed")
    # and the employer's. The board's copy carries its own wrapper and a longer title.
    _, title, full = _case("cloover_full")
    repost = "Posted via The Briefed. " + full + " Apply through The Briefed today."
    assert dedup.company_key("The Briefed") != dedup.company_key("Cloover")
    cands = [dedup.Candidate(455, "Cloover", title, full)]
    m = dedup.find_match("The Briefed", title + " (Berlin)", repost, cands)
    assert m and m.job_id == 455


def test_an_aggregator_snippet_of_a_posting_merges_across_names():
    _, snippet_title, snippet = _case("cloover_snippet")
    _, full_title, full = _case("cloover_full")
    assert dedup.similarity(snippet, full) < dedup.ELSEWHERE  # only containment sees it
    assert dedup.is_repost_elsewhere(snippet_title, snippet, full_title, full)
    cands = [dedup.Candidate(1, "Cloover", full_title, full)]
    assert dedup.find_match("Scale Jobs Board", snippet_title, snippet, cands).job_id == 1


def test_the_same_text_under_two_titles_at_one_company_merges():
    # Audit pair 2823/1690: one Process Street posting, stored under two titles.
    _, _, full = _case("cloover_full")
    cands = [dedup.Candidate(1690, "Process Street", "Senior Software Engineer, Berlin", full)]
    m = dedup.find_match(
        "Process Street", "Senior Software Engineer (Remote, AI SaaS)", full, cands
    )
    assert m and m.job_id == 1690


def test_two_employers_sharing_a_title_but_not_a_text_never_merge():
    _, title, full = _case("cloover_full")
    _, _, other = _case("pplwise_senior_ml")
    cands = [dedup.Candidate(1, "Cloover", title, full)]
    assert dedup.find_match("Someone Else", title, other, cands) is None


def test_near_identical_text_under_a_different_title_and_name_never_merges():
    # Without a shared company, the title must agree too: the pplwise texts share a
    # recruiter's boilerplate (containment above CONTAINED) under two different roles.
    _, title_a, text_a = _case("pplwise_manufacturing")
    _, title_b, text_b = _case("pplwise_senior_ml")
    assert dedup.containment(text_a, text_b) > dedup.CONTAINED
    assert not dedup.is_repost_elsewhere(title_a, text_a, title_b, text_b)
    cands = [dedup.Candidate(1, "Recruiter One", title_b, text_b)]
    assert dedup.find_match("Recruiter Two", title_a, text_a, cands) is None


def test_too_little_text_never_merges_across_names():
    # The short JD is identical on both sides, but under MIN_CONTAINED shingles it cannot
    # establish identity without a shared company.
    assert len(dedup.shingles(JD)) < dedup.MIN_CONTAINED
    assert not dedup.is_repost_elsewhere("AI Engineer", JD, "AI Engineer", JD)


def test_a_blank_stored_company_never_matches_across_names():
    _, title, full = _case("cloover_full")
    cands = [dedup.Candidate(1, "  ", title, full)]
    assert dedup.find_match("Cloover", title, full, cands) is None


# --- titles that name different roles at one employer (HIR-776) ---------------------------
# Real pairs the 12 and 14 Dec clean-up trials would have folded together. The text given to
# both is identical, the employer's shared boilerplate at its worst: only the title decides.


def _stays_two_jobs(company, copy_title, kept_title, kept_id=1):
    cands = [dedup.Candidate(kept_id, company, kept_title, JD)]
    assert not dedup.is_same_posting(copy_title, JD, kept_title, JD)
    assert not dedup.is_same_posting(kept_title, JD, copy_title, JD)
    assert dedup.find_match(company, copy_title, JD, cands) is None


def test_an_openai_life_sciences_specialism_is_not_the_general_posting():
    for specialism in (
        "Protein Design",
        "Small Molecular Design",
        "Genomics",
        "Medicinal Chemistry",
        "Microbiology",
        "Molecular Biology",
        "Computational Chemistry",
        "Computational Biology",
    ):
        _stays_two_jobs(
            "OpenAI",
            f"Applied Scientist, Life Sciences - {specialism}",
            "Applied Scientist, Life Sciences",
            3193,
        )


def test_a_doordash_engineer_on_another_team_is_not_the_scientist():
    _stays_two_jobs(
        "DoorDash",
        "Senior Machine Learning Engineer, Drive",
        "Senior Machine Learning Scientist, Applied Causal Inference",
        1139,
    )


def test_a_doordash_scientist_is_not_the_engineer_on_the_same_team():
    _stays_two_jobs(
        "DoorDash",
        "Staff Machine Learning Scientist, Applied Causal Inference",
        "Staff Machine Learning Engineer, Causal Inference",
        610,
    )


def test_a_celonis_industry_bracket_is_a_different_role():
    _stays_two_jobs(
        "Celonis",
        "Senior Value Engineer - AI & Process Optimization",
        "Senior Value Engineer (Pharma) - AI & Process Optimization",
        938,
    )


def test_a_roku_title_with_an_extra_specialism_after_a_slash_is_a_different_role():
    _stays_two_jobs(
        "Roku",
        "AI Software Engineer, Early Careers",
        "Software Engineer, Early Careers AI/UI",
        1409,
    )


def test_a_team_or_region_piece_one_title_adds_is_a_different_role():
    # 14 Dec trial: Hudson River Trading 1593 -> 750, Cohere 4009 -> 323.
    _stays_two_jobs(
        "Hudson River Trading", "AI Research Engineer", "AI Research Engineer, Inference", 750
    )
    _stays_two_jobs(
        "Cohere",
        "Forward Deployed Engineer, Agentic Platform",
        "Forward Deployed Engineer, Agentic Platform (Europe)",
        323,
    )


def test_another_level_is_a_different_role():
    _stays_two_jobs(
        "Nebius", "Senior ML Engineer, LLM Inference", "Staff ML Engineer, LLM Inference"
    )
    _stays_two_jobs("Acme", "Sr. AI Engineer", "Junior AI Engineer")
    _stays_two_jobs("Acme", "AI Engineer", "Senior AI Engineer")


LIFE_SCIENCES = (
    "Protein Design",
    "Small Molecular Design",
    "Genomics",
    "Medicinal Chemistry",
    "Microbiology",
    "Molecular Biology",
    "Computational Chemistry",
    "Computational Biology",
)


def test_openai_life_sciences_specialisms_are_not_each_other():
    # HIR-877: HIR-776 told each specialism apart from the general posting, not from the
    # other specialisms, so the clean-up folded 3921-3927 into 3920.
    titles = [f"Applied Scientist, Life Sciences - {s}" for s in LIFE_SCIENCES]
    for i, a in enumerate(titles):
        for b in titles[i + 1 :]:
            _stays_two_jobs("OpenAI", a, b, 3920)


def test_siblings_differing_only_in_team_or_numbered_level_are_different_roles():
    # HIR-877: same first part, another team; or another numbered level.
    _stays_two_jobs(
        "DoorDash",
        "Senior Machine Learning Engineer, Drive",
        "Senior Machine Learning Engineer, Ads",
    )
    _stays_two_jobs("Acme", "AI Engineer II", "AI Engineer III")
    _stays_two_jobs("Acme", "AI Engineer 2", "AI Engineer 3")
    _stays_two_jobs("Acme", "AI Engineer", "AI Engineer II")


def test_a_job_board_copy_of_a_specialism_goes_to_its_own_job():
    # HIR-877: find_match ranks by text alone, so a copy of "Microbiology" went to whichever
    # sibling came first. Only the job with its own title may take it.
    stored = [
        dedup.Candidate(3920 + i, "OpenAI", f"Applied Scientist, Life Sciences - {s}", JD)
        for i, s in enumerate(LIFE_SCIENCES)
    ]
    m = dedup.find_match("OpenAI", "Applied Scientist, Life Sciences - Microbiology", JD, stored)
    assert m is not None and m.job_id == 3924


def test_a_work_mode_tag_on_a_title_of_several_pieces_still_merges():
    # HIR-877 review: the sibling rule must not refuse titles whose pieces are the same once
    # the work-mode tag is dropped.
    cands = [dedup.Candidate(1, "Acme", "Senior ML Engineer, Search (Hybrid)", JD)]
    m = dedup.find_match("Acme", "Senior ML Engineer, Search (Remote)", JD_REPOST, cands)
    assert m is not None and m.job_id == 1
    cands = [dedup.Candidate(2, "Acme", "Data Scientist - Pricing", JD)]
    m = dedup.find_match("Acme", "Data Scientist - Pricing (Remote)", JD_REPOST, cands)
    assert m is not None and m.job_id == 2
    assert not dedup.titles_conflict(
        "Applied Scientist, Life Sciences - Genomics",
        "Applied Scientist, Life Sciences - Genomics (Remote)",
    )


def test_titles_a_feed_rewrites_still_merge_on_the_text():
    """What the conflict check must leave alone: same level and role word spelled another
    way, gender and work-mode tags, a title each side reworded (14 Dec trial: Acadian 3276
    -> 2896, United Media 2128 -> 2127, both checked as one role), and extra words inside a
    shared piece (the Cloover pair, pinned above)."""
    for a, b in (
        ("Sr. AI Engineer", "Senior AI Engineer"),
        ("AI Engineer (m/w/d)", "AI Engineer"),
        ("AI Engineer (on-site)", "AI Engineer"),
        (
            "Senior AI Engineer Acadian Asset Management",
            "Senior AI Engineer: Architect & Deliver Production-Grade AI",
        ),
        ("AI Engineer", "AI Engineering, Growth"),
        ("AI Engineering & Automation Specialist (on-site)", "AI Engineering"),
    ):
        assert not dedup.titles_conflict(a, b), (a, b)
        assert dedup.is_same_posting(a, JD, b, JD_REPOST), (a, b)


def test_city_of():
    assert city_of("Berlin, Berlin, Germany (Hybrid)") == "Berlin"
    assert city_of("San Francisco, CA | New York City, NY") == "San Francisco"
    assert city_of("Remote (Germany)") is None
    assert city_of("Berlinton") is None
    assert city_of(None) is None


def test_active_places_are_berlin_eu_remote_and_san_francisco():
    assert active_city("Berlin, Germany") == "Berlin"
    # SF is active since 2026-11-03 (DECISIONS, HIR-12), the only non-German exception.
    assert (
        active_city("San Francisco, CA") == "San Francisco"
        and city_of("San Francisco, CA") == "San Francisco"
    )
    assert active_city("Remote") == "Remote (EU)"
    assert active_city("Remote - US") is None
    assert active_city("Tokyo, Japan") is None


def test_each_postings_shingles_are_built_once_however_many_comparisons(monkeypatch):
    """HIR-591: the stored-job duplicate scan compares each open job with every job kept
    before it. Rebuilding a posting's shingles on every comparison made the scan of the
    live site's open jobs run past the repair workflow's 20-minute limit. Each text's words
    are now split once, so the work per comparison is a set intersection."""
    dedup.shingles.cache_clear()
    calls = []
    real = dedup._words
    monkeypatch.setattr(dedup, "_words", lambda text: calls.append(text) or real(text))
    texts = [f"posting {i} " + " ".join(f"w{i}x{j}" for j in range(80)) for i in range(40)]
    kept = []
    for i, text in enumerate(texts):
        # Same title at forty different companies: every pair reaches the text comparison.
        assert dedup.find_match(f"Company {i}", "AI Engineer", text, kept) is None
        kept.append(dedup.Candidate(i, f"Company {i}", "AI Engineer", text))
    assert len(calls) <= len(texts)


def test_shingles_cannot_be_changed_by_a_caller():
    """Cached, so the set a caller gets is shared: it must be frozen."""
    s = dedup.shingles("one two three four")
    assert isinstance(s, frozenset)
    assert s == {"one two three", "two three four"}


def test_databricks_financial_services_engineer_is_not_the_public_sector_one():
    # HIR-966: the clean-up folded 4358 into 2046 (text similarity 0.839), because one
    # title has an extra "(FDE)" piece, so the sibling check never compared them.
    _stays_two_jobs(
        "Databricks",
        "Sr. Forward Deployed Engineer (Financial Services)",
        "Sr. Forward Deployed Engineer (FDE) - Public Sector",
        2046,
    )


def test_sr_and_senior_are_one_level_word_for_the_sibling_check():
    # HIR-966: "Senior …" was kept apart from "…", but "Sr. …" was not.
    _stays_two_jobs(
        "Databricks",
        "Sr. Forward Deployed Engineer (Financial Services)",
        "Senior Forward Deployed Engineer",
    )
    _stays_two_jobs(
        "Databricks",
        "Sr. Forward Deployed Engineer, Financial Services",
        "Senior Forward Deployed Engineer, Public Sector",
    )


def test_specialisms_that_share_a_word_are_different_roles():
    # HIR-966: one word swapped, beside only one shared piece.
    _stays_two_jobs(
        "OpenAI",
        "Applied Scientist, Computational Chemistry",
        "Applied Scientist, Computational Biology",
    )


def test_a_level_mid_title_or_written_as_l_number_is_a_level():
    # HIR-966
    _stays_two_jobs("Acme", "Software Engineer II Backend", "Software Engineer III Backend")
    _stays_two_jobs("Acme", "Software Engineer L4", "Software Engineer L5")
    _stays_two_jobs("Acme", "Software Engineer L4 - Backend", "Software Engineer L5 - Backend")


def test_an_abbreviation_piece_alone_does_not_make_another_role():
    # HIR-966: "(FDE)" only spells out the piece before it.
    for a, b in (
        ("Forward Deployed Engineer (FDE)", "Forward Deployed Engineer"),
        (
            "Sr. Forward Deployed Engineer (FDE) - Public Sector",
            "Senior Forward Deployed Engineer, Public Sector",
        ),
        ("Site Reliability Engineer (SRE), Platform", "Site Reliability Engineer, Platform"),
    ):
        assert not dedup.titles_conflict(a, b), (a, b)
        assert dedup.is_same_posting(a, JD, b, JD_REPOST), (a, b)


def test_siblings_that_both_carry_an_abbreviation_stay_two_jobs():
    # HIR-1090: dropping "(FDE)" (HIR-966) left these with two pieces, one shared word in
    # the second, so they merged; before, "(FDE)" counted as a second shared piece and kept
    # them apart. Only one title carrying it is still the same job (the test above).
    fde = "Forward Deployed Engineer (FDE)"
    for a, b in (
        (f"{fde} - Healthcare & Life Sciences", f"{fde} - Life Sciences"),
        (f"{fde} - Data & AI Platform", f"{fde} - Platform"),
    ):
        assert dedup.titles_conflict(a, b), (a, b)
        _stays_two_jobs("OpenAI", a, b)
    assert not dedup.titles_conflict(
        "Forward Deployed Engineer (FDE) - Life Sciences",
        "Forward Deployed Engineer - Life Sciences",
    )


def test_one_posting_that_carries_an_abbreviation_twice_is_still_one_job():
    # HIR-1090 review: the sibling check above must not reach a reworded headline or a
    # second spelling of the same piece when both titles carry "(FDE)" / "(MLE)".
    fde = "Forward Deployed Engineer (FDE)"
    mle = "Machine Learning Engineer (MLE)"
    for a, b in (
        (f"{fde}, Growth & Customer Impact", f"{fde}: Growth Models"),
        (f"{fde} - Healthcare & Life Sciences", f"{fde} - Healthcare and Life Sciences"),
        (f"{fde} - Data & AI Platform", f"{fde} - Data and AI Platform"),
        (f"{mle}, Search Ranking", f"{mle}, Search & Ranking Team"),
    ):
        assert not dedup.titles_conflict(a, b), (a, b)
        cands = [dedup.Candidate(1, "Acme", b, JD)]
        assert dedup.find_match("Acme", a, JD, cands) is not None, (a, b)


def test_one_title_spelled_two_ways_is_one_job():
    # HIR-967: the sibling check compared title words as written, so the same posting from
    # two sources stayed two jobs when one wrote "II" and the other "2", or "GenAI" and
    # "Generative AI"; and "AI/ML" split into a piece of its own, so a reworded headline
    # after it read as a sibling.
    for a, b in (
        ("Software Engineer II", "Software Engineer 2"),
        ("Data Scientist, GenAI", "Data Scientist, Generative AI"),
        ("Data Scientist, ML", "Data Scientist, Machine Learning"),
        ("AI/ML Engineer, Growth & Customer Impact", "AI/ML Engineer: Growth Models"),
    ):
        assert not dedup.titles_conflict(a, b), (a, b)
        cands = [dedup.Candidate(1, "Acme", b, JD)]
        m = dedup.find_match("Acme", a, JD, cands)
        assert m is not None and m.job_id == 1, (a, b)


def test_numbered_levels_spelled_either_way_still_tell_siblings_apart():
    # HIR-967: writing numerals one way must not merge two levels.
    _stays_two_jobs("Acme", "AI Engineer II", "AI Engineer III")
    _stays_two_jobs("Acme", "AI Engineer II", "AI Engineer 3")
    _stays_two_jobs("Acme", "Software Engineer IV", "Software Engineer 5")
    # A slash before a specialism that is not an AI-field short form still splits.
    assert dedup.titles_conflict(
        "AI Software Engineer, Early Careers", "Software Engineer, Early Careers AI/UI"
    )


# HIR-889: other ways of writing the gender tag, and "Working Student" for "Werkstudent".
_OTHER_GENDER_FORMS = (
    "AI Engineer (m/w/d/x)",
    "AI Engineer (gn)",
    "AI Engineer (all gender)",
    "AI Engineer (all genders)",
    "AI Engineer (m/w/divers)",
    "AI Engineer (m|w|d)",
    "AI Engineer m/w/d",
    "AI Engineer - m/w/d",
    "AI Engineer f/m/x",
    "AI Engineer (GN)",
)


def test_every_way_of_writing_the_gender_tag_is_ignored():
    for title in _OTHER_GENDER_FORMS:
        assert dedup.title_key(title) == "ai engineer", title
        assert not dedup.titles_conflict("AI Engineer", title), title
        # Identical texts under the two titles merge again (they were split after HIR-776).
        stored = [dedup.Candidate(1, "Acme", "AI Engineer", JD)]
        match = dedup.find_match("Acme", title, JD, stored)
        assert match is not None and match.job_id == 1, title


def test_the_german_female_ending_is_ignored():
    for title in (
        "KI-Entwickler:in",
        "KI-Entwickler/in",
        "KI-Entwickler/-in",
        "KI-Entwickler*in",
        "KI-Entwickler_in",
        "KI-Entwickler(in)",
        "KI-Entwickler:innen",
    ):
        assert dedup.title_key(title) == "ki entwickler", title
        assert not dedup.titles_conflict("KI-Entwickler", title), title
        stored = [dedup.Candidate(1, "Acme", "KI-Entwickler", JD)]
        match = dedup.find_match("Acme", title, JD, stored)
        assert match is not None and match.job_id == 1, title


def test_words_that_look_like_a_gender_tag_are_kept():
    # Real words in a title must survive: a slash before a word starting "in", "in-house",
    # a level written with slashes, letters that are not the tag's.
    assert dedup.title_key("Data/Infra Engineer") == "data infra engineer"
    assert dedup.title_key("Engineer/In-house AI") == "engineer in house ai"
    assert dedup.title_key("Engineer (M/D)") == "engineer"  # unchanged from before HIR-889
    assert dedup.title_key("Engineer MDX") == "engineer mdx"
    assert dedup.title_key("AI Engineer (Berlin)") == "ai engineer berlin"
    assert dedup.title_key("Engineer d/m/w") == "engineer d m w"
    assert dedup.title_key("Planning in Berlin") == "planning in berlin"
    assert dedup.title_key("Gender Studies Researcher") == "gender studies researcher"


def test_werkstudent_working_student_and_werkstudentin_are_one_level():
    forms = (
        "Werkstudent AI Engineering",
        "Werkstudentin AI Engineering",
        "Working Student AI Engineering",
        "Working Students AI Engineering",
        "Werkstudent:in AI Engineering",
        "Werkstudent (m/w/d) AI Engineering",
    )
    for a in forms:
        for b in forms:
            assert not dedup.titles_conflict(a, b), (a, b)
    stored = [dedup.Candidate(1, "Acme", "Werkstudent AI Engineering (m/w/d)", JD)]
    match = dedup.find_match("Acme", "Working Student AI Engineering (gn)", JD, stored)
    assert match is not None and match.job_id == 1


def test_other_roles_are_still_kept_apart_after_hir_889():
    for a, b in (
        ("Werkstudent AI Engineering", "Senior AI Engineer"),
        ("Working Student AI Engineering", "Intern AI Engineering"),
        ("AI Engineer (gn)", "Senior AI Engineer (gn)"),
        ("AI Engineer (all gender)", "AI Scientist (all gender)"),
        ("AI Engineer m/w/d", "AI Engineer, Genomics m/w/d"),
        ("KI-Entwickler:in", "Senior KI-Entwickler:in"),
    ):
        assert dedup.titles_conflict(a, b), (a, b)
        stored = [dedup.Candidate(1, "Acme", a, JD)]
        assert dedup.find_match("Acme", b, JD, stored) is None, (a, b)


# --- HIR-1177: the title rules of HIR-967, HIR-889 and HIR-1090, tightened ----------------


def test_a_role_plus_a_field_specialism_stays_two_jobs():
    # Writing "GenAI" / "ML" out added the word "AI" / "Machine Learning" every such title
    # already has, so the added piece shared a word and the pair merged on alike texts.
    for kept, copy in (
        ("AI Engineer", "AI Engineer, GenAI"),
        ("AI Engineer", "AI Engineer, Generative AI"),
        ("Machine Learning Engineer", "Machine Learning Engineer, ML Platform"),
        ("Software Engineer, GenAI", "Software Engineer, AI Infrastructure & Tools"),
        ("Software Engineer, AI/ML", "Software Engineer, AI/NLP"),
        ("Software Engineer, AI/ML", "Software Engineer, AI/LLM"),
        ("Software Engineer, AI/LLM", "Software Engineer, AI/NLP"),
        (
            "Machine Learning Engineer (ML) - Healthcare & Life Sciences",
            "Machine Learning Engineer (ML) - Life Sciences",
        ),
    ):
        assert dedup.titles_conflict(kept, copy), (kept, copy)
        _stays_two_jobs("Acme", copy, kept)


def test_one_job_spelled_two_ways_is_still_one_job_after_hir_1177():
    fde = "Forward Deployed Engineer (FDE)"
    for kept, copy in (
        (f"{fde} - New York", f"{fde} - New York City"),
        (f"{fde} - San Francisco", f"{fde} - San Francisco Bay Area"),
        (f"{fde} - Public Sector", f"{fde} - The Public Sector"),
        (f"{fde} - Enterprise", f"{fde} - Enterprise Customers"),
        ("Working Student AI Engineering", "Working-Student AI Engineering Berlin"),
        ("Werkstudent AI Engineering", "Working-Student AI Engineering"),
        # Left as one on purpose: an AI role and the same role "AI/ML" read as one job.
        ("Software Engineer, AI", "Software Engineer, AI/ML"),
    ):
        assert not dedup.titles_conflict(kept, copy), (kept, copy)
        m = dedup.find_match("Acme", copy, JD, [dedup.Candidate(1, "Acme", kept, JD)])
        assert m is not None and m.job_id == 1, (kept, copy)


# A posting of 240 distinct words, so every three-word run in it is its own.
_LONG = " ".join(
    f"{w}{i}" for i in range(40) for w in ("build", "rag", "evals", "agents", "ship", "teams")
)


def test_a_short_copy_that_spells_the_title_another_way_finds_the_full_posting():
    # The snippet path asked for every title word as written, so "II" / "2" or "GenAI" /
    # "Generative AI" on a job site's short extract kept the copy a second job.
    short = " ".join(_LONG.split()[:110])
    assert dedup.similarity(short, _LONG) < dedup.THRESHOLD
    for kept, copy in (
        ("Software Engineer II", "Software Engineer 2"),
        ("Data Scientist, GenAI", "Data Scientist, Generative AI"),
    ):
        assert dedup.is_same_posting(copy, short, kept, _LONG), (kept, copy)
        assert dedup.is_same_posting(kept, _LONG, copy, short), (kept, copy)
    # Another role is still refused on the same texts.
    assert not dedup.is_same_posting("Software Engineer 3", short, "Software Engineer II", _LONG)


def test_a_recruiter_repost_that_writes_and_for_ampersand_is_one_job():
    from app.employer import is_recruiter_board

    assert is_recruiter_board("Clera")
    words = _LONG.split()
    # About a third of the wording kept: above the recruiter bar, below the general one.
    reworded = " ".join(words[:120] + [w + "x" for w in words[120:]])
    sim = dedup.similarity(reworded, _LONG)
    assert dedup.RECRUITER_SAME_TITLE <= sim < dedup.THRESHOLD, sim
    kept = dedup.Candidate(1, "Clera", "AI Engineer, Research and Product", _LONG)
    m = dedup.find_match("Clera", "AI Engineer, Research & Product", reworded, [kept])
    assert m is not None and m.job_id == 1
    # Still only under the same title.
    other = dedup.Candidate(1, "Clera", "AI Engineer, Research", _LONG)
    assert dedup.find_match("Clera", "AI Engineer, Research & Product", reworded, [other]) is None


def test_a_title_written_in_two_languages_is_still_one_job_after_hir_1177():
    # HIR-1177 review: the added piece is the same job named in the other language, not a
    # specialism, so the short copy whose text sits inside the long one is still one job.
    short = " ".join(_LONG.split()[:120])
    for kept, copy in (
        ("Werkstudent KI (m/w/d)", "Werkstudent KI / Working Student AI (m/w/d)"),
        ("AI Engineer (m/w/d)", "KI Engineer / AI Engineer (m/w/d)"),
        ("Software Engineer (m/w/d)", "Software Entwickler / Software Engineer (m/w/d)"),
        # Second review: job nouns beyond the short role list, and "-in" endings.
        ("KI Engineer (m/w/d)", "KI-Ingenieur / KI Engineer (m/w/d)"),
        ("Software Engineer (m/w/d)", "Software Entwicklerin / Software Engineer (m/w/d)"),
        ("Data Engineer (m/w/d)", "Data Engineer / Data Ingenieur (m/w/d)"),
        ("AI Specialist (m/w/d)", "KI Specialist / AI Specialist (m/w/d)"),
        (
            "Machine Learning Engineer (m/w/d)",
            "Machine Learning Ingenieur / Machine Learning Engineer (m/w/d)",
        ),
        # Third review: _ROLE_NOUNS words not in _JOB_NOUN ("Berater", "Designer") and their
        # "-in" endings stay job words in an added piece.
        ("Data Consultant (m/w/d)", "Data Consultant / Data Berater (m/w/d)"),
        ("Data Consultant (m/w/d)", "Data Consultant / Data Beraterin (m/w/d)"),
        ("KI Consultant (m/w/d)", "KI Berater / KI Consultant (m/w/d)"),
        ("UX Designer (m/w/d)", "UX Designerin / UX Designer (m/w/d)"),
    ):
        assert not dedup.titles_conflict(kept, copy), (kept, copy)
        assert dedup.is_same_posting(kept, short, copy, _LONG), (kept, copy)
        m = dedup.find_match("Acme", kept, short, [dedup.Candidate(1, "Acme", copy, _LONG)])
        assert m is not None and m.job_id == 1, (kept, copy)
    # The ticket's specialism pair still splits.
    assert dedup.titles_conflict(
        "Machine Learning Engineer", "Machine Learning Engineer, ML Platform"
    )


# --- retired copies require text agreement (HIR-1178) -----------------------------------


def test_retired_candidate_never_matches_on_title_alone():
    """A retired copy speaks for its kept job only when the texts agree (HIR-1178): an
    unrelated posting sharing the retired copy's exact title, or only a translated-twin
    title pair, must not be swallowed into the kept job."""
    unrelated = (
        "You will build internal accounting automation and reconciliation pipelines for finance "
        "teams across Europe, working with SQL, dbt, Airflow and ERP connectors in Munich."
    )
    active = [dedup.Candidate(1, "CFO Insights", "AI Engineer", JD)]
    retired = [dedup.Candidate(1, "CFO Insights", "AI Engineer", JD, retired=True)]
    assert dedup.find_match("CFO Insights", "AI Engineer", unrelated, active) is not None
    assert dedup.find_match("CFO Insights", "AI Engineer", unrelated, retired) is None
    # Translated-twin path is also title-only and must not fire through a retired copy.
    retired_en = [dedup.Candidate(76, "Cloover", "AI Specialist (on-site)", JD, retired=True)]
    assert dedup.find_match("Cloover", CLOOVER_DE_TITLE, CLOOVER_DE, retired_en) is None


def test_retired_candidate_still_matches_when_texts_agree():
    """A relisted posting whose text matches the retired copy still joins the kept job,
    flagged retired=True so ingest marks the new sighting folded (HIR-1111)."""
    retired = [dedup.Candidate(231, "Cloover", CLOOVER_DE_TITLE, CLOOVER_DE, retired=True)]
    match = dedup.find_match("Cloover", CLOOVER_DE_TITLE, CLOOVER_DE, retired)
    assert match is not None and match.job_id == 231 and match.retired is True

    # On an exact similarity tie, a live (non-retired) candidate wins over a retired copy.
    both = [
        dedup.Candidate(231, "Cloover", CLOOVER_DE_TITLE, CLOOVER_DE, retired=True),
        dedup.Candidate(231, "Cloover", CLOOVER_DE_TITLE, CLOOVER_DE, retired=False),
    ]
    tied = dedup.find_match("Cloover", CLOOVER_DE_TITLE, CLOOVER_DE, both)
    assert tied is not None and tied.job_id == 231 and tied.retired is False


# --- HIR-250: company-name spellings and doubled postings --------------------------------


def test_hir250_company_name_pairs_normalize_to_the_same_company():
    """Company names differing only in case, spacing, or legal/holding suffix share one key."""
    assert dedup.company_key("Zeta Global") == dedup.company_key("zetaglobal")
    assert dedup.company_key("Control Risks") == dedup.company_key(
        "Control Risks Group Holdings Ltd"
    )
    assert dedup.company_key("Control Risks") == dedup.company_key(
        "Control Risks Group Holdings Ltd."
    )
    assert dedup.company_key("Zeta") == dedup.company_key("Zeta Group Holdings")
    assert dedup.company_key("Botgenossen") == dedup.company_key("Botgenossen GmbH")
    assert dedup.company_key("Caspar Health") == dedup.company_key("Caspar Health GmbH")
    assert dedup.company_key("almedia") == dedup.company_key("Almedia")


def test_hir250_different_companies_do_not_collide():
    """Genuinely different companies (and aggregator names like Aimlroles) stay distinct."""
    assert dedup.company_key("Caspar Health") != dedup.company_key("Aimlroles")
    assert dedup.company_key("Zeta Global") != dedup.company_key("Zeta")
    assert dedup.company_key("Control Risks") != dedup.company_key("Control Systems")
    assert dedup.company_key("Group Health") != dedup.company_key("Health")
    assert dedup.company_key("Almedia") != dedup.company_key("Almedia Labs")
    # Same title and short/different text under genuinely different companies never merges.
    for company_a, company_b, title in (
        ("Zeta Global", "Zeta", "Senior Data Scientist, Data Cloud Acceleration"),
        ("Control Risks", "Control Systems", "AI Engineer"),
        ("Caspar Health", "Aimlroles", "Senior Backend AI Engineer"),
    ):
        cands = [dedup.Candidate(1, company_a, title, JD)]
        assert dedup.find_match(company_b, title, JD_OTHER, cands) is None, (company_a, company_b)


def test_hir250_doubled_postings_match_across_company_spellings():
    """Regression tests for the five pairs in HIR-250 (aggregator job 289 stays out of scope)."""
    # Zeta Global: 167 ("Zeta Global") and 357 ("zetaglobal").
    zeta_title = "Senior Data Scientist, Data Cloud Acceleration"
    m = dedup.find_match(
        "zetaglobal", zeta_title, JD_REPOST, [dedup.Candidate(167, "Zeta Global", zeta_title, JD)]
    )
    assert m is not None and m.job_id == 167

    # Control Risks: 813 ("Control Risks") and 908 ("Control Risks Group Holdings Ltd").
    m = dedup.find_match(
        "Control Risks Group Holdings Ltd",
        "AI Engineer",
        JD_REPOST,
        [dedup.Candidate(813, "Control Risks", "AI Engineer", JD)],
    )
    assert m is not None and m.job_id == 813

    # Botgenossen: 378 and 799, slightly different titles.
    m = dedup.find_match(
        "Botgenossen GmbH",
        "KI Entwickler / AI Engineer deutschlandweit remote",
        JD_REPOST,
        [
            dedup.Candidate(
                378, "Botgenossen", "KI Entwickler / AI Engineer (m/w/d) deutschlandweit remote", JD
            )
        ],
    )
    assert m is not None and m.job_id == 378

    # Caspar Health: 228 and 293 (aggregator 289 "Aimlroles" stays out of scope).
    caspar_title = "Senior Backend AI Engineer"
    caspar_kept = [dedup.Candidate(228, "Caspar Health", caspar_title, JD)]
    m = dedup.find_match("Caspar Health GmbH", caspar_title, JD_REPOST, caspar_kept)
    assert m is not None and m.job_id == 228
    assert dedup.find_match("Aimlroles", caspar_title, JD, caspar_kept) is None

    # Almedia (Nov 25): 75 ("almedia") and 1884 ("Almedia").
    almedia_title = "Junior Engineer (Typescript / Python / DevOps / AI)"
    m = dedup.find_match(
        "Almedia", almedia_title, JD_REPOST, [dedup.Candidate(75, "almedia", almedia_title, JD)]
    )
    assert m is not None and m.job_id == 75


# --- HIR-991: Aleph Alpha board and Senior vs non-Senior separation ----------------------


def _text_with_97_similarity() -> tuple[str, str]:
    """Two postings >= MIN_CONTAINED shingles whose Jaccard similarity is ~0.97."""
    words = _LONG.split()
    edited = words[:120] + ["seniorvariant"] + words[121:]
    a, b = " ".join(words), " ".join(edited)
    sim = dedup.similarity(a, b)
    assert 0.96 <= sim <= 0.98, sim
    assert len(dedup.shingles(a)) >= dedup.MIN_CONTAINED
    return a, b


def test_hir991_aleph_alpha_non_senior_and_senior_stay_two_jobs_at_97_percent_similarity():
    non_senior = "AI R&D Engineer – Model Training"
    senior = "Senior AI R&D Engineer – Model Training"
    text_a, text_b = _text_with_97_similarity()

    assert dedup.titles_conflict(non_senior, senior)
    assert not dedup.is_same_posting(non_senior, text_a, senior, text_b)
    assert not dedup.is_same_posting(senior, text_b, non_senior, text_a)
    assert not dedup.is_repost_elsewhere(non_senior, text_a, senior, text_b)
    assert not dedup.is_repost_elsewhere(senior, text_b, non_senior, text_a)

    # Same company (including legal-suffix variant) stays two jobs.
    for stored_company in ("Aleph Alpha", "Aleph Alpha GmbH"):
        kept = [dedup.Candidate(809, stored_company, senior, text_b)]
        assert dedup.find_match("Aleph Alpha", non_senior, text_a, kept) is None
        kept_ns = [dedup.Candidate(810, "Aleph Alpha", non_senior, text_a)]
        assert dedup.find_match(stored_company, senior, text_b, kept_ns) is None

    # Cross-company / aggregator copy (different company_key) also stays two jobs.
    for other_company in ("Aleph Alpha Research", "The Briefed"):
        assert dedup.company_key("Aleph Alpha") != dedup.company_key(other_company)
        kept = [dedup.Candidate(809, other_company, senior, text_b)]
        assert dedup.find_match("Aleph Alpha", non_senior, text_a, kept) is None
        kept_ns = [dedup.Candidate(810, "Aleph Alpha", non_senior, text_a)]
        assert dedup.find_match(other_company, senior, text_b, kept_ns) is None


def test_hir1304_taktile_forward_deployed_engineer_non_senior_and_senior_do_not_merge():
    non_senior = "Forward Deployed Engineer"
    senior = "Senior Forward Deployed Engineer"
    text_a, text_b = _text_with_97_similarity()

    assert dedup.titles_conflict(non_senior, senior)
    assert not dedup.is_same_posting(non_senior, text_a, senior, text_b)
    assert not dedup.is_same_posting(senior, text_b, non_senior, text_a)
    assert not dedup.is_repost_elsewhere(non_senior, text_a, senior, text_b)
    assert not dedup.is_repost_elsewhere(senior, text_b, non_senior, text_a)

    kept_senior = [dedup.Candidate(3425, "Taktile", senior, text_b)]
    assert dedup.find_match("Taktile", non_senior, text_a, kept_senior) is None
    kept_non_senior = [dedup.Candidate(3426, "Taktile", non_senior, text_a)]
    assert dedup.find_match("Taktile", senior, text_b, kept_non_senior) is None


def test_hir991_different_seniority_levels_never_merge_at_97_percent_similarity():
    text_a, text_b = _text_with_97_similarity()
    base = "AI R&D Engineer – Model Training"
    for leveled in (
        f"Senior {base}",
        f"Lead {base}",
        f"Staff {base}",
        f"Principal {base}",
        f"Junior {base}",
        f"Intern {base}",
        "AI R&D Engineer II – Model Training",
    ):
        # Same company
        assert (
            dedup.find_match(
                "Aleph Alpha", base, text_a, [dedup.Candidate(1, "Aleph Alpha", leveled, text_b)]
            )
            is None
        )
        # Cross-company
        assert (
            dedup.find_match(
                "Aleph Alpha", base, text_a, [dedup.Candidate(1, "The Briefed", leveled, text_b)]
            )
            is None
        )


def test_hir991_legitimate_same_level_reposts_still_merge():
    text_a, text_b = _text_with_97_similarity()
    non_senior = "AI R&D Engineer – Model Training"
    senior = "Senior AI R&D Engineer – Model Training"

    # Identical role at same company merges.
    m = dedup.find_match(
        "Aleph Alpha", non_senior, text_a, [dedup.Candidate(1, "Aleph Alpha", non_senior, text_b)]
    )
    assert m is not None and m.job_id == 1

    # Gender tag / dash variant at same company merges.
    m = dedup.find_match(
        "Aleph Alpha",
        "AI R&D Engineer - Model Training (m/w/d)",
        text_a,
        [dedup.Candidate(1, "Aleph Alpha", non_senior, text_b)],
    )
    assert m is not None and m.job_id == 1

    # Sr. vs Senior at same company merges.
    m = dedup.find_match(
        "Aleph Alpha",
        "Sr. AI R&D Engineer – Model Training",
        text_a,
        [dedup.Candidate(2, "Aleph Alpha", senior, text_b)],
    )
    assert m is not None and m.job_id == 2

    # Same-level cross-company aggregator repost with a city tag still merges.
    for title in (non_senior, senior):
        m = dedup.find_match(
            "Aleph Alpha",
            title,
            text_a,
            [dedup.Candidate(3, "The Briefed", f"{title} (Berlin)", text_b)],
        )
        assert m is not None and m.job_id == 3, title


def test_hir991_aleph_alpha_feed_entry_and_ingest_separation(tmp_path):
    from app import db, ingest
    from app.sources import Posting

    feeds_path = pathlib.Path(__file__).resolve().parent.parent / "config" / "feeds.json"
    feeds = json.loads(feeds_path.read_text(encoding="utf-8"))["feeds"]
    assert {
        "type": "ashby",
        "enabled": True,
        "token": "AlephAlpha",
        "company": "Aleph Alpha",
    } in feeds

    text_a, text_b = _text_with_97_similarity()
    for title in (
        "AI R&D Engineer – Model Training",
        "Senior AI R&D Engineer – Model Training",
        "AI Researcher – Pre-training",
    ):
        p = Posting(
            "ashby",
            "id-1",
            "https://jobs.ashbyhq.com/AlephAlpha/id-1",
            "Aleph Alpha",
            title,
            "Berlin",
            text_a,
        )
        assert list(ingest.stops(p)) == [], title

    conn = db.connect(tmp_path / "hir991.db")
    db.migrate(conn)
    senior_posting = Posting(
        "jsearch",
        "agg-senior-1",
        "https://jobs.ashbyhq.com/AlephAlpha/senior-id",
        "Aleph Alpha",
        "Senior AI R&D Engineer – Model Training",
        "Berlin",
        text_b,
    )
    non_senior_posting = Posting(
        "ashby",
        "0ed0c9ef-8e9f-4161-80e6-55fc95c93736",
        "https://jobs.ashbyhq.com/AlephAlpha/0ed0c9ef-8e9f-4161-80e6-55fc95c93736",
        "Aleph Alpha",
        "AI R&D Engineer – Model Training",
        "Berlin",
        text_a,
    )
    first = ingest.ingest_one(conn, senior_posting)
    second = ingest.ingest_one(conn, non_senior_posting)
    assert first.kind == "new" and second.kind == "new"
    assert first.job_id != second.job_id

    # Cross-company aggregator copy of Senior also stays separate from Ashby non-Senior.
    conn2 = db.connect(tmp_path / "hir991_cross.db")
    db.migrate(conn2)
    agg_senior = Posting(
        "jsearch",
        "agg-senior-2",
        "https://example.com/senior-id",
        "The Briefed",
        "Senior AI R&D Engineer – Model Training",
        "Berlin",
        text_b,
    )
    first2 = ingest.ingest_one(conn2, agg_senior)
    second2 = ingest.ingest_one(conn2, non_senior_posting)
    assert first2.kind == "new" and second2.kind == "new"
    assert first2.job_id != second2.job_id


def test_hir1079_freelance_vs_permanent_does_not_merge_on_title_alone():
    text_perm = "Permanent role building search and ranking systems in Python and PyTorch."
    text_free = "Short-term contract creating customer support agents and RAG workflows."
    cand_perm = dedup.Candidate(1, "Acme", "AI Engineer", text_perm, freelance=False)
    cand_free = dedup.Candidate(2, "Acme", "AI Engineer", text_free, freelance=True)

    # Different contract + unrelated text: no match in either direction.
    assert dedup.find_match("Acme", "AI Engineer", text_free, [cand_perm], freelance=True) is None
    assert dedup.find_match("Acme", "AI Engineer", text_perm, [cand_free], freelance=False) is None

    # Same contract (both freelance): exact-title match still applies.
    m = dedup.find_match("Acme", "AI Engineer", text_perm, [cand_free], freelance=True)
    assert m is not None and m.job_id == 2

    # Different contract + identical text: still merges on text similarity.
    m_same = dedup.find_match("Acme", "AI Engineer", text_perm, [cand_perm], freelance=True)
    assert m_same is not None and m_same.job_id == 1

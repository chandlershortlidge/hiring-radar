"""Title tidying (HIR-540): what a board wraps around a job title is not stored with it.

One test per pattern the ticket names, each on a title seen live (job id in the comment)."""

import pytest
from hypothesis import given, settings, strategies as st

from app import db, geo
from app.dedup import title_key
from app.ingest import family_of, ingest_one
from app.repair import repair_titles
from app.sources import Posting
from app.titles import clean_title, stored_title


@pytest.mark.parametrize(
    "raw, clean",
    [
        # zero-width characters and odd spaces
        ("Senior  AI Engineer", "Senior AI Engineer"),  # 2941, 2851
        ("ML​ Engineer", "ML Engineer"),
        # learn4good: ";" in place of "(", the lost "(" of a leading level, U+200B in the marker
        (
            "Junior) Machine Learning Engineer; m​/w​/d",
            "(Junior) Machine Learning Engineer (m/w/d)",
        ),  # 2821
        ("Senior) AI Engineer; m/f/d Remote", "(Senior) AI Engineer (m/f/d)"),  # 713
        (
            "Junior) Machine Learning Engineer; m/w/d; System Engineering/Admin, Anwendungsentwicklung,"
            " Ingenieur",
            "(Junior) Machine Learning Engineer (m/w/d)",
        ),  # 2959
        # a board's own words
        ("Senior AI Engineer · View role", "Senior AI Engineer"),  # 2138
        ("Senior AI Engineer | Jobs at", "Senior AI Engineer"),  # 705
        (
            "Machine Learning Engineer IMC Trading · , Netherlands 6 hours ago",
            "Machine Learning Engineer IMC Trading",
        ),  # 2977
        ("AI/ML Engineer arbeitnow Melotech", "AI/ML Engineer"),  # 2241
        # salary
        ("Applied AI Engineer | up to €180k", "Applied AI Engineer"),  # 2245
        ("Machine Learning Engineer - Up To €70.000 A Year", "Machine Learning Engineer"),  # 2842
        ("Data Scientist - €63.000 - €90.000 A Year", "Data Scientist"),  # 2973
        (
            "ML Engineer, Generative AI Adobe $120.7k - $228.6k/year - San Jose, CA Interested[...]",
            "ML Engineer, Generative AI Adobe",
        ),  # 2922
        # place, salary and work mode together, and each alone
        (
            "Founding AI Engineer | New York | $160k-$220k base + equity",
            "Founding AI Engineer",
        ),  # 2745
        ("AI Engineer — Remote-Friendly with Equity", "AI Engineer"),  # 2840
        ("Data Scientist (Hybrid UK)", "Data Scientist"),  # 2834
        ("ML Engineer | Hamburg", "ML Engineer"),  # 2814
        ("Research Engineer - NYC / - SF", "Research Engineer"),  # OpenAI
        ("AI Engineer (Only W2)", "AI Engineer"),  # 2865
        # requisition ids
        ("AI Engineer - 79836", "AI Engineer"),  # 2229
        ("Machine Learning Engineer IRC308975", "Machine Learning Engineer"),  # 1745
        ("AI Platform Engineer Job ID: A140436", "AI Platform Engineer"),  # 2116
        ("#15056 AI Plattform Engineer", "AI Plattform Engineer"),  # 2949
        # an unclosed bracket is closed
        ("Data Engineer (Detachering", "Data Engineer (Detachering)"),  # 2976
    ],
)
def test_junk_is_removed(raw, clean):
    assert clean_title(raw) == clean


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer - NLP",
        "Machine Learning Engineer - Ads",
        "GenAI Engineer - LLM / RAG",
        "AI Engineer - Team Lead",
        "Senior AI Engineer (m/w/d)",
        "Remote Sensing ML Engineer",
        "Hybrid Cloud ML Engineer",
        "AI-Engineer",
        "Research Scientist, Post-Training",
    ],
)
def test_a_real_title_is_left_alone(title):
    assert clean_title(title) == title


def test_the_first_piece_is_never_dropped():
    assert clean_title("Berlin") == "Berlin"
    assert clean_title("Remote | Berlin") == "Remote"


@settings(max_examples=300, deadline=None)
@given(
    st.text(
        alphabet=st.sampled_from(list("aAeE (m/w/d);·|-—€$0123456789kRemoteBerlin​")), max_size=60
    )
)
def test_tidying_is_idempotent_and_never_empties_a_title(raw):
    once = clean_title(raw)
    assert clean_title(once) == once
    if raw.strip(" ​"):
        assert once.strip()


# HIR-592: shapes the first tidy-up missed, on the titles the 2026-12-03 audit found. Only the
# junk part of each was recorded, so the job words in front are stand-ins.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # a requisition id glued to a work mode                                                # 2990
        ("Machine Learning Engineer HybridJob ID: 5566", None, "Machine Learning Engineer"),
        # "at <Company> <City>, <State>"                                                       # 3018
        (
            "Machine Learning Engineer at Acme Technology Services LLC Seattle, WA",
            None,
            "Machine Learning Engineer",
        ),
        ("AI Engineer at Acme San Francisco, CA", None, "AI Engineer"),
        # ";" for "(" with a marker spelling the first rule did not know                       # 3020
        ("Senior) AI Engineer; m/w/div", None, "(Senior) AI Engineer (m/w/div)"),
        ("Junior) Data Scientist; gn", None, "(Junior) Data Scientist (gn)"),
        # the stored employer repeated after a dash, with or without its place and legal form  # 3070
        (
            "Systems Engineer Physical AI Systems (m/w/d) - CADFEM Germany GmbH",
            "CADFEM Germany GmbH",
            "Systems Engineer Physical AI Systems (m/w/d)",
        ),
        (
            "Systems Engineer Physical AI Systems (m/w/d) - CADFEM Germany GmbH",
            "CADFEM",
            "Systems Engineer Physical AI Systems (m/w/d)",
        ),
        # a trailing ", <city>"                                                                # 3071
        ("AI/ML Engineer, Berlin", None, "AI/ML Engineer"),
    ],
)
def test_hir_592_shapes_are_removed(raw, company, clean):
    assert clean_title(raw, company=company) == clean


@pytest.mark.parametrize(
    "title, company",
    [
        ("Head of AI at Scale", None),  # " at " with no place after it
        ("Software Engineer, Machine Learning", None),  # a comma subtitle, not a place
        ("AI Engineer - Ads", "Acme"),  # a subtitle that is not the employer
        ("AI Engineer - Acme Robotics", "Acme"),  # more than the employer's name
        ("Systems Engineer - CADFEM Germany GmbH", None),  # no stored employer to compare with
    ],
)
def test_hir_592_real_titles_stay(title, company):
    assert clean_title(title, company=company) == title


# HIR-580: shapes the 2026-12-04 audit found in stored titles. Only the junk part of each
# was recorded, so the job words in front are stand-ins.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        ("Senior ML Engineer; opens tab", None, "Senior ML Engineer"),  # 2099
        ("AI Engineer (opens in a new window)", None, "AI Engineer"),  # 2099
        ('"Senior AI Engineer"', None, "Senior AI Engineer"),  # 3179
        ("“Applied AI Engineer”", None, "Applied AI Engineer"),  # 3179
        ("Machine Learning Engineer in Austin, TX", None, "Machine Learning Engineer"),  # 3136
        ("AI Engineer in San Francisco", None, "AI Engineer"),  # 3149
        ("AI Engineer at Acme, Berlin", "Acme GmbH", "AI Engineer"),  # 3180
        ("ML Engineer #15056", None, "ML Engineer"),  # 2949, 919, 843
        ("AI Engineer Job ID- 4111", None, "AI Engineer"),  # 2104
        ("Senior  AI   Engineer", None, "Senior AI Engineer"),  # 1715
    ],
)
def test_hir_580_shapes_are_removed(raw, company, clean):
    assert clean_title(raw, company=company) == clean


@pytest.mark.parametrize(
    "title, company",
    [
        ("Data Scientist in Machine Learning", None),  # "in" a field, not a place
        ("Software Engineer in Test", None),
        ("Research Scientist in Berlin AI Lab", None),  # a place followed by more words
        ("AI Engineer at Acme", None),  # no stored employer to compare with
        ('Engineer, "Agents" team', None),  # quotes inside, not around
    ],
)
def test_hir_580_real_titles_stay(title, company):
    assert clean_title(title, company=company) == title


# HIR-702: shapes the 2026-12-08 audit found on new jobs; each is the live stored title.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # a slogan after the title
        ("Senior GenAI Engineer | Build AI That Ships", None, "Senior GenAI Engineer"),  # 3595
        (
            "Forward-Deployed AI Engineer | Build AI That Works in the Real World",
            None,
            "Forward-Deployed AI Engineer",
        ),  # 3597
        (
            "Applied AI/ML Scientist III — Power the Future of Travel",
            "Expedia, Inc.",
            "Applied AI/ML Scientist III",
        ),  # 3554
        (
            "Graduate AI Agent Engineer — Build Self-Evolving Systems",
            "TikTok Inc.",
            "Graduate AI Agent Engineer",
        ),  # 3549
        # a slogan in Dutch, then the board's count of openings
        (
            "AI Engineer | jij bouwt de AI in onze toepassingen | 5 vacatures",
            "Omoda Brands",
            "AI Engineer",
        ),  # 3599
        ("Data Engineer - 3 positions", None, "Data Engineer"),
        # ";" where the board lost a "("
        (
            "Machine Learning Engineer; Clinical AI",
            "GP Triage",
            "Machine Learning Engineer (Clinical AI)",
        ),  # 3581
        ("Software Dev Engineer; ML", "Amazon.com Inc.", "Software Dev Engineer (ML)"),  # 3445
        # the employer's name in front, and a stray "*" after the gender marker
        (
            "GISA GmbH: AI Platform Architect (m/w/d)*",
            "GISA GmbH",
            "AI Platform Architect (m/w/d)",
        ),  # 3440
        # place, work mode and an "about" salary
        (
            "Senior AI Engineer - London (Hybrid) - c£95K",
            "Nigel Frank International",
            "Senior AI Engineer",
        ),  # 2001
        # place and contract length
        (
            "Automation Engineer - AI | Onsite in Austin, TX | 6+ Months",
            None,
            "Automation Engineer - AI",
        ),  # 3143
        (
            "Agentforce Architects & AI Engineers - 100% remote, ASAP, 12+ months",
            None,
            "Agentforce Architects & AI Engineers",
        ),  # 1120
    ],
)
def test_hir_702_shapes_are_removed(raw, company, clean):
    assert clean_title(raw, company=company) == clean


# HIR-702 follow-up: the five wrong lines in the stored-title repair dry run of 2026-12-08.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # a subtitle after the gender marker is the role's own, not the board's category list
        (
            "Senior) Consultant; w/m/d; ML Engineering & MLOps",
            None,
            "(Senior) Consultant (w/m/d) - ML Engineering & MLOps",
        ),  # 138
        # a ";" for "(" in the middle of the title, closed by a ")" later on
        (
            "AI Application Engineer – AI Products; LLM & RAG); m/f/d",
            None,
            "AI Application Engineer – AI Products (LLM & RAG) (m/f/d)",
        ),  # 291
        (
            "AI Application Engineer – AI Products; LLM & RAG); m/f/d",
            "Acme GmbH",
            "AI Application Engineer – AI Products (LLM & RAG) (m/f/d)",
        ),  # 327
        # a level in front lost its ")": close it there, not at the end of the title
        (
            "(Senior/Junior AI Inference Reliability Engineer, Compute Infra",
            None,
            "(Senior/Junior) AI Inference Reliability Engineer, Compute Infra",
        ),  # 669
        # "Est." before the salary, and the employer glued on in front of it
        (
            "Senior/Lead Machine Learning Engineer Flohealth Est. £125,000 - £188,000 London"
            " Engineering Machine Learning London a day ago",
            "Flo Health",
            "Senior/Lead Machine Learning Engineer",
        ),  # 2737
    ],
)
def test_hir_702_repair_dry_run_lines_are_right(raw, company, clean):
    assert clean_title(raw, company=company) == clean


# HIR-702 review: the subtitle kept after the gender marker (job 138) must not keep a place,
# a work mode, a board badge or a "where" phrase. Stored titles as they are, U+200B included;
# the expected title is the 2026-12-08 dry run's.
@pytest.mark.parametrize(
    "raw, clean",
    [
        ("Senior AI Engineer; m​/w​/d; Dresden oder remote", "Senior AI Engineer (m/w/d)"),  # 714
        (
            "Senior AI Architect - Quality Engineering; m​/w​/d) Dresden oder remote",
            "Senior AI Architect - Quality Engineering (m/w/d)",
        ),  # 380
        (
            "Senior AI Engineer; m​/f​/d) in B2B SaaS AI Startup",
            "Senior AI Engineer (m/f/d)",
        ),  # 776
        (
            "Principal Machine Learning Engineer - Applied AI & LLMs; x​/f​/m) Neu",
            "Principal Machine Learning Engineer - Applied AI & LLMs (x/f/m)",
        ),  # 873
        # the stored forms of 138 and 327, with the zero-width spaces and the arbeitnow tail
        (
            "Senior) Consultant; w​/m​/d; ML Engineering & MLOps",
            "(Senior) Consultant (w/m/d) - ML Engineering & MLOps",
        ),  # 138
        (
            "AI Application Engineer – AI Products; LLM & RAG); m​/f​/d) arbeitnow"
            " Machine Learning Reply",
            "AI Application Engineer – AI Products (LLM & RAG) (m/f/d)",
        ),  # 327
    ],
)
def test_hir_702_text_after_the_gender_marker_is_kept_only_as_a_subtitle(raw, clean):
    assert clean_title(raw) == clean


@pytest.mark.parametrize(
    "title, company",
    [
        ("ML Engineer | NLP", None),  # a short subtitle after "|"
        ("Senior ML Engineer — Recommendations", None),
        ("Senior Engineer — Build Systems & Tooling", None),  # "Build Systems" is an area
        ("ML Engineer — Power Systems Optimization", None),  # "Power" as a noun
        ("Senior Data Scientist: Ads Ranking", None),  # not the employer before the ":"
        ("Acme: AI Engineer", None),  # no stored employer to compare with
        ("Research Scientist, Post-Training", None),
    ],
)
def test_hir_702_real_titles_stay(title, company):
    assert clean_title(title, company=company) == title


# HIR-720: shapes the 2026-12-09 audit found; each is the live stored title and employer.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # a board's own label in front, with the gender marker it made up for a US job
        (
            'Cleaned original title: "Machine Learning Engineer (m/w/d)"',
            "Capital One",
            "Machine Learning Engineer",
        ),  # 3661
        # a scrape row ending in "time ago": the title stops at the employer's name
        (
            "Machine Learning Engineer, Memory Epic Games London,England,United Kingdom Engineering"
            " Machine Learning AI London,England,United Kingdom a day ago",
            "Epic Games",
            "Machine Learning Engineer, Memory",
        ),  # 3705
        (
            "Senior/Lead Machine Learning Engineer Flohealth Est. £125,000 - £188,000 London"
            " Engineering Machine Learning London a day ago",
            "Flo Health",
            "Senior/Lead Machine Learning Engineer",
        ),  # 2737
        (
            "Machine Learning Engineer IMC Trading · , Netherlands 6 hours ago",
            "IMC",
            "Machine Learning Engineer",
        ),  # 2977
        # a scrape row opening with badge, employer and "time ago": the title follows the time
        (
            "CO Coinflow Financial Services 4 months ago Machine Learning Engineer",
            "Coinflow",
            "Machine Learning Engineer",
        ),  # 1742
        (
            "P Open role · via a16z Speedrun 3d ago Staff Machine Learning Engineer (Research"
            " Scientist)",
            "via JoinStartup",
            "Staff Machine Learning Engineer (Research Scientist)",
        ),  # 3263
        # TikTok's "<City> Regular R&D Job ID: …", and its "- USDS" unit label
        (
            "Senior Software Engineer, Data Platform AI Tooling San Jose Regular R&D Job ID: A140436",
            "TikTok Economic Impact",
            "Senior Software Engineer, Data Platform AI Tooling",
        ),  # 2116
        (
            "Machine Learning Engineer, Ads Pangle - USDS Seattle Regular R&D Job ID: A68589",
            "TikTok USDS Joint Venture LLC",
            "Machine Learning Engineer, Ads Pangle",
        ),  # 2906
        # "Full Time" with the work mode glued to the job id
        ("AI Engineer, VP – Full Time – HybridJob ID: 5566", "Benchmark IT", "AI Engineer, VP"),
        # 2990
        # a German board's category list after the gender marker
        (
            "AI Engineer / KI-Entwickler – LLM & RAG (m/w/d) - Anwendungsentwicklung, Ingenieurwesen",
            "PTA",
            "AI Engineer / KI-Entwickler – LLM & RAG (m/w/d)",
        ),  # 3698
        (
            "(Junior) Data Scientist / AI Engineer (m/w/d) - Datenbankentwicklung/BI, Ingenieur",
            "Reply Deutschland SE",
            "(Junior) Data Scientist / AI Engineer (m/w/d)",
        ),  # 928
        (
            "Junior Graph AI Engineer (m/w/d) - Anwendungsentwicklung, Ingenieur",
            "Reply Deutschland SE",
            "Junior Graph AI Engineer (m/w/d)",
        ),  # 871
        # the Dutch "Word " ("become") in front
        ("Word AI Solutions Engineering Analyst", "Will Werk", "AI Solutions Engineering Analyst"),
        # 3706
        # who may apply, and preferred places
        (
            "AI/ML Engineer-Only consultants local to Austin TX",
            "Conquest Consulting",
            "AI/ML Engineer",
        ),  # 3640
        (
            "Lead AI/ML Engineer - Minneapolis or Chicago Preferred, Remote Considered",
            "Ent Digital Experience",
            "Lead AI/ML Engineer",
        ),  # 3659
        # the city of "Berlin, Germany" left glued once the country went
        ("AI Engineer Berlin, Germany (Hybrid) · View role", "Point11", "AI Engineer"),  # 2138
        # a recruiter or a job board after a dash
        (
            "Lead AI Engineer - Boutique Hedge Fund - Selby Jennings",
            "via eFinancialCareers",
            "Lead AI Engineer - Boutique Hedge Fund",
        ),  # 1762
        ("AI Platform Engineer - Jobbird.com", "via Jobster", "AI Platform Engineer"),  # 2621
        (
            "Senior Backend Engineer Java  Series B AI start-up - Orbis Consultants London",
            "via eFinancialCareers",
            "Senior Backend Engineer Java Series B AI start-up",
        ),  # 2263
        # a title in capitals gets ordinary capitals; acronyms and the gender marker as usual
        (
            "JUNIOR AI / CLOUD ENGINEER (M/F/D) – GRADUATES WELCOME!",
            "REPLY",
            "Junior AI / Cloud Engineer (m/f/d) – Graduates Welcome!",
        ),  # 3442
        (
            "AI ENGINEER – GENERATIVE AI & SOLUTIONS",
            "Reply",
            "AI Engineer – Generative AI & Solutions",
        ),  # 2641
        ("SENIOR LLM ENGINEER - GENAI & MLOPS", None, "Senior LLM Engineer - GenAI & MLOps"),
        (
            "KI-ENTWICKLER FÜR SPRACHMODELLE (W/M/D)",
            None,
            "KI-Entwickler für Sprachmodelle (w/m/d)",
        ),
    ],
)
def test_hir_720_shapes_are_removed(raw, company, clean):
    assert clean_title(raw, company=company) == clean


@pytest.mark.parametrize(
    "title, company",
    [
        # titles that are already right stay exactly as they are
        ("Machine Learning Engineer", "IMC"),
        ("AI Engineer - NLP", None),
        ("Senior AI Engineer (m/w/d)", "Acme"),
        ("AI Engineer - Data Science", None),  # one category-like word is a subtitle
        ("AI Engineer / KI-Entwickler – LLM & RAG (m/w/d)", "PTA"),
        ("Software Engineer, Machine Learning", None),  # a comma subtitle, no place
        ("Word Embedding Researcher", None),  # "Word" as the English word
        ("Machine Learning Engineer, Chicago Team", None),  # a place inside a subtitle
        ("NLP Engineer (LLM, RAG)", None),  # capitals, but too short to be a shouted title
        ("AI/ML Engineer (Python Preferred)", None),  # "Preferred" after a skill stays
        ("ML Engineer - Python only", None),  # "only" without "local to"
        ("Machine Learning Engineer, Epic Games Store", "Epic Games"),  # no "time ago": no cut
        ("Data Engineer - Selby Jennings Analytics Team", None),  # more than the recruiter
    ],
)
def test_hir_720_real_titles_stay(title, company):
    assert clean_title(title, company=company) == title


@pytest.mark.parametrize(
    "title, company",
    [
        # a "*" right after the job noun is the German gender star, not a footnote mark
        ("Data Engineer* / Machine Learning Engineer*", "inovex GmbH"),  # 127
        ("Senior Data Engineer* / Machine Learning Engineer*", "inovex GmbH"),  # 134
        ("Entwickler*in KI", None),  # a star inside a word was never touched
        # the "(all" learn4good lost is already back: nothing more to do
        ("Senior Backend & AI Engineer (all identities)", "Aimlroles"),
    ],
)
def test_hir_720_follow_up_titles_stay(title, company):
    assert clean_title(title, company=company) == title


@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # a footnote "*" after the gender marker still goes
        ("AI Engineering Lead (m/w/d)*", None, "AI Engineering Lead (m/w/d)"),  # 2619
        ("GISA GmbH: AI Platform Architect (m/w/d)*", "GISA GmbH", "AI Platform Architect (m/w/d)"),
        ("ML Engineer *", None, "ML Engineer"),  # a star after a space is no gender star
        ("* AI Engineer", None, "AI Engineer"),  # nor one in front
        # learn4good wrote "(all identities)" as "; identities" (job 289)
        (
            "Senior Backend & AI Engineer; identities",
            "Aimlroles",
            "Senior Backend & AI Engineer (all identities)",
        ),  # 289
        ("ML Engineer; genders", None, "ML Engineer (all genders)"),
        ("ML Engineer; Clinical AI", None, "ML Engineer (Clinical AI)"),  # other pieces as before
    ],
)
def test_hir_720_follow_up_shapes(raw, company, clean):
    assert clean_title(raw, company=company) == clean


def test_hir_720_a_clean_title_is_stored_without_reading_the_posting(monkeypatch):
    # Where a posting is placed reads its whole text; worked out for every stored title, most
    # of them already clean, it made the title repair outlast the workflow's 17 minutes.
    def placed(*_):
        raise AssertionError("placed a posting whose title does not change")

    monkeypatch.setattr("app.titles._placed", placed)
    assert stored_title("Berlin", "Machine Learning Engineer", JD, "Acme") == (
        "Machine Learning Engineer"
    )


def test_hir_720_repair_places_only_the_titles_it_changes(conn, monkeypatch):
    for title in ("Senior AI Engineer", "ML Engineer (m/w/d)", "AI Engineer · View role"):
        conn.execute(
            "INSERT INTO job (company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES ('Acme', ?, 'x', 'Berlin', 'Berlin', ?,"
            " 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (title, JD),
        )
    import app.titles as titles_mod

    real, seen = titles_mod._placed, []

    def counting(location_raw, title, text, urls):
        seen.append(title)
        return real(location_raw, title, text, urls)

    monkeypatch.setattr(titles_mod, "_placed", counting)
    assert [l.new for l in repair_titles(conn)] == ["AI Engineer"]
    assert set(seen) == {"AI Engineer · View role", "AI Engineer"}


def test_ingest_drops_the_employer_suffix_and_the_city(conn):
    a = ingest_one(
        conn,
        Posting(
            "join",
            "70",
            "https://x/70",
            "CADFEM Germany GmbH",
            "Systems Engineer Physical AI Systems (m/w/d) - CADFEM Germany GmbH",
            "Berlin, Germany",
            JD,
        ),
        when="2026-12-03T00:00:00Z",
    )
    b = ingest_one(
        conn,
        Posting(
            "jsearch",
            "71",
            "https://x/71",
            "Air Apps",
            "AI/ML Engineer, Berlin",
            "Berlin, Germany",
            JD,
        ),
        when="2026-12-03T00:00:00Z",
    )
    titles_ = [
        conn.execute("SELECT title FROM job WHERE id=?", (s.job_id,)).fetchone()["title"]
        for s in (a, b)
    ]
    assert titles_ == ["Systems Engineer Physical AI Systems (m/w/d)", "AI/ML Engineer"]


def test_repair_titles_reads_the_stored_employer(conn):
    conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, family,"
        " first_seen, last_seen) VALUES ('CADFEM', 'Systems Engineer (m/w/d) - CADFEM Germany GmbH',"
        " 'x', NULL, 'Germany', ?, 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (JD,),
    )
    assert [l.new for l in repair_titles(conn)] == ["Systems Engineer (m/w/d)"]


def test_a_title_that_keeps_a_remote_job_out_of_the_eu_keeps_its_tail():
    # The title is what says this remote job is US-only (HIR-455): dropping "USA" would put
    # it in Remote (EU) on the next re-read of the stored row.
    raw = "Software Engineer, Machine Learning - Remote - USA | $150k"
    assert (
        stored_title("Remote", raw, "Build models.")
        == "Software Engineer, Machine Learning - Remote - USA"
    )


def test_a_title_that_is_the_only_sign_of_remote_keeps_it():
    # No location line: the title's "Remote" is what places the job in Remote (EU).
    assert (
        stored_title(None, "ML Engineer - Remote | View role", "Build models.")
        == "ML Engineer - Remote"
    )
    # A location city the text names wins over the title's "Remote", so the tail goes. (A
    # city the text never names gives way to the remote title since HIR-650.)
    assert (
        stored_title("Berlin", "ML Engineer - Remote | View role", "Build models in Berlin.")
        == "ML Engineer"
    )


JD = (
    "AI Engineer. Requirements: 3+ years Python, experience with LLM applications, RAG "
    "pipelines and vector databases. Nice to have: Kubernetes, AWS. We build agents in Berlin."
)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def test_ingest_stores_the_tidy_title_and_merges_the_junky_copy(conn):
    first = ingest_one(
        conn,
        Posting("greenhouse", "1", "https://x/1", "Acme", "Senior AI Engineer", "Berlin", JD),
        when="2026-12-01T00:00:00Z",
    )
    second = ingest_one(
        conn,
        Posting(
            "jsearch",
            "2",
            "https://y/2",
            "Acme",
            "Senior AI Engineer | Berlin · View role",
            "Berlin",
            JD,
        ),
        when="2026-12-02T00:00:00Z",
    )
    assert second.job_id == first.job_id
    new = ingest_one(
        conn,
        Posting("join", "3", "https://z/3", "Beta", "Junior) ML Engineer; m​/w​/d", "Berlin", JD),
        when="2026-12-02T00:00:00Z",
    )
    row = conn.execute(
        "SELECT title, title_key, city FROM job WHERE id=?", (new.job_id,)
    ).fetchone()
    assert (row["title"], row["city"]) == ("(Junior) ML Engineer (m/w/d)", "Berlin")


def test_repair_titles_tidies_stored_rows_once(conn):
    conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, family,"
        " first_seen, last_seen) VALUES ('Acme', 'Senior AI Engineer · View role', 'x', 'Berlin',"
        " 'Berlin', ?, 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (JD,),
    )
    lines = repair_titles(conn)
    assert [l.new for l in lines] == ["Senior AI Engineer"]
    row = conn.execute("SELECT title, title_key FROM job").fetchone()
    assert (row["title"], row["title_key"]) == ("Senior AI Engineer", "senior ai engineer")
    assert repair_titles(conn) == []


# HIR-742: shapes the 2026-12-10 audit found in stored titles. One case per shape, each the
# live title of the job named in the comment.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # pay in euros written "35,00 €/Std.", and the place glued before the gender marker
        (
            "Machine Learning Engineer Frankfurt am Main (m/w/d) – 35,00 €/Std. – Freelance",
            "CALUMA GmbH",
            "Machine Learning Engineer (m/w/d)",
        ),  # 3795
        # a Dutch board's "Vacature In <city>:", a working week, "Ai" for "AI"
        (
            "Vacature In Amsterdam: Ai Engineer | Duurzaamheid | 4×9 Werken",
            "CareerValue B.V.",
            "AI Engineer | Duurzaamheid",
        ),  # 3807
        # a leading "Remote" before a role word, pay per hour, a closing "Remote"
        (
            "Remote Backend Engineer For Ai Systems & Impact - $50 - $100 An Hour - Remote",
            "DataAnnotation",
            "Backend Engineer For AI Systems & Impact",
        ),  # 3806
        # hyphens glued to the word before them, "ONSITE 2X Week", the employer at the end
        (
            "Agentic/AI Software Engineer (Python, Java, C++, or GoLang) - Chicago, IL- ONSITE 2X"
            " Week- FreeWheel",
            "FreeWheel",
            "Agentic/AI Software Engineer (Python, Java, C++, or GoLang)",
        ),  # 3660
        # "::" pieces: years of experience asked, who may apply; "Exp." for "experience"
        (
            "AI Full Stack Engineer- Telecom Domain Exp. :: 10+ Years exp. in Seattle, WA (Onsite)"
            " :: No CPT/OPTs",
            "Vaspire Technologies Inc.",
            "AI Full Stack Engineer- Telecom Domain",
        ),  # 2767
        # a closing "NEW" in capitals, then the work mode and "at <employer>, <city>, <country>"
        (
            "Senior AI Automation Engineer at Later, Boston, US (On-site) NEW",
            "Later",
            "Senior AI Automation Engineer",
        ),  # 2175
        # "local to NY- W2 Only" in brackets
        (
            "Sr. Python Developer with AI (local to NY- W2 Only)",
            "Apptad",
            "Sr. Python Developer with AI",
        ),  # 3722
        # "||" and "Local to Tri state"
        (
            "Sr. AI Developer || New York, New York- Local to Tri state",
            "Stellent IT LLC",
            "Sr. AI Developer",
        ),  # 1013
        # "Hiring - " in front, "Local within TX" behind
        (
            "Hiring - AI Engineer - Austin, TX - Local within TX",
            "Narvee Technologies Pvt. Ltd.",
            "AI Engineer",
        ),  # 1849
        # "or remote but nearby"
        (
            "AI Solution Engineers - Hybrid in Chicago, IL or remote but nearby",
            "Largeton Group",
            "AI Solution Engineers",
        ),  # 2106
        # a list of cities with a city the place list did not know
        (
            "Gen AI Engineer - Austin, TX, Houston, TX, San Antonio",
            "TechniPros, LLC",
            "Gen AI Engineer",
        ),  # 3269
        # a place list glued to the gender marker by a comma with no space
        ("AI Engineer (m/w/d),Burghausen", "Elektro Kreutzpointner GmbH", "AI Engineer (m/w/d)"),
        (
            "(Senior) Platform Engineer - Kubernetes, Private AI (m/w/d),Bielefeld,Augsburg,Ol...",
            "OEDIV",
            "(Senior) Platform Engineer - Kubernetes, Private AI (m/w/d)",
        ),  # 3334, 121
        # a place glued to the gender marker with no space at all
        (
            "Machine Learning Engineer (m/w/d)Berlin - Hybrides ArbeitenTeilzeit oder Vollzeit",
            "netpipe GmbH",
            "Machine Learning Engineer (m/w/d)",
        ),  # 1909
        # "| Berlin, DE | Home-Office"
        (
            "Senior Machine Learning Engineer (m/w/d) | Berlin, DE | Home-Office",
            "PDR.cloud GmbH",
            "Senior Machine Learning Engineer (m/w/d)",
        ),  # 815
        # ", Frankfurt am Main" after the marker
        (
            "(Senior) AI-Native Software Engineer / Architect Node.js/TypeScript (m/w/d), Frankfurt"
            " am Main",
            "Institutional Investment Group",
            "(Senior) AI-Native Software Engineer / Architect Node.js/TypeScript (m/w/d)",
        ),  # 850
        # a place and work mode after the marker, a start date, a closing arrow
        (
            "AI & Automation Engineer (m/w/d) Bochum oder remote (DACH) ab März 2027 →",
            "Heylocals",
            "AI & Automation Engineer (m/w/d)",
        ),  # 1758
        # requisition numbers in front
        (
            "R-10068105 Senior Field Application Engineer - MPU & Embedded AI, Datacenter",
            "NXP Semiconductors",
            "Senior Field Application Engineer - MPU & Embedded AI, Datacenter",
        ),  # 3300
        (
            "741/B - LLMOps Engineer für CI / CD & Inference Services (m/w/d)",
            "Finanz Informatik GmbH & Co. KG",
            "LLMOps Engineer für CI / CD & Inference Services (m/w/d)",
        ),  # 960 (942 is "742/B - …")
        # a badge in square brackets
        (
            "Senior Software Engineer - AI, FDE [updated]",
            "Primis",
            "Senior Software Engineer - AI, FDE",
        ),  # 1014
        # a time zone in brackets
        (
            "Research Engineer, Simulation (Pacific Time)",
            "Principal AI/ML Engineer @ Pragmatike",
            "Research Engineer, Simulation",
        ),  # 3727
        # job-board slogans the posting's own text does not carry (jobleads.com copies)
        (
            "Spatial AI Engineer: From Vision Breakthroughs to Product",
            "Augmodo",
            "Spatial AI Engineer",
        ),  # 3748
        (
            "Senior AI-Native Software Engineer — Own What Ships",
            "Avante",
            "Senior AI-Native Software Engineer",
        ),  # 3749
        (
            "On-Site AI Software Engineer — Equity & High Impact",
            "Broadcom, Inc.",
            "AI Software Engineer",
        ),  # 3769
        (
            "AI Engineering Manager: Lead Production-Ready AI",
            "MiniMed",
            "AI Engineering Manager",
        ),  # 3757
        # learn4good's ";" for "(" and for ") -", checked against the posting's own heading
        # "Senior Software Engineer (Backend) - AI/ML"
        (
            "Senior Software Engineer; Backend; AI/ML",
            "ClickHouse",
            "Senior Software Engineer (Backend) - AI/ML",
        ),  # 968
        (
            "Machine Learning Engineer ; Manager, Ic)",
            "Capital One",
            "Machine Learning Engineer (Manager, Ic)",
        ),  # 1556
    ],
)
def test_hir742_junk_is_removed(raw, company, clean):
    assert clean_title(raw, company=company) == clean


@pytest.mark.parametrize(
    "title",
    [
        # real titles with the same words as the HIR-742 shapes
        "Hybrid Cloud ML Engineer",
        "Remote Sensing ML Engineer",
        "AI & Platform Engineering Lead_London (Lead I - ML Engineering)",
        "Senior AI/ML Engineer – Lead Scalable AI",
        "Principal ML Engineer - Lead AI/LLM & Search",
        "AI Engineer (m/w/d) - Microsoft Azure",
        "Machine Learning Engineer (m/w/d) mit Schwerpunkt LLM-Anwendungen und Optimierung",
        "Praktikant (m/w/d) Multi-Agent Orchestration & AI Engineering",
        "AI Engineer: GenAI, MLOps & Azure",
        "Senior Machine Learning Engineer: ML Recall / Search Quality",
        "Software Engineering Manager - Machine Learning- Systematic Quant Fund",
        "Senior Machine Learning Engineer, Robot Learning, Loco- Manipulation",
        "Machine Learning Engineer; Research Scientist; DFAI Plaid",
        "AI Engineering Intern (Summer 2027)",
        "2027 University Graduate - Machine Learning Engineer",
        "[T] Software Engineer III, AI/ML GenAI, Google Cloud",
        "Senior Front- und Backend Developer (m/w/d)",
        "AI Engineer at Superpower Hub",
        "AI Platform Engineer — Remote Infra, Kubernetes & CI/CD",
    ],
)
def test_hir742_a_real_title_is_left_alone(title):
    assert clean_title(title) == title


_HIR742_TITLES = st.sampled_from(
    [
        "AI Engineer",
        "Senior Machine Learning Engineer",
        "(Senior) AI-Native Software Engineer / Architect",
        "Research Engineer, Simulation",
        "Data Scientist - NLP",
    ]
)
_HIR742_TAILS = st.sampled_from(
    [
        " - Chicago, IL- ONSITE 2X Week",
        " :: 10+ Years exp. in Seattle, WA (Onsite) :: No CPT/OPTs",
        " (local to NY- W2 Only)",
        " || New York, New York- Local to Tri state",
        " - Hybrid in Chicago, IL or remote but nearby",
        " - Austin, TX, Houston, TX, San Antonio",
        " | Berlin, DE | Home-Office",
        " (Pacific Time)",
        " [updated]",
        " NEW",
        " – 35,00 €/Std.",
        ": From Vision Breakthroughs to Product",
        " — Own What Ships",
    ]
)
_HIR742_HEADS = st.sampled_from(
    ["", "Vacature In Amsterdam: ", "Hiring - ", "R-10068105 ", "741/B - "]
)


@settings(max_examples=200, deadline=None)
@given(_HIR742_HEADS, _HIR742_TITLES, st.lists(_HIR742_TAILS, min_size=1, max_size=3))
def test_hir742_board_words_around_a_title_never_survive(head, title, tails):
    """Whatever mix of the HIR-742 board pieces a feed wraps around a title, only the title is
    left, and tidying it again changes nothing."""
    raw = head + title + "".join(tails)
    assert clean_title(raw) == title
    assert clean_title(clean_title(raw)) == clean_title(raw)


_GENDERED = st.sampled_from(
    ["AI Engineer (m/w/d)", "Senior ML Engineer (w/m/d)", "Data Scientist (m/f/d)"]
)
_GENDER_PLACES = st.sampled_from(
    [
        ",Burghausen",
        ",Bielefeld,Augsburg,Ol...",
        ", Frankfurt am Main",
        "Berlin - Hybrides Arbeiten",
        " Bochum oder remote",
        " Hamburg",
    ]
)


@settings(max_examples=100, deadline=None)
@given(_GENDERED, _GENDER_PLACES)
def test_hir742_a_place_after_the_gender_marker_goes(title, place):
    assert clean_title(title + place) == title


# HIR-770: work-mode and contract tails the 2026-12-11 audit found on open jobs. One case per
# title, each the live title of the job named in the comment, with its stored employer.
@pytest.mark.parametrize(
    "raw, company, clean",
    [
        # a work mode with a day count in the middle
        (
            "Senior Full-Stack AI Engineer — Hybrid (3 days) – Investment Tech",
            "New York Life Insurance Co.",
            "Senior Full-Stack AI Engineer – Investment Tech",
        ),  # 2747
        (
            "Senior AI/ML Engineer — Onsite 4+ Days | GenAI/MLOps Lead",
            "Lululemon Athletica Inc.",
            "Senior AI/ML Engineer | GenAI/MLOps Lead",
        ),  # 1867
        # a work mode with "Role" or "Work"
        (
            "Senior ML Engineer & AI Tech Lead – Hybrid Role",
            "via Arbeitnow",
            "Senior ML Engineer & AI Tech Lead",
        ),  # 2151
        ("Generative AI Engineer – Flexible Work", "Crowe", "Generative AI Engineer"),  # 3658
        # "//" as a separator, "100% remote" behind it; the spaced "/" in the title stays
        (
            "FREELANCE Data Scientist – KI-Pricing / Machine Learning // 100% remote",
            "WeMatch Consulting GmbH",
            "FREELANCE Data Scientist – KI-Pricing / Machine Learning",
        ),  # 1062
        # a work mode at either end of a comma list
        (
            "Senior AI Engineer Consultant – Hybrid, Enterprise AI",
            "EY",
            "Senior AI Engineer Consultant – Enterprise AI",
        ),  # 1834
        (
            "Senior AI Engineer Consultant | Enterprise AI, Hybrid",
            "EY",
            "Senior AI Engineer Consultant | Enterprise AI",
        ),  # 1764
        # a contract length in German, a place with a work mode, a start month
        (
            "AI Data Scientist - 12+ Monate - Remote und Frankfurt - Januar",
            "RED Global",
            "AI Data Scientist",
        ),  # 953
        # a board's code after "(Hybrid)", and the city before it
        (
            "Senior Data & Machine Learning Engineer – NYC (Hybrid) PTQ",
            "Sivad Consulting",
            "Senior Data & Machine Learning Engineer",
        ),  # 2560
        # a security clearance asked for
        (
            "Senior Python Engineer (ML) - DV Required",
            "Searchability",
            "Senior Python Engineer (ML)",
        ),  # 1194
    ],
)
def test_hir770_work_mode_and_contract_tails_are_removed(raw, company, clean):
    assert clean_title(raw, company=company) == clean
    assert clean_title(clean, company=company) == clean


@pytest.mark.parametrize(
    "title",
    [
        # real titles with the same words as the HIR-770 shapes
        "Senior Software Engineer | AI SaaS Software Role",
        "Machine Learning Engineer - Future of Work",
        "AI Engineer - Hybrid Cloud",
        "Data Scientist – KI-Pricing / Machine Learning",
        "Research Scientist, Post-Training",
        "Founding AI Engineer — RL Security",
        "Senior Engineer - Remote Sensing, Earth Observation",
    ],
)
def test_hir770_a_real_title_is_left_alone(title):
    assert clean_title(title) == title


def test_hir770_a_work_mode_the_place_rules_read_still_stays():
    """The new work-mode shapes never remove the "Remote" that places a job with no location
    line in Remote (EU): the guard keeps the title's work modes then (HIR-770 leaves it)."""
    raw = "ML Engineer – Remote – Hybrid Role"
    assert clean_title(raw) == "ML Engineer"
    assert stored_title(None, raw, "Build models.") == raw
    assert stored_title("Berlin", raw, "Build models in Berlin.") == "ML Engineer"


# HIR-775: a board's "<Company> is hiring:" in front of the title, and the place after it.
_2561_TEXT = (
    "AI/ML Engineer\nLocation: New York, NY\nJames Search Group is working closely with a "
    "top-tier global property & casualty insurance carrier to identify an AI/ML Engineer to "
    "join their enterprise Data and Artificial Intelligence division."
)


@pytest.mark.parametrize("company", ["James Search Group", "via James Search Group", None])
def test_hir775_a_company_is_hiring_prefix_and_the_city_after_the_title_go(company):
    raw = "James Search Group is hiring: Machine Learning Engineer in New York City"  # 2561
    assert clean_title(raw, company=company) == "Machine Learning Engineer"
    assert stored_title("New York, NY", raw, _2561_TEXT, company) == "Machine Learning Engineer"
    # The place rules still read New York off the location and the posting.
    assert stored_title(None, raw, _2561_TEXT, company) == "Machine Learning Engineer"


@pytest.mark.parametrize(
    "title",
    [
        # no colon: the words are part of the title, or not a board's prefix
        "Who Is Hiring Manager Liaison",
        "Engineer: Acme is hiring",
        "Machine Learning Engineer in New York City Office Tools",
    ],
)
def test_hir775_titles_without_the_prefix_are_left_alone(title):
    assert clean_title(title) == title


def test_hir775_the_title_repair_tidies_2561_and_keeps_its_job():
    conn = db.connect(":memory:")
    db.migrate(conn)
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " family, first_seen, last_seen) VALUES (2561, 'via James Search Group', ?, 'x',"
        " 'New York', 'New York, NY', ?, 'ml-engineer', '2026-12-01T00:00:00Z',"
        " '2026-12-01T00:00:00Z')",
        ("James Search Group is hiring: Machine Learning Engineer in New York City", _2561_TEXT),
    )
    lines = repair_titles(conn)
    assert [(line.job_id, line.new) for line in lines] == [(2561, "Machine Learning Engineer")]
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1
    assert repair_titles(conn) == []


# HIR-807 ----------------------------------------------------------------------------------
_4142_TEXT = (
    "Scribd, Inc. is seeking a Senior Machine Learning Engineer to own recommendations for"
    " Fable and grow into the technical lead for Premium recommendations."
)
_4142_URL = (
    "https://www.jobleads.com/us/job/senior-ml-engineer-discovery-leader-remote--los-angeles"
    "--ec99d4b49f765a2aab389ac5e7ae35a2b"
)
_4117_RAW = (
    "A Senior Staff Machine Learning Engineer, Post Training Airbnb via Greenhouse Remote -"
    " USA Software"
)
_4117_TEXT = (
    "Senior Staff Machine Learning Engineer, Post Training via Greenhouse | Location: Remote |"
    " Employment Type: Full Time | Location Type: Remote | Department: Software Engineering |"
    " Compensation: Not disclosed About the role Airbnb was born in 2007."
)
_4117_URL = (
    "https://talents.vaia.com/companies/nubeero-limited/new-york/a-senior-staff-machine-"
    "learning-engineer-post-training-airbnb-via-greenhouse-remote-usa-software-279796007/"
)


@pytest.mark.parametrize("location", ["Los Angeles, CA", "Los Angeles"])
def test_hir807_a_bracketed_remote_goes_when_the_link_names_the_city(location):
    raw = "Senior ML Engineer — Discovery Leader (Remote)"  # 4142
    want = "Senior ML Engineer — Discovery Leader"
    assert stored_title(location, raw, _4142_TEXT, "Scribd", [_4142_URL]) == want
    # Without the link the place rules read "(Remote)" as a remote job, so it stays.
    assert stored_title(location, raw, _4142_TEXT, "Scribd") == raw


def test_hir807_a_trailing_list_of_skills_goes():
    raw = "Forward Deployed AI Engineer - LLMs, Agentic AI, Python"  # 4162
    assert clean_title(raw, company="Findr") == "Forward Deployed AI Engineer"
    assert clean_title(raw, keep_places=True, company="Findr") == "Forward Deployed AI Engineer"


@pytest.mark.parametrize(
    "title",
    [
        "ML Engineer - Computer Vision, NLP",  # two items: the role's own area
        "AI Engineer - NLP",
        "Research Scientist, Post-Training",
        "AI Engineer - Search, Ranking, Recommendations",  # not skills on the list
    ],
)
def test_hir807_a_subtitle_that_is_not_a_skill_list_stays(title):
    assert clean_title(title) == title


def test_hir807_the_employer_with_a_generic_ending_goes_and_the_terms_stay():
    raw = "Full-Stack AI Engineer (Contract, Project-Based) - Realfy Solutions"  # 4163
    want = "Full-Stack AI Engineer (Contract, Project-Based)"
    assert clean_title(raw, company="Realfy") == want
    assert clean_title(raw, keep_places=True, company="Realfy") == want
    assert clean_title(raw, company="Someone Else") == raw


def test_hir807_a_repost_row_gives_way_to_the_title_in_its_text():
    # The board's tail ties the job to the USA, which the place rules read (HIR-455): the
    # place stays, in brackets; the "A ", the glued "Airbnb" and the category "Software" go.
    want = "Senior Staff Machine Learning Engineer, Post Training (Remote - USA)"
    for location in ("New York", "Remote", None):
        got = stored_title(location, _4117_RAW, _4117_TEXT, "Nubeero Limited", [_4117_URL])
        assert got == want
        assert stored_title(location, got, _4117_TEXT, "Nubeero Limited", [_4117_URL]) == got
    # Without the text, a stored employer that matches the glued name lets it go too.
    assert clean_title(_4117_RAW, company="Airbnb") == (
        "Senior Staff Machine Learning Engineer, Post Training"
    )


@pytest.mark.parametrize(
    "title",
    [
        "A/B Testing Engineer",
        "Machine Learning Engineer via Partner Network",  # not a careers system
        "A Machine Learning Engineer",  # no repost tail: the "A" stays
    ],
)
def test_hir807_titles_without_a_repost_tail_are_left_alone(title):
    assert clean_title(title) == title


def test_hir807_the_title_repair_reads_each_jobs_link(conn):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " family, first_seen, last_seen) VALUES (4142, 'Scribd', ?, 'x', 'Los Angeles',"
        " 'Los Angeles, CA', ?, 'ml-engineer', '2026-12-13T00:00:00Z', '2026-12-13T00:00:00Z')",
        ("Senior ML Engineer — Discovery Leader (Remote)", _4142_TEXT),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (4142, 'jsearch', 'x1', ?, '2026-12-13T00:00:00Z', '2026-12-13T00:00:00Z')",
        (_4142_URL,),
    )
    lines = repair_titles(conn)
    assert [(l.job_id, l.new) for l in lines] == [(4142, "Senior ML Engineer — Discovery Leader")]
    assert repair_titles(conn) == []


# HIR-821: sales lines, keyword lists and board words after the title ------------------------


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("AI Engineer - Production Genai, Data Pipelines", "AI Engineer"),  # 4259
        ("Senior AI Automation Engineer — Production Impact", "Senior AI Automation Engineer"),
        (  # 4185
            "Senior Software Engineer - LLM and Agentic AI Applications - Profitable AI Startup",
            "Senior Software Engineer - LLM and Agentic AI Applications",
        ),
        ("Generative AI & ML Engineer — LLMs, RAG & Fintech", "Generative AI & ML Engineer"),
        ("Real-Time AI/ML Engineer - Deploy LLMs & RAG", "Real-Time AI/ML Engineer"),  # 4173
        ("Field AI Engineer: End-to-End Production Delivery", "Field AI Engineer"),  # 4172
        ("AI Production Systems Engineer | Customer Impact", "AI Production Systems Engineer"),
        ("AI Coding Workflows Engineer — Customer Impact", "AI Coding Workflows Engineer"),
        ("Senior AI Full-Stack Engineer — Enterprise Impact", "Senior AI Full-Stack Engineer"),
        (  # 1947
            "Senior Forward-Deployed AI Engineer | Enterprise Impact",
            "Senior Forward-Deployed AI Engineer",
        ),
        (  # 1874
            "Forward-Deployed AI Engineer - Enterprise Impact & Travel",
            "Forward-Deployed AI Engineer",
        ),
        ("Senior Forward Deployed Engineer | AI Startup", "Senior Forward Deployed Engineer"),
        (  # 3396
            "Senior Software Engineer | Python, Data Pipelines & AI | Legal AI Startup",
            "Senior Software Engineer | Python, Data Pipelines & AI",
        ),
    ],
)
def test_hir821_a_sales_tail_goes_whether_or_not_places_are_kept(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (  # 4260
            "AI Research Engineer (Agentic Post-training) in Amsterdam",
            "AI Research Engineer (Agentic Post-training)",
        ),
        ("Neuro-Symbolic AI Research Engineer Remote", "Neuro-Symbolic AI Research Engineer"),
        ("Senior AI Engineer (fmd) Remote", "Senior AI Engineer (fmd)"),  # 1064
        ("Senior AI Voice Agent Engineer — Remote-First", "Senior AI Voice Agent Engineer"),
        (  # 2627
            "(Junior) Machine Learning Engineer (all genders). Job in Hamburg German Careers",
            "(Junior) Machine Learning Engineer (all genders)",
        ),
    ],
)
def test_hir821_a_place_or_remote_tail_goes_only_when_places_may_go(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == raw


@pytest.mark.parametrize(
    "title",
    [
        "Applied AI Engineer, Startups",
        "Applied AI Engineer, Beneficial Deployments",
        "Research Engineer, Production Model Post-Training",
        "Codex AI Engineer - Production Dev Workflows",
        "AI Production Systems Engineer",
        "Machine Learning Engineer — Computer Vision",
        "Full-Stack Engineering Intern, AI for Social Impact",
        "Research Scientist - Economic Impact",
        "Principal Machine Learning Scientist, Growth & Customer Impact",
        "AI Engineer - LLM Agents & Production ML",
        "Applied AI Engineer – LLMs, RAG & AI Agents",
        "Senior AI/ML Software Engineer - Cloud & Remote",
        "AI Startup Founding Engineer",
        "AI Engineer - Construction",
        "ML Engineer - Python / Go",  # a stack goes only in LinkedIn's "·" row
        "AI - Enterprise Impact",  # no job noun in front
        # The tail is all that says AI: without it the job's family would change.
        "Full Stack Developer | AI Startup",
        "Backend Engineer - Deploy LLMs & RAG",
    ],
)
def test_hir821_team_names_and_specialisms_stay(title):
    assert clean_title(title) == title


def test_hir821_a_stack_a_place_and_a_trade_go_when_the_job_stays_in_its_city():
    raw = (  # 2241
        "Senior Backend Engineer (AI / LLM) · TypeScript / Node.js · Berlin / Remote"
        " · Baugewerbe / Construction"
    )
    text = "Remote-first mit Büro in Berlin: Innerhalb Deutschlands kannst du überall wohnen."
    want = "Senior Backend Engineer (AI / LLM)"
    assert stored_title("Berlin, Germany", raw, text, "Trust In SODA") == want
    # With no location, the text alone places it under every German city (HIR-498), so the
    # title's Berlin decides nothing and goes.
    assert stored_title(None, raw, text, "Trust In SODA") == want
    # Where nothing but the title places it in Berlin, the place stays.
    text = "Remote-first mit Büro in Berlin."
    assert stored_title(None, raw, text, "Trust In SODA") == (
        "Senior Backend Engineer (AI / LLM) · TypeScript / Node.js · Berlin / Remote"
    )


def test_hir821_a_city_the_place_rules_read_stays():
    raw = "AI Research Engineer (Agentic Post-training) in Amsterdam"  # 4260
    assert stored_title(None, raw, "100% remote werken, wereldwijd") == raw


# HIR-937: slogans, work mode and board text on jobs first seen 15 and 16 December ------------


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("Forward Deployed AI Engineer — Global Impact", "Forward Deployed AI Engineer"),  # 4316
        (  # 4311
            "Principal AI & Signal Processing Engineer — Mission Impact",
            "Principal AI & Signal Processing Engineer",
        ),
        (  # 4323
            "Senior Ads ML Infrastructure Engineer — Power AI at Scale",
            "Senior Ads ML Infrastructure Engineer",
        ),
        (  # 4124
            "Machine Learning Platform Engineer — Power AI at Scale",
            "Machine Learning Platform Engineer",
        ),
        (  # 4340
            "AI Platform Engineer (w/m/d) - Ingenieur, System Engineering / Admin",
            "AI Platform Engineer (w/m/d)",
        ),
        (  # 4307
            "Principal Machine Learning Engineer (Hiring for US Enterprise Customer)",
            "Principal Machine Learning Engineer",
        ),
        (  # 3960: the list in front of it stays
            "Staff/Principal Machine Learning Engineer - Gen AI, Machine Learning, Graph ML,"
            " Big Data (Hiring for US Enterprise Customer)",
            "Staff/Principal Machine Learning Engineer - Gen AI, Machine Learning, Graph ML,"
            " Big Data",
        ),
        ("AI Engineer -Microsoft AI tools", "AI Engineer - Microsoft AI tools"),  # 4349
        ("Senior Software Engineer (ML) - Eligible for SC", "Senior Software Engineer (ML)"),
    ],
)
def test_hir937_slogans_and_board_text_go_and_the_track_stays(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("Remote Enterprise AI Engineer", "Enterprise AI Engineer"),  # 4306
        (  # 4341
            "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)"
            " (Remote / Mobil möglich)",
            "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)",
        ),
        ("Contract ML Engineer — LA, ML & Cloud", "Contract ML Engineer"),  # 4313
        (  # 1007
            "AI Engineer/Agentic AI Entwickler--remote/Frankfurt",
            "AI Engineer/Agentic AI Entwickler",
        ),
    ],
)
def test_hir937_a_place_or_work_mode_goes_only_when_places_may_go(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == raw
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    "title",
    [
        # Cutting it would move the job from ML platform to software engineer (job 4318).
        "Senior Platform Engineer — AI-Driven, End-to-End",
        "Backend Engineer — Power AI at Scale",
        "Principal AI/ML Engineer – Production AI at Scale",  # 4091
        "AI Agent Engineer — Power Creator Growth at Scale",  # 3473
        "AI Engineer — Health Diagnostics & Real‑World Impact",  # 1503
        "Research Scientist - Economic Impact",
        "ML Engineer — London, NLP & Speech",
        "Contract ML Engineer — ML & Cloud",
        "Software Engineer — LA, ML & Cloud",  # the tail is all that says ML
        "Remote Enterprise Architect",
        "AI Engineer @ AI Legal Tech",
        "AI Engineer - Mobil",
        "ML Engineer (Hiring Team)",
        "AI Engineer (w/m/d) - System Engineering / Admin",  # one category is no list
        "AI Engineer (w/m/d) für den Bereich Künstliche Intelligenz, Datenbanken und -analyse",
        "AI Engineer (w/m/d) Datenbanken und -Analyse",
        "Data Engineer--Platform",
    ],
)
def test_hir937_teams_specialisms_and_tracks_stay(title):
    assert clean_title(title) == title


def test_hir937_the_cleaned_title_has_the_duplicate_key_of_the_job_already_stored():
    pairs = [
        (  # 4341 and 1058
            "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)"
            " (Remote / Mobil möglich)",
            "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)",
        ),
        (  # 4340 and 1089
            "AI Platform Engineer (w/m/d) - Ingenieur, System Engineering / Admin",
            "AI Platform Engineer (w/m/d)",
        ),
    ]
    for raw, stored in pairs:
        assert title_key(clean_title(raw)) == title_key(stored)


# HIR-998: board text on jobs first seen 16 and 17 December ----------------------------------


@pytest.mark.parametrize(
    ("raw", "company", "want"),
    [
        (  # 4413
            "Machine Learning Engineer | Python | Pytorch | Distributed Training | Optimisation"
            " | GPU",
            "Enigma",
            "Machine Learning Engineer",
        ),
        (  # 4397
            "Senior Machine Learning Engineer, Recommendations - USDS",
            "TikTok USDS Joint Venture",
            "Senior Machine Learning Engineer, Recommendations",
        ),
        (  # 3770
            "Machine Learning Engineer, E-commerce Recommendation Foundation - USDS",
            "TikTok USDS Joint Venture",
            "Machine Learning Engineer, E-commerce Recommendation Foundation",
        ),
        ("AI Platform Engineer Group One", "Group One Trading", "AI Platform Engineer"),  # 4404
        ("NSL- ML Engineer", "BAE Systems", "ML Engineer"),  # 4450
        (  # 1751
            "Senior Deep Learning Engineer - Perception - Now Hiring",
            "Imagry",
            "Senior Deep Learning Engineer - Perception",
        ),
    ],
)
def test_hir998_lists_and_employer_labels_go_and_the_track_stays(raw, company, want):
    assert clean_title(raw, company=company) == want
    assert clean_title(raw, keep_places=True, company=company) == want
    assert clean_title(want, company=company) == want
    assert family_of(want, company) == family_of(raw, company)


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (  # 4367
            "Gen AI Engineer - New York City, NY, Boston, MA, Hartford, CT, Princeton, NJ, Newark",
            "Gen AI Engineer",
        ),
        (  # 4369: the place is last, so while it stays the language in front of it stays too
            "AI Infrastructure (MLOps) Software Engineer : Python : New York",
            "AI Infrastructure (MLOps) Software Engineer",
        ),
        ("AI Engineer — Hybrid Remote for EdTech AI", "AI Engineer"),  # 4387
        (  # 4391
            "Remote Healthcare AI/ML Engineer — Agents & LLMs",
            "Healthcare AI/ML Engineer — Agents & LLMs",
        ),
        ("Forward Deployed Engineer, UKI", "Forward Deployed Engineer"),  # 4429
        ("AI Engineer – Vollzeit (40h)", "AI Engineer"),  # 4441
        ("AI Engineer - Freelance - Freelance", "AI Engineer"),  # 3377
    ],
)
def test_hir998_places_hours_and_work_modes_go_only_when_places_may_go(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == raw
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


def test_hir998_who_funds_the_employer_goes_even_when_only_it_names_ai():
    raw = "Senior Backend Engineer | YC-Backed AI Startup"  # 4374
    assert clean_title(raw) == "Senior Backend Engineer"
    # The ticket asks for this one change of track: the posting says "previous AI experience
    # isn't essential".
    assert family_of(raw) == "ai-engineer"
    assert family_of(clean_title(raw)) == "software-engineer"


def test_hir998_cutting_remote_leaves_the_job_where_the_place_rules_put_it():
    raw = "Remote Healthcare AI/ML Engineer — Agents & LLMs"  # 4391
    url = "https://www.jobleads.com/us/job/remote-healthcare-ai-ml-engineer--boston--e425"
    text = "Intermountain Health is hiring an AI & ML Engineer for its engineering team."
    want = raw.removeprefix("Remote ")
    for location in ("Boston, MA", "Remote", "United States", None):
        assert stored_title(location, raw, text, "Intermountain Healthcare", [url]) == want
    # With nothing else naming a place, the place in the title is what the rules read: it stays.
    placed = "AI Infrastructure (MLOps) Software Engineer : Python : New York"
    assert stored_title("Remote", placed, "Python engineers wanted.") == placed


@pytest.mark.parametrize(
    ("title", "company"),
    [
        # The list is all that says AI, or holds an area that is not a skill (job 275).
        ("Freelance Full-Stack Developer | Django | AI Products | Python & LLM Integration", None),
        ("Software Engineer | Python | Pytorch | Distributed Training | GPU", None),
        ("AI Engineer | NLP | LLMs | RAG | Computer Vision", None),
        ("Machine Learning Engineer | Python | Pytorch", None),
        ("Machine Learning Engineer - Cloud | MLOps | GenAI (Relocation provided)", None),  # 1613
        ("AI Engineer : Computer Vision", None),
        ("AI Engineer: Python", None),
        ("Senior Backend Engineer | AI Startup", None),
        ("Software Engineer, AI Agents at Blockit (Sequoia-Backed AI Scheduling Agent)", "Harper"),
        ("AI Engineer — Remote Sensing for AdTech AI", None),
        ("Backend Engineer — Remote for EdTech AI", None),
        ("Remote Healthcare Data Engineer", None),
        ("ML Engineer - USDS", None),
        ("ML Engineer - USDS", "Acme"),
        (  # 3653: the unit stands inside the team's bracket
            "Machine Learning Engineer Graduate (Tech and Product, USDS) - 2027 Start (PhD)",
            "TikTok USDS Joint Venture",
        ),
        ("AIML - Machine Learning Engineer, Siri and Information Intelligence", "Apple"),  # 1652
        ("GTM- AI Engineer", None),
        ("ML- Engineer", None),
        ("ML Engineer Specialist - Freelance AI Trainer Project", "Agency.com"),  # 3934
        ("AI Platform Engineer Group One", "via Tradermath"),
        ("AI Platform Engineer, Group One", "Group One Trading"),
        ("AI Engineer Machine Learning", "Machine Learning Trading"),
        ("Machine Learning Engineer IMC Trading", "IMC Trading"),
        ("AI Engineer (24/7 Support)", None),
    ],
)
def test_hir998_specialisms_teams_and_tracks_stay(title, company):
    assert clean_title(title, company=company) == title


# --- HIR-1129: slogans, places, skill lists and who may apply, from the audit of 18 Dec ------


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (  # 4465
            "Machine Learning Engineer II Build AI That Scales",
            "Machine Learning Engineer II",
        ),
        ("AI Engineer  Agentic Ad-Tech Startup", "AI Engineer"),  # 4477
        (  # 4479
            "AI Safety Red Team Engineer — Protect Next-Gen Intelligence",
            "AI Safety Red Team Engineer",
        ),
        (  # 4484
            "Machine Learning Engineer, Generative AI at Global Scale",
            "Machine Learning Engineer, Generative AI",
        ),
        ("AI/ML Engineer - Locals", "AI/ML Engineer"),  # 4487
        (  # 4491
            "AI & Distributed Systems Fullstack Engineer - Senior - Consulting - Location OPEN",
            "AI & Distributed Systems Fullstack Engineer - Senior - Consulting",
        ),
        (  # 4497
            "Senior Full-Stack AI Engineer, End-to-End Product Impact",
            "Senior Full-Stack AI Engineer",
        ),
        (  # 4507
            "Founding Neuro-Symbolic AI Engineer — Models to Deployment",
            "Founding Neuro-Symbolic AI Engineer",
        ),
        (  # 4171
            "Machine Learning & MLOps Engineer — Models to Production",
            "Machine Learning & MLOps Engineer",
        ),
        (  # 4531
            "Senior Machine Learning Engineer (Sofort einstellen) - For German Resident Only",
            "Senior Machine Learning Engineer",
        ),
        (  # 4546
            "Principal AI/ ML Robotics Engineer - Environmental Perception",
            "Principal AI/ML Robotics Engineer - Environmental Perception",
        ),
        (  # 4051
            "Senior Artificial Intelligence Developer - SAID 26-18540",
            "Senior Artificial Intelligence Developer",
        ),
        (  # 1818
            "AI GTM Engineer (f/m/d) B2B Sales / 1708",
            "AI GTM Engineer (f/m/d) B2B Sales",
        ),
    ],
)
def test_hir1129_slogans_and_board_words_go_and_the_track_stays(raw, want):
    for keep_places in (False, True):
        assert clean_title(raw, keep_places=keep_places) == want
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (  # 4519
            "Staff Solutions Engineer, UK (AI Connectivity)",
            "Staff Solutions Engineer (AI Connectivity)",
        ),
        ("Senior AI Engineer (m/f/d), Hamburg location", "Senior AI Engineer (m/f/d)"),  # 4532
        (  # 4545
            "Senior Applied ML Engineer: Real-Time Model Routing Remote",
            "Senior Applied ML Engineer: Real-Time Model Routing",
        ),
        (  # 2741
            "Junior Finance AI Engineer: Data Pipelines & RAG Amsterdam",
            "Junior Finance AI Engineer: Data Pipelines & RAG",
        ),
        (  # 4018
            "AI/Machine Learning Engineer III (Hybrid NYC or Reno, NV)",
            "AI/Machine Learning Engineer III",
        ),
        (  # 4011
            "Solutions Engineer: Python, SQL & AI Prototyping | NYC (FiDi)",
            "Solutions Engineer: Python, SQL & AI Prototyping",
        ),
        (  # 3645
            "Agentic AI Engineer (Hybrid Boston or Webster, Massachusetts)",
            "Agentic AI Engineer",
        ),
        ("Director, AI Engineer - Boston, Massachusetts", "Director, AI Engineer"),  # 3857
        (  # 3342
            "Senior AI Full Stack Engineer (Product Engineering) Amsterdam, The Netherlands",
            "Senior AI Full Stack Engineer (Product Engineering)",
        ),
        ("Machine Learning Engineer/SRE-100% Remote", "Machine Learning Engineer/SRE"),  # 1565
        ("Software AI Engineer Python, Remote", "Software AI Engineer Python"),  # 2735
    ],
)
def test_hir1129_places_and_remote_go_only_when_places_may_go(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == raw
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


def test_hir1129_a_skill_list_and_a_cut_off_employer_go_and_the_job_is_an_ml_engineer(conn):
    raw = (  # 4464
        "Advanced Machine Learning Engineer (PyTorch, TensorFlow, Snowflake, Databricks"
        " & Python MLOps) | Amp"
    )
    ingest_one(
        conn,
        Posting("url", "", "https://x/4464", "AmperaTech AI", raw, "New York, NY", JD),
        when="2026-12-18T00:00:00Z",
    )
    row = conn.execute("SELECT title, family FROM job").fetchone()
    assert (row["title"], row["family"]) == ("Advanced Machine Learning Engineer", "ml-engineer")
    # A job stored before this fix is corrected, track included, by the title repair.
    conn.execute("UPDATE job SET title = ?, family = 'ml-platform'", (raw,))
    assert [l.new for l in repair_titles(conn)] == ["Advanced Machine Learning Engineer"]
    assert conn.execute("SELECT family FROM job").fetchone()["family"] == "ml-engineer"


@pytest.mark.parametrize(
    ("title", "company"),
    [
        # the ticket's three, and stored titles whose words name the work
        ("AI Engineer — GenAI, Data & Cloud", None),
        ("Senior AI Engineer — AI/GenAI for Ad Tech", None),
        ("AI Engineer - Enterprise AI Risk", None),
        ("Principal Machine Learning Scientist, Growth & Customer Impact", None),
        ("Principal AI/ML Engineer – Production AI at Scale", None),
        ("Principal AI Engineer, Generative Models at Scale", None),
        ("Principal Machine Learning Engineer (Advanced Threat Protection)", None),
        ("Staff Applied Scientist, Location Intelligence", None),
        ("Senior AI/ML Software Engineer - Cloud & Remote", None),
        ("AI Engineer: Cloud & Remote", None),
        ("AI Engineer: Head of Amsterdam", None),
        ("AI Engineer: Remote", None),
        ("AI Engineering Manager | Platform", "Acme"),
        ("AI Engineer | Amp", "Acme"),
        ("AI Engineer | Acme", "Acme Robotics"),
        ("Applied AI Engineer, Startups", None),
        ("AI Engineer Intern / 2027", None),
        ("Machine Learning Engineer (Robot Learning, World Models, Reinforcement Learning)", None),
        # the list or the slogan is the only part that names AI
        ("Software Engineer (PyTorch, TensorFlow, Snowflake & MLOps)", None),
        ("Software Engineer Build AI That Scales", None),
        ("Backend Engineer Agentic Ad-Tech Startup", None),
    ],
)
def test_hir1129_real_parts_of_a_title_stay(title, company):
    assert clean_title(title, company=company) == title


def test_hir1129_a_place_the_place_rules_read_stays():
    # A bare "Remote" location: the city in the title is what places the job.
    title = "Senior AI Engineer (m/f/d), Hamburg location"
    assert stored_title("Remote", title, "Python engineers wanted.") == title
    assert stored_title("Hamburg", title, "Python engineers wanted.") == title[:26]


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("AI Engineer \ue089 Agentic Ad-Tech Startup", "AI Engineer"),  # 4477, as stored
        ("\uf0b7AI\ue000Engineer\uf8ff", "AI Engineer"),
    ],
)
def test_hir1129_a_private_use_character_counts_as_a_space(raw, want):
    for keep_places in (False, True):
        assert clean_title(raw, keep_places=keep_places) == want
    assert stored_title("San Francisco", raw, "Python engineers wanted.") == want


# --- HIR-1225: a labelled location, who may apply, "gesucht", a lone star, a hidden character ---


@pytest.mark.parametrize(
    ("location", "raw", "want"),
    [
        (  # 4579
            "Boston, MA",
            "Data Scientist / Machine Learning Engineer Location : Boston MA or Charlotte",
            "Data Scientist / Machine Learning Engineer",
        ),
        (  # 4591
            "Los Angeles, CA",
            "AI Engineer – Agentic AI | USA (PST Candidates Only)",
            "AI Engineer – Agentic AI",
        ),
        (  # 4618, with the control character the live title most likely hides
            "München",
            "Senior Software Engineer \x96 Full Stack & AI (m/w/d)",
            "Senior Software Engineer Full Stack & AI (m/w/d)",
        ),
        ("München", "AI & Knowledge Graph Architect*", "AI & Knowledge Graph Architect"),  # 4619
        (  # 4622
            "Berlin",
            "Computer Vision / ML Engineer (m/w/d) gesucht",
            "Computer Vision / ML Engineer (m/w/d)",
        ),
        (  # 3945
            "Austin, TX",
            "Lead AI Engineer with MLOps , need locals only",
            "Lead AI Engineer with MLOps",
        ),
        (  # 1640
            "Boston, MA",
            "AI Platform Engineer With ROPES ASSESSMENT REQUIRED",
            "AI Platform Engineer",
        ),
    ],
)
def test_hir1225_titles_come_out_clean(location, raw, want):
    assert stored_title(location, raw, "Python engineers wanted.") == want
    assert clean_title(want) == want


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (
            "Software Engineer Location: Berlin | Machine Learning",
            "Software Engineer | Machine Learning",
        ),
        (
            "Software Engineer, Location: Berlin (Machine Learning)",
            "Software Engineer (Machine Learning)",
        ),
        ("ML Engineer - Location: Berlin - Agentic AI", "ML Engineer - Agentic AI"),
        ("Data Scientist Location: Berlin (m/w/d)", "Data Scientist (m/w/d)"),
        # no place after the label, or more than a place: nothing goes
        (
            "Solution Engineer - Location: Intelligence Platform",
            "Solution Engineer - Location: Intelligence Platform",
        ),
        (
            "Software Engineer Location: Berlin, Machine Learning",
            "Software Engineer Location: Berlin, Machine Learning",
        ),
    ],
)
def test_hir1225_only_the_place_after_the_location_label_goes(raw, want):
    assert stored_title("Berlin", raw, "Python engineers wanted.") == want
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


def test_hir1225_a_specialty_after_a_labelled_place_keeps_its_track():
    raw = "Software Engineer Location: Berlin | Machine Learning"
    assert family_of(stored_title("Berlin", raw, "Python.")) == "ai-engineer"


def test_hir1225_dringend_gesucht_and_a_windows_apostrophe():
    assert clean_title("ML Engineer (m/w/d) dringend gesucht") == "ML Engineer (m/w/d)"
    assert clean_title("AI Engineer - Women\x92s Health") == "AI Engineer - Women’s Health"


@pytest.mark.parametrize(
    "hidden", ["\x96", "\x00", "\x7f", "\u200e", "\u202c", "\ue089", "\U000e0041"]
)
def test_hir1225_any_hidden_character_leaves_one_space(hidden):
    assert clean_title(f"Software Engineer {hidden} Full Stack") == "Software Engineer Full Stack"


@pytest.mark.parametrize(
    "title",
    [
        "Senior Data Engineer* / Machine Learning Engineer*",  # 134: a gender star on each noun
        "Staff Applied Scientist, Location Intelligence",  # 1682: a field, not a label
        "Forward Deployed Engineer (Audit experience required)",  # 3044
        "AI FDE Engineer - Banking Client Experience Required",  # 3703
        "AI Engineer with Risk Assessment",
    ],
)
def test_hir1225_real_parts_of_a_title_stay(title):
    assert clean_title(title) == title


def test_hir1225_a_place_the_place_rules_read_stays():
    # Location "Remote": without "USA" the job would move to Remote (EU), so it stays.
    raw = "AI Engineer – Agentic AI | USA (PST Candidates Only)"
    text = "Python engineers wanted."
    new = stored_title("Remote", raw, text)
    assert "USA" in new
    assert geo.places_of("Remote", new, text) == geo.places_of("Remote", raw, text)


# --- HIR-990: a SmartRecruiters page's headline is not the job title -----------------------

SR_URL = (
    "https://jobs.smartrecruiters.com/SAPITBusinessSysteme/744000167218589-senior-ai-scientist"
    "-f-m-d-for-the-genai4abap-emea-team"
)
SR_HEADLINE = (
    "SAP IT Business Systeme Senior AI Scientist (f/m/d) for the GenAI4ABAP EMEA team"
    " | SmartRecruiters"
)
SR_TITLE = "Senior AI Scientist (f/m/d) for the GenAI4ABAP EMEA team"


@pytest.mark.parametrize(
    "raw, url, clean",
    [
        (SR_HEADLINE, SR_URL, SR_TITLE),  # job 1086, as added on 17 Dec
        (SR_TITLE, SR_URL, SR_TITLE),  # already clean: unchanged
        # The link names another employer: only the tail goes, the words in front stay.
        (
            "Acme Senior AI Scientist | SmartRecruiters",
            "https://jobs.smartrecruiters.com/OtherCo/1-x",
            "Acme Senior AI Scientist",
        ),
        # No "| SmartRecruiters" tail: words that spell the employer are kept.
        ("SAP AI Engineer", "https://jobs.smartrecruiters.com/SAP/1-x", "SAP AI Engineer"),
        # Not a SmartRecruiters link: the headline rule does not apply.
        (
            "SAP IT Business Systeme Senior AI Scientist | SmartRecruiters",
            "https://acme.com/SAPITBusinessSysteme/1",
            "SAP IT Business Systeme Senior AI Scientist | SmartRecruiters",
        ),
    ],
)
def test_smartrecruiters_headline(raw, url, clean):
    assert stored_title("Berlin, Germany", raw, JD, "SAP", [url]) == clean


def test_smartrecruiters_job_is_stored_with_the_title_only_and_repair_fixes_a_stored_one(conn):
    ingest_one(
        conn,
        Posting("url", "", SR_URL, "SAP", SR_HEADLINE, "Berlin, Germany", JD),
        when="2026-12-17T00:00:00Z",
    )
    assert [r["title"] for r in conn.execute("SELECT title FROM job")] == [SR_TITLE]
    # A job stored before this fix (job 1086 on the Mac) is corrected by the title repair.
    conn.execute("UPDATE job SET title = ?", (SR_HEADLINE,))
    assert [(l.old, l.new) for l in repair_titles(conn)] == [(SR_HEADLINE, SR_TITLE)]
    assert [r["title"] for r in conn.execute("SELECT title FROM job")] == [SR_TITLE]


# --- HIR-1074: SmartRecruiters links whose company slug carries trailing digits -----------


@pytest.mark.parametrize(
    ("raw", "url", "company", "clean"),
    [
        # Ticket evidence: trailing single-digit company slugs strip the leading employer.
        (
            "Ubisoft Senior Gameplay Animator (First-Person) – [Far Cry] | SmartRecruiters",
            "https://jobs.smartrecruiters.com/Ubisoft2/744000167723016",
            "Ubisoft",
            "Senior Gameplay Animator (First-Person) – [Far Cry]",
        ),
        (
            "Sopra Steria Analyste – Soutien aux ateliers digitaux | SmartRecruiters",
            "https://jobs.smartrecruiters.com/SopraSteria1/744000167733987",
            "Sopra Steria",
            "Analyste – Soutien aux ateliers digitaux",
        ),
        (
            "AECOM AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/AECOM2/744000167723016",
            "AECOM",
            "AI Engineer",
        ),
        # Control: no trailing digit continues to work.
        (
            "Bosch Group AI Forward Deployed Engineer (f/m/div.) | SmartRecruiters",
            "https://jobs.smartrecruiters.com/BoschGroup/744000167768204",
            "Bosch Group",
            "AI Forward Deployed Engineer (f/m/div.)",
        ),
        # Multi-digit suffixes on the link slug.
        (
            "Ubisoft Senior AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/Ubisoft12/744000167723016",
            "Ubisoft",
            "Senior AI Engineer",
        ),
        (
            "Sopra Steria ML Engineer | SmartRecruiters",
            "https://careers.smartrecruiters.com/SopraSteria2026/744000167733987",
            "Sopra Steria",
            "ML Engineer",
        ),
        # Company names that legitimately include or end in digits: exact match works first.
        (
            "3M Senior AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/3M/744000167700001",
            "3M",
            "Senior AI Engineer",
        ),
        (
            "C3 Senior AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/C3/744000167700002",
            "C3",
            "Senior AI Engineer",
        ),
        (
            "Formula 1 AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/Formula1/744000167700003",
            "Formula 1",
            "AI Engineer",
        ),
        (
            "AI2 Research Scientist | SmartRecruiters",
            "https://jobs.smartrecruiters.com/AI2/744000167700004",
            "AI2",
            "Research Scientist",
        ),
        # Negative guards: short digit-stripped bases (< 3 chars) must not strip role words.
        (
            "C++ Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/C3/744000167700005",
            "C3",
            "C++ Engineer",
        ),
        (
            "AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/AI2/744000167700006",
            "AI2",
            "AI Engineer",
        ),
        # All-digit slug: only the SmartRecruiters tail goes.
        (
            "Senior AI Engineer | SmartRecruiters",
            "https://jobs.smartrecruiters.com/12345/744000167700007",
            "12345",
            "Senior AI Engineer",
        ),
        # Link with trailing digit names another employer: words in front stay.
        (
            "Acme Senior AI Scientist | SmartRecruiters",
            "https://jobs.smartrecruiters.com/OtherCo2/1-x",
            "Acme",
            "Acme Senior AI Scientist",
        ),
        # No "| SmartRecruiters" tail: employer words in front stay even with a trailing-digit link.
        (
            "Ubisoft AI Engineer",
            "https://jobs.smartrecruiters.com/Ubisoft2/1-x",
            "Ubisoft",
            "Ubisoft AI Engineer",
        ),
        # Employer is the only word before "| SmartRecruiters": never empties the title.
        (
            "Ubisoft | SmartRecruiters",
            "https://jobs.smartrecruiters.com/Ubisoft2/1-x",
            "Ubisoft",
            "Ubisoft",
        ),
    ],
)
def test_hir1074_smartrecruiters_trailing_digit_slugs(raw, url, company, clean):
    assert stored_title("Berlin, Germany", raw, JD, company, [url]) == clean
    assert stored_title("Berlin, Germany", clean, JD, company, [url]) == clean


def test_hir1074_smartrecruiters_trailing_digit_merges_with_search_copy_and_repairs(conn):
    sr_url = "https://jobs.smartrecruiters.com/AECOM2/744000167723016"
    raw = "AECOM AI Engineer | SmartRecruiters"
    first = ingest_one(
        conn,
        Posting("url", "", sr_url, "AECOM", raw, "Berlin, Germany", JD),
        when="2026-12-18T00:00:00Z",
    )
    assert [r["title"] for r in conn.execute("SELECT title FROM job")] == ["AI Engineer"]

    # A search-service copy with the clean title and a different short text merges into job 1.
    other_text = "Short summary for AECOM AI Engineer in Berlin."
    second = ingest_one(
        conn,
        Posting(
            "jsearch",
            "aecom-1",
            "https://example.com/aecom",
            "AECOM",
            "AI Engineer",
            "Berlin",
            other_text,
        ),
        when="2026-12-18T01:00:00Z",
    )
    assert second.job_id == first.job_id
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1

    # Title repair also fixes an existing row whose raw headline was stored with a trailing-digit link.
    conn.execute("UPDATE job SET title = ? WHERE id = ?", (raw, first.job_id))
    assert [(l.old, l.new) for l in repair_titles(conn)] == [(raw, "AI Engineer")]
    assert [r["title"] for r in conn.execute("SELECT title FROM job")] == ["AI Engineer"]


# HIR-927: a slogan, keyword list or ":" phrase that is the only part naming AI stays ---------

_HIR927 = [
    ("Software Engineer — Build AI That Ships", "ai-engineer"),
    ("Backend Engineer - LLMs, Agentic AI, Python", "ai-engineer"),
    ("Staff Software Engineer (PyTorch, MLOps, Kubernetes)", "ml-platform"),
    ("Platform Engineer | You'll Build LLM Agents", "ml-platform"),
    ("Software Engineer: Lead Our AI Roadmap", "ai-engineer"),
]


@pytest.mark.parametrize(("raw", "family"), _HIR927)
def test_hir927_the_only_ai_words_are_kept_and_decide_the_family(raw, family):
    for keep_places in (False, True):
        tidy = clean_title(raw, keep_places=keep_places)
        assert tidy == raw
        assert family_of(tidy) == family


@pytest.mark.parametrize(("raw", "family"), _HIR927)
def test_hir927_ingest_files_the_job_under_its_ai_family(conn, raw, family):
    res = ingest_one(
        conn,
        Posting("greenhouse", "927", "https://x/927", "Acme", raw, "Berlin, Germany", JD),
        when="2026-12-17T00:00:00Z",
    )
    row = conn.execute("SELECT title, family FROM job WHERE id=?", (res.job_id,)).fetchone()
    assert (row["title"], row["family"]) == (raw, family)


def test_hir927_a_place_after_the_ai_slogan_still_goes():
    raw = "Software Engineer — Build AI That Ships - Berlin"
    assert clean_title(raw) == "Software Engineer — Build AI That Ships"


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        # nothing in the cut part names AI: still cut
        ("Software Engineer — Power the Future of Travel", "Software Engineer"),
        ("Backend Engineer | Join Our Growing Team", "Backend Engineer"),
        ("Software Engineer: From Prototype to Production", "Software Engineer"),
        ("Software Engineer: Lead Our Payments Roadmap", "Software Engineer"),
        ("Platform Engineer - Python, Kubernetes, Terraform", "Platform Engineer"),
        # the title in front names AI itself: the AI slogan or list still goes
        ("AI Engineer | Build AI That Ships", "AI Engineer"),
        ("Spatial AI Engineer: From Vision Breakthroughs to Product", "Spatial AI Engineer"),
        ("ML Engineer - LLMs, Agentic AI, Python", "ML Engineer"),
        ("AI Engineering Manager: Lead Production-Ready AI", "AI Engineering Manager"),
    ],
)
def test_hir927_other_slogans_and_lists_still_go(raw, want):
    assert clean_title(raw) == want


# HIR-1224 (bug hunt): the stored company is the employer's short name, and a title can still
# end in the longer one the feed gave.
@pytest.mark.parametrize("shape", ["{} at {}", "{} - {}", "{} | {}", "{} at {} Chicago, IL"])
@pytest.mark.parametrize(
    "longer, stored",
    [
        ("Slalom Consulting", "Slalom"),
        ("IMC Trading", "IMC"),
        ("Visa U.S.A. Inc.", "Visa"),
        ("General Motors (GM)", "General Motors"),
        ("Amazon Web Services (AWS)", "Amazon Web Services"),
        ("PricewaterhouseCoopers GmbH WPG", "PwC"),
        ("SIGNAL IDUNA Krankenversicherung a. G.", "SIGNAL IDUNA"),
        ("United", "United Airlines"),
        ("E-Solutions, Inc.", "via E-Solutions"),
    ],
)
def test_the_employers_longer_name_goes_from_the_title_too(longer, stored, shape):
    assert clean_title(shape.format("AI Engineer", longer), company=stored) == "AI Engineer"


@pytest.mark.parametrize(
    "title, company",
    [
        ("AI Engineer - Slalom Consulting", "Acme"),
        ("AI Engineer - Consulting", "Slalom"),
        ("Research Scientist - Applied", "Applied Intuition"),
        ("ML Engineer - Robotics", "via Robotics Technologies"),
        # A product or a brand is not the employer's own name (the second bug hunt).
        ("AI Engineer - Kimchi", "Cast AI"),
        ("AI Engineer - Facebook", "Meta"),
        ("AI Engineer - AWS", "Amazon Web Services"),
        ("AI Engineer - Builders", "Superpower Hub"),
        ("AI Engineer - Shield", "Shield AI"),
        # The second word of a longer name on its own is a team.
        ("AI Engineer at Slalom - Consulting", "Slalom"),
        ("Software Engineer at IMC - Trading", "IMC"),
        ("Software Engineer - Engineering", "Pinterest"),
        ("AI Engineer - United Club", "United Airlines"),
        ("AI Engineer | Price", "PwC"),
    ],
)
def test_a_title_piece_that_is_not_the_employers_other_name_stays(title, company):
    assert clean_title(title, company=company) == title


@pytest.mark.parametrize(
    "company, stored",
    [
        ("Slalom Consulting", "Slalom"),
        ("IMC Trading", "IMC"),
        ("Anduril Industries", "Anduril"),
        ("Hyatt Hotels Corporation", "Hyatt"),
    ],
)
def test_ingest_cleans_the_feeds_longer_name_and_keeps_one_job(conn, company, stored):
    other = "We build search for shops in Python. You own the ranking models and their tests."
    first = ingest_one(
        conn, Posting("greenhouse", "1", "https://x/1", company, "AI Engineer", "Berlin", JD)
    )
    for n, title in enumerate((f"AI Engineer - {company}", f"AI Engineer at {company}"), 2):
        again = ingest_one(
            conn, Posting("jsearch", str(n), f"https://y/{n}", company, title, "Berlin", other)
        )
        assert again.job_id == first.job_id
    rows = conn.execute("SELECT company, title FROM job").fetchall()
    assert [tuple(r) for r in rows] == [(stored, "AI Engineer")]


def test_repair_cleans_a_stored_title_that_kept_the_longer_name(conn):
    conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, family,"
        " first_seen, last_seen) VALUES ('Slalom', 'AI Engineer at Slalom Consulting', 'x',"
        " 'Berlin', 'Berlin', ?, 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (JD,),
    )
    assert [line.new for line in repair_titles(conn)] == ["AI Engineer"]
    assert repair_titles(conn) == []


@pytest.mark.parametrize("company, brand", [("Cast AI", "Kimchi"), ("Meta", "Facebook")])
def test_ingest_keeps_a_products_job_apart_from_the_employers_other_job(conn, company, brand):
    other = (
        f"You run inference serving for {brand}: GPU autoscaling, request routing and a "
        "control plane in Go. You own latency and cost for every model we host."
    )
    for n, (title, text) in enumerate((("AI Engineer", JD), (f"AI Engineer - {brand}", other)), 1):
        ingest_one(
            conn, Posting("greenhouse", str(n), f"https://x/{n}", company, title, "Berlin", text)
        )
    rows = conn.execute("SELECT company, title FROM job ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [
        (company, "AI Engineer"),
        (company, f"AI Engineer - {brand}"),
    ]


@pytest.mark.parametrize("keep", [True, False])
@pytest.mark.parametrize(
    "title",
    ["AI Engineer - United States", "AI Engineer (United Kingdom)", "AI Engineer, United States"],
)
def test_united_airlines_titles_read_a_country_as_any_employers_do(title, keep):
    want = clean_title(title, keep_places=keep, company="Acme")
    assert clean_title(title, keep_places=keep, company="United Airlines") == want


# HIR-894: sales-line and Job-in cuts never change the track, drop a trailing specialism,
# or cut team names like "Deploy Team". ------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "want_family"),
    [
        # Evidence table rows where cutting the sales line would change the career track.
        ("AI Engineer - Deploy ML Platform", "ml-platform"),
        ("AI Engineer: Deploy LLMs, Forward Deployed", "forward-deployed-engineer"),
        # Chandler's 16 Dec cases: _NAMES_AI accepts RAG/MLE, but family_of needs the tail.
        ("Software Engineer (RAG) — Power AI at Scale", "ai-engineer"),
        ("Software Engineer (MLE) — Power AI at Scale", "ml-engineer"),
        ("Software Engineer (RAG) — LA, ML & Cloud", "ai-engineer"),
        ("Software Engineer (RAG) — Legal AI Startup", "ai-engineer"),
    ],
)
@pytest.mark.parametrize("keep_places", [False, True])
def test_hir894_a_cut_that_would_change_the_track_is_not_made(title, want_family, keep_places):
    assert family_of(title) == want_family
    cleaned = clean_title(title, keep_places=keep_places)
    assert cleaned == title
    assert family_of(cleaned) == want_family
    assert clean_title(cleaned, keep_places=keep_places) == cleaned


@pytest.mark.parametrize(
    ("raw", "want", "want_keep_places"),
    [
        (
            "AI Engineer | Job in Berlin | Computer Vision",
            "AI Engineer | Computer Vision",
            "AI Engineer | Job in Berlin | Computer Vision",
        ),
        (
            "AI Engineer: Deploy LLMs - Computer Vision",
            "AI Engineer - Computer Vision",
            "AI Engineer - Computer Vision",
        ),
        (  # job 2627: no separator before "German Careers", so it still goes in full.
            "(Junior) Machine Learning Engineer (all genders). Job in Hamburg German Careers",
            "(Junior) Machine Learning Engineer (all genders)",
            "(Junior) Machine Learning Engineer (all genders). Job in Hamburg German Careers",
        ),
    ],
)
def test_hir894_only_the_matched_part_is_cut_up_to_the_next_separator(raw, want, want_keep_places):
    assert clean_title(raw) == want
    assert clean_title(want) == want
    assert clean_title(raw, keep_places=True) == want_keep_places
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    "title",
    [
        "ML Engineer - Deploy Team",
        "ML Engineer: Deploy Team",
        "ML Engineer - Deploy Core Team",
        "ML Engineer - Deploy Squad",
        "ML Engineer - Deploy Group",
        "ML Engineer - Deploy Org",
        "ML Engineer - Deploy Unit",
        "ML Engineer - Deploy Engineering",
        "ML Engineer - Deploy Infrastructure",
        "AI Engineer - Deploy Tooling",
    ],
)
@pytest.mark.parametrize("keep_places", [False, True])
def test_hir894_deploy_team_and_similar_team_names_stay(title, keep_places):
    assert clean_title(title, keep_places=keep_places) == title


def test_hir894_specialism_after_colon_sales_line_prevents_merging_two_jobs(conn):
    cv_text = (
        "You train and evaluate computer vision detection models in PyTorch for warehouse cameras. "
        "You own dataset curation, augmentation and latency benchmarks on edge GPUs."
    )
    ingest_one(
        conn,
        Posting("greenhouse", "1", "https://x/1", "Acme", "AI Engineer", "Berlin", JD),
    )
    ingest_one(
        conn,
        Posting(
            "greenhouse",
            "2",
            "https://x/2",
            "Acme",
            "AI Engineer: Deploy LLMs - Computer Vision",
            "Berlin",
            cv_text,
        ),
    )
    rows = conn.execute("SELECT title, family FROM job ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [
        ("AI Engineer", "ai-engineer"),
        ("AI Engineer - Computer Vision", "ai-engineer"),
    ]


# HIR-962: German hanging hyphens after joining words ----------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer (w/m/d) Datenmanagement sowie -Analyse",
        "AI Engineer (w/m/d) Datenmanagement bzw. -Analyse",
        "AI Engineer (w/m/d) Datenmanagement bis -Analyse",
        "AI Engineer Data Management and -Analysis",
        "AI Engineer (w/m/d) Datenbanken und -Analyse",
        "AI Engineer (w/m/d) Datenbanken oder -Analyse",
        "AI Engineer (w/m/d) Datenbanken UND -ANALYSE",
        "AI Engineer (w/m/d) Datenbanken ODER -ANALYSE",
        "AI Engineer (w/m/d) Datenmanagement SOWIE -ANALYSE",
        "AI Engineer (w/m/d) Datenmanagement BZW. -ANALYSE",
        "AI Engineer (w/m/d) Datenmanagement BIS -ANALYSE",
        "AI Engineer Data Management AND -ANALYSIS",
        "AI Engineer (w/m/d) Datenmanagement Sowie -Analyse",
        "AI Engineer (w/m/d) Datenmanagement Bzw. -Analyse",
        "AI Engineer (w/m/d) Datenbanken -analyse",
    ],
)
@pytest.mark.parametrize("keep_places", [False, True])
def test_hir962_hanging_hyphen_stays_attached_after_joining_words(title, keep_places):
    assert clean_title(title, keep_places=keep_places) == title


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (
            "AI ENGINEER DATENBANKEN UND -ANALYSE",
            "AI Engineer Datenbanken und -Analyse",
        ),
        (
            "AI ENGINEER DATENBANKEN ODER -ANALYSE",
            "AI Engineer Datenbanken Oder -Analyse",
        ),
        (
            "AI ENGINEER DATENMANAGEMENT SOWIE -ANALYSE",
            "AI Engineer Datenmanagement Sowie -Analyse",
        ),
        (
            "AI ENGINEER DATENMANAGEMENT BZW. -ANALYSE",
            "AI Engineer Datenmanagement Bzw. -Analyse",
        ),
        (
            "AI ENGINEER DATENMANAGEMENT BIS -ANALYSE",
            "AI Engineer Datenmanagement Bis -Analyse",
        ),
        (
            "AI ENGINEER DATA MANAGEMENT AND -ANALYSIS",
            "AI Engineer Data Management and -Analysis",
        ),
    ],
)
def test_hir962_all_caps_hanging_hyphen_stays_attached(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want
    assert clean_title(want) == want


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("AI Engineer -Microsoft AI tools", "AI Engineer - Microsoft AI tools"),
        ("ML Engineer Backend -Microsoft AI tools", "ML Engineer Backend - Microsoft AI tools"),
        ("AI Engineer Fund -Microsoft AI tools", "AI Engineer Fund - Microsoft AI tools"),
        ("AI Engineer Coder -Microsoft AI tools", "AI Engineer Coder - Microsoft AI tools"),
    ],
)
def test_hir962_missing_space_after_dash_still_fixed(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want
    assert clean_title(want) == want


# HIR-648: remaining stored-title junk from the 2026-12-05 and 2026-12-18 audits ------------


@pytest.mark.parametrize(
    ("raw", "company", "want", "want_keep_places"),
    [
        pytest.param(
            "Need AI-DLC Developer-NO C2C",
            "NorthITE",
            "AI-DLC Developer",
            "AI-DLC Developer",
            id="job_2111",
        ),
        pytest.param(
            "Marketing AI Marketing Engineer Remote (EU) or Hamburg office",
            "Nightlet",
            "Marketing AI Marketing Engineer",
            "Marketing AI Marketing Engineer Remote (EU) or Hamburg office",
            id="job_1598",
        ),
        pytest.param(
            "Remote A/AI ML Engineer - Staff, GenAI & Autonomy",
            None,
            "A/AI ML Engineer - Staff, GenAI & Autonomy",
            "Remote A/AI ML Engineer - Staff, GenAI & Autonomy",
            id="job_3120",
        ),
        pytest.param(
            "Remote-Friendly Staff Software Engineer – Internal AI Tools",
            "Royper Royco LLC",
            "Staff Software Engineer – Internal AI Tools",
            "Remote-Friendly Staff Software Engineer – Internal AI Tools",
            id="job_1787",
        ),
        pytest.param(
            "Sr. Director, AI Engineer (Remote Eligible)",
            "Capital One",
            "Sr. Director, AI Engineer",
            "Sr. Director, AI Engineer (Remote Eligible)",
            id="job_1668",
        ),
        pytest.param(
            "Staff AI Engineer (Remote Eligible)",
            "Capital One",
            "Staff AI Engineer",
            "Staff AI Engineer (Remote Eligible)",
            id="job_1845",
        ),
        pytest.param(
            "Senior Full-Stack AI Engineer — Shoreditch",
            "Owen Thomas | B Corp™",
            "Senior Full-Stack AI Engineer",
            "Senior Full-Stack AI Engineer — Shoreditch",
            id="job_1912",
        ),
        pytest.param(
            "Staff Machine Learning Engineer — Risk & AI OKX Est.",
            "via SportsTechJobs",
            "Staff Machine Learning Engineer — Risk & AI",
            "Staff Machine Learning Engineer — Risk & AI",
            id="job_3304",
        ),
        pytest.param(
            "Vision-Based AI Engineer (Remote/Hybrid) with Stock Options",
            "LaunchAI.work",
            "Vision-Based AI Engineer",
            "Vision-Based AI Engineer (Remote/Hybrid)",
            id="job_3138",
        ),
    ],
)
def test_hir648_remaining_dirty_titles_are_cleaned(raw, company, want, want_keep_places):
    assert clean_title(raw, company=company) == want
    assert clean_title(raw, keep_places=True, company=company) == want_keep_places
    assert clean_title(want, company=company) == want
    assert family_of(want, company) == family_of(raw, company)


@pytest.mark.parametrize(
    ("raw", "company", "want"),
    [
        pytest.param("AI Engineer · View role", "Point11", "AI Engineer", id="job_2138"),
        pytest.param(
            "Senior Backend Engineer (AI / LLM) · TypeScript / Node.js · Berlin / Remote"
            " · Baugewerbe / Construction",
            "Trust In SODA",
            "Senior Backend Engineer (AI / LLM)",
            id="job_2241",
        ),
        pytest.param(
            "Senior) AI Engineer; m/f/d Remote",
            "MAIA",
            "(Senior) AI Engineer (m/f/d)",
            id="job_713",
        ),
        pytest.param(
            "Applied AI Engineer | up to €180k", None, "Applied AI Engineer", id="job_2245"
        ),
        pytest.param(
            "CO Coinflow Financial Services 4 months ago Machine Learning Engineer",
            "Coinflow",
            "Machine Learning Engineer",
            id="job_1742",
        ),
        pytest.param(
            "Senior/Lead Machine Learning Engineer Flohealth Est. £125,000",
            "Flo Health",
            "Senior/Lead Machine Learning Engineer",
            id="job_2737",
        ),
        pytest.param(
            "NTT DATA Deutschland SE: Forward Deployed Engineer (w/m/x) - AI & Enterprise Solutions",
            "NTT DATA Deutschland SE",
            "Forward Deployed Engineer (w/m/x) - AI & Enterprise Solutions",
            id="job_359",
        ),
        pytest.param(
            "Junior) Machine Learning Engineer; m/w/d",
            "statworx",
            "(Junior) Machine Learning Engineer (m/w/d)",
            id="job_2821",
        ),
        pytest.param(
            "Senior ML Engineer — LLMs; x/f/m) Neu",
            "Doctolib",
            "Senior ML Engineer — LLMs (x/f/m)",
            id="job_873",
        ),
        pytest.param(
            "P Open role · via a16z Speedrun 3d ago Staff ML Engineer",
            "JoinStartup",
            "Staff ML Engineer",
            id="job_3263",
        ),
        pytest.param(
            "R-10068105 Senior Field Application Engineer - MPU & Embedded AI, Datacenter",
            "NXP Semiconductors",
            "Senior Field Application Engineer - MPU & Embedded AI, Datacenter",
            id="job_3300",
        ),
        pytest.param(
            "Gen AI Engineer - Austin, TX, Houston, TX, San Antonio",
            "TechniPros, LLC",
            "Gen AI Engineer",
            id="job_3269",
        ),
        pytest.param(
            '"Machine Learning Engineer (m/w/d)"',
            "Capital One",
            "Machine Learning Engineer (m/w/d)",
            id="job_3179",
        ),
        pytest.param(
            "AI/ML Engineer arbeitnow Melotech",
            None,
            "AI/ML Engineer",
            id="arbeitnow_tail",
        ),
    ],
)
def test_hir648_original_ticket_cases_stay_clean(raw, company, want):
    assert clean_title(raw, company=company) == want
    assert clean_title(want, company=company) == want
    assert family_of(want, company) == family_of(raw, company)


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("Engineer, Berlin (m/w/d)", "Engineer (m/w/d)"),
        ("AI Engineer, Berlin (m/w/d)", "AI Engineer (m/w/d)"),
        ("Senior AI Engineer, Frankfurt am Main (m/w/d)", "Senior AI Engineer (m/w/d)"),
        ("AI Engineer - Berlin (m/w/d)", "AI Engineer (m/w/d)"),
    ],
)
def test_hir648_place_before_gender_leaves_no_stray_comma(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == raw
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    "title",
    [
        "Remote Sensing ML Engineer",
        "Hybrid Cloud ML Engineer",
        "AI Engineer (Visa Eligible)",
        "AI Engineer Remote Infra",
        "AI Engineer Hybrid Cloud",
        "AI Engineer - Est. 2020",
        "AI Engineer (Est. 2020)",
        "AI Engineer with Equity Research",
        "AI Engineer with Options Pricing",
        "Software Engineer, Machine Learning (m/w/d)",
        "Needles AI Engineer",
    ],
)
def test_hir648_real_titles_are_left_alone(title):
    assert clean_title(title) == title
    assert clean_title(title, keep_places=True) == title


def test_hir648_repair_titles_tidies_stored_remaining_cases(conn):
    rows = [
        (2111, "NorthITE", "Need AI-DLC Developer-NO C2C", "Chicago", "Chicago", "ai-engineer"),
        (
            1598,
            "Nightlet",
            "Marketing AI Marketing Engineer Remote (EU) or Hamburg office",
            "Hamburg",
            "Hamburg • über JobLeads",
            "ai-engineer",
        ),
        (
            1787,
            "Royper Royco LLC",
            "Remote-Friendly Staff Software Engineer – Internal AI Tools",
            "Seattle",
            "Seattle",
            "ai-engineer",
        ),
        (
            1668,
            "Capital One",
            "Sr. Director, AI Engineer (Remote Eligible)",
            "San Jose",
            "San Jose",
            "ai-engineer",
        ),
        (
            1845,
            "Capital One",
            "Staff AI Engineer (Remote Eligible)",
            "New York",
            "New York",
            "ai-engineer",
        ),
        (
            1912,
            "Owen Thomas | B Corp™",
            "Senior Full-Stack AI Engineer — Shoreditch",
            "London",
            "London",
            "ai-engineer",
        ),
        (
            3304,
            "via SportsTechJobs",
            "Staff Machine Learning Engineer — Risk & AI OKX Est.",
            "San Jose",
            "San Jose",
            "ml-engineer",
        ),
        (
            3138,
            "LaunchAI.work",
            "Vision-Based AI Engineer (Remote/Hybrid) with Stock Options",
            "San Francisco",
            "San Francisco, CA",
            "ai-engineer",
        ),
    ]
    for jid, company, title, city, loc, fam in rows:
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, ?, ?, 'x', ?, ?, ?,"
            " ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (jid, company, title, city, loc, JD, fam),
        )
    lines = repair_titles(conn)
    got = {line.job_id: line.new for line in lines}
    assert got == {
        2111: "AI-DLC Developer",
        1598: "Marketing AI Marketing Engineer",
        1787: "Staff Software Engineer – Internal AI Tools",
        1668: "Sr. Director, AI Engineer",
        1845: "Staff AI Engineer",
        1912: "Senior Full-Stack AI Engineer",
        3304: "Staff Machine Learning Engineer — Risk & AI",
        3138: "Vision-Based AI Engineer (Remote/Hybrid)",
    }
    assert repair_titles(conn) == []


# HIR-929: German hanging-hyphen working-hours/mode tails ("Voll- oder Teilzeit", …) --------


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("AI Engineer (m/w/d) - Voll- oder Teilzeit", "AI Engineer (m/w/d)"),
        ("AI Engineer (m/w/d) – Voll- und Teilzeit", "AI Engineer (m/w/d)"),
        ("Data Scientist (m/w/d) in Voll- oder Teilzeit", "Data Scientist (m/w/d)"),
        ("Data Scientist (m/w/d) - Teil- oder Vollzeit", "Data Scientist (m/w/d)"),
        ("KI-Entwickler (m/w/d) – Remote- oder Hybrid", "KI-Entwickler (m/w/d)"),
        ("AI Engineer (m/w/d) - Voll- oder Teilzeit (40h)", "AI Engineer (m/w/d)"),
        ("AI Engineer (m/w/d) (Voll- oder Teilzeit)", "AI Engineer (m/w/d)"),
        ("Data Scientist in Voll- oder Teilzeit", "Data Scientist"),
        ("AI Engineer (m/w/d) – Voll- oder Teilzeit – NLP", "AI Engineer (m/w/d) – NLP"),
        ("AI Engineer (m/w/d) – Remote- oder Hybrid – NLP", "AI Engineer (m/w/d) – NLP"),
        ("AI Engineer (m/w/d) - Voll- bzw. Teilzeit", "AI Engineer (m/w/d)"),
        ("AI Engineer (m/w/d) - Voll- sowie Teilzeit", "AI Engineer (m/w/d)"),
        ("AI Engineer (m/w/d) - Voll- / Teilzeit", "AI Engineer (m/w/d)"),
        ("AI Engineer - Full- or Part-Time", "AI Engineer"),
    ],
)
def test_hir929_hanging_hyphen_hours_and_mode_tails_are_removed(raw, want):
    assert clean_title(raw) == want
    assert clean_title(want) == want
    assert clean_title(raw, keep_places=True) == raw
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    "title",
    [
        "Front- und Backend Engineer",
        "Pre- und Post-Sales AI Engineer",
        "Hard- und Software AI Engineer",
        "AI Engineer - Front- und Backend",
        "AI Engineer - Pre- und Post-Training",
        "Data Scientist in Machine Learning",
        "AI Engineer in Remote Sensing",
        "AI Engineer in Hybrid Cloud",
        "AI Engineer in 2026",
    ],
)
def test_hir929_compound_roles_and_real_in_phrases_are_left_alone(title):
    assert clean_title(title) == title
    assert clean_title(title, keep_places=True) == title


def test_hir929_stored_title_keeps_phrase_when_place_rules_need_it():
    raw = "KI-Entwickler (m/w/d) – Remote – Voll- oder Teilzeit"
    assert stored_title(None, raw, "Wir bauen KI-Modelle.") == raw
    assert stored_title("Berlin", raw, "Wir bauen KI-Modelle in Berlin.") == "KI-Entwickler (m/w/d)"
    assert (
        stored_title(
            "Berlin",
            "KI-Entwickler (m/w/d) – Remote- oder Hybrid",
            "Wir bauen KI-Modelle in Berlin.",
        )
        == "KI-Entwickler (m/w/d)"
    )


def test_hir929_repair_titles_cleans_stored_hanging_hyphen_tails(conn):
    rows = [
        (5001, "AI Engineer (m/w/d) - Voll- oder Teilzeit", "ai-engineer"),
        (5002, "Data Scientist (m/w/d) in Voll- oder Teilzeit", "data-scientist"),
        (5003, "KI-Entwickler (m/w/d) – Remote- oder Hybrid", "ai-engineer"),
    ]
    for jid, title, fam in rows:
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme GmbH', ?, 'x', 'Berlin', 'Berlin',"
            " ?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (jid, title, JD, fam),
        )
    lines = repair_titles(conn)
    assert {line.job_id: line.new for line in lines} == {
        5001: "AI Engineer (m/w/d)",
        5002: "Data Scientist (m/w/d)",
        5003: "KI-Entwickler (m/w/d)",
    }
    assert repair_titles(conn) == []


# HIR-930: small leftovers (currency-less salary, [Remote]/[Berlin], remote möglich / in Teilzeit,
# Apply now!, leading Remote before Data/Research/KI, emoji) ---------------------------------


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("AI Engineer – 90K + equity", "AI Engineer"),
        ("AI Engineer - Up to 120k", "AI Engineer"),
        ("AI Engineer – 80k-100k", "AI Engineer"),
        ("AI Engineer [90K]", "AI Engineer"),
        ("AI Engineer | Apply now!", "AI Engineer"),
        ("AI Engineer | Hiring now!", "AI Engineer"),
        ("AI Engineer (Apply now!)", "AI Engineer"),
        ("[Apply now!] AI Engineer", "AI Engineer"),
        ("🚀 AI Engineer", "AI Engineer"),
        ("AI Engineer (f/m/d) 🚀", "AI Engineer (f/m/d)"),
        ("🔥 Senior ML Engineer ✨", "Senior ML Engineer"),
    ],
)
def test_hir930_non_place_leftovers_are_removed_even_when_keeping_places(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("AI Engineer [Remote]", "AI Engineer"),
        ("[Remote] AI Engineer", "AI Engineer"),
        ("AI Engineer [Berlin]", "AI Engineer"),
        ("[Berlin] AI Engineer", "AI Engineer"),
        ("AI Engineer [Remote] [Berlin]", "AI Engineer"),
        ("[Remote] [Berlin] AI Engineer", "AI Engineer"),
        ("Data Scientist (m/w/d) – remote möglich", "Data Scientist (m/w/d)"),
        ("Data Scientist (m/w/d) in Teilzeit", "Data Scientist (m/w/d)"),
        ("Remote Data Scientist", "Data Scientist"),
        ("Remote Research Scientist", "Research Scientist"),
        ("Remote KI-Entwickler", "KI-Entwickler"),
    ],
)
def test_hir930_place_and_mode_leftovers_respect_keep_places(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == raw
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    ("raw", "want", "want_keep_places"),
    [
        ("🚀 Remote AI Engineer", "AI Engineer", "Remote AI Engineer"),
        ("🚀 [Remote] AI Engineer", "AI Engineer", "[Remote] AI Engineer"),
        ("AI Engineer [Remote, 90K]", "AI Engineer", "AI Engineer [Remote]"),
        ("AI Engineer [Remote / 90K]", "AI Engineer", "AI Engineer [Remote]"),
        ("AI Engineer [Remote: 90K]", "AI Engineer", "AI Engineer [Remote]"),
        ("AI Engineer [Remote; 90K]", "AI Engineer", "AI Engineer [Remote]"),
    ],
)
def test_hir930_leading_emoji_or_salary_in_brackets_strips_cleanly(raw, want, want_keep_places):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want_keep_places
    assert clean_title(want) == want
    assert clean_title(want_keep_places, keep_places=True) == want_keep_places
    assert family_of(want) == family_of(raw)


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer [Far Cry]",
        "[Far Cry] AI Engineer",
        "AI Engineer [MLOps]",
        "AI Engineer [m/w/d]",
        "AI Engineer - 4K Video",
        "AI Engineer - 4K",
        "AI Engineer - 5G",
        "10x AI Engineer",
        "AI Engineer - 10x Scale",
        "AI Engineer - K8s",
        "AI Engineer - 128k Context",
        "AI Engineer - 401k Platform",
        "AI Engineer - 401k",
        "AI Engineer (401k)",
        "AI Engineer (100k+ users)",
        "AI Engineer - 100k+ RPS",
        "AI Engineer - 20k-50k GPU Cluster",
        "AI Engineer - 128k/256k Context",
        "Remote Sensing Engineer",
        "Remote Sensing ML Engineer",
        "Software Engineer [Build AI That Ships]",
        "[Build AI That Ships] Software Engineer",
        "🚀",
    ],
)
def test_hir930_false_positive_guards_are_left_alone(title):
    assert clean_title(title) == title
    assert clean_title(title, keep_places=True) == title


def test_hir930_stored_title_preserves_placement_for_brackets_and_leading_remote():
    assert stored_title(None, "AI Engineer [Remote]", "Build models.") == "AI Engineer [Remote]"
    assert stored_title(None, "[Remote] AI Engineer", "Build models.") == "[Remote] AI Engineer"
    assert (
        stored_title(None, "AI Engineer [Remote EU / 90K]", "Build AI models.")
        == "AI Engineer [Remote EU]"
    )
    assert (
        stored_title(None, "🚀 [Remote] Data Scientist", "Build models.")
        == "[Remote] Data Scientist"
    )
    assert (
        stored_title("Berlin", "AI Engineer [Berlin]", "Build models in Berlin.") == "AI Engineer"
    )
    assert (
        stored_title("Berlin", "🚀 Remote Data Scientist", "Build models in Berlin.")
        == "Data Scientist"
    )


# --- HIR-928: real team names are not cut as slogans, job numbers or cut-off employers ------


@pytest.mark.parametrize(
    ("title", "company"),
    [
        # Team/product names previously cut by _SLOGAN
        ("Research Engineer – Help Center AI", "Meridian Desk"),
        ("AI Research Engineer – Help Center AI", "Meridian Desk"),
        ("Research Engineer - Help Desk Automation", "Meridian Desk"),
        ("Machine Learning Engineer — Transform Language Models Team", None),
        ("Data Scientist - Our World in Data", None),
        ("Engineer - Empower Team, Machine Learning", None),
        # Team/feature names previously cut by _JOB_ID (missing word boundary after id/no/number)
        ("Machine Learning Engineer - Job Notifications", "Lantern Works"),
        ("Senior AI Engineer - Job Normalization", None),
        ("AI Engineer - Job Identity", None),
        ("AI Engineer - Job Numbering", None),
        # Second look 2026-12-18: real domain/team word after "|" that prefixes the employer
        ("AI Engineer | Data", "Databricks"),
        ("Senior Machine Learning Engineer | Data", "Datadog"),
        ("AI Engineer | Health", "HealthTap"),
    ],
)
def test_hir928_team_names_and_job_words_stay(title, company):
    for keep_places in (False, True):
        assert clean_title(title, keep_places=keep_places, company=company) == title


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        # Real slogans still cut
        ("AI Engineer — Join Our Mission", "AI Engineer"),
        ("AI Engineer - Shape the Future of AI", "AI Engineer"),
        ("Backend Engineer | Join Our Growing Team", "Backend Engineer"),
        ("AI Engineer — Help Us Build the Future", "AI Engineer"),
        ("AI Engineer — Transform the Way People Work", "AI Engineer"),
        ("AI Engineer — Empower Developers to Ship Faster", "AI Engineer"),
        ("AI Engineer - Your Next Role in AI", "AI Engineer"),
        # Real job numbers still cut
        ("AI Engineer - Job ID: 12345", "AI Engineer"),
        ("AI Engineer - Job No. 456", "AI Engineer"),
        ("AI Engineer - Job No 456", "AI Engineer"),
        ("AI Engineer - Job #789", "AI Engineer"),
        ("AI Engineer - Req Number 9876", "AI Engineer"),
    ],
)
def test_hir928_real_slogans_and_job_numbers_still_go(raw, want):
    for keep_places in (False, True):
        assert clean_title(raw, keep_places=keep_places) == want
    assert clean_title(want) == want


def test_hir928_two_help_team_roles_at_one_employer_do_not_merge(conn):
    jd_center = "Build retrieval and ranking models for the Help Center AI team in Python."
    jd_desk = "Automate ticket triage and agent workflows for Help Desk Automation in Python."
    first = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "hc-1",
            "https://x/hc-1",
            "Meridian Desk",
            "Research Engineer – Help Center AI",
            "San Francisco, CA",
            jd_center,
        ),
        when="2026-12-23T00:00:00Z",
    )
    second = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "hd-2",
            "https://x/hd-2",
            "Meridian Desk",
            "Research Engineer - Help Desk Automation",
            "San Francisco, CA",
            jd_desk,
        ),
        when="2026-12-23T00:00:00Z",
    )
    assert first.job_id != second.job_id
    rows = conn.execute("SELECT title FROM job ORDER BY id").fetchall()
    assert [r["title"] for r in rows] == [
        "Research Engineer – Help Center AI",
        "Research Engineer - Help Desk Automation",
    ]


def test_hir928_pipe_team_name_does_not_merge_into_plain_role(conn):
    jd_data = "Build data pipelines and lakehouse ML features in Python and Spark."
    jd_plain = "Build production agent evaluation harnesses in Python and TypeScript."
    first = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "db-1",
            "https://x/db-1",
            "Databricks",
            "AI Engineer | Data",
            "San Francisco, CA",
            jd_data,
        ),
        when="2026-12-23T00:00:00Z",
    )
    second = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "db-2",
            "https://x/db-2",
            "Databricks",
            "AI Engineer",
            "San Francisco, CA",
            jd_plain,
        ),
        when="2026-12-23T00:00:00Z",
    )
    assert first.job_id != second.job_id
    rows = conn.execute("SELECT title FROM job ORDER BY id").fetchall()
    assert [r["title"] for r in rows] == ["AI Engineer | Data", "AI Engineer"]


# --- HIR-1079: specialisms in skill lists, freelance vs permanent, German spaced hours ------


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (
            "Machine Learning Engineer | NLP | LLMs | Python | PyTorch",
            "Machine Learning Engineer | NLP | LLMs",
        ),
        (
            "Machine Learning Engineer | Computer Vision | Python | PyTorch | CUDA",
            "Machine Learning Engineer | Computer Vision",
        ),
        (
            "Machine Learning Engineer | MLOps | Python | PyTorch | Docker",
            "Machine Learning Engineer | MLOps",
        ),
        (
            "Machine Learning Engineer | Reinforcement Learning | Robotics | Python | PyTorch",
            "Machine Learning Engineer | Reinforcement Learning | Robotics",
        ),
        (
            "Machine Learning Engineer | Speech | Python | PyTorch | CUDA",
            "Machine Learning Engineer | Speech",
        ),
        (  # 4413: no specialism in the pipe list, so the whole list still goes
            "Machine Learning Engineer | Python | Pytorch | Distributed Training | Optimisation | GPU",
            "Machine Learning Engineer",
        ),
    ],
)
def test_hir1079_pipe_skill_list_keeps_specialisms(raw, want):
    assert clean_title(raw) == want
    assert clean_title(raw, keep_places=True) == want
    assert clean_title(want) == want
    assert family_of(want) == family_of(raw)


def test_hir1079_pipe_specialisms_stay_two_jobs(conn):
    jd_nlp = "Build NLP and LLM fine-tuning pipelines in Python and PyTorch for document search."
    jd_cv = "Build real-time computer vision perception models in Python, PyTorch and CUDA."
    first = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "sp-1",
            "https://x/sp-1",
            "Enigma",
            "Machine Learning Engineer | NLP | LLMs | Python | PyTorch",
            "Berlin",
            jd_nlp,
        ),
        when="2026-12-23T00:00:00Z",
    )
    second = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "sp-2",
            "https://x/sp-2",
            "Enigma",
            "Machine Learning Engineer | Computer Vision | Python | PyTorch | CUDA",
            "Berlin",
            jd_cv,
        ),
        when="2026-12-23T00:00:00Z",
    )
    assert first.job_id != second.job_id
    rows = conn.execute("SELECT title FROM job ORDER BY id").fetchall()
    assert [r["title"] for r in rows] == [
        "Machine Learning Engineer | NLP | LLMs",
        "Machine Learning Engineer | Computer Vision",
    ]


def test_hir1079_bracket_specialisms_stay_and_do_not_merge_into_plain_role(conn):
    special = (
        "Machine Learning Engineer (Computer Vision, NLP, Deep Learning & Reinforcement Learning)"
    )
    assert clean_title(special) == special
    first = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "br-1",
            "https://x/br-1",
            "Acme",
            special,
            "Berlin",
            "Research and build multimodal computer vision and reinforcement learning systems.",
        ),
        when="2026-12-23T00:00:00Z",
    )
    second = ingest_one(
        conn,
        Posting(
            "greenhouse",
            "br-2",
            "https://x/br-2",
            "Acme",
            "Machine Learning Engineer",
            "Berlin",
            "Own feature stores, batch scoring pipelines and model serving infrastructure.",
        ),
        when="2026-12-23T00:00:00Z",
    )
    assert first.job_id != second.job_id
    rows = conn.execute("SELECT title FROM job ORDER BY id").fetchall()
    assert [r["title"] for r in rows] == [special, "Machine Learning Engineer"]


@pytest.mark.parametrize(
    ("freelance_title", "permanent_first"),
    [
        ("AI Engineer (Freelance)", True),
        ("AI Engineer (Freelance)", False),
        ("AI Engineer - Freelance", True),
        ("AI Engineer - Freelance - Freelance", True),
    ],
)
def test_hir1079_freelance_and_permanent_stay_two_jobs_with_clean_titles(
    conn, freelance_title, permanent_first
):
    from app import invariants
    from app.repair import merge_open_duplicates

    perm_jd = (
        "Permanent AI engineering role building search and ranking systems in production "
        "with Python, PyTorch and distributed indexing across our European engineering hubs."
    )
    free_jd = (
        "Six-month contract engagement designing conversational agents and retrieval pipelines "
        "for enterprise banking clients, billed daily with flexible remote collaboration."
    )
    perm = Posting("url", "", "https://x/perm", "Acme", "AI Engineer", "Berlin", perm_jd)
    free = Posting("url", "", "https://x/free", "Acme", freelance_title, "Berlin", free_jd)
    pair = (perm, free) if permanent_first else (free, perm)
    first = ingest_one(conn, pair[0], when="2026-12-23T00:00:00Z")
    second = ingest_one(conn, pair[1], when="2026-12-23T00:00:00Z")

    assert first.job_id != second.job_id
    rows = conn.execute("SELECT title, freelance FROM job ORDER BY id").fetchall()
    assert [r["title"] for r in rows] == ["AI Engineer", "AI Engineer"]
    assert sorted(r["freelance"] for r in rows) == [0, 1]
    assert invariants.duplicate_postings(conn) == []
    assert merge_open_duplicates(conn, now="2026-12-23T12:00:00Z") == []


def test_hir1079_two_freelance_postings_or_identical_text_still_merge(conn):
    jd_a = "Six-month contract building retrieval pipelines for enterprise customers in Berlin."
    jd_b = "Short summary of the freelance engagement."
    first = ingest_one(
        conn,
        Posting("url", "", "https://x/f1", "Acme", "AI Engineer (Freelance)", "Berlin", jd_a),
        when="2026-12-23T00:00:00Z",
    )
    second = ingest_one(
        conn,
        Posting("url", "", "https://x/f2", "Acme", "AI Engineer - Freelance", "Berlin", jd_b),
        when="2026-12-23T00:00:00Z",
    )
    assert second.job_id == first.job_id
    # Same posting text arriving without "(Freelance)" still merges on text similarity.
    third = ingest_one(
        conn,
        Posting("url", "", "https://x/f3", "Acme", "AI Engineer", "Berlin", jd_a),
        when="2026-12-23T00:00:00Z",
    )
    assert third.job_id == first.job_id


@pytest.mark.parametrize(
    "raw",
    [
        "AI Engineer – Vollzeit (40h)",
        "AI Engineer (40 h)",
        "AI Engineer (40 Std)",
        "AI Engineer (40 Std.)",
        "AI Engineer (40 Stunden)",
        "AI Engineer (40h/Woche)",
        "AI Engineer (40 Std./Woche)",
        "AI Engineer (40 Stunden/Woche)",
    ],
)
def test_hir1079_german_spaced_hours_are_removed(raw):
    assert clean_title(raw) == "AI Engineer"
    assert clean_title(raw, keep_places=True) == raw
    assert clean_title("AI Engineer") == "AI Engineer"

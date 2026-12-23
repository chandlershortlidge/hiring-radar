"""The company stored is the employer, not the board or recruiter that reposted the job (HIR-539).

Each case is a stored job from the ticket or the 2026-12-02 data-quality audit, with the
sentence of its posting that names the employer.
"""

from dataclasses import replace

import pytest

from app import db, employer, full_text, ingest
from app.sources import Posting


@pytest.mark.parametrize(
    "company, text, url, want",
    [
        # Recruiters and reposting sites: the employer is read off the posting.
        ("Loomans & Matz AG", "On behalf of KPMG we are looking for an AI Engineer.", None, "KPMG"),
        ("Primetime", "Melotech is a music-tech company. Join Melotech!", None, "Melotech"),
        ("Latent Roles", "Join Melotech as a Machine Learning Engineer.", None, "Melotech"),
        (
            "Primetime",
            "Our client, Machine Learning Reply is hiring.",
            None,
            "Machine Learning Reply",
        ),
        (
            "SportsTechJobs",
            "About Sport Alliance\nSport Alliance is a software company.",
            None,
            "Sport Alliance",
        ),
        (
            "Talantir",
            "Talantir is a platform. Market Muse is hiring a data scientist.",
            None,
            "Market Muse",
        ),
        ("SportsTechJobs", "Flo Health is looking for a Senior ML Engineer.", None, "Flo Health"),
        (
            "The Briefed",
            "About OpenAI\nOpenAI is an AI research and deployment company.",
            None,
            "OpenAI",
        ),
        ("Abundant Code", "Today Capgemini is seeking a Data Scientist.", None, "Capgemini"),
        ("Tradermath", "Come shape the future of IMC's technology.", None, "IMC"),
        # The link's site, spelled out in the text, wins over everything else.
        (
            "wehrtyou",
            "Hudson River Trading (HRT) brings a scientific approach. Join our team.",
            "https://www.hudsonrivertrading.com/careers/job/?gh_jid=1",
            "Hudson River Trading",
        ),
    ],
)
def test_a_reposter_is_replaced_by_the_employer_its_posting_names(company, text, url, want):
    assert employer.employer_of(company, text, url) == want


def test_a_reposter_whose_posting_names_no_employer_is_marked_via():
    # A staffing firm with an unnamed client is not shown as the employer (HIR-590).
    assert (
        employer.employer_of("Primetime", "We are hiring for a fast-growing scale-up.")
        == "via Primetime"
    )


@pytest.mark.parametrize(
    "company",
    [
        "Jobot",
        "Turing",
        "Tenth Revolution Group",
        "Hawksworth",
        "Digital Waffle",
        "Care IT Services",
    ],
)
def test_the_recruiters_of_the_2026_12_03_audit_are_never_shown_as_the_employer(company):
    # HIR-590: jobs 3025, 3013, 3086, 3088, 2991, 3005.
    assert employer.is_reposter(company)
    assert (
        employer.employer_of(company, "Our client, Helsing is hiring an ML Engineer.") == "Helsing"
    )
    assert (
        employer.employer_of(company, "Für unseren Kunden suchen wir einen ML Engineer.")
        == f"via {company}"
    )


def test_a_via_mark_is_read_again_as_the_reposter():
    # A stored "via Jobot" still finds its employer once the posting names one, and a
    # second run over a job left marked changes nothing.
    assert employer.employer_of("via Jobot", "On behalf of KPMG we are hiring.") == "KPMG"
    assert employer.employer_of("via Jobot", "We are hiring.") == "via Jobot"
    assert (
        employer.is_via("via Jobot")
        and not employer.is_via("Via Rail")
        and not employer.is_via("Jobot")
    )


def test_a_real_employer_is_never_read_off_its_own_text():
    text = "Join Melotech! On behalf of KPMG we audit our books."
    assert employer.employer_of("Acme Robotics", text) == "Acme Robotics"


def test_the_employer_found_is_never_another_reposter():
    assert employer.employer_of("Primetime", "Join SportsTechJobs today.") == "via Primetime"


@pytest.mark.parametrize(
    "company, text, want",
    [
        ("Vinteden", "Vinted is Europe's largest online C2C marketplace.", "Vinted"),
        ("Coreweaveu", "CoreWeave, the AI hyperscaler, is growing.", "CoreWeave"),
        ("Tomtom", "At TomTom, you'll build maps.", "TomTom"),
        ("gitlab", "GitLab is the most comprehensive DevSecOps platform.", "GitLab"),
        ("scaleai", "Scale AI is accelerating AI.", "Scale AI"),
        ("samsungsemiconductor", "Samsung Semiconductor is hiring.", "Samsung Semiconductor"),
        ("zscaler", "No mention of the name here.", "zscaler"),  # nothing to spell it from
        ("Delta", "DELTA DELTA DELTA", "Delta"),  # a shouted heading is not a spelling
    ],
)
def test_a_slug_takes_the_spelling_the_posting_uses(company, text, want):
    assert employer.employer_of(company, text) == want


@pytest.mark.parametrize(
    "company, want",
    [
        # HIR-590: Ashby and Greenhouse board slugs, and second names, beside the display name.
        ("archer56", "Archer"),
        ("Archer", "Archer"),
        ("axon", "Axon"),
        ("Axon", "Axon"),
        ("flagshippioneeringinc", "Flagship Pioneering"),
        ("OpenAI, Inc.", "OpenAI"),
        ("OpenAI", "OpenAI"),
        ("DoorDash High Volume", "DoorDash"),
        ("DoorDash", "DoorDash"),
    ],
)
def test_one_employer_has_one_spelling_whatever_the_posting_says(company, want):
    assert (
        employer.employer_of(company, "FL121 is a new company from Flagship. No other names.")
        == want
    )


@pytest.mark.parametrize(
    "company, want",
    [
        ("020 Cisco Systems, Inc.", "Cisco Systems, Inc."),
        ("810 Visa Inc.", "Visa Inc."),
        ("Deliveroo ", "Deliveroo"),
        ("  Acme   Robotics ", "Acme Robotics"),
        ("SAP Careers", "SAP"),
        ("Ernst & Young", "EY"),
        ("Ernst and Young GmbH", "EY"),
        ("AWS EMEA SARL", "Amazon Web Services"),
        ("AWS", "Amazon Web Services"),
        ("3M", "3M"),  # a number that is the name stays
        ("1&1 Versatel", "1&1 Versatel"),
        (None, None),
    ],
)
def test_names_are_tidied(company, want):
    assert employer.employer_of(company, "") == want


def _posting(company: str, text: str, url: str = "https://example.com/jobs/1") -> Posting:
    return Posting(
        source="url",
        source_job_id="",
        url=url,
        company=company,
        title="Machine Learning Engineer",
        location_raw="Berlin",
        description_text=text,
    )


def test_ingest_stores_the_employer_and_dedups_on_it():
    conn = db.connect(":memory:")
    db.migrate(conn)
    text = "Flo Health is looking for a Senior ML Engineer. " + " ".join(
        f"word{i}" for i in range(120)
    )
    first = ingest.ingest_one(conn, _posting("SportsTechJobs", text))
    assert (
        conn.execute("SELECT company FROM job WHERE id=?", (first.job_id,)).fetchone()[0]
        == "Flo Health"
    )
    # The same job straight from the employer merges into it instead of becoming a second row.
    second = ingest.ingest_one(conn, _posting("Flo Health", text, "https://flo.health/careers/1"))
    assert second.job_id == first.job_id


@pytest.mark.parametrize(
    "company, text, url, want",
    [
        # HIR-623: the employer cleanup's dry run of 2026-12-04 would have stored these.
        # A place is never the employer: 2079 and 2991 would have become "New York".
        (
            "Digital Waffle",
            "New York is hiring like never before. Ship real features.",
            None,
            "via Digital Waffle",
        ),
        # A skill is never the employer: 2697 "LLM", 2737 "LLMs", 271 "Kubernetes".
        (
            "Energy Jobline ZR",
            "LLM is a must. Join Next.js experts.",
            None,
            "via Energy Jobline ZR",
        ),
        (
            "SportsTechJobs",
            "LLMs is a plus. Flo Health is looking for a Senior ML Engineer.",
            None,
            "Flo Health",
        ),
        (
            "Talantir",
            "Employment Type: Full-timeCompany: Market MuseAbout the CompanyMarket Muse is a "
            "forward-thinking company. Familiarity with MLOps, Docker, Kubernetes is a plus.",
            None,
            "Market Muse",
        ),
        # A job board is never the employer: 1593 "Wehrtyou" would have become "Arbeitnow".
        (
            "Wehrtyou",
            "Find jobs on Arbeitnow. Hudson River Trading (HRT) is seeking an AI Research "
            "Engineer. HRT is proud of our diverse staff; HRT is an equal opportunity employer.",
            "https://www.arbeitnow.co.uk/jobs/companies/wehrtyou/ai-research-engineer-london-56669",
            "Hudson River Trading",
        ),
        # Page navigation glued in front by the scrape: 80 would have become "AboutContact".
        (
            "All European Careers",
            "AboutContact\nAI Data Scientist in Berlin.",
            None,
            "via All European",
        ),
    ],
)
def test_the_employer_reader_never_picks_a_place_a_skill_a_board_or_page_navigation(
    company, text, url, want
):
    assert employer.employer_of(company, text, url) == want


@pytest.mark.parametrize(
    "name",
    [
        "Databricks",
        "Snowflake",
        "Weights & Biases",
        "Pinecone",
        "Qdrant",
        "Chroma",
        "Hugging Face",
    ],
)
def test_a_vendor_that_is_also_a_skill_can_still_be_the_employer(name):
    # These are on the skill list and are employers too (review of PR #399).
    assert employer.employer_of("The Briefed", f"{name} is hiring a Solutions Engineer.") == name


def test_gemini_and_remote_are_never_read_as_the_employer_of_a_repost():
    # Far more often a model and a work mode than the employer (decided in PR #399).
    assert employer.employer_of("Jobot", "Gemini is a plus. Remote is possible.") == "via Jobot"


def test_one_feed_slug_gets_one_spelling():
    # HIR-623: "scaleai" became "Scale" on some jobs and "Scale AI" on others.
    assert employer.employer_of("scaleai", "Scale is the data engine for AI.") == "Scale AI"
    assert (
        employer.employer_of("scaleai", "Scale AI builds data for frontier models.") == "Scale AI"
    )


# --- "Confidential" is no employer (HIR-601) ----------------------------------------------


@pytest.mark.parametrize(
    "company",
    [
        "Confidential",
        "confidential",
        "CONFIDENTIAL",
        "Vertraulich",
        "Undisclosed",
        "Confidential Company",
    ],
)
def test_3076_a_confidential_name_with_no_client_named_is_unnamed_client(company):
    assert (
        employer.employer_of(company, "Für unseren Kunden suchen wir einen KI-Entwickler.")
        == "Unnamed client"
    )


def test_2143_a_confidential_name_takes_the_employer_its_posting_names():
    text = "Avanti is hiring a Machine Learning Engineer. Join Avanti and build credit models."
    assert employer.employer_of("Confidential", text) == "Avanti"


def test_an_unnamed_client_mark_is_read_again_so_a_later_run_can_still_find_the_employer():
    assert employer.employer_of("Unnamed client", "Nothing named here.") == "Unnamed client"
    assert employer.employer_of("Unnamed client", "Avanti is hiring an ML Engineer.") == "Avanti"


def test_a_company_with_confidential_in_a_longer_name_is_left_alone():
    assert (
        employer.employer_of("Confidential Computing Consortium", "jd")
        == "Confidential Computing Consortium"
    )


@pytest.mark.parametrize(
    "company",
    [
        "eFinancialCareers",
        "FDE Times",
        "Talent.com",
        "Jobster",
        "ContentBuffer",
        "Sptix AI LLP",
        "Venturefizz Product Management Community",
    ],
)
def test_the_boards_of_the_2026_12_04_audit_are_never_shown_as_the_employer(company):
    # HIR-600: 2263/1762/1607/1188, 1520/1495/1491, 2012, 2621, 1042, 1742, 1709.
    assert employer.employer_of(company, "We are hiring.") == f"via {company}"


@pytest.mark.parametrize(
    "name",
    [
        "CompanyCam",
        "ContactOut",
        "EmployerOne",
        "AboutYou",
        "Agno",
        "Make",
        "AboutYou GmbH",
        "CompanyCam Inc",
        "FastCompany",
    ],
)
def test_real_names_that_start_like_page_navigation_or_a_skill_are_kept(name):
    # Second review of PR #399: only navigation glued in front of a longer name is dropped.
    assert employer.employer_of("Jobot", f"{name} is hiring a Machine Learning Engineer.") == name


@pytest.mark.parametrize(
    "company,text,url,want",
    [
        # 2139, 2093, 1999: Jobgether posts for a partner company it does not name.
        (
            "Jobgether",
            "This position is listed on behalf of a partner company, who manages all "
            "applications. How Jobgether works: we use an AI-powered matching process.",
            "https://jobs.lever.co/jobgether/e97a6fd3",
            "via Jobgether",
        ),
        # 2136: a recruiter's posting with no client named.
        (
            "Xcede",
            "We are looking for a Forward Deployed Engineer (FDE) to act as the ultimate "
            "elite builder-consultant.",
            "https://de.linkedin.com/jobs/view/forward-deployed-engineer-at-xcede-4492626136",
            "via Xcede",
        ),
        # 933: a resume site on a StellDirVor posting.
        (
            "Free resume",
            "StellDirVor is an independent consulting, trade and technology company.",
            "https://www.jobleads.com/de/job/ml-engineer-computer-vision-ml-ops--berlin",
            "StellDirVor",
        ),
        # 1932, 1844: ZipRecruiter's LinkedIn import on Artefact postings.
        (
            "LinkedIn Job Wrapping",
            "Join the most advanced community of AI makers.\n\nAbout Artefact\n\n"
            "Artefact is the trusted AI deployment team.",
            "https://www.ziprecruiter.com/c/linkedin-job-wrapping/Job/AI-Engineering-Intern",
            "Artefact",
        ),
        # 2185: a startup-jobs board; since HIR-623 (2026-12-09 audit) the reader knows the
        # board's "Plaid# <title>" heading, so the job shows Plaid, not "via JoinStartup".
        (
            "JoinStartup",
            "Plaid# Staff Machine Learning Engineer. Plaid powers the tools millions rely on.",
            "https://www.learn4good.com/jobs/seattle/washington/software_development/1/e/",
            "Plaid",
        ),
        # 1556: a job board on a Capital One posting.
        (
            "Jobtome",
            "At Capital One, you'll be part of a big group of makers. We are seeking "
            "Machine Learning Engineers.",
            "https://www.learn4good.com/jobs/los-angeles/california/software_development/2/e/",
            "Capital One",
        ),
        # 1678: a referral site's posting with no employer named.
        (
            "Call For Referral",
            "About The Role\n\nThis role focuses on advancing next-generation AI systems.",
            "https://jobs.digitalhire.com/job-listing/opening/HWXGUnDClq6Kuqo6kPU25",
            "via Call For Referral",
        ),
        # 2104: a reposting site on a YouTube posting; since HIR-654 the reader knows "Google's
        # YouTube team seeks", so the job shows Google, not "via MaziCTools".
        (
            "MaziCTools",
            "Google's YouTube team seeks a Software Engineer focused on Machine Learning.",
            "https://www.jobleads.com/us/job/part-time-job-software-engineer-youtube",
            "Google",
        ),
    ],
)
def test_the_rest_of_the_2026_12_03_audit_is_never_shown_as_the_employer(company, text, url, want):
    # HIR-600: each name as stored, with an excerpt of its stored job's text.
    assert employer.is_reposter(company)
    assert employer.employer_of(company, text, url) == want


@pytest.mark.parametrize(
    "company,want",
    [("810 Visa Inc.", "Visa Inc."), ("020 Cisco Systems, Inc.", "Cisco Systems, Inc.")],
)
def test_2087_and_2117_lose_the_number_in_front_of_the_name(company, want):
    assert employer.employer_of(company, "We are hiring.") == want


# The first cleanup dry run of HIR-600 (repair run 47637327685) named two employers wrongly.
_933 = (
    "StellDirVor is an independent consulting, trade and technology company specializing in "
    "immersive technologies for healthcare. Supported by a Germany (ZIM) and Taiwanese (GIPIP) "
    "partnership grant, we are currently developing ARAIAS. Due to the nature of the project, "
    "we can only consider candidates who are already residing in Germany.\n\n"
    "• Fluent in English — German is a bonus"
)


def test_933_a_language_named_as_a_bonus_is_never_the_employer():
    # The dry run gave "German": "German is a bonus" outvoted "StellDirVor is an …".
    assert employer.employer_of("Free resume", _933) == "StellDirVor"


@pytest.mark.parametrize(
    "text",
    [
        "German is a plus. We are hiring.",
        "English is a must for this role.",
        "Deutsch is a big plus.",
        "Python is a strong advantage.",
    ],
)
def test_a_requirement_phrased_x_is_a_plus_names_no_employer(text):
    assert employer.employer_of("Jobgether", text) == "via Jobgether"


def test_1063_tableau_named_in_a_reposted_posting_is_never_the_employer():
    # The dry run gave "Tableau" for an analytics-engineer job reposted by Jobgether: Tableau is
    # a tool there, and Tableau's own jobs are posted as Salesforce.
    for text in (
        "Tableau is a core part of our stack. You will build dashboards in Tableau.",
        "About Tableau: you know Tableau and Power BI well.",
    ):
        assert employer.employer_of("Jobgether", text) == "via Jobgether"


def test_291_machine_learning_reply_is_read_off_its_repost():
    # Checked on the stored text: the dry run's "Machine Learning Reply" is right.
    text = (
        "AI Application Engineer – AI Products (LLM & RAG) (m/f/d) Job Description At Machine "
        "Learning Reply, we help organizations turn cutting-edge AI technologies into real-world "
        "applications. Convincing communication and presentation skills in German and English."
    )
    assert employer.employer_of("Free resume", text) == "Machine Learning Reply"


# --- The data-quality audit of 2026-12-07 (HIR-687): Dutch and UK job boards ---------------

# Excerpts of the stored jobs' text, as the live job page gave them on 2026-12-07.
_3475 = (
    "Media Distillery is an Amsterdam-based B2B software company using AI to help "
    "broadcasters, TV operators and streaming platforms make video content easier to discover. "
    "As a Medior AI Engineer, you will build applied products with LLMs and VLMs."
)
_1766 = (
    "Omoda Brands zoekt een AI Engineer die AI-functionaliteit in toepassingen bouwt en "
    "production ready maakt. Je werkt met Python of een vergelijkbare backendtaal."
)
_3472 = (
    "Bij Zypp werken we aan de toekomst door state-of-the-art AI-technologieën te ontwikkelen. "
    "Als jij graag wilt groeien, dan past Zypp bij jou. Jouw rol\n"
    "Je kent de werking van LLMs zoals OpenAI en Anthropic. Daarnaast beheers je backend "
    "development, met een voorkeur voor Azure en Supabase. Frontend ervaring is een plus.\n"
    "• Ervaring met cloudplatformen zoals Azure, containerisatie en CI/CD processen is een pré\n"
    "Over Zypp\n"
    "Zypp is een innovatief softwarebedrijf dat AI-gedreven oplossingen ontwikkelt.\n"
    "&Work helpt je verder\n"
    "Zypp werkt samen met &Work. &Work kan je helpen bij de introductie bij Zypp."
)
_3468 = (
    "Datacareers is recruiting a Machine Learning Engineer focused on full-stack development "
    "for an innovative technology business building intelligent SaaS products.\n\n#J-18808-Ljbffr"
)


@pytest.mark.parametrize(
    "company,text,url,want",
    [
        # 3475: Vacaturebank on a Media Distillery posting.
        (
            "Vacaturebank",
            _3475,
            "https://www.jobleads.com/nl/job/applied-genai-engineer-build-ai-for-global-video",
            "Media Distillery",
        ),
        # 1766: Vacaturebank on a Dutch Omoda Brands posting ("Omoda Brands zoekt").
        (
            "Vacaturebank",
            _1766,
            "https://www.jobleads.com/nl/job/ai-engineer-build-production-ready-ai-apps",
            "Omoda Brands",
        ),
        # 3472: Jooble on a Dutch Zypp posting that names a skill, a vendor and a recruiter too.
        ("Jooble", _3472, "https://nl.jooble.org/jdp/3549469333674331362", "Zypp"),
        # 3468: Datacareers recruits for a client it does not name.
        (
            "Datacareers",
            _3468,
            "https://uk.jobrapido.com/jobpreview/5535889331501137920",
            "via Datacareers",
        ),
    ],
)
def test_the_boards_of_the_2026_12_07_audit_are_never_shown_as_the_employer(
    company, text, url, want
):
    assert employer.is_reposter(company)
    assert employer.employer_of(company, text, url) == want


@pytest.mark.parametrize("company", ["Vacaturebank", "Jooble", "Datacareers"])
def test_a_2026_12_07_board_whose_posting_names_no_employer_is_marked_via(company):
    assert employer.employer_of(company, "We zijn een snelgroeiend team.") == "via " + company
    # a stored "via" mark is read again, not marked twice
    assert employer.employer_of("via " + company, "We zijn een team.") == "via " + company
    assert employer.employer_of("via " + company, "Over Zypp\nWe bouwen AI.") == "Zypp"


@pytest.mark.parametrize(
    "text",
    [
        "Engels is een pré.",
        "Nederlands is een pluspunt.",
        "Python is een must.",
        "Kennis van Azure is een plus.",
        "Ervaring met Docker is een grote plus.",
        "Over Python\nWe bouwen met Python.",
        "Bij Azure werken we niet.",
    ],
)
def test_a_dutch_requirement_language_or_tool_is_never_the_employer(text):
    assert employer.employer_of("Jooble", text) == "via Jooble"


@pytest.mark.parametrize(
    "text,want",
    [
        ("Over Zypp\nZypp bouwt AI.", "Zypp"),
        ("Bij Media Distillery werken we aan video.", "Media Distillery"),
        ("Omoda Brands is op zoek naar een AI Engineer.", "Omoda Brands"),
        ("Zypp is een innovatief softwarebedrijf.", "Zypp"),
    ],
)
def test_the_dutch_phrases_that_name_an_employer_are_read(text, want):
    assert employer.employer_of("Vacaturebank", text) == want


def test_over_inside_a_sentence_is_not_a_heading():
    # "Over" also means "about" mid-sentence; only a heading on its own line names the employer.
    assert employer.employer_of("Jooble", "We praten over Kubernetes Clusters.") == "via Jooble"


# HIR-703: one employer stored under several spellings, from the data-quality audit of
# 2026-12-08. Each case is the spellings of stored jobs and how many jobs carry each.
@pytest.mark.parametrize(
    "spellings, want",
    [
        # 3442 / 3216 "REPLY", 2641 "Reply", 3578 "Reply Group", 932 "Reply AG",
        # 928 "Reply Deutschland SE": one name, Reply.
        (
            {"REPLY": 2, "Reply": 6, "Reply Group": 1, "Reply AG": 1, "Reply Deutschland SE": 7},
            "Reply",
        ),
        # 3553 "Databricks, Inc." and 3541 "Databricks Inc." beside 50-odd "Databricks".
        ({"Databricks": 50, "Databricks, Inc.": 1, "Databricks Inc.": 1}, "Databricks"),
        # 3445 "Amazon.com Inc." (after its alias) beside 3526 "Amazon Inc.".
        ({"Amazon": 1, "Amazon Inc.": 4}, "Amazon"),
        # Short capitals are a name, not shouting.
        ({"SAP": 3, "SAP SE": 2}, "SAP"),
        # A chain of legal forms goes whole.
        ({"Foo GmbH & Co. KG": 1, "Foo": 1}, "Foo"),
        # The stop a legal form leaves goes too (1511, 1721, 1876 "Quantum Technologies. LLC",
        # 2182 "Quantum Technologies LLC"): never "Quantum Technologies.".
        ({"Quantum Technologies. LLC": 3, "Quantum Technologies LLC": 1}, "Quantum Technologies"),
        # A country tag in brackets is dropped, never added (969 "nemensis AG").
        ({"nemensis AG": 1, "nemensis AG (Germany)": 1}, "nemensis"),
    ],
)
def test_one_employer_under_several_spellings_gets_one_name(spellings, want):
    assert set(employer.shown_names(spellings).values()) == {want}


# HIR-703, the employer clean-up's dry runs of 2026-12-08 (48045053468, 48079510486): each
# case is the stored spellings, a line of their postings, and what each spelling must be
# shown as. A spelling the case leaves out is not checked.
@pytest.mark.parametrize(
    "spellings, text, want",
    [
        # 1132, 1658, 1774, 2694, 3117, 3146, 3159, 3336, 3518: never "Nvidia".
        (
            {"NVIDIA": 6, "NVIDIA Corporation": 2, "NVIDIA USA": 1, "NVIDIA GmbH": 1, "Nvidia": 3},
            "NVIDIA is the world leader in accelerated computing. At NVIDIA you will",
            {"NVIDIA": "NVIDIA", "NVIDIA Corporation": "NVIDIA", "NVIDIA USA": "NVIDIA"},
        ),
        # 3406 "n8n GmbH" beside 915 "N8N": never "N8N".
        (
            {"n8n GmbH": 1, "N8N": 1},
            "n8n is the workflow automation platform. Join n8n.",
            {"n8n GmbH": "n8n", "N8N": "n8n"},
        ),
        # 1657 "myBridge Corporation" beside 1796 "Mybridge": never "Mybridge".
        (
            {"myBridge Corporation": 1, "Mybridge": 1},
            "At myBridge we build apps.",
            {"myBridge Corporation": "myBridge", "Mybridge": "myBridge"},
        ),
        # 3069 "NEURA Robotics" beside 2153/2154 "Neura Robotics", whose postings write
        # "NEURA Gym" and "NEURA": never "Neura Robotics".
        (
            {"NEURA Robotics": 1, "Neura Robotics": 2},
            "die Idee hinter NEURA Gym. Verbinde Teams innerhalb von NEURA.",
            {"NEURA Robotics": "NEURA Robotics", "Neura Robotics": "NEURA Robotics"},
        ),
        # 829 "DYMATRIX GmbH" beside 1893 "Dymatrix": never "Dymatrix".
        (
            {"DYMATRIX GmbH": 1, "Dymatrix": 1},
            "DYMATRIX is a consultancy.",
            {"DYMATRIX GmbH": "DYMATRIX"},
        ),
        # 800, 909 "voize" beside 181 "Voize": stays lower case.
        ({"voize": 2, "Voize": 1}, "voize is building voice AI. At voize", {"voize": "voize"}),
        # 1045 "adjoe" beside 351 "Adjoe": stays lower case.
        ({"adjoe": 1, "Adjoe": 1}, "adjoe is a leading mobile ad platform.", {"adjoe": "adjoe"}),
        # 1960 "Palo Alto Networks, Inc." beside "PaloAlto Networks": the space stays.
        (
            {"Palo Alto Networks, Inc.": 1, "PaloAlto Networks": 1},
            "At Palo Alto Networks, everything starts with our mission.",
            {"Palo Alto Networks, Inc.": "Palo Alto Networks"},
        ),
        # 2095 "Arm" beside 2769 "ARM", both postings "Arm is seeking": never "ARM".
        (
            {"Arm": 1, "ARM": 1},
            "Arm is seeking an AI Engineer. AI on Arm.",
            {"Arm": "Arm", "ARM": "Arm"},
        ),
        # The ticket's own case, read off its postings.
        (
            {"REPLY": 2, "Reply": 6, "Reply Group": 1},
            "Reply specialises in the design and implementation of solutions.",
            {"REPLY": "Reply", "Reply": "Reply", "Reply Group": "Reply"},
        ),
        # Run 48079510486. 1989, 2789 "Alexander Thamm GmbH" beside the URL slug
        # "alexanderthamm" (897, 898, 1971), which a posting's web address writes most:
        # the slug never wins, and takes the real name.
        (
            {"Alexander Thamm GmbH": 2, "alexanderthamm": 3},
            "Apply at www.alexanderthamm.com/careers or mail jobs@alexanderthamm.com.",
            {"Alexander Thamm GmbH": "Alexander Thamm", "alexanderthamm": "Alexander Thamm"},
        ),
        # 2625 "Sthree GMBH" beside 2957 "SThree Germany", postings that name neither: the
        # brand's capital inside the word wins.
        (
            {"Sthree GMBH": 1, "SThree Germany": 1},
            "Unser Mandant zählt zu den führenden IT-Beratungsunternehmen.",
            {"Sthree GMBH": "SThree", "SThree Germany": "SThree"},
        ),
        # 294 "Dexter Health" beside 31, 296 "dexter health", whose postings write it in
        # lower case: a properly cased name is never lower-cased.
        (
            {"Dexter Health": 1, "dexter health": 2},
            "Welcome to dexter health! At dexter health, we build AI-powered software.",
            {"Dexter Health": "Dexter Health"},
        ),
        # 1166 "Uforce" beside 2141 "UFORCE": never "UFORCE".
        (
            {"Uforce": 1, "UFORCE": 1},
            "Staff Data Engineer.",
            {"Uforce": "Uforce", "UFORCE": "Uforce"},
        ),
        # 2180 "STONEGATE TECHNOLOGIES LLC" beside 2096 "StoneGate-Technologies LLC": never
        # the capitals.
        (
            {"STONEGATE TECHNOLOGIES LLC": 1, "StoneGate-Technologies LLC": 1},
            "Agentic AI Developer.",
            {
                "STONEGATE TECHNOLOGIES LLC": "StoneGate-Technologies",
                "StoneGate-Technologies LLC": "StoneGate-Technologies",
            },
        ),
        # 2663 "JPMorganChase" beside 2599 "JP Morgan Chase", whose posting writes "JP Morgan
        # Chase" once: a name written differently, not in other case, keeps its own.
        (
            {"JPMorganChase": 1, "JP Morgan Chase": 1},
            "JP Morgan Chase in the United States seeks an Applied AI ML Lead.",
            {"JPMorganChase": "JPMorganChase", "JP Morgan Chase": "JP Morgan Chase"},
        ),
    ],
)
def test_the_name_is_shown_as_the_postings_write_it(spellings, text, want):
    got = employer.shown_names(spellings, [text])
    assert {s: got[s] for s in want} == want


def test_capitals_take_the_mixed_case_name_unless_the_postings_write_the_capitals():
    """1188 "Citi" stays; 2266 "CITI" becomes "Citi", which no posting contradicts."""
    assert employer.shown_names({"Citi": 1, "CITI": 1}) == {"Citi": "Citi", "CITI": "Citi"}
    assert employer.shown_names({"Foo GmbH": 1, "FOO": 1}) == {"Foo GmbH": "Foo", "FOO": "Foo"}


def test_a_group_is_kept_when_no_job_has_the_bare_name():
    got = employer.shown_names({"Tenth Revolution Group": 1, "TENTH REVOLUTION GROUP": 1})
    assert set(got.values()) == {"Tenth Revolution Group"}


@pytest.mark.parametrize(
    "name", ["Cisco Systems, Inc.", "Alexander Thamm GmbH", "Tenth Revolution Group", "REPLY"]
)
def test_a_single_spelling_is_shown_as_stored(name):
    assert employer.shown_names({name: 3}) == {name: name}


@pytest.mark.parametrize(
    "company",
    ["Capital One Financial Corporation", "Capital One Financial Corp", "Capital One Group"],
)
def test_capital_one_is_one_employer(company):
    """1668, 3264, 2112 and 1800: one employer, shown as Capital One."""
    assert employer.shown_names({employer.clean_name(company): 1, "Capital One": 1}) == {
        employer.clean_name(company): "Capital One",
        "Capital One": "Capital One",
    }


@pytest.mark.parametrize("company", ["Tech Ladies, Inc.", "Tech Ladies®"])
def test_tech_ladies_is_a_board_and_the_employer_is_read_off_the_posting(company):
    """2593 and 3527: a job board; the posting names TikTok USDS Joint Venture, the name
    2906 and 3546 are stored under."""
    text = "TikTok USDS Joint Venture LLC is seeking a Machine Learning Engineer."
    assert employer.employer_of(company, text) == "TikTok USDS Joint Venture LLC"


def test_distinct_companies_with_similar_names_keep_their_names():
    """Machine Learning Reply is not Reply, and Amazon Web Services is not Amazon (HIR-703):
    each stays its own name, because dedup counts them as different companies."""
    conn = db.connect(":memory:")
    db.migrate(conn)
    # Each posting its own text, so dedup keeps them apart and only the name is under test.
    for i, company in enumerate(["Reply", "Amazon Inc."]):
        text = " ".join(f"first{i}w{n}" for n in range(120))
        ingest.ingest_one(conn, _posting(company, text, f"https://example.com/jobs/{i}"))
    for i, company in enumerate(
        ["Machine Learning Reply", "Amazon Web Services", "Amazon.com Services LLC"]
    ):
        text = " ".join(f"other{i}w{n}" for n in range(120))
        stored = ingest.ingest_one(conn, _posting(company, text, f"https://example.com/o/{i}"))
        assert stored.is_new
        got = conn.execute("SELECT company FROM job WHERE id=?", (stored.job_id,)).fetchone()[0]
        assert got == company


@pytest.mark.parametrize(
    "company, want",
    [("Amazon.com Inc.", "Amazon"), ("Amazon.com Services LLC", "Amazon.com Services LLC")],
)
def test_amazon_com_is_amazon(company, want):
    assert employer.employer_of(company, "") == want


def test_a_new_posting_takes_the_name_its_employer_is_stored_under():
    """3553 "Databricks, Inc." arriving where Databricks is stored is stored as Databricks."""
    conn = db.connect(":memory:")
    db.migrate(conn)
    first = " ".join(f"a{n}" for n in range(120))
    second = " ".join(f"b{n}" for n in range(120))
    ingest.ingest_one(conn, _posting("Databricks", first, "https://example.com/a"))
    other_role = replace(
        _posting("Databricks, Inc.", second, "https://example.com/b"), title="Sr. Data Scientist"
    )
    stored = ingest.ingest_one(conn, other_role)
    assert stored.is_new  # a second job, not merged into the first
    got = conn.execute("SELECT company FROM job WHERE id=?", (stored.job_id,)).fetchone()[0]
    assert got == "Databricks"


def test_a_product_name_becomes_its_company_only_when_the_posting_names_it():
    """3436 "Kimchi": its posting says "Made by Cast AI", so the employer is Cast AI. A Kimchi
    posting that never names Cast AI keeps its name."""
    text = "Why Kimchi?\nWe started inside CAST AI.\nMade by Cast AI, a Miami-headquartered team."
    assert employer.employer_of("Kimchi", text) == "Cast AI"
    assert employer.employer_of("Kimchi", "Kimchi is a Korean restaurant in Berlin.") == "Kimchi"


def test_unnamed_client_stays_a_mark_when_the_posting_names_no_client():
    """3076: "Für unseren Kunden suchen wir…" names no client, so the stored mark stays the
    one HIR-601 chose; a posting that names the client gets the client (HIR-703)."""
    text = "Für unseren Kunden suchen wir einen Senior AI Infrastructure Engineer."
    assert employer.employer_of("Unnamed client", text) == employer.UNNAMED
    assert employer.employer_of("Unnamed client", "On behalf of KPMG we are hiring.") == "KPMG"


# The data-quality audit of 2026-12-09 (HIR-721): each case a stored job, with the line of
# its posting that names the employer.


@pytest.mark.parametrize(
    "company, text, want",
    [
        # 599: a Greenhouse board slug with the country glued on.
        ("doordashusa", "About DoorDash\nDoorDash connects people.", "DoorDash"),
        # 3678: an arbeitnow slug with "global" glued on.
        (
            "sonyinteractiveentertainmentglobal",
            "Why Sony Interactive Entertainment?\nSony Interactive Entertainment (SIE) is",
            "Sony Interactive Entertainment",
        ),
        # 1974: an arbeitnow slug with "linkedin" glued on.
        ("Artefactlinkedin", "Artefact is a data and AI services company.", "Artefact"),
    ],
)
def test_a_slug_with_a_glued_on_word_takes_the_postings_spelling(company, text, want):
    assert employer.employer_of(company, text) == want


def test_a_slug_whose_stem_the_posting_never_writes_keeps_its_name():
    """Nothing is cut off when the posting does not spell the rest: the name stays."""
    assert employer.employer_of("acmeusa", "We are hiring an engineer.") == "acmeusa"


@pytest.mark.parametrize(
    "company, want",
    [
        ("Adobe (old)", "Adobe"),  # 3669, 3188
        ("aconium GmbH Hauptsitz Berlin", "aconium"),  # 94: "head office Berlin"
    ],
)
def test_an_old_mark_and_a_head_office_address_are_dropped(company, want):
    assert employer.employer_of(company, "") == want


def test_a_department_on_its_companys_careers_site_is_the_company():
    """3659: "Ent Digital Experience" is a department, posted on
    careers.unitedhealthgroup.com. The same name on another site keeps its name."""
    url = "https://careers.unitedhealthgroup.com/job/minneapolis/lead-ai-ml-engineer/34088/1"
    assert employer.employer_of("Ent Digital Experience", "", url) == "UnitedHealth Group"
    assert (
        employer.employer_of("Ent Digital Experience", "", "https://example.com/jobs/1")
        == "Ent Digital Experience"
    )


@pytest.mark.parametrize(
    "spellings, want",
    [
        # 1128 beside 1749 and the plain Adobe jobs.
        (
            {"Adobe Systems": 1, "Adobe Inc.": 1, "Adobe": 5},
            {"Adobe Systems": "Adobe", "Adobe Inc.": "Adobe", "Adobe": "Adobe"},
        ),
        # 907 and 1519 beside the plain Accenture jobs.
        (
            {"Accenture Global": 1, "Accenture PLC": 1, "Accenture": 5},
            {
                "Accenture Global": "Accenture",
                "Accenture PLC": "Accenture",
                "Accenture": "Accenture",
            },
        ),
        # 3666 / 1671 / 3183, 2784, 1505.
        (
            {
                "Advanced Micro Devices": 1,
                "Advanced Micro Devices, Inc": 1,
                "Advanced Micro Devices, Inc.": 3,
            },
            {
                "Advanced Micro Devices": "Advanced Micro Devices",
                "Advanced Micro Devices, Inc": "Advanced Micro Devices",
                "Advanced Micro Devices, Inc.": "Advanced Micro Devices",
            },
        ),
        # A "Systems" name with no shorter name stored keeps its "Systems".
        (
            {"EPAM Systems, Inc.": 1, "EPAM Systems": 1},
            {"EPAM Systems, Inc.": "EPAM Systems", "EPAM Systems": "EPAM Systems"},
        ),
    ],
)
def test_systems_and_global_fold_only_into_a_stored_shorter_name(spellings, want):
    assert len({employer.name_key(s) for s in spellings}) == 1
    assert employer.shown_names(spellings) == want


def test_name_key_keeps_different_companies_apart():
    """Only a trailing "Systems" / "Global" goes; a name that is only that word stays."""
    assert employer.name_key("Adobe Systems") == employer.name_key("Adobe")
    assert employer.name_key("Accenture Global") == employer.name_key("Accenture")
    assert employer.name_key("Systems") == "systems"
    assert employer.name_key("Global Systems") == "global"
    assert employer.name_key("Machine Learning Reply") != employer.name_key("Reply")
    assert employer.name_key("Amazon Web Services") != employer.name_key("Amazon")


def test_initials_the_postings_write_win_over_a_capitalising_they_never_write():
    """2973 "Abn Amro" (a board's capitalising; its posting never names the bank) and 1197
    "ABN AMRO" (its posting writes "At ABN AMRO")."""
    texts = ["Builds GenAI applications for a large bank.", "At ABN AMRO, we believe in it."]
    assert employer.shown_names({"Abn Amro": 1, "ABN AMRO": 1}, texts) == {
        "Abn Amro": "ABN AMRO",
        "ABN AMRO": "ABN AMRO",
    }


def test_a_long_word_in_capitals_does_not_win_over_a_mixed_spelling():
    """DYMATRIX / Dymatrix (HIR-703's decision): a long word in capitals is not initials, so
    the mixed spelling keeps its own even when its posting does not write it."""
    texts = ["DYMATRIX is a consultancy.", "Senior data scientist wanted."]
    assert employer.shown_names({"DYMATRIX": 1, "Dymatrix": 1}, texts) == {
        "DYMATRIX": "DYMATRIX",
        "Dymatrix": "Dymatrix",
    }


def test_a_new_adobe_systems_posting_takes_the_stored_adobe_name():
    """A new posting arrives with the name its employer is stored under (HIR-721)."""
    conn = db.connect(":memory:")
    db.migrate(conn)
    first = " ".join(f"a{n}" for n in range(120))
    second = " ".join(f"b{n}" for n in range(120))
    ingest.ingest_one(conn, _posting("Adobe", first, "https://example.com/a"))
    other_role = replace(
        _posting("Adobe Systems", second, "https://example.com/b"), title="Senior ML Engineer"
    )
    stored = ingest.ingest_one(conn, other_role)
    assert stored.is_new
    got = conn.execute("SELECT company FROM job WHERE id=?", (stored.job_id,)).fetchone()[0]
    assert got == "Adobe"


def test_one_repost_writing_the_name_otherwise_does_not_outweigh_the_employers_postings():
    """3069 "NEURA Robotics" beside 2153/2154 "Neura Robotics" (HIR-721 follow-up): 3069's
    repost writes "Neura Robotics Gmbh" once; the employer's own postings write "NEURA" many
    times (and "NEURAGym" glued). The name stays "NEURA Robotics", as #501 decided."""
    repost = "Neura Robotics Gmbh is hiring an AI Engineer - Human-to-Robot Learning."
    own = (
        "That's the idea behind NEURA Gym. As Team Lead AI Engineering – NEURAGym, you lead. "
        "Grow the team that makes NEURA Gym possible. Connect teams across NEURA."
    )
    got = employer.shown_names({"NEURA Robotics": 1, "Neura Robotics": 2}, [repost, own, own])
    assert got == {"NEURA Robotics": "NEURA Robotics", "Neura Robotics": "NEURA Robotics"}


@pytest.mark.parametrize(
    "spellings, want",
    [
        # 2725 beside "T-Systems": "International" is part of the name, not a branch tag.
        (
            {"T-Systems International": 1, "T-Systems": 3},
            {"T-Systems International": "T-Systems International", "T-Systems": "T-Systems"},
        ),
        (
            {"T-Systems International GmbH": 1, "T-Systems": 1},
            {"T-Systems International GmbH": "T-Systems International", "T-Systems": "T-Systems"},
        ),
    ],
)
def test_international_is_kept_unlike_systems_and_global(spellings, want):
    assert employer.shown_names(spellings) == want


# The data-quality audit of 2026-12-09 (HIR-623): reposts that kept "via <reposter>" although
# their posting names the employer, each with the lines of its stored posting that name it.
_2246 = (
    "Builds, deploys, and scales production ML models for a media content platform.Who we "
    "areMelotech is revolutionizing media and entertainment. Founded by entrepreneur and "
    "investor Soheil Mirpour, Melotech has raised more than $16M from Drive Capital."
)
_3263 = (
    "Plaid# Staff Machine Learning Engineer (Research Scientist) - DFAI$249k–368k Remote-friendly"
    " Remote United StatesAT A GLANCEStaff ML Engineer. Plaid powers the tools millions of "
    "people rely on. Plaid is proud to be an equal opportunity employer and values diversity."
)
_2185 = (
    "Position: P Open role · via a16z Speedrun 3d ago Staff Machine Learning Engineer (Research "
    "Scientist) - DFAI Plaid US $249k–368k\nPlaid# Staff Machine Learning Engineer (Research "
    "Scientist) - DFAI $249k–368k Remote-friendly Remote United StatesAT A GLANCE Staff ML "
    "Engineer. Plaid powers the tools millions of people rely on."
)
_289 = (
    "Stellenbezeichnung: Senior Backend & AI Engineer (all identities) Build intelligent backend"
    " systems that make a genuine impact in healthcare.Caspar Health is the leading digital "
    "platform for medical rehabilitation. Access to all Caspar offerings for…"
)
_777 = (
    "Job-ID: 12914 Drucken Begleite KPMG bei den zukünftigen Herausforderungen unserer "
    "Kund.innen. Es gibt gute Gründe für eine Karriere bei KPMG: In unseren Teams arbeiten "
    "rund 14.000 Mitarbeiterinnen. Über KPMG Informationen zum Unternehmen"
)
_3706 = (
    "Je springt in een snel groeiend veld waar AI echt dingen verandert.\n\nInteresse?\n"
    "Solliciteer direct via Will Werk. Laat Will weten dat jij de perfecte match bent!"
)
_3703 = (
    "Job Title: AI FDE Engineer - Banking Client Experience Required\n\nLocation: Hybrid London"
    "\n\nPriyanka Sharma\n\nSenior Delivery Consultant"
)
_1762 = (
    "A recently launched, boutique multi-strategy hedge fund is looking for a Lead AI Engineer "
    "to become its first dedicated AI hire."
)


@pytest.mark.parametrize(
    "company,text,url,want",
    [
        (
            "via Latent Roles",
            _2246,
            "https://www.learn4good.com/jobs/berlin/deutschland/software_entwicklung/5668587551/g/",
            "Melotech",
        ),
        (
            "via JoinStartup",
            _3263,
            "https://talents.vaia.com/companies/joinstartup/san-francisco/p-open-role-268180000/",
            "Plaid",
        ),
        (
            "via JoinStartup",
            _2185,
            "https://www.learn4good.com/jobs/seattle/washington/software_development/5667036549/e/",
            "Plaid",
        ),
        (
            "Aimlroles",
            _289,
            "https://www.learn4good.com/jobs/online/software_entwicklung/5560864976/g/",
            "Caspar Health",
        ),
        ("via Loomans & Matz AG", _777, "https://www.technikjobs.de/job/1956049", "KPMG"),
        # Recruiters whose posting names no employer: the "via" mark, not the recruiter.
        (
            "Will Werk",
            _3706,
            "https://www.willwerk.nl/vacatures/word-ai-solutions-b3f2c5",
            "via Will Werk",
        ),
        (
            "Vallum",
            _3703,
            "https://www.jobserve.com/gb/en/AI-FDE-ENGINEER-A61D35306D0880E13F/",
            "via Vallum",
        ),
        (
            "via eFinancialCareers",
            _1762,
            "https://www.reed.co.uk/jobs/lead-ai-engineer-boutique-hedge-fund-selby-jennings/57580544",
            "via eFinancialCareers",
        ),
    ],
)
def test_the_reposts_of_the_2026_12_09_audit_show_the_employer_their_posting_names(
    company, text, url, want
):
    assert employer.employer_of(company, text, url) == want


@pytest.mark.parametrize(
    "text",
    [
        "We have raised $20M. We are an equal opportunity employer.",
        "The team has raised the bar. Our company is revolutionizing logistics.",
        "Karriere bei uns: flexible Arbeitszeiten.",
        "# Requirements\n- Python",
    ],
)
def test_the_2026_12_09_phrases_name_no_employer_when_none_is_named(text):
    assert employer.employer_of("Jobgether", text) == "via Jobgether"


def test_will_werk_and_vallum_are_reposters_but_a_name_containing_them_is_not():
    assert employer.is_reposter("Will Werk") and employer.is_reposter("Vallum")
    assert employer.is_reposter("Aimlroles")
    assert not employer.is_reposter("Vallum Capital Partners")


# The data-quality audit of 2026-12-10 (HIR-745): new jobs that showed a recruiter, or a job
# title, as the employer. Excerpts of each stored posting.
_3791 = (
    "AI Product Engineer | AI-Native Accounting Platform | Berlin Onsite\n\nThe company\n"
    "Nobody in Europe has rebuilt the accounting stack in over 30 years.\n\n"
    "This start-up is changing that. It builds an AI financial operating system.\n"
    "• Backed by top-tier investors at SEED and about to raise Series A"
)
_3807 = (
    "Als AI Engineer in Amsterdam bouw je modellen voor duurzaamheid. Je spreekt vloeiend "
    "Nederlands en hebt ervaring met Python."
)
_3746 = (
    "Description\n\nTEKsystems Global Services is seeking experienced HPC AI/ML Platform "
    "Engineers to support one of the world's largest AI compute environments.\n\n"
    "About TEKsystems\n\nWe're partners in transformation. TEKsystems is an Allegis Group "
    "company.\n\nAbout TEKsystems and TEKsystems Global Services\n\nTEKsystems and TEKsystems "
    "Global Services are Allegis Group companies. Learn more at TEKsystems.com."
)
_3727 = (
    "About the OpportunityOur client is a fast-growing, YC-backed AI infrastructure company.\n"
    "They are looking for a Research Engineer, Simulation.\n"
    "This is a full-time, direct-hire role based primarily in San Francisco.\n"
    "• Join a fast-growing company: Work on AI infrastructure backed by eight-figure funding.\n\n"
    "Equal Opportunity & PrivacyPragmatike is an Equal Opportunity Employer. We recruit on "
    "behalf of our clients."
)
_2756 = (
    "Pragmatike is hiring a Staff Machine Learning Engineer in New York to define and build "
    "the company’s ML capabilities from the ground up."
)
_3809 = (
    "We're building Superpower Hub, a free mobile platform that helps young people in South "
    "Africa start their own business.\n\nWe're looking for an AI Engineer at Superpower Hub "
    "who wants to build something that changes lives."
)


@pytest.mark.parametrize(
    "job,company,text,url,want",
    [
        (
            3791,
            "Few&Far",
            _3791,
            "https://de.linkedin.com/jobs/view/ai-product-engineer-berlin-at-few-far-4500258260",
            "via Few&Far",
        ),
        (
            3807,
            "CareerValue B.V.",
            _3807,
            "https://nl.jooble.org/jdp/-679630145237873807",
            "via CareerValue",
        ),
        (
            3746,
            "TEKsystems c/o Allegis Group",
            _3746,
            "https://www.dice.com/job-detail/99866629-d81e-4b05-905f-5acb1434f01e",
            "via TEKsystems",
        ),
        (
            3727,
            "Principal AI/ML Engineer @ Pragmatike",
            _3727,
            "https://www.ziprecruiter.com/c/principal-ai-ml-engineer-pragmatike/Job/Research-Engineer",
            "via Pragmatike",
        ),
        (
            2756,
            "Pragmatike",
            _2756,
            "https://www.jobleads.com/us/job/founding-ml-engineer-build-ai-security-platform",
            "via Pragmatike",
        ),
        (
            3809,
            "Builders",
            _3809,
            "https://magnet.me/nl-NL/vacature/1122744/ai-engineer-at-superpower-hub",
            "Superpower Hub",
        ),
    ],
)
def test_the_recruiters_of_the_2026_12_10_audit_are_never_shown_as_the_employer(
    job, company, text, url, want
):
    assert employer.employer_of(company, text, url) == want


@pytest.mark.parametrize("job,company", [(3770, "TikTok USDS JV"), (3653, "TikTok USDS JV")])
def test_tiktok_usds_has_one_name_whatever_the_posting_board_wrote(job, company):
    assert employer.employer_of(company, None) == "TikTok USDS Joint Venture"
    assert employer.employer_of("TikTok USDS Joint Venture", None) == "TikTok USDS Joint Venture"


def test_3750_tiktok_usds_joint_venture_keeps_its_name():
    assert employer.employer_of("TikTok USDS Joint Venture", "TikTok recommendations") == (
        "TikTok USDS Joint Venture"
    )


@pytest.mark.parametrize(
    "company,want",
    [
        ("Principal AI/ML Engineer @ Pragmatike", "Pragmatike"),
        ("Senior ML Engineer  @  Acme GmbH", "Acme GmbH"),
        ("@Home Robotics", "@Home Robotics"),
        ("Acme@Labs", "Acme@Labs"),
    ],
)
def test_a_job_title_in_front_of_the_company_is_dropped(company, want):
    assert employer.clean_name(company) == want


def test_3736_compunnel_stays_as_its_posting_names_no_client():
    # Compunnel's posting never says it recruits for someone else, so it is not a reposter.
    assert not employer.is_reposter("Compunnel")
    assert employer.employer_of("Compunnel", "We are seeking an experienced ML Engineer.") == (
        "Compunnel"
    )


def test_builders_without_superpower_hub_in_the_posting_keeps_its_own_name():
    assert employer.employer_of("Builders", "Builders is hiring an AI Engineer.") == "Builders"


@pytest.mark.parametrize(
    "text,want",
    [
        # The reviewer note on HIR-623: a funding sentence names no employer.
        ("The company raised $50M and is looking for an AI Engineer.", "via Pragmatike"),
        # A real employer joined by "&" is still read.
        ("On behalf of Johnson & Johnson we are hiring.", "Johnson & Johnson"),
        ("Our client Acme Robotics is hiring an ML Engineer.", "Acme Robotics"),
    ],
)
def test_a_recruiter_named_inside_a_cue_is_never_the_employer_but_a_client_is(text, want):
    assert employer.employer_of("Pragmatike", text) == want


# The data-quality audit of 2026-12-12 (HIR-775): recruiters stored as the employer whose
# posting says it recruits for a client it does not name, and Meta stored as "Facebook".
# Excerpts of each stored posting.
_3941 = (
    "VP of AI Engineering\n\nSan Francisco\nWhy this role exists\n\nOur clients are Series B to "
    "pre IPO software companies, roughly 150 to 1,500 people, where AI is now the product.\n\n"
    "How we work with you\n\nWe read every application ourselves. Nothing is shared with a "
    "client until you have said yes.\n\nAldenvere®. Access. Direction. Trust."
)
_3971 = (
    "AI Systems Engineer (Security Technology) – Chicago, IL (on-site)\n\nI'm working with a "
    "well-established US security systems integrator that places embedded technical teams "
    "inside some of the world's best-known technology companies. They're looking for an AI "
    "Systems Engineer to work on-site at a global tech client in Chicago.\n\n"
    "• Deploying and supporting AI security platforms such as Ambient.ai, Cobalt AI and Genetec"
)
_2561 = (
    "Job Description\nAI/ML Engineer\nLocation: New York, NY\nAbout the role and the company.\n"
    "James Search Group is working closely with a top-tier global property & casualty "
    "insurance carrier to identify an AI/ML Engineer to join their enterprise Data and "
    "Artificial Intelligence division."
)
_2814 = (
    "People Hive is supporting a client in the search for a talented Reconstruction-AI "
    "Engineer to develop advanced muon imaging and 3D tomographic reconstruction solutions.\n\n"
    "The client combines particle physics, next-generation detectors and AI."
)
_1748 = (
    "Lead AI Engineer, Internal Tooling\n\nLocation: Remote, Nationwide\n\nOur client is "
    "seeking a senior, hands-on engineer to shape a new generation of intelligent internal "
    "systems."
)
_1194 = (
    "Machine Learning Engineer (AI Safety)\n\nThe Opportunity\n\n\n\nWe are working with a "
    "leading AI and technology consultancy that specialises in developing and deploying "
    "advanced AI solutions across government, financial services, defence and other critical "
    "industries.\n\n\n\nThey are looking for an experienced Machine Learning Engineer to join "
    "their National Security and AI Safety team."
)
_288 = (
    "Our client in Berlin is expanding its AI capabilities and is looking for an experienced "
    "AI Tech Lead to take ownership of the company's AI landscape."
)


@pytest.mark.parametrize(
    "job,company,text,want",
    [
        (3941, "Aldenvere®", _3941, "via Aldenvere"),
        (3971, "Cento", _3971, "via Cento"),
        (2561, "James Search Group", _2561, "via James Search Group"),
        (2814, "People Hive HR Consultancies LLC", _2814, "via People Hive"),
        (1748, "Blue Signal Search", _1748, "via Blue Signal Search"),
        (1194, "Searchability", _1194, "via Searchability"),
        (288, "BE Consultancy Group", _288, "via BE Consultancy Group"),
    ],
)
def test_the_recruiters_of_the_2026_12_12_audit_are_shown_via_the_recruiter(
    job, company, text, want
):
    assert employer.employer_of(company, text) == want
    # The mark is read again as the recruiter, so a second run keeps it.
    assert employer.is_via(want)
    assert employer.employer_of(want, text) == want


@pytest.mark.parametrize("job", [3935, 3352, 3268, 2771, 2748, 2746, 2681])
def test_facebook_whose_posting_opens_with_meta_is_meta(job):
    text = "Meta is seeking a Software Engineer to join our Systems ML Engineering team."
    assert employer.employer_of("Facebook", text) == "Meta"
    assert employer.employer_of("Meta", text) == "Meta"


# Direct employers whose postings talk about their own clients (excerpts of stored jobs: BCG
# 1857, Deloitte Consulting 2960, Slalom 2703), and sentences a consultancy could write about
# its clients without recruiting for one.
_1857 = (
    "Today, we help clients with total transformation-inspiring complex change. We work in a "
    "uniquely collaborative model across the firm and throughout all levels of the client "
    "organization, generating results that allow our clients to thrive. You'll have the "
    "chance to partner with clients in a variety of BCG regions and industries. Our work often "
    "requires travel to client sites."
)
_2960 = (
    "Du willst im Bereich Consulting – Artificial Intelligence and Data Kunden helfen, "
    "strategische Entscheidungen zu AI & Data zu treffen? Als Senior Consultant AI Engineering "
    "(m/w/d) unterstützt du unsere Kunden beim Aufbau skalierbarer, produktiver Lösungen."
)
_2703 = (
    "Employees must be willing to be onsite at the client and/or Slalom office when needed. "
    "Slalom's AI Systems & Platforms team focuses on production AI systems for enterprise "
    "clients. We build practical, scalable AI solutions, partner with leading technology "
    "platforms, and help clients move from AI ambition to production outcomes."
)


@pytest.mark.parametrize(
    "company,text",
    [
        ("Boston Consulting Group", _1857),
        ("Deloitte Consulting GmbH", _2960),
        ("Slalom", _2703),
        ("Slalom", "Our clients are Fortune 500 companies across every industry."),
        (
            "Boston Consulting Group",
            "We are working with a leading insurer to identify savings across its claims process.",
        ),
        (
            "Deloitte Consulting GmbH",
            "Our client is a global bank seeking to modernise its data platform; you will join "
            "our team on site.",
        ),
        (
            "Slalom",
            "You will be supporting a client in the retail sector with its AI roadmap.",
        ),
    ],
)
def test_a_direct_employer_describing_its_own_clients_keeps_its_name(company, text):
    assert not employer.recruits_for_unnamed_client(text)
    assert employer.employer_of(company, text) == company


def test_a_client_cue_with_the_client_named_does_not_hide_a_named_reposters_client():
    # A known reposter still has its named client read off the posting first.
    text = "Our client Acme Robotics is hiring an ML Engineer. Our client is seeking a lead."
    assert employer.employer_of("Pragmatike", text) == "Acme Robotics"


def test_1000_a_stored_via_mark_is_never_turned_back_into_the_recruiter():
    """HIR-775 follow-up: "via Futuri GmbH" (job 1000), whose posting has no client cue and
    names no other employer, stays marked rather than becoming "Futuri GmbH"."""
    text = "Data Engineer / KI-Entwickler (m/w/d) – Geodaten & GIS. Du entwickelst Datenpipelines."
    assert employer.employer_of("via Futuri GmbH", text) == "via Futuri GmbH"
    assert employer.employer_of("via Futuri GmbH", None) == "via Futuri GmbH"
    # Another employer the posting names still wins over the mark.
    assert employer.employer_of("via Kimchi", "Made by Cast AI.") == "Cast AI"
    assert employer.employer_of("via Jobot", "Flo Health is looking for an ML Engineer.") == (
        "Flo Health"
    )


# The data-quality audit of 2026-12-13 (HIR-780): board codes, recruiters and a cut number,
# each a stored job with the sentence of its posting that names the employer.
@pytest.mark.parametrize(
    "job, company, text, want",
    [
        (
            2055,
            "gleanwork",
            "About Glean:\n\nGlean is the Work AI platform that helps everyone work smarter.",
            "Glean",
        ),
        (
            1333,
            "bjakcareer",
            "ABOUT BJAK\n\nThe original mission of BJAK is we believe people deserve smarter "
            "ways to plan, save and grow their money.",
            "BJAK",
        ),
        (
            1509,
            "q2ebanking",
            "Q2 is seeking a Machine Learning Engineer to design, implement, and scale AI "
            "solutions.",
            "Q2",
        ),
        (
            4092,
            "Skdse",
            "At Stark, we forge the future of European and national security.",
            "Stark",
        ),
    ],
)
def test_a_board_code_becomes_the_name_its_posting_uses(job, company, text, want):
    assert employer.employer_of(company, text) == want


def test_a_slug_the_posting_does_not_name_by_its_start_keeps_its_own_name():
    # "gleanwork" is not read as an employer the posting names that the code does not start
    # with, nor as a one-letter one.
    assert employer.employer_of("gleanwork", "Acme is seeking an engineer.") == "gleanwork"
    assert employer.employer_of("zalando", "Zalando is seeking an engineer.") == "Zalando"


@pytest.mark.parametrize(
    "job, company, text, want",
    [
        # "Working @ <Company>" and "As a … at <Company>, you'll": the client is named.
        (
            4096,
            "Eleve Talent",
            "As a Founding Engineer at Sonder Health, you'll work directly with our Head of "
            "Engineering.\n\nWorking @ Sonder Health\n\nCompensation",
            "Sonder Health",
        ),
        # "My client is": the client is not named.
        (
            4035,
            "Stabile Search",
            "My client is a well-funded ($100M Series A) AI research lab building self-improving "
            "multi-agent systems, and they are looking for exceptional researchers.",
            "via Stabile Search",
        ),
        # No client wording at all: a recruiter seen on the stored job.
        (
            4045,
            "Saragossa",
            "It's a growing, well-funded company with equity on offer, and it's expanding fast "
            "in the US.",
            "via Saragossa",
        ),
        # "Our client is an established …", the role joining the client's team; the emoji in
        # the stored name goes from the mark.
        (
            2635,
            "Code Compass 🧭",
            "Our client is an established technology-driven organisation specialising in the "
            "development of intelligent software solutions.\n\nOperating at the intersection "
            "of software engineering and generative AI, they are investing heavily and "
            "expanding their engineering team.",
            "via Code Compass",
        ),
    ],
)
def test_the_recruiter_wordings_of_the_2026_12_13_audit(job, company, text, want):
    assert employer.employer_of(company, text) == want


def test_a_consultancy_saying_our_client_is_keeps_its_name():
    """HIR-780: "Our client is a …" from a company that serves the client itself, with the
    role joining its own team, is not read as a recruiter's."""
    text = (
        "Our client is a leading European bank modernising its data platform. You will join "
        "our team of consultants and work on site with their engineers."
    )
    assert not employer.recruits_for_unnamed_client(text)
    assert employer.employer_of("Capgemini Invent", text) == "Capgemini Invent"


def test_4108_a_number_the_posting_writes_in_front_of_the_name_is_kept():
    text = "Job-ID: 1346858Company: 360 Treasury Systems AGDepartment: Software Development"
    assert employer.employer_of("Treasury Systems", text) == "360 Treasury Systems"
    assert employer.employer_of("360 Treasury Systems AG", text) == "360 Treasury Systems AG"
    # At the start of a line, or after "at" with punctuation behind the name.
    assert employer.employer_of("Treasury Systems", "360 Treasury Systems\nFrankfurt") == (
        "360 Treasury Systems"
    )
    assert employer.employer_of("Treasury Systems", "Work at 360 Treasury Systems, the FX") == (
        "360 Treasury Systems"
    )


@pytest.mark.parametrize(
    "company, text, want",
    [
        # A feed's code in front still goes: the posting never writes it so.
        ("020 Cisco Systems, Inc.", "Cisco Systems, Inc. is hiring.", "Cisco Systems, Inc."),
        ("020 Cisco Systems, Inc.", None, "Cisco Systems, Inc."),
        # A date, a year or a phone number in front of the name is not part of it (248, 777).
        ("Melotech", "arbeitnow Melotech 10/20/2026 Melotech is revolutionizing media", "Melotech"),
        ("Acme", "Since 2015 Acme has built robots.", "Acme"),
        ("KPMG", "Rückfragen unter 0800 5764 562 (0800 KPMG JOB).", "KPMG"),
        # A head-count is not part of the name (the reviewer's cases on HIR-780).
        ("Zalando", "Join over 500 Zalando engineers building fashion tech.", "Zalando"),
        ("SAP", "You will join 100 SAP consultants in Walldorf.", "SAP"),
        ("Zalando", "About 500 Zalando engineers work in Berlin.", "Zalando"),
    ],
)
def test_a_number_that_is_not_part_of_the_name_is_not_added(company, text, want):
    assert employer.employer_of(company, text) == want


# The data-quality audit of 2026-12-14 (HIR-804): recruiters hiding their client under new
# wordings, each a stored job with the sentences of its posting that say so.
_4132 = (
    "Founding Machine Learning Engineer | Frontier AI x Healthcare We're partnering with an "
    "early-stage AI-for-Science company developing foundation models across large-scale "
    "biological and multimodal datasets, with the goal of translating frontier machine "
    "learning into real-world healthcare applications. Built by leaders with backgrounds "
    "across frontier AI research and biotechnology, the team brings together serious "
    "compute, unique datasets, and deep expertise across foundation models, scientific ML, "
    "and research engineering. They're now looking for a Founding Machine Learning Engineer "
    "to join at an early stage."
)


@pytest.mark.parametrize(
    "job, company, text, want",
    [
        (
            4170,
            "Searchability",
            "A Senior Machine Learning Engineer is sought for a growing engineering team "
            "delivering advanced AI and machine learning solutions in the National Security "
            "space.\n\nYou will lead architecture and engineering decisions, build scalable "
            "production-grade ML systems, advise clients and mentor junior engineers.",
            "via Searchability",
        ),
        (
            4159,
            "Ai Futures",
            "AI Futures are engaged on the search for a Senior AI Engineer to work at a top "
            "financial services organisation based in central Frankfurt.",
            "via Ai Futures",
        ),
        (
            4126,
            "Primis",
            "Train the policy. Run it on an industrial robot.\n\nAbout the company:\n\nOur "
            "client is a venture backed Physical AI company in Columbus, Ohio, working to close "
            "the skilled labor gap.\n\nAbout the team:\n\nYou will join the Sensing and "
            "Embodied Intelligence team.",
            "via Primis",
        ),
        (4132, "EPM Scientific", _4132, "via EPM Scientific"),
        (
            4158,
            "APRIORI - business solutions",
            "Unser Klient ist ein etabliertes Technologie- und Softwareunternehmen im Großraum "
            "Hamburg.\n## **Das bietet unser Klient**\n• Unbefristete Festanstellung",
            "via APRIORI - business solutions",
        ),
    ],
)
def test_the_recruiter_wordings_of_the_2026_12_14_audit(job, company, text, want):
    assert employer.recruits_for_unnamed_client(text)
    assert employer.employer_of(company, text) == want


@pytest.mark.parametrize(
    "text",
    [
        # "Our client is …" without an "About the company" heading over it: a consultancy's
        # customer, as before.
        "About us:\n\nWe are a data consultancy. Our client is a bank modernising its platform.",
        "Our client is a venture backed bank; you will join our consulting team.",
        # A heading about the role, not the company.
        "About the role:\n\nOur clients are insurers across Europe.",
        # An employer's own team: "sought for our team", "we".
        "A Data Scientist is sought for our growing team in Munich.",
        "A Data Scientist is sought for a new team we are building in Munich.",
        # "sought" for a contract, not for a company or team.
        "An engineer is sought for a 12-month contract.",
        # A German consultancy's customers ("Kunde"), not a recruiter's client.
        "Unser Kunde ist ein führender Versicherer. Wir unterstützen unsere Kunden bei der KI.",
        "Das bieten wir: Ein Team, das unsere Kunden begeistert.",
        # "engaged" in another sense.
        "Our engineers are engaged in the search for better ranking models.",
    ],
)
def test_the_2026_12_14_wordings_do_not_catch_an_employers_own_posting(text):
    assert not employer.recruits_for_unnamed_client(text)
    assert employer.employer_of("Acme Consulting", text) == "Acme Consulting"


# The same audit: a repost site's name stored as the company, on a posting that names the
# employer.
@pytest.mark.parametrize(
    "job, company, text, url, want",
    [
        (
            4117,
            "Nubeero Limited",
            "Senior Staff Machine Learning Engineer, Post Training via Greenhouse | Location: "
            "Remote About the role Airbnb was born in 2007 when two hosts welcomed three guests "
            "to their San Francisco home. Machine Learning and Artificial Intelligence are at the "
            "heart of the Airbnb product. You will optimize models for deployment on Airbnb’s ML "
            "Infrastructure. Airbnb is committed to working with the broadest talent pool.",
            "https://talents.vaia.com/companies/nubeero-limited/new-york/a-senior-staff/",
            "Airbnb",
        ),
        (
            4118,
            "Praxis, Inc.",
            "Paylocity is seeking a Manager of Machine Learning Engineering to lead a talented "
            "team. This remote position offers strong compensation within the Paylocity "
            "ecosystem.",
            "https://talents.vaia.com/companies/praxis-inc/new-york/remote-ml-engineering/",
            "Paylocity",
        ),
        (
            4124,
            "Bay Area Chronicle",
            "Reddit seeks an experienced machine-learning infrastructure professional to "
            "architect, implement, and maintain foundational systems for feeds ranking.",
            "https://www.jobleads.com/us/job/machine-learning-platform-engineer--san-francisco",
            "Reddit",
        ),
    ],
)
def test_a_repost_sites_name_gives_way_to_the_employer_its_posting_names(
    job, company, text, url, want
):
    assert employer.employer_of(company, text, url) == want


def test_a_repost_naming_no_employer_is_shown_via_the_repost_site():
    assert employer.employer_of("Bay Area Chronicle", "An ML engineer is needed.") == (
        "via Bay Area Chronicle"
    )


def test_a_recruiter_a_repost_names_as_the_hirer_is_marked_not_shown_as_the_employer():
    """HIR-804: the repost's posting names a recruiter that fills the role for a client it
    does not name; the recruiter is marked, never shown as the employer."""
    text = (
        "Searchability is a specialist AI recruiter. Searchability is working with a growing "
        "defence AI company. They are looking for a Senior ML Engineer."
    )
    assert employer.employer_of("Bay Area Chronicle", text) == "via Searchability"
    # A client the posting names is still the employer.
    assert employer.employer_of("Bay Area Chronicle", "Reddit is seeking an engineer.") == "Reddit"


@pytest.mark.parametrize(
    "text",
    [
        # "seeks" with no person after it, and a year that is not a founding.
        "The team seeks to improve ranking.",
        "Acme seeks funding for its next round.",
        "Our product was born in the cloud.",
    ],
)
def test_the_new_employer_phrases_need_a_hire_or_a_founding_year(text):
    assert employer.employer_in_text(text) is None


def test_other_stored_jobs_the_2026_12_14_wordings_move_are_moved_as_their_postings_say():
    """HIR-804: two stored jobs outside the ticket's list that the new wordings reach, each
    supported by its own posting: a recruiter whose client is "Unser Mandant ist …" (389),
    and a repost marked "via Energy Jobline ZR" whose posting opens "Strella seeks" (2770)."""
    text_389 = (
        "Job-Nr: 2684753GS\nEinsatzort: Berlin\n\nUnser Mandant ist die Management-, Fach- und "
        "Technologieberatung für Deutschlands führende Banken und Fondsgesellschaften."
    )
    assert employer.employer_of("Passion for People GmbH", text_389) == "via Passion for People"
    text_2770 = (
        "Strella seeks an ambitious data scientist with 5+ years of experience to help build "
        "the next generation of modeling and prediction engines for shelf life."
    )
    assert employer.employer_of("via Energy Jobline ZR", text_2770) == "Strella"


# The data-quality audit of 2026-12-15 (HIR-811): each a stored job with its posting's own
# words.
@pytest.mark.parametrize(
    "job, company, text, want",
    [
        (
            4111,
            "Oakwell Hampton Group",
            "I’m currently partnering with an ambitious, VC-backed European FinTech scale-up that "
            "is building an AI-first financial services platform for SMEs!\n\nThey're now looking "
            "to appoint a Head of AI to take ownership of their AI strategy.",
            "via Oakwell Hampton Group",
        ),
        (
            3396,
            "Big Wave Digital - USA",
            "Big Wave Digital is partnering with a fast-growing, venture-backed legal AI startup "
            "that is building the largest dataset of US case law. They're actively hiring Senior "
            "Software Engineers to join a small team.",
            "via Big Wave Digital",
        ),
        (
            4043,
            "Evolve Group",
            "We’ve partnered with one of the most ambitious and technically rigorous AI research "
            "labs in the world.\n\nThey are now hiring ML Infrastructure Engineers to design and "
            "scale the systems.",
            "via Evolve Group",
        ),
        (
            3613,
            "Inventure",
            "I've partnered with a New York startup building a consumer AI assistant that plans "
            "and books hotels.",
            "via Inventure",
        ),
        (
            4177,
            "Russell Tobin",
            "Russell Tobin is partnering with an innovative, fast-growing fintech startup in New "
            "York City to identify an AI / ML Engineer.",
            "via Russell Tobin",
        ),
        (
            2589,
            "Fuel Talent",
            "Fuel Talent is partnering with a well-funded AI startup in Seattle to recruit a "
            "Software Engineer who will own full-stack projects end-to-end.",
            "via Fuel Talent",
        ),
        (
            1497,
            "Fintal Partners",
            "We’re partnering with a leading global trading firm to hire a Machine Learning "
            "Engineer to make ML models run as fast as possible.",
            "via Fintal Partners",
        ),
        (
            3261,
            "Shields Group Search",
            "Shields Group Search is partnering with an early-stage AI startup seeking a Founding "
            "Engineer in San Francisco or New York.",
            "via Shields Group Search",
        ),
        (
            2001,
            "Nigel Frank International",
            "We are working with an established, forward-thinking organisation looking to appoint "
            "a Senior AI Engineer into its growing AI Engineering function.",
            "via Nigel Frank International",
        ),
        (
            1694,
            "Oxford Knight",
            "I'm working with several of the world's leading quantitative trading firms and "
            "systematic investment managers looking for exceptional engineers.",
            "via Oxford Knight",
        ),
        (
            3161,
            "Henderson Scott",
            "We’re partnering with a global tech powerhouse on a high-impact Applied Scientist "
            "hire, developing intelligent machine learning systems.",
            "via Henderson Scott",
        ),
        (
            1710,
            "Stelvio Inc.",
            "Immediate Start\n\nI’m partnering with an Austin-based AI company expanding its "
            "engineering team to build domain-specialized models.",
            "via Stelvio",
        ),
        (
            2265,
            "Dex",
            "Dex is partnering with a Series A startup building native agentic infrastructure for "
            "private equity funds. You will join as a Senior AI Engineer.",
            "via Dex",
        ),
        (
            1913,
            "Dex",
            "Dex is partnering with a well-funded London startup building multimodal AI. You will "
            "be the first engineering hire.",
            "via Dex",
        ),
        (3458, "Dex", "This role is with one of Dex's trusted partner companies.", "via Dex"),
        (
            4185,
            "Skyrocket Ventures",
            "This opportunity is with one of our client companies for a full-time hire.",
            "via Skyrocket Ventures",
        ),
        (
            2881,
            "Calyptus",
            "This role is being recruited by Calyptus on behalf of one of our clients.",
            "via Calyptus",
        ),
        (
            2875,
            "CoffeeSpace",
            "This role is being recruited by CoffeeSpace on behalf of an anonymous seed-stage "
            "startup.",
            "via CoffeeSpace",
        ),
        (
            1702,
            "Salt",
            "pSalt is currently hiring for one of our clients in the Amsterdam area.",
            "via Salt",
        ),
        (
            4070,
            "Signify Technology",
            "Signify Technology is recruiting a forward deployed engineering leader for an "
            "early-stage AI company that helps enterprises become AI-native.",
            "via Signify Technology",
        ),
        (
            1184,
            "Selby Jennings",
            "Our client, a leading global hedge fund, is looking for an Applied AI Engineer in "
            "London.",
            "via Selby Jennings",
        ),
        (
            3804,
            "Scot Lewis Associates",
            "My client, a global Hedge Fund & Asset Management firm are looking for a permanent "
            "Full Stack AI Engineer to join the team.",
            "via Scot Lewis Associates",
        ),
        (
            2863,
            "Hunter Bond",
            "My client are seeking a senior Engineer with extensive experience.",
            "via Hunter Bond",
        ),
        (
            3423,
            "Lorven Technologies, Inc.",
            "Our client is looking for ML Engineer position in Mountain View, CA location.",
            "via Lorven Technologies",
        ),
        (
            2968,
            "DCV Technologies",
            "If so, our client is looking for someone like you!",
            "via DCV Technologies",
        ),
        (
            2267,
            "Picture More Ltd",
            "Our client is an equal opportunity employer. They celebrate diversity.",
            "via Picture More",
        ),
        (
            1911,
            "Ryder Reid Legal",
            "London | International Law Firm\n\nRyder Reid Legal is a recruitment specialist.",
            "via Ryder Reid Legal",
        ),
        (
            3501,
            "Storm2",
            "Storm2 is a specialist FinTech recruitment firm with clients across Europe.",
            "via Storm2",
        ),
        (
            2718,
            "Projekt 3T GmbH",
            "Für unseren Mandanten, einen namhaften deutschen Konzern mit starker Marke, suchen "
            "wir eine erfahrene Persönlichkeit.",
            "via Projekt 3T",
        ),
        (
            2955,
            "Projekt 3T GmbH",
            "Gesprächskultur gibt.\n\nÜber unseren Mandanten\n\nEin modernes Unternehmen.",
            "via Projekt 3T",
        ),
        (
            2812,
            "Projekt 3T GmbH",
            "conversational culture.\nAbout our client\nA modern service company.",
            "via Projekt 3T",
        ),
        (
            863,
            "TechMinds GmbH",
            "Wir besetzen Fach-\nund Führungspositionen exklusiv im Auftrag unserer Mandanten.",
            "via TechMinds",
        ),
        (
            2625,
            "SThree",
            "Über das Unternehmen\nUnser Mandant zählt zu den führenden IT-Beratungen.",
            "via SThree",
        ),
        # Nothing in the posting says so: the list of known recruiters.
        (
            4187,
            "Cross Border Talents",
            "A high-growth AI startup in San Francisco is seeking a Senior Full Stack Engineer.",
            "via Cross Border Talents",
        ),
        (
            2628,
            "DeepRec.ai",
            "DeepRec.ai is partnering with one of Europe's leading software companies for the "
            "fitness industry.",
            "via DeepRec.ai",
        ),
        (
            1832,
            "Hackajob Ltd",
            "Our client is a global legal and business information company.",
            "via Hackajob",
        ),
        # The wrong name, or none.
        (
            4221,
            "Sigma Gamma Rho Sorority, Inc",
            "Capital One is hiring an AI Engineer 5 for its Intelligent Foundations team.",
            "Capital One",
        ),
        (
            4190,
            "ATOMS Careers page",
            "Atoms is building the machines that power the next era of progress.",
            "Atoms",
        ),
        (
            4259,
            "Data & AI consultancy",
            "A boutique Data AI consultancy in Amsterdam is seeking an AI Engineer.",
            "Unnamed client",
        ),
        (
            3821,
            "Empresa Confidencial",
            "Empresa Confidencial is seeking a skilled Senior AI Engineer.",
            "Unnamed client",
        ),
        (
            3906,
            "IT / SAP Consulting Unternehmen, 1001 bis 5000 Mitarbeiter",
            "Der Arbeitgeber\nUnser Mandant gehört zu den 5 größten IT-Dienstleistern.",
            "Unnamed client",
        ),
        (0, "mistral.ai", "About Mistral", "Mistral AI"),
        (3471, "Mistral", "Mistral is hiring.", "Mistral AI"),
    ],
)
def test_the_2026_12_15_audit_recruiters_and_wrong_names(job, company, text, want):
    got = employer.employer_of(company, text, "https://www.deeprec.ai/jobs/x")
    assert got == want
    assert employer.employer_of(got, text, "https://www.deeprec.ai/jobs/x") == want


@pytest.mark.parametrize(
    "company, text",
    [
        # Stored jobs whose poster hires the person itself (1745, 3878, 2203, 3431, 3572, 3805).
        (
            "GlobalLogic",
            "Our Client is leading private bank based out of Las Vegas which provides credit "
            "card products.",
        ),
        (
            "Levi, Ray & Shoup",
            "LRS is seeking (2) AI Developers for a 6-month contract to hire opportunity with "
            "our client in Central Illinois!",
        ),
        (
            "advanced engineering GmbH",
            "You will be employed by advanced engineering GmbH and work directly with our "
            "client's project team.",
        ),
        ("Project A", "We are looking for support in the Berlin office of our client company."),
        (
            "Fieldfisher",
            "Gemeinsam beraten wir unsere Mandant:innen klar. Für unsere Mandanten entwickeln "
            "wir Lösungen, dafür suchen wir dich.",
        ),
        ("Deloitte", "An opportunity to join Deloitte for an engagement with one of our clients."),
        # A company's partners and customers, with no hire for them.
        ("Acme", "We are partnering with a hospital to identify new ways for engineers to help."),
        ("Acme", "We are working with a leading bank looking for a way to help its analysts."),
        ("Acme", "Our client, a leading bank, is looking for a partner to modernise."),
        ("Acme", "Acme sells software. Every customer is a recruitment agency."),
    ],
)
def test_a_company_hiring_for_itself_keeps_its_name_beside_its_clients(company, text):
    assert employer.employer_of(company, text) == company


# HIR-1128, the data-quality audit of 2026-12-18: each stored job's name, the words of its
# posting that decide, and the name it must get.
_AUDIT_2026_12_18 = [
    # The posting names another company than the board does.
    (4497, "The Roar", "Dialogue AI is seeking a Senior Software Engineer.", "Dialogue AI"),
    (
        4499,
        "Ashby, Inc.",
        "Machina Cognita Technologies is seeking a Junior Software Engineer.",
        "Machina Cognita Technologies",
    ),
    (4523, "Shield", "The Chief AI Engineer at Shield AI is responsible for", "Shield AI"),
    (4524, "Shield", "The Senior AI Engineer at Shield AI develops and deploys", "Shield AI"),
    (3694, "Shield", "Shield AI is a venture-backed defense-tech company.", "Shield AI"),
    (
        4546,
        "AD Spain",
        "About Analog Devices\n\nAnalog Devices, Inc. (NASDAQ: ADI) is a global leader.",
        "Analog Devices",
    ),
    (2155, "100", "About Us:\n\nTrimble is an industrial technology company.", "Trimble"),
    (3650, "URise", "Anthropic is hiring a Staff+ engineer for Platform Safety.", "Anthropic"),
    (4064, "URise", "Anthropic is seeking a software engineer.", "Anthropic"),
    (3528, "MexicoDev", "Via Agentic is a small AI consultancy.", "Via Agentic"),
    (3473, "Net Influencer", "Manychat is hiring an AI Engineer in Amsterdam.", "Manychat"),
    (3399, "Adam AI Labs, Inc", "Interfaze is hiring an AI Engineer & Researcher.", "Interfaze"),
    (3232, "Game Companies", "Epic Games is seeking a systems design professional.", "Epic Games"),
    (
        3192,
        "Warmada",
        "SambaNova Systems is seeking a Machine Learning Engineer Intern.",
        "SambaNova Systems",
    ),
    (
        2861,
        "Loosli TechSolutions GmbH",
        "SERGENTA AI seeks an AI Engineer in New York.",
        "SERGENTA AI",
    ),
    (2650, "Loosli TechSolutions GmbH", "Mid Full-time\n\nAbout SERGENTA AI\n", "SERGENTA AI"),
    (2693, "Alternance Amazon", "Amazon AWS Quick is seeking an Engineer.", "Amazon"),
    (2118, "Software", "BetterHelp is seeking a Staff Machine Learning Engineer.", "BetterHelp"),
    (2100, "EducationPals", "DexCare is looking for a Senior Engineer.", "DexCare"),
    (1922, "Latitude", "Fairphone is hiring an Android Full-stack AI Engineer.", "Fairphone"),
    (1786, "a16z", "Kanu AI is hiring an AI engineer to own the AI systems.", "Kanu AI"),
    # A recruiter that hides its client.
    (
        4501,
        "Prairie Consulting Services",
        "W2 contractor only as position is a contract to hire.\n\nJoin the AI & Emerging "
        "Technology team of a leading global financial institution investing in intelligent "
        "automation and Digital Coworkers. This is an exciting opportunity.",
        "via Prairie Consulting Services",
    ),
    (
        4473,
        "JeffreyM Consulting",
        "• **This is a full-time W2 position with our client - fully onsite in San Francisco***",
        "via JeffreyM Consulting",
    ),
    (
        4487,
        "Raag Solutions",
        "Please share resumes of candidates who match the job description and cost.",
        "via Raag Solutions",
    ),
    (
        4489,
        "Raag Solutions",
        "Raag Solutions LLC. is seeking candidates for two AI/ML-focused roles.",
        "via Raag Solutions",
    ),
    (
        4539,
        "Ncounter",
        "Ncounter is partnering with a leading technology consultancy to recruit experienced AI "
        "Engineers for two exciting public sector programmes.",
        "via Ncounter",
    ),
    (4540, "Picture More", "About the firm\n\nA London law firm.", "via Picture More"),
    (
        4541,
        "Sorcer",
        "Sorcer works with a profitable, growing applied AI company in London seeking a Senior "
        "AI Engineer to own its AI layer.",
        "via Sorcer",
    ),
    (
        1817,
        "NOX WHITE GmbH",
        "Die **NOX WHITE GmbH** ist als Personalvermittlung auf der Suche nach erfahrenen "
        "IT-Spezialisten für Unternehmen in Berlin.",
        "via NOX WHITE",
    ),
    (
        3438,
        "Tim&Co",
        "Wir von Tim & Co, einem Design- und Digitalbüro, suchen für ein junges Tech-Startup "
        "einen erfahrenen AI Engineer / Full-Stack Developer (m/w/d).",
        "via Tim&Co",
    ),
    # One employer under two names.
    (1387, "thealleninstitute", "We seek a Research Engineer.", "Allen Institute for AI"),
    (
        3819,
        "the Allen Institute",
        "The Asta Team at the Allen Institute for AI (Ai2) is a research team.",
        "Allen Institute for AI",
    ),
    (2890, "Nvidia", "NVIDIA is widely considered a desirable employer.", "NVIDIA"),
    (1880, "Tik Tok", "About TikTok\n\nTikTok is the leading destination.", "TikTok"),
    (2944, "Tenex", "Explore our culture deck at TENEX.AI.", "TENEX.AI"),
    (2846, "TENEX.AI", "Explore our culture deck at TENEX.AI.", "TENEX.AI"),
    (
        3740,
        "International Business Machines Corporation",
        "IBM Software is seeking an engineer.",
        "IBM",
    ),
]


@pytest.mark.parametrize("job, company, text, want", _AUDIT_2026_12_18)
def test_the_2026_12_18_audit_wrong_names(job, company, text, want):
    got = employer.employer_of(company, text, "https://www.jobleads.com/us/job/x")
    assert got == want
    assert employer.employer_of(got, text, "https://www.jobleads.com/us/job/x") == want


@pytest.mark.parametrize(
    "company, text",
    [
        # The stored jobs the ticket says keep their names (4194, 4050, 4409, 3202, 2203).
        ("Fortive Corporation", "Accruent is seeking an AI Engineer."),
        ("BioLegend, Inc.", "Revvity is seeking a Data Scientist."),
        ("Advanced Micro Devices", "AMD is seeking a Staff Engineer."),
        (
            "advanced engineering GmbH",
            "Permanent position with advanced engineering GmbH\n\nFor a client in the automotive "
            "industry in Munich, we are looking for an AI engineer.",
        ),
        (
            "advanced engineering GmbH",
            "For a renowned automotive manufacturer in Munich, we are looking for a Machine "
            "Learning Engineer.",
        ),
        # A borrowed name on the company's own posting (The Roar: 3968, 3656).
        ("The Roar", "The Roar is hiring an early-career engineer."),
        ("Latitude", "We are hiring an engineer. Fairphone is hiring too."),
        ("Ashby, Inc.", "Our team is looking for an engineer."),
        # An unrelated company that shares a short name.
        ("Shield", "Shield helps banks monitor communications."),
        ("Tenex", "Tenex is hiring a consultant."),
        ("a16z", "Andreessen Horowitz is hiring an AI Engineer."),
        # Near the recruiters' wordings, at a company that hires for itself.
        ("Acme", "You will hold a key position with our client success team."),
        ("Acme", "Acme works with a logistics company to cut waste. We are seeking an Engineer."),
        ("Acme", "Wir suchen für ein Unternehmen eine Lösung und bauen sie."),
        ("Acme", "Die Stelle wird nicht im Rahmen einer Personalvermittlung besetzt."),
    ],
)
def test_the_2026_12_18_rules_leave_other_names_alone(company, text):
    assert employer.employer_of(company, text) == company


# The data-quality audit of 2026-12-16 (HIR-936): each text is cut from the stored job's posting.
TEMPLETON = "Templeton & Partners - Innovative & Inclusive Hiring Solutions"


@pytest.mark.parametrize(
    "job, company, text, want",
    [
        (
            4289,
            "Colossus Technologies Group",
            "We're partnering with a well-funded, high-growth AI startup that is building "
            "intelligent agents capable of automating complex enterprise workflows.",
            "via Colossus Technologies Group",
        ),
        (
            4343,
            "Code Compass 🧭",
            "Join our client, a deeptech company developing next-generation technology using AI.",
            "via Code Compass",
        ),
        (
            4349,
            "Morgan Hunt",
            "Morgan Hunt is a multi-award-winning recruitment business for interim, contract and "
            "temporary recruitment and acts as an Employment Agency in relation to permanent "
            "vacancies. Morgan Hunt is an equal opportunities employer.",
            "via Morgan Hunt",
        ),
        (
            4350,
            "Searchability Ltd",
            "London | National Security and Defence | Machine Learning\n\nAnonymised job "
            "description\n\nWe are looking for an experienced Senior Machine Learning Engineer.",
            "via Searchability",
        ),
        (
            2957,
            "SThree",
            "I am currently looking for a Senior AI Test Automation Engineer (m/f/d).\n\n"
            "SThree_Germany is acting as an Employment Business in relation to this vacancy.",
            "via SThree",
        ),
        (
            2831,
            "Oscar Technology",
            "Oscar Associates (UK) Limited is acting as an Employment Agency in relation to "
            "this vacancy.",
            "via Oscar Technology",
        ),
        (
            1007,
            "Red Commerce Schweiz GmbH",
            "Für unseren Kunden suchen wir derzeit einen AI Engineer / Agentic AI Entwickler.",
            "via Red Commerce Schweiz",
        ),
        (
            1111,
            "Right Search",
            "Unser Kunde\n\nEin mittelständisches Unternehmen im Immobilien‑ und PropTech‑Sektor "
            "mit rund 30 Mitarbeitenden, Hauptsitz in Berlin.",
            "via Right Search",
        ),
        (
            3337,
            "Amadeus Fire AG",
            "Für unseren Kunden mit Sitz in Frankfurt am Main suchen wir derzeit einen erfahrenen "
            "Technical AI Lead.\nAmadeus Fire ist Ihr spezialisierter Personaldienstleister.",
            "via Amadeus Fire",
        ),
        (
            3484,
            "Edison Smart®",
            "Edison Smart® is recruiting an ML Engineer for a well-funded AI and robotics startup "
            "in New York City.",
            "via Edison Smart",
        ),
        (
            1120,
            "wynwood tech LLC",
            "The position is for a big client in the automotive industry, 100% remote.\n\n"
            "Your wynwood tech Recruiting Team ;-)",
            "via wynwood tech",
        ),
        (
            2740,
            TEMPLETON,
            "You will be the primary AI specialist shaping a fast-growing peer-to-peer second-hand "
            "marketplace.\nMarina, Executive Solutions Consultant",
            "via Templeton & Partners",
        ),
        (
            2979,
            "Durlston Partners",
            "A Machine Learning Researcher role for a Prop Trading Firm. They trade every asset "
            "class and some crypto.",
            "via Durlston Partners",
        ),
        (
            427,
            "Clera",
            "Our client is a well-funded AI startup building production-grade ML infrastructure.\n"
            "This role is presented by a recruiting partner. Company name shared after an initial "
            "conversation.",
            "via Clera",
        ),
        # The posting names the employer.
        (
            4291,
            "AItoolnavio",
            "Clay is building a self-learning revenue engine powered by data, ML, and AI. We seek "
            "a Machine Learning Engineer, work that makes Clay smarter with every iteration.",
            "Clay",
        ),
        (
            4323,
            "TikTok Economic Impact",
            "TikTok USDS Joint Venture LLC is seeking a Senior Software Engineer for its Ads ML "
            "Infrastructure team in San Jose.",
            "TikTok USDS Joint Venture",
        ),
        (
            2116,
            "TikTok Economic Impact",
            "The Data Platform team at the TikTok USDS Joint Venture runs the large-scale data "
            "processing systems that support TikTok in the United States.",
            "TikTok USDS Joint Venture",
        ),
        (
            3961,
            "TEST BOARD",
            "Expedia Group is hiring a Machine Learning Engineer III for its Optimization team.",
            "Expedia Group",
        ),
        # Names no employer.
        (0, "TEST BOARD", "We are hiring a Machine Learning Engineer.", "Unnamed client"),
    ],
)
def test_the_2026_12_16_audit_recruiters_and_wrong_names(job, company, text, want):
    got = employer.employer_of(company, text, "https://www.jobleads.com/us/job/x")
    assert got == want
    assert employer.employer_of(got, text, "https://www.jobleads.com/us/job/x") == want


@pytest.mark.parametrize(
    "company, text",
    [
        # 2247: AItoolnavio hires for itself here.
        (
            "AItoolnavio",
            "AItoolnavio, mit Sitz in der Schweiz, sucht einen praktischen Senior AI Engineer.",
        ),
        # 430: Clera's own team, on the board that also lists its clients' roles.
        ("Clera", "Clera is a fast-growing AI start-up reimagining how top talent finds jobs."),
        ("Acme", "We're working with a modern tech stack. Join our team as an AI Engineer."),
        ("Acme", "We're partnering with a well-funded, high-growth AI startup on research."),
        ("Acme", "Gemeinsam mit unseren Kunden entwickeln wir KI. Dafür suchen wir dich."),
        ("Acme", "Für unseren Kunden aus der Industrie bauen wir Agenten."),
        ("Acme", "Unser Kunde steht im Mittelpunkt. Wir suchen einen AI Engineer."),
        ("Acme", "Our data is anonymised; the job description is below."),
        ("Acme", "Acme is not acting as an employment agency in relation to this vacancy."),
        ("Acme", "Acme Labs is building a model."),
        ("TikTok Economic Impact", "TikTok is the leading destination for short-form video."),
        ("SThree", "SThree is looking for an AI Engineer for its own platform team."),
    ],
)
def test_the_2026_12_16_wordings_leave_a_direct_employer_its_name(company, text):
    assert employer.employer_of(company, text) == company


# The data-quality audit of 2026-12-17 (HIR-997): each stored name, and the words of its own
# posting that show who is hiring.
APPLIED = (
    "Applied Intuition, Inc. is powering the future of physical AI. Founded in 2017 and now "
    "valued at $15 billion, the Silicon Valley company is creating the digital infrastructure."
)
PALO_ALTO = (
    "At Palo Alto Networks , we're united by a shared mission-to protect our digital way of life."
)
DEEPREC_LINK = "https://www.linkedin.com/jobs/view/ml-engineer-physics-ai-at-deeprec-ai-4500277446"
PHYSICS_AI = (
    "Now you want that model to drive real decisions, at a company where physics AI is the "
    "product rather than a side project. You'd join a well-funded, fast-growing startup in San "
    "Francisco that combines physics simulation and AI."
)


@pytest.mark.parametrize(
    "job, company, text, url, want",
    [
        *(
            (job, "Applied", APPLIED, "https://jobs.ashbyhq.com/applied/x", "Applied Intuition")
            for job in (4463, 1445, 1446, 1447, 1448, 1449, 1450, 1453, 1454)
            + (1457, 1458, 1460, 2074, 2075, 2076, 2077)
        ),
        (4410, "PaloAlto Networks", PALO_ALTO, None, "Palo Alto Networks"),
        (1669, "PaloAlto Networks", PALO_ALTO, None, "Palo Alto Networks"),
        (
            4404,
            "via Tradermath",
            "(Base salary is only one part of Group One Trading's total compensation, which "
            "includes an annual discretionary bonus.)",
            None,
            "Group One Trading",
        ),
        (
            4442,
            "Gleexa",
            "About Docu SketchDocu Sketch, with its European Headquarters in Potsdam, Germany, is "
            "a leading European software technology provider for the digital real estate economy.",
            None,
            "Docu Sketch",
        ),
        (
            4407,
            "DecisionPoint | Cortek",
            "DecisionPoint seeks an AI/ML & MLOps Engineer to lead the architecture.",
            None,
            "DecisionPoint",
        ),
        (
            4434,
            "ZBW - Leibniz- Informationszentrum Wirtschaft",
            "The ZBW – Leibniz Information Centre for Economics is the world’s largest.",
            None,
            "ZBW - Leibniz-Informationszentrum Wirtschaft",
        ),
        (4377, "AI", PHYSICS_AI, DEEPREC_LINK, "via DeepRec.ai"),
        (
            4374,
            "HartleyCo",
            "I'm working directly with the founding team of a YC-backed AI startup that's "
            "surpassed $100M in annualised revenue run rate.",
            None,
            "via HartleyCo",
        ),
        (
            4413,
            "Enigma",
            "Enigma is hiring a Machine Learning Engineer to productize models.\nCompany Overview"
            "\n• Here at Enigma, we specialize in Generative AI recruitment, specifically focused "
            "on Machine Learning and Software Engineering disciplines.",
            None,
            "via Enigma",
        ),
        (
            4392,
            "KYYBA",
            "Kyyba has a global presence delivering high-quality resources and top-notch "
            "recruiting services.\nKyyba is an Equal Opportunity Employer.",
            None,
            "via Kyyba",
        ),
        (
            4435,
            "YER",
            "ÜBER UNS Für unseren Kunden besetzen wir ab sofort folgende\nPosition: AI ENGINEER "
            "(M/W/D) ELEKTRONIKENTWICKLUNG",
            None,
            "via YER",
        ),
        (
            4453,
            "Huxley",
            "Huxley is seeking an experienced Machine Learning Engineer in Amsterdam.",
            None,
            "via Huxley",
        ),
        (
            4393,
            "NES Fircroft",
            "NES Fircroft is seeking an experienced Senior Machine Learning Engineer.",
            None,
            "via NES Fircroft",
        ),
    ],
)
def test_the_2026_12_17_audit_recruiters_and_wrong_names(job, company, text, url, want):
    got = employer.employer_of(company, text, url)
    assert got == want
    assert employer.employer_of(got, text, url) == want


@pytest.mark.parametrize(
    "company, text, url",
    [
        # A short name is not enough: the posting or its link must show who it is.
        ("Applied", "Applied is hiring an ML Engineer.", None),
        ("Applied Compute", "Unlike Applied Intuition, we build for enterprises.", None),
        ("Enigma", "Enigma is a data company. We are hiring an ML Engineer.", None),
        ("Enigma", "At Enigma, we specialize in recruitment software for hospitals.", None),
        ("YER", "YER sucht einen AI Engineer.", None),
        ("AI", PHYSICS_AI, None),
        ("AI", PHYSICS_AI, "https://www.linkedin.com/jobs/view/ml-engineer-at-acme-ai-4500277446"),
        ("AI", PHYSICS_AI, "https://example.com/jobs/ml-engineer-at-deeprec-ai-4500277446"),
        # 4442's board name keeps a posting that writes it.
        ("Gleexa", "Gleexa is looking for an AI Engineer.", None),
        # A consultancy's customer, not a position filled for one.
        ("Acme", "Für unseren Kunden bauen wir Agenten. Gemeinsam besetzen wir Themen.", None),
    ],
)
def test_the_2026_12_17_rules_leave_an_employer_its_name(company, text, url):
    assert employer.employer_of(company, text, url) == company


def test_a_name_that_repeats_with_a_space_is_not_cut():
    assert employer.employer_in_text("About Bora Bora, our team.") == "Bora Bora"


# HIR-963: a reposted job's text described the employer ("Our AI Team", "The Startup") or the
# recruiter called itself by its short name ("Edison is hiring"); neither is the employer.
@pytest.mark.parametrize(
    "company, text, want",
    [
        ("Jobgether", "Our AI Team is building a platform for hiring.", "via Jobgether"),
        ("Jobgether", "The Startup is building a robot for warehouses.", "via Jobgether"),
        ("Jobgether", "A Stealth Startup is hiring a Founding Engineer.", "via Jobgether"),
        ("Jobgether", "Our AI Team is hiring an ML Engineer.", "via Jobgether"),
        ("Jobgether", "A Leading Company is seeking an ML Engineer.", "via Jobgether"),
        ("Edison Smart", "Edison is hiring a Founding AI Engineer.", "via Edison Smart"),
        ("Edison Smart®", "Edison is hiring a Founding AI Engineer.", "via Edison Smart"),
        ("Durlston Partners", "At Durlston, we work with the best funds.", "via Durlston Partners"),
        (
            "via Durlston Partners",
            "At Durlston, we work with the best funds.",
            "via Durlston Partners",
        ),
    ],
)
def test_a_description_or_the_recruiters_short_name_is_not_the_employer(company, text, want):
    got = employer.employer_of(company, text)
    assert got == want
    assert employer.employer_of(got, text) == want


@pytest.mark.parametrize(
    "company, text, want",
    [
        # Real employers found by the same wordings still show.
        ("Jobgether", "Clay is building a self-learning revenue engine.", "Clay"),
        (
            "Jobgether",
            "The Walt Disney Company is seeking an ML Engineer.",
            "The Walt Disney Company",
        ),
        (
            "Jobgether",
            "Our client Acme Robotics is hiring. Acme Robotics is building a robot.",
            "Acme Robotics",
        ),
        ("Edison Smart", "Smart Eye is hiring an ML Engineer.", "Smart Eye"),
        ("Durlston Partners", "At Jane Street, we trade every asset class.", "Jane Street"),
    ],
)
def test_a_real_employer_beside_those_wordings_keeps_its_name(company, text, want):
    assert employer.employer_of(company, text) == want


def test_the_search_query_skips_a_description_too():
    assert employer.employer_in_text("Our AI Team is building a platform.") is None


# HIR-893: two wordings that also caught a direct employer. Each is an employer's own posting.
@pytest.mark.parametrize(
    "text",
    [
        # "working with a …" then the employer's own hire: no company after "with".
        "We're working with a modern tech stack and are looking for a Senior Backend Engineer.",
        "We are working with a small, senior team and looking for an AI Engineer to join us.",
        "We're working with several Fortune 500 customers and are looking for a Machine "
        "Learning Engineer.",
        # A company after "with", but the hire is still "we"'s.
        "We're working with several Fortune 500 companies and are looking for a Machine "
        "Learning Engineer.",
        "We're working with a fast-growing startup and we're hiring a Data Engineer.",
        "We are working with a leading bank looking for a Senior AI Engineer to join our team.",
        # The Employment Agency sentence said of any agency, of none, or of another firm.
        "We take hiring seriously. Note: any agency that acts as an employment agency in "
        "relation to our roles must hold a signed agreement.",
        "No third party is acting as an employment agency in relation to this vacancy",
        "Reed acts as an employment agency in relation to permanent roles. Acme is an equal "
        "opportunity employer.",
    ],
)
def test_a_direct_employers_own_wording_keeps_its_name(text):
    assert employer.employer_of("Acme", text) == "Acme"


@pytest.mark.parametrize(
    "company, text, want",
    [
        # The recruiter's hire beside a company it works with, still marked (2589, 2001, 1694
        # are in the HIR-811 table above).
        (
            "Fuel Talent",
            "Fuel Talent is working with a well-funded AI startup and is looking to hire a "
            "Senior Software Engineer.",
            "via Fuel Talent",
        ),
        (
            "Hunter Bond",
            "I'm working with a client in London looking to hire a Senior ML Engineer.",
            "via Hunter Bond",
        ),
        # The Employment Agency sentence by a name that starts like the stored one, with a
        # stop inside the name ("Ltd.").
        (
            "Oscar Technology",
            "Great team. Oscar Associates Ltd. is acting as an Employment Agency in relation to "
            "this vacancy.",
            "via Oscar Technology",
        ),
        (
            "Oscar Technology",
            "Please note: Oscar Associates is acting as an Employment Agency in relation to this "
            "vacancy.",
            "via Oscar Technology",
        ),
    ],
)
def test_a_recruiters_wording_is_still_marked_after_hir_893(company, text, want):
    assert employer.employer_of(company, text) == want


def test_a_stored_via_mark_stays_when_the_text_no_longer_matches_a_cue():
    # The jobs already marked "via" by the HIR-811 repair keep their mark: nothing in the
    # text names another employer.
    text = "We're working with a modern tech stack and are looking for a Senior Backend Engineer."
    assert employer.employer_of("via Fuel Talent", text) == "via Fuel Talent"


# HIR-654: two reposts whose posting names the employer in wording the reader did not know.
# 2185's stored text without the board's "Plaid# <title>" heading, so only "Plaid powers the"
# names it; 2104's stored text, "Google's YouTube team seeks".
_2185_NO_HEADING = (
    "Position: P Open role · via a16z Speedrun 3d ago Staff Machine Learning Engineer (Research "
    "Scientist) - DFAI $249k–368k Remote-friendly Remote United StatesAT A GLANCE Staff ML "
    "Engineer. Plaid powers the tools millions of people rely on."
)
_2104 = "Google's YouTube team seeks a Software Engineer focused on Machine Learning."


@pytest.mark.parametrize(
    "company,text,url,want",
    [
        (
            "JoinStartup",
            _2185_NO_HEADING,
            "https://www.learn4good.com/jobs/seattle/washington/software_development/5667036549/e/",
            "Plaid",
        ),
        ("via JoinStartup", _2185, None, "Plaid"),
        (
            "MaziCTools",
            _2104,
            "https://www.jobleads.com/us/job/part-time-job-software-engineer-youtube",
            "Google",
        ),
        ("via MaziCTools", _2104, None, "Google"),
    ],
)
def test_powers_and_a_teams_hire_name_the_employer(company, text, url, want):
    assert employer.employer_of(company, text, url) == want


@pytest.mark.parametrize(
    "text",
    [
        # A skill or a place in the same wording is never the employer.
        "Python powers the backend. Kubernetes powers the cluster.",
        "London's AI team is hiring an engineer.",
        "Berlin's ML Platform team seeks an engineer.",
        "PyTorch's core team is looking for contributors.",
        # Words that describe, not name.
        "Our team's data team is hiring.",
        # "powers" not followed by "the": a verb about something else.
        "Plaid powers through every challenge.",
    ],
)
def test_powers_and_a_teams_hire_never_pick_a_skill_or_place(text):
    assert employer.employer_of("JoinStartup", text, None) == "via JoinStartup"


# HIR-845: a job site that lists other companies' jobs (Built In, Glassdoor, ZipRecruiter,
# Indeed) is never the employer because the link is on its site and the posting names it
# ("one of Built In's Best Places to Work", "rated 4.5 on Glassdoor").
_BUILTIN = (
    "Northwind Robotics is hiring a Machine Learning Engineer. Northwind Robotics was named "
    "one of Built In's Best Places to Work."
)
_GLASSDOOR = (
    "Acme Analytics is looking for a Data Scientist. Acme Analytics is rated 4.5 on Glassdoor."
)


@pytest.mark.parametrize(
    "company, text, url, want",
    [
        ("Jobot", _BUILTIN, "https://builtin.com/job/ml-engineer/123", "Northwind Robotics"),
        (
            "Talent.com",
            _GLASSDOOR,
            "https://www.glassdoor.com/job-listing/ds-456",
            "Acme Analytics",
        ),
        (
            "Confidential",
            _BUILTIN,
            "https://www.builtin.com/job/ml-engineer/123",
            "Northwind Robotics",
        ),
        (
            "Jobot",
            "Contoso Labs is hiring. Find more jobs like this on ZipRecruiter.",
            "https://www.ziprecruiter.com/c/x/Job/ml/-in-Remote?jid=1",
            "Contoso Labs",
        ),
        (
            "Jobot",
            "Contoso Labs is hiring. Apply on Indeed today.",
            "https://de.indeed.com/viewjob?jk=1",
            "Contoso Labs",
        ),
        # Built In's city sites (sent back on PR 854).
        (
            "Jobot",
            _BUILTIN.replace("Built In's", "Built In Boston's"),
            "https://www.builtinboston.com/job/ml-engineer/123",
            "Northwind Robotics",
        ),
        (
            "Confidential",
            _BUILTIN.replace("Built In's", "Built In Seattle's"),
            "https://www.builtinseattle.com/job/ml-engineer/123",
            "Northwind Robotics",
        ),
        (
            "Talent.com",
            _BUILTIN.replace("Built In's", "Built In Chicago's"),
            "https://www.builtinchicago.org/job/ml-engineer/123",
            "Northwind Robotics",
        ),
        # A company whose name only starts like "Built In" is an employer (sent back on
        # PR 854, second round), on any link, its own site included.
        (
            "Jobot",
            "Built Intelligence is hiring a Data Engineer. Built Intelligence builds software.",
            "https://www.jobot.com/job/1",
            "Built Intelligence",
        ),
        (
            "Confidential",
            "Built Interiors is looking for a Data Analyst.",
            "https://example.org/j/1",
            "Built Interiors",
        ),
        (
            "Jobot",
            "Built Intelligence is hiring a Data Engineer.",
            "https://www.builtintelligence.com/careers/1",
            "Built Intelligence",
        ),
        # Nor is a name that only ends like a job site's.
        (
            "Jobot",
            "Cookie Monster is hiring a Data Scientist.",
            "https://example.org/j/2",
            "Cookie Monster",
        ),
        (
            "Jobot",
            "Bluestepstone is hiring a Data Scientist.",
            "https://example.org/j/3",
            "Bluestepstone",
        ),
        # Two job sites joined in one mention name nobody.
        (
            "Jobot",
            "Contoso Labs is hiring. About Glassdoor and Indeed: both list this job.",
            "https://www.glassdoor.com/job-listing/1",
            "Contoso Labs",
        ),
        # The same text on any other link already gave the employer.
        ("Jobot", _BUILTIN, "https://example.org/job/1", "Northwind Robotics"),
        ("Talent.com", _GLASSDOOR, "https://example.org/job/2", "Acme Analytics"),
    ],
)
def test_a_job_site_named_in_the_posting_is_not_the_employer(company, text, url, want):
    assert employer.employer_of(company, text, url) == want


def test_a_name_that_starts_like_built_in_still_opens_a_full_text_summary():
    """Sent back on PR 854: "builtin…" as a prefix dropped this name."""
    text = "Join us! Built Intelligence is hiring a Data Engineer."
    assert full_text.opening_employer(text) == "Built Intelligence"


def test_a_glassdoor_link_naming_glassdoor_keeps_the_job_under_its_employer():
    """Before HIR-845 this was stored as "Glassdoor", which the agency screen then dropped."""
    conn = db.connect(":memory:")
    db.migrate(conn)
    text = _GLASSDOOR + " " + " ".join(f"word{i}" for i in range(120))
    p = replace(
        _posting("Talent.com", text, "https://www.glassdoor.com/job-listing/ds-456"),
        source="jsearch",
        source_job_id="gd-456",
    )
    stored = ingest.ingest_one(conn, p)
    assert stored.job_id is not None
    assert (
        conn.execute("SELECT company FROM job WHERE id=?", (stored.job_id,)).fetchone()[0]
        == "Acme Analytics"
    )


# HIR-1081: a person named before "total compensation", "Our/Your … Company" (the trim dropped
# the "Our" the rule needs), and the hyphenated "Start-up" each became the employer.
@pytest.mark.parametrize(
    "text",
    [
        "Base salary is one part of the Employee's total compensation package.",
        "Base salary is one part of An Employee's total compensation package.",
        "Base salary is one part of Each Team Member's total compensation package.",
        "Base salary is one part of The Successful Candidate's total compensation package.",
        "Our Growing Company is hiring an ML Engineer.",
        "Your Next Company is hiring an ML Engineer.",
        "A Stealth Start-up is hiring a Founding Engineer.",
        "The Start-Up is building a robot for warehouses.",
    ],
)
def test_a_person_or_a_description_is_not_the_employer(text):
    assert employer.employer_of("Jobgether", text) == "via Jobgether"


def test_a_real_name_beats_the_employee_named_once_each():
    text = (
        "Acme Robotics is seeking an AI engineer. Base salary is one part of the Employee's "
        "total compensation package."
    )
    assert employer.employer_of("Jobgether", text) == "Acme Robotics"


@pytest.mark.parametrize(
    "text",
    [
        "Pickle Robot Company is hiring an ML Engineer.",
        "The Walt Disney Company is seeking an ML Engineer.",
    ],
)
def test_a_company_named_company_keeps_its_name(text):
    assert employer.employer_of("Jobgether", text) == text.split(" is ")[0]


# HIR-1081: a company that sells to recruiters ("software for recruiting") is not one.
@pytest.mark.parametrize(
    "text",
    [
        "At Acme, we specialize in software for recruiting.",
        "At Acme, we specialize in AI agents for recruiting and staffing.",
        "At Acme, we specialize in AI for recruiting.",
    ],
)
def test_a_maker_of_recruiting_software_keeps_its_name(text):
    assert employer.employer_of("Acme", text) == "Acme"


def test_a_recruiter_that_specializes_in_recruiting_is_still_via():
    text = "At Enigma, we specialize in Generative AI recruitment."
    assert employer.employer_of("Enigma", text) == "via Enigma"


# HIR-1172: half a name with initials, a product that "powers the", a job site named in the
# text (with "'s" or ".com" on it, or Talent.com's "Talent"), a person before "total
# compensation", and an opener before "Our … Company" each became the employer.
_ACME = "Acme Analytics is hiring a Data Scientist in Berlin. "
_TALENT_TEAM = "Acme Analytics is hiring a Data Scientist. Contact our Talent Acquisition team."


@pytest.mark.parametrize(
    "company, text, url, want",
    [
        (
            "JoinStartup",
            "J.P. Morgan is a leading bank. J.P. Morgan's AI team is hiring.",
            None,
            "J.P. Morgan",
        ),
        ("JoinStartup", "C.H. Robinson powers the supply chain.", None, "C.H. Robinson"),
        ("JoinStartup", "Our AI Platform powers the next generation of care.", None, None),
        ("JoinStartup", "Claude powers the assistant.", None, None),
        (
            "JoinStartup",
            "Contoso Labs is hiring a Data Scientist. Our Platform powers the next generation "
            "of care.",
            None,
            "Contoso Labs",
        ),
        (
            "JoinStartup",
            "Contoso Labs is hiring a Data Scientist. Acme Platform powers the next generation "
            "of care.",
            None,
            "Contoso Labs",
        ),
        (
            "Jobot",
            _ACME + "Apply on Learn4Good.",
            "https://www.learn4good.com/jobs/x/1",
            "Acme Analytics",
        ),
        (
            "Jobot",
            _ACME + "Apply on Jobrapido.",
            "https://de.jobrapido.com/jobpreview/1",
            "Acme Analytics",
        ),
        ("Jobot", _ACME + "Apply on Trabajo.", "https://de.trabajo.org/job-1", "Acme Analytics"),
        (
            "Jobot",
            _ACME + "Apply on Trabajo.org.",
            "https://de.trabajo.org/job-1",
            "Acme Analytics",
        ),
        ("Jobot", _ACME + "Apply on Adzuna.", "https://www.adzuna.de/details/1", "Acme Analytics"),
        (
            "Jobot",
            _ACME + "Apply on CareerBuilder.",
            "https://www.careerbuilder.com/job/1",
            "Acme Analytics",
        ),
        ("Jobot", _ACME + "Apply on Lensa.", "https://lensa.com/job/1", "Acme Analytics"),
        ("Talent.com", _TALENT_TEAM, "https://www.talent.com/view?id=1", "Acme Analytics"),
        ("Jobot", _TALENT_TEAM, "https://de.talent.com/view?id=1", "Acme Analytics"),
        ("Confidential", _TALENT_TEAM, "https://de.talent.com/view?id=1", "Acme Analytics"),
        (
            "Jobot",
            _ACME + "Join Glassdoor's top-rated employers.",
            "https://www.glassdoor.com/job/1",
            "Acme Analytics",
        ),
        (
            "Jobot",
            "Acme Analytics is hiring. About Indeed.com: Indeed.com is the #1 job site.",
            "https://www.indeed.com/viewjob?jk=1",
            "Acme Analytics",
        ),
        *(
            (
                "Jobgether",
                f"Acme Robotics is seeking an engineer. Part of the {who}'s total compensation.",
                None,
                "Acme Robotics",
            )
            for who in ("Applicant", "Associate", "Colleague", "Hire", "Individual")
        ),
        ("JoinStartup", "Why Our AI Platform Powers the Future of Care.", None, None),
        ("JoinStartup", "Today Our AI Platform powers the clinics we serve.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. Why Our AI Platform Powers the Future of Care.",
            None,
            "Contoso Health",
        ),
        (
            "JoinStartup",
            "Contoso Health is hiring. Today Our AI Platform powers the clinics we serve.",
            None,
            "Contoso Health",
        ),
        ("Confidential", "Why Our AI Platform Powers the Future of Care.", None, "UNNAMED"),
        # Any heading word before "Our", or a product name too long for the name pattern
        # (second review of the pull request, HIR-1172).
        ("JoinStartup", "See How Our Platform Powers the Clinics. Apply today.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. See How Our Platform Powers the Clinics. Apply today.",
            None,
            "Contoso Health",
        ),
        (
            "JoinStartup",
            "Learn How Our AI Platform Powers the Future of Care. Apply now.",
            None,
            None,
        ),
        (
            "JoinStartup",
            "Contoso Health is hiring. Learn How Our AI Platform Powers the Future of Care. Apply now.",
            None,
            "Contoso Health",
        ),
        ("JoinStartup", "Discover How Our AI Platform Powers the Future of Care.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. Discover How Our AI Platform Powers the Future of Care.",
            None,
            "Contoso Health",
        ),
        ("JoinStartup", "Find Out How Our AI Platform Powers the Future of Care.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. Find Out How Our AI Platform Powers the Future of Care.",
            None,
            "Contoso Health",
        ),
        ("JoinStartup", "Watch How Your Data Powers the Future.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. Watch How Your Data Powers the Future.",
            None,
            "Contoso Health",
        ),
        (
            "JoinStartup",
            "Our Award Winning Clinical AI Platform powers the next generation of care.",
            None,
            None,
        ),
        (
            "JoinStartup",
            "Contoso Health is hiring. Our Award Winning Clinical AI Platform powers the next generation of care.",
            None,
            "Contoso Health",
        ),
        ("JoinStartup", "Meet our AI Platform. Our AI Platform powers the clinics.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. Meet our AI Platform, which powers the clinics. Our Platform powers the clinics.",
            None,
            "Contoso Health",
        ),
        ("JoinStartup", "We think our AI Platform powers the clinics best.", None, None),
        (
            "JoinStartup",
            "Contoso Health is hiring. We think our AI Platform powers the clinics best.",
            None,
            "Contoso Health",
        ),
        ("Confidential", "See How Our Platform Powers the Clinics.", None, "UNNAMED"),
        ("Jobgether", "Part of the Applicant's total compensation.", None, None),
        ("Jobgether", "Why Our Growing Company is hiring", None, None),
        ("Jobgether", "Today Our Growing Company is hiring", None, None),
    ],
)
def test_a_product_a_job_site_or_half_a_name_is_not_the_employer(company, text, url, want):
    expected = employer.UNNAMED if want == "UNNAMED" else want or "via " + company
    assert employer.employer_of(company, text, url) == expected


@pytest.mark.parametrize(
    "text, want",
    [
        # A name that only "powers the" gives is still the employer (2185 above, HIR-654).
        ("Plaid powers the tools millions of people rely on.", "Plaid"),
        # A sentence's last word is no initial: "Engineer." stays out of the name.
        ("Staff ML Engineer. Plaid powers the tools we use.", "Plaid"),
        # A comma ends the heading words in front: "Our Core" is not Plaid's lead (HIR-1172).
        ("At Our Core, Plaid powers the tools.", "Plaid"),
        ("Join our team. Plaid powers the tools we use.", "Plaid"),
        # "Associates" ends real firms' names.
        ("Smith & Associates is hiring a Data Scientist.", "Smith & Associates"),
    ],
)
def test_names_near_the_new_rules_are_kept(text, want):
    assert employer.employer_of("JoinStartup", text) == want


def test_the_opening_with_an_opener_before_our_company_names_nobody():
    assert full_text.opening_employer("Why Our Growing Company is hiring an engineer.") is None


# HIR-1224, the data-quality audit of 2026-12-19: each stored job's name, the words of its
# posting that decide, and the name it must get.
_LATER = "Client:\n\nTo Be Discussed Later\n\nEmployment Type:\n\nW-2, 1099, C2C"
_AUDIT_2026_12_19 = [
    # The posting names another company than the board does.
    (
        4576,
        "GamblingCareers.com",
        "Aristocrat is seeking an AI/ML Engineer for its Gaming Analytics team.",
        "Aristocrat",
    ),
    (
        4592,
        "CDFAM - Computational Design Symposium",
        "Divergent is seeking an AI Solutions Engineer to design AI solutions.",
        "Divergent",
    ),
    (
        1206,
        "eCommerce AI Club",
        "machine learning-modellen die ongepaste content op Vinted Marketplace opsporen.",
        "Vinted",
    ),
    (1737, "United", "United Airlines is seeking a transformative leader.", "United Airlines"),
    # A recruiter that hides its client.
    (
        4556,
        "Social Capital Resources",
        "\nTop-Tier Investment Management Firm in Midtown, Manhattan is seeking an Associate, "
        "AI Engineer for their growing team!",
        "via Social Capital Resources",
    ),
    (
        4557,
        "Selby Jennings",
        "A leading global investment firm is seeking an experienced AI Engineer.",
        "via Selby Jennings",
    ),
    (
        4579,
        "E-Solutions, Inc.",
        "a team within Corporate & Commercial Investment Banking (CCIB).",
        "via E-Solutions",
    ),
    (4582, "Business Needs Inc", "Comments for Suppliers:\n\nAzure", "via Business Needs"),
    (
        4591,
        "Tech Junction Ltd",
        "experience to join our client’s technology engineering team on a 6-month contract.",
        "via Tech Junction",
    ),
    (
        4594,
        "MACHINE LEARNING TECHNOLOGIES LLC",
        "Job Type: W-2, 1099, C2C\n\nClient: To Be Discussed Later",
        "via MACHINE LEARNING TECHNOLOGIES",
    ),
    (
        4618,
        "Tintschl Technik GmbH Hannover",
        "Für unseren Kunden suchen wir zum nächstmöglichen Zeitpunkt drei engagierte Senior "
        "Software Engineers (m/w/d).\n- Sehr gute Übernahmechancen bei unserem Kunden",
        "via Tintschl Technik GmbH Hannover",
    ),
    (
        4644,
        "Oakwell Hampton Group",
        "Senior Machine Learning Engineer sought by a climate tech company to design models.",
        "via Oakwell Hampton Group",
    ),
    *(
        (job, "Robotics Technologies", _LATER, "via Robotics Technologies")
        for job in (1572, 1640, 2085, 3158)
    ),
    (2898, "Ethereum Technologies", _LATER, "via Ethereum Technologies"),
    # One employer under two names.
    *(
        (job, company, "We are hiring an AI Engineer.", want)
        for job, company, want in (
            (2573, "Visa Technology and Operations LLC", "Visa"),
            (1777, "Visa Technology and Operations LLC", "Visa"),
            (1937, "Visa U.S.A. Inc.", "Visa"),
            (2230, "PricewaterhouseCoopers GmbH WPG", "PwC"),
            (3148, "Akamai Technologies, Inc.", "Akamai"),
            (2759, "Chime Financial, Inc", "Chime"),
            (4219, "Crowe LLP", "Crowe"),
            (4383, "General Motors (GM)", "General Motors"),
            (4129, "General Motors (GM)", "General Motors"),
            (2891, "General Motors Company", "General Motors"),
            (1667, "Hyatt Hotels Corporation", "Hyatt"),
            (3545, "IMC Trading", "IMC"),
            (3119, "IMC Trading", "IMC"),
            (2994, "IMC Trading", "IMC"),
            (3701, "KPMG AG Wirtschaftsprüfungsgesellschaft", "KPMG"),
            (1867, "Lululemon Athletica Inc.", "Lululemon"),
            (1530, "Lululemon Athletica Inc.", "Lululemon"),
            (1953, "Pinterest Engineering", "Pinterest"),
            (4104, "SIGNAL IDUNA Gruppe", "SIGNAL IDUNA"),
            (1114, "SIGNAL IDUNA Krankenversicherung a. G.", "SIGNAL IDUNA"),
            (830, "SIGNAL IDUNA Krankenversicherung a. G.", "SIGNAL IDUNA"),
            (110, "Smartly.io Solutions GmbH", "Smartly.io"),
            (3020, "TSMC - Taiwan Semiconductor Manufacturing Company Limited", "TSMC"),
            (3827, "Amazon Web Services (AWS)", "Amazon Web Services"),
            (2805, "Amazon Web Services (AWS)", "Amazon Web Services"),
            (2703, "Slalom Consulting", "Slalom"),
            (1853, "Anduril Industries", "Anduril"),
            (3197, "Woven By Toyota", "Woven by Toyota"),
            (3198, "Woven By Toyota", "Woven by Toyota"),
        )
    ),
]


@pytest.mark.parametrize("job, company, text, want", _AUDIT_2026_12_19)
def test_the_2026_12_19_audit_wrong_names(job, company, text, want):
    got = employer.employer_of(company, text, "https://www.jobleads.com/us/job/x")
    assert got == want
    assert employer.employer_of(got, text, "https://www.jobleads.com/us/job/x") == want


@pytest.mark.parametrize(
    "company, text",
    [
        # The stored jobs the ticket says keep their names: 4625, 2940, 4194, 4050, 2109, 4506,
        # 4073, 4036, 2127, 3522, 4555, 4638.
        (
            "MAI Marketing Automation Intelligence GmbH",
            "Dein Platz in der MAI Group\nMAI ist eine starke Gruppe mit acht Agenturen.",
        ),
        (
            "Metyis AG",
            "Adaptfy is growing! We are looking for an AI Solution Engineer.\n\nAdaptfy is a "
            "joint venture formed by SHV and Metyis.",
        ),
        ("Fortive Corporation", "Accruent is seeking an Associate Software Engineer."),
        ("BioLegend, Inc.", "Revvity is seeking a Principal Full Stack Development Engineer."),
        ("PwC Fintech Engineering (US)", "At PwC, we help our clients modernize."),
        ("Epic", "Epic is hiring software developers for a small team building AI models."),
        ("Epic", "We recruit nationally and provide financial relocation assistance."),
        ("UnitedHealth Group", "UnitedHealth Group’s Optum AI team seeks an AI/ML scientist."),
        ("United Media", "Why United Media\n\nUnited Media focuses on building brands."),
        ("Capital Group", "Capital Group is seeking a Software Development Manager."),
        (
            "VBeyond Corporation",
            "We are looking for an experienced LaunchDarkly AI Agent Architect.",
        ),
        ("interAct Consulting Limited", "Day rate: £425 (Inside IR35) Duration: 3 months"),
        # "United" whose posting never says United Airlines (1874, 4316).
        ("United", "United is seeking a Forward Deployed Engineer to embed with business teams."),
        # Near the recruiters' wordings, at a company that hires for itself.
        ("Acme", "Client: Contoso. Scope to be discussed later with the client."),
        ("Acme", "You have the skills sought by a modern AI company."),
        ("Acme", "A leading investment firm is seeking an AI Engineer."),
        ("Acme", "Top-tier consulting firm Acme is seeking an AI Engineer."),
        ("Acme", "About us\n\nTop-tier firm in Berlin is seeking to help engineers grow."),
        ("Acme", "Für unseren Kunden suchen wir die beste Lösung. Komm in unser Team."),
        ("Acme", "Werkstudent mit Übernahmechancen. Du arbeitest bei unserem Kunden."),
    ],
)
def test_the_2026_12_19_rules_leave_other_names_alone(company, text):
    assert employer.employer_of(company, text) == company


def test_the_ecommerce_club_is_vinted_only_where_the_posting_names_vinted():
    assert (
        employer.employer_of("eCommerce AI Club", "Bij ons werk je aan AI.") == "eCommerce AI Club"
    )


@pytest.mark.parametrize("value", ["To Be Discussed Later", "To be discussed later", "TBD"])
@pytest.mark.parametrize("gap", [" ", "\n\n"])
@pytest.mark.parametrize(
    "company, want",
    [
        ("E-Solutions, Inc.", "via E-Solutions"),
        ("Jobot", "via Jobot"),
        ("Confidential", employer.UNNAMED),
    ],
)
def test_a_client_to_be_discussed_later_is_never_the_employer(company, want, gap, value):
    """The bug hunt on HIR-1224: a listed recruiter's posting was stored as a company called
    "To Be Discussed Later"."""
    text = f"Client:{gap}{value}\n\nWe need an AI Engineer who builds Python services."
    assert employer.employer_in_text(text) is None
    assert employer.employer_of(company, text) == want


@pytest.mark.parametrize("company", ["Jobot", "Confidential", "E-Solutions, Inc.", "Tech Junction"])
@pytest.mark.parametrize(
    "named",
    [
        "Adaptive Solutions",
        "Creative Solutions",
        "Enterprise Solutions",
        "Acme Solutions",
        "Insight Solutions",
        "Biotech Junction",
        "Fintech Junction",
        "Modern Business Needs",
    ],
)
def test_an_employer_whose_name_ends_like_a_listed_recruiter_is_still_read(company, named):
    """The second bug hunt on HIR-1224: "Adaptive Solutions" was taken for "E-Solutions"."""
    text = f"{named} is seeking an AI Engineer to build LLM products in Python."
    assert employer.employer_of(company, text) == named


@pytest.mark.parametrize(
    "named",
    ["E-Solutions", "Business Needs", "Tech Junction", "Selby Jennings", "PrivacySelby Jennings"],
)
def test_a_listed_recruiters_own_name_is_never_the_employer(named):
    text = f"{named} is seeking an AI Engineer to build LLM products in Python."
    assert employer.employer_of("Jobot", text) == "via Jobot"


def test_each_name_a_title_may_lose_is_a_name_of_that_employer():
    for stored, names in employer._TITLE_NAMES.items():
        for name in names:
            text = "United Airlines is seeking an engineer." if name == "United" else "We hire."
            got = employer.employer_of(name, text)
            assert employer.dedup.company_key(got) == stored, name


@pytest.mark.parametrize(
    "text",
    [
        "Top-tier AI startup in Berlin is seeking an AI Engineer to join our team.",
        "Top-tier quantitative trading firm in Chicago, Acme Trading, is seeking an AI Engineer "
        "to join our team.",
        "Top-Tier consulting company is seeking a Data Scientist to join us.",
    ],
)
def test_top_tier_opening_at_a_direct_employer_keeps_its_name(text):
    """The third bug hunt on HIR-1224: a direct employer opening with 'Top-tier ... is seeking'
    must not be marked 'via'."""
    assert employer.employer_of("Acme", text) == "Acme"


def test_gamblingcareers_own_link_and_name_in_text_still_reads_the_employer():
    """The third bug hunt on HIR-1224: GamblingCareers.com's own site name in the link or text
    must never be taken as the employer."""
    text = (
        "Aristocrat is seeking an AI/ML Engineer for its Gaming Analytics team. "
        "Apply through GamblingCareers.com."
    )
    assert (
        employer.employer_of("GamblingCareers.com", text, "https://www.gamblingcareers.com/job/1")
        == "Aristocrat"
    )


@pytest.mark.parametrize(
    "link",
    [
        "https://www.gamblingcareers.com/job/1",
        "https://www.jobleads.com/us/job/x",
        None,
    ],
)
def test_about_gamblingcareers_with_no_employer_gives_via_gamblingcareers(link):
    """The third bug hunt on HIR-1224: 'About GamblingCareers' with no named employer must fall
    back to 'via GamblingCareers.com', never 'GamblingCareers'."""
    text = "About GamblingCareers\n\nGamblingCareers connects gaming talent with top employers."
    assert employer.employer_of("GamblingCareers.com", text, link) == "via GamblingCareers.com"


@pytest.mark.parametrize(
    "job, company, text, want",
    [
        # Robotics Technologies short summaries (3186, 3019, 3004, 2199, 1961, 1720).
        (
            3186,
            "Robotics Technologies",
            "Robotics Technologies LLC seeks an experienced Generative AI Developer to design "
            "and implement AI-powered applications leveraging LLMs.",
            "via Robotics Technologies",
        ),
        (
            3019,
            "Robotics Technologies",
            "Robotics Technologies LLC in Los Angeles, CA is seeking a skilled AI engineer to "
            "develop GenAI applications using Amazon Bedrock and LLMs.",
            "via Robotics Technologies",
        ),
        (
            1720,
            "Robotics Technologies LLC",
            "Robotics Technologies LLC in Boston, MA is seeking an experienced AI Platform "
            "Engineer to build and operate a production agentic AI platform.",
            "via Robotics Technologies",
        ),
        # Ethereum Technologies short summaries (4300, 3731, 1968).
        (
            4300,
            "Ethereum Technologies",
            "Ethereum Technologies is seeking an experienced AI/ML Engineer to design, develop, "
            "and deploy intelligent applications solving complex business problems.",
            "via Ethereum Technologies",
        ),
        (
            3731,
            "Ethereum Technologies",
            "Ethereum Technologies is seeking a Senior Machine Learning Engineer in San "
            "Francisco, California. This 12-month position has an advertised bill rate of $88.",
            "via Ethereum Technologies",
        ),
        (
            1968,
            "Ethereum Technologies LLC",
            "Ethereum Technologies in San Jose, CA seeks a Senior Generative AI Engineer to "
            "build enterprise LLM applications with RAG capabilities.",
            "via Ethereum Technologies",
        ),
        # Aristocrat Gaming beside Aristocrat (3505).
        (
            3505,
            "Aristocrat Gaming",
            "Aristocrat is seeking an AI/ML Engineer for its Gaming Analytics team to build "
            "intelligence into a casino analytics platform.",
            "Aristocrat",
        ),
    ],
)
def test_hir_1232_staffing_summaries_and_aristocrat_gaming(job, company, text, want):
    """HIR-1232: short board summaries for Robotics Technologies and Ethereum Technologies are
    marked 'via', and Aristocrat Gaming folds into Aristocrat."""
    assert employer.employer_of(company, text) == want, job


@pytest.mark.parametrize("staffing", ["Robotics Technologies", "Ethereum Technologies"])
def test_hir_1232_staffing_firms_still_read_a_named_client(staffing):
    text = f"Posted by {staffing}.\n\nAcme is seeking an AI Engineer to build LLM systems."
    assert employer.employer_of(staffing, text) == "Acme"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.jobleads.com/us/job/forward-deployed-ai-engineer-enterprise-impact-travel--chicago--eb21582257e197a08193fc8c999c75862",
        "https://www.jobleads.com/us/job/forward-deployed-ai-engineer-global-impact--chicago--e8815d679252482d82af74d512fe856b9",
        None,
    ],
)
def test_hir_1232_united_short_summary_without_proof_keeps_its_name(url):
    """HIR-1232: job 1874's stored summary and JobLeads links never write 'United Airlines', so
    'United' stays as stored until full text proves it (while 'United Airlines' in text still
    renames it)."""
    text = (
        "United is seeking a Forward Deployed Engineer to embed with business teams, identify AI "
        "opportunities, and deliver deployed AI solutions that drive measurable value."
    )
    assert employer.employer_of("United", text, url) == "United"


@pytest.mark.parametrize("named", ["Acme Robotics Technologies", "Meridian Ethereum Technologies"])
def test_hir_1232_direct_employers_ending_like_staffing_firms_keep_their_names(named):
    text = f"{named} is seeking an AI Engineer to build production LLM systems."
    assert employer.employer_of(named, text) == named
    assert employer.employer_of("Jobot", text) == named


@pytest.mark.parametrize(
    "named",
    [
        "Robotics Technologies",
        "Robotics Technologies LLC",
        "Ethereum Technologies",
        "Ethereum Technologies LLC",
    ],
)
def test_hir_1232_listed_staffing_firms_are_never_read_as_the_employer(named):
    text = f"{named} is seeking an AI Engineer to build LLM products in Python."
    assert employer.employer_of("Jobot", text) == "via Jobot"


# HIR-1173: six recruiter-vs-employer wordings (750-1, 750-3, 750-4, 750-5, 875-1, 905-3).
@pytest.mark.parametrize(
    "company, text",
    [
        # 750-4: direct employer describing clients with other hiring verbs.
        (
            "Acme",
            "We're working with several enterprise clients and need to recruit an AI Engineer.",
        ),
        (
            "Acme",
            "We're working with several enterprise clients and would like to hire an AI Engineer.",
        ),
        (
            "Acme",
            "We're working with several enterprise clients and are excited to be looking for "
            "an AI Engineer.",
        ),
        # 750-5: another firm named as the employment agency in Acme's legal sentence.
        (
            "Acme",
            "Reed, on behalf of Acme, is acting as an employment agency in relation to this "
            "vacancy.",
        ),
        (
            "Acme",
            "Acme's partner Reed is acting as an employment agency in relation to this vacancy.",
        ),
        (
            "Acme",
            "Acme confirms that Reed is acting as an employment agency in relation to this "
            "vacancy.",
        ),
        (
            "Acme",
            "Acme works with a partner that acts as an employment agency in relation to this "
            "vacancy.",
        ),
        (
            "Acme",
            "Acme works with a partner that specialises in tech and acts as an employment agency "
            "in relation to this vacancy.",
        ),
        (
            "Acme",
            "Acme confirms that Reed is our partner and is acting as an employment agency in "
            "relation to this vacancy.",
        ),
        # 875-1: "Acme works with a …" followed by Acme's own hire.
        (
            "Acme",
            "Acme works with a wide range of companies and is seeking an AI Engineer to join "
            "our team.",
        ),
        (
            "Acme",
            "Acme works with a Fortune 500 company and we are looking for an AI Engineer.",
        ),
        # 905-3: direct employer building recruiting software or tools.
        ("Acme", "At Acme, we specialize in software that automates recruiting."),
        ("Acme", "At Acme, we specialize in tools to improve recruiting."),
        ("Acme", "At Acme, we specialize in software used in recruiting."),
        ("Acme", "At Acme, we specialize in platforms automating recruiting."),
        ("Acme", "At Acme, we specialize in software automating recruiting."),
    ],
)
def test_hir_1173_direct_employers_keep_their_names(company, text):
    assert employer.employer_of(company, text) == company


@pytest.mark.parametrize(
    "company, text, want",
    [
        # 750-1: recruiter hiring "to join their team" / "on their behalf" even with "and are looking for".
        (
            "Fuel Talent",
            "We're working with a Series B startup and are looking for a Senior AI Engineer "
            "to join their team.",
            "via Fuel Talent",
        ),
        (
            "Fuel Talent",
            "We're working with a Series B startup and are looking for a Senior AI Engineer "
            "on their behalf.",
            "via Fuel Talent",
        ),
        # 750-4 boundary: "and are" describing the client rather than the poster's own hire.
        (
            "Fuel Talent",
            "We're working with several leading AI companies that have raised $50M and are "
            "scaling rapidly, looking for a Senior AI Engineer.",
            "via Fuel Talent",
        ),
        (
            "Fuel Talent",
            "We're working with a fast-growing company that raised $20M and are scaling fast, "
            "looking for a Senior AI Engineer.",
            "via Fuel Talent",
        ),
        # 750-3 & 750-5 boundaries: UK agency with relative "that" or leading intro phrase.
        (
            "Morgan Hunt",
            "Morgan Hunt is a recruitment business that specialises in tech and acts as an "
            "Employment Agency in relation to permanent vacancies.",
            "via Morgan Hunt",
        ),
        (
            "Morgan Hunt",
            "For this role, Morgan Hunt is acting as an Employment Agency in relation to this "
            "vacancy.",
            "via Morgan Hunt",
        ),
        (
            "Oscar Technology",
            "For permanent roles, Oscar Associates (UK) Limited is acting as an Employment "
            "Agency in relation to this vacancy.",
            "via Oscar Technology",
        ),
        (
            "Morgan Hunt",
            "For the purposes of the Conduct Regulations 2003, Morgan Hunt is acting as an "
            "Employment Agency in relation to this vacancy.",
            "via Morgan Hunt",
        ),
        (
            "Morgan Hunt",
            "Please note Morgan Hunt is acting as an Employment Agency in relation to this "
            "vacancy.",
            "via Morgan Hunt",
        ),
        (
            "Morgan Hunt",
            "In respect of this vacancy, Morgan Hunt is acting as an Employment Agency in "
            "relation to this vacancy.",
            "via Morgan Hunt",
        ),
        (
            "Morgan Hunt",
            "For this role, **Morgan Hunt** is acting as an Employment Agency in relation to "
            "this vacancy.",
            "via Morgan Hunt",
        ),
        # 875-1 boundary: Sorcer (4541) stays marked via.
        (
            "Sorcer",
            "Sorcer works with a profitable, growing applied AI company in London seeking a "
            "Senior AI Engineer to own its AI layer.",
            "via Sorcer",
        ),
        # 905-3 boundary: real recruiters specializing in recruiting stay marked via.
        ("Enigma", "At Enigma, we specialize in Generative AI recruitment.", "via Enigma"),
        ("Enigma", "At Enigma, we specialize in software recruitment.", "via Enigma"),
        ("Enigma", "At Enigma, we specialize in enterprise software recruitment.", "via Enigma"),
        ("Enigma", "At Enigma, we specialize in software sales recruitment.", "via Enigma"),
        ("Enigma", "At Enigma, we specialize in product recruitment.", "via Enigma"),
        ("Enigma", "At Enigma, we specialize in product management recruitment.", "via Enigma"),
        ("Enigma", "At Enigma, we specialize in platform engineering recruitment.", "via Enigma"),
        (
            "Enigma",
            "At Enigma, we specialize in software engineering recruitment.",
            "via Enigma",
        ),
    ],
)
def test_hir_1173_recruiters_are_marked_via(company, text, want):
    assert employer.employer_of(company, text) == want


# --- Trailing job-board suffixes (HIR-1154) -------------------------------------------------


@pytest.mark.parametrize(
    "company, want",
    [
        ("Talon.One LinkedIn", "Talon.One"),
        ("Talon.One linkedin", "Talon.One"),
        ("Talon.One - LinkedIn", "Talon.One"),
        ("Talon.One – LinkedIn", "Talon.One"),
        ("Talon.One — LinkedIn", "Talon.One"),
        ("Talon.One | LinkedIn", "Talon.One"),
        ("Talon.One via LinkedIn", "Talon.One"),
        ("Talon.One on LinkedIn", "Talon.One"),
        ("Talon.One über LinkedIn", "Talon.One"),
        ("Talon.One (LinkedIn)", "Talon.One"),
        ("Talon.One Careers LinkedIn", "Talon.One"),
        ("Talon.One LinkedIn Careers", "Talon.One"),
        ("Talon.One LinkedIn (old)", "Talon.One"),
        ("Talon.One LinkedIn Hauptsitz Berlin", "Talon.One"),
        ("Talon.One LinkedIn LinkedIn", "Talon.One"),
        ("Acme Indeed", "Acme"),
        ("Acme - StepStone", "Acme"),
        ("Acme via Glassdoor", "Acme"),
        ("Acme (ZipRecruiter)", "Acme"),
        ("OpenAI, Inc. LinkedIn", "OpenAI"),
    ],
)
def test_hir_1154_trailing_job_board_suffixes_are_stripped(company, want):
    assert employer.clean_name(company) == want
    assert employer.clean_name(employer.clean_name(company)) == want
    assert employer.employer_of(company, "We are hiring a Senior Backend Engineer.") == want


@pytest.mark.parametrize(
    "company, want",
    [
        ("LinkedIn", "LinkedIn"),
        ("LinkedIn Careers", "LinkedIn"),
        ("via LinkedIn", "via LinkedIn"),
        ("Via LinkedIn", "Via LinkedIn"),
        ("- LinkedIn", "- LinkedIn"),
        ("LinkedIn Corporation", "LinkedIn Corporation"),
        ("LinkedIn Job Wrapping", "LinkedIn Job Wrapping"),
        ("Indeed", "Indeed"),
        ("StepStone", "StepStone"),
        ("Glassdoor", "Glassdoor"),
        ("ZipRecruiter", "ZipRecruiter"),
        ("Bluestepstone", "Bluestepstone"),
    ],
)
def test_hir_1154_standalone_board_names_and_via_marks_are_preserved_in_clean_name(company, want):
    assert employer.clean_name(company) == want


def test_hir_1154_standalone_board_employers_are_not_stripped_by_employer_of():
    assert employer.employer_of("Indeed", "") == "Indeed"
    assert employer.employer_of("StepStone", "") == "StepStone"
    assert employer.employer_of("Glassdoor", "") == "Glassdoor"
    assert employer.employer_of("ZipRecruiter", "") == "ZipRecruiter"
    assert employer.employer_of("Bluestepstone", "") == "Bluestepstone"
    # Standalone LinkedIn stays a reposter rather than being stripped to empty.
    assert employer.employer_of("LinkedIn", "We are hiring.") == "via LinkedIn"

"""Stored jobs get the employer's name new postings now get, and nothing else changes (HIR-539)."""

import importlib.util
from pathlib import Path

import pytest

from app import db

_spec = importlib.util.spec_from_file_location(
    "fix_employer_names", Path(__file__).parent.parent / "scripts" / "fix_employer_names.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def _add(conn, company, text="jd", title="ML Engineer", url=None):
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, first_seen, last_seen)"
        " VALUES (?, ?, ?, 'Berlin', 'Berlin', ?, ?, ?)",
        (company, title, title.lower(), text, NOW, NOW),
    ).lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'url', NULL, ?, ?, ?)",
        (job, url, NOW, NOW),
    )
    conn.commit()
    return job


def _company(conn, job):
    return conn.execute("SELECT company FROM job WHERE id = ?", (job,)).fetchone()[0]


def test_dry_run_lists_and_writes_nothing(conn):
    job = _add(conn, "Loomans & Matz AG", "On behalf of KPMG we are hiring.")
    found = script.renames(conn)
    script.apply(conn, found, commit=False)
    assert [(c["id"], c["new"]) for c in found] == [(job, "KPMG")]
    assert _company(conn, job) == "Loomans & Matz AG"


def test_apply_renames_reposters_and_tidies_names_and_leaves_the_rest(conn):
    hrt = _add(
        conn,
        "wehrtyou",
        "Hudson River Trading brings a scientific approach.",
        url="https://www.hudsonrivertrading.com/careers/job/1",
    )
    cisco = _add(conn, "020 Cisco Systems, Inc.")
    vinted = _add(conn, "Vinteden", "Vinted is Europe's largest marketplace.")
    kept = _add(conn, "Primetime", "We are hiring for a fast-growing scale-up.")
    fine = _add(conn, "Acme Robotics", "Join Melotech is not our name.")
    script.apply(conn, script.renames(conn), commit=True)
    assert [_company(conn, j) for j in (hrt, cisco, vinted, kept, fine)] == [
        "Hudson River Trading",
        "Cisco Systems, Inc.",
        "Vinted",
        "via Primetime",
        "Acme Robotics",
    ]
    assert script.renames(conn) == []  # a second run finds nothing


def test_a_rename_that_makes_two_jobs_alike_is_listed(conn):
    reposted = _add(conn, "SportsTechJobs", "Flo Health is looking for an ML Engineer.")
    direct = _add(conn, "Flo Health", "Our ML team.")
    found = script.renames(conn)
    script.apply(conn, found, commit=True)
    assert script.now_alike(conn, {c["id"] for c in found}) == [(reposted, direct)]


def test_a_recruiter_with_no_client_named_is_stored_via_it_and_a_second_run_finds_nothing(conn):
    # HIR-590: job 3025, a Jobot posting that names no client.
    job = _add(conn, "Jobot", "Jobot is hiring for a fast-growing client.")
    script.apply(conn, script.renames(conn), commit=True)
    assert _company(conn, job) == "via Jobot"
    assert script.renames(conn) == []


def test_another_link_that_names_the_employer_wins_over_the_via_mark(conn):
    job = _add(conn, "Hawksworth", "Melotech builds music software.", url="https://example.org/1")
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'url', NULL, 'https://www.melotech.com/jobs/2', ?, ?)",
        (job, NOW, NOW),
    )
    conn.commit()
    assert [c["new"] for c in script.renames(conn)] == ["Melotech"]


def test_board_slugs_and_second_names_become_one_spelling(conn):
    # HIR-590: archer56 (1427-1431), axon (1382-1386), OpenAI, Inc. (2999), DoorDash High Volume (3002).
    jobs = {
        name: _add(conn, name)
        for name in ("archer56", "axon", "OpenAI, Inc.", "DoorDash High Volume")
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {n: _company(conn, j) for n, j in jobs.items()} == {
        "archer56": "Archer",
        "axon": "Axon",
        "OpenAI, Inc.": "OpenAI",
        "DoorDash High Volume": "DoorDash",
    }


# --- "Confidential" is no employer (HIR-601) ----------------------------------------------


def test_3076_confidential_with_no_client_named_becomes_unnamed_client_and_a_second_run_finds_nothing(
    conn,
):
    job = _add(conn, "Confidential", "Für unseren Kunden suchen wir einen KI-Entwickler (m/w/d).")
    script.apply(conn, script.renames(conn), commit=True)
    assert _company(conn, job) == "Unnamed client"
    assert script.renames(conn) == []


def test_2143_confidential_whose_posting_names_avanti_is_stored_as_avanti(conn):
    job = _add(
        conn, "Confidential", "About Avanti\nAvanti is hiring an ML Engineer to build our models."
    )
    script.apply(conn, script.renames(conn), commit=True)
    assert _company(conn, job) == "Avanti"


def test_1549_lower_case_confidential_and_1613_are_renamed_too(conn):
    lower = _add(conn, "confidential", "We are a fast-growing scale-up.")
    upper = _add(conn, "Confidential", "We are a fast-growing scale-up.")
    script.apply(conn, script.renames(conn), commit=True)
    assert (_company(conn, lower), _company(conn, upper)) == ("Unnamed client", "Unnamed client")


# --- The boards of the 2026-12-07 audit (HIR-687) ------------------------------------------


def test_the_stored_jobs_of_the_2026_12_07_audit_get_their_employer_and_a_dry_run_writes_nothing(
    conn,
):
    jobs = {
        3475: _add(
            conn,
            "Vacaturebank",
            "Media Distillery is an Amsterdam-based B2B software company using AI. "
            "As a Medior AI Engineer, you will build applied products with LLMs.",
            title="Applied GenAI Engineer",
            url="https://www.jobleads.com/nl/job/applied-genai-engineer--amsterdam--e485f4",
        ),
        1766: _add(
            conn,
            "Vacaturebank",
            "Omoda Brands zoekt een AI Engineer. Je werkt met Python.",
            title="AI Engineer",
            url="https://www.jobleads.com/nl/job/ai-engineer--amsterdam--ef6915",
        ),
        3472: _add(
            conn,
            "Jooble",
            "Bij Zypp werken we aan AI. Python is een must.\nOver Zypp\n"
            "Zypp is een innovatief softwarebedrijf. Zypp werkt samen met &Work.",
            title="Software Engineer AI",
            url="https://nl.jooble.org/jdp/3549469333674331362",
        ),
        3468: _add(
            conn,
            "Datacareers",
            "Datacareers is recruiting a Machine Learning Engineer for an innovative business.",
            title="Remote Full-Stack ML Engineer",
            url="https://uk.jobrapido.com/jobpreview/5535889331501137920",
        ),
    }
    want = {
        3475: "Media Distillery",
        1766: "Omoda Brands",
        3472: "Zypp",
        3468: "via Datacareers",
    }
    found = script.renames(conn)
    script.apply(conn, found, commit=False)  # the dry run
    assert {c["id"]: c["new"] for c in found} == {jobs[k]: v for k, v in want.items()}
    assert [_company(conn, jobs[k]) for k in (3475, 1766, 3472, 3468)] == [
        "Vacaturebank",
        "Vacaturebank",
        "Jooble",
        "Datacareers",
    ]
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 4  # nothing deleted
    assert script.renames(conn) == []  # a second run finds nothing


# --- One employer under several spellings (HIR-703) -----------------------------------------


def test_one_employer_under_several_spellings_gets_one_name_on_every_job(conn):
    """REPLY / Reply / Reply Group, Databricks, Inc., Amazon.com Inc. and Kimchi as the
    2026-12-08 audit found them; Machine Learning Reply and a lone legal form untouched."""
    shouted = _add(conn, "REPLY", title="Junior AI Engineer")
    plain = [_add(conn, "Reply", title=f"AI Engineer {i}") for i in range(2)]
    group = _add(conn, "Reply Group", title="Lead AI Engineer")
    mlr = _add(conn, "Machine Learning Reply", title="Data Scientist")
    dbx = _add(conn, "Databricks", title="FDE")
    dbx_inc = _add(conn, "Databricks, Inc.", title="Sr. Data Scientist")
    amazon = _add(conn, "Amazon Inc.", title="AI Engineer")
    amazon_com = _add(conn, "Amazon.com Inc.", title="Software Dev Engineer; ML")
    kimchi = _add(conn, "Kimchi", "Made by Cast AI, a remote-first team.", title="ML Engineer")
    cisco = _add(conn, "Cisco Systems, Inc.", title="ML Engineer")
    script.apply(conn, script.renames(conn), commit=True)
    assert [_company(conn, j) for j in (shouted, *plain, group)] == ["Reply"] * 4
    assert _company(conn, mlr) == "Machine Learning Reply"
    assert [_company(conn, j) for j in (dbx, dbx_inc)] == ["Databricks"] * 2
    assert [_company(conn, j) for j in (amazon, amazon_com)] == ["Amazon"] * 2
    assert _company(conn, kimchi) == "Cast AI"
    assert _company(conn, cisco) == "Cisco Systems, Inc."
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 11  # nothing deleted
    assert script.renames(conn) == []  # a second run finds nothing


def test_the_wrong_renames_of_the_2026_12_08_dry_run_are_gone(conn):
    """Run 48045053468 would have re-cased brands, lost a space, kept a stray stop, added a
    country tag, split Capital One and shown a job board as the employer. Each job is
    stored as the run found it, with a line of its posting."""
    nv = "NVIDIA is the world leader in accelerated computing."
    jobs = {
        1774: _add(conn, "NVIDIA", nv, title="Senior ML Engineer, Prediction"),
        1658: _add(conn, "NVIDIA Corporation", nv, title="Senior ML Engineer, Perception"),
        1132: _add(conn, "NVIDIA USA", nv, title="Developer Relations Manager"),
        3336: _add(conn, "NVIDIA GmbH", nv, title="Deep Learning Compiler Engineer"),
        9001: _add(conn, "Nvidia", "Nvidia is hiring.", title="Nvidia job"),
        1188: _add(conn, "Citi", "FX Gen AI Engineer at Citi.", title="FX Gen AI Engineer"),
        2266: _add(conn, "CITI", "Lead Golang Engineer.", title="Golang Engineer"),
        2095: _add(conn, "Arm", "Arm is seeking a Senior AI Engineer.", title="Senior AI Eng"),
        2769: _add(conn, "ARM", "Arm is building the platform.", title="Staff AI Engineer"),
        3406: _add(conn, "n8n GmbH", "n8n is hiring.", title="Solutions Engineer"),
        915: _add(conn, "N8N", "Join n8n.", title="Staff Platform Engineer"),
        1657: _add(conn, "myBridge Corporation", "At myBridge we build.", title="AI/ML Eng"),
        1796: _add(conn, "Mybridge", "AI engineer wanted.", title="AI / ML Engineer"),
        3069: _add(conn, "NEURA Robotics", "Join NEURA Robotics.", title="AI Engineer"),
        2153: _add(conn, "Neura Robotics", "NEURA Gym und NEURA.", title="Teamlead (Mensch)"),
        2154: _add(conn, "Neura Robotics", "NEURA Gym und NEURA.", title="Teamlead (human)"),
        829: _add(conn, "DYMATRIX GmbH", "DYMATRIX is a consultancy.", title="AI Data Eng"),
        1893: _add(conn, "Dymatrix", "Senior data scientist wanted.", title="Data Scientist"),
        800: _add(conn, "voize", "voize builds voice AI.", title="Senior ML Engineer"),
        909: _add(conn, "voize", "At voize you will.", title="ML engineer in NLP"),
        181: _add(conn, "Voize", "Fullstack role.", title="Fullstack Engineer"),
        1045: _add(conn, "adjoe", "adjoe is a mobile ad platform.", title="ML Scientist"),
        351: _add(conn, "Adjoe", "Bidding role.", title="Staff ML Scientist"),
        1960: _add(
            conn, "Palo Alto Networks, Inc.", "At Palo Alto Networks we.", title="Principal MLE"
        ),
        9002: _add(conn, "PaloAlto Networks", "Security ML role.", title="ML Engineer PAN"),
        1511: _add(conn, "Quantum Technologies. LLC", "AI/ML role.", title="AI/ML Engineer"),
        2182: _add(conn, "Quantum Technologies LLC", "ML role.", title="ML Engineer QT"),
        969: _add(conn, "nemensis AG", "70% remote.", title="AI Infrastructure Engineer"),
        9003: _add(conn, "nemensis AG (Germany)", "Other role.", title="Other nemensis role"),
        1668: _add(conn, "Capital One Financial Corporation", "Sr. Director.", title="Sr. Dir"),
        2112: _add(conn, "Capital One Financial Corp", "Senior Staff.", title="Senior Staff"),
        1800: _add(conn, "Capital One Group", "Director.", title="Director of AI"),
        9004: _add(conn, "Capital One", "Engineer.", title="Engineer"),
        2593: _add(
            conn, "Tech Ladies, Inc.", "TikTok USDS Joint Venture LLC is seeking an ML Engineer."
        ),
        3527: _add(
            conn,
            "Tech Ladies®",
            "TikTok USDS Joint Venture LLC is hiring.",
            title="ML Engineer, E-commerce",
        ),
        2906: _add(conn, "TikTok USDS Joint Venture LLC", "Ads role.", title="MLE Ads Pangle"),
    }
    want = {
        1774: "NVIDIA",
        1658: "NVIDIA",
        1132: "NVIDIA",
        3336: "NVIDIA",
        9001: "NVIDIA",  # every "Nvidia" is NVIDIA since HIR-1128
        1188: "Citi",
        2266: "Citi",
        2095: "Arm",
        2769: "Arm",
        3406: "n8n",
        915: "n8n",
        1657: "myBridge",
        1796: "myBridge",
        3069: "NEURA Robotics",
        2153: "NEURA Robotics",
        2154: "NEURA Robotics",
        829: "DYMATRIX",
        1893: "Dymatrix",
        800: "voize",
        909: "voize",
        181: "Voize",
        1045: "adjoe",
        351: "Adjoe",
        1960: "Palo Alto Networks",
        9002: "Palo Alto Networks",  # written with its spaces since HIR-997
        1511: "Quantum Technologies",
        2182: "Quantum Technologies",
        969: "nemensis",
        9003: "nemensis",
        1668: "Capital One",
        2112: "Capital One",
        1800: "Capital One",
        9004: "Capital One",
        # The same name as 2906, whatever that is: here its only spelling, so kept whole.
        2593: "TikTok USDS Joint Venture LLC",
        3527: "TikTok USDS Joint Venture LLC",
        2906: "TikTok USDS Joint Venture LLC",
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert script.renames(conn) == []  # a second run finds nothing


def test_the_wrong_renames_of_the_second_2026_12_08_dry_run_are_gone(conn):
    """Run 48079510486 would have let a URL slug win, lost SThree's capital, lower-cased a
    properly cased name and moved three names toward capitals or another spacing."""
    slug_text = "Apply at www.alexanderthamm.com/careers or jobs@alexanderthamm.com."
    dexter = "Welcome to dexter health! At dexter health, we build AI-powered software."
    jobs = {
        1989: _add(conn, "Alexander Thamm GmbH", slug_text, title="Senior GenAI Engineer"),
        2789: _add(conn, "Alexander Thamm GmbH", slug_text, title="Principal Data & AI Eng"),
        897: _add(conn, "alexanderthamm", slug_text, title="Principal Data Scientist"),
        898: _add(conn, "alexanderthamm", slug_text, title="Senior Generative AI Eng"),
        1971: _add(conn, "alexanderthamm", slug_text, title="Principal Data & AI Engineer"),
        2625: _add(conn, "Sthree GMBH", "Unser Mandant zählt zu den führenden.", title="Java"),
        2957: _add(conn, "SThree Germany", "AI Test Automation.", title="AI Test Automation"),
        294: _add(conn, "Dexter Health", dexter, title="AI Developer; LLM Products"),
        31: _add(conn, "dexter health", dexter, title="AI Engineer (LLM)"),
        296: _add(conn, "dexter health", dexter, title="AI Developer (LLM Products)"),
        1166: _add(conn, "Uforce", "Data role.", title="Data Engineer"),
        2141: _add(conn, "UFORCE", "Staff role.", title="Staff Data Engineer"),
        2180: _add(conn, "STONEGATE TECHNOLOGIES LLC", "Full-stack.", title="Full-Stack AI"),
        2096: _add(conn, "StoneGate-Technologies LLC", "Agentic.", title="Agentic AI Dev"),
        2663: _add(conn, "JPMorganChase", "Lead engineer.", title="Lead Engineer"),
        2599: _add(
            conn, "JP Morgan Chase", "JP Morgan Chase in the United States seeks.", title="Lead"
        ),
    }
    want = {
        1989: "Alexander Thamm",
        2789: "Alexander Thamm",
        897: "Alexander Thamm",
        898: "Alexander Thamm",
        1971: "Alexander Thamm",
        2625: "SThree",
        2957: "SThree",
        294: "Dexter Health",
        31: "dexter health",  # its postings write it so
        296: "dexter health",
        1166: "Uforce",
        2141: "Uforce",
        2180: "StoneGate-Technologies",
        2096: "StoneGate-Technologies",
        2663: "JPMorganChase",
        2599: "JP Morgan Chase",
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert script.renames(conn) == []  # a second run finds nothing


def test_the_names_of_the_2026_12_09_audit_are_fixed_and_a_second_run_finds_nothing(conn):
    """HIR-721's table: each job stored as the audit found it, with a line of its posting."""
    uhg = "https://careers.unitedhealthgroup.com/job/minneapolis/lead-ai-ml-engineer/34088/1"
    jobs = {
        599: _add(conn, "doordashusa", "About DoorDash. DoorDash connects.", title="AI SA"),
        3678: _add(
            conn,
            "sonyinteractiveentertainmentglobal",
            "Sony Interactive Entertainment is the company behind PlayStation.",
            title="Data Scientist - Forecasting",
        ),
        1974: _add(conn, "Artefactlinkedin", "Artefact is a data company.", title="FDE"),
        2620: _add(conn, "Artefact Germany GmbH", "Artefact.", title="FDE Anthropic"),
        3669: _add(conn, "Adobe (old)", "Fraud & Trust AI.", title="MLE Fraud"),
        3188: _add(conn, "Adobe (old)", "Native C++.", title="Senior AI Systems Eng"),
        1749: _add(conn, "Adobe Inc.", "Gen AI Assistant.", title="AI/ML Engineer"),
        1128: _add(conn, "Adobe Systems", "Fraud Prevention.", title="Senior AI / MLE"),
        2786: _add(conn, "Adobe", "Adobe is hiring.", title="Sr / Staff MLE"),
        3666: _add(conn, "Advanced Micro Devices", "AMD.", title="AI Eng 1"),
        1671: _add(conn, "Advanced Micro Devices, Inc", "AMD.", title="AI Eng 2"),
        3183: _add(conn, "Advanced Micro Devices, Inc.", "AMD.", title="AI Eng 3"),
        1519: _add(conn, "Accenture PLC", "Snowflake.", title="Snowflake AI Engineer"),
        907: _add(conn, "Accenture Global", "Data.", title="AI Native SWE – Data"),
        3627: _add(conn, "Accenture", "Google Cloud.", title="AI Prototyping Lead"),
        2973: _add(conn, "Abn Amro", "Builds GenAI applications for a large bank.", title="AI"),
        1197: _add(conn, "ABN AMRO", "At ABN AMRO, we believe.", title="AI Engineer"),
        94: _add(conn, "aconium GmbH Hauptsitz Berlin", "Die aconium GmbH.", title="AI Eng"),
        3659: _add(conn, "Ent Digital Experience", "Optum Tech.", title="Lead AI/ML", url=uhg),
        # Kept apart: a lone "Systems" name, and the department name off its company's site.
        2149: _add(conn, "EPAM Systems, Inc.", "EPAM.", title="AI Platform Engineer"),
        9100: _add(conn, "Ent Digital Experience", "Agency.", title="Designer"),
    }
    want = {
        599: "DoorDash",
        3678: "Sony Interactive Entertainment",
        1974: "Artefact",
        2620: "Artefact",
        3669: "Adobe",
        3188: "Adobe",
        1749: "Adobe",
        1128: "Adobe",
        2786: "Adobe",
        3666: "Advanced Micro Devices",
        1671: "Advanced Micro Devices",
        3183: "Advanced Micro Devices",
        1519: "Accenture",
        907: "Accenture",
        3627: "Accenture",
        2973: "ABN AMRO",
        1197: "ABN AMRO",
        94: "aconium",
        3659: "UnitedHealth Group",
        2149: "EPAM Systems, Inc.",  # its only spelling: kept whole, as before
        9100: "Ent Digital Experience",
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert script.renames(conn) == []  # a second run finds nothing


def test_the_wrong_renames_of_the_2026_12_09_dry_run_are_gone(conn):
    """Run 48273995808 (after #522) would have renamed 3069 "NEURA Robotics" to "Neura
    Robotics", because its repost's text writes "Neura Robotics Gmbh is hiring" once, and
    2725 "T-Systems International" to "T-Systems". Each job is stored with its posting's
    lines; 2153/2154 write "NEURA Gym" and glue "NEURAGym"."""
    neura = (
        "That's the idea behind NEURA Gym. As Team Lead AI Engineering – NEURAGym, you lead. "
        "Grow the team that makes NEURA Gym possible. Connect teams across NEURA."
    )
    jobs = {
        3069: _add(
            conn, "NEURA Robotics", "Neura Robotics Gmbh is hiring an AI Engineer.", title="AI E"
        ),
        2153: _add(conn, "Neura Robotics", neura, title="Teamlead AI Engineering (Mensch)"),
        2154: _add(conn, "Neura Robotics", neura, title="Teamlead AI Engineering (human)"),
        2725: _add(conn, "T-Systems International", "Werkstudent*in.", title="Werkstudent AI"),
        9200: _add(conn, "T-Systems", "T-Systems is hiring.", title="AI Engineer T"),
    }
    want = {
        3069: "NEURA Robotics",
        2153: "NEURA Robotics",
        2154: "NEURA Robotics",
        2725: "T-Systems International",
        9200: "T-Systems",
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert script.renames(conn) == []  # a second run finds nothing


def test_the_reposts_of_the_2026_12_09_audit_get_their_employer_and_a_second_run_finds_nothing(
    conn,
):
    """HIR-623: each job stored as the 2026-12-09 audit found it, with the lines of its
    posting that name the employer, or that name none."""
    jobs = {
        2246: _add(
            conn,
            "via Latent Roles",
            "Who we areMelotech is revolutionizing media. Melotech has raised more than $16M.",
            title="AI/ML Engineer",
        ),
        3263: _add(
            conn,
            "via JoinStartup",
            "Plaid# Staff ML Engineer. Plaid is proud to be an equal opportunity employer.",
            title="Staff MLE (Research Scientist)",
        ),
        777: _add(
            conn,
            "via Loomans & Matz AG",
            "Es gibt gute Gründe für eine Karriere bei KPMG: In unseren Teams.",
            title="AI & Automation Engineer",
        ),
        289: _add(
            conn,
            "Aimlroles",
            "healthcare.Caspar Health is the leading digital platform for rehabilitation.",
            title="Senior Backend & AI Engineer",
        ),
        3706: _add(conn, "Will Werk", "Solliciteer direct via Will Werk.", title="AI SE Analyst"),
        3703: _add(conn, "Vallum", "Senior Delivery Consultant", title="AI FDE Engineer"),
        2263: _add(
            conn,
            "via eFinancialCareers",
            "I'm working with a Series B start-up that helps businesses use AI securely.",
            title="Senior Backend Engineer Java",
        ),
    }
    want = {
        2246: "Melotech",
        3263: "Plaid",
        777: "KPMG",
        289: "Caspar Health",
        3706: "via Will Werk",
        3703: "via Vallum",
        2263: "via eFinancialCareers",  # names no employer: unchanged
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert script.renames(conn) == []  # a second run finds nothing


def test_the_names_of_the_2026_12_10_audit_are_fixed_and_a_second_run_finds_nothing(conn):
    """HIR-745: recruiters and a job title shown as the employer, and TikTok USDS's two names."""
    few = _add(conn, "Few&Far", "This start-up is changing that.")
    cv = _add(conn, "CareerValue B.V.", "Als AI Engineer in Amsterdam bouw je modellen.")
    tek = _add(
        conn,
        "TEKsystems c/o Allegis Group",
        "TEKsystems Global Services is seeking engineers. About TEKsystems and TEKsystems "
        "Global Services",
    )
    prag = _add(
        conn,
        "Principal AI/ML Engineer @ Pragmatike",
        "Equal Opportunity & PrivacyPragmatike is an Equal Opportunity Employer.",
        title="Research Engineer",
    )
    sup = _add(conn, "Builders", "We're looking for an AI Engineer at Superpower Hub.")
    jv = _add(conn, "TikTok USDS JV", title="ML Engineer A")
    joint = _add(conn, "TikTok USDS Joint Venture", title="ML Engineer B")
    comp = _add(conn, "Compunnel", "We are seeking an experienced ML Engineer.", title="X")
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        few: "via Few&Far",
        cv: "via CareerValue",
        tek: "via TEKsystems",
        prag: "via Pragmatike",
        sup: "Superpower Hub",
        jv: "TikTok USDS Joint Venture",
    }
    script.apply(conn, found, commit=True)
    assert _company(conn, joint) == "TikTok USDS Joint Venture"
    assert _company(conn, comp) == "Compunnel"
    assert script.renames(conn) == []


def test_the_names_of_the_2026_12_12_audit_are_fixed_and_a_second_run_finds_nothing(conn):
    """HIR-775: recruiters hiding their client become "via <recruiter>", "Facebook" becomes
    the "Meta" other jobs show, and consultancies describing their own clients keep their
    names."""
    ald = _add(
        conn,
        "Aldenvere®",
        "Our clients are Series B to pre IPO software companies. Nothing is shared with a "
        "client until you have said yes.",
        title="A",
    )
    cento = _add(
        conn,
        "Cento",
        "I'm working with a well-established US security systems integrator. They're looking "
        "for an AI Systems Engineer.",
        title="B",
    )
    hive = _add(
        conn,
        "People Hive HR Consultancies LLC",
        "People Hive is supporting a client in the search for a talented engineer.",
        title="C",
    )
    blue = _add(conn, "Blue Signal Search", "Our client is seeking a senior engineer.", title="D")
    be = _add(
        conn,
        "BE Consultancy Group",
        "Our client in Berlin is expanding its AI capabilities and is looking for an AI Lead.",
        title="E",
    )
    fb = _add(conn, "Facebook", "Meta in New York seeks experienced engineers.", title="F")
    meta = _add(conn, "Meta", "Meta is seeking engineers.", title="G")
    bcg = _add(
        conn,
        "Boston Consulting Group",
        "We help clients with total transformation, generating results that allow our clients "
        "to thrive.",
        title="H",
    )
    slalom = _add(
        conn,
        "Slalom",
        "Our clients are enterprises. We help clients move from AI ambition to production.",
        title="I",
    )
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        ald: "via Aldenvere",
        cento: "via Cento",
        hive: "via People Hive",
        blue: "via Blue Signal Search",
        be: "via BE Consultancy Group",
        fb: "Meta",
    }
    script.apply(conn, found, commit=True)
    assert _company(conn, meta) == "Meta"
    assert _company(conn, bcg) == "Boston Consulting Group"
    assert _company(conn, slalom) == "Slalom"
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 9
    assert script.renames(conn) == []


def test_the_repair_workflow_may_send_the_employer_repair():
    """HIR-775 repairs stored jobs with this script through the repair workflow: it has a dry
    run and never deletes a job."""
    import sys

    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    import repair_guard

    assert repair_guard.check("fix_employer_names.py") is None


def test_1000_the_employer_repair_leaves_a_stored_via_mark_alone(conn):
    """HIR-775 follow-up: the dry run of 2026-12-12 would have renamed job 1000 from
    "via Futuri GmbH" to "Futuri GmbH"."""
    job = _add(conn, "via Futuri GmbH", "Du entwickelst Datenpipelines für Geodaten.")
    assert job not in {c["id"] for c in script.renames(conn)}


def test_the_names_of_the_2026_12_13_audit_are_fixed_and_a_second_run_finds_nothing(conn):
    """HIR-780: board codes become the employer's name, recruiters are marked or give their
    client, and the number cut from "360 Treasury Systems" comes back."""
    glean = _add(conn, "gleanwork", "About Glean:\n\nGlean is the Work AI platform.", title="A")
    bjak = _add(conn, "bjakcareer", "ABOUT BJAK\n\nThe original mission of BJAK is", title="B")
    q2 = _add(conn, "q2ebanking", "Q2 is seeking a Machine Learning Engineer.", title="C")
    stark = _add(conn, "Skdse", "At Stark, we forge the future of security.", title="D")
    sonder = _add(
        conn,
        "Eleve Talent",
        "As a Founding Engineer at Sonder Health, you'll build.\n\nWorking @ Sonder Health",
        title="E",
    )
    stabile = _add(conn, "Stabile Search", "My client is a well-funded AI research lab.", title="F")
    sara = _add(conn, "Saragossa", "It's a growing, well-funded company.", title="G")
    compass = _add(
        conn,
        "Code Compass 🧭",
        "Our client is an established technology-driven organisation. They are expanding "
        "their engineering team.",
        title="H",
    )
    t360 = _add(
        conn,
        "Treasury Systems",
        "Job-ID: 1346858Company: 360 Treasury Systems AGDepartment",
        title="I",
    )
    cisco = _add(conn, "020 Cisco Systems, Inc.", "Cisco Systems, Inc. is hiring.", title="J")
    consultancy = _add(
        conn,
        "Capgemini Invent",
        "Our client is a leading bank. You will join our team of consultants.",
        title="K",
    )
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        glean: "Glean",
        bjak: "BJAK",
        q2: "Q2",
        stark: "Stark",
        sonder: "Sonder Health",
        stabile: "via Stabile Search",
        sara: "via Saragossa",
        compass: "via Code Compass",
        t360: "360 Treasury Systems",
        cisco: "Cisco Systems, Inc.",
    }
    script.apply(conn, found, commit=True)
    assert _company(conn, consultancy) == "Capgemini Invent"
    assert script.renames(conn) == []


def test_the_2026_12_18_audit_jobs_are_repaired_once(conn):
    """HIR-1128: a borrowed name, a hidden client and a second spelling, over stored jobs; the
    company whose name was borrowed keeps it on its own posting."""
    dialogue = _add(conn, "The Roar", "Dialogue AI is seeking an Engineer.", title="A")
    roar = _add(conn, "The Roar", "The Roar is hiring an engineer.", title="B")
    analog = _add(conn, "AD Spain", "About Analog Devices\n", title="C")
    analog_inc = _add(conn, "Analog Devices, Inc.", "Analog Devices is hiring.", title="D")
    sorcer = _add(
        conn, "Sorcer", "Sorcer works with an AI company seeking a Senior AI Engineer.", title="E"
    )
    nvidia = _add(conn, "Nvidia", "NVIDIA is hiring.", title="F")
    _add(conn, "NVIDIA", "NVIDIA is hiring.", title="G")
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        dialogue: "Dialogue AI",
        analog: "Analog Devices",
        analog_inc: "Analog Devices",
        sorcer: "via Sorcer",
        nvidia: "NVIDIA",
    }
    script.apply(conn, found, commit=True)
    assert _company(conn, roar) == "The Roar"
    assert script.renames(conn) == []


def test_the_2026_12_19_audit_jobs_are_repaired_once(conn):
    """HIR-1224: a job board's name, a hidden client and a second spelling, over stored jobs."""
    board = _add(conn, "GamblingCareers.com", "Aristocrat is seeking an AI Engineer.", title="A")
    later = _add(conn, "Robotics Technologies", "Client:\n\nTo Be Discussed Later", title="B")
    united = _add(conn, "United", "United Airlines is seeking a leader.", title="C")
    bare = _add(conn, "United", "United is seeking an Engineer.", title="D")
    visa = _add(conn, "Visa U.S.A. Inc.", "Visa is hiring.", title="E")
    _add(conn, "Visa", "Visa is hiring.", title="F")
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        board: "Aristocrat",
        later: "via Robotics Technologies",
        united: "United Airlines",
        visa: "Visa",
    }
    script.apply(conn, found, commit=True)
    assert _company(conn, bare) == "United"
    assert script.renames(conn) == []


def test_hir_1232_staffing_summaries_and_aristocrat_gaming_are_repaired_once(conn):
    """HIR-1232: short summaries for Robotics Technologies and Ethereum Technologies, plus
    Aristocrat Gaming beside Aristocrat, repair in one pass while bare United stays."""
    robotics = _add(
        conn,
        "Robotics Technologies",
        "Robotics Technologies LLC in Boston, MA is seeking an AI Platform Engineer.",
        title="A",
    )
    ethereum = _add(
        conn,
        "Ethereum Technologies",
        "Ethereum Technologies is seeking an experienced AI/ML Engineer.",
        title="B",
    )
    aristocrat_gaming = _add(
        conn,
        "Aristocrat Gaming",
        "Aristocrat is seeking an AI/ML Engineer for its Gaming Analytics team.",
        title="C",
    )
    _add(
        conn,
        "Aristocrat",
        "Aristocrat is seeking an AI/ML Engineer for its Gaming Analytics team.",
        title="D",
    )
    united = _add(
        conn,
        "United",
        "United is seeking a Forward Deployed Engineer to embed with business teams.",
        title="E",
        url="https://www.jobleads.com/us/job/forward-deployed-ai-engineer-enterprise-impact-travel--chicago--eb21582257e197a08193fc8c999c75862",
    )
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        robotics: "via Robotics Technologies",
        ethereum: "via Ethereum Technologies",
        aristocrat_gaming: "Aristocrat",
    }
    script.apply(conn, found, commit=True)
    assert _company(conn, united) == "United"
    assert script.renames(conn) == []


def test_hir_1154_talon_one_linkedin_jobs_are_renamed_and_matched_with_talon_one(conn):
    """HIR-1154: stored Talon.One LinkedIn jobs (2652, 2654) rename to Talon.One and
    surface as alike to the existing Talon.One jobs (2653, 2644)."""
    sr_linkedin = _add(
        conn, "Talon.One LinkedIn", "Talon.One is hiring.", title="Senior Backend Engineer - Go"
    )
    sr_direct = _add(
        conn, "Talon.One", "Talon.One is hiring.", title="Senior Backend Engineer - Go"
    )
    be_linkedin = _add(
        conn, "Talon.One LinkedIn", "Talon.One is hiring.", title="Backend Engineer - Go"
    )
    be_direct = _add(conn, "Talon.One", "Talon.One is hiring.", title="Backend Engineer - Go")
    found = script.renames(conn)
    assert {c["id"]: c["new"] for c in found} == {
        sr_linkedin: "Talon.One",
        be_linkedin: "Talon.One",
    }
    script.apply(conn, found, commit=True)
    assert set(script.now_alike(conn, {c["id"] for c in found})) == {
        (sr_linkedin, sr_direct),
        (be_linkedin, be_direct),
    }
    assert script.renames(conn) == []

"""HIR-892: the check for remote jobs open only to people living in Germany (HIR-498) read a
sentence about the company ("a remote-first company founded in Germany") as that rule. It
moved an EU-wide remote job out of Remote (EU) and spread a Berlin office job of such a
company to all four German cities.

This is the narrow fix: only the bare English "remote … in Germany" is held back when a
company word stands between the two. Every other wording reads as it did before, and the
tests below pin that. The ticket's other parts (market and pay sentences, country lists in
titles, a trip after the phrase) are follow-up tickets, named in the pull request.
"""

import pytest

from app import geo

R = geo.REMOTE_EU
DE = list(geo.GERMAN_CITIES)
EUROPE = "Work from anywhere in Europe."


# --- 1. company and market sentences beside an EU-wide remote job -------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "We are a remote-first company founded in Germany.",
    ],
)
def test_a_company_sentence_leaves_an_eu_wide_remote_job_in_remote_eu(sentence):
    text = f"{EUROPE} {sentence}"
    assert geo.places_of("Remote (Europe)", "AI Engineer", text) == [R]
    assert not geo.germany_only_remote("AI Engineer", text)


@pytest.mark.parametrize(
    "sentence",
    [
        "We are a remote-first company founded in Germany.",
    ],
)
def test_a_company_sentence_alone_is_not_germany_only(sentence):
    assert geo.places_of("Remote", "AI Engineer", f"Fully remote. {sentence}") == [R]


# --- 2. a Berlin office job ---------------------------------------------------------------


def test_a_berlin_office_job_of_a_remote_friendly_company_stays_in_berlin():
    text = "We are a remote-friendly company based in Germany. You will join our Berlin office."
    assert geo.places_of("Berlin", "AI Engineer", text) == ["Berlin"]


# --- 3. lists of countries ----------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer - Germany, Spain",  # read correctly before; still is
        "AI Engineer (Remote) - Germany • Spain",
    ],
)
def test_a_title_listing_germany_with_another_country_stays_remote_eu(title):
    assert geo.places_of("Remote", title, "Build agents.") == [R]


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote within Germany / Spain.",
        "Fully remote within Germany, Spain or Poland.",
        "Fully remote within Germany and Austria.",
        "Fully remote within Germany (Spain too).",
    ],
)
def test_a_list_of_countries_inside_one_sentence_is_not_germany_only(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


def test_the_uk_market_title_is_still_germany_only():
    assert geo.places_of("Remote", "AI Engineer (Remote, Germany) - UK market", "Build.") == DE


# --- travel and stints abroad read as before ----------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote within Germany. You can work up to 30 days a year from abroad.",
    ],
)
def test_a_stint_abroad_in_the_next_sentence_leaves_it_germany_only(text):
    assert geo.places_of("Remote", "AI Engineer", text) == DE


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote. Reisebereitschaft innerhalb Deutschlands.",
        "Remote, with travel within Germany.",  # travel is the Germany part, not the hire
        "100% remote within Germany, or from abroad.",  # abroad with no limit opens it
        "100% remote within Germany, with travel across Europe.",
    ],
)
def test_travel_that_is_the_germany_part_or_a_wider_region_is_not_germany_only(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


def test_a_real_rule_after_a_company_sentence_in_one_sentence_still_counts():
    text = "We are a remote-first company in Germany and you must be based in Germany."
    assert geo.places_of("Remote", "AI Engineer", text) == DE


# --- review of PR 824: real rules the first fix hid ---------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "We are looking for candidates based in Germany.",
        "This role is open for candidates located in Germany only.",
        "We are hiring for applicants from Germany.",
    ],
)
def test_for_inside_a_hiring_sentence_is_still_germany_only(sentence):
    assert geo.places_of("Remote", "AI Engineer", f"Fully remote. {sentence}") == DE


@pytest.mark.parametrize(
    "sentence",
    [
        "We are a remote-first company hiring anywhere in Germany.",
        "We are a remote startup working from anywhere in Germany.",
    ],
)
def test_a_company_word_does_not_hide_a_rule_after_it(sentence):
    assert geo.places_of("Remote", "AI Engineer", sentence) == DE


def test_a_company_founded_in_germany_is_still_not_germany_only():
    text = "We are a remote-first company founded in Germany."
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


# --- second review of PR 824: two more real rules the fix hid -----------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "We can only hire people from Germany.",
        "This role is open to people from Germany.",
        "We only employ people in Germany.",
    ],
)
def test_people_in_a_hiring_sentence_is_still_germany_only(sentence):
    assert geo.places_of("Remote", "AI Engineer", f"Fully remote. {sentence}") == DE


@pytest.mark.parametrize(
    "text",
    [
        "100% remote within Germany\nEU work permit required.",
        "100% remote within Germany\nEuropean citizenship or a valid work permit is required.",
        "Arbeitsort: 100 % remote innerhalb von Deutschland\nÖsterreich-Team wächst",
    ],
)
def test_a_sentence_on_the_next_line_is_not_the_next_country_of_a_list(text):
    assert geo.places_of("Remote", "AI Engineer", text) == DE


def test_a_list_joined_by_a_slash_and_or_is_still_a_list():
    text = "Fully remote within Germany / Austria or Poland"
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


# --- third review of PR 824, and the senior agent's two principles ------------------------
#
# 1. A bar, a bullet or a line break ends the Germany sentence, as before HIR-892. What comes
#    after one is never the next country of a list; a list is names joined inside one sentence
#    by a comma, a slash, "or" or "and".
# 2. A company word blocks only the bare English "… in Germany", which can describe a company.
#    "Within Germany", "anywhere in Germany" and the German wordings are about the work.

THIRD_REVIEW = [
    "Remote within Germany | EU work permit required",
    "Remote within Germany • EU work permit required",
    "Homeoffice ist in unserem Unternehmen deutschlandweit möglich.",
    "Remote-Arbeit ist in unserer Firma bundesweit möglich.",
]


@pytest.mark.parametrize("sentence", THIRD_REVIEW)
def test_the_third_reviews_wordings_are_germany_only(sentence):
    assert geo.germany_only_remote("AI Engineer", sentence)
    assert geo.places_of("Remote", "AI Engineer", sentence) == DE


@pytest.mark.parametrize(
    "text",
    [
        "Location: Remote within Germany | EU citizens only",
        "Berlin | Remote within Germany | European work permit required",
        "Mobiles Arbeiten ist bei unserem Unternehmen innerhalb Deutschlands möglich.",
        "Remote Business Analyst role within Germany.",
        "Remote Business Analyst role in Germany.",  # a job title, not a company
        # a bar, a bullet or a line break ends the sentence, as on main
        "Fully remote within Germany | Spain",
        "Fully remote within Germany • Poland",
        "Fully remote within Germany\nSpain",
        "Fully remote within Germany\nand Austria",
        "Fully remote within Germany,\nSpain",
    ],
)
def test_a_rule_beside_a_separator_or_a_company_word_is_germany_only(text):
    assert geo.places_of("Remote", "AI Engineer", text) == DE


@pytest.mark.parametrize(
    "text",
    [
        "We are a remote-first company founded in Germany. Fully remote.",
        "Fully remote. We are a remote-first company with headquarters in Germany.",
        "Fully remote. We are a remote company in Germany.",
        "Fully remote. Wir sind ein Remote-Unternehmen mit Sitz in Deutschland.",
    ],
)
def test_a_company_sentence_is_still_not_germany_only(text):
    assert not geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer | Remote Germany | European team",  # the bar ends the Germany part
        "AI Engineer (Remote, Germany) | EU work permit required",
    ],
)
def test_a_title_part_after_a_bar_that_is_not_just_a_name_is_no_list(title):
    assert geo.places_of("Remote", title, "Build agents.") == DE


# --- fourth review of PR 824: "registered" is about the person, not the company -----------


@pytest.mark.parametrize(
    "text",
    [
        "Remote work: a registered address in Germany is required.",
        "Fully remote, as long as you are registered in Germany.",
        "This is a remote role; you must be registered in Germany.",
        "Remote position for employees registered in Germany.",
        "Remote; you need to be established in Germany.",
        "We are hiring 2 people in Germany for this remote role.",
    ],
)
def test_a_person_registered_in_germany_is_germany_only(text):
    assert geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == DE


def test_a_company_registered_in_germany_is_not_germany_only():
    text = "Fully remote. We are a remote-first company registered in Germany."
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


# --- review of PR 858: "start up" spelled with a space is the same company word -----------


def test_start_up_with_a_space_is_a_company_word():
    text = "Fully remote. We are a remote-first start up based in Germany."
    assert geo.places_of("Remote", "AI Engineer", text) == [R]
    text = "We are a remote-friendly start up based in Germany. You will join our Berlin office."
    assert geo.places_of("Berlin", "AI Engineer", text) == ["Berlin"]


# --- HIR-1116: customer/audience "people in Germany" and pay-range clauses ----------------


@pytest.mark.parametrize(
    "location, text",
    [
        (
            "Remote (Europe)",
            f"{EUROPE} We help people in Germany save on energy bills.",
        ),
        (
            "Remote",
            "Fully remote. Our product is loved by people in Germany.",
        ),
        (
            "Remote (Europe)",
            f"{EUROPE} Our app helps 5 million people in Germany.",
        ),
        (
            "Remote (Europe)",
            f"{EUROPE} Trusted by thousands of people in Germany.",
        ),
        (
            "Remote (Europe)",
            f"{EUROPE} We serve 40,000 people in Germany.",
        ),
        (
            "Remote (Europe)",
            f"{EUROPE} We are hiring AI engineers to help people in Germany.",
        ),
        (
            "Remote (Europe)",
            f"{EUROPE} We are hiring engineers to serve 40,000 people in Germany.",
        ),
        (
            "Remote",
            "Fully remote. We don't only hire people in Germany.",
        ),
        (
            "Remote",
            "Fully remote. We are not hiring people in Germany.",
        ),
        (
            "Remote",
            "Fully remote. Not only people in Germany use our app.",
        ),
    ],
)
def test_customer_and_audience_people_in_germany_stay_in_remote_eu(location, text):
    assert not geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of(location, "AI Engineer", text) == [R]


@pytest.mark.parametrize(
    "sentence",
    [
        "For candidates based in Germany, the salary range is 70–90k.",
        "For candidates located in Germany, the base salary is €80,000–€100,000.",
        "For candidates based in Germany: 70.000–90.000 €.",
        "For candidates based in Germany: 70,000–90,000€.",
        "For applicants from Germany, compensation is €80,000–€100,000.",
        "For people based in Germany, the salary range is 70–90k.",
        "The salary range for candidates based in Germany is 70–90k.",
        "We are hiring a Senior Engineer; for candidates based in Germany, the salary range is 70–90k.",
    ],
)
def test_germany_pay_range_sentence_stays_in_remote_eu(sentence):
    text = f"{EUROPE} {sentence}"
    assert not geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote (Europe)", "AI Engineer", text) == [R]


@pytest.mark.parametrize(
    "sentence",
    [
        "We can only hire people from Germany.",
        "This role is open to people from Germany.",
        "We only employ people in Germany.",
        "We are looking for candidates based in Germany.",
        "This role is open for candidates located in Germany only.",
        "We are hiring 2 people in Germany for this remote role.",
        "We are hiring 2–3 people in Germany.",
        "We are recruiting people from Germany.",
        "We are looking for people in Germany.",
        "Only people in Germany may apply.",
        "People in Germany only.",
        "We are looking for candidates based in Germany, with a salary range of 70–90k.",
        "We are looking for a candidate based in Germany, with a salary range of 70–90k.",
        "We are looking for an applicant from Germany (salary 80k).",
        "This role is open for candidates located in Germany only, salary 70–90k.",
        "For candidates based in Germany only, the salary range is 70–90k.",
        "We help people in Germany save on energy bills, and this role is 100% remote within Germany.",
    ],
)
def test_hiring_rules_for_people_and_candidates_in_germany_stay_germany_only(sentence):
    text = f"Fully remote. {sentence}"
    assert geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == DE


# --- HIR-1122: country lists in job titles ------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer (Remote) - Germany / Spain",
        "AI Engineer - Germany | Poland",
        "AI Engineer (Remote) (Germany) (Spain)",
        "AI Engineer - Remote (Spain / Germany)",
        "AI Engineer - Germany, Spain",
        "AI Engineer (Remote) - Germany / Austria / Switzerland",
        "AI Engineer - Deutschland / Österreich",
        "AI Engineer (Germany) (France)",
        "AI Engineer (Remote, Germany) (Remote, Spain)",
        "AI Engineer - Germany | Remote, Poland",
        "AI Engineer (Remote) - Germany / the Netherlands",
    ],
)
def test_hir1122_title_country_list_with_germany_gives_remote_eu(title):
    assert not geo.germany_only_remote(title, "Build agents.")
    assert geo.places_of("Remote", title, "Build agents.") == [R]


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer (Remote, Germany) - UK market",
        "AI Engineer | Remote Germany | European team",
        "AI Engineer (Remote, Germany) | EU work permit required",
        "AI Engineer - Germany | Remote",
        "AI Engineer (Remote, Germany) | US timezone",
        "AI Engineer (Remote, Germany) | UK office",
        "AI Engineer (Remote, Germany) | EU citizens only",
    ],
)
def test_hir1122_title_with_non_country_clause_stays_germany_only(title):
    assert geo.germany_only_remote(title, "Build agents.")
    assert geo.places_of("Remote", title, "Build agents.") == DE


def test_hir1122_job_text_separator_still_ends_germany_sentence():
    text = "Remote within Germany | EU work permit required"
    assert geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == DE


# --- HIR-1123: trips and time-limited stays abroad in the same sentence -------------------


@pytest.mark.parametrize(
    "text",
    [
        "100% remote within Germany, with occasional travel to our Berlin office.",
        "100% remote within Germany, with up to 30 days a year from abroad.",
        "100% remote innerhalb Deutschlands, bis zu 20 Arbeitstage im Ausland.",
        "100% remote within Germany, with occasional travel to Munich.",
        "100% remote innerhalb Deutschlands, mit gelegentlichen Reisen ins Berliner Büro.",
        "100% remote within Germany, with up to 4 weeks per year working from abroad.",
        "100% remote within Germany, with up to 2 months per year abroad.",
        "100% remote within Germany, with remote work abroad for up to 30 days a year.",
        "100% remote within Germany (up to 30 working days/year abroad).",
        "100% remote innerhalb Deutschlands, bis zu 30 Tage pro Jahr im EU-Ausland.",
        "100% remote innerhalb Deutschlands, bis zu 20 Arbeitstagen im europäischen Ausland.",
        "100% remote innerhalb Deutschlands, Workation im EU-Ausland (bis zu 30 Tage im Jahr).",
        "100% remote within Germany, with up to 30 days a year from abroad, plus 30 days vacation.",
        "100% remote within Germany, with remote work abroad for up to 30 days a year, plus 30 days paid vacation.",
        "100% remote innerhalb Deutschlands, Workation im EU-Ausland (bis zu 30 Tage im Jahr), 30 Tage Urlaub.",
    ],
)
def test_hir1123_trip_or_limited_stay_abroad_stays_germany_only(text):
    assert geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == DE


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote. Reisebereitschaft innerhalb Deutschlands.",
        "Remote, with travel within Germany.",
        "100% remote within Germany, or from abroad.",
        "100% remote within Germany, with travel across Europe.",
        "Remote mit Reisebereitschaft innerhalb Deutschlands.",
        "100% remote innerhalb Deutschlands oder aus dem Ausland.",
        "100% remote innerhalb Deutschlands oder im EU-Ausland.",
        "100% remote within Germany, 30 days of vacation, or from abroad.",
        "100% remote within Germany, or from abroad (30 days vacation).",
        "100% remote within Germany, or from abroad (30 days paid vacation).",
        "100% remote within Germany, or from abroad (30 days annual leave).",
        "100% remote within Germany, or from abroad (30 Tage bezahlter Urlaub).",
        "100% remote within Germany, or from abroad (30 days/year vacation).",
        "100% remote within Germany, or from abroad (30 days per year paid time off).",
        "100% remote within Germany, after 6 months you can work from abroad.",
        "100% remote innerhalb Deutschlands, nach 6 Monaten auch aus dem Ausland.",
        "100% remote within Germany, after the first 6 months you can work from abroad.",
        "100% remote within Germany, 5 days a week from abroad.",
        "100% remote within Germany, with up to 30 days a year from abroad, or based in Spain.",
        "100% remote within Germany, with travel to Austria.",
    ],
)
def test_hir1123_open_abroad_or_eu_travel_or_travel_only_stays_remote_eu(text):
    assert not geo.germany_only_remote("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == [R]

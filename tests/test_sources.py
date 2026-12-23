import json
from pathlib import Path

import html

from app.html_text import clean_posting_text, html_to_text, looks_like_markup
from app.ingest import in_scope_title
from app.sources import arbeitnow, ashby, greenhouse, lever, startup_jobs

FIX = Path(__file__).parent / "fixtures" / "feeds"


def load(name):
    return json.loads((FIX / name).read_text())


# --- html_to_text ---------------------------------------------------------------


def test_html_to_text_keeps_structure_and_drops_scripts():
    s = "<h3>Req</h3><ul><li>Python</li><li>RAG &amp; LLMs</li></ul><script>x()</script><p>Done</p>"
    assert html_to_text(s) == "Req\n\n- Python\n\n- RAG & LLMs\n\nDone"


def test_html_to_text_passes_plain_text_through():
    assert html_to_text("a  b\n\n\n\nc &amp; d") == "a b\n\nc & d"


# The shape job 1679 was stored in (HIR-420): a posting's markup, inline styles and all.
MARKUP = (
    '<div><p><span style="font-size: 12pt; font-family: helvetica, arial, sans-serif;">'
    "Build RAG &amp; agent systems&nbsp;in Berlin.</span></p><ul><li>Python</li>"
    "<li>LLM evaluation</li></ul><script>alert(1)</script><style>p{color:red}</style></div>"
)
AS_TEXT = "Build RAG & agent systems\xa0in Berlin.\n\n- Python\n\n- LLM evaluation"


def test_markup_whose_tags_arrive_escaped_is_parsed_not_just_unescaped():
    """`&lt;p&gt;` has no `<` in it, so it used to be unescaped once and stored with every
    tag, `&amp;` and `&nbsp;` showing (HIR-420)."""
    assert "<" not in html.escape(MARKUP)
    assert html_to_text(html.escape(MARKUP)) == AS_TEXT


def test_clean_posting_text_turns_markup_into_text_and_drops_script_and_style():
    out = clean_posting_text(MARKUP)
    assert out == AS_TEXT
    assert (
        "<" not in out and "alert" not in out and "color:red" not in out and "font-size" not in out
    )
    assert clean_posting_text(html.escape(MARKUP)) == AS_TEXT
    assert (
        clean_posting_text("<div>" + html.escape(MARKUP) + "</div>") == AS_TEXT
    )  # escaped inside markup
    assert clean_posting_text(out) == out  # and is done


def test_clean_posting_text_leaves_plain_text_alone():
    for plain in (
        "Experience < 3 years is fine, > 5 is senior.\n\n\n\nSpaces   stay.",
        "You know List<String> and Map<K, V>. Apply to <your recruiter>.",
        "We render one <br> per line in our editor.",
        "R&D &amp; more",
    ):
        assert not looks_like_markup(plain)
        assert clean_posting_text(plain) == plain


# --- adapters -------------------------------------------------------------------


def test_greenhouse_parse_unescapes_content_and_skips_empty():
    ps = greenhouse.parse(load("greenhouse.json"))
    assert [p.source_job_id for p in ps] == ["5390795008", "1", "2"]  # id 3 has no content
    p = ps[0]
    assert p.source == "greenhouse" and p.company == "Acme" and p.location_raw == "Berlin, Germany"
    assert "agent architectures" in p.description_text and "<" not in p.description_text
    assert p.posted_at == "2026-08-01T10:00:00-04:00"
    assert greenhouse.parse(load("greenhouse.json"), company="Override")[0].company == "Override"


def test_lever_parse_joins_description_and_lists():
    [p] = lever.parse(load("lever.json"), company="Acme")
    assert p.source == "lever" and p.title == "AI Engineer (m/w/d)" and p.location_raw == "Berlin"
    for s in (
        "We build agents.",
        "Requirements",
        "- Python",
        "- LangGraph or similar",
        "Nice to have",
        "- Kubernetes",
    ):
        assert s in p.description_text
    assert p.posted_at == "2025-10-09T08:53:20Z"


# --- a board's own remote marker (HIR-325) ---------------------------------------


def _elevenlabs():
    return ashby.parse(load("ashby_elevenlabs.json"), company="ElevenLabs")


def test_ashby_remote_posting_listing_countries_reads_as_eu_remote():
    """ElevenLabs' Applied AI Engineer lists ten places, Germany among them, and marks
    remote only in `workplaceType`. The list alone named no tracked city and never said
    "remote", so the posting was dropped."""
    from app.geo import active_place, place_of

    p = _elevenlabs()[0]
    assert p.location_raw == (
        "Remote (United Kingdom, Bulgaria, Dublin, France, Germany, Hungary, "
        "Italy, Netherlands, Poland, Spain)"
    )
    assert place_of(p.location_raw, p.title, p.description_text) == "Remote (EU)"
    assert active_place(p.location_raw, p.title, p.description_text) == "Remote (EU)"
    assert in_scope_title(p.title)


def test_ashby_remote_posting_in_one_non_eu_country_stays_out():
    from app.geo import active_place

    p = _elevenlabs()[1]
    assert p.location_raw == "Remote (United States)"
    assert active_place(p.location_raw, p.title, p.description_text) is None


def _ashby_one(**fields):
    [p] = ashby.parse(
        {"jobs": [{"id": "1", "title": "AI Engineer", "descriptionPlain": "text", **fields}]}
    )
    return p.location_raw


def test_ashby_workplace_type_decides_and_is_remote_is_the_fallback():
    """Boards set `isRemote` on hybrid roles too (ashby_hir289.json), so `workplaceType`
    wins when it is set; `isRemote` is read only when it is absent."""
    assert _ashby_one(location="Germany", workplaceType="Remote") == "Remote (Germany)"
    assert _ashby_one(location="Germany", workplaceType="Hybrid", isRemote=True) == "Germany"
    assert _ashby_one(location="Germany", workplaceType="OnSite", isRemote=False) == "Germany"
    assert _ashby_one(location="Germany", isRemote=True) == "Remote (Germany)"
    assert _ashby_one(location="Germany", workplaceType=None, isRemote=True) == "Remote (Germany)"
    assert _ashby_one(location="Germany") == "Germany"
    assert _ashby_one(location=None, workplaceType="Remote") == "Remote"


def test_ashby_remote_posting_naming_a_tracked_city_is_left_as_it_was():
    """A city match wins over remote, so the marker changes nothing there: the remote
    posting that lists Paris first and Berlin second (HIR-268) still reads as Berlin."""
    [job] = load("ashby_second_office.json")["jobs"]
    assert job["workplaceType"] == "Remote"
    [p] = ashby.parse({"jobs": [job]})
    assert (
        p.location_raw.startswith("Paris, France; Berlin, Germany")
        and "Remote" not in p.location_raw
    )


def test_lever_remote_marker_is_read():
    """Lever has the same shape as Ashby: `workplaceType` beside the location."""
    from app.geo import place_of

    [job] = load("lever.json")
    job = {**job, "categories": {"location": "Germany"}}
    assert lever.parse([job])[0].location_raw == "Germany"
    [p] = lever.parse([{**job, "workplaceType": "remote"}])
    assert p.location_raw == "Remote (Germany)" and place_of(p.location_raw) == "Remote (EU)"
    assert lever.parse([{**job, "workplaceType": "hybrid"}])[0].location_raw == "Germany"
    [p] = lever.parse([{**job, "workplaceType": "remote", "categories": {"location": "Toronto"}}])
    assert p.location_raw == "Remote (Toronto)" and place_of(p.location_raw) is None


def test_remote_location_rules():
    from app.geo import place_of, remote_location

    # Already says remote, or names a tracked city: unchanged.
    assert remote_location("Remote - US") == "Remote - US"
    assert remote_location("Berlin; Paris") == "Berlin; Paris"
    assert remote_location(None) == remote_location("  ") == "Remote"
    # One segment whatever separators the names used, so the region rule sees all of it.
    assert remote_location("US / Germany") == "Remote (US, Germany)"
    assert place_of(remote_location("US / Germany")) == "Remote (EU)"
    assert place_of(remote_location("EMEA")) == "Remote (EU)"
    # Other EU countries without Germany or an EU-wide region: tied to those countries.
    assert place_of(remote_location("France; Spain")) is None
    assert place_of(remote_location("United Kingdom")) is None


def test_ashby_parse_prefers_plain_description():
    [p] = ashby.parse(load("ashby.json"), company="Acme")
    assert p.source == "ashby" and p.location_raw == "San Francisco"
    assert p.description_text == "Requirements:\n- Python\n- RAG"


def test_ashby_keeps_every_office_so_a_second_office_in_berlin_counts():
    """HIR-268: Qonto's posting lists Paris first and Berlin second. Keeping only the first
    office dropped it as Paris."""
    from app.geo import active_place

    [p] = ashby.parse(load("ashby_second_office.json"), company="Qonto")
    assert p.title == "Senior Android Engineer - AI Agents"
    assert p.location_raw == (
        "Paris, France; Berlin, Germany; Milan, Italy; Lisbon, Portugal; "
        "Barcelona, Spain; Belgrade, Serbia"
    )
    assert active_place(p.location_raw, p.title, p.description_text) == "Berlin"


def test_ashby_office_list_skips_blanks_and_repeats():
    job = {
        "id": "1",
        "title": "AI Engineer",
        "descriptionPlain": "text",
        "location": " Berlin ",
        "secondaryLocations": [{"location": "Berlin"}, {"location": ""}, {"address": {}}, "Munich"],
    }
    [p] = ashby.parse({"jobs": [job]})
    assert p.location_raw == "Berlin"
    [p] = ashby.parse({"jobs": [{**job, "location": None, "secondaryLocations": None}]})
    assert p.location_raw is None


def _hir289(title):
    """One real posting from the boards as fetched on 2026-11-13 (HIR-289)."""
    [job] = [j for j in load("ashby_hir289.json")["jobs"] if j["title"].strip() == title]
    [p] = ashby.parse({"jobs": [job]})
    return p


def test_ashby_reads_the_city_from_the_address_when_the_office_name_lacks_it():
    """Mercor names its office "Mercor HQ, 181 Fremont Street"; only the address says San
    Francisco. Reading the name alone dropped the posting as no tracked city."""
    from app.geo import place_of

    p = _hir289("Ops Recruiter")
    assert p.location_raw == "Mercor HQ, 181 Fremont Street; San Francisco"
    assert place_of(p.location_raw) == "San Francisco"


def test_ashby_address_city_remote_is_not_a_remote_signal():
    """Plaid's "London Office" carries "Remote" as its address city; that is not a remote
    posting a Berlin resident can take. It was left out until London launched (HIR-252), and
    now files under London, never under Remote (EU)."""
    from app.geo import place_of

    p = _hir289("Technical Support Engineer")
    assert p.location_raw == "London Office"
    assert place_of(p.location_raw, p.title, p.description_text) == "London"


def test_ashby_address_city_already_in_the_name_is_not_repeated():
    # openai writes "Munich, Germany" with address city "Munich".
    p = _hir289("Applied AI Engineering Manager, Startups | Core")
    assert p.location_raw == "London, UK; Munich, Germany; Paris, France"


def test_ashby_country_only_office_gets_its_city_from_the_address():
    """jupus names some offices by country alone ("Czech Republic"); the address names the
    city. The same shape is what /check-url met on 2026-10-17, when a jupus posting
    listed only "Germany" and read as no tracked city."""
    p = _hir289("Senior Applied AI Engineer")
    assert p.location_raw.split("; ")[:6] == [
        "Cologne",
        "Czech Republic",
        "Prague",
        "United Kingdom",
        "Manchester",
        "Berlin",
    ]


def test_arbeitnow_parse_and_pagination():
    payload = load("arbeitnow.json")
    ps = arbeitnow.parse(payload)
    assert [p.company for p in ps] == ["logen.ai", "We Love X GmbH"]
    assert ps[0].source_job_id == "ai-agent-architect-berlin-123"
    assert "- Experience with APIs and backend systems" in ps[0].description_text
    assert ps[0].posted_at == "2025-10-09T08:53:20Z"
    assert arbeitnow.next_url(payload) == "https://www.arbeitnow.com/api/job-board-api?page=2"


def test_startup_jobs_parse_reads_nested_company_and_location():
    payload = load("startup_jobs.json")
    first, second = startup_jobs.parse(payload)
    assert first.source_job_id == "10479227"
    assert first.company == "bei Buddybrand"
    assert first.location_raw == "Berlin"
    # The API appends its own attribution params to every job url; we keep them as served.
    assert first.url == (
        "https://startup.jobs/junior-influencer-creator-marketing-manager-m-w-d-bei-buddybrand-10479227"
        "?utm_source=startup-jobs-key1&utm_medium=api"
    )
    assert first.posted_at == "2026-10-15T10:51:25Z"
    assert "WAS DU BEI UNS MACHST" in first.description_text
    assert "<li>" not in first.description_text
    assert second.company == "Databricks" and second.location_raw == "Munich"


def test_startup_jobs_next_url_advances_on_the_last_id():
    payload = load("startup_jobs.json")
    url = "https://api.startup.jobs/v1/jobs?search=AI+engineer&country=DE"
    # next_cursor repeats the id of the last job in the page.
    assert payload["next_cursor"] == 10483131
    nxt = startup_jobs.next_url(payload, url)
    assert nxt == url + "&starting_after=10483131"
    # A second page replaces the cursor rather than appending another one.
    assert startup_jobs.next_url(payload, nxt) == nxt


def test_startup_jobs_next_url_stops_when_has_more_is_false():
    payload = load("startup_jobs.json")
    assert startup_jobs.next_url({**payload, "has_more": False}, "https://x/?a=1") is None
    assert startup_jobs.next_url({**payload, "next_cursor": None}, "https://x/?a=1") is None


def test_startup_jobs_fetch_requires_key(monkeypatch):
    monkeypatch.delenv("STARTUP_JOBS_API_KEY", raising=False)
    import pytest

    with pytest.raises(RuntimeError, match="STARTUP_JOBS_API_KEY"):
        startup_jobs.fetch("ai")


# --- arbeitsagentur (fixtures trimmed from a live call, plus one hand-made empty) --


def test_arbeitsagentur_listings_keep_only_rows_with_a_reference_number():
    from app.sources import arbeitsagentur

    ls = arbeitsagentur.listings(load("arbeitsagentur_search.json"))
    assert [l["refnr"] for l in ls] == ["12336-a26f1192j0456062-S", "12265-PARTNER99-S"]
    assert (
        arbeitsagentur.listings({}) == [] and arbeitsagentur.listings({"ergebnisliste": None}) == []
    )
    # The older v4 shape still reads.
    assert arbeitsagentur.listings({"stellenangebote": [{"refnr": "R-1"}]})[0]["refnr"] == "R-1"


def test_arbeitsagentur_parse_takes_location_from_the_search_result():
    from app.sources import arbeitsagentur

    listing = arbeitsagentur.listings(load("arbeitsagentur_search.json"))[0]
    p = arbeitsagentur.parse(listing, load("arbeitsagentur_details.json")[listing["refnr"]])
    assert p.source == "arbeitsagentur" and p.source_job_id == "12336-a26f1192j0456062-S"
    assert p.url == "https://www.arbeitsagentur.de/jobsuche/jobdetail/12336-a26f1192j0456062-S"
    assert p.title == "AI Engineer (m/d/w)" and p.company == "EXXETA AG"
    # The Berlin search matched Berlin, so it comes first; the details' Leipzig follows (HIR-518).
    assert p.location_raw == "Berlin; Leipzig"
    assert p.posted_at == "2026-10-14"
    assert p.description_text.startswith("**AI Engineer**")


NINE = [
    "Berlin",
    "Düsseldorf",
    "Frankfurt am Main",
    "Hamburg",
    "Hannover",
    "Köln",
    "Mannheim",
    "München",
    "Stuttgart",
]


def _lok(*cities):
    return [{"adresse": {"ort": c, "land": "DEUTSCHLAND"}} for c in cities]


def test_arbeitsagentur_keeps_every_place_in_the_boards_place_list():
    """Deloitte's job 132 names nine places; all reach the location, Berlin first (HIR-518)."""
    from app import geo
    from app.sources import arbeitsagentur

    listing = {
        "refnr": "15794-471558_50428-1-S",
        "stellenangebotsTitel": "Consultant AI Engineering",
        "firma": "Deloitte",
        "stellenlokationen": _lok("Berlin"),
    }
    p = arbeitsagentur.parse(
        listing,
        {"stellenangebotsBeschreibung": "Python", "stellenlokationen": _lok(*reversed(NINE))},
    )
    assert p.location_raw.split("; ")[0] == "Berlin"
    assert sorted(p.location_raw.split("; ")) == sorted(NINE)
    assert geo.places_of(p.location_raw) == ["Berlin", "Hamburg", "Frankfurt", "Munich"]
    assert geo.place_of(p.location_raw) == "Berlin"


def test_arbeitsagentur_reads_the_standorte_line_when_the_place_list_names_one_city():
    from app import geo
    from app.sources import arbeitsagentur

    text = (
        "Consultant Data Science & ML Engineering\n\n**Standorte:** Berlin, Düsseldorf, Frankfurt, "
        "Hamburg, Hannover, Köln, Mannheim, München und Stuttgart\n\nDein Profil: Python"
    )
    p = arbeitsagentur.parse(
        {"refnr": "R", "stellenangebotsTitel": "Consultant", "stellenlokationen": _lok("Berlin")},
        {"stellenangebotsBeschreibung": text, "stellenlokationen": _lok("Berlin")},
    )
    assert geo.places_of(p.location_raw) == ["Berlin", "Hamburg", "Frankfurt", "Munich"]
    # The places on the line after the label count too.
    assert arbeitsagentur.standorte("Standorte:\n\nHamburg / München\nMehr") == [
        "Hamburg",
        "München",
    ]
    assert arbeitsagentur.standorte("Standort: Hamburg") == ["Hamburg"]
    assert arbeitsagentur.standorte("Wir haben viele Standorte in Europa.") == []
    assert arbeitsagentur.standorte("Standort: " + "x" * 400) == []
    assert arbeitsagentur.standorte(None) == []


def test_arbeitsagentur_three_city_posting_still_gets_its_three_cities():
    """Deloitte's job 341 (Berlin, Frankfurt, Munich) is unchanged."""
    from app import geo
    from app.sources import arbeitsagentur

    p = arbeitsagentur.parse(
        {
            "refnr": "R",
            "stellenangebotsTitel": "AI Engineer",
            "stellenlokationen": _lok("München", "Berlin", "Frankfurt am Main"),
        },
        {"stellenangebotsBeschreibung": "Python"},
    )
    assert p.location_raw == "München; Berlin; Frankfurt am Main"
    assert geo.places_of(p.location_raw) == ["Berlin", "Frankfurt", "Munich"]


def test_arbeitsagentur_one_city_posting_gets_exactly_that_city():
    from app import geo
    from app.sources import arbeitsagentur

    p = arbeitsagentur.parse(
        {"refnr": "R", "stellenangebotsTitel": "AI Engineer", "stellenlokationen": _lok("Hamburg")},
        {
            "stellenangebotsBeschreibung": "Python. Standort: Hamburg",
            "stellenlokationen": _lok("Hamburg"),
        },
    )
    assert p.location_raw == "Hamburg"
    assert geo.places_of(p.location_raw) == ["Hamburg"]


def test_arbeitsagentur_parse_falls_back_to_details_and_v4_fields():
    from app.sources import arbeitsagentur

    d = {
        "stellenangebotsBeschreibung": "Python",
        "stellenangebotsTitel": "AI Engineer",
        "firma": "D GmbH",
        "stellenlokationen": [{"adresse": {"ort": "Munich"}}],
        "datumErsteVeroeffentlichung": "2026-10-01",
    }
    p = arbeitsagentur.parse({"refnr": "R"}, d)
    assert (p.title, p.company, p.location_raw, p.posted_at) == (
        "AI Engineer",
        "D GmbH",
        "Munich",
        "2026-10-01",
    )
    v4 = {
        "refnr": "R",
        "titel": "ML Engineer",
        "arbeitgeber": "V4 AG",
        "arbeitsort": {"ort": "Berlin"},
        "aktuelleVeroeffentlichungsdatum": "2026-09-30",
    }
    p = arbeitsagentur.parse(v4, {"stellenangebotsBeschreibung": "x"})
    assert (p.title, p.company, p.location_raw, p.posted_at) == (
        "ML Engineer",
        "V4 AG",
        "Berlin",
        "2026-09-30",
    )


def test_arbeitsagentur_parse_skips_postings_without_description():
    from app.sources import arbeitsagentur

    listing = arbeitsagentur.listings(load("arbeitsagentur_search.json"))[1]
    assert (
        arbeitsagentur.parse(listing, load("arbeitsagentur_details.json")[listing["refnr"]]) is None
    )


def test_arbeitsagentur_has_next_stops_at_total_or_empty_page():
    from app.sources import arbeitsagentur

    payload = load("arbeitsagentur_search.json")
    assert arbeitsagentur.has_next(payload)  # 1*2 < 3
    assert not arbeitsagentur.has_next({**payload, "page": 2})  # 2*2 >= 3
    assert not arbeitsagentur.has_next({**payload, "ergebnisliste": []})  # empty page
    assert not arbeitsagentur.has_next({"ergebnisliste": payload["ergebnisliste"]})  # no counts


def test_arbeitsagentur_urls():
    from app.sources import arbeitsagentur

    assert arbeitsagentur.details_url("10001-1001234567-S").endswith(
        "/pc/v4/jobdetails/MTAwMDEtMTAwMTIzNDU2Ny1T"
    )
    u = arbeitsagentur.search_url("AI Engineer", "Berlin", 25, 30, page=2, size=50)
    assert "/pc/v6/jobs?" in u
    assert "was=AI+Engineer" in u and "wo=Berlin" in u and "umkreis=25" in u
    assert "veroeffentlichtseit=30" in u and "page=2" in u and "angebotsart=1" in u


def test_arbeitsagentur_fetch_pages_and_calls_details(monkeypatch):
    from app.sources import arbeitsagentur

    search, details = load("arbeitsagentur_search.json"), load("arbeitsagentur_details.json")
    calls = []

    def fake_fetch_json(url, headers=None, timeout=30):
        calls.append(url)
        assert headers == {"X-API-Key": "jobboerse-jobsuche"}
        if "/jobdetails/" in url:
            for refnr, d in details.items():
                if url == arbeitsagentur.details_url(refnr):
                    return d
            raise AssertionError(url)
        return search if "page=1" in url else {**search, "page": 2, "ergebnisliste": []}

    monkeypatch.setattr(arbeitsagentur, "fetch_json", fake_fetch_json)
    ps = arbeitsagentur.fetch("AI Engineer", max_pages=5)
    assert [p.source_job_id for p in ps] == ["12336-a26f1192j0456062-S"]
    assert (
        sum("/pc/v6/jobs?" in c for c in calls) == 2
        and sum("/jobdetails/" in c for c in calls) == 2
    )


def test_arbeitsagentur_listing_title_reads_both_shapes():
    from app.sources import arbeitsagentur

    assert arbeitsagentur.listing_title({"stellenangebotsTitel": " AI Engineer "}) == "AI Engineer"
    assert arbeitsagentur.listing_title({"titel": "ML Engineer"}) == "ML Engineer"  # v4
    assert arbeitsagentur.listing_title({}) is None
    assert arbeitsagentur.listing_title({"stellenangebotsTitel": "   "}) is None


def test_arbeitsagentur_wanted_keeps_untitled_and_unfiltered_results():
    from app.sources import arbeitsagentur

    sales = {"stellenangebotsTitel": "Vertriebsmitarbeiter KI-Lösungen"}
    assert arbeitsagentur.wanted(sales, None) is True  # no filter: everything
    assert arbeitsagentur.wanted(sales, in_scope_title) is False
    assert arbeitsagentur.wanted({"stellenangebotsTitel": "AI Engineer"}, in_scope_title) is True
    assert arbeitsagentur.wanted({"refnr": "R"}, in_scope_title) is True  # no title to judge


def test_arbeitsagentur_fetch_skips_details_for_out_of_scope_titles(monkeypatch):
    from app.sources import arbeitsagentur

    search = {
        "ergebnisliste": [
            {"referenznummer": "A", "stellenangebotsTitel": "AI Engineer (m/w/d)"},
            {"referenznummer": "B", "stellenangebotsTitel": "Vertriebsmitarbeiter KI-Lösungen"},
            {"referenznummer": "C"},  # no title in the search result
        ],
        "maxErgebnisse": 3,
        "page": 1,
        "size": 50,
    }
    details = {
        "A": {"stellenangebotsBeschreibung": "Python, RAG"},
        "C": {"stellenangebotsBeschreibung": "Python", "stellenangebotsTitel": "ML Engineer"},
    }
    calls = []

    def fake_fetch_json(url, headers=None, timeout=30):
        calls.append(url)
        if "/jobdetails/" in url:
            for refnr, d in details.items():
                if url == arbeitsagentur.details_url(refnr):
                    return d
            raise AssertionError(f"details fetched for a dropped title: {url}")
        return search

    monkeypatch.setattr(arbeitsagentur, "fetch_json", fake_fetch_json)
    ps = arbeitsagentur.fetch("AI Engineer", max_pages=1, title_filter=in_scope_title)
    assert [p.source_job_id for p in ps] == ["A", "C"]
    assert sum("/jobdetails/" in c for c in calls) == 2  # B never fetched


def test_poll_passes_the_title_filter_to_arbeitsagentur(monkeypatch):
    from app import poll
    from app.sources import arbeitsagentur

    got = {}

    def fake_fetch(*args, **kwargs):
        got.update(kwargs)
        return []

    monkeypatch.setattr(arbeitsagentur, "fetch", fake_fetch)
    poll.fetch_feed({"type": "arbeitsagentur", "search": "AI Engineer"})
    assert got["title_filter"] is in_scope_title


# --- jsearch (jsearch_recorded.json is a real response; the degenerate records a real
#     response does not contain are made from it in the test, HIR-41) ---------------


def test_jsearch_parse_reads_a_recorded_response():
    from app.sources import jsearch

    ps = jsearch.parse(load("jsearch_recorded.json"))
    sumup = [p for p in ps if p.company == "SumUp"]
    assert len(sumup) == 1
    assert sumup[0].title == "AI / Machine Learning Engineer II | Mitte, DE"
    assert sumup[0].source_job_id == "oh0HsA4eZrv-OO8wAAAAAA=="
    assert sumup[0].location_raw == "Berlin"
    assert sumup[0].posted_at == "2026-10-28T00:00:00.000Z"
    assert "Global Operations" in sumup[0].description_text


def test_jsearch_parse_drops_aggregator_headline_rows():
    """HIR-96: JobLeads gave the search-result headline as job_title and an unrelated
    firm as employer_name; the recorded response has the same posting from another
    publisher with the right title and company, so dropping it loses nothing."""
    from app.sources import jsearch

    payload = load("jsearch_recorded.json")
    assert any(j["employer_name"] == "Primetime" for j in payload["data"])
    ps = jsearch.parse(payload)
    assert [p.company for p in ps].count("Primetime") == 0
    assert not any("arbeitnow" in p.title for p in ps)
    assert len(ps) == len(payload["data"]) - 1


def test_jsearch_is_headline_fires_on_a_trailing_date_regardless_of_employer():
    """HIR-96: the JobLeads shape. A title ending in the date it was listed is a reliable
    signature on its own, so this needs no employer_name check at all."""
    from app.sources import jsearch

    assert jsearch.is_headline(
        "AI / Machine Learning Engineer II arbeitnow SumUp Berlin, Berlin, Germany · 10/28/2026"
    )
    assert jsearch.is_headline("Voice AI Engineer arbeitnow NAIRON Berlin · 10/18/2026")
    assert jsearch.is_headline("AI Engineer Berlin 2026-10-18", "a real employer")
    assert not jsearch.is_headline("AI / Machine Learning Engineer II | Mitte, DE")
    assert not jsearch.is_headline("Machine Learning Engineer • Full Time • Berlin • Hybrid")
    assert not jsearch.is_headline("Senior AI Engineer (m/f/d)")
    assert not jsearch.is_headline("Data Scientist 2026 Graduate Programme")


def test_jsearch_is_headline_fires_on_a_wedged_publisher_only_with_a_known_aggregator():
    """HIR-107: the learn4good shape. No trailing date — the board's own name is wedged
    between the real title and the real company instead, and that alone is not reliable
    (a real title could mention the board), so it only counts together with employer_name
    matching a known aggregator identity."""
    from app.sources import jsearch

    assert jsearch.is_headline("AI/ML Engineer arbeitnow Melotech", "Primetime")
    assert jsearch.is_headline(
        "AI Application Engineer – AI Products (LLM & RAG) arbeitnow Machine Learning Reply",
        "Primetime",
    )
    # The real postings these two duplicate (jobs 12, 59/238) are not themselves headlines.
    assert not jsearch.is_headline("AI/ML Engineer", "Melotech")
    assert not jsearch.is_headline(
        "AI Application Engineer – AI Products (LLM & RAG)", "Machine Learning Reply"
    )
    # The marker alone — "arbeitnow" wedged in the title — never drops a real posting.
    assert not jsearch.is_headline(
        "Backend Engineer who has worked with the arbeitnow board before", "RealCo GmbH"
    )
    assert not jsearch.is_headline("AI/ML Engineer arbeitnow Melotech", "Melotech")
    assert not jsearch.is_headline("AI/ML Engineer arbeitnow Melotech")  # no employer_name at all
    # A known aggregator alone, with no wedge, never drops a real posting either.
    assert not jsearch.is_headline("AI Engineer", "Primetime")


def test_jsearch_parse_drops_learn4good_wedge_rows():
    """HIR-107: learn4good's shape has no trailing date, so it needs the separate wedge +
    known-aggregator-employer check; the fixture's third record proves that check does not
    drop a real posting merely for mentioning the arbeitnow board."""
    from app.sources import jsearch

    payload = load("jsearch_learn4good.json")
    ps = jsearch.parse(payload)
    assert [p.company for p in ps] == ["RealCo GmbH"]
    assert "arbeitnow" in ps[0].title


def test_jsearch_location_drops_the_job_board_ending_and_keeps_the_place():
    """HIR-300: Google's location text ends in "• über <board>" ("via" on English
    searches). It is cut off before storing; every posting of the recorded answer still
    lands in the same place as with the ending left on."""
    from app import geo
    from app.sources import jsearch

    payload = load("jsearch_recorded.json")
    assert any("über" in (j.get("job_location") or "") for j in payload["data"])
    ps = jsearch.parse(payload)
    assert len(ps) == 9
    for p in ps:
        assert "•" not in (p.location_raw or "") and "über" not in (p.location_raw or "")
    # Placement as it was with the ending still stored, checked before the change.
    before = {j["job_id"]: (j.get("job_city") or j["job_location"]) for j in payload["data"]}
    for p, j in zip(ps, [j for j in payload["data"] if j["employer_name"] != "Primetime"]):
        old = jsearch._named(before[j["job_id"]], j)
        if j.get("job_is_remote") is True:
            old = "; ".join(x for x in (old, "Remote") if x)
        args = (p.title, p.description_text, p.url)
        assert geo.places_of(p.location_raw, *args) == geo.places_of(old, *args)
        assert geo.is_remote_eu(p.location_raw, *args[:2]) == geo.is_remote_eu(old, *args[:2])

    assert jsearch._without_publisher("Berlin     •  über LinkedIn") == "Berlin"
    assert jsearch._without_publisher("Beliebiger Ort   •  über XING") == "Beliebiger Ort"
    assert jsearch._without_publisher("New York, NY • via LinkedIn") == "New York, NY"
    assert jsearch._without_publisher("Boston, MA") == "Boston, MA"
    assert jsearch._without_publisher("Viareggio") == "Viareggio"
    assert jsearch._without_publisher(None) is None


def test_jsearch_beliebiger_ort_treated_like_anywhere_when_not_flagged_remote():
    """HIR-1180 (793-1): Google's German 'Beliebiger Ort' is the same region-less placeholder
    as 'Anywhere'."""
    from app import geo
    from app.sources import jsearch

    assert jsearch.is_anywhere("Anywhere")
    assert jsearch.is_anywhere("Beliebiger Ort")
    assert jsearch.is_anywhere("  Beliebiger   Ort ")
    assert not jsearch.is_anywhere("Berlin")

    base = _recorded_job()
    text = "Fully remote within Germany."
    de_job = {
        **base,
        "job_city": None,
        "job_location": "Beliebiger Ort • über XING",
        "job_is_remote": False,
        "job_description": text,
    }
    en_job = {
        **de_job,
        "job_location": "Anywhere • via LinkedIn",
    }
    (de_p,) = jsearch.parse({"data": [de_job]})
    (en_p,) = jsearch.parse({"data": [en_job]})
    assert de_p.location_raw is None and en_p.location_raw is None
    assert geo.places_of(de_p.location_raw, de_p.title, de_p.description_text, de_p.url) == list(
        geo.GERMAN_CITIES
    )
    assert geo.places_of(de_p.location_raw, de_p.title, de_p.description_text, de_p.url) == (
        geo.places_of(en_p.location_raw, en_p.title, en_p.description_text, en_p.url)
    )


def _recorded_job(employer="VRG GmbH"):
    """One real posting from the recorded response, as a dict a test may change."""
    return next(
        dict(j) for j in load("jsearch_recorded.json")["data"] if j["employer_name"] == employer
    )


def test_jsearch_parse_maps_fields_and_skips_empty():
    """HIR-41: the odd records a real response never contains (no apply link, no city, no
    date, no description) are each a real recorded posting with that one field taken
    away, so every other field keeps the live shape rather than the documented one."""
    from app.sources import jsearch

    real = _recorded_job()
    (full,) = jsearch.parse({"data": [{**real, "job_title": real["job_title"] + " "}]})
    assert full.source == "jsearch" and full.source_job_id == "sIN54BNcqB79FH2dAAAAAA=="
    assert full.title == "Machine Learning-Engineer (m/w/d)" and full.company == "VRG GmbH"
    # HIR-700: this posting (MICOS, VRG's ERP arm) never names Berlin, the town of the search
    # that found it, so the city is not kept; the same posting naming Berlin keeps it.
    assert full.url.startswith("https://www.simplyhired.de/job/") and full.location_raw is None
    real = {**real, "job_description": real["job_description"] + "\nStandort: Berlin"}
    assert jsearch.parse({"data": [real]})[0].location_raw == "Berlin"
    assert full.posted_at == "2026-10-28T00:00:00.000Z"
    assert "Machine-Learning-Funktionen" in full.description_text
    # No apply link → Google link; no city → location string; no date → None.
    bare = {**real, "job_city": None, "job_posted_at_datetime_utc": None}
    del bare["job_apply_link"]
    (second,) = jsearch.parse({"data": [bare]})
    assert second.url == real["job_google_link"] and second.url.startswith(
        "https://www.google.com/"
    )
    # HIR-300: the location text comes without Google's "• über <board>" ending.
    assert real["job_location"].endswith("über SimplyHired") and second.location_raw == "Berlin"
    assert second.posted_at is None
    for gone in ("job_description", "job_title", "job_id"):
        assert jsearch.parse({"data": [{**real, gone: ""}]}) == []
        assert jsearch.parse({"data": [{k: v for k, v in real.items() if k != gone}]}) == []
    assert jsearch.parse({"status": "ERROR"}) == [] and jsearch.parse([]) == []


def test_jsearch_stable_id_matches_the_recorded_job_uid():
    """HIR-41: a real response carries `job_uid`, which the docs do not list. It is the
    same stable part `stable_id` cuts out of `job_id`, on every recorded posting — so the
    id we store is the provider's own, not a guess at their encoding."""
    from app.sources import jsearch

    data = load("jsearch_recorded.json")["data"]
    assert len(data) == 10
    for j in data:
        assert jsearch.stable_id(j["job_id"]) == j["job_uid"]


def test_jsearch_request_per_host():
    from app.sources import jsearch

    url, headers = jsearch.request("AI engineer in Berlin", "de", "week", 1, 1, "openwebninja", "k")
    assert url.startswith("https://api.openwebninja.com/jsearch/search?") and headers == {
        "x-api-key": "k"
    }
    for part in (
        "query=AI+engineer+in+Berlin",
        "country=de",
        "date_posted=week",
        "page=1",
        "num_pages=1",
    ):
        assert part in url
    url, headers = jsearch.request("x", None, None, 1, 1, "rapidapi", "k")
    # RapidAPI answers /search with 404 "Endpoint '/search' does not exist" (HIR-352).
    assert url.startswith("https://jsearch.p.rapidapi.com/search-v2?") and "country" not in url
    assert headers == {"X-RapidAPI-Key": "k", "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}


def test_jsearch_request_rejects_unknown_host():
    import pytest
    from app.sources import jsearch

    with pytest.raises(ValueError):
        jsearch.request("x", None, None, 1, 1, "openai", "k")


def test_jsearch_fetch_needs_a_key_and_makes_one_call(monkeypatch):
    import pytest
    from app.sources import jsearch

    monkeypatch.delenv("JSEARCH_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        jsearch.fetch("AI engineer in Berlin")
    calls = []
    monkeypatch.setattr(
        jsearch,
        "fetch_json",
        lambda url, headers=None, timeout=30: calls.append(url) or load("jsearch_recorded.json"),
    )
    monkeypatch.setenv("JSEARCH_API_KEY", "k")
    # 10 recorded postings, one of them an aggregator headline that parse drops.
    assert len(jsearch.fetch("AI engineer in Berlin")) == 9 and len(calls) == 1


# Two ids JSearch returned for the same StepStone posting on two calls (live, 2026-10-18).
JSEARCH_IDS_SAME_POSTING = (
    "OXF1enQyQ2NBc3JrX1hWS0FBQUFBQT09OkVzd0JDb3dCUVVwcFZEUjBTV1o1YldwR2JEZExaekI2ZFRCdGFqRm1NMlV6T1VsMWQxTXRjRVZQV1Vzd1FsVlRlRU5ETlhCNFkwWlJZamcwY1VkT2FHZFlhM0pMWjJsblIwcFhkV3MwYUU1RVJISlVRMnhUU1RKclExRkhPVUo0WldaSGVtbDVjM3AzU25Zd1JrNXZOazlEUWxBeFIwWkRaa1EzWmtwbVJsWjJSRTlHTjA1a2IxUnlaMmhQT1hkYWNHb1NGMGxSVUZaaGNTMXZTSEpwWlRWT2IxQnJjV2xWYlVGbkdpSkJSSE55T1daU1JtYzBaMlpsTkZsbWRrNXJORjlGWm10bFVqWnhZM3BFTkZCUg",
    "OXF1enQyQ2NBc3JrX1hWS0FBQUFBQT09OkVzd0JDb3dCUVVwcFZEUjBTVzlNT1VReVRrWldjMk5aU25Ga016WnFlVEEwUjJGdVdrcEJja3BMYUdSc01VaHpOakkwWkZkS05XaHBaSE14TUdsTGIyWnZXVWxqY1ZWRlVYWmFTVEZLTWxRM1gycFJZMnh0YzFGdmR6UlpZMGx4VUZOM0xXRnZkR05wVkZWaFNFcHpkbmswUm1aSVREZHhSMkl0UlRWeldYVmZaSEpITFRSWWJEVXhZMVpwTFVwaVZGTVNGelZSU0ZaaGRIbHdTelZ1WlRWT2IxQnVUQzFRYzBFd0dpSkJSSE55T1daUlppMVVNRmR4V25oWUxWQkhWVGh5TmpSd0xWb3hObk5oV0daUg",
)


def test_jsearch_stable_id_drops_the_per_request_token():
    from app.sources import jsearch

    a, b = (jsearch.stable_id(i) for i in JSEARCH_IDS_SAME_POSTING)
    assert a == b == "9quzt2CcAsrk_XVKAAAAAA=="
    for odd in ("abc123==", "not base64!", "", "bm9jb2xvbg=="):  # last decodes to "nocolon"
        assert jsearch.stable_id(odd) == odd


def test_jsearch_parse_uses_the_stable_id():
    from app.sources import jsearch

    payload = {
        "data": [
            {"job_id": i, "job_title": "AI Engineer", "job_description": "x"}
            for i in JSEARCH_IDS_SAME_POSTING
        ]
    }
    assert {p.source_job_id for p in jsearch.parse(payload)} == {"9quzt2CcAsrk_XVKAAAAAA=="}


# --- join (fixtures: trimmed initialState from live pages, 2026-10-19) -----------------
from app.sources import join  # noqa: E402


def test_join_page_state_reads_next_data_and_tolerates_pages_without_it():
    markup = (
        '<html><script id="__NEXT_DATA__" type="application/json">'
        '{"props": {"pageProps": {"initialState": {"job": {"title": "x"}}}}}</script></html>'
    )
    assert join.page_state(markup) == {"job": {"title": "x"}}
    assert join.page_state("<html>no data</html>") == {}
    assert join.page_state('<script id="__NEXT_DATA__">{broken</script>') == {}


def test_join_page_state_reads_page_data_on_company_pages():
    # Company pages switched from `initialState` to `pageData` in October 2026; the old key is
    # still present on job pages. An empty old key must not shadow a populated new one.
    markup = (
        '<script id="__NEXT_DATA__" type="application/json">{"props": {"pageProps": '
        '{"initialState": {}, "pageData": {"jobs": {"items": [{"idParam": "1-x"}], '
        '"pagination": {"pageCount": 1}}}}}}</script>'
    )
    assert join.listing(join.page_state(markup)) == (["1-x"], 1)
    assert (
        join.page_state(
            '<script id="__NEXT_DATA__">{"props": {"pageProps": {"locale": "en"}}}</script>'
        )
        == {}
    )


def test_join_page_state_reads_island_page_data_on_company_and_job_pages():
    # HIR-684: JOIN moved embedded JSON out of Next.js __NEXT_DATA__ into
    # <script type="application/json" id="island-page-data"> with top-level pageData.
    company_markup = (
        '<html><script type="application/json" id="island-page-data">'
        '{"pageData": {"job": null, "jobs": {"items": ['
        '{"idParam": "17015403-senior-forward-deployed-engineer-m-w-d", "title": "Senior Forward Deployed Engineer"}'
        '], "pagination": {"page": 1, "pageCount": 2}}}}'
        "</script></html>"
    )
    assert join.listing(join.page_state(company_markup)) == (
        ["17015403-senior-forward-deployed-engineer-m-w-d"],
        2,
    )

    job_markup = (
        '<script type="application/json" id="island-page-data">'
        '{"pageData": {"job": {"id": 15982556, '
        '"idParam": "17055792-senior-full-stack-and-ai-engineer-m-w-d", '
        '"title": "Senior Full Stack & AI Engineer (m/w/d)", '
        '"createdAt": "2026-04-09T10:47:28.748Z", "workplaceType": "HYBRID", '
        '"city": {"cityName": "Berlin", "countryName": "Germany"}, '
        '"company": {"name": "Overfly GmbH"}, '
        '"description": "<p>Build applied AI systems in Python.</p>"}}}'
        "</script>"
    )
    posting = join.parse(join.page_state(job_markup), "overf")
    assert posting is not None
    assert posting.source == "join"
    assert posting.source_job_id == "17055792"
    assert posting.company == "Overfly GmbH"
    assert posting.location_raw == "Berlin, Germany"
    assert "Build applied AI systems in Python." in posting.description_text

    # Broken island-page-data returns {} cleanly and still allows __NEXT_DATA__ fallback.
    assert join.page_state('<script id="island-page-data">{broken</script>') == {}
    fallback = (
        '<script id="island-page-data">{broken</script>'
        '<script id="__NEXT_DATA__">{"props": {"pageProps": {"pageData": {"job": {"title": "ok"}}}}}</script>'
    )
    assert join.page_state(fallback) == {"job": {"title": "ok"}}


def test_join_listing_gives_id_params_and_page_count():
    ids, pages = join.listing(load("join_company.json"))
    assert ids[0] == "16792067-ai-developer-llm-products-remote" and len(ids) == 3
    assert pages == 2
    assert join.listing({}) == ([], 0)


def test_join_parse_uses_the_url_number_as_id():
    p = join.parse(load("join_job.json"), "xheroncom")
    assert p.source == "join"
    assert p.source_job_id == "16814436"  # from idParam, not the internal `id`
    assert (
        p.url
        == "https://join.com/companies/xheroncom/16814436-ai-harness-engineer-agentic-and-autonomous-operations-m-f-x"
    )
    assert (p.company, p.location_raw) == ("xHeron Solutions", "Berlin, Germany")
    assert p.title.startswith("AI Harness Engineer") and "<p>" not in p.description_text
    assert p.posted_at.startswith("2026-09-14")


def test_join_parse_marks_remote_and_skips_empty():
    state = load("join_job.json")
    state["job"]["workplaceType"] = "REMOTE"
    assert (
        join.parse(state, "xheroncom", company="xHeron").location_raw == "Berlin, Germany (remote)"
    )
    state["job"]["description"] = ""
    assert join.parse(state, "xheroncom") is None


def test_join_fetch_dedups_overlapping_pages(monkeypatch):
    company = load("join_company.json")
    page2 = {"jobs": {"items": [company["jobs"]["items"][0]], "pagination": {"pageCount": 2}}}
    job = load("join_job.json")
    fetched = []

    def fake(url):
        fetched.append(url)
        state = company if url.endswith("?page=1") else page2 if url.endswith("?page=2") else job
        return (
            '<script id="__NEXT_DATA__">'
            + json.dumps({"props": {"pageProps": {"initialState": state}}})
            + "</script>"
        )

    monkeypatch.setattr(join, "fetch_text", fake)
    out = join.fetch("dexter-health")
    job_pages = [u for u in fetched if "?page=" not in u]
    assert len(job_pages) == 3 == len(out)  # page 2's job was already on page 1


def test_remote_flags_become_part_of_the_location():
    """arbeitnow `remote`, startup.jobs `workplace_type`, JSearch `job_is_remote` → geo sees them."""
    from app.geo import place_of
    from app.sources import jsearch

    # arbeitnow names no country, so it adds none: a bare city passes through untouched
    # and geo judges it (HIR-98). See test_arbeitnow_remote_* below.
    item = {
        "slug": "s",
        "company_name": "Acme",
        "title": "AI Engineer",
        "description": "<p>x</p>",
        "url": "u",
        "location": "Munich",
        "remote": True,
        "created_at": 1760000000,
    }
    assert arbeitnow.parse({"data": [item]})[0].location_raw == "Munich"
    assert (
        arbeitnow.parse({"data": [{**item, "location": "Germany"}]})[0].location_raw
        == "Germany (remote)"
    )
    assert place_of("Germany (remote)") == "Remote (EU)"
    sj = {
        "id": 1,
        "title": "AI Engineer",
        "description": "x",
        "company_name": "Acme",
        "url": "u",
        "workplace_type": "remote",
        "location": {"city": "Hamburg", "country": "Germany"},
    }
    assert startup_jobs.parse({"data": [sj]})[0].location_raw == "Hamburg (remote, Germany)"
    js = {
        "job_id": "abc",
        "job_title": "AI Engineer",
        "job_description": "x",
        "employer_name": "Acme",
        "job_city": None,
        "job_location": None,
        "job_country": "DE",
        "job_is_remote": True,
    }
    assert jsearch.parse({"data": [js]})[0].location_raw == "Remote (Germany)"
    assert jsearch.parse({"data": [{**js, "job_country": "US"}]})[0].location_raw == "Remote (US)"
    assert place_of("Remote (US)") is None


# --- JSearch: a US search's remote jobs are not Remote (EU) (HIR-255) -------------


def _js(**kw):
    return {
        "job_id": "abc",
        "job_title": "AI Engineer",
        "job_description": "x",
        "employer_name": "Acme",
        **kw,
    }


def test_jsearch_us_remote_anywhere_is_not_eu_remote():
    """Seen live on the first New York search: remote, job_location "Anywhere", no
    job_country. Before the fix this read as "Anywhere; Remote" → Remote (EU)."""
    from app.geo import active_place
    from app.sources import jsearch

    item = _js(job_city=None, job_location="Anywhere", job_country=None, job_is_remote=True)
    loc = jsearch.parse({"data": [item]}, country="us")[0].location_raw
    assert loc == "Remote (US)"
    assert active_place(loc) is None
    # job_country on the posting wins over the search's country, with the same result
    loc = jsearch.parse({"data": [{**item, "job_country": "US"}]}, country="de")[0].location_raw
    assert active_place(loc) is None


def test_jsearch_us_remote_keeps_a_real_city():
    from app.geo import active_place
    from app.sources import jsearch

    item = _js(
        job_city="New York", job_location="New York, NY", job_country="US", job_is_remote=True
    )
    loc = jsearch.parse({"data": [item]}, country="us")[0].location_raw
    assert loc == "New York; Remote (US)"
    assert active_place(loc) == "New York"


def test_jsearch_german_search_remote_unchanged():
    """The German searches keep reading a country-less remote posting as Remote (EU)."""
    from app.geo import active_place
    from app.sources import jsearch

    item = _js(job_city=None, job_location="Anywhere", job_country=None, job_is_remote=True)
    assert (
        active_place(jsearch.parse({"data": [item]}, country="de")[0].location_raw) == "Remote (EU)"
    )
    assert active_place(jsearch.parse({"data": [item]})[0].location_raw) == "Remote (EU)"


def test_jsearch_uk_and_dutch_remote_anywhere_is_not_eu_remote():
    """HIR-352: a London or Amsterdam search's region-less remote job is not one a Berlin
    resident can take, the same as a US one; a real city is kept."""
    from app.geo import active_place
    from app.sources import jsearch

    item = _js(job_city=None, job_location="Anywhere", job_country=None, job_is_remote=True)
    for country in ("gb", "nl"):
        loc = jsearch.parse({"data": [item]}, country=country)[0].location_raw
        assert loc == f"Remote ({country.upper()})" and active_place(loc) is None
    kept = _js(
        job_city="London",
        job_location="London, UK",
        job_country="GB",
        job_is_remote=True,
        job_description="Remote, or from our London office.",  # HIR-700: the text names it
    )
    loc = jsearch.parse({"data": [kept]}, country="gb")[0].location_raw
    assert loc == "London; Remote (GB)" and active_place(loc) == "London"


def test_jsearch_parse_reads_the_search_v2_wrapper():
    """RapidAPI's /search-v2 nests the job list: {"data": {"jobs": [...]}} (HIR-352)."""
    from app.sources import jsearch

    jobs = load("jsearch_recorded.json")["data"]
    assert jsearch.parse({"status": "OK", "data": {"jobs": jobs}}) == jsearch.parse({"data": jobs})
    assert jsearch.parse({"data": {}}) == [] and jsearch.parse({"data": {"jobs": None}}) == []


def test_jsearch_parse_reads_a_recorded_search_v2_response():
    """A real RapidAPI /search-v2 reply with the server's key ("AI engineer in Boston", US,
    recorded 2026-11-19, request_id blanked): same job fields as /search, one level deeper."""
    from app.geo import active_place
    from app.sources import jsearch

    payload = load("jsearch_v2_recorded.json")
    assert isinstance(payload["data"], dict) and len(payload["data"]["jobs"]) == 10
    ps = jsearch.parse(payload, country="us")
    assert len(ps) == 10 and all(p.url and p.company and p.description_text for p in ps)
    places = [active_place(p.location_raw) for p in ps]
    assert places.count("Boston") == 8
    remote = next(p for p in ps if p.location_raw == "Remote (US)")  # job_location "Anywhere"
    assert active_place(remote.location_raw) is None


def test_jsearch_pace_keeps_calls_apart():
    from app.sources import jsearch

    now, slept = [100.0], []
    clock = lambda: now[0]

    def sleep(s):
        slept.append(s)
        now[0] += s

    jsearch._last_call = 0.0
    jsearch._pace(clock, sleep)
    assert slept == []
    now[0] += 0.05
    jsearch._pace(clock, sleep)
    assert slept and abs(slept[0] - (jsearch.MIN_INTERVAL_S - 0.05)) < 1e-9


def test_jsearch_us_onsite_new_york():
    from app.geo import active_place
    from app.sources import jsearch

    item = _js(
        job_city="New York", job_location="New York, NY", job_country="US", job_is_remote=False
    )
    assert active_place(jsearch.parse({"data": [item]}, country="us")[0].location_raw) == "New York"


# --- arbeitnow: remote never invents a country (HIR-98) --------------------------


def _arbeitnow_remote_places():
    """Every posting in the remote fixture → (slug, location after parse, place ingest sees)."""
    from app.geo import active_place

    return {
        p.source_job_id: (p.location_raw, active_place(p.location_raw))
        for p in arbeitnow.parse(load("arbeitnow_remote.json"))
    }


def test_arbeitnow_remote_non_german_city_is_not_eu_remote():
    """A UK posting arriving as location="Bromley", remote=true must not become EU-remote."""
    loc, place = _arbeitnow_remote_places()["remote-sql-developer-ai-prompting-bromley-268635"]
    assert loc == "Bromley"  # no fabricated country
    assert place is None  # so ingest's city filter drops it
    assert in_scope_title("Remote SQL Developer (AI Prompting / Context Engineering)")


def test_arbeitnow_remote_swiss_city_is_not_eu_remote():
    """Switzerland is not the EU: "Zürich" + remote is dropped, not stored as Remote (EU)."""
    assert _arbeitnow_remote_places()["ai-engineer-zurich-4"] == ("Zürich", None)


def test_arbeitnow_remote_tracked_city_still_wins():
    assert _arbeitnow_remote_places()["ai-engineer-berlin-1"] == ("Berlin", "Berlin")


def test_arbeitnow_non_remote_location_unchanged():
    assert _arbeitnow_remote_places()["ai-engineer-berlin-onsite-5"] == ("Berlin", "Berlin")


def test_arbeitnow_remote_without_a_location_is_eu_remote():
    """Nothing but `remote: true`: arbeitnow's own jurisdiction is the only region on offer."""
    assert _arbeitnow_remote_places()["ai-engineer-nowhere-2"] == (
        "Remote (Germany)",
        "Remote (EU)",
    )


def test_arbeitnow_remote_german_words_survive_without_the_stamp():
    """The rows that used to depend on the stamp reach Remote (EU) through geo's own paths:
    "Homeoffice" has no region at all, "Germany" names one."""
    places = _arbeitnow_remote_places()
    assert places["ai-engineer-homeoffice-3"] == ("Homeoffice", "Remote (EU)")
    assert places["ai-engineer-germany-6"] == ("Germany (remote)", "Remote (EU)")


def test_names_eu_region_is_what_the_adapter_asks():
    from app.geo import names_eu_region

    assert names_eu_region("Germany") and names_eu_region("EMEA") and names_eu_region("Deutschland")
    assert not names_eu_region("Bromley") and not names_eu_region("Zürich")
    assert not names_eu_region("") and not names_eu_region(None)


# --- arbeitnow: the feed's "Remote job" placeholder names no place (HIR-111) -----


def test_arbeitnow_placeholder_location_takes_the_country_from_the_host():
    """ "Remote job" is the feed's placeholder, not a place: a Swiss posting must not become
    EU-remote just because every word of the placeholder is filler to geo."""
    loc, place = _arbeitnow_remote_places()[
        "machine-learning-computer-graphics-engineer-remote-junior-mid-senior-zurich-312397"
    ]
    assert loc == "Remote (Switzerland)"
    assert place is None


def test_arbeitnow_placeholder_uk_posting_is_dropped():
    """The posting HIR-111 was filed for: a UK-local role on arbeitnow.co.uk."""
    loc, place = _arbeitnow_remote_places()[
        "remote-sql-developer-ai-prompting-context-engineering-bromley-268635"
    ]
    assert loc == "Remote (United Kingdom)"
    assert place is None
    assert in_scope_title("Remote SQL Developer (AI Prompting / Context Engineering)")


def test_arbeitnow_placeholder_tracked_city_in_the_slug_wins():
    """The slug ends in the place. A tracked city there beats the host's country, the way
    geo's own rule makes "Berlin or remote" Berlin."""
    assert _arbeitnow_remote_places()["remote-senior-data-engineer-berlin-467823"] == (
        "Berlin (remote)",
        "Berlin",
    )


def test_arbeitnow_placeholder_slug_without_a_place_keeps_the_host_country():
    """A slug can end in title words instead of a place ("...-software-engineer-302654").
    Those words are never read as one: the host still names the country."""
    assert _arbeitnow_remote_places()["remote-staff-ai-software-engineer-302654"] == (
        "Remote (Germany)",
        "Remote (EU)",
    )


def test_arbeitnow_placeholder_unknown_host_names_no_country():
    """Off the five localized hosts nothing is known, which is the state the empty location
    is already in: arbeitnow's own jurisdiction."""
    assert _arbeitnow_remote_places()["remote-ai-engineer-elsewhere-7"] == (
        "Remote (Germany)",
        "Remote (EU)",
    )


def test_arbeitnow_placeholder_only_applies_to_the_placeholder():
    """Employer text keeps passing through untouched: "Remote" and "Homeoffice" are what the
    posting wrote, so the host's country never overrides them."""
    # Leeds, a UK city we do not track (London was the stand-in until it launched, HIR-252).
    item = {
        "slug": "remote-ai-engineer-leeds-9",
        "company_name": "Acme",
        "title": "AI Engineer",
        "description": "<p>x</p>",
        "url": "https://www.arbeitnow.co.uk/jobs/x",
        "remote": True,
        "created_at": 1760000000,
    }
    for loc in ("Remote", "Homeoffice", "Bromley"):
        assert arbeitnow.parse({"data": [{**item, "location": loc}]})[0].location_raw == loc
    # The placeholder itself is read the same way whatever the `remote` flag says: it is the
    # feed saying no place is named, and passing it through is what HIR-111 is about.
    assert (
        arbeitnow.parse({"data": [{**item, "location": "Remote job", "remote": False}]})[
            0
        ].location_raw
        == "Remote (United Kingdom)"
    )


# --- ashby + geo: the paired Clera postings (HIR-109) ---------------------------


def _clera_places():
    """Both Clera postings → (location after parse, place ingest sees). Their locations are
    identical bare "remote" strings; only the LOCATION sentence in the description differs."""
    from app.geo import active_place

    return {
        p.title: (p.location_raw, active_place(p.location_raw, p.title, p.description_text))
        for p in ashby.parse(load("ashby_clera.json"), company="Clera")
    }


def test_clera_us_only_remote_posting_is_dropped():
    """ "Remote within the United States." is a residence sentence, so ingest's city filter
    drops the posting instead of storing it as Remote (EU)."""
    assert _clera_places()["AI Infrastructure / Product Engineer"] == ("remote", None)
    assert in_scope_title("AI Infrastructure / Product Engineer")


def test_clera_eu_remote_posting_still_gets_in():
    """The same template naming the EU stays in: only the non-EU side was tightened."""
    assert _clera_places()["Senior Data Scientist"] == ("remote", "Remote (EU)")
    assert in_scope_title("Senior Data Scientist")


# --- arbeitnow: an empty remote posting takes the country of the site it is on (HIR-534) ---


def _arbeitnow_one(url, location=""):
    payload = {
        "data": [
            {
                "slug": "ai-engineer-9",
                "url": url,
                "title": "AI Engineer",
                "company_name": "Acme",
                "location": location,
                "remote": True,
                "description": "<p>Build agents.</p>",
            }
        ]
    }
    return arbeitnow.parse(payload)[0].location_raw


def test_arbeitnow_empty_remote_posting_on_the_uk_or_swiss_site_is_not_eu_remote():
    from app.geo import active_place

    uk = _arbeitnow_one("https://www.arbeitnow.co.uk/jobs/companies/honeycomb/ai-engineer-9")
    ch = _arbeitnow_one("https://www.arbeitnow.ch/jobs/companies/acme/ai-engineer-9")
    assert (uk, active_place(uk)) == ("Remote (United Kingdom)", None)
    assert (ch, active_place(ch)) == ("Remote (Switzerland)", None)
    de = _arbeitnow_one("https://www.arbeitnow.com/jobs/companies/acme/ai-engineer-9")
    assert (de, active_place(de)) == ("Remote (Germany)", "Remote (EU)")


def test_arbeitnow_non_eu_host():
    assert arbeitnow.non_eu_host("https://www.arbeitnow.co.uk/jobs/x")
    assert arbeitnow.non_eu_host("https://www.arbeitnow.ch/jobs/x")
    assert not arbeitnow.non_eu_host("https://www.arbeitnow.com/jobs/x")
    assert not arbeitnow.non_eu_host("https://www.arbeitnow.nl/jobs/x")
    assert not arbeitnow.non_eu_host(None)

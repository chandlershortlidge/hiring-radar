"""Tests for per-city and per-named-zone salary bands (HIR-1288)."""

import sqlite3
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import db, job_facts, queries
from app.api import create_app
from app.pay_text import PayBand, read_pay, read_pay_bands
from app.response_cache import data_version

NOW = "2026-12-20T12:00:00Z"


def _seed_job(
    conn: sqlite3.Connection,
    *,
    company: str = "Acme",
    title: str = "AI Engineer",
    city: str = "San Francisco",
    places: tuple[str, ...] = ("San Francisco", "New York"),
    description: str = "A posting with enough text to pass the minimum length check. " * 8,
    skills: tuple[tuple[str, str], ...] = (("python", "required"),),
    location_raw: str | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO job (company, title, city, location_raw, family, first_seen, last_seen,"
        " description_text, extracted_version) VALUES (?,?,?,?,?,?,?,?,?)",
        (company, title, city, location_raw, "ai-engineer", NOW, NOW, description, "v1"),
    )
    job_id = cur.lastrowid
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen, found_via)"
        " VALUES (?,?,?,?,?,?)",
        (job_id, "greenhouse", f"{company}-{job_id}", NOW, NOW, "feed"),
    )
    for sid, req in skills:
        conn.execute(
            "INSERT INTO skill_mention"
            " (job_id, skill_id, requirement, raw_text, taxonomy_version, extractor_version)"
            " VALUES (?,?,?,?,?,?)",
            (job_id, sid, req, sid, 1, "v1"),
        )
    return job_id


# --- pure parser: read_pay_bands -------------------------------------------------------


def test_named_zones_inline_maps_each_city_with_zone_label():
    text = (
        "Zone 1 (San Francisco, New York): $210,300 - $273,400\n"
        "Zone 2 (Austin, Denver): $187,200 - $243,300"
    )
    places = ["San Francisco", "New York", "Austin", "Denver"]
    bands = read_pay_bands(text, places)
    assert [(b.place, b.zone_label, b.min, b.max, b.currency, b.period) for b in bands] == [
        ("San Francisco", "Zone 1", 210300, 273400, "USD", "year"),
        ("New York", "Zone 1", 210300, 273400, "USD", "year"),
        ("Austin", "Zone 2", 187200, 243300, "USD", "year"),
        ("Denver", "Zone 2", 187200, 243300, "USD", "year"),
    ]
    assert all(b.quote in text for b in bands)
    # Existing HIR-827 / single-salary reader stays blank on multi-band postings.
    assert read_pay(text, places) is None


def test_named_zones_multiline_headings_and_states():
    text = (
        "Pay Range Transparency\n"
        "The pay range(s) for this role is listed below.\n\n"
        "Zone A (California) Pay Range\n"
        "$220,000—$290,000 USD\n\n"
        "Zone B (Texas) Pay Range\n"
        "$185,000—$245,000 USD"
    )
    places = ["San Francisco", "San Jose", "Austin"]
    bands = read_pay_bands(text, places)
    assert [(b.place, b.zone_label, b.min, b.max) for b in bands] == [
        ("San Francisco", "Zone A", 220000, 290000),
        ("San Jose", "Zone A", 220000, 290000),
        ("Austin", "Zone B", 185000, 245000),
    ]
    assert all(b.quote in text for b in bands)


def test_per_city_bands_under_pay_heading_and_mixed_currencies():
    text = (
        "Compensation:\n"
        "- Berlin: €70,000 - €90,000\n"
        "- Munich: €80,000 - €100,000\n"
        "- San Francisco: $180,000 - $220,000"
    )
    bands = read_pay_bands(text, ["Berlin", "Munich", "San Francisco"])
    assert [(b.place, b.zone_label, b.min, b.max, b.currency) for b in bands] == [
        ("Berlin", None, 70000, 90000, "EUR"),
        ("Munich", None, 80000, 100000, "EUR"),
        ("San Francisco", None, 180000, 220000, "USD"),
    ]


def test_country_plus_city_specificity_maps_each_place_to_narrowest_band():
    text = "Base salary in Germany: €70,000 – €90,000. Base salary in Munich: €80,000 – €100,000."
    places = ["Berlin", "Munich"]
    assert read_pay(text, places) is None  # HIR-926 preserved
    bands = read_pay_bands(text, places)
    assert [(b.place, b.min, b.max, b.currency) for b in bands] == [
        ("Berlin", 70000, 90000, "EUR"),
        ("Munich", 80000, 100000, "EUR"),
    ]


def test_us_plus_california_specificity_maps_san_jose_and_new_york():
    text = "The U.S. base pay range is $139,000 – $257,550. In California, $177,900 – $257,550."
    places = ["San Jose", "New York"]
    assert read_pay(text, places) is None  # HIR-926 preserved
    bands = read_pay_bands(text, places)
    assert [(b.place, b.min, b.max, b.currency) for b in bands] == [
        ("San Jose", 177900, 257550, "USD"),
        ("New York", 139000, 257550, "USD"),
    ]


def test_iso2_country_code_collisions_do_not_match_us_states():
    # Canadian <City>, CA must never match California / San Francisco (HIR-1080, HIR-1288).
    text = "Compensation:\n- Toronto, CA: $120,000 - $150,000\n- Austin, TX: $180,000 - $220,000"
    assert [(b.place, b.min, b.max) for b in read_pay_bands(text, ["San Francisco", "Austin"])] == [
        ("Austin", 180000, 220000)
    ]
    zone_text = "Zone 1 (Ottawa, CA): $120,000 - $150,000\nZone 2 (Austin): $180,000 - $220,000"
    assert [
        (b.place, b.zone_label, b.min, b.max)
        for b in read_pay_bands(zone_text, ["San Francisco", "Austin"])
    ] == [("Austin", "Zone 2", 180000, 220000)]
    # Other ISO-2 collisions: Tel Aviv, IL must not match Illinois / Chicago;
    # Berlin, DE must still resolve to Berlin (not Delaware).
    intl_text = (
        "Compensation:\n"
        "- Tel Aviv, IL: $130,000 - $160,000\n"
        "- Berlin, DE: €70,000 - €90,000\n"
        "- Austin, TX: $180,000 - $220,000"
    )
    assert [
        (b.place, b.min, b.max, b.currency)
        for b in read_pay_bands(intl_text, ["Chicago", "Berlin", "Austin"])
    ] == [
        ("Berlin", 70000, 90000, "EUR"),
        ("Austin", 180000, 220000, "USD"),
    ]
    # Uncatalogued _ISO2_EXTRA_CITIES must not widen to the entire country.
    for foreign, targets in (
        ("Waterloo, CA", ["Toronto", "Austin"]),
        ("Edmonton, CA", ["Toronto", "Austin"]),
        ("Jerusalem, IL", ["Tel Aviv", "Austin"]),
        ("Delhi, IN", ["Bangalore", "Austin"]),
    ):
        txt = f"Compensation:\n- {foreign}: $120,000 - $150,000\n- Austin, TX: $180,000 - $220,000"
        assert [(b.place, b.min, b.max) for b in read_pay_bands(txt, targets)] == [
            ("Austin", 180000, 220000)
        ], foreign
    # Accented ISO-2 foreign cities must also be guarded (NFC and NFD, mixed-case and uppercase).
    import unicodedata

    for foreign, targets in (
        ("Bogotá, CO", ["Denver", "Austin"]),
        ("Medellín, CO", ["Denver", "Austin"]),
        ("Montréal, CA", ["San Francisco", "Austin"]),
        ("Québec, CA", ["San Francisco", "Austin"]),
    ):
        for variant in (
            foreign,
            unicodedata.normalize("NFD", foreign),
            unicodedata.normalize("NFD", foreign.upper()),
        ):
            txt = f"Compensation:\n- {variant}: $120,000 - $150,000\n- Austin, TX: $180,000 - $220,000"
            assert [(b.place, b.min, b.max) for b in read_pay_bands(txt, targets)] == [
                ("Austin", 180000, 220000)
            ], (foreign, variant)


def test_unnamed_zones_stay_blank_hir_827():
    places = ["San Francisco", "New York", "Austin", "Denver"]
    assert read_pay_bands("Zone 1 Pay Range\n$219,765—$302,220 USD", places) == []
    assert (
        read_pay_bands(
            "Zone A: $210,300 - $273,400\nZone B: $187,200 - $243,300",
            places,
        )
        == []
    )
    assert read_pay_bands("US Zone 1 Pay Range: $219,765 - $302,220 USD", places) == []
    assert (
        read_pay_bands(
            "US Zone 1 Pay Range: $219,765 - $302,220 USD\n"
            "US Zone 2 Pay Range: $180,000 - $240,000 USD",
            places,
        )
        == []
    )


def test_partial_named_zone_only_emits_explicitly_named_cities():
    text = (
        "Zone 1 (San Francisco, New York) Pay Range: $219,765 - $302,220 USD\n"
        "Zone 2 Pay Range: $180,000 - $240,000 USD"
    )
    places = ["San Francisco", "New York", "Austin", "Denver"]
    assert read_pay(text, places) is None  # HIR-827 preserved
    bands = read_pay_bands(text, places)
    assert [(b.place, b.zone_label, b.min, b.max) for b in bands] == [
        ("San Francisco", "Zone 1", 219765, 302220),
        ("New York", "Zone 1", 219765, 302220),
    ]


def test_single_city_uniform_and_ambiguous_postings_return_empty():
    # Single-city jobs stay identical.
    assert (
        read_pay_bands(
            "Zone 1 (San Francisco) Pay Range: $219,765 - $302,220 USD",
            ["San Francisco"],
        )
        == []
    )
    # Ordinary uniform salary across cities stays on job_facts.
    assert (
        read_pay_bands(
            "Base salary in Berlin: €80,000 - €100,000. Base salary in Munich: €80,000 - €100,000.",
            ["Berlin", "Munich"],
        )
        == []
    )
    # Conflicting bands for the same city (e.g. level bands) return [].
    assert (
        read_pay_bands(
            "Base salary in San Francisco: $180,000 - $220,000. "
            "Base salary in San Francisco: $240,000 - $290,000. "
            "Base salary in Austin: $160,000 - $200,000.",
            ["San Francisco", "Austin"],
        )
        == []
    )
    # Total comp / OTE / floor returns [].
    assert (
        read_pay_bands(
            "Zone 1 (San Francisco): $210,000 - $260,000 OTE\n"
            "Zone 2 (Austin): $180,000 - $220,000 OTE",
            ["San Francisco", "Austin"],
        )
        == []
    )
    assert (
        read_pay_bands(
            "Zone 1 (San Francisco): from $210,000\nZone 2 (Austin): $180,000 - $220,000",
            ["San Francisco", "Austin"],
        )
        == []
    )


# --- storage, soft-clear, queries, skill medians, API ----------------------------------


def test_store_pay_bands_soft_clears_and_moves_data_version(tmp_path):
    path = tmp_path / "bands.db"
    conn = db.connect(path)
    db.migrate(conn)
    job_id = _seed_job(conn, places=("San Francisco", "Austin"))
    conn.commit()

    v0 = data_version(path)
    bands_v1 = [
        PayBand("San Francisco", "Zone 1", 210000, 270000, "USD", "year", "Zone 1 (SF)"),
        PayBand("Austin", "Zone 2", 180000, 230000, "USD", "year", "Zone 2 (Austin)"),
    ]
    with conn:
        job_facts.store_pay_bands(conn, job_id, bands_v1)
    v1 = data_version(path)
    assert v1 != v0

    # Replace with only San Francisco: Austin is soft-cleared (active=0), not deleted.
    with conn:
        job_facts.store_pay_bands(conn, job_id, bands_v1[:1])
    v2 = data_version(path)
    assert v2 != v1

    rows = {
        r["place"]: dict(r)
        for r in conn.execute("SELECT place, active FROM job_pay_band WHERE job_id = ?", (job_id,))
    }
    assert rows == {
        "San Francisco": {"place": "San Francisco", "active": 1},
        "Austin": {"place": "Austin", "active": 0},
    }

    # Identical rerun is a no-op and must not bump data_version.
    with conn:
        changed = job_facts.store_pay_bands(conn, job_id, bands_v1[:1])
    assert changed is False
    assert data_version(path) == v2


def test_fill_pay_bands_clears_stale_rows_and_skips_noop_writes(tmp_path):
    path = tmp_path / "fill.db"
    conn = db.connect(path)
    db.migrate(conn)
    text = (
        "Role overview " * 30
        + "\nZone 1 (San Francisco, New York): $210,000 - $270,000\n"
        + "Zone 2 (Austin): $180,000 - $220,000"
    )
    job_id = _seed_job(
        conn,
        company="Stripe",
        city="San Francisco",
        places=("San Francisco", "New York", "Austin"),
        description=text,
    )
    single_id = _seed_job(
        conn,
        company="SingleCity",
        city="San Francisco",
        places=("San Francisco",),
        description=text,
    )
    # Seed stale active bands on the single-city job to simulate dropping below 2 places.
    job_facts.store_pay_bands(
        conn,
        single_id,
        [
            PayBand("San Francisco", "Zone 1", 210000, 270000, "USD", "year", "Zone 1"),
            PayBand("Austin", "Zone 2", 180000, 220000, "USD", "year", "Zone 2"),
        ],
    )
    conn.commit()

    first = job_facts.fill_pay_bands(conn)
    conn.commit()
    assert list(first) == [job_id]
    single_active = conn.execute(
        "SELECT place FROM job_pay_band WHERE job_id = ? AND active = 1", (single_id,)
    ).fetchall()
    assert single_active == []

    # Second run with no changes must be a no-op and leave data_version unchanged.
    v_before = data_version(path)
    second = job_facts.fill_pay_bands(conn)
    conn.commit()
    assert second == {}
    assert data_version(path) == v_before

    # When the posting loses its pay bands, active rows must be soft-cleared.
    conn.execute(
        "UPDATE job SET description_text = ? WHERE id = ?",
        ("Role overview without any stated salary bands. " * 15, job_id),
    )
    conn.commit()
    third = job_facts.fill_pay_bands(conn)
    conn.commit()
    assert third == {}
    assert data_version(path) != v_before
    left_active = conn.execute(
        "SELECT place FROM job_pay_band WHERE job_id = ? AND active = 1", (job_id,)
    ).fetchall()
    assert left_active == []


def test_apply_and_fill_pay_bands(tmp_path):
    conn = db.connect(tmp_path / "facts.db")
    db.migrate(conn)
    text = (
        "Role overview " * 20
        + "\nZone 1 (San Francisco, New York): $210,000 - $270,000\n"
        + "Zone 2 (Austin): $180,000 - $220,000"
    )
    job_id = _seed_job(
        conn,
        company="Stripe",
        city="San Francisco",
        places=("San Francisco", "New York", "Austin"),
        description=text,
    )
    unnamed_id = _seed_job(
        conn,
        company="UnnamedCo",
        city="San Francisco",
        places=("San Francisco", "Austin"),
        description="Role overview " * 20 + "\nZone 1 Pay Range\n$219,765—$302,220 USD",
    )
    conn.commit()

    filled = job_facts.fill_pay_bands(conn)
    conn.commit()
    assert list(filled) == [job_id]
    assert unnamed_id not in filled

    # Also verify _apply stores pay_bands alongside job_facts.
    row = conn.execute(
        "SELECT id, title, description_text, city, location_raw FROM job WHERE id = ?", (job_id,)
    ).fetchone()
    tool_input = {
        "summary": "Builds ML systems.",
        "duties": ["Ship models"],
        "work_mode": None,
        "work_mode_signal": None,
        "years_min": None,
        "years_max": None,
        "years_signal": None,
        "salary_min": None,
        "salary_max": None,
        "salary_currency": None,
        "salary_period": None,
        "salary_signal": None,
        "education_field": None,
        "education_signal": None,
    }
    resp = SimpleNamespace(
        stop_reason="tool_use",
        content=[SimpleNamespace(type="tool_use", name="record_facts", input=tool_input)],
        usage=None,
    )
    report = job_facts.FactsReport()
    job_facts._apply(conn, row, resp, "f-test", "mock-model", report, False, lambda *_: None)
    assert report.succeeded == 1
    stored = conn.execute(
        "SELECT place, zone_label, salary_min, salary_max FROM job_pay_band"
        " WHERE job_id = ? AND active = 1 ORDER BY place",
        (job_id,),
    ).fetchall()
    assert [tuple(r) for r in stored] == [
        ("Austin", "Zone 2", 180000, 220000),
        ("New York", "Zone 1", 210000, 270000),
        ("San Francisco", "Zone 1", 210000, 270000),
    ]


def test_queries_and_api_filter_pay_bands_by_city_and_update_salary_views(tmp_path):
    path = tmp_path / "api.db"
    conn = db.connect(path)
    db.migrate(conn)

    multi_id = _seed_job(
        conn,
        company="MultiCo",
        city="San Francisco",
        places=("San Francisco", "Austin"),
    )
    with conn:
        job_facts.store_pay_bands(
            conn,
            multi_id,
            [
                PayBand("San Francisco", "Zone 1", 200000, 260000, "USD", "year", "Zone 1"),
                PayBand("Austin", "Zone 2", 150000, 190000, "USD", "year", "Zone 2"),
            ],
        )
    # Four more Austin jobs so MIN_SALARY_JOBS (5) is met for skill_salaries median.
    for i in range(4):
        jid = _seed_job(conn, company=f"AustinCo{i}", city="Austin", places=("Austin",))
        conn.execute(
            "INSERT INTO job_facts (job_id, facts_version, model, read_at, salary_min,"
            " salary_max, salary_currency, salary_period, salary_signal)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (jid, "f1", "m", NOW, 150000, 190000, "USD", "year", "$150k-$190k"),
        )
    # One San Francisco job at $180k-$220k so sort='salary' flips with MultiCo's city band.
    sf_other = _seed_job(conn, company="SFOther", city="San Francisco", places=("San Francisco",))
    conn.execute(
        "INSERT INTO job_facts (job_id, facts_version, model, read_at, salary_min,"
        " salary_max, salary_currency, salary_period, salary_signal)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (sf_other, "f1", "m", NOW, 180000, 220000, "USD", "year", "$180k-$220k"),
    )
    conn.commit()

    # Single-city list_jobs overrides salary & filters pay_bands.
    sf_jobs = queries.list_jobs(
        conn, queries.Filters(cities=("San Francisco",)), NOW, sort="salary"
    )["jobs"]
    assert [j["company"] for j in sf_jobs] == ["MultiCo", "SFOther"]
    assert sf_jobs[0]["salary"] == {
        "min": 200000,
        "max": 260000,
        "currency": "USD",
        "period": "year",
    }
    assert sf_jobs[0]["pay_bands"] == [
        {
            "place": "San Francisco",
            "zone_label": "Zone 1",
            "min": 200000,
            "max": 260000,
            "currency": "USD",
            "period": "year",
        }
    ]

    # min_salary respects the active city's band (Austin max is 190k < 200k).
    assert (
        queries.list_jobs(conn, queries.Filters(cities=("Austin",)), NOW, min_salary=200000)[
            "total"
        ]
        == 0
    )
    assert (
        queries.list_jobs(conn, queries.Filters(cities=("San Francisco",)), NOW, min_salary=250000)[
            "total"
        ]
        == 1
    )

    # skill_salaries uses Austin's band for MultiCo (mid 170k, matching the 4 AustinCo jobs).
    sal = queries.skill_salaries(conn, queries.Filters(cities=("Austin",)), NOW, ["python"])
    assert sal["python"] == {"median_salary_mid": 170000, "salary_n": 5}

    # job_detail exposes all public pay_bands.
    detail = queries.job_detail(conn, multi_id, NOW)
    assert [b["place"] for b in detail["pay_bands"]] == ["Austin", "San Francisco"]
    assert detail["salary"] is None

    # API routes return the same pay_bands cleanly.
    client = TestClient(create_app(path))
    r_list = client.get("/api/jobs", params={"city": "Austin", "sort": "salary", "window": "all"})
    assert r_list.status_code == 200
    multi_api = next(j for j in r_list.json()["jobs"] if j["id"] == multi_id)
    assert multi_api["salary"]["max"] == 190000
    assert multi_api["pay_bands"][0]["zone_label"] == "Zone 2"

    r_detail = client.get(f"/api/jobs/{multi_id}")
    assert r_detail.status_code == 200
    assert len(r_detail.json()["pay_bands"]) == 2

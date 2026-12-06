"""Three postings filed in the wrong place on 6 Dec 2026 (reported by Chandler)."""

from app import geo

PUFFY = (
    "Can you build AI agents that reduce manual work for internal teams?\n\n"
    "Total annual cash compensation: Up to AED 264,000 + comprehensive benefits\n"
    "Location: Dubai, UAE (On-site)\n"
    "Potential career path: AI Agent Engineer → Senior AI Agent Engineer."
)


def test_location_line_outside_the_eu_outranks_the_stored_city():
    # Puffy's role arrived with a Berlin location; its own text says Dubai, on-site.
    assert geo.places_of("Berlin", "AI Agent Engineer, Internal Workflows", PUFFY) == []


def test_location_line_naming_a_tracked_city_keeps_it():
    text = "About us.\nLocation: Berlin, Germany (Hybrid)\nWe build agents."
    assert geo.places_of("Berlin", "AI Engineer", text) == ["Berlin"]


def test_location_line_naming_an_eu_region_keeps_remote():
    text = "Location: Remote, Europe\nWe build agents."
    assert geo.places_of("Remote", "AI Engineer", text) == [geo.REMOTE_EU]


def test_a_uk_degree_grade_is_uk_evidence():
    # Reply's graduate role: "A minimum 2.1 Bachelor's degree" is how UK employers write it.
    text = "About the candidate:\n• A minimum 2.1 Bachelor's degree in ICT/Computer Science is required."
    assert geo.text_ties_to_non_eu("Graduate AI & Machine Learning Engineer", text)
    assert geo.places_of("Remote", "Graduate AI & Machine Learning Engineer", text) == []
    assert geo.text_ties_to_non_eu("x", "You hold a 2:1 degree or higher.")


def test_a_version_number_is_not_a_degree_grade():
    assert not geo.text_ties_to_non_eu("x", "We run Python 3.12 and Spark 2.1 in production.")


def test_the_one_off_repair_removes_the_three_places(tmp_path):
    import importlib.util

    from app import db

    spec = importlib.util.spec_from_file_location("fix", "scripts/fix_places_2026_12_06.py")
    fix = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fix)
    conn = db.connect(str(tmp_path / "t.db"))
    db.migrate(conn)
    for job_id, place, _ in fix.FIXES:
        row = {"id": job_id, "company": "C", "title": "T", "city": place}
        notnull = [
            r[1]
            for r in conn.execute("PRAGMA table_info(job)")
            if r[3] and r[4] is None and not r[5]
        ]
        row.update({c: f"{c}{job_id}" for c in notnull if c not in row})
        keys = ", ".join(row)
        conn.execute(
            f"INSERT INTO job ({keys}) VALUES ({', '.join('?' * len(row))})", list(row.values())
        )
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
        )
    conn.commit()
    fix.fix(conn, commit=False)  # dry run writes nothing
    assert conn.execute("SELECT COUNT(*) FROM job_place").fetchone()[0] == 3
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job_place").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 3

"""Tests for scripts/show_degree_hir1144.py (HIR-1144): read-only degree diagnostic."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

from app import db
from app.extract import extraction_input
from scripts import merge_reviewed, repair_guard, repair_report
from scripts import show_degree_hir1144 as script


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _insert_job(
    conn,
    *,
    job_id: int,
    company: str = "Acme AI",
    title: str = "ML Engineer",
    text: str = "Build production ML systems.",
    days: int = 1,
    extracted_version: str | None = "x2-test",
    read_version: str | None = "x2-test",
    duplicate_of: int | None = None,
    degree: str | None = None,
    degree_requirement: str | None = None,
    degree_or_equivalent: int = 0,
    degree_signal: str | None = None,
):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, description_text,"
        " first_seen, last_seen, extracted_version, read_version, duplicate_of,"
        " degree, degree_requirement, degree_or_equivalent, degree_signal)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            job_id,
            company,
            title,
            title.lower(),
            text,
            _ago(days + 2),
            _ago(days),
            extracted_version,
            read_version,
            duplicate_of,
            degree,
            degree_requirement,
            degree_or_equivalent,
            degree_signal,
        ),
    )


def _insert_log(
    conn,
    *,
    job_id: int,
    raw_output: str,
    extractor_version: str = "x2-test",
    taxonomy_version: int = 42,
    model: str = "claude-test",
    input_sha256: str | None = None,
    title: str = "ML Engineer",
    text: str = "",
):
    sha = (
        input_sha256
        if input_sha256 is not None
        else hashlib.sha256(extraction_input(title, text).encode("utf-8")).hexdigest()
    )
    conn.execute(
        "INSERT INTO extraction_log (job_id, extractor_version, taxonomy_version, model,"
        " raw_output, usage, input_sha256) VALUES (?, ?, ?, ?, ?, '{}', ?)",
        (job_id, extractor_version, taxonomy_version, model, raw_output, sha),
    )


def _raw_degree(
    degree: str | None,
    req: str | None = None,
    or_equiv: bool = False,
    signal: str | None = None,
) -> str:
    return json.dumps(
        {
            "degree": degree,
            "degree_requirement": req,
            "degree_or_equivalent": or_equiv,
            "degree_signal": signal,
        }
    )


def _count_rows(db_path) -> int:
    conn = db.connect_readonly(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM job").fetchone()[0]
    finally:
        conn.close()


def test_classifies_all_root_causes_and_tallies_28_ids(tmp_path, monkeypatch, capsys):
    p = tmp_path / "hir1144.sqlite"
    monkeypatch.delenv("HIRING_RADAR_DB", raising=False)
    conn = db.connect(str(p))
    db.migrate(conn)

    # 4523: model_returned_null
    t_4523 = "We require a Bachelor degree in Computer Science or Informatik."
    _insert_job(conn, job_id=4523, title="AI Eng", text=t_4523)
    _insert_log(conn, job_id=4523, title="AI Eng", text=t_4523, raw_output=_raw_degree(None))

    # 4526: quote_check_dropped_punctuation (en-dash – vs hyphen -; curly apostrophe now passes)
    t_4526 = "Requirements: Bachelor’s degree (ML–focused) and R&amp;D experience."
    _insert_job(conn, job_id=4526, title="ML Eng", text=t_4526)
    _insert_log(
        conn,
        job_id=4526,
        title="ML Eng",
        text=t_4526,
        raw_output=_raw_degree("bachelor", "required", False, "Bachelor's degree (ML-focused)"),
    )

    # 3946: quote_check_dropped_html (HTML tags wrapping words + en-dash vs hyphen)
    t_3946 = "<p>You hold a <strong>Master’s</strong>–level degree in CS.</p>"
    _insert_job(conn, job_id=3946, title="NLP Eng", text=t_3946)
    _insert_log(
        conn,
        job_id=3946,
        title="NLP Eng",
        text=t_3946,
        raw_output=_raw_degree("master", "required", False, "Master's-level degree in CS"),
    )

    # 3735: quote_check_dropped_other (paraphrased quote)
    t_3735 = "Abgeschlossenes Hochschulstudium der Informatik oder vergleichbare Qualifikation."
    _insert_job(conn, job_id=3735, title="Data Scientist", text=t_3735)
    # Previous log row to test showing 2 log rows
    _insert_log(
        conn,
        job_id=3735,
        title="Data Scientist",
        text=t_3735,
        extractor_version="x2-old",
        raw_output=_raw_degree(None),
    )
    _insert_log(
        conn,
        job_id=3735,
        title="Data Scientist",
        text=t_3735,
        raw_output=_raw_degree(
            "bachelor", "required", True, "Completed university degree in computer science"
        ),
    )

    # 3266: no_log
    _insert_job(conn, job_id=3266, title="Research Eng", text="Ph.D. in Machine Learning.")

    # 3764: bad_log_json (malformed JSON)
    _insert_job(conn, job_id=3764, title="Backend AI", text="M.Sc. required.")
    _insert_log(conn, job_id=3764, title="Backend AI", text="M.Sc. required.", raw_output="{bad")

    # 2999: missing_job (intentionally omitted)

    # 4624: quote_check_dropped_html via single <br> tag (below looks_like_markup MIN_TAGS=2)
    t_4624 = "Required: Bachelor<br>degree in CS."
    _insert_job(conn, job_id=4624, title="Platform AI", text=t_4624)
    _insert_log(
        conn,
        job_id=4624,
        title="Platform AI",
        text=t_4624,
        raw_output=_raw_degree("bachelor", "required", False, "Bachelor degree in CS"),
    )

    # 4568: already_has_degree with or_equivalent=1
    t_4568 = "Bachelor's degree in Computer Science or equivalent work experience."
    _insert_job(
        conn,
        job_id=4568,
        title="Applied Scientist",
        text=t_4568,
        degree="bachelor",
        degree_requirement="required",
        degree_or_equivalent=1,
        degree_signal="Bachelor's degree in Computer Science or equivalent work experience",
    )
    _insert_log(
        conn,
        job_id=4568,
        title="Applied Scientist",
        text=t_4568,
        raw_output=_raw_degree(
            "bachelor",
            "required",
            True,
            "Bachelor's degree in Computer Science or equivalent work experience",
        ),
    )

    # Populate all 19 extra IDs across multiple causes (plus 1 closed and 1 retired)
    for idx, jid in enumerate(script.EXTRA_IDS):
        if idx == 0:  # missing_job
            continue
        elif idx == 1:  # model_returned_null (closed)
            text = "B.Sc. in CS required."
            _insert_job(conn, job_id=jid, title=f"Extra {jid}", text=text, days=90)
            _insert_log(
                conn, job_id=jid, title=f"Extra {jid}", text=text, raw_output=_raw_degree(None)
            )
        elif idx == 2:  # quote_check_dropped_punctuation (retired)
            text = "Requires a Master’s–level degree."
            _insert_job(conn, job_id=jid, title=f"Extra {jid}", text=text, duplicate_of=4568)
            _insert_log(
                conn,
                job_id=jid,
                title=f"Extra {jid}",
                text=text,
                raw_output=_raw_degree("master", "required", False, "Master's-level degree"),
            )
        elif idx == 3:  # quote_check_dropped_html via entity &rsquo;
            text = "Bachelor&rsquo;s degree required."
            _insert_job(conn, job_id=jid, title=f"Extra {jid}", text=text)
            _insert_log(
                conn,
                job_id=jid,
                title=f"Extra {jid}",
                text=text,
                raw_output=_raw_degree("bachelor", "required", False, "Bachelor’s degree"),
            )
        elif idx == 4:  # reparse_passes_now
            text = "Bachelor degree in CS required."
            _insert_job(conn, job_id=jid, title=f"Extra {jid}", text=text)
            _insert_log(
                conn,
                job_id=jid,
                title=f"Extra {jid}",
                text=text,
                raw_output=_raw_degree("bachelor", "required", False, "Bachelor degree in CS"),
            )
        elif idx == 5:  # quote_check_dropped_other with non-dict JSON 'null'
            text = "Master degree."
            _insert_job(conn, job_id=jid, title=f"Extra {jid}", text=text)
            _insert_log(conn, job_id=jid, title=f"Extra {jid}", text=text, raw_output="null")
        else:  # model_returned_null
            text = "Completed university degree (Studium) in CS."
            _insert_job(conn, job_id=jid, title=f"Extra {jid}", text=text)
            _insert_log(
                conn, job_id=jid, title=f"Extra {jid}", text=text, raw_output=_raw_degree(None)
            )

    conn.commit()
    conn.close()

    before_sha = hashlib.sha256(p.read_bytes()).hexdigest()
    before_rows = _count_rows(p)

    assert script.main(["--db", str(p)]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()

    # Stays comfortably within repair_report.py's 400-line comment budget
    assert len(lines) < repair_report.MAX_LINES

    # Detailed job classifications
    assert "== #4523: Acme AI · AI Eng [open] => model_returned_null" in out
    assert "== #4526: Acme AI · ML Eng [open] => quote_check_dropped_punctuation" in out
    assert "smart_quotes=['’']" in out
    assert "== #3946: Acme AI · NLP Eng [open] => quote_check_dropped_html" in out
    assert "HTML stripping + punctuation normalization" in out
    assert "== #3735: Acme AI · Data Scientist [open] => quote_check_dropped_other" in out
    assert "prev log #" in out
    assert "Hochschulstudium der Informatik oder vergleichbare" in out
    assert "== #3266: Acme AI · Research Eng [open] => no_log" in out
    assert "== #3764: Acme AI · Backend AI [open] => bad_log_json" in out
    assert "ERROR (malformed JSON" in out
    assert "== #2999: missing_job (not in database)" in out
    assert "== #4624: Acme AI · Platform AI [open] => quote_check_dropped_html" in out
    assert "== #4568: Acme AI · Applied Scientist [open] => already_has_degree" in out
    assert "or_equiv=1" in out

    # Extra IDs compact lines
    assert f"- #{script.EXTRA_IDS[0]} [missing] missing_job" in out
    assert f"- #{script.EXTRA_IDS[1]} [closed] model_returned_null" in out
    assert f"- #{script.EXTRA_IDS[2]} [retired into #4568] quote_check_dropped_punctuation" in out
    assert f"- #{script.EXTRA_IDS[3]} [open] quote_check_dropped_html" in out
    assert f"- #{script.EXTRA_IDS[4]} [open] reparse_passes_now" in out
    assert f"- #{script.EXTRA_IDS[5]} [open] bad_log_json" in out

    # Root-cause tally sums to 28
    assert "=== Root-cause tally (all 28 IDs) ===" in out
    tally_lines = out.split("=== Root-cause tally (all 28 IDs) ===")[1].splitlines()
    counts = {}
    for ln in tally_lines:
        ln = ln.strip()
        if not ln or ln == script.NO_CHANGE_MSG:
            continue
        k, v = ln.split(": ")
        counts[k] = int(v)
    assert sum(counts.values()) == 28
    assert counts["already_has_degree"] == 1
    assert counts["model_returned_null"] == 15  # #4523 + extra[1] + extra[6..18]
    assert counts["quote_check_dropped_punctuation"] == 2  # #4526 + extra[2]
    assert counts["quote_check_dropped_html"] == 3  # #3946 + #4624 + extra[3]
    assert counts["quote_check_dropped_other"] == 1  # #3735
    assert counts["no_log"] == 1  # #3266
    assert counts["bad_log_json"] == 2  # #3764 + extra[5]
    assert counts["missing_job"] == 2  # #2999 + extra[0]
    assert counts["reparse_passes_now"] == 1  # extra[4]

    assert out.strip().endswith(script.NO_CHANGE_MSG)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before_sha
    assert _count_rows(p) == before_rows


def test_apply_is_readonly_noop_and_missing_raw_output_and_sha_mismatch(
    tmp_path, monkeypatch, capsys
):
    p = tmp_path / "noop.sqlite"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    conn = db.connect(str(p))
    db.migrate(conn)
    _insert_job(conn, job_id=4523, title="ML Eng", text="Updated description without degree.")
    _insert_log(
        conn,
        job_id=4523,
        title="ML Eng",
        text="Original description with Bachelor degree.",
        raw_output=_raw_degree("bachelor", "required", False, "Bachelor degree"),
    )
    _insert_job(conn, job_id=4526, title="Empty Log", text="Master degree required.")
    _insert_log(conn, job_id=4526, raw_output="   ")
    conn.commit()
    conn.close()

    before_sha = hashlib.sha256(p.read_bytes()).hexdigest()

    assert script.main(["--apply"]) == 0
    assert capsys.readouterr().out.strip() == "read only: nothing was changed"
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before_sha

    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "sha_match=False" in out
    assert "input_sha256 mismatch" in out
    assert "ERROR (missing raw_output)" in out
    assert "missing_job" in out
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before_sha


def test_missing_db_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "nope.sqlite"))
    assert script.main([]) == 2
    assert "no database" in capsys.readouterr().out


def test_repair_guard_and_path_stops_accept_it():
    assert repair_guard.check("show_degree_hir1144.py") is None
    assert (
        merge_reviewed.path_stops(
            ["scripts/show_degree_hir1144.py", "tests/test_show_degree_hir1144.py"]
        )
        == []
    )

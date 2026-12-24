"""Tests for scripts/show_german_hir888.py (HIR-888): read-only German diagnostic."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

from app import db
from app.extract import extraction_input
from scripts import merge_reviewed, repair_guard
from scripts import show_german_hir888 as script


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _insert_job(
    conn,
    *,
    job_id: int,
    company: str = "Acme GmbH",
    title: str = "AI Engineer",
    text: str,
    german: str | None = None,
    german_basis: str | None = None,
    german_signal: str | None = None,
    extracted_version: str | None = "x2-test",
    read_version: str | None = "x2-test",
    days: int = 1,
    duplicate_of: int | None = None,
):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen, extracted_version, read_version, duplicate_of,"
        " german, german_basis, german_signal)"
        " VALUES (?, ?, ?, ?, 'Berlin', 'Berlin', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
            german,
            german_basis,
            german_signal,
        ),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'jsearch', ?, ?, ?, ?)",
        (job_id, f"src-{job_id}", f"https://example.com/{job_id}", _ago(days + 2), _ago(days)),
    )


def _insert_log(
    conn,
    *,
    job_id: int,
    raw_output: str,
    title: str = "AI Engineer",
    text: str = "",
    extractor_version: str = "x2-test",
    model: str = "claude-haiku-5-5",
    created_at: str | None = None,
    input_sha256: str | None = None,
):
    sha = (
        input_sha256
        if input_sha256 is not None
        else hashlib.sha256(extraction_input(title, text).encode("utf-8")).hexdigest()
    )
    conn.execute(
        "INSERT INTO extraction_log"
        " (job_id, extractor_version, taxonomy_version, model, created_at, raw_output, usage, input_sha256)"
        " VALUES (?, ?, 1, ?, ?, ?, '{}', ?)",
        (job_id, extractor_version, model, created_at or _ago(0), raw_output, sha),
    )


def _snapshot(path) -> tuple[str, list[tuple], list[tuple]]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    conn = db.connect_readonly(path)
    try:
        jobs = [
            tuple(r)
            for r in conn.execute(
                "SELECT id, german, german_basis, german_signal FROM job ORDER BY id"
            )
        ]
        logs = [
            tuple(r)
            for r in conn.execute("SELECT id, job_id, raw_output FROM extraction_log ORDER BY id")
        ]
    finally:
        conn.close()
    return digest, jobs, logs


def _build_db(tmp_path):
    p = tmp_path / "hir888.sqlite"
    c = db.connect(str(p))
    db.migrate(c)

    # 1178: model returned not mentioned (german=null) despite German text
    text_1178 = "We are hiring an AI Engineer. Verhandlungssichere Deutschkenntnisse (C1) sind Voraussetzung."
    _insert_job(c, job_id=1178, company="Alpha AG", title="AI Engineer", text=text_1178)
    _insert_log(
        c,
        job_id=1178,
        title="AI Engineer",
        text=text_1178,
        extractor_version="x2-old",
        created_at="2026-12-01T10:00:00Z",
        raw_output=json.dumps(
            {
                "german": "nice_to_have",
                "german_basis": "stated",
                "german_signal": "Deutschkenntnisse",
            }
        ),
    )
    _insert_log(
        c,
        job_id=1178,
        title="AI Engineer",
        text=text_1178,
        extractor_version="x2-mid",
        created_at="2026-12-10T10:00:00Z",
        raw_output=json.dumps({"german": None, "german_basis": None, "german_signal": None}),
    )
    _insert_log(
        c,
        job_id=1178,
        title="AI Engineer",
        text=text_1178,
        extractor_version="x2-new",
        created_at="2026-12-20T10:00:00Z",
        raw_output=json.dumps({"german": None, "german_basis": None, "german_signal": None}),
    )

    # 1680: HTML tag splits quoted German phrase
    text_1680 = "<p><strong>Fluency in German</strong> and English is required.</p>"
    _insert_job(c, job_id=1680, company="Beta GmbH", title="ML Engineer", text=text_1680)
    _insert_log(
        c,
        job_id=1680,
        title="ML Engineer",
        text=text_1680,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Fluency in German and English is required.",
            }
        ),
    )

    # 4624: paraphrased/mismatched quote dropped for non-HTML reason
    text_4624 = "Candidates must speak German at C1 level with customers."
    _insert_job(c, job_id=4624, company="Gamma SE", title="Data Scientist", text=text_4624)
    _insert_log(
        c,
        job_id=4624,
        title="Data Scientist",
        text=text_4624,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Fluent German is required for client calls.",
            }
        ),
    )

    # 4622: already stored as required
    text_4622 = "German (B2/C1) is required for this role."
    _insert_job(
        c,
        job_id=4622,
        company="Delta GmbH",
        title="Backend AI Engineer",
        text=text_4622,
        german="required",
        german_basis="stated",
        german_signal="German (B2/C1) is required",
    )
    _insert_log(
        c,
        job_id=4622,
        title="Backend AI Engineer",
        text=text_4622,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "German (B2/C1) is required",
            }
        ),
    )

    # 9001: malformed JSON raw_output
    text_9001 = "Fluent German required."
    _insert_job(c, job_id=9001, company="Epsilon", title="AI Dev", text=text_9001)
    _insert_log(c, job_id=9001, title="AI Dev", text=text_9001, raw_output="{not valid json")

    # 9002: no extraction_log rows
    _insert_job(
        c, job_id=9002, company="Zeta", title="NLP Engineer", text="Muttersprachliches Deutsch."
    )

    c.commit()
    c.close()
    return p


def test_classifies_all_default_target_jobs_and_caps_logs(tmp_path, capsys):
    p = _build_db(tmp_path)
    before = _snapshot(p)

    assert script.main(["--db", str(p)]) == 0
    out = capsys.readouterr().out

    # 1178: model_returned_not_mentioned, only latest 2 logs shown
    assert "== #1178: Alpha AG · AI Engineer [open]" in out
    assert "root_cause: model_returned_not_mentioned" in out
    assert "x2-new" in out
    assert "x2-mid" in out
    assert "x2-old" not in out
    assert "Verhandlungssichere Deutschkenntnisse (C1)" in out

    # 1680: HTML tag splits quoted German phrase -> quote_check_dropped_html
    assert "== #1680: Beta GmbH · ML Engineer [open]" in out
    assert "description_text has HTML/entities: yes" in out
    assert "<strong>" in out
    assert "root_cause: quote_check_dropped_html" in out
    assert "parse_german(extraction_input): None (not mentioned)" in out
    assert "parse_german(stripped_text):    requirement='required'" in out

    # 4624: paraphrased quote -> quote_check_dropped_other
    assert "== #4624: Gamma SE · Data Scientist [open]" in out
    assert "description_text has HTML/entities: no" in out
    assert "root_cause: quote_check_dropped_other" in out

    # 4622: already_required
    assert "== #4622: Delta GmbH · Backend AI Engineer [open]" in out
    assert "stored german: 'required'" in out
    assert "root_cause: already_required" in out

    assert out.strip().endswith("read only: nothing was changed")
    assert _snapshot(p) == before


def test_missing_job_malformed_log_and_no_log(tmp_path, capsys):
    p = _build_db(tmp_path)
    assert script.main(["--db", str(p), "--ids", "999999", "9001", "9002"]) == 0
    out = capsys.readouterr().out

    assert "== #999999: not in the database" in out
    assert "root_cause: missing_job" in out

    assert "== #9001: Epsilon · AI Dev [open]" in out
    assert "malformed JSON" in out
    assert "root_cause: invalid_log" in out

    assert "== #9002: Zeta · NLP Engineer [open]" in out
    assert "extraction_log: (none)" in out
    assert "root_cause: no_log" in out

    assert out.strip().endswith("read only: nothing was changed")


def test_apply_is_readonly_noop_and_comma_ids(tmp_path, monkeypatch, capsys):
    p = _build_db(tmp_path)
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    before = _snapshot(p)

    assert script.main(["--apply"]) == 0
    out = capsys.readouterr().out
    assert out.strip() == "read only: nothing was changed"
    assert _snapshot(p) == before

    assert script.main(["--ids", "1680,4622"]) == 0
    out = capsys.readouterr().out
    assert "== #1680:" in out
    assert "== #4622:" in out
    assert "== #1178:" not in out
    assert _snapshot(p) == before


def test_missing_db_exits_2(tmp_path, capsys):
    assert script.main(["--db", str(tmp_path / "does-not-exist.sqlite")]) == 2
    assert "no database" in capsys.readouterr().out


def test_repair_guard_and_path_stops_accept_it():
    assert repair_guard.check("show_german_hir888.py") is None
    assert (
        merge_reviewed.path_stops(
            ["scripts/show_german_hir888.py", "tests/test_show_german_hir888.py"]
        )
        == []
    )


def test_german_re_ignores_b2b_b2c_ec1_rc1_noise():
    noise = " ".join(f"We build B2B B2C EC1 RC1 platform {i}." for i in range(10))
    text = f"{noise} Strong Deutschkenntnisse (B2/C1) required."
    snippets, total = script.german_snippets(text)
    assert total == 1
    assert len(snippets) == 1
    assert "Deutschkenntnisse (B2/C1)" in snippets[0]
    assert "B2B platform 0" not in snippets[0]
    assert "EC1 RC1 platform 0" not in snippets[0]


def test_input_sha_mismatch_escaped_tags_mark_non_stated_and_sanitization(tmp_path, capsys):
    p = tmp_path / "extra.sqlite"
    c = db.connect(str(p))
    db.migrate(c)

    # 7001: input_sha256 mismatch with old signal matching current text
    text_7001 = "Fluent German required."
    _insert_job(c, job_id=7001, company="Old\nCorp", title="AI\nLead", text=text_7001)
    _insert_log(
        c,
        job_id=7001,
        title="AI\nLead",
        text=text_7001,
        input_sha256="deadbeef" * 8,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Fluent German required.",
            }
        ),
    )

    # 7002: input_sha256 mismatch with old signal NOT matching current text
    text_7002 = "English only."
    _insert_job(c, job_id=7002, text=text_7002)
    _insert_log(
        c,
        job_id=7002,
        text=text_7002,
        input_sha256="cafebabe" * 8,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "German required.",
            }
        ),
    )

    # 7003: escaped single tag &lt;br&gt;
    text_7003 = "German &lt;br&gt; required"
    _insert_job(c, job_id=7003, text=text_7003)
    _insert_log(
        c,
        job_id=7003,
        text=text_7003,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "German required",
            }
        ),
    )

    # 7004: non-_TAG <mark> tag
    text_7004 = "<mark>Fluency in German</mark> is required."
    _insert_job(c, job_id=7004, text=text_7004)
    _insert_log(
        c,
        job_id=7004,
        text=text_7004,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Fluency in German is required.",
            }
        ),
    )

    # 7005: legacy non-stated basis ('inferred')
    text_7005 = "Wir entwickeln KI-Systeme in Berlin."
    _insert_job(c, job_id=7005, text=text_7005)
    _insert_log(
        c,
        job_id=7005,
        text=text_7005,
        raw_output=json.dumps(
            {"german": "required", "german_basis": "inferred", "german_signal": None}
        ),
    )

    # 7006: empty input_sha256 guarded cleanly
    text_7006 = "Fluent German required."
    _insert_job(c, job_id=7006, text=text_7006)
    _insert_log(
        c,
        job_id=7006,
        text=text_7006,
        input_sha256="",
        raw_output=json.dumps({"german": None, "german_basis": None, "german_signal": None}),
    )

    c.commit()
    c.close()

    assert (
        script.main(["--db", str(p), "--ids", "7001", "7002", "7003", "7004", "7005", "7006"]) == 0
    )
    out = capsys.readouterr().out

    assert "== #7001: Old Corp · AI Lead [open]" in out
    assert "old signal matches current extraction_input" in out
    assert "old signal does not match current text" in out
    assert out.count("root_cause: input_changed_since_log") == 2

    assert "== #7003:" in out
    assert "== #7004:" in out
    assert out.count("root_cause: quote_check_dropped_html") == 2

    assert "== #7005:" in out
    assert "root_cause: non_stated_basis" in out

    assert "== #7006:" in out
    assert "input_sha256=(missing)" in out
    assert "root_cause: model_returned_not_mentioned" in out


def test_empty_env_db_and_delimiter_only_ids(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", "")
    assert script.main([]) == 2
    assert "no database at data/hiring-radar.db" in capsys.readouterr().out

    p = tmp_path / "db.sqlite"
    c = db.connect(str(p))
    db.migrate(c)
    c.commit()
    c.close()

    assert script.main(["--db", str(p), "--ids", ",,,"]) == 2
    assert "invalid job id" in capsys.readouterr().out


def test_strip_html_and_confluent_regressions(tmp_path, capsys):
    # Escaped <script> (bare or inside <p>) must NOT trigger _SKIP truncation
    escaped_script = "Defend against &lt;script&gt; XSS. Fluent German required."
    assert (
        script.strip_html_diagnostic(escaped_script)
        == "Defend against <script> XSS. Fluent German required."
    )
    wrapped_script = "<p>Defend against &lt;script&gt; XSS.</p><p>Fluent German required.</p>"
    assert "Fluent German required." in script.strip_html_diagnostic(wrapped_script)

    # Table cells become space-separated (with or without outer <table>)
    assert (
        script.strip_html_diagnostic("<table><tr><td>German</td><td>required</td></tr></table>")
        == "German required"
    )
    assert script.strip_html_diagnostic("<td>German</td><td>required</td>") == "German required"

    # Generics, hyphenated placeholders, and abbreviations must not look like HTML; multiline tags do
    assert script._html_report("Scala Either<A, B> and fluent German required.") == (False, "no")
    assert script._html_report("Build <data-pipeline> in <time-zone> <i.e.> fast.") == (False, "no")
    assert script._html_report("<span\nclass='x'>German</span> required")[0] is True

    # Double-escaped entity unescapes only once
    assert (
        script.strip_html_diagnostic("German &amp;amp; English required")
        == "German &amp; English required"
    )
    assert (
        script.strip_html_diagnostic("<p>German &amp;amp; English required</p>")
        == "German &amp; English required"
    )

    # Confluent must NOT match GERMAN_RE, while fluent/fluently still do
    snippets, total = script.german_snippets("Confluent Kafka experience required; English only.")
    assert total == 0
    assert snippets == []
    assert script.german_snippets("You speak fluently with clients.")[1] == 1

    # C++ generic <int> must NOT trigger desc_has_html or quote_check_dropped_html
    cpp_text = "C++ std::vector<int> and fluent German required."
    has_html, summary = script._html_report(cpp_text)
    assert has_html is False
    assert summary == "no"
    assert script.strip_html_diagnostic(cpp_text) == cpp_text

    p = tmp_path / "cpp.sqlite"
    c = db.connect(str(p))
    db.migrate(c)
    _insert_job(c, job_id=8001, text=cpp_text)
    _insert_log(
        c,
        job_id=8001,
        text=cpp_text,
        raw_output=json.dumps(
            {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "fluent German is mandatory",
            }
        ),
    )
    c.commit()
    c.close()

    assert script.main(["--db", str(p), "--ids", "8001"]) == 0
    out = capsys.readouterr().out
    assert "description_text has HTML/entities: no" in out
    assert "root_cause: quote_check_dropped_other" in out
    assert "quote_check_dropped_html" not in out

"""Unit tests for scripts/export_goldens_hir816_hir1336.py and the manual eval workflows."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest
import yaml

from app import db
from scripts import export_goldens_hir816_hir1336 as exporter
from scripts import repair_guard, repair_report

ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-29T06:00:00Z"
RECENT = "2026-12-28T12:00:00Z"
OLD = "2026-10-01T12:00:00Z"


def _en_desc(tag: str) -> str:
    return (
        f"We are hiring a Data Engineer ({tag}) to build reliable batch and streaming pipelines "
        "with Python, SQL, Apache Spark, dbt, and Airflow on cloud infrastructure. You will work "
        "with analytics and platform teams to design schemas, maintain data quality checks, and "
        "operate production data platforms at scale with strong engineering discipline and tests. "
        "Requirements: solid experience with SQL, Python, orchestration, and data warehousing."
    )


def _de_desc(tag: str) -> str:
    return (
        f"Wir suchen eine erfahrene Data Engineer Person ({tag}) für die Entwicklung und den "
        "Betrieb unserer modernen Datenplattform. Du arbeitest eng mit dem Team bei der Pflege "
        "von Datenpipelines, der Modellierung im Data Warehouse und der Qualitätssicherung der "
        "Datenströme. Deine Aufgaben umfassen die Konzeption und den Aufbau von ETL-Strecken mit "
        "Python, SQL, dbt und Airflow sowie die Zusammenarbeit mit den Fachabteilungen im Haus."
    )


def _insert_job(
    conn: sqlite3.Connection,
    *,
    job_id: int,
    company: str = "Acme Data",
    title: str = "Data Engineer",
    city: str | None = "Berlin",
    description_text: str,
    first_seen: str = RECENT,
    last_seen: str = RECENT,
    family: str = "data-engineer",
    read_version: str | None = "x2-test",
    extracted_version: str | None = "x2-test",
    duplicate_of: int | None = None,
    seniority: str | None = "mid",
    seniority_basis: str | None = "stated",
    german: str | None = None,
    german_basis: str | None = None,
    degree: str | None = "bachelor",
    degree_requirement: str | None = "required",
    places: list[str] | None = None,
    skills: list[tuple[str, str, str, int | None]] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO job (
            id, company, title, title_key, city, location_raw, description_text,
            first_seen, last_seen, created_at, family, read_version, extracted_version,
            duplicate_of, seniority, seniority_basis, german, german_basis,
            degree, degree_requirement
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            company,
            title,
            title.lower(),
            city,
            city,
            description_text,
            first_seen,
            last_seen,
            first_seen,
            family,
            read_version,
            extracted_version,
            duplicate_of,
            seniority,
            seniority_basis,
            german,
            german_basis,
            degree,
            degree_requirement,
        ),
    )
    for place in places if places is not None else ([city] if city else []):
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
        )
    for skill_id, requirement, raw_text, alt_group in skills or []:
        conn.execute(
            """
            INSERT INTO skill_mention (
                job_id, skill_id, requirement, raw_text, taxonomy_version,
                extractor_version, alternative_group
            ) VALUES (?, ?, ?, ?, 'v22', 'x2-test', ?)
            """,
            (job_id, skill_id, requirement, raw_text, alt_group),
        )


def _seed_db(conn: sqlite3.Connection, goldens_dir: Path) -> dict[str, str]:
    db.migrate(conn)

    # Section 1: exact HIR-816 target IDs (with multiline + backticks on one row).
    for idx, jid in enumerate(exporter.HIR816_TARGET_IDS):
        desc = (
            f"HIR-816 posting {jid}\n```python\nprint({jid})\n```\u2028Line after sep\u2029End"
            if idx == 0
            else f"HIR-816 posting {jid}: Senior AI Engineer working with Python, AWS, or GCP."
        )
        _insert_job(
            conn,
            job_id=jid,
            company=f"TargetCo {jid}",
            title=f"AI Engineer {jid}",
            city="Berlin" if idx % 2 == 0 else "New York",
            description_text=desc,
            family="ai-engineer",
            last_seen=RECENT if idx % 2 == 0 else OLD,
            first_seen=RECENT if idx % 2 == 0 else OLD,
            seniority="senior",
            seniority_basis="stated",
            german="required" if idx == 0 else "nice_to_have",
            german_basis="stated",
            degree="master" if idx == 1 else "bachelor",
            degree_requirement="nice_to_have" if idx == 1 else "required",
            skills=[
                ("python", "required", "Python", None),
                ("aws", "required", "AWS or GCP", 1),
                ("gcp", "required", "AWS or GCP", 1),
            ],
        )

    # Golden & excluded fixtures to verify exclusion by source_sha256.
    goldens_dir.mkdir(parents=True, exist_ok=True)
    golden_desc = _en_desc("already-golden")
    golden_sha = hashlib.sha256(golden_desc.encode("utf-8")).hexdigest()
    (goldens_dir / "golden_901.json").write_text(
        json.dumps({"id": "golden_901", "split": "dev", "source_sha256": golden_sha}),
        encoding="utf-8",
    )
    excluded_desc = _de_desc("already-excluded")
    excluded_sha = hashlib.sha256(excluded_desc.encode("utf-8")).hexdigest()
    (goldens_dir / "excluded.json").write_text(
        json.dumps({"excluded": [{"golden_id": "golden_902", "source_sha256": excluded_sha}]}),
        encoding="utf-8",
    )

    # Section 2 candidates that MUST be excluded:
    _insert_job(
        conn,
        job_id=5001,
        company="GoldenDupCo",
        city="Berlin",
        description_text=golden_desc,
        skills=[("python", "required", "Python", None)],
    )
    _insert_job(
        conn,
        job_id=5002,
        company="ExcludedDupCo",
        city="Berlin",
        description_text=excluded_desc,
        skills=[("python", "required", "Python", None)],
    )
    _insert_job(
        conn,
        job_id=5003,
        company="ShortDescCo",
        city="Berlin",
        description_text="Too short for golden export.",
    )
    _insert_job(
        conn,
        job_id=5004,
        company="RetiredDupCo",
        city="Berlin",
        description_text=_en_desc("retired-duplicate"),
        duplicate_of=2240,
    )
    _insert_job(
        conn,
        job_id=5005,
        company="WrongFamilyCo",
        city="Berlin",
        family="ml-engineer",
        description_text=_en_desc("wrong-family"),
    )

    # Berlin German (5 distinct companies) + Berlin English (5 distinct companies)
    for i in range(5):
        _insert_job(
            conn,
            job_id=6000 + i,
            company=f"BerlinDE-{i}",
            title=f"Data Engineer DE {i}",
            city="Berlin",
            description_text=_de_desc(f"berlin-de-{i}"),
            skills=[("sql", "required", "SQL", None), ("dbt", "required", "dbt", None)],
        )
    for i in range(5):
        _insert_job(
            conn,
            job_id=6100 + i,
            company=f"BerlinEN-{i}",
            title=f"Data Engineer EN {i}",
            city="Berlin",
            description_text=_en_desc(f"berlin-en-{i}"),
            skills=[("python", "required", "Python", None)],
        )
    # Duplicate company in Berlin (should not crowd out unique companies)
    _insert_job(
        conn,
        job_id=6199,
        company="BerlinEN-0",
        title="Second Role Same Company",
        city="Berlin",
        description_text=_en_desc("berlin-dup-company"),
        skills=[("python", "required", "Python", None)],
    )
    # Identical text duplicate in New York (same sha256 as 6200)
    ny_zero_desc = _en_desc("ny-en-0")
    for i in range(7):
        _insert_job(
            conn,
            job_id=6200 + i,
            company=f"NewYorkCo-{i}",
            title=f"Senior Data Engineer NY {i}",
            city="New York",
            description_text=ny_zero_desc if i == 0 else _en_desc(f"ny-en-{i}"),
            skills=[("airflow", "required", "Airflow", None)],
        )
    _insert_job(
        conn,
        job_id=6299,
        company="NewYorkSameTextCo",
        title="Same Text NY",
        city="New York",
        description_text=ny_zero_desc,
        skills=[("airflow", "required", "Airflow", None)],
    )

    # Diverse cities: Frankfurt (DE), Munich (DE), London (EN), San Francisco (EN), Remote (EU) (EN)
    diverse_specs = [
        (6301, "FrankfurtCo", "Frankfurt", _de_desc("frankfurt")),
        (6302, "MunichCo", "Munich", _de_desc("munich")),
        (6303, "LondonCo", "London", _en_desc("london")),
        (6304, "SFCo", "San Francisco", _en_desc("sf")),
        (6305, "RemoteEUCo", "Remote (EU)", _en_desc("remote-eu")),
        (6306, "ZurichCo", "Zurich", _de_desc("zurich")),
    ]
    for jid, company, city, desc in diverse_specs:
        _insert_job(
            conn,
            job_id=jid,
            company=company,
            title=f"Data Engineer {city}",
            city=city,
            description_text=desc,
            skills=[("spark", "nice_to_have", "Apache Spark", None)],
        )

    conn.commit()
    return {"golden_sha": golden_sha, "excluded_sha": excluded_sha}


def _parse_json_lines(lines: list[str]) -> list[dict]:
    return [json.loads(line) for line in lines if line.startswith("{")]


def test_export_both_sections_stratification_exclusions_and_sanitization(tmp_path: Path) -> None:
    goldens_dir = tmp_path / "goldens"
    conn = db.connect(":memory:")
    try:
        shas = _seed_db(conn, goldens_dir)
        lines = exporter.run_export_conn(conn, now=NOW, goldens_dir=goldens_dir)
    finally:
        conn.close()

    output = "\n".join(lines)
    assert len(lines) < 50
    assert len(lines) < repair_report.MAX_LINES - 300
    assert "```" not in output
    assert "\u2028" not in output
    assert "\u2029" not in output

    records = _parse_json_lines(lines)
    sec1 = [r for r in records if r["section"] == "hir-816"]
    sec2 = [r for r in records if r["section"] == "hir-1336"]

    # Section 1 assertions: exact 6 target IDs in order, full fields, exact sha256, skill_mentions.
    assert [r["id"] for r in sec1] == list(exporter.HIR816_TARGET_IDS)
    first = sec1[0]
    assert first["id"] == 2240
    assert first["status"] == "open"
    assert first["seniority"] == "senior"
    assert first["seniority_basis"] == "stated"
    assert first["german"] == "required"
    assert first["german_basis"] == "stated"
    assert first["degree"] == "bachelor"
    assert first["degree_requirement"] == "required"
    assert "```python" in first["description_text"]
    assert "\u2028" in first["description_text"]
    assert (
        first["source_sha256"]
        == hashlib.sha256(first["description_text"].encode("utf-8")).hexdigest()
    )
    assert first["skill_mentions"] == [
        {
            "skill_id": "aws",
            "requirement": "required",
            "raw_text": "AWS or GCP",
            "alternative_group": 1,
        },
        {
            "skill_id": "gcp",
            "requirement": "required",
            "raw_text": "AWS or GCP",
            "alternative_group": 1,
        },
        {
            "skill_id": "python",
            "requirement": "required",
            "raw_text": "Python",
            "alternative_group": None,
        },
    ]
    assert sec1[1]["status"] == "closed"

    # Section 2 assertions: 20 stratified data-engineer jobs.
    assert len(sec2) == 20
    sec2_ids = {r["id"] for r in sec2}
    sec2_shas = {r["source_sha256"] for r in sec2}
    assert len(sec2_shas) == 20  # no duplicate description hashes
    assert shas["golden_sha"] not in sec2_shas
    assert shas["excluded_sha"] not in sec2_shas
    assert sec2_ids.isdisjoint({5001, 5002, 5003, 5004, 5005})
    assert len(sec2_ids & {6100, 6199}) <= 1  # duplicate company BerlinEN-0 deduplicated
    assert len(sec2_ids & {6200, 6299}) <= 1  # duplicate description sha256 deduplicated

    # Company deduplication and stratification: 15 Berlin+NY + 5 diverse cities, DE+EN mixed.
    companies = {r["company"] for r in sec2}
    assert len(companies) == 20
    berlin_ny = [r for r in sec2 if r["city"] in ("Berlin", "New York")]
    other = [r for r in sec2 if r["city"] not in ("Berlin", "New York")]
    assert len(berlin_ny) == 15
    assert len(other) == 5
    assert len({r["city"] for r in other}) == 5
    assert sum(1 for r in sec2 if exporter._is_german(r["description_text"])) >= 4
    assert sum(1 for r in sec2 if not exporter._is_german(r["description_text"])) >= 10
    assert all(r["family"] == "data-engineer" for r in sec2)
    assert all(len(r["skill_mentions"]) >= 1 for r in sec2)

    # Render through repair_report to confirm Linear comment stays intact with no truncation.
    rendered = repair_report.comment(
        "export_goldens_hir816_hir1336.py",
        "dry",
        0,
        output,
        "https://github.com/chandlershortlidge/hiring-radar/actions/runs/1",
    )
    assert "earlier lines cut" not in rendered
    assert "=== HIR-816:" in rendered
    assert "=== HIR-1336:" in rendered


def test_export_handles_missing_hir816_ids_and_small_db(tmp_path: Path) -> None:
    conn = db.connect(":memory:")
    try:
        db.migrate(conn)
        _insert_job(conn, job_id=2240, company="OnlyOne", description_text=_en_desc("only"))
        conn.commit()
        lines = exporter.run_export_conn(conn, now=NOW, goldens_dir=tmp_path / "empty")
    finally:
        conn.close()
    text = "\n".join(lines)
    assert "=== HIR-816: target jobs (1/6) ===" in text
    assert "missing_ids=[135, 3990, 4153, 4155, 2852]" in text
    assert "=== HIR-1336: stratified data-engineer jobs (selected=1/20" in text


def test_repair_guard_accepts_export_script() -> None:
    assert repair_guard.check("export_goldens_hir816_hir1336.py") is None


def test_cli_db_flag_env_and_apply_noop(tmp_path: Path, monkeypatch, capsys) -> None:
    db_path = tmp_path / "live.db"
    goldens_dir = tmp_path / "goldens"
    conn = db.connect(db_path)
    try:
        _seed_db(conn, goldens_dir)
    finally:
        conn.close()

    before_bytes = db_path.read_bytes()
    monkeypatch.setattr(exporter, "GOLDENS_DIR", goldens_dir)

    assert exporter.main(["--db", str(db_path)]) == 0
    out = capsys.readouterr().out
    assert "=== HIR-816: target jobs (6/6) ===" in out
    assert "=== HIR-1336: stratified data-engineer jobs (selected=20/20" in out
    assert db_path.read_bytes() == before_bytes

    assert exporter.main(["--db", str(db_path), "--apply"]) == 0
    assert "read-only export; nothing modified" in capsys.readouterr().out
    assert db_path.read_bytes() == before_bytes

    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "missing.db"))
    assert exporter.main([]) == 2


def _load_workflow(name: str) -> dict:
    path = ROOT / ".github" / "workflows" / name
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _on_block(wf: dict) -> dict:
    return wf.get("on") or wf.get(True)


def test_eval_experiment_workflow_contract_and_guards(tmp_path: Path) -> None:
    wf = _load_workflow("eval-experiment.yml")
    on = _on_block(wf)
    assert list(on.keys()) == ["workflow_dispatch"]
    inputs = on["workflow_dispatch"]["inputs"]
    assert set(inputs.keys()) == {
        "ref",
        "split",
        "i_am_releasing",
        "model",
        "repeats",
        "pr",
        "prompt_trial",
        "extras_judge",
        "judge_model",
        "judge_existing_run",
    }
    assert inputs["split"]["options"] == ["dev", "heldout"]
    assert inputs["model"]["options"] == ["claude-haiku-5-5", "claude-sonnet-5-5"]

    job = wf["jobs"]["eval-experiment"]
    assert job["timeout-minutes"] == 120
    steps = {s.get("name"): s for s in job["steps"]}
    assert (
        "evals/experiments/$run_id" in steps["Run eval and move result to evals/experiments"]["run"]
    )
    upload = steps["Upload experiment artifact"]
    assert upload["if"].startswith("always()")
    assert upload["with"]["retention-days"] == 30
    summary_run = steps["Build score table and cost summary"]["run"]
    assert "git fetch -q origin main" in summary_run
    assert summary_run.index("git fetch -q origin main") < summary_run.index(
        "scripts/eval_table.py"
    )

    # Exercise the workflow's own validation step for heldout safety & repeats bounds.
    validate_script = steps["Validate inputs and resolve target ref"]["run"]
    gh_out = tmp_path / "gh_out"
    gh_out.write_text("")
    base_env = {
        **os.environ,
        "GITHUB_OUTPUT": str(gh_out),
        "REPO": "chandlershortlidge/hiring-radar",
        "INPUT_REF": "main",
        "SPLIT": "heldout",
        "I_AM_RELEASING": "false",
        "MODEL": "claude-haiku-5-5",
        "REPEATS": "3",
        "PR": "",
    }
    r = subprocess.run(
        ["bash", "-e", "-c", validate_script], env=base_env, capture_output=True, text=True
    )
    assert r.returncode != 0
    assert "i_am_releasing=true" in r.stdout

    bad_repeats = {**base_env, "SPLIT": "dev", "REPEATS": "6"}
    r2 = subprocess.run(
        ["bash", "-e", "-c", validate_script], env=bad_repeats, capture_output=True, text=True
    )
    assert r2.returncode != 0

    ok_heldout = {**base_env, "I_AM_RELEASING": "true"}
    r3 = subprocess.run(
        ["bash", "-e", "-c", validate_script], env=ok_heldout, capture_output=True, text=True
    )
    assert r3.returncode == 0
    assert "checkout_ref=main" in gh_out.read_text()


def test_review_eval_workflow_contract_and_guards(tmp_path: Path) -> None:
    wf = _load_workflow("review-eval.yml")
    on = _on_block(wf)
    assert list(on.keys()) == ["workflow_dispatch"]
    inputs = on["workflow_dispatch"]["inputs"]
    assert set(inputs.keys()) == {
        "run_id",
        "agent",
        "memory",
        "reviewer",
        "model",
        "cases",
        "mode",
        "jobs",
    }
    assert inputs["run_id"]["required"] is True
    assert inputs["agent"]["options"] == ["bug-hunter", "reviewer"]
    assert inputs["mode"]["options"] == ["hunt", "live"]

    job = wf["jobs"]["review-eval"]
    assert job["timeout-minutes"] == 120
    steps = job["steps"]
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["ref"] == "main"
    node_step = next(s for s in steps if s.get("uses", "").startswith("actions/setup-node@"))
    assert str(node_step["with"]["node-version"]) == "22"

    by_name = {s.get("name"): s for s in steps}
    assert "@anthropic-ai/claude-code" in by_name["Install Claude Code CLI"]["run"]
    assert "claude --version" in by_name["Install Claude Code CLI"]["run"]
    assert by_name["Validate inputs and API key"]["id"] == "validate"
    upload = by_name["Upload review eval results artifact"]
    assert upload["if"] == "always() && steps.validate.outcome == 'success'"
    assert upload["with"]["retention-days"] == 30

    validate_script = by_name["Validate inputs and API key"]["run"]
    base_env = {
        **os.environ,
        "RUN_ID": "2026-12-29-test",
        "JOBS": "4",
        "CASES": "460,483",
        "ANTHROPIC_API_KEY": "sk-test",
    }
    assert (
        subprocess.run(
            ["bash", "-e", "-c", validate_script], env=base_env, capture_output=True
        ).returncode
        == 0
    )
    for bad_env in (
        {**base_env, "RUN_ID": "../escape"},
        {**base_env, "JOBS": "9"},
        {**base_env, "CASES": "460;rm -rf /"},
        {**base_env, "ANTHROPIC_API_KEY": ""},
    ):
        assert (
            subprocess.run(
                ["bash", "-e", "-c", validate_script], env=bad_env, capture_output=True
            ).returncode
            != 0
        )


@pytest.mark.parametrize("workflow", ["eval-experiment.yml", "review-eval.yml"])
def test_new_workflows_do_not_trigger_merge_reviewed_stops(workflow: str) -> None:
    from scripts import merge_reviewed

    names = [
        "scripts/export_goldens_hir816_hir1336.py",
        f".github/workflows/{workflow}",
        "tests/test_export_goldens_hir816_hir1336.py",
    ]
    patches = {
        name: "\n".join(
            "+" + line for line in (ROOT / name).read_text(encoding="utf-8").splitlines()
        )
        for name in names
    }
    assert merge_reviewed.path_stops(names, patches) == []
    assert merge_reviewed.scope_creep_stops({}, names, patches) == []

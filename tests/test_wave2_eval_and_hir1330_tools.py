"""Unit tests for Wave 2 eval tooling and HIR-1330 zero-skill audit.

Covers:
  1. `.github/workflows/eval-experiment.yml` new inputs, concurrency isolation,
     and path-traversal guards.
  2. `scripts/judge_extras_run.py` end-to-end with mocked Anthropic client, exact
     `app.extras_judge.judge_golden` invocation, tally, reports, and `--max-eur` cap.
  3. `scripts/audit_hir1330_zero_skills.py` read-only DB access, exact Rule-18
     filtering, breakdown counts, extraction_log classification, priority profiles,
     and `--apply` no-op.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app import db, extras_judge, invariants
from scripts import audit_hir1330_zero_skills as audit_script
from scripts import judge_extras_run as judge_script
from scripts import merge_reviewed, repair_guard

ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-29T12:00:00Z"
RECENT = "2026-12-28T12:00:00Z"
OLD = "2026-10-01T12:00:00Z"
CURRENT_VER = "x2-029b652215"


def _load_workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _on_block(wf: dict) -> dict:
    return wf.get("on") or wf.get(True)


# --- 1. .github/workflows/eval-experiment.yml -----------------------------------------------


def test_eval_experiment_wave2_inputs_concurrency_and_steps() -> None:
    wf = _load_workflow("eval-experiment.yml")
    on = _on_block(wf)
    assert list(on.keys()) == ["workflow_dispatch"]

    inputs = on["workflow_dispatch"]["inputs"]
    for key in ("prompt_trial", "extras_judge", "judge_model", "judge_existing_run"):
        assert key in inputs
    assert inputs["prompt_trial"]["type"] == "string"
    assert inputs["prompt_trial"]["default"] == ""
    assert inputs["extras_judge"]["type"] == "boolean"
    assert inputs["extras_judge"]["default"] is False
    assert inputs["judge_model"]["type"] == "string"
    assert inputs["judge_model"]["default"] == ""
    assert inputs["judge_existing_run"]["type"] == "string"
    assert inputs["judge_existing_run"]["default"] == ""

    # Multiple prompt trials and standalone judge runs must get distinct concurrency groups.
    group = wf["concurrency"]["group"]
    assert "inputs.prompt_trial" in group
    assert "inputs.judge_existing_run" in group
    assert wf["concurrency"]["cancel-in-progress"] is False

    steps = {s.get("name"): s for s in wf["jobs"]["eval-experiment"]["steps"]}
    run_step = steps["Run eval and move result to evals/experiments"]
    assert run_step["if"] == "inputs.judge_existing_run == ''"
    assert "--prompt-trial" in run_step["run"]
    assert "--extras-judge" in run_step["run"]
    assert "--judge-model" in run_step["run"]

    judge_step = steps["Judge extras on existing run"]
    assert judge_step["if"] == "inputs.judge_existing_run != ''"
    assert "scripts/judge_extras_run.py" in judge_step["run"]
    assert "GITHUB_STEP_SUMMARY" in judge_step["run"]

    judge_upload = steps["Upload extras judge artifact"]
    assert judge_upload["if"].startswith("always()")
    assert judge_upload["with"]["retention-days"] == 30
    assert judge_upload["with"]["name"].startswith("extras-judge-")


def test_eval_experiment_validate_step_rejects_traversal_and_conflicts(tmp_path: Path) -> None:
    wf = _load_workflow("eval-experiment.yml")
    steps = {s.get("name"): s for s in wf["jobs"]["eval-experiment"]["steps"]}
    validate_script = steps["Validate inputs and resolve target ref"]["run"]

    gh_out = tmp_path / "gh_out"
    gh_out.write_text("", encoding="utf-8")
    base_env = {
        **os.environ,
        "GITHUB_OUTPUT": str(gh_out),
        "REPO": "chandlershortlidge/hiring-radar",
        "INPUT_REF": "main",
        "SPLIT": "dev",
        "I_AM_RELEASING": "false",
        "MODEL": "claude-haiku-5-5",
        "REPEATS": "3",
        "PR": "",
        "PROMPT_TRIAL": "",
        "EXTRAS_JUDGE": "false",
        "JUDGE_MODEL": "",
        "JUDGE_EXISTING_RUN": "",
    }

    # Valid prompt_trial
    ok_trial = subprocess.run(
        ["bash", "-e", "-c", validate_script],
        env={**base_env, "PROMPT_TRIAL": "evals/experiments/trials/hir-368-round-3.md"},
        capture_output=True,
        text=True,
    )
    assert ok_trial.returncode == 0

    # Valid judge_existing_run + judge_model
    ok_judge = subprocess.run(
        ["bash", "-e", "-c", validate_script],
        env={
            **base_env,
            "EXTRAS_JUDGE": "true",
            "JUDGE_MODEL": "claude-sonnet-5-5",
            "JUDGE_EXISTING_RUN": "evals/experiments/20261229T105226Z_dev_x2-029b652215",
        },
        capture_output=True,
        text=True,
    )
    assert ok_judge.returncode == 0

    bad_cases = [
        # Path traversal & wrong dir / extension for prompt_trial
        {"PROMPT_TRIAL": "evals/experiments/trials/../secret.md"},
        {"PROMPT_TRIAL": "/etc/passwd.md"},
        {"PROMPT_TRIAL": "evals/experiments/trials/foo.txt"},
        {"PROMPT_TRIAL": "evals/LABELING.md"},
        # Path traversal & wrong dir for judge_existing_run
        {"JUDGE_EXISTING_RUN": "evals/experiments/../results/foo"},
        {"JUDGE_EXISTING_RUN": "/tmp/run"},
        {"JUDGE_EXISTING_RUN": "evals/results/20261229T105226Z_dev_x2-029b652215"},
        # Conflict: both prompt_trial and judge_existing_run
        {
            "PROMPT_TRIAL": "evals/experiments/trials/foo.md",
            "JUDGE_EXISTING_RUN": "evals/experiments/run1",
        },
        # Invalid characters in judge_model
        {"JUDGE_MODEL": "claude-sonnet; rm -rf /"},
    ]
    for overrides in bad_cases:
        res = subprocess.run(
            ["bash", "-e", "-c", validate_script],
            env={**base_env, **overrides},
            capture_output=True,
            text=True,
        )
        assert res.returncode != 0, f"expected rejection for {overrides}"


def test_eval_experiment_checked_out_path_validation_blocks_symlinks(tmp_path: Path) -> None:
    wf = _load_workflow("eval-experiment.yml")
    steps = {s.get("name"): s for s in wf["jobs"]["eval-experiment"]["steps"]}
    path_script = steps["Validate checked-out trial and run paths"]["run"]

    trials_dir = tmp_path / "evals" / "experiments" / "trials"
    trials_dir.mkdir(parents=True)
    valid_trial = trials_dir / "good.md"
    valid_trial.write_text("# trial\n", encoding="utf-8")

    outside_md = tmp_path / "outside.md"
    outside_md.write_text("# escape\n", encoding="utf-8")
    evil_symlink = trials_dir / "escape.md"
    evil_symlink.symlink_to(outside_md)

    valid_run = tmp_path / "evals" / "experiments" / "20261229T105226Z_dev_x2-test"
    valid_run.mkdir(parents=True)
    (valid_run / "predictions.jsonl").write_text("", encoding="utf-8")

    empty_run = tmp_path / "evals" / "experiments" / "no_preds"
    empty_run.mkdir(parents=True)

    outside_run = tmp_path / "outside_run"
    outside_run.mkdir()
    (outside_run / "predictions.jsonl").write_text("", encoding="utf-8")
    evil_run_link = tmp_path / "evals" / "experiments" / "evil_run"
    evil_run_link.symlink_to(outside_run)

    gh_out = tmp_path / "gh_out"
    gh_out.write_text("", encoding="utf-8")
    base_env = {**os.environ, "GITHUB_OUTPUT": str(gh_out)}

    # Valid prompt trial
    r = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={**base_env, "PROMPT_TRIAL": "evals/experiments/trials/good.md"},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0
    assert "prompt_trial_path=evals/experiments/trials/good.md" in gh_out.read_text()

    # Symlink escape for prompt trial
    r_esc = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={**base_env, "PROMPT_TRIAL": "evals/experiments/trials/escape.md"},
        capture_output=True,
        text=True,
    )
    assert r_esc.returncode != 0

    # Valid existing run
    gh_out.write_text("", encoding="utf-8")
    r_run = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={**base_env, "JUDGE_EXISTING_RUN": "evals/experiments/20261229T105226Z_dev_x2-test"},
        capture_output=True,
        text=True,
    )
    assert r_run.returncode == 0
    out_text = gh_out.read_text()
    assert "judge_run_dir=evals/experiments/20261229T105226Z_dev_x2-test" in out_text
    assert "judge_run_id=20261229T105226Z_dev_x2-test" in out_text

    # Missing predictions.jsonl & symlink escape for judge_existing_run
    for bad_run in ("evals/experiments/no_preds", "evals/experiments/evil_run"):
        r_bad = subprocess.run(
            ["bash", "-e", "-c", path_script],
            cwd=tmp_path,
            env={**base_env, "JUDGE_EXISTING_RUN": bad_run},
            capture_output=True,
            text=True,
        )
        assert r_bad.returncode != 0, f"expected failure for {bad_run}"

    # Symlinked predictions.jsonl inside a valid run directory pointing outside must be rejected.
    symlink_preds_run = tmp_path / "evals" / "experiments" / "symlink_preds"
    symlink_preds_run.mkdir(parents=True)
    (symlink_preds_run / "predictions.jsonl").symlink_to(outside_run / "predictions.jsonl")
    r_sym_preds = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={**base_env, "JUDGE_EXISTING_RUN": "evals/experiments/symlink_preds"},
        capture_output=True,
        text=True,
    )
    assert r_sym_preds.returncode != 0

    # Held-out run by directory name requires I_AM_RELEASING=true.
    heldout_by_name = tmp_path / "evals" / "experiments" / "20261229T105226Z_heldout_x2-test"
    heldout_by_name.mkdir(parents=True)
    (heldout_by_name / "predictions.jsonl").write_text("", encoding="utf-8")
    r_ho_blocked = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={
            **base_env,
            "I_AM_RELEASING": "false",
            "JUDGE_EXISTING_RUN": "evals/experiments/20261229T105226Z_heldout_x2-test",
        },
        capture_output=True,
        text=True,
    )
    assert r_ho_blocked.returncode != 0
    assert "i_am_releasing=true" in r_ho_blocked.stdout

    r_ho_ok = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={
            **base_env,
            "I_AM_RELEASING": "true",
            "JUDGE_EXISTING_RUN": "evals/experiments/20261229T105226Z_heldout_x2-test",
        },
        capture_output=True,
        text=True,
    )
    assert r_ho_ok.returncode == 0

    # Held-out run by summary.json meta.split == "heldout" (even without _heldout_ in dir name)
    # also requires I_AM_RELEASING=true.
    heldout_by_meta = tmp_path / "evals" / "experiments" / "renamed_release_run"
    heldout_by_meta.mkdir(parents=True)
    (heldout_by_meta / "predictions.jsonl").write_text("", encoding="utf-8")
    (heldout_by_meta / "summary.json").write_text(
        json.dumps({"meta": {"split": "heldout"}}),
        encoding="utf-8",
    )
    r_meta_blocked = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={
            **base_env,
            "I_AM_RELEASING": "false",
            "JUDGE_EXISTING_RUN": "evals/experiments/renamed_release_run",
        },
        capture_output=True,
        text=True,
    )
    assert r_meta_blocked.returncode != 0
    assert "i_am_releasing=true" in r_meta_blocked.stdout

    r_meta_ok = subprocess.run(
        ["bash", "-e", "-c", path_script],
        cwd=tmp_path,
        env={
            **base_env,
            "I_AM_RELEASING": "true",
            "JUDGE_EXISTING_RUN": "evals/experiments/renamed_release_run",
        },
        capture_output=True,
        text=True,
    )
    assert r_meta_ok.returncode == 0


# --- 2. scripts/judge_extras_run.py ---------------------------------------------------------


def _fake_judge_response(verdicts: list[dict], *, usage: dict | None = None):
    block = SimpleNamespace(
        type="tool_use",
        name=extras_judge.TOOL["name"],
        input={"verdicts": verdicts},
    )
    usage_ns = SimpleNamespace(**usage) if usage else None
    return SimpleNamespace(content=[block], usage=usage_ns)


class _FakeAnthropicClient:
    def __init__(self, handler) -> None:
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)
        self._handler = handler

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(len(self.calls), kwargs)


def _write_eval_fixture(tmp_path: Path) -> tuple[Path, Path]:
    goldens_dir = tmp_path / "goldens"
    goldens_dir.mkdir()
    for gid, desc, expected in (
        (
            "golden_001",
            "We need strong Python, Docker, and Git skills in production.",
            ["python"],
        ),
        (
            "golden_002",
            "Looking for PyTorch and Kubernetes. Our company uses AWS internally.",
            ["pytorch"],
        ),
        (
            "golden_003",
            "Pure SQL role with no extras predicted.",
            ["sql"],
        ),
    ):
        (goldens_dir / f"{gid}.json").write_text(
            json.dumps(
                {
                    "id": gid,
                    "split": "dev",
                    "job_description": desc,
                    "expected": [{"skill_id": s, "requirement": "required"} for s in expected],
                }
            ),
            encoding="utf-8",
        )

    run_dir = tmp_path / "20261229T105226Z_dev_x2-test"
    run_dir.mkdir()
    (run_dir / "summary.json").write_text(
        json.dumps(
            {
                "meta": {
                    "run_id": "20261229T105226Z_dev_x2-test",
                    "split": "dev",
                    "model": "claude-haiku-5-5",
                    "extractor_version": "x2-test",
                    "taxonomy_version": 24,
                }
            }
        ),
        encoding="utf-8",
    )
    preds = [
        # Run 1
        {
            "run": 1,
            "golden_id": "golden_001",
            "tp": ["python"],
            "fp": ["docker", "git"],
            "fn": [],
            "mentions": [
                {"skill_id": "python", "raw_text": "strong Python"},
                {"skill_id": "docker", "raw_text": "Docker"},
                {"skill_id": "git", "raw_text": "Git skills"},
            ],
        },
        {
            "run": 1,
            "golden_id": "golden_002",
            "tp": ["pytorch"],
            "fp": ["aws", "kubernetes"],
            "fn": [],
            "mentions": [
                {"skill_id": "pytorch", "raw_text": "PyTorch"},
                {"skill_id": "aws", "raw_text": "company uses AWS internally"},
                {"skill_id": "kubernetes", "raw_text": "Kubernetes"},
            ],
        },
        {
            "run": 1,
            "golden_id": "golden_003",
            "tp": ["sql"],
            "fp": [],
            "fn": [],
            "mentions": [{"skill_id": "sql", "raw_text": "Pure SQL"}],
        },
        # Run 2 (adds an extra only on repeat 2 to test run1 vs all-runs)
        {
            "run": 2,
            "golden_id": "golden_001",
            "tp": ["python"],
            "fp": ["docker", "ci-cd"],
            "fn": [],
            "mentions": [
                {"skill_id": "docker", "raw_text": "Docker"},
                {"skill_id": "ci-cd", "raw_text": "in production"},
            ],
        },
    ]
    (run_dir / "predictions.jsonl").write_text(
        "\n".join(json.dumps(r) for r in preds) + "\n",
        encoding="utf-8",
    )
    return run_dir, goldens_dir


def test_judge_extras_run_end_to_end_and_exact_invocation(tmp_path: Path, monkeypatch) -> None:
    run_dir, goldens_dir = _write_eval_fixture(tmp_path)
    out_dir = tmp_path / "out"

    recorded_calls: list[dict] = []
    real_judge_golden = extras_judge.judge_golden

    def spy_judge_golden(jd_text, gold_ids, extras, client, model=extras_judge.DEFAULT_JUDGE_MODEL):
        recorded_calls.append(
            {"jd_text": jd_text, "gold_ids": gold_ids, "extras": extras, "model": model}
        )
        return real_judge_golden(jd_text, gold_ids, extras, client, model)

    monkeypatch.setattr(extras_judge, "judge_golden", spy_judge_golden)

    usage = {
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }

    def handler(call_idx: int, kwargs: dict):
        if call_idx == 1:
            return _fake_judge_response(
                [
                    {
                        "skill": "docker",
                        "verdict": "gold_missed_it",
                        "reason": "Explicitly required in posting.",
                    },
                    {
                        "skill": "git",
                        "verdict": "unclear",
                        "reason": "Mentioned briefly.",
                    },
                ],
                usage=usage,
            )
        return _fake_judge_response(
            [
                {
                    "skill": "aws",
                    "verdict": "model_wrong",
                    "reason": "Company description only.",
                },
                {
                    "skill": "kubernetes",
                    "verdict": "gold_missed_it",
                    "reason": "Asked for alongside PyTorch.",
                },
            ],
            usage=usage,
        )

    client = _FakeAnthropicClient(handler)
    report = judge_script.judge_run(
        run_dir,
        out_dir=out_dir,
        model="claude-sonnet-5-5",
        max_eur=10.0,
        goldens_dir=goldens_dir,
        client=client,
    )

    # golden_003 has no extras -> never sent to judge_golden.
    assert len(recorded_calls) == 2
    assert recorded_calls[0]["gold_ids"] == ["python"]
    assert recorded_calls[0]["extras"] == [
        {"skill_id": "docker", "raw_text": "Docker"},
        {"skill_id": "git", "raw_text": "Git skills"},
    ]
    assert recorded_calls[0]["model"] == "claude-sonnet-5-5"
    assert recorded_calls[1]["gold_ids"] == ["pytorch"]
    assert [e["skill_id"] for e in recorded_calls[1]["extras"]] == ["aws", "kubernetes"]

    # Tally matches app.extras_judge.tally exactly.
    assert report["tally"] == {
        "gold_missed_it": 2,
        "model_wrong": 1,
        "unclear": 1,
        "error": 0,
    }
    assert report["meta"]["goldens_judged"] == 2
    assert report["meta"]["extras_judged"] == 4
    assert report["meta"]["budget_capped"] is False
    assert report["meta"]["cost_eur"] > 0

    json_file = out_dir / "extras_judge.json"
    md_file = out_dir / "extras_judge.md"
    assert json_file.is_file()
    assert md_file.is_file()

    saved = json.loads(json_file.read_text(encoding="utf-8"))
    assert saved["tally"] == report["tally"]
    assert {row["skill_id"] for row in saved["by_skill"]} == {
        "docker",
        "git",
        "aws",
        "kubernetes",
    }

    md = md_file.read_text(encoding="utf-8")
    assert "## Verdict breakdown" in md
    assert "label_missed (`gold_missed_it`)" in md
    assert "extractor_wrong (`model_wrong`)" in md
    assert "ambiguous (`unclear`)" in md
    assert "## Potential label misses (`gold_missed_it`)" in md
    assert "## Breakdown by skill" in md
    assert "## Per-golden verdicts" in md
    assert "Explicitly required in posting." in md
    assert "Company description only." in md


def test_judge_extras_run_all_runs_scope_deduplicates(tmp_path: Path) -> None:
    run_dir, goldens_dir = _write_eval_fixture(tmp_path)
    out_dir = tmp_path / "out_all"

    def handler(_call_idx: int, kwargs: dict):
        # Return gold_missed_it for every skill in <skills_to_judge>.
        content = kwargs["messages"][0]["content"]
        verdicts = []
        for line in content.splitlines():
            if line.startswith("- ") and ":" in line:
                sid = line[2:].split(":", 1)[0].strip()
                verdicts.append({"skill": sid, "verdict": "gold_missed_it", "reason": "Asked."})
        return _fake_judge_response(verdicts)

    client = _FakeAnthropicClient(handler)
    report = judge_script.judge_run(
        run_dir,
        out_dir=out_dir,
        scope="all-runs",
        goldens_dir=goldens_dir,
        client=client,
    )
    g1 = next(g for g in report["goldens"] if g["golden_id"] == "golden_001")
    by_sid = {v["skill_id"]: v for v in g1["verdicts"]}
    assert set(by_sid.keys()) == {"ci-cd", "docker", "git"}
    assert by_sid["docker"]["repeat_count"] == 2
    assert by_sid["ci-cd"]["repeat_count"] == 1


def test_judge_extras_run_enforces_max_eur_cap(tmp_path: Path, monkeypatch) -> None:
    run_dir, goldens_dir = _write_eval_fixture(tmp_path)
    out_dir = tmp_path / "out_cap"

    # High output token usage on call 1 -> > €0.05 on Sonnet 5.5 (€9.30 / M output tokens).
    expensive_usage = {
        "input_tokens": 1000,
        "output_tokens": 10_000,  # ~€0.093
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    client = _FakeAnthropicClient(
        lambda _idx, _kw: _fake_judge_response(
            [
                {"skill": "docker", "verdict": "gold_missed_it", "reason": "Required."},
                {"skill": "git", "verdict": "model_wrong", "reason": "Not asked."},
            ],
            usage=expensive_usage,
        )
    )
    report = judge_script.judge_run(
        run_dir,
        out_dir=out_dir,
        model="claude-sonnet-5-5",
        max_eur=0.05,
        goldens_dir=goldens_dir,
        client=client,
    )
    assert len(client.calls) == 1
    assert report["meta"]["budget_capped"] is True
    assert report["meta"]["goldens_judged"] == 1
    assert report["meta"]["goldens_skipped_budget"] == 1
    assert [s["golden_id"] for s in report["skipped_goldens"]] == ["golden_002"]
    md = (out_dir / "extras_judge.md").read_text(encoding="utf-8")
    assert "STOPPED AT BUDGET CAP" in md
    assert "golden_002" in md

    # Zero cap -> zero calls made.
    zero_client = _FakeAnthropicClient(lambda _idx, _kw: pytest.fail("must not call API at €0 cap"))
    zero_report = judge_script.judge_run(
        run_dir,
        out_dir=tmp_path / "out_zero",
        max_eur=0.0,
        goldens_dir=goldens_dir,
        client=zero_client,
    )
    assert zero_report["meta"]["calls"] == 0
    assert zero_report["meta"]["budget_capped"] is True
    assert zero_report["meta"]["goldens_skipped_budget"] == 2

    # CLI entry point works with mocked make_client.
    cli_out = tmp_path / "out_cli"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(judge_script, "make_client", lambda: zero_client)
    rc = judge_script.main(
        [
            str(run_dir),
            "--out-dir",
            str(cli_out),
            "--max-eur",
            "0",
            "--goldens-dir",
            str(goldens_dir),
        ]
    )
    assert rc == 0
    assert (cli_out / "extras_judge.json").is_file()


# --- 3. scripts/audit_hir1330_zero_skills.py ------------------------------------------------


def _long_text(tag: str, chars: int = 460) -> str:
    base = f"Posting {tag}: We are looking for an engineer to lead initiatives across teams. "
    return (base * ((chars // len(base)) + 2))[:chars]


def _insert_job(
    conn: sqlite3.Connection,
    *,
    job_id: int,
    family: str = "ai-engineer",
    company: str = "Acme",
    title: str = "AI Engineer",
    description_text: str,
    last_seen: str = RECENT,
    extracted_version: str | None = CURRENT_VER,
    read_version: str | None = CURRENT_VER,
    unreadable_version: str | None = None,
    blank_extractions: int = 0,
    duplicate_of: int | None = None,
    seniority: str | None = "senior",
    seniority_basis: str | None = "stated",
    german: str | None = None,
    german_basis: str | None = None,
    degree: str | None = "bachelor",
    degree_requirement: str | None = "required",
    production: str | None = None,
    production_basis: str | None = None,
    skills: list[str] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO job (
            id, company, title, title_key, city, location_raw, description_text,
            first_seen, last_seen, created_at, family, extracted_version, read_version,
            unreadable_version, blank_extractions, duplicate_of,
            seniority, seniority_basis, german, german_basis,
            degree, degree_requirement, production, production_basis
        ) VALUES (?, ?, ?, ?, 'Berlin', 'Berlin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            company,
            title,
            title.lower(),
            description_text,
            last_seen,
            last_seen,
            last_seen,
            family,
            extracted_version,
            read_version,
            unreadable_version,
            blank_extractions,
            duplicate_of,
            seniority,
            seniority_basis,
            german,
            german_basis,
            degree,
            degree_requirement,
            production,
            production_basis,
        ),
    )
    for sid in skills or []:
        conn.execute(
            """
            INSERT INTO skill_mention (
                job_id, skill_id, requirement, raw_text, taxonomy_version, extractor_version
            ) VALUES (?, ?, 'required', ?, 'v24', ?)
            """,
            (job_id, sid, sid, read_version or CURRENT_VER),
        )


def _insert_log(
    conn: sqlite3.Connection,
    *,
    job_id: int,
    raw_output: str,
    extractor_version: str = CURRENT_VER,
) -> None:
    conn.execute(
        """
        INSERT INTO extraction_log (
            job_id, extractor_version, taxonomy_version, model, raw_output, usage, input_sha256
        ) VALUES (?, ?, 24, 'claude-haiku-5-5', ?, '{}', 'abc')
        """,
        (job_id, extractor_version, raw_output),
    )


def _seed_hir1330_db(conn: sqlite3.Connection) -> None:
    db.migrate(conn)

    # Priority IDs still zero-skill (open, target families)
    _insert_job(
        conn,
        job_id=424,
        family="ai-engineer",
        company="AlphaAI",
        title="AI Lead",
        description_text=_long_text("424", chars=2000),
        extracted_version=CURRENT_VER,
        read_version=CURRENT_VER,
        production="required",
        production_basis="stated",
    )
    _insert_log(conn, job_id=424, raw_output=json.dumps({"skills": []}))

    _insert_job(
        conn,
        job_id=866,
        family="data-engineer",
        company="DataCorp",
        title="Senior Data Engineer",
        description_text=_long_text("866"),
        extracted_version="x2-oldversion",
        read_version="x2-oldversion",
        unreadable_version=CURRENT_VER,
        blank_extractions=1,
    )
    _insert_log(
        conn,
        job_id=866,
        extractor_version="x2-oldversion",
        raw_output=json.dumps({"skills": [{"skill_id": "python", "raw_text": "ungrounded"}]}),
    )

    # Priority ID 352 is now resolved (has skills) -> MUST be excluded from Rule 18
    _insert_job(
        conn,
        job_id=352,
        family="ml-engineer",
        description_text=_long_text("352"),
        skills=["python"],
    )

    # Additional open zero-skill jobs (target + non-target families)
    _insert_job(
        conn,
        job_id=1001,
        family="forward-deployed-engineer",
        company="FDE Co",
        title="Forward Deployed Engineer",
        description_text=_long_text("1001"),
        extracted_version=None,
        read_version="x2-oldversion",
    )
    _insert_log(
        conn,
        job_id=1001,
        extractor_version="x2-oldversion",
        raw_output=json.dumps(
            {
                "skills": [
                    {
                        "skill_id": "new:Palantir Foundry",
                        "requirement": "required",
                        "raw_text": "Palantir Foundry",
                    }
                ]
            }
        ),
    )

    _insert_job(
        conn,
        job_id=1002,
        family="software-engineer",
        company="SweCo",
        title="Software Engineer",
        description_text=_long_text("1002"),
    )
    # No extraction_log row for 1002 -> classified as no_log_row.

    # Closed zero-skill job -> included in Rule 18 counts, excluded from open profiles
    _insert_job(
        conn,
        job_id=1003,
        family="ml-engineer",
        company="OldML",
        title="ML Engineer",
        description_text=_long_text("1003"),
        last_seen=OLD,
    )

    # --- Rows that MUST be excluded by Rule 18 ---
    # 1. Legacy
    _insert_job(
        conn,
        job_id=2001,
        description_text=_long_text("legacy"),
        extracted_version="legacy",
        read_version="legacy",
    )
    # 2. Too short (< 400 chars)
    _insert_job(
        conn,
        job_id=2002,
        description_text="Too short description text.",
    )
    # 3. Duplicate retired
    _insert_job(
        conn,
        job_id=2003,
        description_text=_long_text("dup"),
        duplicate_of=352,
    )
    # 4. Unread
    _insert_job(
        conn,
        job_id=2004,
        description_text=_long_text("unread"),
        extracted_version=None,
        read_version=None,
    )
    conn.commit()


def test_audit_hir1330_matches_rule_18_and_reports_breakdowns(tmp_path: Path) -> None:
    db_path = tmp_path / "hir1330.db"
    conn = db.connect(db_path)
    try:
        _seed_hir1330_db(conn)
        expected_rule18 = sorted(
            set(invariants.read_with_no_skills(conn)) - invariants.retired_ids(conn)
        )
    finally:
        conn.close()

    assert expected_rule18 == [424, 866, 1001, 1002, 1003]

    ro = db.connect_readonly(db_path)
    try:
        jobs = audit_script.fetch_zero_skill_jobs(ro, now=NOW)
        assert [j["id"] for j in jobs] == expected_rule18

        lines = audit_script.run_audit_conn(ro, now=NOW, current_version=CURRENT_VER)
    finally:
        ro.close()

    text = "\n".join(lines)
    assert "total=5 open=4 closed=1" in text
    assert f"on_current({CURRENT_VER})=3" in text
    assert "stuck_older=1" in text
    assert "queued_null=1" in text
    assert "unreadable_set=1" in text
    assert "blank_extractions_gt0=1" in text
    assert "'empty_skills_list': 1" in text
    assert "'has_raw_skills_all_dropped': 1" in text
    assert "'has_proposed_skills': 1" in text
    assert "'no_log_row': 2" in text

    # Priority IDs section reports 424/866 still zero, 352 resolved, 730/938/957 missing.
    assert '"id":424,"state":"still_zero_skill"' in text
    assert '"id":866,"state":"still_zero_skill"' in text
    assert '"id":352,"state":"resolved_has_skills"' in text
    assert '"id":730,"state":"missing"' in text

    # Profiles section shows only open target-family zero-skill jobs (424, 866, 1001),
    # NOT software-engineer (1002) and NOT closed (1003), with 424 & 866 first.
    prof_header_idx = next(i for i, ln in enumerate(lines) if ln.startswith("=== 3. Diagnostic"))
    prof_objs = [json.loads(ln) for ln in lines[prof_header_idx + 1 :] if ln.startswith("{")]
    assert [p["id"] for p in prof_objs] == [424, 866, 1001]
    assert prof_objs[0]["description_len"] == 2000
    assert len(prof_objs[0]["description_preview"]) == audit_script.PREVIEW_CHARS
    assert prof_objs[0]["production"] == "required"
    assert prof_objs[1]["latest_log"]["classification"] == "has_raw_skills_all_dropped"


def test_audit_hir1330_readonly_cli_apply_noop_and_repair_guard(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    assert repair_guard.check("audit_hir1330_zero_skills.py") is None

    db_path = tmp_path / "live.db"
    conn = db.connect(db_path)
    try:
        _seed_hir1330_db(conn)
    finally:
        conn.close()
    before_bytes = db_path.read_bytes()

    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert audit_script.main([]) == 0
    out = capsys.readouterr().out
    assert "=== HIR-1330 Zero-Skill Read Jobs Audit" in out
    assert db_path.read_bytes() == before_bytes

    # --apply is a strict read-only no-op
    assert audit_script.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out
    assert db_path.read_bytes() == before_bytes

    # Missing DB returns exit code 2
    assert audit_script.main(["--db", str(tmp_path / "missing.db")]) == 2


def test_audit_hir1330_handles_missing_extraction_log_table(tmp_path: Path) -> None:
    db_path = tmp_path / "minimal.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    conn.execute("DROP TABLE extraction_log")
    _insert_job(
        conn,
        job_id=424,
        company="MinCo",
        title="AI Eng",
        family="ai-engineer",
        description_text=_long_text("min"),
    )
    conn.commit()
    conn.close()

    ro = db.connect_readonly(db_path)
    try:
        lines = audit_script.run_audit_conn(ro, now=NOW, current_version=CURRENT_VER)
    finally:
        ro.close()
    text = "\n".join(lines)
    assert "extraction_log table not present in database." in text
    assert "total=1 open=1 closed=0" in text


def test_audit_hir1330_current_extractor_version_returns_real_hash() -> None:
    ver = audit_script._current_extractor_version()
    assert ver != "unknown"
    assert ver.startswith("x2-")
    assert len(ver) == len("x2-") + 10


def test_audit_hir1330_classify_raw_output_real_extract_schemas() -> None:
    # Top-level new:-prefixed proposed skills only -> has_proposed_skills
    cls, info = audit_script._classify_raw_output(
        json.dumps(
            {
                "skills": [
                    {"skill_id": "new:Palantir Foundry", "raw_text": "Palantir Foundry"},
                    {"skill_id": "NEW:Custom Tool", "raw_text": "Custom Tool"},
                ]
            }
        )
    )
    assert cls == "has_proposed_skills"
    assert info["raw_skills_count"] == 0
    assert info["raw_proposed_count"] == 2
    assert info["raw_proposed_sample"] == ["Palantir Foundry", "Custom Tool"]

    # Mixed catalog + new: -> has_raw_skills_all_dropped
    cls, info = audit_script._classify_raw_output(
        json.dumps(
            {
                "skills": [
                    {"skill_id": "python", "raw_text": "Python"},
                    {"skill_id": "new:Custom Tool", "raw_text": "Custom Tool"},
                ]
            }
        )
    )
    assert cls == "has_raw_skills_all_dropped"
    assert info["raw_skills_count"] == 1
    assert info["raw_proposed_count"] == 1
    assert info["raw_skills_sample"] == ["python"]

    # Short-summary second read (summary_read.skills) with catalog skill -> has_raw_skills_all_dropped
    cls, info = audit_script._classify_raw_output(
        json.dumps(
            {
                "skills": [],
                "summary_read": {
                    "skills": [{"skill_id": "pytorch", "raw_text": "PyTorch"}],
                },
            }
        )
    )
    assert cls == "has_raw_skills_all_dropped"
    assert info["has_summary_read"] is True
    assert info["raw_skills_count"] == 1
    assert info["raw_skills_sample"] == ["pytorch"]

    # Short-summary second read with only new:-prefixed proposed skill -> has_proposed_skills
    cls, info = audit_script._classify_raw_output(
        json.dumps(
            {
                "skills": [],
                "summary_read": {
                    "skills": [{"skill_id": "new:Daft", "raw_text": "Daft"}],
                },
            }
        )
    )
    assert cls == "has_proposed_skills"
    assert info["has_summary_read"] is True
    assert info["raw_proposed_count"] == 1
    assert info["raw_proposed_sample"] == ["Daft"]

    # Empty skills on both primary and summary_read -> empty_skills_list
    cls, info = audit_script._classify_raw_output(
        json.dumps({"skills": [], "summary_read": {"skills": []}})
    )
    assert cls == "empty_skills_list"
    assert info["has_summary_read"] is True
    assert info["raw_skills_count"] == 0
    assert info["raw_proposed_count"] == 0

    # Null / unparseable -> null_or_unparseable
    assert audit_script._classify_raw_output("null")[0] == "null_or_unparseable"
    assert audit_script._classify_raw_output("not-json")[0] == "null_or_unparseable"
    assert audit_script._classify_raw_output(None)[0] == "null_or_unparseable"


def test_wave2_files_have_no_merge_reviewed_stops() -> None:
    names = [
        ".github/workflows/eval-experiment.yml",
        "scripts/judge_extras_run.py",
        "scripts/audit_hir1330_zero_skills.py",
        "tests/test_wave2_eval_and_hir1330_tools.py",
    ]
    patches = {
        name: "\n".join(
            "+" + line for line in (ROOT / name).read_text(encoding="utf-8").splitlines()
        )
        for name in names
    }
    assert merge_reviewed.path_stops(names, patches) == []
    assert merge_reviewed.scope_creep_stops({}, names, patches) == []

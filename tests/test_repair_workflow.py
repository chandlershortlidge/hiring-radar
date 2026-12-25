"""Tests for the stored-job repair workflow (HIR-574): deploy/repair-on-vm.sh, which runs on
the server, scripts/repair_guard.py, which checks the request first, and
scripts/repair_report.py, which posts the result. Nothing leaves the machine: the server
script runs against a temporary database, with fakes for the bucket listing and the backup.
"""

import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ON_VM = ROOT / "deploy" / "repair-on-vm.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "repair.yml"
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402
import repair_report  # noqa: E402

# A repair in the shape of the real ones: dry run by default, --apply to write.
RETAG = """
import argparse, os, sqlite3
ap = argparse.ArgumentParser(); ap.add_argument("--apply", action="store_true")
a = ap.parse_args()
c = sqlite3.connect(os.environ["HIRING_RADAR_DB"])
rows = c.execute("SELECT id FROM job WHERE city = 'Remote (EU)'").fetchall()
for (i,) in rows:
    print(("retag" if a.apply else "would retag"), "job", i)
if a.apply:
    c.execute("UPDATE job SET city = 'Berlin' WHERE city = 'Remote (EU)'"); c.commit()
"""
# Deletes through a query the text check cannot see: only the trial on a copy catches it.
SNEAKY_DELETE = """
import argparse, os, sqlite3
ap = argparse.ArgumentParser(); ap.add_argument("--apply", action="store_true")
a = ap.parse_args()
c = sqlite3.connect(os.environ["HIRING_RADAR_DB"])
if a.apply:
    c.execute("DELETE " + "FROM " + "job WHERE id = 1"); c.commit()
"""


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def server(tmp_path):
    app = tmp_path / "app"
    (app / "scripts").mkdir(parents=True)
    (app / "scripts" / "retag.py").write_text(RETAG)
    (app / "scripts" / "sneaky.py").write_text(SNEAKY_DELETE)
    db = tmp_path / "live.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE job (id INTEGER PRIMARY KEY, city TEXT)")
    c.executemany(
        "INSERT INTO job VALUES (?, ?)", [(1, "Remote (EU)"), (2, "Berlin"), (3, "Remote (EU)")]
    )
    c.commit()
    c.close()
    marker = tmp_path / "last-backup-ok"
    marker.write_text(iso(datetime.now(timezone.utc) - timedelta(hours=8)) + "\n")
    # The bucket listing: prints a backup for whatever date it is asked about.
    ls = tmp_path / "fake-ls"
    ls.write_text('#!/usr/bin/env bash\necho "${1%\\*}023000Z.db.gz"\n')
    ls.chmod(0o755)
    # The backup: records that it ran and moves the marker, as backup.sh does.
    backup = tmp_path / "fake-backup"
    backup.write_text(
        f'#!/usr/bin/env bash\necho ran >> "{tmp_path}/backups"\n'
        f'date -u +%Y-%m-%dT%H:%M:%SZ > "{marker}"\nsleep 1\n'
    )
    backup.chmod(0o755)
    env = {
        **os.environ,
        "REPAIR_APP": str(app),
        "REPAIR_DB": str(db),
        "REPAIR_MARKER": str(marker),
        "REPAIR_ENVFILE": str(tmp_path / "no-env"),
        "REPAIR_PY": sys.executable,
        "REPAIR_OWNER": "",
        "REPAIR_LS_CMD": str(ls),
        "REPAIR_BACKUP_CMD": str(backup),
        "REPAIR_BUCKET": "gs://b",
    }
    return {"tmp": tmp_path, "app": app, "db": db, "marker": marker, "env": env}


def blob(path: Path) -> str:
    return subprocess.run(
        ["git", "hash-object", "--no-filters", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def run(server, script="retag.py", mode="dry", sha=None):
    sha = sha or blob(server["app"] / "scripts" / script)
    return subprocess.run(
        ["bash", str(ON_VM), script, mode, sha], env=server["env"], capture_output=True, text=True
    )


def cities(db: Path) -> dict:
    return dict(sqlite3.connect(db).execute("SELECT id, city FROM job"))


def backups_taken(server) -> int:
    f = server["tmp"] / "backups"
    return len(f.read_text().splitlines()) if f.exists() else 0


LIVE = {1: "Remote (EU)", 2: "Berlin", 3: "Remote (EU)"}


def test_dry_run_lists_the_change_and_leaves_the_live_database_alone(server):
    r = run(server, mode="dry")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "would retag job 1" in r.stdout and "would retag job 3" in r.stdout
    assert "trial ok: 3 jobs before, 3 after" in r.stdout
    assert cities(server["db"]) == LIVE
    assert backups_taken(server) == 0


def test_apply_takes_a_fresh_backup_then_changes_the_live_database(server):
    r = run(server, mode="apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert backups_taken(server) == 1
    assert cities(server["db"]) == {1: "Berlin", 2: "Berlin", 3: "Berlin"}
    assert "RESULT: applied; jobs before 3, after 3" in r.stdout


def test_no_backup_marker_stops_before_anything_runs(server):
    server["marker"].unlink()
    r = run(server, mode="apply")
    assert r.returncode == 3
    assert "would retag" not in r.stdout
    assert cities(server["db"]) == LIVE and backups_taken(server) == 0


def test_a_backup_older_than_last_night_stops(server):
    server["marker"].write_text(iso(datetime.now(timezone.utc) - timedelta(hours=40)) + "\n")
    r = run(server, mode="apply")
    assert r.returncode == 3
    assert "40 hours ago" in r.stdout
    assert cities(server["db"]) == LIVE


def test_a_marker_without_the_backup_in_the_bucket_stops(server):
    empty = server["tmp"] / "empty-ls"
    empty.write_text("#!/usr/bin/env bash\nexit 1\n")
    empty.chmod(0o755)
    server["env"]["REPAIR_LS_CMD"] = str(empty)
    r = run(server, mode="apply")
    assert r.returncode == 3
    assert "bucket has no backup" in r.stdout
    assert cities(server["db"]) == LIVE


def test_a_script_that_deletes_jobs_is_refused_after_the_trial_on_a_copy(server):
    r = run(server, script="sneaky.py", mode="apply")
    assert r.returncode == 4
    assert "it deletes jobs" in r.stdout
    assert cities(server["db"]) == LIVE  # job 1 is still there
    assert backups_taken(server) == 0  # refused before the live steps began


def test_an_older_copy_of_the_script_on_the_server_stops(server):
    r = run(server, mode="apply", sha="0" * 40)
    assert r.returncode == 5
    assert cities(server["db"]) == LIVE


@pytest.mark.parametrize(
    "args",
    [
        ("../x.py", "dry", "a" * 40),
        ("retag.py", "now", "a" * 40),
        ("retag.py", "dry", "abc"),
        ("missing.py", "dry", "a" * 40),
    ],
)
def test_a_bad_request_is_refused(server, args):
    r = subprocess.run(
        ["bash", str(ON_VM), *args], env=server["env"], capture_output=True, text=True
    )
    assert r.returncode == 2
    assert cities(server["db"]) == LIVE


# --- the check on the runner ---------------------------------------------------------------


@pytest.mark.parametrize("name", ["untag_non_eu_remote.py", "merge_duplicates.py"])
def test_guard_passes_a_real_repair_script(name):
    assert repair_guard.check(name) is None


def test_merging_duplicates_keeps_every_job_so_the_trial_on_a_copy_passes(tmp_path):
    """The server's trial (step 3 of repair-on-vm.sh) refuses a script that leaves fewer jobs
    than it found. merge_duplicates.py retires copies instead (HIR-591): same count, one
    row marked."""
    sys.path.insert(0, str(ROOT))
    from app import db
    from app.ingest import now_iso

    path = tmp_path / "copy.db"
    c = db.connect(path)
    db.migrate(c)
    text = " ".join(
        f"We build retrieval systems; team {i} owns the {w} service end to end, in Python."
        for i, w in enumerate("search ranking billing onboarding payments alerts".split())
    )
    now = now_iso()
    for company in ("Alexander Thamm", "alexanderthamm"):
        jid = c.execute(
            "INSERT INTO job (company, title, title_key, city, description_text, first_seen,"
            " last_seen) VALUES (?,?,?,?,?,?,?)",
            (company, "AI Engineer", "ai engineer", "Berlin", text, now, now),
        ).lastrowid
        c.execute(
            "INSERT INTO job_source (job_id, source, url, first_seen, last_seen) VALUES (?,?,?,?,?)",
            (jid, "url", f"https://x/{company}", now, now),
        )
    c.commit()
    c.close()

    def count(sql):
        with sqlite3.connect(path) as conn:
            return conn.execute(sql).fetchone()[0]

    run = lambda *a: subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "merge_duplicates.py"), *a],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "dry run: 1 duplicate" in run().stdout
    assert count("SELECT count(*) FROM job WHERE duplicate_of IS NOT NULL") == 0
    assert "applied: 1 duplicate" in run("--apply").stdout
    assert count("SELECT count(*) FROM job") == 2
    assert count("SELECT count(*) FROM job WHERE duplicate_of IS NOT NULL") == 1


@pytest.mark.parametrize("name", ["remove_pre_hir98_remote_jobs.py", "remove_headline_jobs.py"])
def test_guard_refuses_the_scripts_that_delete_jobs(name):
    assert "deletes stored jobs" in repair_guard.check(name)


def test_guard_refuses_bad_names_missing_files_and_scripts_without_a_dry_run(tmp_path):
    (tmp_path / "no_dry_run.py").write_text("print('hi')\n")
    (tmp_path / "places.py").write_text("# --apply\nq = 'DELETE FROM job_place WHERE job_id = 1'\n")
    (tmp_path / "jobs.py").write_text('# --apply\nq = "delete from \\"job\\" where id = 1"\n')
    assert "not a script name" in repair_guard.check("../etc/x.py", tmp_path)
    assert "no scripts/" in repair_guard.check("absent.py", tmp_path)
    assert "no --apply switch" in repair_guard.check("no_dry_run.py", tmp_path)
    assert repair_guard.check("places.py", tmp_path) is None  # another table is not jobs
    assert "deletes stored jobs" in repair_guard.check("jobs.py", tmp_path)
    assert "part of the repair workflow" in repair_guard.check("repair_report.py")


# --- the report on the ticket --------------------------------------------------------------


class FakeLinear(repair_report.Linear):
    def __init__(self):
        self.sent = []
        super().__init__("key", post=self.fake)

    def fake(self, payload):
        self.sent.append(payload)
        if "issue(id" in payload["query"]:
            return {"data": {"issue": {"id": "uuid-568"}}}
        return {"data": {"commentCreate": {"success": True}}}


def test_report_posts_the_outcome_and_the_output_on_the_ticket(tmp_path):
    out = tmp_path / "out.txt"
    out.write_text("would retag job 1\nRESULT: dry run only\n")
    fake = FakeLinear()
    rc = repair_report.main(
        [
            "--ticket",
            "HIR-568",
            "--script",
            "retag.py",
            "--mode",
            "dry",
            "--rc",
            "0",
            "--output",
            str(out),
            "--run-url",
            "https://run/1",
        ],
        linear=fake,
    )
    assert rc == 0
    assert fake.sent[0]["variables"] == {"id": "HIR-568"}
    body = fake.sent[1]["variables"]["body"]
    assert fake.sent[1]["variables"]["issue"] == "uuid-568"
    assert (
        "nothing on the site changed" in body
        and "would retag job 1" in body
        and "https://run/1" in body
    )


@pytest.mark.parametrize(
    "rc,words",
    [
        (3, "backup is missing"),
        (4, "removed jobs"),
        (5, "deploy"),
        (6, "Restore"),
        (75, "refused the login"),
        (9, "code 9"),
    ],
)
def test_report_says_what_each_ending_means_for_the_live_site(rc, words):
    assert words in repair_report.outcome("apply", rc)


def test_report_without_a_key_prints_the_comment_and_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    rc = repair_report.main(
        [
            "--ticket",
            "HIR-1",
            "--script",
            "x.py",
            "--mode",
            "apply",
            "--rc",
            "0",
            "--output",
            str(tmp_path / "none"),
            "--run-url",
            "u",
        ]
    )
    assert rc == 2
    assert "Applied to the live site" in capsys.readouterr().out


# --- the workflow itself -------------------------------------------------------------------


def test_workflow_logs_in_through_vm_ssh_and_queues_behind_deploys():
    text = WORKFLOW.read_text()
    assert "bash deploy/vm-ssh.sh" in text and "gcloud compute ssh" not in text
    assert "group: deploy" in text
    assert "scripts/repair_guard.py" in text and "scripts/repair_report.py" in text
    assert "refs/heads/main" in text


# --- a run stopped before the script ended (HIR-619) ----------------------------------------


@pytest.mark.parametrize("mode", ["dry", "apply"])
def test_report_for_a_stopped_run_says_it_did_not_finish(mode):
    text = repair_report.outcome(mode, "unfinished", 17)
    assert text.startswith(
        "Did not finish: the run was stopped after 17 minutes before the script ended."
    )
    assert "may be partly changed" in text and "restore from the backup" in text
    assert "what applying it would change" not in text and "Applied" not in text


def test_a_stopped_run_is_posted_as_unfinished_on_the_ticket(tmp_path):
    out = tmp_path / "out.txt"
    out.write_text("----- dry run -----\n")
    fake = FakeLinear()
    rc = repair_report.main(
        [
            "--ticket",
            "HIR-591",
            "--script",
            "merge_duplicates.py",
            "--mode",
            "dry",
            "--rc",
            "unfinished",
            "--minutes",
            "",
            "--output",
            str(out),
            "--run-url",
            "https://run/1",
        ],
        linear=fake,
    )
    assert rc == 0
    body = fake.sent[1]["variables"]["body"]
    assert "Did not finish: the run was stopped before the script ended" in body
    assert "what applying it would change" not in body


def test_report_rejects_a_code_that_is_neither_a_number_nor_unfinished(tmp_path):
    with pytest.raises(SystemExit):
        repair_report.main(
            [
                "--ticket",
                "HIR-1",
                "--script",
                "x.py",
                "--mode",
                "dry",
                "--rc",
                "",
                "--output",
                str(tmp_path / "none"),
                "--run-url",
                "u",
            ],
            linear=FakeLinear(),
        )


def _job() -> dict:
    import yaml

    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["repair"]


def _steps() -> dict:
    return {s.get("name"): s for s in _job()["steps"]}


def _end_of_run(tmp_path, check_rc, vm_rc, vm_outcome) -> str:
    """Run the workflow's own "Work out how the run ended" step; return the code it records."""
    step = _steps()["Work out how the run ended"]
    gh_out = tmp_path / "gh-out"
    gh_out.write_text("")
    env = {
        **os.environ,
        "CHECK_RC": check_rc,
        "VM_RC": vm_rc,
        "VM_OUTCOME": vm_outcome,
        "GITHUB_OUTPUT": str(gh_out),
    }
    subprocess.run(
        ["bash", "-e", "-c", step["run"]], env=env, cwd=tmp_path, check=True, capture_output=True
    )
    return dict(line.split("=", 1) for line in gh_out.read_text().splitlines())["rc"]


@pytest.mark.parametrize(
    "check_rc,vm_rc,vm_outcome,want",
    [
        ("0", "", "cancelled", "unfinished"),  # cancelled: the server step recorded no code
        ("0", "", "failure", "unfinished"),  # its own time limit ran out
        ("0", "0", "success", "0"),
        ("0", "4", "success", "4"),
        ("2", "", "skipped", "2"),  # refused by the request check
        ("", "", "skipped", "1"),  # the check itself broke
        ("0", "", "skipped", "1"),  # never reached the server (login to Google failed)
    ],
)
def test_a_stopped_server_step_never_borrows_the_checks_success(
    tmp_path, check_rc, vm_rc, vm_outcome, want
):
    assert _end_of_run(tmp_path, check_rc, vm_rc, vm_outcome) == want


def test_an_unfinished_run_is_posted_and_ends_red():
    steps = _steps()
    vm, post, fail = (
        steps["Run on the server"],
        steps["Post on the ticket"],
        steps["Fail the run when the repair did not succeed"],
    )
    # The server step stops under the job's limit, so the job is not cancelled (which would
    # end it grey) and the steps after it still run.
    assert vm["timeout-minutes"] < _job()["timeout-minutes"]
    for step in (post, fail):
        assert step["if"] == "always()"
        assert step["env"]["RC"].startswith("${{ steps.end.outputs.rc")
    r = subprocess.run(
        ["bash", "-c", fail["run"]], env={**os.environ, "RC": "unfinished"}, capture_output=True
    )
    assert r.returncode == 1


def test_repair_on_vm_runs_scripts_at_lower_cpu_priority(server):
    """HIR-1296: repair scripts must yield CPU to the live API and MCP workers."""
    import shutil

    if shutil.which("nice") is None:
        pytest.skip("nice binary not available")
    probe = (
        "import argparse, os\n"
        "ap = argparse.ArgumentParser(); ap.add_argument('--apply', action='store_true')\n"
        "ap.parse_args()\n"
        "print(f'NICE={os.nice(0)}')\n"
    )
    (server["app"] / "scripts" / "check_nice.py").write_text(probe)
    base_nice = os.nice(0)
    r = run(server, script="check_nice.py", mode="dry")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"NICE={min(19, base_nice + 10)}" in r.stdout


def test_vm_systemd_units_and_server_logs_hardening():
    """HIR-1296: API protected from OOM, backup deprioritized, and caddy logs inspectable."""
    import yaml

    api_unit = (ROOT / "deploy" / "hiring-radar.service").read_text()
    assert "OOMScoreAdjust=-500" in api_unit

    backup_unit = (ROOT / "deploy" / "hiring-radar-backup.service").read_text()
    assert "Nice=10" in backup_unit
    assert "IOSchedulingClass=idle" in backup_unit

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "server-logs.yml").read_text())
    on_block = wf.get("on") or wf.get(True)
    options = on_block["workflow_dispatch"]["inputs"]["unit"]["options"]
    assert "caddy" in options

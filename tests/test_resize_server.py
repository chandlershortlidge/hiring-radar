"""deploy/resize-server.sh against a pretend gcloud (tests/fakes_resize): every way the
resize can go wrong must end with the server running, at the old size if need be."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
FAKES = Path(__file__).parent / "fakes_resize"


def run(tmp_path, mode, status="RUNNING", size="e2-micro", **faults):
    (tmp_path / "status").write_text(status + "\n")
    (tmp_path / "size").write_text(size + "\n")
    env = {**os.environ, "FAKE_STATE": str(tmp_path), "PATH": f"{FAKES}:{os.environ['PATH']}"}
    env["PASSED_FILE"] = str(tmp_path / "passed")
    if faults.pop("rehearsed", True):
        (tmp_path / "passed").write_text(str(int(__import__("time").time())))
    env.update({k: str(v) for k, v in faults.items()})
    p = subprocess.run(
        ["bash", str(ROOT / "deploy" / "resize-server.sh"), mode],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    state = (tmp_path / "status").read_text().strip(), (tmp_path / "size").read_text().strip()
    calls = (tmp_path / "calls").read_text()
    return p.returncode, state, p.stdout, calls


def test_check_changes_nothing(tmp_path):
    rc, state, out, calls = run(tmp_path, "--check")
    assert rc == 0 and "CHECK PASSED" in out and state == ("RUNNING", "e2-micro")
    assert "rights present" in out
    assert "instances stop" not in calls and "set-machine-type" not in calls


def test_go_backs_up_snapshots_resizes_and_checks(tmp_path):
    rc, state, out, calls = run(tmp_path, "--go")
    assert rc == 0 and "DONE" in out and state == ("RUNNING", "e2-small")
    order = [
        calls.index(s)
        for s in (
            "backup",
            "instances stop",
            "disks snapshot",
            "set-machine-type",
            "instances start",
        )
    ]
    assert order == sorted(order)


@pytest.mark.parametrize(
    "fault",
    [
        {"FAKE_BUSY": "hiring-radar-poll-us"},
        {"FAKE_NO_STATIC": 1},
        {"FAKE_BACKUP_FAILS": 1},
        {"FAKE_NO_BACKUP": 1},
        {"FAKE_NOT_READY": "no-swap-in-fstab"},
        {"FAKE_SITE_DOWN": 1},
        {"FAKE_ACCOUNT": ""},
        {"FAKE_RELEASES_RUNNING": 1},
        {"FAKE_NO_PERMS": 1},
    ],
)
def test_a_failed_check_stops_before_the_server_is_touched(tmp_path, fault):
    rc, state, out, calls = run(tmp_path, "--go", **fault)
    assert rc == 1 and "nothing was changed" in out and state == ("RUNNING", "e2-micro")
    assert "instances stop" not in calls


@pytest.mark.parametrize("fault", [{"FAKE_START_FAILS": 1}, {"FAKE_SNAP_FAILS": 1}])
def test_a_failure_while_stopped_puts_the_old_size_back_and_starts(tmp_path, fault):
    rc, state, out, _ = run(tmp_path, "--go", **fault)
    assert rc == 1 and state == ("RUNNING", "e2-micro") and "back on e2-micro" in out


def test_a_run_cut_off_while_stopped_is_picked_up(tmp_path):
    rc, state, out, _ = run(tmp_path, "--go", status="TERMINATED")
    assert rc == 0 and state == ("RUNNING", "e2-small") and "picking up" in out


def test_a_second_run_only_checks(tmp_path):
    rc, state, _, calls = run(tmp_path, "--go", size="e2-small")
    assert rc == 0 and state == ("RUNNING", "e2-small") and "instances stop" not in calls


def test_go_refuses_without_a_passed_rehearsal(tmp_path):
    rc, state, out, calls = run(tmp_path, "--go", rehearsed=False)
    assert rc == 1 and "no passed rehearsal" in out and "instances stop" not in calls


def test_rehearsal_boots_a_copy_and_never_touches_the_real_server(tmp_path):
    rc, state, out, calls = run(tmp_path, "--rehearse", rehearsed=False)
    assert rc == 0 and "REHEARSAL PASSED" in out and "6.1.0-58" in out
    assert state == ("RUNNING", "e2-micro") and (tmp_path / "passed").exists()
    assert "--network-interface=no-address" in calls and "instances stop" not in calls
    assert not (tmp_path / "copy").exists() and (tmp_path / "snapdel").exists()  # tidied up


@pytest.mark.parametrize(
    "fault", [{"FAKE_COPY_PANICS": 1}, {"FAKE_COPY_MEMK": 990000}, {"FAKE_CREATE_FAILS": 1}]
)
def test_a_failed_rehearsal_blocks_go_and_tidies_up(tmp_path, fault):
    rc, state, out, _ = run(tmp_path, "--rehearse", rehearsed=False, **fault)
    assert rc == 1 and state == ("RUNNING", "e2-micro")
    assert not (tmp_path / "passed").exists() and not (tmp_path / "copy").exists()

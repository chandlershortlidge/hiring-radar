"""token_report: tokens a lead agent round used, per role, from made-up usage records (HIR-1133)."""

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("token_report", ROOT / "scripts" / "token_report.py")
tr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tr)

SID = "sess-1"
SINCE = datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc)
SECRET = "PROMPT-TEXT-MUST-NOT-LEAK"


def reply(mid, when, inp=1, cw=10, cr=100, out=5):
    return {
        "type": "assistant",
        "timestamp": when,
        "message": {
            "id": mid,
            "content": [{"type": "text", "text": SECRET}],
            "usage": {
                "input_tokens": inp,
                "cache_creation_input_tokens": cw,
                "cache_read_input_tokens": cr,
                "output_tokens": out,
            },
        },
    }


def user(when):
    return {"type": "user", "timestamp": when, "message": {"role": "user", "content": SECRET}}


def write(path, entries, tail=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries) + tail, "utf-8")


def helper(root, aid, meta, entries):
    folder = root / "proj" / SID / "subagents"
    write(folder / f"agent-{aid}.jsonl", entries)
    if meta is not None:
        (folder / f"agent-{aid}.meta.json").write_text(json.dumps(meta), "utf-8")


def lead(root, entries, tail=""):
    write(root / "proj" / f"{SID}.jsonl", entries, tail)


def run(root, since=SINCE, until=None):
    return tr.report(root, SID, since, until)


def test_counts_each_kind_separately_per_role(tmp_path):
    lead(
        tmp_path, [user("2026-12-19T06:01:00Z"), reply("m1", "2026-12-19T06:01:05Z", 3, 30, 300, 7)]
    )
    helper(
        tmp_path,
        "a",
        {"agentType": "claude", "description": "Work HIR-12"},
        [reply("w1", "2026-12-19T06:02:00Z", 2, 20, 200, 4)],
    )
    helper(
        tmp_path,
        "b",
        {"agentType": "reviewer", "description": "Review PR 5"},
        [reply("r1", "2026-12-19T06:03:00Z", 1, 1500, 2_100_000, 12_345)],
    )
    out = run(tmp_path)
    assert out["measured"] is True
    assert out["roles"]["lead agent"] == {
        "input": 3,
        "cache_write": 30,
        "cache_read": 300,
        "output": 7,
    }
    assert out["roles"]["worker"] == {"input": 2, "cache_write": 20, "cache_read": 200, "output": 4}
    assert out["roles"]["reviewer"]["cache_read"] == 2_100_000
    assert out["helpers_started"] == 2
    assert out["tickets"] == {
        "HIR-12": {"input": 2, "cache_write": 20, "cache_read": 200, "output": 4}
    }
    line = out["line"]
    assert line.startswith(
        "Tokens this round: lead agent: fresh in 3, cache writes 30, cache reads 300, out 7;"
    )
    assert "worker (1): fresh in 2" in line
    assert "reviewer (1): fresh in 1, cache writes 2k, cache reads 2.1M, out 12k" in line
    assert line.endswith("Helpers started: 2.")


def test_a_reply_written_several_times_is_counted_once(tmp_path):
    same = reply("m1", "2026-12-19T06:01:05Z")
    lead(tmp_path, [same, same, same, reply("m2", "2026-12-19T06:02:00Z")])
    out = run(tmp_path)
    assert out["roles"]["lead agent"]["output"] == 10


def test_only_this_round_counts(tmp_path):
    lead(
        tmp_path,
        [
            reply("old", "2026-12-19T05:59:59Z", out=1000),
            reply("now", "2026-12-19T06:30:00Z", out=5),
            reply("later", "2026-12-19T08:00:00Z", out=2000),
        ],
    )
    helper(
        tmp_path,
        "old",
        {"agentType": "senior", "description": "Senior decides HIR-9"},
        [reply("s1", "2026-12-19T05:00:00Z")],
    )
    out = run(tmp_path, until=datetime(2026, 12, 19, 7, 0, tzinfo=timezone.utc))
    assert out["roles"] == {
        "lead agent": {"input": 1, "cache_write": 10, "cache_read": 100, "output": 5}
    }
    assert out["helpers_started"] == 0
    assert "senior" not in out["line"]


def test_roles_from_kind_and_task_name(tmp_path):
    assert tr.role_of({"agentType": "bug-hunter", "description": "Bug hunt PR 1"}) == "bug hunter"
    assert tr.role_of({"agentType": "decider"}) == "decider"
    assert tr.role_of({"agentType": "senior"}) == "senior"
    assert tr.role_of({"agentType": "claude", "description": "Check-fix PR 896"}) == "worker"
    assert (
        tr.role_of({"agentType": "claude", "description": "Fix PR 917 second send-back"})
        == "worker"
    )
    assert tr.role_of({"agentType": "claude", "description": "Repair PR 3"}) == "worker"
    assert (
        tr.role_of({"agentType": "general-purpose", "description": "Sort new tickets"}) == "other"
    )
    assert tr.role_of({}) == "other"
    assert tr.ticket_of({"description": "Work hir-1133 now"}) == "HIR-1133"
    assert tr.ticket_of({"description": "Review PR 5"}) is None


def test_no_session_record_is_not_measured(tmp_path):
    out = run(tmp_path)
    assert out["measured"] is False
    assert out["line"].startswith("Tokens this round: not measured")
    assert tr.report(tmp_path, None, SINCE)["measured"] is False


def test_unreadable_helper_record_is_named_and_the_rest_still_counts(tmp_path):
    lead(tmp_path, [reply("m1", "2026-12-19T06:01:00Z")], tail='{"broken json\n')
    folder = tmp_path / "proj" / SID / "subagents"
    (folder / "agent-x.jsonl").mkdir(parents=True)  # opening a folder as a file fails
    helper(tmp_path, "y", None, [reply("h1", "2026-12-19T06:02:00Z")])  # no meta file
    out = run(tmp_path)
    assert out["measured"] is True
    assert out["unreadable"] == 1
    assert out["roles"]["other"]["output"] == 5
    assert out["line"].endswith("1 helper record not measured.")


def test_empty_round_is_not_measured(tmp_path):
    lead(tmp_path, [user("2026-12-19T06:01:00Z")])
    assert (
        run(tmp_path)["line"]
        == "Tokens this round: not measured (no replies recorded in this round)."
    )


def test_cli_never_fails_and_prints_no_message_text(tmp_path, capsys, monkeypatch):
    lead(tmp_path, [user("2026-12-19T06:01:00Z"), reply("m1", "2026-12-19T06:01:05Z")])
    helper(
        tmp_path,
        "a",
        {"agentType": "claude", "description": "Work HIR-1"},
        [user("2026-12-19T06:02:00Z"), reply("w1", "2026-12-19T06:02:01Z")],
    )
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    args = ["--projects-dir", str(tmp_path), "--session-id", SID]
    assert tr.main(args + ["--since", "2026-12-19T06:00:00Z"]) == 0
    printed = capsys.readouterr().out
    assert SECRET not in printed
    assert json.loads(printed)["measured"] is True
    for bad in ([], ["--since", "yesterday"]):
        assert tr.main(args + bad) == 0
        assert "not measured" in json.loads(capsys.readouterr().out)["line"]

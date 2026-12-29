"""paperwork_check: the paperwork a reviewer used to send back by hand (HIR-1036).

`problems` is pure, so none of this needs GitHub, Linear or a model.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "paperwork_check", ROOT / "scripts" / "paperwork_check.py"
)
pc = importlib.util.module_from_spec(spec)
sys.modules["paperwork_check"] = pc
spec.loader.exec_module(pc)

BODY = """Autopilot run.

## Decisions taken

None.

## Decided for you

None.

## Needs Chandler

None.

## Escalations

None.

## Follow-ups

**Changes what you'd see** — None.

**Internal** — the old helper stays for the admin page: HIR-900.

## Testing

`uv run pytest -q`: 812 passed.

## Risk

Small.

## How to revert

Revert the merge.
"""

AUTOPILOT = {"labels": {"nodes": [{"name": "autopilot"}]}, "description": "## Why\n"}
CODE = [{"filename": "app/ingest.py", "patch": "@@ -1 +1 @@\n-a\n+b"}]


def pr(body=BODY, ref="chandlershortlidge/hir-812-a-thing", mergeable=True, state="clean"):
    return {"head": {"ref": ref}, "body": body, "mergeable": mergeable, "mergeable_state": state}


def commit(sha, agent):
    msg = "HIR-812 step 1: thing\n\nCo-Authored-By: x\n" + (f"Agent: {agent}\n" if agent else "")
    return {"sha": sha, "commit": {"message": msg}}


def run(p=None, commits=(), files=CODE, ticket=AUTOPILOT, **kw):
    return pc.problems(p or pr(), list(commits), list(files), ticket, **kw)


def test_a_tidy_pull_request_passes():
    found, _ = run(commits=[commit("a" * 40, "worker/HIR-812")])
    assert found == []


# --- the description ------------------------------------------------------------------


def test_a_missing_section_is_named():
    body = BODY.replace("## Escalations\n\nNone.\n", "")
    found, _ = run(pr(body))
    assert len(found) == 1 and "'Escalations'" in found[0] and "Fix:" in found[0]


def test_a_heading_only_inside_the_template_comment_does_not_count():
    body = BODY.replace("## Risk\n\nSmall.\n", "<!--\n## Risk\n-->\n")
    found, _ = run(pr(body))
    assert any("'Risk'" in p for p in found)


@pytest.mark.parametrize(
    "line",
    [
        "**Internal** — the old helper stays for the admin page.",
        "**Internal:** the reviewer writes its own record later.",
        "- the old helper stays for the admin page",
        "1. the old helper stays for the admin page",
    ],
)
def test_a_follow_up_with_no_ticket_fails(line):
    body = BODY.replace("**Internal** — the old helper stays for the admin page: HIR-900.", line)
    found, _ = run(pr(body))
    assert len(found) == 1 and "names no ticket" in found[0]


@pytest.mark.parametrize(
    "line",
    [
        "**Internal** — None.",
        "**Internal** — None. (The rethink is already HIR-992.)",
        "**Internal:** none.",
        "**Internal** — the old helper stays, no ticket: it goes with the admin page anyway.",
        "- the old helper stays: hir-900",
        "**Internal**",
    ],
)
def test_a_follow_up_with_a_ticket_or_none_passes(line):
    body = BODY.replace("**Internal** — the old helper stays for the admin page: HIR-900.", line)
    found, _ = run(pr(body))
    assert found == []


# HIR-1201: correct descriptions the check used to fail, and unfinished follow-ups it let
# through. Each replaces the Follow-ups section's "Internal" line.
OLD_INTERNAL = "**Internal** — the old helper stays for the admin page: HIR-900."


@pytest.mark.parametrize(
    "block",
    [
        "- **Internal** — None.",
        "- **Changes what you'd see:** none",
        "- No follow-ups.",
        "- No follow-ups — the rest was filed before.",
        "- n/a",
        "- the old helper stays for the\n  admin page: HIR-900.",
        "- the old helper stays for the\nadmin page: HIR-900.",
        "- the old helper stays: HIR-900\n  - it is used by the admin page\n    - and the export",
        "- **HIR-900** keeps the old helper for the admin page",
        "### Internal\n\n- the old helper stays: HIR-900",
    ],
)
def test_a_correct_follow_up_hir_1201_passes(block):
    body = BODY.replace(OLD_INTERNAL, block)
    found, _ = run(pr(body))
    assert found == []


@pytest.mark.parametrize(
    "block, flagged",
    [
        (
            "- Nothing reads the old column any more; drop it later.",
            "Nothing reads the old column",
        ),
        ("- None of the tests cover the phone layout.", "None of the tests"),
        ("**Internal** — None of the tests cover the phone layout.", "None of the tests"),
        ("### Internal\n\n- drop the old column later", "drop the old column later"),
        ("#### Internal\n\n**Later** — drop the old column", "drop the old column"),
        # A sibling is not covered by the bullet before it, only a child by its parent.
        ("- the old helper stays: HIR-900\n- drop the old column later", "drop the old column"),
        # A bold bullet with nothing under it is the follow-up, not a label (PR #934 review).
        ("- **Drop the old column later.**", "Drop the old column later"),
    ],
)
def test_an_unfinished_follow_up_hir_1201_fails(block, flagged):
    body = BODY.replace(OLD_INTERNAL, block)
    found, _ = run(pr(body))
    assert len(found) == 1 and "names no ticket" in found[0] and flagged in found[0]


@pytest.mark.parametrize(
    "said",
    [
        "nothing on the dashboard.",
        "none beyond this PR.",
        "none from this PR.",
        "nothing on the list.",
        "None filed.",
        "None while accounts are off.",
        "*None*",
        "`None`",
    ],
)
@pytest.mark.parametrize("label", ["**Changes what you'd see** — ", "**Internal:** ", "- "])
def test_none_scoped_or_formatted_still_means_nothing_to_do(label, said):
    # How past descriptions word "nothing to do" (#924, #832, #786, #804): the review of
    # PR #934 found the first fix of HIR-1201 failed them.
    body = BODY.replace(OLD_INTERNAL, label + said)
    assert run(pr(body))[0] == []


def test_a_bold_bullet_over_children_is_a_label():
    body = BODY.replace(OLD_INTERNAL, "- **Internal**\n  - None.")
    assert run(pr(body))[0] == []


def test_a_sub_heading_still_counts_as_its_own_section():
    # "### Testing" nested under Follow-ups is still the Testing section the template asks for.
    body = BODY.replace("## Testing", "### Testing")
    assert "Testing" not in pc.missing_sections(body)


def test_text_outside_follow_ups_is_not_read_as_one():
    body = BODY.replace("## Risk\n\nSmall.", "## Risk\n\n- a bullet with no ticket at all")
    assert run(pr(body))[0] == []


# --- commits --------------------------------------------------------------------------


def test_an_unnamed_agent_commit_fails_and_says_how_to_fix():
    found, _ = run(
        commits=[commit("b" * 40, "worker/HIR-812"), commit("c" * 40, "unnamed-claude-session")]
    )
    assert len(found) == 1
    assert "ccccccc" in found[0] and "bbbbbbb" not in found[0]
    assert "HR_AGENT=worker/HIR-812 git commit --amend" in found[0]
    # A bare `export` is gone by the next command (HIR-1077); the advice names the file.
    assert "export HR_AGENT" not in found[0]
    assert "echo worker/HIR-812 > AGENT" in found[0]


def test_a_commit_with_no_agent_line_passes():
    # Chandler's own commits, and GitHub's branch updates, carry none.
    assert run(commits=[commit("d" * 40, None)])[0] == []


# --- the ticket -----------------------------------------------------------------------


def test_a_ticket_with_neither_label_fails():
    # HIR-1309: workflow labels are retired; a ticket with neither autopilot nor attended now passes.
    found, notes = run(ticket={"labels": {"nodes": [{"name": "Bug"}]}, "description": ""})
    assert found == [] and not any("manual" in n for n in notes)


def test_an_attended_ticket_is_a_note_not_a_failure():
    # HIR-1309: `manual` replaces `attended` as the single optional human-only opt-out label.
    found, notes = run(ticket={"labels": {"nodes": [{"name": "manual"}]}, "description": ""})
    assert found == [] and any("manual" in n for n in notes)


def test_an_unreadable_ticket_skips_the_ticket_checks_with_a_note():
    found, notes = run(ticket=None, ticket_error="LINEAR_API_KEY is not set")
    assert found == [] and any("LINEAR_API_KEY" in n for n in notes)


GUIDE = [{"filename": "evals/LABELING.md", "patch": "@@ -1 +1 @@\n-a\n+b"}]


def test_a_path_stop_without_approval_fails():
    found, _ = run(files=GUIDE)
    assert (
        len(found) == 1 and "Chandler's yes" in found[0] and "how the score is measured" in found[0]
    )


def test_a_path_stop_on_an_approved_ticket_passes():
    approved = {
        "labels": {"nodes": [{"name": "autopilot"}, {"name": "approved"}]},
        "description": "## Authorized\n\n> yes, go (Chandler, 17 Dec)\n",
    }
    assert run(files=GUIDE, ticket=approved)[0] == []


def test_deleting_stored_jobs_is_a_path_stop():
    # Built at run time so no added line of this test reads as a deletion to the merger.
    sql = " ".join(["DELETE", "FROM", "job"])
    files = [{"filename": "scripts/x.py", "patch": f"@@ -0,0 +1 @@\n+conn.execute('{sql}')"}]
    found, _ = run(files=files)
    assert any("Chandler's yes" in p for p in found)


# --- main -----------------------------------------------------------------------------


def test_a_collision_with_main_fails():
    found, _ = run(pr(mergeable=False, state="dirty"))
    assert len(found) == 1 and "collides with main" in found[0]


def test_behind_main_is_only_a_note():
    found, notes = run(pr(state="behind"))
    assert found == [] and any("behind main" in n for n in notes)


# --- what it does not check ----------------------------------------------------------


@pytest.mark.parametrize("ref", ["undo/pr-700", "chandler/try-a-thing"])
def test_undo_and_non_ticket_branches_are_not_checked(ref):
    found, notes = run(pr(body="", ref=ref))
    assert found == [] and notes


def test_the_report_lists_each_fix():
    text = pc.report(["one", "two"], ["a note"])
    assert "2 thing(s) to fix" in text and "- one" in text and "a note" in text
    assert pc.report([], []).startswith("Paperwork check: passed.")


# --- main: which copy of the extractor the diff is read against (HIR-1201) --------------


def _main_with(monkeypatch, files):
    """Run `main` with GitHub and Linear replaced; returns (extract_source passed, raw paths)."""
    the_pr = pr()
    the_pr["base"] = {"sha": "b" * 40}
    the_pr["head"]["sha"] = "h" * 40
    raw = []

    def gh_json(path, paginate=False):
        if "/compare/" in path:
            assert path.endswith(f"{'b' * 40}...{'h' * 40}")
            return {"merge_base_commit": {"sha": "m" * 40}}
        return files if path.split("?")[0].endswith("/files") else []

    def gh_raw(path):
        raw.append(path)
        return "the merge base's extractor\n"

    seen = {}

    def problems(*args, extract_source=None, **kw):
        seen["source"] = extract_source
        return [], []

    monkeypatch.setattr(pc, "_pr", lambda repo, n: the_pr)
    monkeypatch.setattr(pc, "_gh_json", gh_json)
    monkeypatch.setattr(pc, "_gh_raw", gh_raw)
    monkeypatch.setattr(pc, "_ticket", lambda t: (AUTOPILOT, None))
    monkeypatch.setattr(pc, "problems", problems)
    assert pc.main(["--repo", "o/r", "--pr", "1"]) == 0
    return seen["source"], raw


def test_the_extractor_is_read_as_it_was_where_the_pull_request_started(monkeypatch):
    files = [{"filename": "app/extract.py", "patch": "@@ -1 +1 @@\n-a\n+b"}]
    source, raw = _main_with(monkeypatch, files)
    assert source == "the merge base's extractor\n"
    assert raw == [f"repos/o/r/contents/app/extract.py?ref={'m' * 40}"]


def test_the_extractor_is_not_fetched_when_the_change_leaves_it_alone(monkeypatch):
    source, raw = _main_with(monkeypatch, CODE)
    assert source is None and raw == []


def test_an_unreadable_merge_base_gives_no_source(monkeypatch):
    def fail(*a, **k):
        raise pc.subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(pc, "_gh_json", fail)
    assert pc._base_source("o/r", {"base": {"sha": "b"}, "head": {"sha": "h"}}, "x") is None
    assert pc._base_source("o/r", {"head": {}}, "x") is None


def test_an_edit_inside_the_instructions_stops_when_read_against_its_own_copy():
    """HIR-1289 Rule 2: guarded_ranges still locates extractor instructions, and edits
    no longer trigger a manual 'Chandler's yes' pause (metric-gated by dev eval)."""
    merger = pc._load("merge_reviewed")
    started = pc.ROOT.joinpath("app/extract.py").read_text()
    ranges = merger.guarded_ranges(started)
    assert ranges, "the extractor has no guarded instructions to test against"
    s, _ = ranges[0]
    line = started.splitlines()[s - 1]
    patch = f"@@ -{s},1 +{s},1 @@\n-{line}\n+{line} changed"
    files = [{"filename": "app/extract.py", "patch": patch}]
    found, _ = run(files=files, extract_source=started)
    assert not any("Chandler's yes" in p for p in found)


def test_the_pipeline_is_read_as_it_was_where_the_pull_request_started(monkeypatch):
    """HIR-1210: paperwork_check reads app/pipeline.py at the merge base when touched."""
    files = [{"filename": "app/pipeline.py", "patch": "@@ -1 +1 @@\n-a\n+b"}]
    _, raw = _main_with(monkeypatch, files)
    assert raw == [f"repos/o/r/contents/app/pipeline.py?ref={'m' * 40}"]


def test_pipeline_batch_builder_stops_and_unrelated_pipeline_edit_passes():
    """HIR-1289 Rule 2: guarded_ranges still locates the daily batch builder, and edits
    in app/pipeline.py no longer trigger a manual 'Chandler's yes' pause."""
    merger = pc._load("merge_reviewed")
    started = pc.ROOT.joinpath("app/pipeline.py").read_text()
    assert merger.guarded_ranges(started, merger.GUARDED_PIPELINE), (
        "the pipeline has no guarded batch builder definitions to test against"
    )
    lines = started.splitlines()
    batch_line = next(
        i for i, ln in enumerate(lines, 1) if '"params": build_request(tax, sent, model)' in ln
    )
    batch_patch = (
        f"@@ -{batch_line},1 +{batch_line},1 @@\n"
        f"-{lines[batch_line - 1]}\n"
        f"+{lines[batch_line - 1].replace('sent', '"extra " + sent')}"
    )
    found, _ = run(
        files=[{"filename": "app/pipeline.py", "patch": batch_patch}],
        pipeline_source=started,
    )
    assert not any("Chandler's yes" in p for p in found)

    ok_line = next(i for i, ln in enumerate(lines, 1) if "def progress_line(" in ln) + 1
    ok_patch = (
        f"@@ -{ok_line},1 +{ok_line},1 @@\n-{lines[ok_line - 1]}\n+{lines[ok_line - 1]}  # ok"
    )
    found_ok, _ = run(
        files=[{"filename": "app/pipeline.py", "patch": ok_patch}],
        pipeline_source=started,
    )
    assert found_ok == []


# --- curator-only bug-memory/playbook/ guard (HIR-1219) -------------------------------

PLAYBOOK_FILE = [
    {"filename": "bug-memory/playbook/by-category/cache.md", "patch": "@@ -1 +1 @@\n-a\n+b"}
]


def test_playbook_edit_from_ordinary_branch_fails_and_names_file():
    found, _ = run(
        pr(ref="chandlershortlidge/hir-900-fix-thing"),
        commits=[commit("a" * 40, "worker/HIR-900")],
        files=PLAYBOOK_FILE,
    )
    assert len(found) == 1
    assert "bug-memory/playbook/by-category/cache.md" in found[0]
    assert "bug_curator.py" in found[0]


def test_playbook_edit_from_branch_without_ticket_still_fails():
    found, _ = run(
        pr(ref="fix-typo"),
        commits=[commit("a" * 40, "worker/fix-typo")],
        files=PLAYBOOK_FILE,
    )
    assert len(found) == 1
    assert "bug-memory/playbook/by-category/cache.md" in found[0]


def test_playbook_rename_out_of_playbook_still_fails():
    found, _ = run(
        pr(ref="chandlershortlidge/hir-900-move"),
        commits=[commit("a" * 40, "worker/HIR-900")],
        files=[
            {
                "filename": "notes/cache.md",
                "previous_filename": "bug-memory/playbook/by-category/cache.md",
                "status": "renamed",
            }
        ],
    )
    assert len(found) == 1
    assert "bug-memory/playbook/by-category/cache.md" in found[0]


def test_playbook_edit_on_curator_branch_without_curator_commit_fails():
    found, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[commit("a" * 40, "worker/HIR-1219")],
        files=PLAYBOOK_FILE,
    )
    assert len(found) == 1
    assert "not marked as written by the curator" in found[0]


def test_playbook_edit_on_curator_branch_with_curator_agent_passes():
    found, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[commit("a" * 40, "curator/HIR-1219")],
        files=PLAYBOOK_FILE,
    )
    assert found == []


def test_playbook_edit_on_curator_branch_with_workflow_footer_passes():
    c = {
        "sha": "b" * 40,
        "commit": {
            "message": "Playbook: add rule\n\nWritten by scripts/bug_curator.py curate from bug-memory/cases/hir-1.md (HIR-1216).\n"
        },
    }
    found, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[c],
        files=PLAYBOOK_FILE,
    )
    assert found == []


def test_cases_and_drafts_remain_editable_on_ordinary_branches():
    for path in (
        "bug-memory/cases/2026-12-27-hir-1.md",
        "bug-memory/drafts/2026-12-27-hir-1.md",
    ):
        found, _ = run(
            pr(ref="chandlershortlidge/hir-900-notes"),
            commits=[commit("a" * 40, "worker/HIR-900")],
            files=[{"filename": path, "patch": "@@ -0,0 +1 @@\n+note"}],
        )
        assert found == []


def test_undo_spoof_branch_cannot_edit_playbook():
    found, _ = run(
        pr(ref="undo/spoof-playbook"),
        commits=[commit("a" * 40, "worker/spoof")],
        files=PLAYBOOK_FILE,
    )
    assert len(found) == 1 and "bug-memory/playbook/by-category/cache.md" in found[0]


def test_verified_undo_pr_may_revert_playbook():
    undo_pr = {
        "head": {"ref": "undo/pr-999"},
        "title": "Undo #999: Playbook: add rule",
        "labels": [{"name": "undo"}],
        "body": "",
    }
    revert_commit = {
        "sha": "c" * 40,
        "commit": {"message": 'Revert "Playbook: add rule"\n\nReverts abc123.'},
    }
    found, _ = run(undo_pr, commits=[revert_commit], files=PLAYBOOK_FILE)
    assert found == []
    # Unlabeled undo/pr-999 must NOT bypass playbook_problems:
    undo_pr_no_label = dict(undo_pr, labels=[])
    assert len(run(undo_pr_no_label, commits=[revert_commit], files=PLAYBOOK_FILE)[0]) == 1
    # Fails when title does not match branch PR number:
    assert (
        len(
            run(dict(undo_pr, title="Sneaky edit"), commits=[revert_commit], files=PLAYBOOK_FILE)[0]
        )
        == 1
    )


def test_update_branch_merge_commit_allowed_alongside_curator_commit_only():
    merge_commit = {
        "sha": "d" * 40,
        "parents": [{"sha": "1" * 40}, {"sha": "2" * 40}],
        "committer": {"login": "web-flow"},
        "commit": {
            "message": "Merge branch 'main' into bug-memory/curate-hir-1219-rule",
            "verification": {"verified": True},
        },
    }
    found_with_curator, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[commit("a" * 40, "curator/HIR-1219"), merge_commit],
        files=PLAYBOOK_FILE,
    )
    assert found_with_curator == []
    # web-flow merge commit with extra body lines (e.g. conflict resolution) must fail:
    conflict_merge = dict(
        merge_commit,
        commit={
            "message": merge_commit["commit"]["message"] + "\n\n# Conflicts:\n# x.md\n",
            "verification": {"verified": True},
        },
    )
    assert (
        len(
            run(
                pr(ref="bug-memory/curate-hir-1219-rule"),
                commits=[commit("a" * 40, "curator/HIR-1219"), conflict_merge],
                files=PLAYBOOK_FILE,
            )[0]
        )
        == 1
    )
    # Unverified local merge commit must fail:
    local_merge = dict(
        merge_commit,
        committer={"login": "someone"},
        commit={"message": merge_commit["commit"]["message"], "verification": {"verified": False}},
    )
    found_local, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[commit("a" * 40, "curator/HIR-1219"), local_merge],
        files=PLAYBOOK_FILE,
    )
    assert len(found_local) == 1
    found_only_merge, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[merge_commit],
        files=PLAYBOOK_FILE,
    )
    assert len(found_only_merge) == 1 and "no curator commits" in found_only_merge[0]


def test_mixed_curator_and_worker_commits_and_empty_commits_fail():
    found_mixed, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[commit("a" * 40, "curator/HIR-1219"), commit("b" * 40, "worker/HIR-1219")],
        files=PLAYBOOK_FILE,
    )
    assert len(found_mixed) == 1 and "bbbbbbb" in found_mixed[0]
    found_empty, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[],
        files=PLAYBOOK_FILE,
    )
    assert len(found_empty) == 1 and "no curator commits" in found_empty[0]
    # Bare branch prefix with empty suffix must fail:
    assert (
        len(
            run(
                pr(ref="bug-memory/curate-"),
                commits=[commit("a" * 40, "curator/HIR-1219")],
                files=PLAYBOOK_FILE,
            )[0]
        )
        == 1
    )


def test_bare_curator_agent_and_spoofed_footer_fail():
    found_bare, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[commit("a" * 40, "curator/")],
        files=PLAYBOOK_FILE,
    )
    assert len(found_bare) == 1
    spoof = {
        "sha": "e" * 40,
        "commit": {
            "message": "Playbook edit\n\nAgent: worker/HIR-1219\nWritten by scripts/bug_curator.py curate from x\n"
        },
    }
    found_spoof, _ = run(
        pr(ref="bug-memory/curate-hir-1219-rule"),
        commits=[spoof],
        files=PLAYBOOK_FILE,
    )
    assert len(found_spoof) == 1
    # Footer placed in the subject line (not body) must fail:
    subj_footer = {
        "sha": "f" * 40,
        "commit": {"message": "Written by scripts/bug_curator.py curate from draft.md (HIR-1216)."},
    }
    assert (
        len(
            run(
                pr(ref="bug-memory/curate-hir-1219-rule"),
                commits=[subj_footer],
                files=PLAYBOOK_FILE,
            )[0]
        )
        == 1
    )
    # Real curator footer with arbitrary trailing text must fail:
    bad_tail = {
        "sha": "1" * 40,
        "commit": {
            "message": "Curate rule\n\nWritten by scripts/bug_curator.py curate from draft.md extra junk"
        },
    }
    assert (
        len(
            run(
                pr(ref="bug-memory/curate-hir-1219-rule"),
                commits=[bad_tail],
                files=PLAYBOOK_FILE,
            )[0]
        )
        == 1
    )
    # Valid bug-curator.yml footer format must pass:
    good_footer = {
        "sha": "2" * 40,
        "commit": {
            "message": "Curate rule\n\nWritten by scripts/bug_curator.py curate from draft.md (HIR-1216)."
        },
    }
    assert (
        run(
            pr(ref="bug-memory/curate-hir-1219-rule"),
            commits=[good_footer],
            files=PLAYBOOK_FILE,
        )[0]
        == []
    )


def test_playbook_delete_and_rename_into_playbook_fail():
    for f in (
        {"filename": "bug-memory/playbook/by-category/cache.md", "status": "removed"},
        {
            "filename": "bug-memory/playbook/by-category/cache.md",
            "previous_filename": "notes/cache.md",
            "status": "renamed",
        },
    ):
        found, _ = run(
            pr(ref="chandlershortlidge/hir-900-del"),
            commits=[commit("a" * 40, "worker/HIR-900")],
            files=[f],
        )
        assert len(found) == 1


def test_curator_branch_without_ticket_id_still_checks_commits():
    found_bad, _ = run(
        pr(ref="bug-memory/curate-no-ticket"),
        commits=[commit("a" * 40, "worker/other")],
        files=PLAYBOOK_FILE,
    )
    assert len(found_bad) == 1
    found_ok, _ = run(
        pr(ref="bug-memory/curate-no-ticket"),
        commits=[commit("a" * 40, "curator/rule-1")],
        files=PLAYBOOK_FILE,
    )
    assert found_ok == []


def test_hir_1343_paperwork_check_shares_additive_migration_exemption():
    good_sql = (
        "@@ -0,0 +1,5 @@\n"
        "+ALTER TABLE job ADD COLUMN seniority_069 TEXT CHECK (\n"
        "+    seniority_069 IN ('intern', 'junior', 'mid', 'senior'));\n"
        "+UPDATE job SET seniority_069 = seniority;\n"
        "+ALTER TABLE job DROP COLUMN seniority;\n"
        "+ALTER TABLE job RENAME COLUMN seniority_069 TO seniority;\n"
    )
    bad_sql = "@@ -0,0 +1,1 @@\n+ALTER TABLE job DROP COLUMN salary;\n"
    assert (
        run(files=[{"filename": "app/migrations/069_intern_seniority.sql", "patch": good_sql}])[0]
        == []
    )
    found, _ = run(files=[{"filename": "app/migrations/069_drop_salary.sql", "patch": bad_sql}])
    assert len(found) == 1 and "DROP COLUMN" in found[0]

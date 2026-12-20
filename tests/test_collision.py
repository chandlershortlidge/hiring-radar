"""collision: which collided files a repair may keep both sides of (HIR-305).

The rule under test is the ticket's: where both sides only added text to a log or a list,
keep both; where the same code was changed on both sides, do not guess. The pure part is
tested on merge text; the rest on real merges in a throwaway git repository.
"""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("collision", ROOT / "scripts" / "collision.py")
co = importlib.util.module_from_spec(spec)
spec.loader.exec_module(co)


def block(ours, base, theirs):
    return f"{co.OURS} ours\n{ours}{co.BASE} base\n{base}{co.SEP}\n{theirs}{co.THEIRS} theirs\n"


# --- pure --------------------------------------------------------------------------------


def test_two_additions_at_one_place_are_both_kept_branch_first():
    text, add_only = co.keep_both("# Log\n" + block("entry A\n", "", "entry B\n") + "old entry\n")
    assert add_only
    assert text == "# Log\nentry A\nentry B\nold entry\n"


def test_a_line_changed_on_both_sides_is_not_add_only():
    assert co.keep_both(block("x = 2\n", "x = 1\n", "x = 3\n"))[1] is False


def test_one_changed_collision_spoils_a_file_with_an_add_only_one():
    merged = block("A\n", "", "B\n") + "middle\n" + block("x = 2\n", "x = 1\n", "x = 3\n")
    assert co.keep_both(merged)[1] is False


def test_text_without_a_collision_comes_back_unchanged():
    assert co.keep_both("a\nb\n") == ("a\nb\n", True)


def test_ordinary_seven_character_markers_in_the_text_are_not_read_as_a_collision():
    prose = "Heading\n=======\n<<<<<<< not a marker\n"
    assert co.keep_both(prose) == (prose, True)


def test_a_collision_that_never_closes_is_not_add_only():
    assert co.keep_both(f"{co.OURS} ours\nA\n{co.SEP}\nB\n")[1] is False


ADD_ONLY = block("A\n", "", "B\n")


@pytest.mark.parametrize(
    "path, stages, merged, what",
    [
        ("DECISIONS.md", {1: "a", 2: "b", 3: "c"}, ADD_ONLY, "keep"),
        ("docs/list.txt", {1: "a", 2: "b", 3: "c"}, ADD_ONLY, "keep"),
        # both sides only added, but it is code or data: two additions can break each other
        ("app/queries.py", {1: "a", 2: "b", 3: "c"}, ADD_ONLY, "senior"),
        ("config/feeds.json", {1: "a", 2: "b", 3: "c"}, ADD_ONLY, "senior"),
        # the same lines changed on both sides, prose or not
        ("AGENTS.md", {1: "a", 2: "b", 3: "c"}, block("new\n", "old\n", "other\n"), "senior"),
        # one side deleted the file; both sides created it; git cannot merge it as text
        ("notes.md", {1: "a", 3: "c"}, None, "senior"),
        ("notes.md", {2: "b", 3: "c"}, None, "senior"),
        ("logo.md", {1: "a", 2: "b", 3: "c"}, None, "senior"),
    ],
)
def test_only_add_only_prose_is_kept_everything_else_goes_to_the_senior_agent(
    path, stages, merged, what
):
    got, why = co.verdict(path, stages, merged)
    assert got == what
    assert bool(why) == (what == "senior")


# --- on a real merge ---------------------------------------------------------------------


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def collided(tmp_path):
    """A repository where `main` and a branch each added a log entry at the top of log.md,
    each added a function at the end of code.py, and each changed the same line of
    rule.md; the branch is mid-merge with main."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "log.md").write_text("# Log\n\n## old entry\n\ntext\n")
    (repo / "code.py").write_text("def a():\n    return 1\n")
    (repo / "rule.md").write_text("The limit is 5.\n")
    (repo / "clean.md").write_text("one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")

    def change(who, limit):
        (repo / "log.md").write_text(
            f"# Log\n\n## entry from {who}\n\n{who} text\n\n## old entry\n\ntext\n"
        )
        (repo / "code.py").write_text(f"def a():\n    return 1\n\n\ndef {who}():\n    return 2\n")
        (repo / "rule.md").write_text(f"The limit is {limit}.\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", who)

    git(repo, "switch", "-q", "-c", "ticket")
    change("branch", 7)
    (repo / "clean.md").write_text("one\ntwo\n")  # changed on one side only: merges by itself
    git(repo, "commit", "-q", "-am", "clean")
    git(repo, "switch", "-q", "main")
    change("main", 9)
    git(repo, "switch", "-q", "ticket")
    merge = subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True)
    assert merge.returncode != 0  # it collided
    return repo


def test_the_log_keeps_both_entries_and_the_code_and_the_rule_are_left_for_the_senior_agent(
    collided,
):
    before = {name: (collided / name).read_text() for name in ("code.py", "rule.md")}
    answer = co.repair(apply=True, cwd=collided)

    assert answer["kept_both"] == ["log.md"]
    assert [item["path"] for item in answer["for_senior"]] == ["code.py", "rule.md"]
    log = (collided / "log.md").read_text()
    assert log == (
        "# Log\n\n## entry from branch\n\nbranch text\n\n"
        "## entry from main\n\nmain text\n\n## old entry\n\ntext\n"
    )
    # the two it may not judge are exactly as git left them, and still unmerged
    assert {name: (collided / name).read_text() for name in before} == before
    assert git(collided, "diff", "--name-only", "--diff-filter=U").split() == ["code.py", "rule.md"]


def test_without_apply_nothing_is_written(collided):
    before = (collided / "log.md").read_text()
    answer = co.repair(apply=False, cwd=collided)
    assert answer["kept_both"] == ["log.md"]
    assert (collided / "log.md").read_text() == before
    assert "log.md" in git(collided, "diff", "--name-only", "--diff-filter=U").split()


def test_the_command_fails_while_a_file_is_left_for_the_senior_agent(collided, monkeypatch, capsys):
    monkeypatch.chdir(collided)
    assert co.main(["--apply"]) == 1
    assert '"for_senior"' in capsys.readouterr().out
    # once those are settled by hand, nothing is left and it passes
    for name in ("code.py", "rule.md"):
        git(collided, "checkout", "--ours", "--", name)
        git(collided, "add", "--", name)
    assert co.main([]) == 0


def test_a_file_one_side_deleted_is_left_alone(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "notes.md").write_text("one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "switch", "-q", "-c", "ticket")
    (repo / "notes.md").write_text("one\ntwo\n")
    git(repo, "commit", "-q", "-am", "edit")
    git(repo, "switch", "-q", "main")
    git(repo, "rm", "-q", "notes.md")
    git(repo, "commit", "-q", "-m", "delete")
    git(repo, "switch", "-q", "ticket")
    subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True)

    answer = co.repair(apply=True, cwd=repo)
    assert answer["kept_both"] == []
    assert answer["for_senior"][0]["path"] == "notes.md"
    assert (repo / "notes.md").read_text() == "one\ntwo\n"


# --- the senior agent's question, for a repair worker that cannot ask it (HIR-401) --------


def test_a_hunk_names_whose_lines_are_whose_and_keeps_its_context():
    merged = "a\nb\n" + block("x = 2\n", "x = 1\n", "x = 3\n") + "c\n"
    [hunk] = co.hunks(merged, context=1)
    assert hunk == (
        "b\n<<< the branch\nx = 2\n||| the common ancestor\nx = 1\n=== main\nx = 3\n>>> end\nc\n"
    )


def test_text_without_a_collision_has_no_hunks():
    assert co.hunks("a\nb\n") == []


@pytest.fixture
def import_line(tmp_path):
    """The collision of pull request 245 (HIR-401): both sides added a different module to
    the same import line of a run file."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "run.py").write_text("from app import geo, misses, poll\n\n\ndef run():\n    pass\n")
    (repo / "log.md").write_text("# Log\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "switch", "-q", "-c", "ticket")
    (repo / "run.py").write_text(
        "from app import fixes_only, geo, misses, poll\n\n\ndef run():\n    pass\n"
    )
    (repo / "log.md").write_text("# Log\nbranch\n")
    git(repo, "commit", "-q", "-am", "fixes only mode")
    git(repo, "switch", "-q", "main")
    (repo / "run.py").write_text(
        "from app import boards_to_add, geo, misses, poll\n\n\ndef run():\n    pass\n"
    )
    (repo / "log.md").write_text("# Log\nmain\n")
    git(repo, "commit", "-q", "-am", "boards to add")
    git(repo, "switch", "-q", "ticket")
    assert subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True).returncode
    return repo


def test_the_question_carries_all_three_versions_of_a_code_collision_and_writes_nothing(
    import_line,
):
    before = (import_line / "run.py").read_text()
    text = co.for_senior(cwd=import_line)

    assert "Branch `ticket` collided with main" in text and "1 file(s)" in text
    assert "### run.py" in text and "### log.md" not in text  # prose is the script's own
    assert "both sides changed the same lines" in text
    assert "boards to add" in text  # the commit on main that changed it
    assert "from app import geo, misses, poll" in text  # the ancestor
    assert "from app import fixes_only, geo, misses, poll" in text  # the branch
    assert "from app import boards_to_add, geo, misses, poll" in text  # main
    assert (import_line / "run.py").read_text() == before
    assert git(import_line, "diff", "--name-only", "--diff-filter=U").split() == [
        "log.md",
        "run.py",
    ]


def test_the_command_prints_the_question_and_fails_while_something_is_left(
    import_line, monkeypatch, capsys
):
    monkeypatch.chdir(import_line)
    assert co.main(["--for-senior"]) == 1
    assert "### run.py" in capsys.readouterr().out


def test_a_question_without_a_merge_shows_every_version_and_names_the_missing_one():
    text = co.question(
        {"path": "notes.md", "why": co.missing_side({1: "a", 3: "c"})},
        None,
        "",
        {1: "one\n", 3: "one\nmain line\n"},
    )
    assert "the branch deleted this file and main changed it" in text
    assert "(none found)" in text and "No line-by-line merge exists" in text
    assert "The common ancestor:\n\n````\none\n````" in text
    assert "The branch: no such file." in text
    assert "Main:\n\n````\none\nmain line\n````" in text


def test_a_version_that_is_not_text_is_named_not_shown():
    text = co.question({"path": "logo.png", "why": "x"}, None, "", {1: None, 2: None, 3: None})
    assert text.count("not text, not shown") == 3


@pytest.mark.parametrize(
    "stages, why",
    [
        ({1: "a", 3: "c"}, "the branch deleted this file and main changed it"),
        ({1: "a", 2: "b"}, "main deleted this file and the branch changed it"),
        ({2: "b", 3: "c"}, "both sides created this file"),
    ],
)
def test_the_reason_says_which_side_deleted_or_created_the_file(stages, why):
    assert why in co.verdict("notes.md", stages, None)[1]


def test_context_stops_at_a_neighbouring_collision():
    # two collisions one line apart: neither may show the other's lines as shared context
    merged = (
        "a\n"
        + block("x = 2\n", "x = 1\n", "x = 3\n")
        + "shared\n"
        + block("y = 2\n", "y = 1\n", "y = 3\n")
        + "z\n"
    )
    first, second = co.hunks(merged, context=3)
    assert first.endswith(">>> end\nshared\n")
    assert "y = " not in first
    assert second.startswith("shared\n<<< the branch\n")
    assert "x = " not in second
    assert second.endswith(">>> end\nz\n")


def test_adjacent_collisions_get_no_context_between_them():
    merged = block("x = 2\n", "x = 1\n", "x = 3\n") + block("y = 2\n", "y = 1\n", "y = 3\n")
    first, second = co.hunks(merged, context=3)
    assert first.endswith(">>> end\n") and "y = " not in first
    assert second.startswith("<<< the branch\n") and "x = " not in second


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "keep.txt").write_text("k\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def _deleted_on_main(repo):
    (repo / "notes.md").write_text("one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "add notes")
    git(repo, "switch", "-q", "-c", "ticket")
    (repo / "notes.md").write_text("one\nbranch line\n")
    git(repo, "commit", "-q", "-am", "branch edit")
    git(repo, "switch", "-q", "main")
    git(repo, "rm", "-q", "notes.md")
    git(repo, "commit", "-q", "-m", "main deletes notes")


def _deleted_on_branch(repo):
    (repo / "notes.md").write_text("one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "add notes")
    git(repo, "switch", "-q", "-c", "ticket")
    git(repo, "rm", "-q", "notes.md")
    git(repo, "commit", "-q", "-m", "branch deletes notes")
    git(repo, "switch", "-q", "main")
    (repo / "notes.md").write_text("one\nmain line\n")
    git(repo, "commit", "-q", "-am", "main edits notes")


def _created_by_both(repo):
    git(repo, "switch", "-q", "-c", "ticket")
    (repo / "notes.md").write_text("branch line\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "branch creates notes")
    git(repo, "switch", "-q", "main")
    (repo / "notes.md").write_text("main line\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main creates notes")


@pytest.mark.parametrize(
    "make, why, shown, absent",
    [
        (
            _deleted_on_main,
            "main deleted this file and the branch changed it",
            ["The common ancestor:\n\n````\none\n````", "The branch:\n\n````\none\nbranch line"],
            "Main: no such file.",
        ),
        (
            _deleted_on_branch,
            "the branch deleted this file and main changed it",
            ["The common ancestor:\n\n````\none\n````", "Main:\n\n````\none\nmain line"],
            "The branch: no such file.",
        ),
        (
            _created_by_both,
            "both sides created this file",
            ["The branch:\n\n````\nbranch line\n````", "Main:\n\n````\nmain line\n````"],
            "The common ancestor: no such file.",
        ),
    ],
)
def test_the_question_for_a_deleted_or_twice_created_file_shows_the_versions_that_exist(
    tmp_path, make, why, shown, absent
):
    repo = _repo(tmp_path)
    make(repo)
    git(repo, "switch", "-q", "ticket")
    assert subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True).returncode

    text = co.for_senior(cwd=repo)

    assert "### notes.md" in text
    assert why in text
    for version in shown:
        assert version in text
    assert absent in text
    assert "notes" in text.split("Commits on main that changed it:")[1]  # main's commit named


# --- renames (HIR-1109) ------------------------------------------------------------------


def renamed_merge(tmp_path, on_branch, on_main):
    """A repo whose ticket branch did `on_branch(repo)` and main `on_main(repo)` to a.md,
    with `git merge main` stopped on the ticket branch."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "a.md").write_text("one\ntwo\nthree\nfour\nfive\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "switch", "-q", "-c", "ticket")
    on_branch(repo)
    git(repo, "commit", "-q", "-m", "branch side")
    git(repo, "switch", "-q", "main")
    on_main(repo)
    git(repo, "commit", "-q", "-m", "main side")
    git(repo, "switch", "-q", "ticket")
    subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True)
    return repo


def move(new):
    return lambda repo: git(repo, "mv", "a.md", new)


def delete(repo):
    git(repo, "rm", "-q", "a.md")


def reasons(repo):
    return {i["path"]: i["why"] for i in co.repair(apply=False, cwd=repo)["for_senior"]}


def test_both_sides_renaming_a_file_is_told_as_two_renames(tmp_path):
    why = reasons(renamed_merge(tmp_path, move("b.md"), move("c.md")))
    assert why["a.md"] == "both sides renamed this file: the branch to `b.md`, main to `c.md`"
    assert why["b.md"] == "the branch renamed `a.md` to this file; main renamed `a.md` to `c.md`"
    assert why["c.md"] == "main renamed `a.md` to this file; the branch renamed `a.md` to `b.md`"
    # main never had b.md, so it is never said to have deleted or kept it
    assert "main deleted" not in why["b.md"] and "kept" not in why["b.md"]


def test_a_rename_against_a_deletion_names_the_old_file_and_the_right_side(tmp_path):
    why = reasons(renamed_merge(tmp_path, move("b.md"), delete))
    assert why == {"b.md": "the branch renamed `a.md` to this file; main deleted `a.md`"}
    why = reasons(renamed_merge(tmp_path / "mirror", delete, move("c.md")))
    assert why == {"c.md": "main renamed `a.md` to this file; the branch deleted `a.md`"}


def test_a_rename_onto_a_path_the_other_side_also_has_names_both_versions(tmp_path):
    # main has its own b.md, created fresh: that is the collision, not what main did to a.md
    def create_b(repo):
        (repo / "b.md").write_text("main's own file\n")
        git(repo, "add", "b.md")

    why = reasons(renamed_merge(tmp_path / "add", move("b.md"), create_b))
    assert (
        why["b.md"]
        == "the branch renamed `a.md` to this file; main created its own file at this path"
    )

    # main renamed a different file onto b.md
    def add_c(repo):
        (repo / "c.md").write_text("cee\none\ntwo\n")
        git(repo, "add", "c.md")
        git(repo, "commit", "-q", "-m", "c.md")

    def branch(repo):
        git(repo, "mv", "a.md", "b.md")

    def main(repo):
        git(repo, "mv", "-f", "c.md", "b.md")

    repo = tmp_path / "two" / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "a.md").write_text("one\ntwo\nthree\nfour\nfive\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    add_c(repo)
    git(repo, "switch", "-q", "-c", "ticket")
    branch(repo)
    git(repo, "commit", "-q", "-m", "branch side")
    git(repo, "switch", "-q", "main")
    main(repo)
    git(repo, "commit", "-q", "-m", "main side")
    git(repo, "switch", "-q", "ticket")
    subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True)
    why = reasons(repo)
    assert why["b.md"] == "the branch renamed `a.md` to this file; main renamed `c.md` to this file"
    assert all("kept `a.md`" not in w for w in why.values())


def test_a_renamed_files_commits_on_main_are_found_under_its_old_name(tmp_path, monkeypatch):
    def edit_then_rename(repo):
        (repo / "a.md").write_text("one\ntwo\nthree\nfour\nfive\nsix\n")
        git(repo, "commit", "-q", "-am", "main edits a.md")
        git(repo, "mv", "a.md", "c.md")

    repo = renamed_merge(tmp_path, delete, edit_then_rename)
    monkeypatch.chdir(repo)
    text = co.for_senior()
    assert "main edits a.md" in text and "(none found)" not in text


def test_without_a_rename_one_sided_paths_claim_no_deletion():
    assert (
        co.missing_side({2: "b"}) == "only the branch has a file at this path; main has none here"
    )
    assert (
        co.missing_side({3: "c"}) == "only main has a file at this path; the branch has none here"
    )


# --- a rename with edits on both sides, and a renamed folder (HIR-1212) ------------------


def _two_sided(tmp_path, base, on_branch, on_main):
    """A repo with files `base` ({path: text}), the branch's and main's changes applied,
    and `git merge main` stopped on the ticket branch."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    for path, text in base.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "switch", "-q", "-c", "ticket")
    on_branch(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "branch side")
    git(repo, "switch", "-q", "main")
    on_main(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main adds or edits")
    git(repo, "switch", "-q", "ticket")
    subprocess.run(["git", "merge", "main"], cwd=repo, capture_output=True)
    return repo


LINES = "one\ntwo\nthree\nfour\nfive\nsix\n"


def test_a_renamed_file_changed_on_both_sides_is_still_told_as_a_rename(tmp_path):
    def branch(repo):
        git(repo, "mv", "old/f1.md", "b.md")
        (repo / "b.md").write_text("ONE (branch)\n" + LINES.split("\n", 1)[1])

    def main(repo):
        (repo / "old/f1.md").write_text("ONE (main)\n" + LINES.split("\n", 1)[1])

    repo = _two_sided(tmp_path, {"old/f1.md": LINES}, branch, main)
    assert reasons(repo) == {
        "b.md": "the branch renamed `old/f1.md` to this file; both sides changed the same lines"
    }


def test_a_file_main_added_in_a_folder_the_branch_renamed_is_told_as_that_move(
    tmp_path, monkeypatch
):
    def branch(repo):
        git(repo, "mv", "old", "neu")

    def main(repo):
        (repo / "old/new4.md").write_text("main's new file\n")

    repo = _two_sided(tmp_path, {"old/f1.md": LINES, "old/f2.md": "two\n"}, branch, main)
    why = reasons(repo)
    assert why == {
        "neu/new4.md": "main added `old/new4.md`; the branch renamed the folder `old/` to "
        "`neu/`, so git moved main's new file here"
    }
    monkeypatch.chdir(repo)
    text = co.for_senior()
    assert "main adds or edits" in text and "(none found)" not in text

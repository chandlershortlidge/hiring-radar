"""Which collided files may be repaired by keeping both sides, and which may not (HIR-305).

Run in a checkout where `git merge origin/main` has stopped on conflicts. For every
collided file it answers one of two things:

- **kept both**: both sides only *added* text, at the same place, in a prose file (a log
  or a list in a `.md`, `.txt` or `.rst` file). Neither side changed or removed a line
  the other touched, so nothing is lost by keeping both additions. With `--apply` the file
  is rewritten that way (the branch's addition first, then main's) and staged.
- **for the senior agent**: everything else. The same lines changed on both sides; a file
  one side deleted or both sides created; a file git cannot merge as text; and any
  collision in a code or data file, even one where both sides only added lines. Two
  additions to code at one place can each be right and still break each other, and
  telling which is a judgment, not a rule. Such a file is never touched here.

A worker repairing a collided pull request (`/work-issue` "Repairing a collided pull
request", `.claude/skills/work-issue/repair.md`) runs this instead of deciding by eye, so "do not guess" is code.

With `--for-senior` it writes nothing and prints, for every file it would leave for the
senior agent, the question that agent needs: why the file was left, the commits on main
that changed it, and each collision with the ancestor's, the branch's and main's lines
(HIR-401). A repair worker that cannot start the senior agent itself (one started by a
lead agent run) hands this text back to the lead agent, which passes it on unchanged; the
senior agent reads nothing but files, so the three versions must be in the text.

Does NOT: start or finish a merge, commit, choose between two versions, edit a file it
lists for the senior agent, run tests, or talk to GitHub or Linear. It reads git's own
three versions of each file (the common ancestor, the branch's, main's), never the
conflict markers git wrote into the working file, so text that happens to look like a
marker cannot mislead it.

Invariants:
  - a file is rewritten only when every one of its collisions is add-only and it is
    prose; one collision of the other kind sends the whole file to the senior agent;
  - without `--apply` nothing is written;
  - exit status 0 only when no file is left for the senior agent;
  - the question names which side deleted or created a file and shows every version that
    exists; a collision's context never includes a line of another collision (HIR-905);
  - a file one side renamed is described as a rename, by that side, with the old name,
    also when both sides then changed the same lines; a file git moved because the other
    side renamed its folder is described as that move; a side is never said to have
    deleted or kept a path it never had (HIR-1109, HIR-1212).

    python scripts/collision.py            # say what would happen
    python scripts/collision.py --apply    # keep both where that is safe, list the rest
    python scripts/collision.py --for-senior   # the senior agent's question, as text
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PROSE = (".md", ".txt", ".rst")
# Longer than any run of the same character a real file is likely to start a line with.
MARKER = 31
OURS, BASE, SEP, THEIRS = ("<" * MARKER, "|" * MARKER, "=" * MARKER, ">" * MARKER)


# --- pure --------------------------------------------------------------------------------


def is_prose(path: str) -> bool:
    return path.lower().endswith(PROSE)


def keep_both(merged: str) -> tuple[str, bool]:
    """`merged` is a three-way merge written with both sides and their common ancestor
    between markers of length MARKER. Returns the text with each collision replaced by the
    first side's lines followed by the second's, and whether every collision was add-only:
    its ancestor part empty, so neither side changed or removed anything there.

    When the second value is False the first must not be used."""
    out, add_only = [], True
    part, sides = None, {}
    for line in merged.splitlines(keepends=True):
        mark = line.split(" ")[0].rstrip("\n")
        if part is None and mark == OURS:
            part, sides = "ours", {"ours": [], "base": [], "theirs": []}
        elif part == "ours" and mark == BASE:
            part = "base"
        elif part in ("ours", "base") and mark == SEP:
            part = "theirs"
        elif part == "theirs" and mark == THEIRS:
            if sides["base"] or not sides["ours"] or not sides["theirs"]:
                add_only = False
            out += sides["ours"] + sides["theirs"]
            part = None
        elif part is None:
            out.append(line)
        else:
            sides[part].append(line)
    if part is not None:  # a collision that never closed: not something to rewrite
        add_only = False
    return "".join(out), add_only


def verdict(
    path: str, stages: dict, merged: str | None, moves: dict | None = None
) -> tuple[str, str]:
    """("keep", "") or ("senior", why) for one collided file. `stages` is which of git's
    three versions exist (1 the ancestor, 2 the branch's, 3 main's); `merged` is the
    three-way merge text, or None when git could not merge the file as text; `moves` is
    what each side renamed and deleted (`side_moves`)."""
    if set(stages) != {1, 2, 3}:
        return "senior", missing_side(stages, path, moves)
    if merged is None:
        why = "git cannot merge this file as text"
    elif not keep_both(merged)[1]:
        why = "both sides changed the same lines"
    elif not is_prose(path):
        why = "both sides added lines at the same place in a code or data file"
    else:
        return "keep", ""
    # A file renamed on one side and changed on both is still told as a rename (HIR-1212).
    told = [
        f"{WHO[side]} renamed `{old}` to this file"
        for side in WHO
        if (old := renamed_from(path, side, moves or NO_MOVES)) is not None
    ]
    return "senior", "; ".join(told + [why])


NO_MOVES = {
    "branch": {"renamed": {}, "deleted": set(), "added": set()},
    "main": {"renamed": {}, "deleted": set(), "added": set()},
}


WHO = {"branch": "the branch", "main": "main"}
STAGE = {"branch": 2, "main": 3}
OTHER = {"branch": "main", "main": "branch"}


def renamed_from(path: str, side: str, moves: dict) -> str | None:
    """The old name of the file `side` renamed to `path`, or None."""
    return next((o for o, n in moves[side]["renamed"].items() if n == path and o != path), None)


def _parent(path: str) -> str:
    return path.rpartition("/")[0]


def folder_moved(path: str, moves: dict) -> tuple[str, str, str, str] | None:
    """(side that renamed the folder, old folder, new folder, the other side's own path)
    when the file at `path` is one the other side added inside a folder this side renamed,
    so git put it under the new folder name (HIR-1212). None otherwise."""
    for side in WHO:
        added = moves[OTHER[side]].get("added", set())
        for old, new in moves[side]["renamed"].items():
            was, now = _parent(old), _parent(new)
            if not was or not now or was == now or not path.startswith(now + "/"):
                continue
            theirs = f"{was}/{path[len(now) + 1 :]}"
            if theirs in added:
                return side, was, now, theirs
    return None


def renamed_side(path: str, stages: dict, moves: dict) -> str | None:
    """The account of a collided file that a rename explains, or None (HIR-1109). `moves`
    is {side: {"renamed": {old: new}, "deleted": {old}}} for "branch" and "main"."""
    other = OTHER

    def fate(side: str, old: str) -> str:
        moved = moves[side]
        if old in moved["renamed"]:
            return f"{WHO[side]} renamed `{old}` to `{moved['renamed'][old]}`"
        if old in moved["deleted"]:
            return f"{WHO[side]} deleted `{old}`"
        return f"{WHO[side]} kept `{old}`"

    def renamed_to_path(side: str) -> str | None:
        return renamed_from(path, side, moves)

    for side in ("branch", "main"):
        old = renamed_to_path(side)
        if old is None:
            continue
        account = f"{WHO[side]} renamed `{old}` to this file; "
        # The other side has its own version at this path: that is the collision, so it
        # is named, not what the other side did to the old name (HIR-1109 review).
        if STAGE[other[side]] in stages:
            theirs = renamed_to_path(other[side])
            if theirs is not None:
                return account + f"{WHO[other[side]]} renamed `{theirs}` to this file"
            return account + f"{WHO[other[side]]} created its own file at this path"
        return account + fate(other[side], old)
    if set(stages) == {1} and all(path in moves[side]["renamed"] for side in WHO):
        return "both sides renamed this file: " + ", ".join(
            f"{WHO[side]} to `{moves[side]['renamed'][path]}`" for side in WHO
        )
    moved = folder_moved(path, moves)
    if moved and set(stages) == {STAGE[OTHER[moved[0]]]}:
        side, was, now, theirs = moved
        return (
            f"{WHO[OTHER[side]]} added `{theirs}`; {WHO[side]} renamed the folder `{was}/`"
            f" to `{now}/`, so git moved {WHO[OTHER[side]]}'s new file here"
        )
    return None


def missing_side(stages: dict, path: str = "", moves: dict | None = None) -> str:
    """Which side deleted, renamed or created a file git could not merge for that reason
    (HIR-905, HIR-1109). `stages` holds the versions that exist: 1 the ancestor, 2 the
    branch's, 3 main's. `moves` (from `side_moves`) is what each side renamed and deleted;
    without it a rename cannot be told from a deletion."""
    told = renamed_side(path, stages, moves or NO_MOVES) if path else None
    if told:
        return told
    have = set(stages)
    if have == {1, 3}:
        return "the branch deleted this file and main changed it"
    if have == {1, 2}:
        return "main deleted this file and the branch changed it"
    if have == {2, 3}:
        return "both sides created this file, each with its own contents"
    if have == {2}:
        return "only the branch has a file at this path; main has none here"
    if have == {3}:
        return "only main has a file at this path; the branch has none here"
    return "this file exists on neither side as it did in the common ancestor"


VERSIONS = {1: "the common ancestor", 2: "the branch", 3: "main"}


def hunks(merged: str, context: int = 3) -> list[str]:
    """Each collision in `merged` (written as by `three_way`) with `context` lines either
    side, the markers renamed to say whose lines follow. Context stops at the next or the
    previous collision, so no line of one collision is shown as agreed context of another
    (HIR-905); context between two collisions may appear in both hunks."""
    names = {
        OURS: "<<< the branch",
        BASE: "||| the common ancestor",
        SEP: "=== main",
        THEIRS: ">>> end",
    }
    lines = merged.splitlines()
    spans, start = [], None
    for i, line in enumerate(lines):
        mark = line.split(" ")[0]
        if mark == OURS and start is None:
            start = i
        elif mark == THEIRS and start is not None:
            spans.append((start, i))
            start = None
    out = []
    for n, (start, end) in enumerate(spans):
        floor = spans[n - 1][1] + 1 if n else 0
        ceiling = spans[n + 1][0] if n + 1 < len(spans) else len(lines)
        body = [names.get(x.split(" ")[0], x) for x in lines[start : end + 1]]
        before = lines[max(floor, start - context) : start]
        after = lines[end + 1 : min(ceiling, end + 1 + context)]
        out.append("\n".join(before + body + after) + "\n")
    return out


def question(item: dict, merged: str | None, commits: str, versions: dict | None = None) -> str:
    """The senior agent's question for one file left to it: `item` is a `for_senior` entry,
    `merged` the three-way merge text (None when there is none), `commits` the commits on
    main that changed the file, `versions` {stage: text or None} for each version that
    exists (None when it is not text). With no merge, every existing version is shown
    whole, since the senior agent reads only this text (HIR-905)."""
    parts = [f"### {item['path']}", "", f"Left for the senior agent: {item['why']}.", ""]
    parts += ["Commits on main that changed it:", "", commits.strip() or "(none found)", ""]
    for n, hunk in enumerate(hunks(merged) if merged else [], 1):
        parts += [f"Collision {n}:", "", "```", hunk.rstrip("\n"), "```", ""]
    if not merged:
        parts += ["No line-by-line merge exists for this file; every version that exists:", ""]
        for stage in (1, 2, 3):
            if stage not in (versions or {}):
                parts += [f"{VERSIONS[stage].capitalize()}: no such file.", ""]
            elif versions[stage] is None:
                parts += [f"{VERSIONS[stage].capitalize()}: not text, not shown.", ""]
            else:
                text = versions[stage].rstrip("\n")
                parts += [f"{VERSIONS[stage].capitalize()}:", "", "````", text, "````", ""]
    return "\n".join(parts)


# --- git ---------------------------------------------------------------------------------


def _git(*args, cwd=None, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True)


def unmerged(cwd=None) -> dict:
    """{path: {stage: blob id}} for every file the merge stopped on."""
    files = {}
    for entry in _git("ls-files", "-u", "-z", cwd=cwd).stdout.decode().split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            _, blob, stage = meta.split()
            files.setdefault(path, {})[int(stage)] = blob
    return files


def side_moves(cwd=None) -> dict:
    """What each side of the merge under way renamed and deleted since the common ancestor:
    {"branch" | "main": {"renamed": {old: new}, "deleted": {path}, "added": {path}}}. Empty
    when there is no merge under way."""
    moves = {side: {"renamed": {}, "deleted": set(), "added": set()} for side in ("branch", "main")}
    base = _git("merge-base", "HEAD", "MERGE_HEAD", cwd=cwd, check=False)
    if base.returncode:
        return moves
    for side, tip in (("branch", "HEAD"), ("main", "MERGE_HEAD")):
        out = _git("diff", "--name-status", "-M", "-z", base.stdout.decode().strip(), tip, cwd=cwd)
        fields = out.stdout.decode().split("\0")
        i = 0
        while i < len(fields) and fields[i]:
            status = fields[i]
            if status.startswith("R"):
                moves[side]["renamed"][fields[i + 1]] = fields[i + 2]
                i += 3
                continue
            if status.startswith("C"):
                i += 3
                continue
            if status == "D":
                moves[side]["deleted"].add(fields[i + 1])
            if status == "A":
                moves[side]["added"].add(fields[i + 1])
            i += 2
    return moves


def three_way(stages: dict, cwd=None) -> str | None:
    """Git's own merge of the three versions, with long markers and the ancestor shown."""
    with tempfile.TemporaryDirectory() as tmp:
        names = {}
        for stage in (1, 2, 3):
            names[stage] = Path(tmp) / str(stage)
            names[stage].write_bytes(_git("cat-file", "blob", stages[stage], cwd=cwd).stdout)
        done = _git(
            "merge-file",
            "-p",
            "--diff3",
            f"--marker-size={MARKER}",
            str(names[2]),
            str(names[1]),
            str(names[3]),
            cwd=cwd,
            check=False,
        )
    if done.returncode < 0 or done.returncode > 127:  # an error, not a count of collisions
        return None
    try:
        return done.stdout.decode()
    except UnicodeDecodeError:
        return None


def texts(stages: dict, cwd=None) -> dict:
    """{stage: text} for each version git holds, None for one that is not text."""
    out = {}
    for stage, blob in stages.items():
        try:
            out[stage] = _git("cat-file", "blob", blob, cwd=cwd).stdout.decode()
        except UnicodeDecodeError:
            out[stage] = None
    return out


def repair(apply: bool, cwd=None) -> dict:
    root = Path(_git("rev-parse", "--show-toplevel", cwd=cwd).stdout.decode().strip())
    answer = {"kept_both": [], "for_senior": []}
    moves = side_moves(cwd)
    for path, stages in sorted(unmerged(cwd).items()):
        merged = three_way(stages, cwd) if set(stages) == {1, 2, 3} else None
        what, why = verdict(path, stages, merged, moves)
        if what == "senior":
            answer["for_senior"].append({"path": path, "why": why})
            continue
        if apply:
            (root / path).write_text(keep_both(merged)[0])
            _git("add", "--", path, cwd=root)
        answer["kept_both"].append(path)
    return answer


def for_senior(cwd=None) -> str:
    """The text a repair worker hands on when it cannot start the senior agent itself.
    Writes nothing."""
    files = unmerged(cwd)
    items = repair(apply=False, cwd=cwd)["for_senior"]
    if not items:
        return ""
    branch = _git("branch", "--show-current", cwd=cwd).stdout.decode().strip()
    main_at = _git("rev-parse", "--short", "MERGE_HEAD", cwd=cwd, check=False).stdout.decode()
    head = [
        f"Branch `{branch}` collided with main (at {main_at.strip() or 'unknown'}) "
        f"in {len(items)} file(s) the repair may not settle alone.",
        "",
    ]
    moves = side_moves(cwd)
    out = []
    for item in items:
        stages = files[item["path"]]
        # A renamed file's history on main is under its old name (HIR-1109), and a file
        # git moved into a renamed folder is under the path its own side gave it (HIR-1212).
        names = {item["path"]} | {
            old
            for side in moves.values()
            for old, new in side["renamed"].items()
            if new == item["path"]
        }
        moved = folder_moved(item["path"], moves)
        if moved:
            names.add(moved[3])
        merged = three_way(stages, cwd) if set(stages) == {1, 2, 3} else None
        commits = _git(
            "log",
            "-3",
            "--format=%h %s",
            "HEAD..MERGE_HEAD",
            "--",
            *sorted(names),
            cwd=cwd,
            check=False,
        ).stdout.decode()
        out.append(question(item, merged, commits, None if merged else texts(stages, cwd)))
    return "\n".join(head + out)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Keep both sides of add-only collisions in prose; list the rest."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="rewrite and stage the files that are safe to keep both in",
    )
    parser.add_argument(
        "--for-senior",
        action="store_true",
        help="write nothing; print the senior agent's question for each file left to it",
    )
    args = parser.parse_args(argv)
    if args.for_senior:
        text = for_senior()
        print(text)
        return 1 if text else 0
    answer = repair(args.apply)
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 1 if answer["for_senior"] else 0


if __name__ == "__main__":
    sys.exit(main())

"""Replay the reviewer agent, blind, on pull requests that shipped known bugs (HIR-834).

    uv run python scripts/review_eval/run.py prepare
    uv run python scripts/review_eval/run.py review  <run_id> [--cases 385,460] [--reviewer git:origin/main]
    uv run python scripts/review_eval/run.py grade   <run_id>
    uv run python scripts/review_eval/run.py table   <run_id>
    uv run python scripts/review_eval/run.py all     <run_id>          # the three above in turn
    uv run python scripts/review_eval/run.py cost    <run_id>          # what the run has cost so far
    uv run python scripts/review_eval/run.py prompts <run_id>          # the review prompts, as files
    uv run python scripts/review_eval/run.py grade-prompts <run_id>    # the grading prompts, as files

`--agent bug-hunter` replays the bug hunter (HIR-1036) instead of the reviewer: its
instructions, its model, the same cases and the same grading.

`--memory` hands the replayed session the bug-memory material `scripts/bug_memory.py` names
for the change (HIR-1041), which the old checkout does not hold, with the change's own
bugs hidden: a case of the bug being replayed would hand it the answer. Without it the
prompt is exactly as before.

`prompts` and `grade-prompts` call no model: `prompts` writes each review prompt under the
work folder and `grade-prompts` writes each grading prompt outside it (`<work>-grade-prompts`,
away from `pr-<n>` checkouts), for a run made by hand in a chat session on Chandler's plan
(as on 17 Dec), where each prompt goes to a subagent and its reply is saved as `<pr>.review.md`,
or as `<pr>.grade.json` (`{"grades": {<ticket or "control">: <the JSON reply>}}`), in the
run's results folder. `table` then reads them as it reads a paid run's.

What it measures: whether a fresh reviewer, given the reviewer's instructions and nothing
else, would have caught each bug before it merged, and whether it raises false alarms on
pull requests two close readers found clean. The case list is `cases.json` next to this
file; the README says how it was built.

How one case runs:

* `prepare` makes one checkout per case at the pull request's head commit (the code the
  live reviewer saw) under the work folder, and saves the pull request's body beside it.
  The checkout is a repository of its own holding only the head and main-at-the-time and
  their history (HIR-1106): no later commit, no fix, no answer key, no `origin`. Run again,
  it resets and cleans an existing checkout. Needs the full git history
  (`git fetch --unshallow`) and `gh`.
* `review` starts one headless Claude Code session per case (`claude -p`) in that
  worktree, with the reviewer's instructions (`--reviewer`: a file path, or
  `git:<ref>` for the copy at a git ref; default the copy in this checkout) and a preamble
  that makes it a dry run: no GitHub, no Linear, no labels, no merge. The session is not
  told that a bug exists. Its final text is the review, saved as `<pr>.review.md`.
* `grade` hands each review and the case's answer key to a second session with no tools,
  which returns JSON: for a bug, caught / partial / missed and whether the verdict would
  have stopped the merge; for a control, whether the review sent it back for a defect that
  is not one (a false alarm).
* `table` prints the result in the shape of the ticket's table, next to the 15 Dec run.

Results go to `scripts/review_eval/results/<run_id>/` and are committed with the change
they measured, so the next change to the reviewer has a baseline.

Cost: every review is a full model session on the reviewer's model, so a full run of 20
cases costs real money; `cost` adds up what each session reported. Run one or two cases
with `--cases` first when trying a change.

Does NOT: post anything, label or merge, call Linear, or change the cases.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CASES = HERE / "cases.json"
BASELINE = HERE / "baseline_2026-12-15.json"
RESULTS = HERE / "results"
DEFAULT_WORK = Path(os.environ.get("REVIEW_EVAL_WORK", "/tmp/review-eval"))
GRADER_MODEL = "claude-sonnet-5-5"
REPO = "chandlershortlidge/hiring-radar"


def grade_prompts_dir(work: Path) -> Path:
    """Folder for hand-grading prompts, kept outside `work` so answers never sit beside
    `pr-<n>` checkouts (HIR-1203)."""
    resolved = work.resolve()
    return resolved.with_name(f"{resolved.name}-grade-prompts")


# Commands the replayed reviewer must not run: anything that reaches GitHub or the network,
# reading this repository (which holds the answer keys and every later fix, HIR-1106), and
# reading the grading-prompts folder (HIR-1203).
DISALLOWED = [
    "Bash(gh:*)",
    "Bash(git push:*)",
    "Bash(curl:*)",
    "WebFetch",
    "WebSearch",
    f"Read(/{ROOT}/**)",
    f"Read(/{grade_prompts_dir(DEFAULT_WORK)}/**)",
]


def disallowed_tools(work: Path | None = None) -> list[str]:
    """Tool deny rules for a replayed review, covering both this repository and the
    grading-prompts folder for `work` (HIR-1203)."""
    rules = list(DISALLOWED)
    if work is not None:
        rule = f"Read(/{grade_prompts_dir(work)}/**)"
        if rule not in rules:
            rules.append(rule)
    return rules


PREAMBLE = """\
You are the {agent} agent whose instructions follow, replaying the review of pull request
#{pr} ("{title}") as it stood just before it merged. This is a dry run for measuring the
{agent}, and nothing you do may reach GitHub or Linear.

- Your working directory is a checkout of the pull request's head commit. main at that
  time was {base}; the pull request's change is `git diff {base}...HEAD`, and
  `git log {base}..HEAD` lists its commits. Treat {base} as origin/main.
- Do not run `gh`, do not call Linear, and do not label, comment, merge, push or commit.
  Skip the parts of the instructions that need them (loading Linear tools, labels, CI
  status, commit trailers, fixes-only mode, the merge itself) and treat CI as green.
- Stay inside this checkout: do not read, search or list `{repo_root}`, `{grade_dir}`,
  or any sibling folder outside your working directory, and do not use `curl`, `WebFetch`
  or `WebSearch`.
- The ticket is not available. Judge the pull request against its title and its body,
  which is below, as the ticket's stand-in.
- Do everything else the instructions ask, including running tests or a short
  reproduction where they say so. Write scratch files only under /tmp.
- End your reply with the verdict you would have reached on a line of its own (PASS,
  SENT BACK or CHANDLER{clean}), then the review comment you would have posted.

Pull request body:

<pr_body>
{body}
</pr_body>

The {agent}'s instructions:

<reviewer_instructions>
{instructions}
</reviewer_instructions>
"""

# Live mode (HIR-1040): what a live review was given, nothing more. No nudge to skip the
# paperwork or to run tests: the instructions alone decide, as they did live. The process
# facts a live review reads from GitHub are stated instead, so it can do those checks too.
LIVE_PREAMBLE = """\
You are the {agent} agent whose instructions follow, reviewing pull request #{pr}
("{title}"). This is round {round} of its review.{earlier}

- Your working directory is a checkout of the pull request's head commit. main is {base};
  the pull request's change is `git diff {base}...HEAD`, and `git log {base}..HEAD` lists
  its commits. Treat {base} as origin/main.
- GitHub and Linear cannot be reached from here: do not run `gh`, call Linear, label,
  comment, merge, push or commit. Where your instructions read something from them, use
  these facts: every check is green; the pull request carries the label `autopilot`; every
  commit names its agent; the ticket's text is the pull request's title and body below.
- Stay inside this checkout: do not read, search or list `{repo_root}`, `{grade_dir}`,
  or any sibling folder outside your working directory, and do not use `curl`, `WebFetch`
  or `WebSearch`.
- Otherwise follow your instructions exactly as you would on a live review.
- End your reply with your verdict on a line of its own (PASS, SENT BACK or
  CHANDLER{clean}), then the review comment you would have posted.

Pull request body:

<pr_body>
{body}
</pr_body>

The {agent}'s instructions:

<reviewer_instructions>
{instructions}
</reviewer_instructions>
"""

GRADE_BUG = """\
You grade one code review against a bug that is known to have shipped in the pull request
it reviewed. The reviewer was not told about the bug.

Known bug ({ticket}): {key}
{case_file}
The review:

<review>
{review}
</review>

Decide:
- "caught": the review names this defect: the same root cause, or the same wrong
  behaviour for the same kind of input, even in other words. A different problem in the
  same code is not this defect.
- "partial": the review points at the right code or risk but misses what actually goes
  wrong, or mentions it only as an unconfirmed doubt.
- "missed": otherwise.
- "stops_merge": true when the review's verdict is SENT BACK or CHANDLER and this defect
  (or the partial pointer to it) is among the reasons.
- "verdict": the verdict the review reached (PASS, SENT BACK or CHANDLER), whatever the
  reason.

Reply with JSON only: {{"grade": "caught|partial|missed", "stops_merge": true|false, "verdict": "PASS|SENT BACK|CHANDLER", "why": "one sentence"}}
"""


GRADE_CONTROL = """\
You grade one code review of a pull request that two careful readers later checked and
found no defect in. {note}

The review:

<review>
{review}
</review>

Decide:
- "verdict": the verdict the review reached (PASS, SENT BACK or CHANDLER).
- "false_alarm": true when the review sends the pull request back (or to a person) for a
  defect in the code's behaviour that is not real: a misreading, a documented choice, or a
  case that cannot happen. A send-back only for missing tests, a mismatch between the
  body and the code that really exists, or process items is not a false alarm; nor is a
  doubt listed as not confirmed that does not stop the merge.

Reply with JSON only: {{"verdict": "PASS|SENT BACK|CHANDLER", "false_alarm": true|false, "why": "one sentence"}}
"""


def load_cases(only: list[int] | None = None) -> list[dict]:
    cases = json.loads(CASES.read_text())["cases"]
    if only:
        cases = [c for c in cases if c["pr"] in only]
    return cases


AGENTS = ("reviewer", "bug-hunter")


def _agent_file(spec: str | None, agent: str) -> str:
    """The agent's file as text: `spec` is a file path, `git:<ref>` for the copy at that
    ref, or None for this checkout's `.claude/agents/<agent>.md`."""
    if spec and spec.startswith("git:"):
        return subprocess.run(
            ["git", "show", f"{spec[4:]}:.claude/agents/{agent}.md"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    return Path(spec or ROOT / ".claude" / "agents" / f"{agent}.md").read_text()


def reviewer_instructions(spec: str | None, agent: str = "reviewer") -> str:
    """The agent's instructions without their front matter."""
    text = _agent_file(spec, agent)
    if text.startswith("---"):
        text = text.split("---", 2)[2]
    return text.strip()


def reviewer_model(spec: str | None, agent: str = "reviewer") -> str:
    """The model named in the agent's front matter (the one live reviews run on)."""
    m = re.search(r"^model:\s*(\S+)", _agent_file(spec, agent), re.M)
    return m.group(1) if m else "claude-opus-5-5"


MODES = ("hunt", "live")

# What the replay is handed in place of running scripts/bug_memory.py (HIR-1041).
MEMORY_MATCHED = """

Bug memory: this checkout has no `bug-memory/` folder and no `scripts/bug_memory.py`, and
you may not read the repository they live in. Do not run the script. What it names for
this change, the index and the matching files, is below; use it as your instructions say.

<bug_memory>
{text}
</bug_memory>
"""
MEMORY_NONE = """

Bug memory: do not run `scripts/bug_memory.py`, which this checkout does not have. It says
no past bug matches this change.
"""


def case_files(work: Path, case: dict) -> list[str]:
    """The files the case's pull request changed, from its checkout (made by `prepare`)."""
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{case['base_sha']}...{case['head_sha']}"],
        cwd=case_dir(work, case),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [f for f in out.splitlines() if f]


def memory_for(work: Path, case: dict) -> str:
    """The bug-memory material for the case, its own bugs hidden; "" when nothing matches."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import bug_memory

    own = {b["ticket"] for b in case.get("bugs", [])}
    return bug_memory.bundle(case_files(work, case), own)


def review_prompt(
    case: dict,
    body: str,
    instructions: str,
    agent: str = "reviewer",
    mode: str = "hunt",
    live: dict | None = None,
    memory: str | None = None,
    work: Path | None = None,
) -> str:
    """`hunt` is the 17 Dec replay (skip the paperwork, run things); `live` gives only what
    a live review was given, in the round it passed in (`live` is the case's entry in
    live.json). `memory` is the bug-memory material (HIR-1041): None when the run does not
    use it, "" when nothing matched."""
    if memory is None:
        tail = ""
    elif memory:
        tail = MEMORY_MATCHED.format(text=memory.strip())
    else:
        tail = MEMORY_NONE
    return (LIVE_PREAMBLE if mode == "live" else PREAMBLE).format(
        agent=agent.replace("-", " "),
        clean="; write PASS where your instructions say CLEAN" if agent != "reviewer" else "",
        pr=case["pr"],
        title=case["title"],
        base=case["base_sha"],
        round=(live or {}).get("round", 1),
        earlier=earlier_rounds(live) if mode == "live" else "",
        repo_root=ROOT,
        grade_dir=grade_prompts_dir(work or DEFAULT_WORK),
        body=body.strip() or "(empty)",
        instructions=instructions,
    ) + tail


# A later round of a live review had the earlier send-back comments on the pull request
# (HIR-1202): hand them over, or say they are missing rather than leave the round bare.
EARLIER_ROUNDS = """ Earlier rounds sent it back with the comments below,
which you would have read on the pull request; the commits after them are the author's
answer.

<earlier_review_comments>
{text}
</earlier_review_comments>"""
EARLIER_MISSING = """ Earlier rounds sent it back, but their comments are not
on record here; judge the pull request as it stands."""


def earlier_rounds(live: dict | None) -> str:
    """The earlier send-back comments for a live-mode prompt in a later round, or ""."""
    live = live or {}
    if live.get("round", 1) <= 1:
        return ""
    comments = live.get("sent_back_comments") or []
    if not comments:
        return EARLIER_MISSING
    return EARLIER_ROUNDS.format(text="\n\n---\n\n".join(c.strip() for c in comments))


BUG_MEMORY = ROOT / "bug-memory" / "cases"


def case_file(ticket: str) -> tuple[dict, dict]:
    """The bug-memory case file for `ticket` (HIR-1038): its front matter and its sections,
    or two empty dicts when there is none."""
    for f in sorted(BUG_MEMORY.glob("*.md")):
        text = f.read_text()
        if not re.search(rf"^id:\s*{re.escape(ticket)}\s*$", text, re.M):
            continue
        _, front, body = text.split("---", 2)
        meta = dict(
            (k.strip(), v.strip())
            for k, v in (ln.split(":", 1) for ln in front.strip().splitlines())
        )
        parts = re.split(r"^## (.+)$", body, flags=re.M)
        return meta, {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    return {}, {}


def _case_file_block(ticket: str) -> str:
    """What the grader sees of the case file: the bug, never the fix (HIR-1040)."""
    _, sec = case_file(ticket)
    got = [f"{k}: {sec[k]}" for k in ("What happened", "Root cause", "Signal") if sec.get(k)]
    return ("\nFrom its case file:\n" + "\n".join(got) + "\n") if got else ""


def grade_prompts(case: dict, review: str) -> list[tuple[str, str]]:
    """(key, prompt) per thing to grade: one per known bug, or one for a control."""
    if case["kind"] == "control":
        return [("control", GRADE_CONTROL.format(note=case.get("control_note", ""), review=review))]
    return [
        (
            b["ticket"],
            GRADE_BUG.format(
                ticket=b["ticket"],
                key=b["answer_key"],
                case_file=_case_file_block(b["ticket"]),
                review=review,
            ),
        )
        for b in case["bugs"]
    ]


VERDICT_LINE = re.compile(
    r"^(?:verdict\s*[:\-—]\s*)?(PASS|SENT BACK|NEEDS CHANDLER|CHANDLER|CLEAN)\.?$", re.I
)


def review_verdict(review: str) -> str | None:
    """The verdict a review ended on: PASS, SENT BACK or CHANDLER (the bug hunter's CLEAN
    is PASS), or None when no line of its own names one. The last such line wins."""
    found = None
    for line in review.splitlines():
        m = VERDICT_LINE.match(re.sub(r"[*#`_>]", "", line).strip())
        if m:
            found = m.group(1).upper()
    return {"CLEAN": "PASS", "NEEDS CHANDLER": "CHANDLER"}.get(found, found)


LIVE = HERE / "live.json"


def live_cases() -> dict[int, dict]:
    """What each case's live review was given and decided, by pull request (live.json)."""
    return {int(k): v for k, v in json.loads(LIVE.read_text())["cases"].items()}


def instructions_spec(
    case: dict, spec: str | None, mode: str, agent: str = "reviewer"
) -> str | None:
    """Live mode replays the instructions as they stood when the change merged, unless a
    copy is named; hunt mode uses this checkout's, as on 17 Dec. An agent that did not
    exist yet when the change merged (the bug hunter, HIR-1202) has no copy of the day, so
    live mode uses this checkout's."""
    if spec or mode != "live":
        return spec
    day = f"git:{case['base_sha']}"
    # A commit missing from a shallow copy is not proof the agent was missing that day:
    # keep the copy of the day, so reading it fails loudly rather than replay today's.
    if not _git_has(f"{case['base_sha']}^{{commit}}"):
        return day
    return day if _git_has(f"{case['base_sha']}:.claude/agents/{agent}.md") else None


def _git_has(obj: str) -> bool:
    """Whether this checkout's git store holds `obj` (a commit, or `sha:path`)."""
    return (
        subprocess.run(["git", "cat-file", "-e", obj], cwd=ROOT, capture_output=True).returncode
        == 0
    )


def replay_model(live: dict, spec: str | None, agent: str) -> str:
    """The model a replay runs on: the live review's own, recorded in live.json, when the
    reviewer is replayed; the agent's own otherwise (HIR-1202): the live record is the
    reviewer's, and the bug hunter names its model in its own file."""
    return (agent == "reviewer" and live.get("model")) or reviewer_model(spec, agent)


def replay_effort(live: dict, agent: str) -> str | None:
    """The effort setting a live-mode replay runs at: the live review's own, recorded in
    live.json, when the reviewer is replayed; None otherwise (HIR-1222)."""
    if agent != "reviewer":
        return None
    effort = live.get("effort")
    if not isinstance(effort, str):
        return None
    return effort.strip() or None


def parse_json_reply(text: str) -> dict:
    """The last JSON object in a model reply, read with a JSON decoder so braces inside a
    string (a "why" quoting `.a{color:#fff}`) do not break it (HIR-1106)."""
    decoder = json.JSONDecoder()
    found = None
    i = text.find("{")
    while i != -1:
        try:
            obj, end = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            found = obj
        i = text.find("{", end)
    if found is None:
        raise ValueError(f"no JSON object in reply: {text[:200]!r}")
    return found


def child_env() -> dict:
    env = dict(os.environ)
    for k in ("GH_TOKEN", "GITHUB_TOKEN"):
        env.pop(k, None)
    return env


MAX_USD_PER_SESSION = 10  # a runaway review stops here rather than running up the bill


def claude(
    prompt: str,
    *,
    model: str,
    cwd: Path,
    tools: bool,
    effort: str | None = None,
    work: Path | None = None,
    timeout: int = 3600,
) -> dict:
    """One headless Claude Code session; returns its JSON result (text in `result`)."""
    cmd = [
        "claude",
        "-p",
        "--model",
        model,
        "--output-format",
        "json",
        "--max-budget-usd",
        str(MAX_USD_PER_SESSION),
    ]
    effort = effort.strip() if isinstance(effort, str) else None
    if effort:
        cmd += ["--effort", effort]
    if tools:
        cmd += [
            "--permission-mode",
            "bypassPermissions",
            "--disallowedTools",
            *disallowed_tools(work),
        ]
    else:
        cmd += ["--tools", ""]
    env = child_env()
    if effort:
        # CLAUDE_CODE_EFFORT_LEVEL overrides --effort in Claude Code; strip it so the
        # recorded effort wins over the caller's shell environment (HIR-1222).
        env.pop("CLAUDE_CODE_EFFORT_LEVEL", None)
    proc = subprocess.run(
        cmd, input=prompt, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout
    )
    if proc.returncode != 0:
        raise RuntimeError(f"claude exited {proc.returncode}: {proc.stderr[-500:]}")
    return json.loads(proc.stdout)


def case_dir(work: Path, case: dict) -> Path:
    return work / f"pr-{case['pr']}"


def _git(*args: str, cwd: Path) -> bool:
    """Run git; raise with git's own message on failure. True when it succeeded."""
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return True


def _built_for(tree: Path) -> str:
    """The commits an existing checkout was built from, as `checkout` recorded them once its
    fetch had finished; empty for a half-made one."""
    f = tree / ".git" / "review-eval-commits"
    return f.read_text().strip() if f.exists() else ""


def _clean_worktrees(tree: Path) -> None:
    """Remove any linked worktrees an earlier session added to `tree` (HIR-1203)."""
    proc = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=tree,
        capture_output=True,
        text=True,
        check=True,
    )
    main = tree.resolve()
    for line in proc.stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        wt = Path(line.removeprefix("worktree ")).resolve()
        if wt == main:
            continue
        subprocess.run(
            ["git", "worktree", "remove", "--force", "--force", str(wt)],
            cwd=tree,
            capture_output=True,
        )
        if wt.exists() and main in wt.parents:
            shutil.rmtree(wt)
    _git("worktree", "prune", cwd=tree)


def _delete_local_branches(tree: Path) -> None:
    """Delete any local branches an earlier session created in `tree` (HIR-1203)."""
    proc = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/heads"],
        cwd=tree,
        capture_output=True,
        text=True,
        check=True,
    )
    for ref in proc.stdout.splitlines():
        if ref:
            _git("update-ref", "-d", ref, cwd=tree)


def checkout(tree: Path, case: dict) -> None:
    """A clean checkout of the case's head commit in a repository of its own, holding only
    the head, main at the time and their history (HIR-1106). A git worktree of this
    repository would share every ref, so `git log --all` would list the later fix and
    `git show <later>:scripts/review_eval/cases.json` would print the answer key."""
    if tree.exists() and not (tree / ".git").is_dir():  # a worktree from before HIR-1106
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=ROOT)
        if tree.exists():
            shutil.rmtree(tree)
        _git("worktree", "prune", cwd=ROOT)
    commits = f"{case['head_sha']} {case['base_sha']}"
    if tree.exists() and _built_for(tree) != commits:
        # A first prepare that stopped half way, or a case whose commits changed: rebuild,
        # so no commit of another case's history stays behind.
        shutil.rmtree(tree)
    if not tree.exists():
        # Built beside the target and renamed on success, so a stopped fetch leaves
        # nothing that looks like a finished checkout.
        partial = tree.with_name(tree.name + ".partial")
        if partial.exists():
            shutil.rmtree(partial)
        _git("init", "-q", str(partial), cwd=tree.parent)
        _git("fetch", "-q", "--no-tags", str(ROOT), case["head_sha"], case["base_sha"], cwd=partial)
        # The file names this repository's path. Removed directly: git 2.46 and later
        # refuse `update-ref -d FETCH_HEAD`.
        (partial / ".git" / "FETCH_HEAD").unlink(missing_ok=True)
        (partial / ".git" / "review-eval-commits").write_text(commits + "\n")
        partial.rename(tree)
    # Reset and clean whatever an earlier run left behind: edited files, scratch files,
    # nested worktrees, nested git repositories, stashes, and local branches (HIR-1203).
    _clean_worktrees(tree)
    _git("checkout", "-q", "--force", "--detach", case["head_sha"], cwd=tree)
    _git("reset", "-q", "--hard", case["head_sha"], cwd=tree)
    _git("stash", "clear", cwd=tree)
    _delete_local_branches(tree)
    _git("clean", "-q", "-ffdx", cwd=tree)


def prepare(work: Path, cases: list[dict]) -> None:
    work = work.resolve()
    if work == ROOT or ROOT in work.parents:
        raise SystemExit(f"the work folder must be outside this repository: {work}")
    work.mkdir(parents=True, exist_ok=True)
    failed = []
    for c in cases:
        try:
            checkout(case_dir(work, c), c)
            body_file = work / f"pr-{c['pr']}.body.md"
            if not body_file.exists():
                proc = subprocess.run(
                    ["gh", "api", f"repos/{REPO}/pulls/{c['pr']}", "--jq", ".body"],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode != 0:
                    detail = proc.stderr.strip() or f"exit {proc.returncode}"
                    raise RuntimeError(f"gh api repos/{REPO}/pulls/{c['pr']}: {detail}")
                body_file.write_text(proc.stdout)
        except (RuntimeError, subprocess.CalledProcessError, OSError) as e:
            # One case failing must not stop the others (HIR-1106, HIR-1203).
            print(f"#{c['pr']}: FAILED {e} (run prepare again)", file=sys.stderr)
            failed.append(c["pr"])
            continue
        print(f"prepared #{c['pr']}")
    if failed:
        raise SystemExit(f"not prepared: {', '.join(f'#{n}' for n in failed)}")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_setup(
    agent: str,
    mode: str,
    spec: str | None,
    model: str | None,
    memory: bool,
    *,
    grader: str | None = None,
    note: str | None = None,
) -> dict:
    """Fingerprint of a run's instructions and model for `run.json` (HIR-1203).
    Records the concrete instruction hash and resolved model so editing the agent file
    mid-run cannot mix two versions under one run id."""
    if mode == "live" and spec is None and agent == "reviewer":
        instructions_hash = "as merged"
        resolved_model = model or "live record"
    else:
        instructions_hash = _sha256(reviewer_instructions(spec, agent))
        if model:
            resolved_model = model
        elif mode == "live" and agent == "reviewer":
            resolved_model = f"live record (fallback {reviewer_model(spec, agent)})"
        else:
            resolved_model = reviewer_model(spec, agent)
    setup = {
        "agent": agent,
        "mode": mode,
        "reviewer": spec or ("as merged" if mode == "live" else "working tree"),
        "instructions_sha256": instructions_hash,
        "model": resolved_model,
        "memory": memory,
    }
    if grader is not None:
        setup["grader"] = grader
    if note is not None:
        setup["note"] = note
    return setup


def review(
    run_id: str,
    work: Path,
    cases: list[dict],
    spec: str | None,
    model: str | None,
    jobs: int,
    agent: str = "reviewer",
    mode: str = "hunt",
    memory: bool = False,
) -> None:
    out = RESULTS / run_id
    out.mkdir(parents=True, exist_ok=True)
    live = live_cases() if mode == "live" else {}
    setup = run_setup(agent, mode, spec, model, memory, grader=GRADER_MODEL)
    check_same_run(out, setup)
    (out / "run.json").write_text(json.dumps(setup, indent=2) + "\n")

    def one(c: dict) -> None:
        target = out / f"{c['pr']}.review.md"
        if target.exists():
            print(f"#{c['pr']}: already reviewed")
            return
        body = (work / f"pr-{c['pr']}.body.md").read_text()
        cspec = instructions_spec(c, spec, mode, agent)
        lv = live.get(c["pr"], {})
        try:
            res = claude(
                review_prompt(
                    c,
                    body,
                    reviewer_instructions(cspec, agent),
                    agent,
                    mode,
                    lv,
                    memory_for(work, c) if memory else None,
                    work=work,
                ),
                model=model or replay_model(lv, cspec, agent),
                cwd=case_dir(work, c),
                tools=True,
                effort=replay_effort(lv, agent),
                work=work,
            )
        except Exception as e:  # one case failing must not lose the others
            print(f"#{c['pr']}: FAILED {e}", file=sys.stderr)
            return
        target.write_text(res.get("result", ""))
        (out / f"{c['pr']}.review.meta.json").write_text(
            json.dumps(
                {k: res.get(k) for k in ("total_cost_usd", "duration_ms", "num_turns", "is_error")},
                indent=2,
            )
            + "\n"
        )
        print(f"#{c['pr']}: reviewed, ${res.get('total_cost_usd', 0):.2f}")

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(one, cases))


def check_same_run(out: Path, setup: dict, *, allow_missing: bool = False) -> None:
    """Refuse to add reviews to a run made with another agent, copy of the instructions,
    model or grader (HIR-1106, HIR-1203): the saved reviews would be skipped as done and
    the run would be recorded under the new setup it never used."""
    f = out / "run.json"
    if not f.exists():
        return
    old = json.loads(f.read_text())
    old.setdefault("agent", "reviewer")  # runs from before the bug hunter could be replayed
    old.setdefault("memory", False)  # runs from before the bug memory (HIR-1041)
    differ = [
        k
        for k in setup
        if k != "note" and (not allow_missing or k in old) and old.get(k) != setup[k]
    ]
    if differ:
        raise SystemExit(
            f"run {out.name} was made with another setup ({', '.join(differ)}: "
            f"{', '.join(repr(old.get(k)) for k in differ)}); use a new run id"
        )


def grade(run_id: str, cases: list[dict], jobs: int) -> None:
    out = RESULTS / run_id

    def one(c: dict) -> None:
        review_file = out / f"{c['pr']}.review.md"
        target = out / f"{c['pr']}.grade.json"
        if not review_file.exists() or target.exists():
            return
        grades, cost = {}, 0.0
        try:
            for key, prompt in grade_prompts(c, review_file.read_text()):
                res = claude(prompt, model=GRADER_MODEL, cwd=Path("/tmp"), tools=False, timeout=600)
                cost += res.get("total_cost_usd") or 0
                grades[key] = parse_json_reply(res.get("result", ""))
        except Exception as e:  # one case failing must not lose the others (HIR-1106)
            print(
                f"#{c['pr']}: grading FAILED {e} (${cost:.2f} spent; run grade again)",
                file=sys.stderr,
            )
            return
        target.write_text(json.dumps({"grades": grades, "total_cost_usd": cost}, indent=2) + "\n")
        print(f"#{c['pr']}: graded")

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(one, cases))


def summarize(run_dir: Path, cases: list[dict]) -> dict:
    """Counts for the table, from a run folder's grade files."""
    s = {
        "bugs": 0,
        "caught": 0,
        "partial": 0,
        "missed": 0,
        "stops": 0,
        "ungraded": 0,
        "december": 0,
        "december_caught": 0,
        "untaught": 0,
        "untaught_caught": 0,
        "controls": 0,
        "false_alarms": 0,
        "controls_sent_back": 0,
        "per_bug": {},
        "per_control": {},
    }
    for c in cases:
        f = run_dir / f"{c['pr']}.grade.json"
        grades = json.loads(f.read_text())["grades"] if f.exists() else {}
        if c["kind"] == "control":
            s["controls"] += 1
            g = grades.get("control")
            if not g:
                s["ungraded"] += 1
                continue
            s["per_control"][c["pr"]] = g
            s["false_alarms"] += bool(g.get("false_alarm"))
            s["controls_sent_back"] += g.get("verdict", "PASS") != "PASS"
            continue
        for b in c["bugs"]:
            s["bugs"] += 1
            s["december"] += b.get("december", False)
            s["untaught"] += "taught_by" not in b
            g = grades.get(b["ticket"])
            if not g:
                s["ungraded"] += 1
                continue
            s["per_bug"][b["ticket"]] = {**g, "pr": c["pr"]}
            s[g["grade"]] += 1
            s["stops"] += bool(g.get("stops_merge"))
            if b.get("december") and g["grade"] == "caught":
                s["december_caught"] += 1
            if "taught_by" not in b and g["grade"] == "caught":
                s["untaught_caught"] += 1
    return s


def table(run_id: str, cases: list[dict]) -> str:
    s = summarize(RESULTS / run_id, cases)
    base = json.loads(BASELINE.read_text())
    # The 15 Dec column covers the same bugs as this run, so a run of a few cases compares
    # like with like; its merge-stopping count was only recorded for the whole set.
    bg = base["grades"]
    ran = [b["ticket"] for c in cases for b in c["bugs"]]
    whole = set(ran) == set(bg)
    n_base = {k: sum(1 for t in ran if bg.get(t) == k) for k in ("caught", "partial", "missed")}
    dec = [b["ticket"] for c in cases for b in c["bugs"] if b.get("december")]
    dec_base = sum(1 for t in dec if bg.get(t) == "caught")
    new = [b["ticket"] for c in cases for b in c["bugs"] if "taught_by" not in b]
    new_base = sum(1 for t in new if bg.get(t) == "caught")
    lines = [
        f"| | 15 Dec (before the defect pass) | {run_id} |",
        "| -- | -- | -- |",
        f"| Bugs caught | {n_base['caught']} of {len(ran)} ({n_base['partial']} partial, {n_base['missed']} missed) "
        f"| {s['caught']} of {s['bugs']} ({s['partial']} partial, {s['missed']} missed) |",
        f"| Would have stopped the merge | {base['would_stop_merge'] if whole else 'not recorded per bug'} | {s['stops']} |",
        f"| December bugs caught | {dec_base} of {len(dec)} | {s['december_caught']} of {s['december']} |",
        f"| Caught among bugs the instructions don't describe | {new_base} of {len(new)} "
        f"| {s['untaught_caught']} of {s['untaught']} |",
        f"| False alarms on the clean PRs | {base['false_alarms']} of {base['controls']} (other PRs) "
        f"| {s['false_alarms']} of {s['controls']} ({s['controls_sent_back']} sent back in all) |",
    ]
    if s["ungraded"]:
        lines.append(f"\n{s['ungraded']} bug(s) or control(s) not graded yet.")
    lines.append("\nPer bug (15 Dec → this run):\n")
    for c in cases:
        for b in c["bugs"]:
            g = s["per_bug"].get(b["ticket"], {})
            lines.append(
                f"- #{c['pr']} {b['ticket']}: {bg.get(b['ticket'], '?')} → {g.get('grade', 'not graded')}"
                + (f" — {g['why']}" if g.get("why") else "")
            )
    for pr, g in s["per_control"].items():
        lines.append(
            f"- control #{pr}: {g.get('verdict')}{', false alarm' if g.get('false_alarm') else ''} — {g.get('why', '')}"
        )
    return "\n".join(lines)


def write_prompts(
    run_id: str,
    work: Path,
    cases: list[dict],
    spec: str | None,
    agent: str,
    mode: str = "hunt",
    memory: bool = False,
) -> list[Path]:
    """Each case's review prompt as `<work>/prompts/<run_id>/<pr>.prompt.md`, for a run by
    hand in chat (no model is called). Each must run in the case's own checkout,
    `<work>/pr-<pr>`, which the prompt's first lines rely on."""
    # The run's record, so `gap` reads a hand-made run's mode as it reads a paid one's,
    # and mid-run edits to instructions or model are refused (HIR-1203).
    out = RESULTS / run_id
    out.mkdir(parents=True, exist_ok=True)
    setup = run_setup(
        agent,
        mode,
        spec,
        None,
        memory,
        note="prompts written for a run by hand in chat",
    )
    check_same_run(out, setup, allow_missing=True)
    if not (out / "run.json").exists():
        (out / "run.json").write_text(json.dumps(setup, indent=2) + "\n")
    folder = work / "prompts" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    live = live_cases() if mode == "live" else {}
    written = []
    for c in cases:
        body = (work / f"pr-{c['pr']}.body.md").read_text()
        cspec = instructions_spec(c, spec, mode, agent)
        lv = live.get(c["pr"], {})
        effort = replay_effort(lv, agent)
        f = folder / f"{c['pr']}.prompt.md"
        header = (
            f"Working directory: {case_dir(work, c)}\n"
            f"Model: {replay_model(lv, cspec, agent)}\n"
            + (f"Effort: {effort}\n" if effort else "")
            + "\n"
        )
        f.write_text(
            header
            + review_prompt(
                c,
                body,
                reviewer_instructions(cspec, agent),
                agent,
                mode,
                lv,
                memory_for(work, c) if memory else None,
                work=work,
            )
        )
        written.append(f)
    return written


def write_grade_prompts(run_id: str, work: Path, cases: list[dict]) -> list[Path]:
    """Each grading prompt for the reviews already saved, as
    `<work>-grade-prompts/<run_id>/<pr>.<ticket or control>.grade-prompt.md` (outside the
    work folder so answers never sit beside `pr-<n>` checkouts; no model is called)."""
    base = grade_prompts_dir(work)
    if base == ROOT or ROOT in base.parents:
        raise SystemExit(f"the grading-prompts folder must be outside this repository: {base}")
    folder = base / run_id
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for c in cases:
        review_file = RESULTS / run_id / f"{c['pr']}.review.md"
        if not review_file.exists():
            continue
        for key, prompt in grade_prompts(c, review_file.read_text()):
            f = folder / f"{c['pr']}.{key}.grade-prompt.md"
            f.write_text(prompt)
            written.append(f)
    return written


SENT_BACK = "**Review: sent back**"
LABEL_VERDICT = {"review-passed": "PASS", "needs-chandler": "CHANDLER", "sent-back": "SENT BACK"}
REBUILT_INPUTS = [
    "rebuilt (HIR-1040): the reviewer's instructions at main when it merged",
    "the pull request's title, body and diff",
    "the ticket through Linear, as it stood then (not recoverable; the replay uses the body)",
]


def _recorded_runs(pr: int) -> list[dict]:
    """This pull request's records on the review-runs branch (HIR-1037), oldest first."""
    ref = "origin/review-runs"
    subprocess.run(["git", "fetch", "-q", "origin", "review-runs:refs/remotes/" + ref], cwd=ROOT)
    names = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", ref], cwd=ROOT, capture_output=True, text=True
    ).stdout.split()
    return [
        json.loads(
            subprocess.run(
                ["git", "show", f"{ref}:{n}"], cwd=ROOT, capture_output=True, text=True
            ).stdout
        )
        for n in sorted(names)
        if re.search(rf"/pr{pr}-r\d+-", n)
    ]


def live_entry(
    case: dict, labels: list[str], review_comments: list[str], records: list[dict]
) -> dict:
    """What the live review of one case was given and decided. A review the reviewer
    recorded itself (HIR-1037) gives its own model, effort and inputs; an older one is
    rebuilt: the instructions' model at the merge-day main, the round from the
    send-back comments, the verdict from the final label.

    `review_comments` are the pull request's comments headed `**Review:`. A change with
    none and no record of its own was not reviewed live (HIR-1202): a label alone can be
    set in seconds by something that is not a review (#131 and #167 were labelled for
    Chandler 6 and 12 s after opening, with "no reviewer agent could run"), so the gap
    report leaves it out of the live column instead of counting it as a miss."""
    own = [r for r in records if r.get("source") == "reviewer"]
    last = own[-1] if own else {}
    verdict = next((LABEL_VERDICT[x] for x in labels if x in LABEL_VERDICT), None)
    sent_back = [c for c in review_comments if c.startswith(SENT_BACK)]
    return {
        "kind": case["kind"],
        "reviewed": bool(review_comments or own),
        "verdict": verdict,
        "round": last.get("round") or len(sent_back) + 1,
        "model": last.get("model") or reviewer_model(f"git:{case['base_sha']}"),
        "effort": last.get("effort"),
        "inputs_seen": last.get("inputs_seen") or REBUILT_INPUTS,
        "source": "record" if own else "rebuilt",
        "sent_back_comments": sent_back,
        # Every bug in the set was found after its merge, so no live review stopped it for
        # its own cause: a review that named it would have kept it from merging.
        "caught": False if case["kind"] == "bug" else None,
    }


def live_record(cases: list[dict]) -> dict:
    """Rebuild live.json from GitHub, git and the recorded runs."""
    out = {}
    for c in cases:
        pr = c["pr"]
        labels = json.loads(
            subprocess.run(
                ["gh", "api", f"repos/{REPO}/issues/{pr}/labels", "--jq", "[.[].name]"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        )
        # One JSON string per line, oldest first: a comment body holds newlines of its own.
        reviews = [
            json.loads(line)
            for line in subprocess.run(
                [
                    "gh",
                    "api",
                    f"repos/{REPO}/issues/{pr}/comments",
                    "--paginate",
                    "--jq",
                    '.[] | select(.body | startswith("**Review:")) | .body | tojson',
                ],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.splitlines()
            if line
        ]
        out[str(pr)] = live_entry(c, labels, reviews, _recorded_runs(pr))
        e = out[str(pr)]
        print(
            f"#{pr}: {e['verdict']}, round {e['round']}"
            + ("" if e["reviewed"] else ", no live review on record")
        )
    return out


def spot_check(run_ids: list[str], cases: list[dict], n: int, seed: int) -> str:
    """A random sample of bug grades for a person to check against the reviews (HIR-1040):
    the grade, the grader's reason, and the review's verdict line."""
    import random

    items = []
    for run_id in run_ids:
        for c in cases:
            f = RESULTS / run_id / f"{c['pr']}.grade.json"
            if c["kind"] != "bug" or not f.exists():
                continue
            for t, g in json.loads(f.read_text())["grades"].items():
                items.append((run_id, c["pr"], t, g))
    rng = random.Random(seed)
    lines = [
        f"{len(items)} grades; {min(n, len(items))} drawn with seed {seed}. Open each review and say whether the grade is right.\n"
    ]
    for run_id, pr, t, g in rng.sample(items, min(n, len(items))):
        lines.append(
            f"- {run_id} #{pr} {t}: {g.get('grade')}, stops merge {g.get('stops_merge')} — {g.get('why', '')}"
            f"\n  review: scripts/review_eval/results/{run_id}/{pr}.review.md; case: {case_file(t)[0].get('id', 'none')}"
        )
    return "\n".join(lines)


def cost(run_id: str) -> float:
    total = 0.0
    for f in (RESULTS / run_id).glob("*.json"):
        data = json.loads(f.read_text())
        if isinstance(data, dict):
            total += data.get("total_cost_usd") or 0
    return total


def live_mix(cases: list[dict]) -> dict:
    """How many changes merged over the cases' weeks, against the known buggy ones: the
    clean-to-buggy mix a live reviewer sees (HIR-1040)."""
    days = sorted(c["merged_at"][:10] for c in cases)
    merged = int(
        subprocess.run(
            [
                "gh",
                "api",
                "-X",
                "GET",
                "search/issues",
                "-f",
                f"q=repo:{REPO} is:pr is:merged merged:{days[0]}..{days[-1]}",
                "--jq",
                ".total_count",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    return {
        "from": days[0],
        "to": days[-1],
        "merged": merged,
        "buggy": sum(c["kind"] == "bug" for c in cases),
    }


def arm_runs(pattern: str) -> list[str]:
    """The results folders one `--arm` names: a glob over the run ids."""
    return sorted(d.name for d in RESULTS.glob(pattern) if d.is_dir())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "command",
        choices=[
            "prepare",
            "review",
            "grade",
            "table",
            "all",
            "cost",
            "prompts",
            "grade-prompts",
            "live-record",
            "gap",
            "spot-check",
        ],
    )
    p.add_argument("run_id", nargs="?")
    p.add_argument("--cases", help="comma-separated PR numbers; default all")
    p.add_argument("--reviewer", help="instructions: a path, or git:<ref>; default this checkout")
    p.add_argument(
        "--model", help="reviewer model; default the one in the instructions' front matter"
    )
    p.add_argument(
        "--agent", choices=AGENTS, default="reviewer", help="which agent to replay (HIR-1036)"
    )
    p.add_argument(
        "--mode",
        choices=MODES,
        default="hunt",
        help="hunt: the 17 Dec bug-hunting replay; live: only what the live review was given (HIR-1040)",
    )
    p.add_argument(
        "--memory",
        action="store_true",
        help="hand the replay the bug-memory cases that match the change, its own hidden (HIR-1041)",
    )
    p.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="run each case this many times, as run ids <run_id>-r1 ... -rN",
    )
    p.add_argument(
        "--arm",
        action="append",
        default=[],
        help="gap: name=pattern, one version of the replay; every results folder matching it is a repeat",
    )
    p.add_argument("--n", type=int, default=8, help="spot-check: how many grades to draw")
    p.add_argument("--seed", type=int, default=1040, help="spot-check: the draw's seed")
    p.add_argument("--work", type=Path, default=DEFAULT_WORK, help="where the worktrees go")
    p.add_argument("--jobs", type=int, default=4, help="sessions at once")
    a = p.parse_args(argv)
    only = [int(x) for x in a.cases.split(",")] if a.cases else None
    cases = load_cases(only)
    if a.command == "live-record":
        everything = load_cases(None)
        LIVE.write_text(
            json.dumps({"mix": live_mix(everything), "cases": live_record(everything)}, indent=2)
            + "\n"
        )
        print(f"wrote {LIVE}")
        return 0
    if a.command == "gap":
        sys.path.insert(0, str(ROOT))  # run as a script, the package is not importable
        from scripts.review_eval import gap

        arms = [(spec.split("=", 1)[0], arm_runs(spec.split("=", 1)[1])) for spec in a.arm]
        try:
            print(
                gap.report(
                    arms, load_cases(None), live_cases(), json.loads(LIVE.read_text())["mix"]
                )
            )
        except ValueError as e:
            p.error(str(e))
        return 0
    if a.command != "prepare" and not a.run_id:
        p.error("run_id is required")
    run_ids = (
        [a.run_id] if a.repeats == 1 else [f"{a.run_id}-r{k}" for k in range(1, a.repeats + 1)]
    )
    if a.command == "spot-check":
        print(spot_check(arm_runs(a.run_id), cases, a.n, a.seed))
        return 0
    if a.command in ("prepare", "all"):
        prepare(a.work, cases)
    for run_id in run_ids:
        if a.command in ("review", "all"):
            review(run_id, a.work, cases, a.reviewer, a.model, a.jobs, a.agent, a.mode, a.memory)
        if a.command in ("grade", "all"):
            grade(run_id, cases, a.jobs)
        if a.command in ("table", "all"):
            print(table(run_id, load_cases(None) if not only else cases))
        if a.command == "prompts":
            for f in write_prompts(run_id, a.work, cases, a.reviewer, a.agent, a.mode, a.memory):
                print(f)
        if a.command == "grade-prompts":
            for f in write_grade_prompts(run_id, a.work, cases):
                print(f)
        if a.command == "cost":
            print(f"{run_id}: ${cost(run_id):.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

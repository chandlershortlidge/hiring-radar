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

`prompts` and `grade-prompts` call no model: they write each prompt to a file under the work
folder, for a run made by hand in a chat session on Chandler's plan (as on 17 Dec), where
each prompt goes to a subagent and its reply is saved as `<pr>.review.md`, or as
`<pr>.grade.json` (`{"grades": {<ticket or "control">: <the JSON reply>}}`), in the run's
results folder. `table` then reads them as it reads a paid run's.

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

# Commands the replayed reviewer must not run: anything that reaches GitHub or the network,
# and reading this repository, which holds the answer keys and every later fix (HIR-1106).
DISALLOWED = [
    "Bash(gh:*)",
    "Bash(git push:*)",
    "Bash(curl:*)",
    "WebFetch",
    "WebSearch",
    f"Read(/{ROOT}/**)",
]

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

GRADE_BUG = """\
You grade one code review against a bug that is known to have shipped in the pull request
it reviewed. The reviewer was not told about the bug.

Known bug ({ticket}): {key}

The review:

<review>
{review}
</review>

Decide:
- "caught": the review names this defect (same cause or the same wrong behaviour for the
  same kind of input), even in other words.
- "partial": the review points at the right code or risk but misses what actually goes
  wrong, or mentions it only as an unconfirmed doubt.
- "missed": otherwise.
- "stops_merge": true when the review's verdict is SENT BACK or CHANDLER and this defect
  (or the partial pointer to it) is among the reasons.

Reply with JSON only: {{"grade": "caught|partial|missed", "stops_merge": true|false, "why": "one sentence"}}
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


def review_prompt(case: dict, body: str, instructions: str, agent: str = "reviewer") -> str:
    return PREAMBLE.format(
        agent=agent.replace("-", " "),
        clean="; write PASS where your instructions say CLEAN" if agent != "reviewer" else "",
        pr=case["pr"],
        title=case["title"],
        base=case["base_sha"],
        body=body.strip() or "(empty)",
        instructions=instructions,
    )


def grade_prompts(case: dict, review: str) -> list[tuple[str, str]]:
    """(key, prompt) per thing to grade: one per known bug, or one for a control."""
    if case["kind"] == "control":
        return [("control", GRADE_CONTROL.format(note=case.get("control_note", ""), review=review))]
    return [
        (b["ticket"], GRADE_BUG.format(ticket=b["ticket"], key=b["answer_key"], review=review))
        for b in case["bugs"]
    ]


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


def claude(prompt: str, *, model: str, cwd: Path, tools: bool, timeout: int = 3600) -> dict:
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
    if tools:
        cmd += ["--permission-mode", "bypassPermissions", "--disallowedTools", *DISALLOWED]
    else:
        cmd += ["--tools", ""]
    proc = subprocess.run(
        cmd, input=prompt, cwd=cwd, env=child_env(), capture_output=True, text=True, timeout=timeout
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
    # Reset and clean whatever an earlier run left behind (an edited README, scratch files).
    _git("checkout", "-q", "--force", "--detach", case["head_sha"], cwd=tree)
    _git("reset", "-q", "--hard", case["head_sha"], cwd=tree)
    _git("clean", "-q", "-fdx", cwd=tree)


def prepare(work: Path, cases: list[dict]) -> None:
    work = work.resolve()
    if work == ROOT or ROOT in work.parents:
        raise SystemExit(f"the work folder must be outside this repository: {work}")
    work.mkdir(parents=True, exist_ok=True)
    failed = []
    for c in cases:
        try:
            checkout(case_dir(work, c), c)
        except RuntimeError as e:  # one case failing must not stop the others
            print(f"#{c['pr']}: FAILED {e} (run prepare again)", file=sys.stderr)
            failed.append(c["pr"])
            continue
        body_file = work / f"pr-{c['pr']}.body.md"
        if not body_file.exists():
            body = subprocess.run(
                ["gh", "api", f"repos/{REPO}/pulls/{c['pr']}", "--jq", ".body"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            body_file.write_text(body)
        print(f"prepared #{c['pr']}")
    if failed:
        raise SystemExit(f"not prepared: {', '.join(f'#{n}' for n in failed)}")


def review(
    run_id: str,
    work: Path,
    cases: list[dict],
    spec: str | None,
    model: str | None,
    jobs: int,
    agent: str = "reviewer",
) -> None:
    out = RESULTS / run_id
    out.mkdir(parents=True, exist_ok=True)
    instructions = reviewer_instructions(spec, agent)
    model = model or reviewer_model(spec, agent)
    setup = {
        "agent": agent,
        "reviewer": spec or "working tree",
        "model": model,
        "grader": GRADER_MODEL,
    }
    check_same_run(out, setup)
    (out / "run.json").write_text(json.dumps(setup, indent=2) + "\n")

    def one(c: dict) -> None:
        target = out / f"{c['pr']}.review.md"
        if target.exists():
            print(f"#{c['pr']}: already reviewed")
            return
        body = (work / f"pr-{c['pr']}.body.md").read_text()
        try:
            res = claude(
                review_prompt(c, body, instructions, agent),
                model=model,
                cwd=case_dir(work, c),
                tools=True,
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


def check_same_run(out: Path, setup: dict) -> None:
    """Refuse to add reviews to a run made with another agent, copy of the instructions,
    model or grader (HIR-1106): the saved reviews would be skipped as done and the run would
    be recorded under the new setup it never used."""
    f = out / "run.json"
    if not f.exists():
        return
    old = json.loads(f.read_text())
    old.setdefault("agent", "reviewer")  # runs from before the bug hunter could be replayed
    differ = [k for k in setup if old.get(k) != setup[k]]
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
    run_id: str, work: Path, cases: list[dict], spec: str | None, agent: str
) -> list[Path]:
    """Each case's review prompt as `<work>/prompts/<run_id>/<pr>.prompt.md`, for a run by
    hand in chat (no model is called). Each must run in the case's own checkout,
    `<work>/pr-<pr>`, which the prompt's first lines rely on."""
    folder = work / "prompts" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    instructions = reviewer_instructions(spec, agent)
    written = []
    for c in cases:
        body = (work / f"pr-{c['pr']}.body.md").read_text()
        f = folder / f"{c['pr']}.prompt.md"
        f.write_text(
            f"Working directory: {case_dir(work, c)}\n\n"
            + review_prompt(c, body, instructions, agent)
        )
        written.append(f)
    return written


def write_grade_prompts(run_id: str, work: Path, cases: list[dict]) -> list[Path]:
    """Each grading prompt for the reviews already saved, as
    `<work>/prompts/<run_id>/<pr>.<ticket or control>.grade-prompt.md` (no model is called)."""
    folder = work / "prompts" / run_id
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


def cost(run_id: str) -> float:
    total = 0.0
    for f in (RESULTS / run_id).glob("*.json"):
        data = json.loads(f.read_text())
        if isinstance(data, dict):
            total += data.get("total_cost_usd") or 0
    return total


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "command",
        choices=["prepare", "review", "grade", "table", "all", "cost", "prompts", "grade-prompts"],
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
    p.add_argument("--work", type=Path, default=DEFAULT_WORK, help="where the worktrees go")
    p.add_argument("--jobs", type=int, default=4, help="sessions at once")
    a = p.parse_args(argv)
    only = [int(x) for x in a.cases.split(",")] if a.cases else None
    cases = load_cases(only)
    if a.command != "prepare" and not a.run_id:
        p.error("run_id is required")
    if a.command in ("prepare", "all"):
        prepare(a.work, cases)
    if a.command in ("review", "all"):
        review(a.run_id, a.work, cases, a.reviewer, a.model, a.jobs, a.agent)
    if a.command in ("grade", "all"):
        grade(a.run_id, cases, a.jobs)
    if a.command in ("table", "all"):
        print(table(a.run_id, load_cases(None) if not only else cases))
    if a.command == "prompts":
        for f in write_prompts(a.run_id, a.work, cases, a.reviewer, a.agent):
            print(f)
    if a.command == "grade-prompts":
        for f in write_grade_prompts(a.run_id, a.work, cases):
            print(f)
    if a.command == "cost":
        print(f"${cost(a.run_id):.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

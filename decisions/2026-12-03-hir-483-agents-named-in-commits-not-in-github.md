## 2026-12-03 — Agents are named in every commit; GitHub still sees Chandler (HIR-483)

**Decided:** every commit an agent makes ends with an `Agent:` line naming the agent
(`worker/HIR-n`, `reviewer/PR-n`, `lead-agent/<date>-<time>`, …), and a daily GitHub
Actions run checks that the protections on `main` still match a committed expected file,
filing or commenting on a Linear ticket the same day if not. A separate GitHub identity
with narrower rights for the agents is **not** built now.

**Why:** the ticket asked for agents to act under their own GitHub name with narrower
rights. That cannot be done inside this repository: the cloud session's GitHub connection
signs every request as Chandler with admin rights, whatever token the session sets (tested
on 3 Dec 2026 with an invalid token: requests still succeeded as him). A real separate
identity needs the repository in a GitHub organization, filed as HIR-596 for after launch.
Chandler chose this fallback on 3 Dec 2026 (recorded on HIR-483 as **Answered**): name in
every commit plus the daily drift check.

**What it means:** the history says which agent did what, the reviewer sends back a PR with
an unnamed agent commit, and a loosened ruleset is noticed within a day instead of never.
It does not stop an agent from loosening the ruleset; only the organization move does.

**How to undo:** remove the `Agent:` block from `.githooks/commit-msg`, step 5 from
AGENTS.md "Starting a session", the `HR_AGENT` lines from the skills and the reviewer, and
delete `.github/workflows/protections-watch.yml`, `scripts/protections_check.py` and
`config/github-protections.json`.

## 2026-12-03 — The extras judge is recorded inside each Golden's eval trace, at no extra traces (HIR-162)

**Decided:** when the eval is run with `--extras-judge` and LangSmith is on, each judge
call is logged as a child step (`extras_judge`) of run 1's trace for that Golden, with
the extras it was asked about as inputs and its verdicts as outputs. It never opens a
trace of its own. The judge stays off unless asked for.

**Why:** LangSmith bills by trace, and a trace includes every step under it. From its
pricing FAQ: "A trace represents a single execution of your application—whether it's an
agent, evaluator, or playground session. It can include many individual steps, such as
LLM calls and other tracked events." Its billing docs limit a personal organization to
5,000 traces a month until a card is added. A child step therefore costs nothing against
that allowance; a judged dev run stays at 20 Goldens × 3 repeats = 60 traces. Quoted
from LangSmith's docs as read on 14 Nov 2026 (recorded on HIR-162); the docs host was
not reachable from the session that built this on 3 Dec, and the account's usage page
was not checked (no key in that session). The spending call itself was decided by the
senior agent on 14 Nov under the small side of Chandler's list (€0, can be switched off).

**How it is kept to zero:** the child is created explicitly from the stored run-1 trace
(`Experiment.judged` in `app/langsmith_eval.py`), and the judge's model client is never
wrapped for tracing, because a wrapped call made outside a trace would open a new one. A
Golden with no run-1 trace (LangSmith failed for it) is judged untraced.

**What would show it wrong:** the LangSmith usage page counting more traces after a judged
run than Goldens × repeats. Then go back to keeping the judge out of LangSmith.

**How to undo:** in `scripts/run_eval.py`, call `judge_extras` without the experiment;
the judge then runs untraced exactly as before. Or pass `--no-langsmith`, or unset
`LANGSMITH_API_KEY`, which turns all tracing off.

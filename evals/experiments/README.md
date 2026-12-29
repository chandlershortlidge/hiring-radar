# evals/experiments/

Eval runs that measure something the live system does **not** run: another model, a prompt
trial, a setting we were only asking about. They are committed so their numbers can be
checked and re-read later, per posting, long after the session that produced them.

**A run in here is never the eval gate's baseline.** The gate compares a branch against the
newest committed run under `evals/results/` and does not filter by model, so a run of a
different model committed there would quietly become the thing the next extractor change is
measured against — a regression against a model nobody is using. Two tests pin that line:
`test_experiment_runs_are_never_the_baseline` in `tests/test_eval_table.py` and the
`evals/experiments/...` case in `tests/test_eval_gate.py`.

`scripts/run_eval.py` always writes to `evals/results/<run_id>/`. Move the directory here
by hand before committing it:

```bash
mv evals/results/<run_id> evals/experiments/<run_id>
```

Both reporting scripts take a path, so a run in here still compares against the current
baseline:

```bash
uv run python scripts/eval_table.py evals/experiments/<run_id>    # scores vs the baseline
uv run python scripts/eval_cost.py evals/experiments/<run_id>     # what it cost per reading
```

A run also records the output cap it ran under (`meta.max_tokens`), because the run id and
the extractor fingerprint do not encode it: two runs of one model under different caps
would otherwise look identical afterwards.

Noise runs (HIR-992) live here too: several readings of an *unchanged* reader, made by the
"Eval noise" workflow (label `run-noise` on a pull request), to measure how much identical
readings differ. They measure the live reader but are not a baseline either: the check
compares 3 readings a side, and a noise run is a different shape. Read one with

```bash
uv run python scripts/eval_noise.py evals/experiments/<run_id>    # spread, flipping postings, postings needed
```

| run | what it measured | ticket |
|---|---|---|
| `20261119T150606Z_dev_x2-8425c19abb` | Claude Haiku 5.5 at the live 4096-token output cap. 34 of 213 readings were cut off at the cap and returned nothing, so this measures the cap, not the model. Kept as the record of that failure rate. | HIR-223 |
| `20261119T155329Z_dev_x2-8425c19abb` | Claude Haiku 5.5 at an 8192-token output cap, no failures. The comparison against the Claude Sonnet 5.5 baseline of the same day. | HIR-223 |
| `20261120T060535Z_dev_x2-e9c713ffc3` | Claude Haiku 5.5 at an 8192-token cap with the trial rule in `trials/hir-368-broad-skills.md` (report a broad skill whenever its name is written). Broad-skill misses (cloud, machine learning, agents, LLMs) fell from 56 to 26 over 213 readings. | HIR-368 |
| `20261120T070628Z_dev_x2-6644e02806` | The same, with the round-3 trial rule in `trials/hir-368-round-3.md` (broad skill reported before its examples and inside compound words; years of experience in words, other languages, or as a range). Broad-skill misses 20; seniority 0.958, level with Sonnet. | HIR-368 |
| `20261120T171942Z_dev_x2-9b923cba1e` | Claude Sonnet 5.5 at the live cap with the round-3 trial rule, so both models have a dev score under the same instructions. F1 0.906, unchanged from without the rule. | HIR-383 |
| `20261120T174218Z_heldout_x2-9b923cba1e` | Release check, sealed postings: Claude Sonnet 5.5 at the live cap with the round-3 rule. F1 0.922; one posting cut off at the cap in two of three readings. | HIR-383 |
| `20261120T174216Z_heldout_x2-848aaff6a5` | Release check, sealed postings: Claude Haiku 5.5 at an 8192 cap with the round-3 rule. F1 0.945; the lead over Sonnet holds. | HIR-383 |
| `20261217T192704Z_dev_x2-8975b33d10` | Noise run: five same-day readings of the live reader (Claude Haiku 5.5, skill list v14), nothing changed. Skill F1 spread 0.2 points per reading; degree and seniority each disagree on 4–5 postings, so a 3-v-3 check can only see a 3–4 point drop on them. €0.66. | HIR-992 |
| `20261228T224046Z_dev_x2-3baf782ed1` | Noise run: five same-day readings of the live reader (Claude Haiku 5.5, skill list v22, 78 dev goldens), nothing changed. Skill F1 0.933–0.940 (spread 0.3 pts/reading), German 1.000 (0 disagree), degree 0.973 (0 disagree), top-10 overlap 1.000 (0.0 spread), seniority 2.1 pts (10/78 disagree), production quote 9.2 pts (3/10 disagree). $0.73 (~€0.67). | HIR-1339 |
| `20261229T105227Z_heldout_x2-029b652215` | Release check, sealed postings (60 × 3, Claude Haiku 5.5, taxonomy v24, 331 skills + HIR-241 `intern`). F1 0.916 (P 0.922, R 0.911), requirement 0.981, german 0.989, grounding 0.994, group_f1 0.835, 0 errors. $0.36 ($0.0020/reading). | HIR-1336 |
| `20261229T105226Z_dev_x2-029b652215` | Claude Haiku 5.5 baseline on the expanded 105 dev goldens (105 × 3, taxonomy v24 + `intern`), including the 20 Data Engineer goldens (`golden_161`–`180`). F1 0.934 (P 0.939, R 0.928), group_f1 0.902, seniority 0.946, german 0.987, degree 0.993, production 0.902; 15-posting Berlin/NY DE launch check F1 0.931 (all 20 DE 0.937 vs 85 AI Engineer 0.933), new v24 DE skills 18/18 TP / 0 FP / 0 FN. $0.62 ($0.0020/reading). | HIR-1336 |
| `20261229T105231Z_dev_x2-2d10fd11d4` | Claude Sonnet 5.5 head-to-head on the same 105 dev goldens (105 × 2, taxonomy v24 + `intern`). F1 0.925 (P 0.902, R 0.950), group_f1 0.679, seniority 0.924, german 0.985, degree 0.985, production 0.951, grounding 0.999. Confirms Haiku 5.5 stays production default: beats Sonnet on F1 (+0.9 pts) and group_f1 (+22.3 pts) at 9.25× lower cost ($0.0183 vs $0.0020/reading; $3.80 total). | HIR-1336 |
| `20261229T152601Z_dev_x2-17f8a6bbf0` | Noise run: five same-day readings of the live reader (Claude Haiku 5.5, taxonomy v24 + `intern` + PR #1268 prompt hillclimb, settled 105 dev goldens), nothing changed. Skill F1 0.946–0.960 (mean 0.956, spread 0.5 pts/reading; P 0.969–0.972, spread 0.2 pts; R 0.925–0.949, spread 1.0 pts), seniority 0.943–0.962 (mean 0.950, spread 1.5 pts, 11/105 disagree), German 0.990–1.000 (2/102 disagree), degree 0.980–1.000 (3/102 disagree), production 0.902–0.941 (mean 0.933, spread 1.2 pts, 2/51 disagree), production quote 0.882–0.947 (spread 3.7 pts, 2/19 disagree), group_f1 0.868–0.919 (mean 0.896, 61 postings), grounding 0.997–0.999 (spread 0.1 pts). $1.05 (~€0.96). | HIR-1336 |
| `20261229T182143Z_heldout_x2-17f8a6bbf0` | Release check, sealed postings (60 × 3, Claude Haiku 5.5, taxonomy v24 + `intern` + PR #1268 prompt hillclimb). F1 0.929 (0.926–0.931; +0.0125 vs `x2-029b652215` 0.916), P 0.933 (+0.0118), R 0.924 (+0.0131), requirement 0.980 (-0.0006), seniority 0.850 (-0.0278; 1/60 majority worse), german 0.989 (±0.0000; 1/60 better), degree 0.911 (-0.0056; 0/60 flips), production 0.750 (n=4, 0/4 flips), grounding 0.996 (+0.0014), group_f1 0.833 (-0.0021), rank_spearman 0.897 (+0.0003), top10_overlap 0.900 (+0.1333), 0 errors. Confirms prompt-hillclimb gain generalizes off dev. $0.37 ($0.0021/reading). | HIR-1336 |

## Prompt trials

`trials/` holds instructions measured with `scripts/run_eval.py --prompt-trial <file>`. The
file's text is added after the extractor's rules for that run only; the live prompt in
`app/extract.py` is untouched, and the run gets its own extractor version, hashed from the
prompt it was actually sent, with the file's name and text in `summary.json` under
`meta.prompt_trial`. Adopting a trial means copying it into `app/extract.py`, which goes
through the eval gate like any prompt change.

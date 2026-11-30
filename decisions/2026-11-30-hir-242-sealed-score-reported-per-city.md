## 2026-11-30 — the sealed score is reported per city; the San Francisco keys stay put (HIR-242)

**The question.** On Monday 23 Nov, Chandler's list asked how San Francisco, the largest
city in the database, should be covered by the answer keys: label 15 more San Francisco
postings into the sealed set (the held-back postings nobody tunes on), 15 into the tuning
set, or both. The written recommendation was to report the sealed score per city rather
than make the San Francisco gap a release gate. A week passed with no answer, so the
senior agent took the recommendation, as the rules allow for a question about how quality
is measured that has waited seven days.

**What was decided.** The sealed score is reported city by city, with the number of
answer keys behind each line, in every eval run's `summary.md` and on the project page.
No key moves between the tuning and sealed sets, and nothing is labelled.

**Why.** One pooled number over 60 keys cannot show a city the model reads worse.
Reporting per city costs no labelling and leaves the tuning/sealed split untouched. The
recommendation named "Berlin and San Francisco"; it was widened to every city in the
sealed set, because Hamburg and Munich together are half of it.

**The counts.** The sealed set is Berlin 21, Munich 15, Hamburg 14, San Francisco 5,
Remote (EU) 1, and 4 older keys with no recorded city: 60 in all. The 23 Nov text said 6
San Francisco sealed keys and "mostly Berlin"; it is 5 (golden_080, 083, 088, 090, 093)
and Berlin is about a third. On the 20 Nov sealed run of Claude Haiku 5.5
(`evals/experiments/20261120T174216Z_heldout_x2-848aaff6a5`), San Francisco scored F1
0.890 against 0.945 overall, mostly on recall (0.827). Five keys make that an indication,
not a measured gap.

**A bug found on the way.** The per-city split matched each answer key to the labelling
run that picked it by key id alone, taking the last run that named the id. Eight
labelling runs from 19 Nov (Austin, Boston, London, Amsterdam, Seattle, Los Angeles,
Chicago, San Jose) were never applied and reuse ids golden_094 to golden_108, so the two
Hamburg keys golden_107 and golden_108 were reported as San Jose. The split now accepts a
pick only when its posting hash (`source_sha256`) equals the key's, the same check the
labelling pipeline makes before writing a key.

**Not decided here.** Whether to add more San Francisco keys to the sealed set is a
separate question about the answer keys, on Chandler's list, and stays open.

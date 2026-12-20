## 2026-12-17 — the lead agent keeps six workers at a time until six has been measured (HIR-945)

HIR-934 set the lead agent's batch to six workers at a time without a measurement. HIR-945
read every lead-agent log round from HIR-934's merge (16 Dec, 11:56 UTC) to 17 Dec, 11:38
UTC: 35 rounds, 20 of them started work. (Corrected 18 Dec, HIR-1109: the first count said 34.) The largest batch was five workers (17 Dec, 09:03
round: 5 workers, 51 minutes, 0 failed). No round reached six, and no round logged a
`failed` result, so there was no timeout or killed process to look for.

The ticket raises the number to 13 only if rounds *with six workers* show no failure from
the machine, and lowers it only if failures are found. Neither condition is met: six was
never tried. The number stays at six. Raising it to 13 on a machine seen with two
processor cores would be a guess, and each failure from the machine costs a ticket one
of its two tries.

It also does not hold work back today: no round started fewer than six workers because of
the cap. A round started fewer for one of two reasons: the other tickets' parts of the code
were already taken, or the parts still free had no ticket ready to run (16 Dec, 15:09 and
17:29: one worker each, "every other free area" had nothing ready). The 15 rounds that
started nothing all gave "every part of the code is taken" as the main reason; two of them
also named tickets not ready (18:21: eight waiting on a spend figure; 02:33: four free
areas with no ready ticket). (Corrected 18 Dec, HIR-1109: the first version gave only the
first reason and counted 14 such rounds.)

To undo: change `max 6` in step 5 of the lead agent skill and the "How many at once" line
in AGENTS.md, and the test that reads it.

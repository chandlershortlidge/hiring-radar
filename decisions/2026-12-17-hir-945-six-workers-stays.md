## 2026-12-17 — the lead agent keeps six workers at a time until six has been measured (HIR-945)

HIR-934 set the lead agent's batch to six workers at a time without a measurement. HIR-945
read every lead-agent log round from HIR-934's merge (16 Dec, 11:56 UTC) to 17 Dec, 11:38
UTC: 34 rounds, 20 of them started work. The largest batch was five workers (17 Dec, 09:03
round: 5 workers, 51 minutes, 0 failed). No round reached six, and no round logged a
`failed` result, so there was no timeout or killed process to look for.

The ticket raises the number to 13 only if rounds *with six workers* show no failure from
the machine, and lowers it only if failures are found. Neither condition is met: six was
never tried. The number stays at six. Raising it to 13 on a machine seen with two
processor cores would be a guess, and each failure from the machine costs a ticket one
of its two tries.

It also does not hold work back today: every round that started fewer than six workers
did so because the other tickets' parts of the code were already taken, never because of
the cap. The 14 rounds that started nothing all ended on "every part of the code is
taken".

To undo: change `max 6` in step 5 of the lead agent skill and the "How many at once" line
in AGENTS.md, and the test that reads it.

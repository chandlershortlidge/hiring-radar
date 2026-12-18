## 2026-12-18 — A log round that leaves a stuck pull request out no longer restarts its day; one message per Berlin day, by the day it was sent (HIR-1101)

Changes a choice declared in HIR-819. Chandler gets a phone message when a pull request
has been in the lead agent's log for a day and now holds back picked tickets. Until now
the day started again whenever one log comment did not name the pull request. Rounds that
only ran a repair, a paused round, or a round that wrote "Held back by: nothing" do not
name it, so on 17 Dec the pull request holding back seven tickets would have had its day
restarted at 18:11 UTC. HIR-819 assumed every round names every waiting pull request;
the log shows they do not.

**The day.** It runs from the oldest log comment (of the last seven days) that names the
pull request as a problem: under "Needs you", on the "Held back by:" line, or on a repair
or check-fix line whose result is `failed` or `waiting`. A mention that it was opened,
repaired, unstuck or decided for him does not start the day; otherwise a pull request
named in passing two days ago would be reported as stuck for two days the first time it
holds work back (found in review). A pull request number is never reused, and one that holds work back now is
open, so it was open since the log first named it. Only a closed and reopened one is
counted from its first opening; that is rare and errs towards telling him sooner.

**Once a day.** The line the run writes after sending now carries the Berlin day and time
the script decided it ("Pinged Chandler: #574 (sent 2026-12-15 00:05 Berlin time)"), and
the run calls the script right before sending. A round that began before midnight and
sent after it therefore counts for the new day. An older line without a date counts for
both the day its comment was created and the day it was last edited, so a crossed
midnight never sends twice. Seconds between the script's answer and the send can still
straddle midnight; that is accepted.

**The hours.** The script's `hours` is how long the pull request has been in the log, not
how long it has held work back. Counted from the first problem, that is how long it has
been stuck, so the message now says "stuck for N hours and now blocks agent work", never
"blocked for N hours".

Undo: revert the pull request of HIR-1101.

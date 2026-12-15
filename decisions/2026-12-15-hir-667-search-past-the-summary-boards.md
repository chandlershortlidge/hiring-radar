## 2026-12-15 — The search for full texts leaves out the summary boards and asks a second time (HIR-667)

The first dry run found a full text for 8 of 166 jobs (5%). For most of the others the answer
was full of the same summary, reposted by JobLeads and its partners. The matching was not the
problem and is unchanged.

- **The summary boards are left out of the search**, with JSearch's `exclude_job_publishers`.
  Three are named; any other publisher that sent at least 5 postings, 80% of them too short to
  be a full text, is added from the answers already kept on the server. The price: a full text
  that only JobLeads carries is not found.
- **Plain words:** employer, role, city. The role is the one the summary's opening names, not
  the board's headline.
- **A second search, once,** when the first shows no full text of that employer: with the team
  the summary names, or the board's title without its slogan. Never a third.
- **Four searches at a time.** One takes about 3.5 seconds, so one after the other 8 minutes
  were enough for 138. The plan allows 5 a second; calls still start 0.25 s apart.

**Requests:** about 320 jobs to look up, so 320 to 640 once, beside the 138 already spent and
the 961 a month set aside for the polls; our cap is 5,000. The daily step keeps its 40 a day.

**Not known yet:** how strictly a publisher's name must match, and whether Google fills the
freed places with other results. The next dry run shows both.

**Undo:** revert the PR. Nothing stored changes.

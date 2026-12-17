## 2026-12-17 — a posting with separate tracks reads each track as one "any one of" set (HIR-468)

Chandler, 28 Nov 2026, on HIR-468: "approved. Each track becomes one 'any one of' group,
using the existing group mechanism. Only skills the posting asks of every track stay
plainly required."

Why: Almedia's "Junior Engineer (Typescript / Python / DevOps / AI / Data)" hires into
separate tracks and the candidate picks one. The reader stored every track's skills as
required, so the job looked far harder than it is, a fit score for any one track came out
low, and every track's skills counted as demand from one job. The daily data-quality
audits found the same shape in other postings ("Two tracks… LLM agents or search systems",
"spezialisiert in einer der folgenden").

What the reader is told (extraction rule 9 in `app/extract.py`):

- each track's skills form one set; a skill asked of every track is in no set and keeps
  its own label;
- a skill named under several tracks but not all goes in the first such track's set;
- a track that names only one skill leaves it nice-to-have, because a group needs two
  members and the candidate can qualify through another track (the same reasoning as
  "an example is never required by itself", HIR-507);
- several roles in a title are a hint only: the text must offer them as separate tracks.

No new mechanism: the existing alternative groups (HIR-251) carry it, and how fit is
scored for a group is unchanged.

Not yet in the labelling guide (`evals/LABELING.md`): writing it there changes how the
answer keys are scored, which is a separate yes from Chandler. Until then the prompt goes
further than the guide here, as it already does for the slash marker the other way round.

Undo: remove the "Separate tracks are sets too" bullet from rule 9; merging that re-reads
the open jobs once.

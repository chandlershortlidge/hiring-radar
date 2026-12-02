## 2026-12-01 — One employer under several names is one company, and a job board's repost is a duplicate (HIR-538)

The 1 Dec audit found the same job listed two or three times because duplicates were only
caught when the company names matched after lower-casing and dropping a few legal forms:
"Alexander Thamm" and "alexanderthamm", "AWS EMEA SARL" and "Amazon Web Services", and the
same posting reposted by a job board under the board's own name ("The Briefed" for OpenAI).

Decided, for the duplicate check only (no stored company name changes):

- **Company names compare without spaces**, and with legal forms, group or holding words and
  country or region branches ("EMEA", "Germany", "UK") dropped from the end of the name,
  never from the middle and never down to nothing. A leading "the" is dropped. A short list
  of second names, each one seen in stored jobs, maps to one employer (AWS = Amazon Web
  Services, Ernst and Young = EY, Facebook = Meta).
- **Across two different company names**, a posting is a duplicate only when the titles agree
  (every word of the shorter title is in the longer one), each text is long enough to mean
  something (the same 60-shingle floor the snippet rule uses), and the texts are
  near-identical (Jaccard 0.9 or more, against 0.7 within one company) or one is almost wholly
  inside the other (0.9). There is no title-only match across names: two employers may use one
  title for different jobs.
- **Open jobs stored before this** are folded together by a one-off command, oldest job kept,
  the same way the blank-company repair merges (HIR-198). Running it on the live data deletes
  the duplicate rows, so the senior agent decides it, and only with the dry-run list from a
  copy of the live database and the listing of last night's backup in hand; nothing is
  deleted before then.

Not decided here: which name the kept job shows. When the board's copy was stored first, the
kept job carries the board's name until the employer-name ticket (HIR-539) maps boards and
recruiters to the real employer.

To undo: revert the HIR-538 commits. New postings then go back to matching on the old
company rule; jobs already merged stay merged (their sources are on the kept job).

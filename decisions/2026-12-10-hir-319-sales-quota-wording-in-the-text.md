## 2026-12-10 — A posting whose own text says it carries a sales quota is a sales posting, whatever its title (HIR-319)

**The rule is Chandler's of 2026-11-16 (HIR-246), applied to the text.** A posting for
selling is outside what the charts measure. Until now only the title could say so, which
left a seller with an engineering-looking title on the charts: Ramp's "AI Solutions
Engineer" (New York, dev answer key 063) calls itself "a product-focused, quota-carrying
technical sales role". "Solutions Engineer" cannot go on the title list: other companies
use it for people who build.

**The wordings that count**, matched anywhere in the lowercased posting text
(`SALES_TEXT_PHRASES` in `app/ingest.py`):

- `quota-carrying`, `quota carrying`
- `carry a quota`, `carry a revenue quota`

Only phrases that say *this role* carries a quota. A builder's posting has no reason to
use them; a seller's posting uses them to describe itself.

**Left out on purpose**, because ordinary engineering postings use them:

- `OTE`, `On Target Earnings`, `commission`, `sales incentive`: pay boilerplate on every
  posting of some employers (answer keys 079, 083, 087, 089, 090: research engineers,
  software engineers and data scientists).
- `sales cycle`, `pre-sales`, `presales` in the text: builders "support pre-sales",
  forward-deployed engineers list pre-sales experience, data scientists know "sales cycle
  metrics" (answer keys 027, 051, 053, 080, 136).
- `close deals`, `deal-closing`: rarer, but "help sales close deals" reads naturally in a
  builder's posting, and a wrong match silently drops a real engineering job.
- Any bare `quota`: "API quota", "rate-limit quota" are engineering words.

**Where it is applied: where the title rule is, from one list.**

- *At collection.* `stops` refuses a feed posting whose text has one of the wordings,
  counted under its own name, `skipped_sales` (the title rule's refusals stay under
  `skipped_title`, which the link checker explains as a title problem). A posting added by
  hand skips it, as it skips the title rule.
- *In the charts.* `job_set_clause` in `app/queries.py` leaves out stored jobs whose text
  has one of the wordings, beside the sales titles. The job list still shows them. The SQL
  is built from the same tuple, so the two cannot drift; a test checks they agree posting
  by posting.

**The chart reads the answer from an index, not from the text.** Asking every posting's
text on every chart request is what made the live chart take 15 s before the job filter
index (HIR-712). So migration 043 rebuilds that index with one more expression, the sum of
`instr(lower(description_text), phrase)` over the phrases, and the chart's SQL writes the
same expression; SQLite works it out once per posting when it is stored. Rejected: a
marker column set at collection (a second copy of the rule in stored data, stale when the
list changes). The cost of the index: a change to the phrase list needs a migration that
rebuilds it; the tests that check the chart reads no job row fail until it has one.

**Nothing is deleted and no stored row changes**, as on 2026-11-16.

**How many stored postings this hides was not counted.** The run that made the change had
no copy of the database. Of the 134 answer-key postings (real stored postings), exactly
one has any of the wordings: Ramp's 063. Both answer-key postings named on 2026-11-10 stay
in the answer-key set; the extractor is unchanged.

**Known limits.** German seller wording ("Umsatzverantwortung", "Vertriebsziele") is not
on the list. A line break or a non-ASCII hyphen inside a phrase ("quota‑carrying" with a
non-breaking hyphen) is not matched. To widen or undo: edit the tuple; both places follow.

## 2026-12-02 — The same posting in German and in English is one posting (HIR-117)

Cloover's posting was stored three times. Two of the rows were merged by HIR-113's snippet
rule; the third (job 206) is the same posting in German. Against the English rows it reads
Jaccard 0.013 and containment 0.033, so no threshold over words can reach it without merging
everything.

**Decided: a fourth way for two postings at one company to be the same.** Both texts are
clearly in a language, the two languages differ (German and English), and the titles are
identical once a bracketed work-mode tag is removed: "(on-site)", "(vor Ort)", "(remote)",
"(hybrid)", "(Vollzeit)" and the like. Nothing more is asked of the text, for the same reason
the exact-title rule (HIR-108) asks nothing: a translation shares almost no words with its
original. This is the exact-title rule with one allowance, the bracket that gets translated.

- **The language is guessed offline**, by counting common words each language uses and the
  other never does ("und", "wir", "Ihre" against "the", "you", "our"). At least 8 such words,
  and three times as many as the other language's, or the text has no language and the rule
  does not apply. No model call, no running cost.
- **Only a work-mode bracket may differ.** A bracket that names the role ("Werkstudent
  (Marketing)" against "Werkstudent (Data Science)") must match like the rest of the title.
- **A same-language pair never passes this way.** Two English postings titled "AI Engineer
  (on-site)" and "AI Engineer (remote)" still need their texts to agree, as before.

**Rejected.** *Same company, same board, same posted date:* two roles posted on one day would
collide, and a title check cannot rescue it unless the title is compared this way anyway.
*A translation step on ingest:* a model call per second-language posting, for a few pairs,
where the poll makes no model call for duplicates today. *Leave it:* each duplicate counts its
skills twice on the chart.

**Known miss:** a fully translated title ("KI-Ingenieur" against "AI Engineer") still splits.

**The commercetools pair (jobs 2 and 16)**, the ticket's second case — same company, same
title "AI Engineer (m/f/x)", Jaccard 0.603, containment 0.882 — is already merged by the
exact-title rule added after this ticket was written (HIR-108, 2026-11-03). Nothing new was
needed; a test now pins it.

**Not done:** merging rows already stored. Deleting or rewriting stored jobs is Chandler's
call; the shape of that one-off is in the 2026-11-03 HIR-113 entry. To undo this rule, remove
the `is_translated_twin` check from `dedup.is_same_posting`.

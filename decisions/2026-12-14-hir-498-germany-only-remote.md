## 2026-12-14 — A Germany-only remote job is listed under every German city, not Remote (EU) (HIR-498)

Chandler, asked how remote jobs open only to people living in Germany should be listed:
"Show in all German cities we cover but in no other country". So such a job is listed under
Berlin, Hamburg, Frankfurt and Munich, and not under Remote (EU) or any place outside
Germany.

What counts as Germany-only: the posting's own title or text ties the remote job to Germany
alone ("remote within Germany", "working fully remotely from anywhere in Germany", "residency
in Germany", "applicants from Germany", "Remote (Germany-based)", "100 % remote innerhalb von
Deutschland", "Innerhalb Deutschlands kannst du überall wohnen", "Wohnsitz in Deutschland",
a title "Remote (Germany)" or "Remote Deutschland"). The location field alone does not count:
boards fill in "Remote (Germany)" from their own country.

Not covered, read as before: a sentence naming another country or a wider region beside
Germany ("Germany or the UK", "Germany or Austria", "remote (DACH)", "within Germany or
anywhere in the EU") stays Remote (EU) when it was; an office job under a German city with a
home-office benefit ("Mobiles Arbeiten innerhalb Deutschlands möglich", set office days)
keeps its city.

Undo: remove the two HIR-498 branches in `places_of` (app/geo.py); stored jobs changed by
`scripts/fix_places_hir498.py` are undone as its docstring says.

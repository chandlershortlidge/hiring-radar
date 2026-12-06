## 2026-12-06 — JobLeads' town is read on its US site only; the cleanup leaves jobs whose location already names a city (HIR-647)

**What happened.** The first dry run of the HIR-647 cleanup listed 25 changes. Several moved
remote jobs to Berlin on no better evidence than a JobLeads link from its German site
("…--berlin--"): Projekt 3T (2806, "100 % remote innerhalb von Deutschland"), SAP Fioneer
(322, "Remote-first") and Alignerr's AI-training contracts. JobLeads' European sites put
the town of the search in the link, not the town of the job: the same site filed
FullStack's US-only role (1826) under "geldern". And job 998, whose stored location is
"Berlin", was listed for losing its Remote (EU) place, which the cleanup had never been
meant to judge.

**Decision.** The town in a JobLeads link places a job only on the US site
(jobleads.com/us/), the case the ticket was about (EY → Seattle, CloudBigD → Chicago). The
cleanup's "named city" reason applies only to a job whose stored location names no city.

**Kept:** a job's own "Location: Berlin, …" line still places it in Berlin when its other
location line says remote (eightbit experts, 1177), as "Berlin or remote" is Berlin.

**To undo:** in `app/geo.py` `named_cities`, read the link's town whatever the site; in
`scripts/untag_non_eu_remote.py`, drop the `city_of(location_raw)` condition on NAMED.

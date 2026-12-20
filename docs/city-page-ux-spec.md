# City page — UX spec

Status: approved 3 Dec 2026. Source of truth for the city-page rebuild. Wireframes: [Hiring Radar — city page wireframes](https://claude.ai/artifact/NtU2LZbMYRW9W1B1GXaaw6) (artboards: *City page — US (San Francisco)*, *City page — EU (Berlin)*, *Market page — Berlin*, *City page — no profile (US)*, *Fact box states*).

Scope: the city page (Jobs tab: list + pane; Market tab) and the strip between them. The profile drawer (§7a) is in scope. The Compare tab, the top bar and the homepage are out of scope and must not be changed by work citing it, except removing the profile button from the home page header (§7a).

## 0. Page structure

One query ("AI Engineer in Berlin") with three tabs under it: **Jobs · Skill demand · Compare cities**. The second tab was called "Market" until 4 Dec 2026; its address stays `/market`, only the label changed (tab and browser title). The tabs share the query and the filter state; switching never loses them. Jobs is the daily page; Skill demand is the explorer and the page people share. Compare is out of scope here.

- On **Jobs**, exactly two rows stand between the query and the first job, white, no coloured band (4 Dec 2026, wireframe option B):
  - **Row 1, tabs and list tools** (~46 px): the tabs on the left; on the right the "Search company or title" box (~300 px), the **Saved** chip and the **Archived · N** chip beside it (HIR-740; for every visitor since HIR-788).
  - **Row 2, count, sort, skills** (~48 px): on the left "21 jobs" in bold with the sort dropdown right beside it ("Best match ▾"; the word "Sort" is there for screen readers only), so the two read as one phrase. On the right one line of small grey text, "You have 9 of Berlin's top 15 skills · missing", then the three most-asked missing skills as small pale-plum (`#EDE3EF`) tags, names only, then an **+ Add skill** text link. Any other filter chips and "Clear filters" follow on the same line.
  - Skills selected on Skill demand replace the skills text with removable chips ("Showing jobs requiring LLMs + RAG ✕").
  - No profile: the right side of row 2 has no skills line and no link to add a profile; the opened job's match box (§3) is the Jobs tab's one profile prompt. The query row's "Add your profile to see only jobs that fit" (§7) stays.
  - Saved view: row 2 reads "Saved jobs", and "Copy as list" stands on its right.
  - Archived view (HIR-740): row 2 reads "Archived jobs" with "hidden from your list in every city · restore one to put it back" on its right; each row's corner button reads **Restore**; the opened job's reads **Archived**, and tapping it restores the job.
  - Row 2 shows only on Jobs; Skill demand and Compare keep their own headers, and their tab row has no search box.
  - Phone (390 px): the tabs scroll sideways if they must; search and Saved drop under them; row 2 stacks count + sort over the skills line.
- *Superseded 4 Dec 2026:* the plum strip under the tabs ("You have 10 of the top 15 skills in Berlin. Most-asked you lack: … · Explore the market →"), the separate count row, and the dark-plum "Connect your AI assistant" banner over the list. The header's **Connect MCP** button is the one way to the connection.
- **Skill demand** (§9) gets the full width.

Two region views, same layout, different data: **US** (salary fact box, no language; a stated salary also on the row) and **EU** (language fact box, no salary anywhere). German is never on a row (§2).

## 1. Layout

- Two panes under the two rows of §0: job list left, fixed 400 px; job pane right, fluid.
- List and pane scroll independently. The pane sits sticky at the top of its column, so a short posting never leaves white space under it while the list continues.
- Each job has its own URL. `j` / `k` move the selection, `Enter` opens.
- Phone: list and pane become two routes (list → detail). Skill demand is its own route.

## 2. Job list row

The row makes you curious; the opened job gives the facts (Chandler, 7 Dec 2026; wireframe board *Job list rows*). Same on desktop and phone, US and EU.

1. **Title**, bold, with the **New pill** first when posted in the last 24 h. At most two lines, then "…".
2. **Company · age** in muted text ("Levio · 52 min ago"). **US only:** when the posting states a salary, it sits between company and age, in the Salary fact box's wording: **Company · salary · age** ("OpenAI · $180k–220k · 2 days ago"); pay that is not yearly keeps its period ("$65–80 per hour"). No salary stated: nothing, never "Salary not stated". EU rows never show salary. With a profile, the **match pill** sits at the right end of this line. A posting not read yet adds "· Not read yet" after the age. A closed job adds "· Closed" only in the Saved and Archived views: the main list says nothing about a job that may have closed (HIR-788). When the line is too long (a phone), only the company name shortens with "…"; salary, age and the pill stay whole.
3. **One line of the job's summary** (the summary the opened job leads with, §5), cut with "…" if longer.

Rules:

- No tags on a row: seniority, work mode and "German required" are in the opened job's fact boxes (§4), where "Not specified" is fine because each box has a heading. Salary is on a US row only as plain text in line 2, and only when stated. "Not specified" never appears in the list.
- **A job without a summary yet**: the row shows title and company · age only; no placeholder text.
- City is not shown on the row; the city filter already says it.
- The age is always relative ("2 h ago", "3 days ago", "6 weeks ago", "4 months ago", "1 year ago"), never a calendar date; the full date is in the opened job's description meta line.
- **New pill**: 18 px, fully rounded, peach fill `#F5C4B3`, dark text. Window is 24 h; nothing older carries it.
- **Match pill**: an 18 px ring filled in near-black to the match (the opened job's ring in miniature, §3) with `NN% match` beside it, 12 px semibold near-black. No fill colour and no plum: the pill can't be clicked, and the ring's fill does the ranking (HIR-738). Always a percentage, never a count like "1/3 match": the pill prints the plain share of required skills covered, so 2 of 2 reads "100% match". Best match sorts by this same number (§8a); a posting that lists three or fewer required skills is not pushed down, and its tooltip says it lists only a few. **Below 30 %** the pill says **Low match** instead of a number, in quiet grey; its ring still shows the real share. There is never a 0 % pill: a job with no skill overlap shows no pill. A job the reader could not extract skills from shows no pill either.
- **No profile**: no pill on any row, and nothing above the rows: the list is rows only, with or without a profile. The one invitation to add a profile is the opened job's match box (§3).
- Selected row: pale plum fill `#EDE3EF`, 3 px plum left edge `#5E3A66`.
- **Archive** (HIR-740; every visitor, HIR-788): a small grey "Archive" button with a box icon in the row's top right corner; the title stops short of it. Plum only under the pointer or keyboard focus. Clicking it takes the job out of the list in every city and sort, the count in row 2 drops by one, and if the job was open the next row opens. A message at the bottom of the screen says "Archived Company — Title." with **Undo** (about 8 s); Undo puts the job back where it was, and back in Saved if it had been saved. Archived jobs are kept like saved ones: in the browser, and in the account when signed in (archives made signed out move into the account at sign-in).
- *Superseded 7 Dec 2026:* four fixed slots with a missing value named; the seniority, work-mode and "German required" row tags; "Salary not stated" on a US row; the "Add profile to see match" pill on every row; the "Find your best match" card above the rows.

## 3. Job pane header

Left to right, one row:

1. **Match box**: a ring about 96 px wide in a 150 px column, first in reading order on purpose (it is the product's USP). The light grey track is filled in near-black to the share of required skills covered, at every score: no red for low, no green for high, no plum. Inside: the percentage (24 px bold), the same as the row's pill, never a count, and "MATCH" in small capitals under it. Under the ring: **N of M skills** (required skills in the profile, out of all the required skills the job asks for: the numbers the percentage comes from). Below 30 % (and when nothing is covered) the ring reads **Low**; the arc still shows the real share and the line under it the count. A posting that lists no required skills shows an empty ring with "Low" over "No required skills listed"; one not read yet shows "…" over "Not read yet". The ring keeps the same size and place with or without a profile, so the header does not jump when someone makes one.
2. Title block: New pill + company · city · age in muted text, then the title (24 px semibold).
3. Actions: **Apply ↗** (solid plum button, 40 px) and **☆ Save** (peach-fill / coral-outline button, 40 px), then **Archive** in the same quiet outline as Save (HIR-740; a job is never both saved and archived, so archiving a saved job takes it out of Saved). Tapped, it reads **Archived** and the job stays open, out of the list, until another job is opened; tapping **Archived** brings it back, and back in Saved if archiving took it out (HIR-788). Save and Archive keep one width in both states, so nothing beside them moves. All in the header, not inside any box below.

No-profile: the same ring, greyed out: light grey track, a fixed partial grey arc (decoration, the same on every job, not a score), a grey **?** over "MATCH". Under it, **This job asks for N skills** (the job's real count of required skills; "No required skills listed" or "Not read yet" when there is no count). Then a plum main button, **See how you match**, with the main-button states (hover, pressed, focus ring, disabled). The button and the ring both open the profile drawer at its top: not at the CV upload, and no file picker. No percentage, no "Upload your CV" button. "?%" is not used anywhere.

Phone: under the title, a strip holds a smaller ring (about 56 px) with "MATCH" and the skills line beside it; without a profile, **See how you match** sits full width under them, inside the strip. Then **Apply ↗** (full width) and **☆ Save**. The pane is already light grey on a phone, so the strip is white with a grey edge.

## 4. Fact boxes

One row of four white cards, 8 px radius, hairline border, directly under the header. Same four on every job in a region, never varying per posting.

- **EU view**: Seniority, Education, On-site · Hybrid · Remote, Language
- **US view**: Seniority, Education, On-site · Hybrid · Remote, Salary

The work-mode box is labelled **On-site · Hybrid · Remote** (middle dots, as on the 22 Nov design), on every city, US and EU. Its value stays one word: On-site, Hybrid, Remote, or Not specified.

Seniority's second line shows years only when the posting states them ("6+ years"); otherwise the second line is empty. Education's second line is the field ("CS or related") when stated. A missing value reads **Not specified** in muted text, same size as a value; every box has a 78 px minimum height so one-line and two-line boxes match.

Language (EU) has three states, and only one gets colour:
- **English**: stated or not mentioned (an unmentioned language in EU tech reads as English; never "Not specified").
- **English · German a plus**: German also appears as a chip under Nice to have, ticked if in the profile.
- **German required**: coral edge on the fact box. The one disqualifying fact, so the one with colour.

Full state matrix for all five boxes is on the *Fact box states* artboard. Where that artboard labels a box "Work mode", read **On-site · Hybrid · Remote**: this section wins.

## 5. Pane body, in order

1. **Summary** paragraph (ours, plain English, 2–3 sentences).
2. **WHAT YOU'LL DO**: 3 bullets.
3. **Skills box**: pale plum surface `#EDE3EF`, 8 px radius, 20 px padding, full pane width.
   - **REQUIRED** heading, then chips.
   - **NICE TO HAVE** heading, then chips.
   - No counts in the headings; the match box carries the fraction.
   - No explanatory line, no market percentages on chips.
   - Chips: 30 px, fully rounded, 8 px gap. A skill in the user's profile is filled plum with a ✓; a skill not in the profile is white with a hairline and a trailing +. With no profile, all chips are white and plain.
   - Nice-to-have list is capped at 6 visible; the rest sit behind an underlined text link **+N more** at the end of the row (not a chip). Click expands in place and the link becomes **Show less**. Nothing above the box moves.
4. **DESCRIPTION**: the posting text as scraped, two paragraphs visible, then **Read the rest ▾**. Meta line right-aligned: "Saved 30 Nov · via Google for Jobs".

Removed on purpose: the "What they're looking for" paragraph, the "In the [city] market" callout, the "Why N%" heading, and the "Add any of these to your profile" link. The term "must-haves" is not used anywhere.

## 6. Colour

Base: white ground; job pane surface warm off-white `#FAF7F4`; lines `#E8E3DE`; ink `#2C2C2A`; muted text `#5F5E5A`.

*Superseded 10 Dec 2026 (HIR-738):* the match pill's four plum bands (≥ 80 %, 60–79 %, 45–59 %, < 45 %). The pill is now a tiny near-black ring (§2); the colour list in docs/style.md is the one source for colours.

Below 30 % the pill reads "Low match" (quiet grey) and the match box "Low"; the 30 % line is one constant in the code, so it can move.

Peach `#F5C4B3` + coral `#D85A30`: New pill, the German-required fact box's edge, secondary buttons (peach fill, coral outline). Solid coral buttons are not used. Solid plum: primary action (Apply).

## 7. The profile sets the filters (decided 6 Dec; board "Profile sets the filters" on the wireframe canvas)

Everything the city page filters by starts from the profile. The city page shows those choices and lets you change them; it never edits the profile.

**The query row.** "Compare with…" is removed from the query row; picking the cities to compare moves inside the Compare cities tab. Its place holds the filters, so the row reads as one sentence: `AI Engineer ▾ in Berlin ▾ · Junior + Mid ▾ · English, German ▾ · More ▾`, then on the right "98 of 143 jobs · show all" and the "updated" time. The role defaults to the profile's role. The same row, same values, on Jobs, Skill demand and Compare; the old filter pills on Skill demand and Compare go. The tabs row loses "Advanced filters" (its posting-text search moves into More); it keeps search and Saved.

**Chips.**
- *Seniority* (multi-select: Junior, Mid, Senior, and "Not stated"): defaults to the profile's levels. Label shows the value ("Junior + Mid"), never just "Seniority".
- *Language*: defaults to the profile's languages ("English, German"). The rule: **if German is on the profile, jobs that require German are shown; if not, they are hidden.** No levels anywhere. The reader only recognises German as a required language today; other listed languages are kept and shown but hide nothing until the reader learns them.
- *More*: degree, production experience, time window, words in the posting. **Degree and production experience never hide jobs by default**, whatever the profile says; they are there for anyone who wants to narrow a visit.
- Filled plum = set from the profile. Each menu shows how many jobs each option keeps, applies at once (no Apply button), and has "Not saved to your profile" and "Reset to my profile".

**How long a change lasts** (Chandler, 13 Dec: "The site should 100% go back to what you were searching for and not the homepage when you return to the site."). Changes on the city page follow you to another city or tab, and they persist between visits: opening the site's main address (hiringradar.app, nothing after it) brings back your last search — city, role, tab, the Seniority, Language and More menus, the company-or-title search and the sort — instead of the home page. It is remembered in the browser and, signed in, in the account, so it follows you to another device; the newer search wins. A first visit, with nothing remembered, opens the home page; the logo always goes to the home page, and picking a city there works as before. A link opened and left as it was does not replace the last search; signing out clears it from the browser. Changing a filter never writes to the profile.

**Links.** A page address carries city, role and tab only, never filters or profile. Someone opening a shared link sees it filtered by their own profile (or unfiltered without one), never by their own remembered search.

**No profile.** Chips read "Any level", "Any language", "More", and the right side says "143 jobs · Add your profile to see only jobs that fit".

**Count.** The count row under the tabs says "98 jobs" when filtered (the "of 143" sits in the query row); a plain "143 open jobs" next to a filtered list is not allowed. The list hides no job as closed (HIR-788): at the default "Currently open" window it lists every job, open or not, so the count says "143 jobs"; the charts and Skill demand still count open jobs only.

**In the job.** Education box: the job's ask, then a line "You: Bachelor's, Journalism" in plum when the profile has a degree and the job names one (no colour for a mismatch: we can't judge fields). Language box unchanged.

## 7a. Profile drawer (decided 6 Dec)

One fixed width (440 px desktop; full screen on a phone) in every state; long content wraps and the drawer scrolls, it never widens.

**Order, top to bottom.**
1. Header "Your profile", line: "Saved in this browser. Sign in to keep it on every device." (until accounts are switched on: "Saved in this browser.")
2. **Upload your CV**: the one primary action, a pale-plum dashed box with a solid plum button on top and under it, in ink, "Automatically add your skills, languages, degree and experience. Saved in this browser only." The CV is read in the browser with plain matching: not uploaded, not sent to a model, not kept. After a CV is read, the box becomes one line: "CV read · 14 skills, 3 languages, a Bachelor's. Check them below. · Replace CV".
3. Divider "or add manually".
4. **1 · Role you're looking for** (dropdown). Never guessed from the CV.
5. **2 · Seniority**: Junior / Mid / Senior, pick all that fit. Never guessed from the CV. After a CV is read, these two are the only prompts in colour ("Your CV can't tell us this. Pick one.").
6. **3 · Skills**: one box. Your skills as filled plum chips with ✓ (every one shown, never "and N more"), then 4–6 suggested skills as outlined chips with +, then a dashed "+ Choose more" chip that opens search. A help line: "Filled: in your profile. Outlined: often asked in your role; tap to add." Skills from the CV carry a small mark until touched.
   - Suggestions: the most-asked skills for the role that the profile lacks, ranked by how often they appear in jobs alongside the skills already in the profile. On add, the skill joins your chips at the end with a brief highlight, and the suggestions refill (skills often asked together with the one just added come in, briefly with a dashed outline).
7. **4 · Languages**: a plain list of names, as on a CV (English, German, Spanish), each removable, "+ Add a language". No levels. From the CV: language names only; any level written next to them is ignored. "Professional German yes/no" is gone.
8. **5 · Degree**: level (None / bootcamp, Bachelor's, Master's, PhD) and field (free text, e.g. Journalism). From the CV when found.
9. **6 · Shipped to production?** Yes / No.
10. Footer: **Show my jobs** (solid plum; pale and inactive until role and seniority are set). Saves, closes, and lands on the city page you were on, sorted by Best match.

The profile button is removed from the home page header; the profile is opened from a city page.

**Old profiles.** A saved profile from before this change is converted once: single seniority becomes a one-item list; "professional German: yes" becomes languages [English, German], "no" becomes [English]; degree keeps its level with an empty field; production keeps yes/no.

## 8. States

- **No profile**: §2, §3 and §7 as above; chips plain; sort defaults to Newest. The page is fully usable without a profile.
- **Profile exists**: sort defaults to Best match.
- **Thin market** (< 3 postings for a skill): the Market tab names the threshold and offers the nearest city with enough data.
- **Stale feed** (> 24 h): badge next to the count, "Feed delayed — counts may lag".
- **Posting unreadable**: skills box says "We couldn't read skills from this posting", description still shows, Apply still works.

## 8a. Sort

- **Age sections** (Newest only): the list is split by when the job was first posted — **This week** (the last 7 days), **This month** (8 to 30 days ago), **Older** (more than 30 days ago) — and each section is in the sort's order. Headers all look the same: the name in grey capitals with the count right after it, "THIS WEEK · 3 jobs". The count appears only once the whole section is loaded (every job in it is on the page: the list has reached a later section, or holds all the jobs); until then the header is the name alone, because a count of the first page would read "THIS WEEK · 20 jobs" over a week of 60 (HIR-885). A section with no jobs is left out. **Older** starts open, its header a button "OLDER · 5 jobs … Hide ▴" (the count, again, once the section is loaded) that folds it (then "Show ▾") (HIR-756, Chandler, 10 Dec: replaces "folded unless the list is thin"). The fold holds while the visitor moves between jobs. The pane opens on the list's first row. No note under the list (HIR-741, Chandler, 10 Dec).
- **Count row**: "13 jobs [Best match ▾] based on your filters" — the sort right beside the count; "based on your filters" in small grey text, only while a filter is on (HIR-741).
- **Best match** (default with a profile): the number on the match pill, descending; ties broken by newest first. No short-list discount: a posting covered 2 of 2 is 100% and sorts with the other 100s (HIR-741; replaces the 4 Dec rule). No exceptions for flagged rows (German required, production experience, seniority mismatch): a flagged 93 % sits above an unflagged 73 %; the opened job's fact boxes do the marking. Jobs with no match pill (no overlap, or unreadable) go last, newest first. One list across all ages, no age sections: the row's own age line says how old a job is (HIR-662). No job is left out for not being seen listed lately (HIR-788 drops HIR-569's one-week rule): ties go newest first.
- **Newest** (default without a profile): posted date descending.
- Sort label is the plain name, "Best match" or "Newest". No window in the label ("last 30 days" is dropped: with a daily poll the feed is the window, and "updated 5 h ago" in the header already says how fresh it is).

## 9. Market tab

Full-width explorer, on its own tab.

- Header line: "Berlin · AI Engineer · you have 10 of the top 15 skills". Filter chips right: Required only (on by default) · Any seniority · Any German · More filters.
- Chart: 15 ranked bars, "Show 15 more" below. Bar = share of jobs listing the skill as required; count and % at the right. Plum `#5E3A66` for skills in the profile, pale plum `#C4A8C8` for not yet. Legend under the chart.
- Bars are multi-select. Any selection raises a plum band above the chart: "Jobs requiring [LLMs ✕] [RAG ✕] · 41 of 158 · Show 41 jobs →". The button opens the Jobs tab with that filter applied.
- Right column, sticky: **"Jobs requiring X also require"** (lift). Updates on selection; skills already selected drop out; clicking a row adds that skill to the selection. With nothing selected it shows the top skill as an example and says so.
- Below it: **Your gaps, ranked by demand**: the five most-asked skills not in the profile, with % and job count, and the "add to profile" link.
- No profile: bars all plum, no gaps panel, header reads "Berlin · AI Engineer · 158 jobs".

## 10. Not decided — do not build from this spec

- The rest of the filter bar (work mode, salary, education, production experience as dropdowns with counts). Shown on the artboards as a sketch only.
- A "Have all required" filter. Sketched, then parked.
- Event instrumentation (bar click, outbound click, profile add, job viewed). Wanted before launch; not specified here.
- How production experience is shown inside a job. Not designed yet.
- An opt-in "Read my CV with AI". After launch; needs a privacy notice.

## Changelog

- 2026-12-02: first draft from the morning's wireframe session.
- 2026-12-02: §8a sort rules added (match desc, tie newest; no flag exceptions; window dropped from the label).
- 2026-12-02: moved to project root; the `claude/` copy is retired.
- 2026-12-03: approved. §0 page structure (Jobs · Market · Compare tabs, strip replaces chart), §10 Market tab, EU/US split, Language states, fact-box heights.
- 2026-12-04: §2, §3, §6 — match pill and match box always a percentage (no "1/3" counts), "Low match" / "Low" below 30 %; every row age relative, never a calendar date (HIR-626).
- 2026-12-04: the pill prints the plain share (2 of 2 = 100%); the short-list discount stays in the sort only (Chandler).
- 2026-12-04: no "?%" in the match box: no required skills → "Low"; not read yet → "…"; no profile → "Your match" (Chandler).
- 2026-12-04: §4 — the work-mode fact box is labelled "On-site · Hybrid · Remote" instead of "Work mode"; the value under it is unchanged (HIR-631, Chandler).
- 2026-12-04: §0, §1 — the block above the job list is two rows (tabs + search + Saved; count + sort + skills line); the strip, the count row and the Connect banner are gone; the Market tab is renamed Skill demand (HIR-627).
- 2026-12-07: §2 rewritten — a row is title, company · age (match pill at its end), one line of summary; no tags, no row salary, no "Not specified" in the list; no profile gets one CV card at the top instead of a pill per row. Replaces the four fixed slots with a missing value named. §0, §4, §6, §8a follow (HIR-694, Chandler).
- 2026-12-07: §2 — US rows show the posting's stated salary again, between company and age ("OpenAI · $180k–220k · 2 days ago"); nothing when none is stated; EU rows unchanged; on a narrow line only the company name shortens. §0 follows (HIR-695, Chandler).
- 2026-12-07: §2, §3 — no card above the job list, with or without a profile; without one, the opened job's match box is the one CV invitation: "YOUR MATCH" over a plum "Upload your CV" button that opens the drawer at the CV upload, in the site font. §4 as written: a German-required job's Language box reads "German required" (HIR-698, Chandler).
- 2026-12-08: §2, §3 — without a profile, the opened job's match box is the scored plum box exactly, with the white link "Create a profile to see your match" in place of the percentage; it opens the profile drawer at its top. No pale box, no "Upload your CV" button. §0: the count row's "Add a profile to see how you match" link is removed; the query row's link stays (HIR-710, Chandler).
- 2026-12-09: §3 — the match box becomes a ring: near-black arc filled to the match on a light grey track, the percentage and "MATCH" inside, "N of M skills" under it. Without a profile, the same ring greyed out with "?", "This job asks for N skills" and a plum "See how you match" button; the button and the ring open the profile drawer at its top. On a phone the ring sits in a strip under the title. The apply button reads "Apply ↗" (HIR-737, Chandler).
- 2026-12-10: §8a — Older starts open; it folds only on Hide (HIR-756).
- 2026-12-13: §0, §2, §3, §8a — the job list hides no job as closed: at "Currently open" it lists every job, no "Closed" on its rows (only in Saved and Archived), Best match drops the one-week rule; every visitor can archive, signed in or not; the opened job's Archive turns into Archived and undoes when tapped (HIR-788, Chandler).
- 2026-12-10: §0, §2, §3 — signed in, a job can be archived from its row and from the opened job: it leaves the list and the count, Undo brings it back, "Archived · N" beside Saved lists and restores archived jobs; never both saved and archived (HIR-740, Chandler).
- 2026-12-10: §2, §8a — age sections This week · This month · Older (Older folded unless the two above hold fewer than 5); Best match sorts by the pill's number, the short-list discount is gone; "based on your filters" beside the sort while a filter is on; the note under the list is removed (HIR-741, Chandler).
- 2026-12-10: §2, §6 — the row's match pill becomes an 18 px near-black ring with the words beside it, "Low match" in quiet grey; the four plum bands go (HIR-738, Chandler picked the mini ring).
- 2026-12-13: §7 — filters now persist between visits: the main address opens the visitor's last search (city, role, tab, menus, company-or-title search, sort) instead of the home page, kept in the browser and the account; first visits, the logo and shared links unchanged; the menus' "This visit only" reads "Not saved to your profile". Reverses "visit-only changes" of 6 Dec (HIR-793, Chandler).
- 2026-12-15: §8a — Best match drops the age sections and is one list in match order across all ages; Newest keeps This week · This month · Older. Partly replaces the 10 Dec HIR-741 entry (HIR-662).
- 2026-12-06: §7 rewritten (the profile sets the filters; query row carries Seniority, Language, More; "Compare with…" removed; visit-only changes; German rule; degree and production never filter by default; links carry no filters). New §7a profile drawer (CV first, order, one skills box with suggestions, languages by name, degree with field, production Yes/No, fixed width). Profile button off the home page.
- 2026-12-18: §8a — an age section's header shows its count only once the whole section is loaded; before that, the name alone. Writes down what HIR-885 built (HIR-1109).

# Hiring Radar — Product & UI Feature Map

Shared plain-language vocabulary between humans and agents for Hiring Radar's web UI. Every route, screen, drawer, and flow below maps directly to the live React code in `web/src/` (no client-side router library — `web/src/routes.js` parses and serializes `window.location.pathname`).

---

## Routes & Views

| View | URL Pattern | Primary Component(s) | What the User Sees |
| --- | --- | --- | --- |
| **Home** | `/` | `web/src/App.jsx`, `web/src/HomeHero.jsx`, `web/src/QueryBar.jsx` | Full-bleed hero with tagline (*"Find the right job based on your skills."*), daily EU/US refresh subheader, **"Role [family] in [city]"** pickers, and **"Find jobs →"** CTA. Returning visitors on bare `/` restore their remembered search via `web/src/lastSearch.js`. *(Legacy `web/src/HomeGrid.jsx` remains in the repo but is not rendered on `/`.)* |
| **City — Jobs** | `/:place`, `/:place/:family` (e.g. `/berlin`, `/berlin/ai-engineer`, `/all-germany/data-scientist`) | `web/src/App.jsx`, `web/src/QueryBar.jsx`, `web/src/QueryFilters.jsx`, `web/src/MarketTab.jsx`, `web/src/JobList.jsx`, `web/src/RisingSkills.jsx` | Sticky query bar (`[family] in [city]` + Seniority, Language, More filters + job count), view tabs (**Jobs**, **Skill demand**, **Compare cities**) with search box and **Saved / Archived** toggles, two-pane job list + detail pane, and **What's rising** below. |
| **City — Open Job** | `/:place/jobs/:id`, `/:place/:family/jobs/:id` | `web/src/JobList.jsx` | Same city view with job `:id` open in the right-hand detail pane (replaces the list on mobile). Detail pane shows match box, **Apply** / **Save** / **Archive**, four fact boxes (Salary on US jobs, Language on EU jobs), summary, required/nice-to-have skill chips, and posting text. |
| **City — Skill Demand ("Market")** | `/:place/market`, `/:place/:family/market` | `web/src/MarketTab.jsx`, `web/src/SkillChart.jsx`, `web/src/RelatedSkills.jsx` | Interactive horizontal bar chart of skill demand with **Required only** toggle, clickable bars that build a skill selection band (**"Show N jobs →"**), **Related skills** sidebar, and **Your gaps, ranked by demand** (`GapsPanel`) when a profile is set. |
| **Compare Cities** | `/compare/:slug1+:slug2[+:slug3]` (e.g. `/compare/berlin+san-francisco`) | `web/src/QueryBar.jsx`, `web/src/CompareChart.jsx`, `web/src/CityFit.jsx`, `web/src/RelatedSkills.jsx`, `web/src/JobList.jsx` | Multi-city token bar (`CompareCities`, 2–3 cities, excluding `all-germany`), grouped skill-demand chart, per-city profile fit (`CityFit`), related skills, and combined job list. |
| **Standalone Job Page** | `/jobs/:id` | `web/src/JobPage.jsx`, `web/src/JobList.jsx` | Shareable permalink for one stored posting (`Detail`), with **← All jobs** returning to the previous market. |
| **Connect your AI** | `/connect` | `web/src/ConnectClaude.jsx` | Header **Connect your AI** pill target. One-click **Add to Claude** install link plus copyable `https://hiringradar.app/mcp` setup steps for ChatGPT, Claude, Gemini, and Grok. |
| **Account** | `/account` | `web/src/Account.jsx` | Visible when accounts are enabled. Shows email, sign-in methods, **Download my data** (`/api/me/export`), **Sign out**, **Sign out on all devices**, and `DELETE`-confirmed **Delete my account**. |
| **About the Data** | `/about-the-data` | `web/src/AboutData.jsx` | Plain-language explanation of job sources, LLM skill extraction, match percentage rules, and browser-local profile storage. |

### Drawers & Error Resilience
- **Profile Drawer** (`web/src/ProfileDrawer.jsx`, `web/src/Drawer.jsx`): Opened via header **"Add your profile"** / **"N skills in your profile"** button (on non-home views) or **"Upload your CV"** inside a job pane. Supports client-side PDF/DOCX CV reading, role, seniority, languages, degree, production experience, skill search/suggestions, and **"Show my jobs"**.
- **Sign-in Drawer** (`web/src/Account.jsx`, `web/src/Drawer.jsx`): Opened via header **"Sign in"** when accounts are enabled; offers Google, GitHub, and emailed magic link.
- **Panel Error Boundaries** (`web/src/Panel.jsx`): Wraps every major view, chart, list, and drawer so a render error degrades to an isolated `role="alert"` notice instead of blanking the page.

---

## Core User Flows

1. **Browse Jobs by City & Role Family**
   - **Action**: Visit `/`, pick a job family (default `AI Engineer`) and city (default `Berlin`), click **"Find jobs →"**.
   - **Expected state**: URL updates to `/:place/:family` (e.g. `/berlin/ai-engineer`); query bar shows active family/city and job count; Jobs tab is `aria-current="page"`; job list renders rows and **What's rising** renders below.

2. **Open a Job in the Detail Pane (or Permalink)**
   - **Action**: Click a job row in the list (or navigate with `j`/`k` + `Enter`).
   - **Expected state**: URL updates to `/:place/:family/jobs/:id`; right-hand pane displays title, company, fact boxes, required/nice-to-have skill chips, and posting text. Clicking the permalink opens `/jobs/:id` via `web/src/JobPage.jsx`.

3. **Filter & Search Jobs**
   - **Action**: Type a company/title term in the Jobs tab search box, open **Seniority** / **Language** / **More** menus in `web/src/QueryFilters.jsx` (including **"Words in the posting"**), or select skills from the chart / add-skill chip.
   - **Expected state**: `/api/jobs` and `/api/jobs/counts` refetch with updated query params; visible job rows and job count update; active filter chips appear and can be cleared individually or via reset.

4. **Upload a CV or Edit Profile**
   - **Action**: From a city view, click **"Add your profile"** in the header (or **"Upload your CV"** in a job pane), upload a PDF/DOCX or pick role, seniority, and skills, then click **"Show my jobs"**.
   - **Expected state**: Profile saves to browser storage (and account if signed in); drawer closes; Jobs tab sorts by **Best match**, rows show match percentages, and `FitLine` / `GapsPanel` summarize coverage of the city's top 15 skills.

5. **Explore Skill Demand, Related Skills & What's Rising**
   - **Action**: Click the **Skill demand** tab (`/:place/:family/market`), toggle **Required only**, or click a skill bar.
   - **Expected state**: `SkillChart` renders ranked skill bars; clicking a bar opens `SelectionBand` with **"Show N jobs →"** and updates `RelatedSkills` for that skill. On the Jobs tab, `RisingSkills` shows 4-week rising/falling demand when enough history exists.

6. **Compare Cities**
   - **Action**: Click **Compare cities** tab from a city page, or navigate to `/compare/berlin+munich`.
   - **Expected state**: `CompareCities` displays removable city tokens and `+ add` (up to 3); `CompareChart` plots side-by-side skill shares; removing down to 1 city returns to that city's page.

7. **Save & Archive Jobs**
   - **Action**: Click **Save** or **Archive** on a job row or in the detail pane; toggle **Saved** or **Archived** in the tab toolbar.
   - **Expected state**: Saved/archived IDs persist locally (and sync when signed in); archived jobs leave the main feed with an Undo toast and remain restorable in the Archived view.

8. **Account, Connect your AI & About the Data**
   - **Action**: Click **Connect your AI** (`/connect`), **About the data** (`/about-the-data`), or **Sign in** / **Account** (`/account`).
   - **Expected state**: Each standalone page renders over the current market; **← Back** returns to the market the user came from without losing context.

---

## Runtime UI Verification

Run the offline Playwright UI verification suite from `web/`:

```bash
cd web && npm run verify:ui
```

What `verify:ui` does (`vite build && playwright test -c playwright.verify.config.js`):
1. Builds the production frontend bundle into `web/dist/`.
2. Launches headless Chromium via `web/playwright.verify.config.js` and serves `web/dist/` on `http://radar.test` with deterministic offline fixture API responses (`web/e2e/verify-ui.spec.js`) — **no live production secrets or backend server required**.
3. Exercises core feature-map flows: Home → City Jobs list, search filtering, opening a job detail pane, Skill demand (Market) tab, Compare cities, Profile drawer, Connect your AI, and About the data.
4. Asserts **zero uncaught `pageerror` exceptions**, **zero `console.error` messages**, and **zero tripped `Panel.jsx` error boundaries**.
5. Saves verification screenshots to `web/verify-out/` (gitignored). To use a specific Chrome/Chromium binary, set `VERIFY_CHROME=/path/to/chrome`.

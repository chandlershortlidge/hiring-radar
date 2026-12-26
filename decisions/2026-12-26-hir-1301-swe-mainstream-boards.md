## 2026-12-26 — Add 24 mainstream non-AI company boards to balance SWE employer skew (HIR-1301)

Chandler, 26 Dec 2026: "Go ahead and add the 24 verified mainstream non-AI company boards
now so we start collecting balanced SWE history immediately (and log the board-balancing
rationale in `DECISIONS.md`)." *(Per HIR-305, new decision entries live as individual
files in `decisions/` rather than editing `DECISIONS.md` directly.)*

**Why.** Because `software-engineer` incubates with `finds_boards=False`, it inherits the
ATS boards discovered for the AI tracks. Our 2026-12-25 employer-skew audit (HIR-1300)
showed that only Berlin cleared the `top-3 employer share <= 20%` launch gate (11.0% SWE);
every other hub was concentrated in a handful of AI labs and AI-adjacent boards (New York
at 34.3% SWE led by Anthropic/OpenAI/Ramp; San Francisco 63.5%; Seattle 87.8%; London
51.4%; Amsterdam 86.4%; Munich 50.0%). Adding mainstream enterprise SaaS, fintech, dev
tools, and consumer/marketplace boards builds a representative SWE corpus from Day 1 so
skewed hubs can clear the `<= 20%` gate before public launch.

**Decision.**

- Added 24 live-verified non-AI company boards to `config/feeds.json` spanning Enterprise
  SaaS / Cloud / Dev Tools (11: Datadog, MongoDB, GitLab, Notion, Sentry, Vanta, Linear,
  Vercel, Okta, Klaviyo, Samsara), Fintech & Payments (7: Stripe, Adyen, Affirm, Coinbase,
  Gusto, Robinhood, Mercury), and Consumer / Media / Marketplace (6: Reddit, Discord,
  Airbnb, Fanatics, Pinterest, Squarespace).
- Every board was dry-polled through `app.sources.registry.fetch` and `app.ingest.ingest`
  before adding; together they yield ~196 immediate SWE postings (€0 model spend under
  `READ_LATER`) and ~114 AI postings (~€0.57 one-time extraction, ~€0.05/day ongoing)
  across 13 live places.
- Six tokens from the initial unverified proposal were corrected or swapped after the live
  dry poll showed they would collect zero jobs today:
  - `ashby:mercury` (0 postings) → `greenhouse:mercury` (7 SWE, 5 AI)
  - `ashby:confluent` (0 postings) → `greenhouse:vercel` (13 SWE, 5 AI)
  - `ashby:Deel` (HTTP 404) → `greenhouse:klaviyo` (9 SWE, 13 AI)
  - `greenhouse:cloudflare` (542 postings, all `"Hybrid"` location → 0 kept) → `greenhouse:okta` (14 SWE, 2 AI)
  - `greenhouse:contentful` (0 engineering postings) → `greenhouse:samsara` (3 SWE, 5 AI)
  - `lever:spotify` (already paused in `config/feeds.json`, 0 postings) and `greenhouse:n26` (0 engineering postings) → `greenhouse:pinterest` (15 SWE, 22 AI) and `greenhouse:squarespace` (6 SWE, 0 AI).

**To undo:** remove the 24 appended board entries from `config/feeds.json` (and the
regression test in `tests/test_software_engineer.py`).

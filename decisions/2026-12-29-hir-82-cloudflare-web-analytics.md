## 2026-12-29 — Use Cloudflare Web Analytics for launch (HIR-82)

- **Decision (Chandler, chat, 29 Dec 2026):** "Use Cloudflare Web Analytics (free, cookieless, already proxied)."
- **Why:** `hiringradar.app` already routes through Cloudflare's proxy (`decisions/2026-12-24-hir-471-cloudflare-proxy-and-trusted-client-ip.md`). Cloudflare Web Analytics is free, requires no cookie banner, and satisfies `HIR-82`'s privacy-friendly usage-numbers requirement without adding Plausible or Umami infrastructure.
- **Follow-up when toggled on in Cloudflare:** Update `app/legal/datenschutz.html` (both German and English sections — replace the "no analytics tools" statement with a concise disclosure of cookieless Cloudflare Web Analytics, update the `Stand:` / `As of` date, and update `tests/test_legal_pages.py` to match). Left unchanged in this commit because Cloudflare Web Analytics has not been enabled yet in the Cloudflare dashboard.
- **Undo:** Disable Web Analytics in the Cloudflare dashboard.

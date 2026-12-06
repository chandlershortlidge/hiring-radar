## 2026-12-06 — Optional accounts: the server may now store an email, a profile and saved jobs per person (HIR-560)

Until now the site never knew who a visitor was. The profile (role, seniority, German,
degree, production experience, skills) and the saved jobs lived only in the visitor's
browser, and the site said so: "Stays in this browser… nothing is scored or uploaded"
(the profile panel) and "the server never learns which jobs are saved" (HIR-99). The CV
decision of 2026-11-01 (HIR-14) leaned on that promise.

**Decision.** Chandler, in chat on 2 Dec 2026: "we are going to need to add user profiles
before we launch". The plan he approved is on HIR-559. From now on:

- **Accounts are optional.** Everything works signed out, exactly as today. Signed out,
  the profile and saved jobs stay in the browser and the server learns nothing.
- **Signed in, the server stores, per account:** the email address, how the person signs
  in (Google, an emailed link, or both), their sessions, their profile in the same shape
  the browser keeps today, and their saved jobs.
- **Deleting an account deletes everything that belongs to it at once** — profile, saved
  jobs, sessions, sign-in methods and any unused sign-in link. The database does this
  itself, so no later code can forget a table.
- **The CV is still read in the browser and never uploaded.** Only the skills it produces
  are saved, as before. The HIR-14 decision stands for the CV itself.

**Defaults taken with it (HIR-559; Chandler can override any):**

- Sign-in with Google or a one-time link sent by email. No passwords. GitHub is a later,
  one-ticket addition.
- A session is a secure, HTTP-only cookie, kept in the database, valid 30 days. The cookie
  holds a random token; the database keeps only its hash, so a copy of the database cannot
  be used to sign in as anyone. The same holds for emailed sign-in links, which expire after
  15 minutes and work once.
- Emails are sent through Resend's free tier (3,000 a month, €0): no new recurring cost.
- The data stays on the existing server in Frankfurt. Nightly backups now contain email
  addresses; the privacy policy will say so and how long backups are kept (HIR-559 step 5).
- Only that one necessary cookie, so no cookie banner.

**Supersedes** the rule that the profile and saved jobs live only in the browser and that
the server never learns who the visitor is (web/src/profile.js, web/src/saved.js, HIR-99,
and the "stays in this browser" wording in the profile panel). It still holds for a visitor
who does not sign in. The wording on the site changes with the account pages (HIR-559
steps 3–4), not here.

**What this ticket adds.** Only the tables (migration 039) and the data-rule checks for
them. No page, no endpoint, no change anyone can see yet.

**How to undo.** Before any account exists: revert the HIR-560 commits and run the undo
statements at the top of migration 039 on the server (they drop the six tables and the
bookkeeping row). Once accounts hold data, undoing this deletes people's saved profiles,
which is Chandler's call.

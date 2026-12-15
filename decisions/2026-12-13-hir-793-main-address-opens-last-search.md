## 2026-12-13 — the main address opens the visitor's last search, not the home page (HIR-793)

Chandler, 13 Dec: "The site should 100% go back to what you were searching for and not the
homepage when you return to the site." This reverses two earlier calls: HIR-595 (3 Dec, "/"
always opens the home page) and the "visit-only" filters of the city page spec §7 (6 Dec).

- Opening hiringradar.app with nothing after the address brings back the last search: city
  or comparison, role, tab, the Seniority / Language / More menus, the company-or-title
  search and the job list's sort. The address bar then shows that page's own address.
- Remembered in the browser, and in the account when signed in; between the two the newer
  search wins, so it follows the visitor to another device.
- First visit (nothing remembered): the home page. The logo still goes home.
- A link to a page opens exactly that page, filtered by the receiver's profile, never by
  their remembered search. A link opened and left as it was does not become the last search.
- Not part of a search: the open job, the skills selected on the chart, "Required only".
- Signing out clears the last search from the browser, like the profile and saved jobs.

To undo: restore the HIR-595 behaviour in `web/src/App.jsx` (drop the `restored` start);
the account's copy (migration 046) can stay, unread.

## 2026-11-27 — every deploy applies the web server's config, keeping the server's password hash (HIR-473)

Decided by the senior agent on 27 Nov as a recommendation Chandler would only approve
(recorded on the ticket under "Decided for you"); built 17 Dec.

**What changes.** A merge that changes `deploy/Caddyfile` is live after its deploy. The
deploy runs `deploy/install-caddyfile.sh`, which takes the user name and bcrypt hash from
the server's `/etc/caddy/Caddyfile`, puts them in place of the placeholder in the committed
file, and installs the result only after `caddy validate` accepts it. The server's previous
copy is kept as `/etc/caddy/Caddyfile.before-deploy`. After the app is back, the deploy asks
Caddy on the VM: `/admin` must answer 401 and `/mcp` must not. If not, or if Caddy will not
reload, the previous copy goes back and the deploy is red.

**What it supersedes.** The 1 Nov rule (HIR-74) that a deploy never touches the web
server's config because the server's copy holds the password hash, and the 25 Nov line
that a Caddyfile change is applied by hand after its deploy. The hash still never enters
the repo; that half of the 1 Nov reason stands. The other half of the same rule, for the
systemd units, was already reversed by HIR-310.

**Why.** Three changes in ten days (the MCP server, the admin login, the move to
hiringradar.app) each needed someone to apply the file on the server by hand, a step that
is easy to forget. The by-hand recipe already did validate, back up and check the
password; the deploy now does the same steps every time.

**Consequences.**
- A change of address is two merges: add the new name next to the old one, then, after that
  deploy, remove or redirect the old one, so the uptime check (which reads one address) stays
  green across each.
- A rollback to a commit from before 4 Dec (`cdf4a4ac`) leaves the config as the newer commit
  set it (the same limit HIR-310 has for the units).

**Undo.** Remove the `→ web server config` and `→ web server check` steps from
`deploy/remote-deploy.sh`; on the server, `bash deploy/install-caddyfile.sh --restore` puts
the previous config back.

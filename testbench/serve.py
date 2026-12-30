"""Start the bench site: a fresh database from the bench's postings, the real app, the real
web server config, accounts switched on and a fake email box.

    uv run python -m testbench.serve --dir /tmp/hr-bench          # then open http://127.0.0.1:8010

Does, in this order:
  1. builds the database (testbench/build.py, in a process of its own, so nothing it swaps
     out is still swapped in the server);
  2. starts the app exactly as the live server builds it (`app.api.create_app`), on a
     private port, with accounts on and every email "sent" into a list instead of out;
  3. starts Caddy in front of it with the live site's own rules (deploy/Caddyfile's main
     block: what is open, what asks for the password), changed in three places only: the
     address (this machine), the app's port, and the password (the bench's own);
  4. writes <dir>/bench.json, which tells the browser suite where everything is.
Stops both when it is stopped. Needs `caddy` on the PATH (CI installs it; on a Mac
`brew install caddy`) and a built site (web/dist; `npm run bench` builds it first).

Does NOT: use the live site, the real database, a real model, a real mail service or any
key. Keys that happen to be in the environment are blanked before the app is imported.

The fake email box: GET /__bench/mail lists what was sent ({to, subject, text}), newest
last; DELETE /__bench/mail empties it. Both exist only in this process, never in app/.

Invariant: the app is told its public address is the web server's, so sign-in links and
the "request must come from the site" check behave as on the live site.
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CADDYFILE = ROOT / "deploy" / "Caddyfile"
ADMIN_USER = "chandler"  # the name deploy/Caddyfile asks for
ADMIN_PASSWORD = "bench-admin-password"  # for the bench's own web server only
MAIL_PATH = "/__bench/mail"
EXPIRE_LINKS_PATH = "/__bench/expire-links"
# Keys the app or its helpers would read. Blank, not removed: a variable that is set, even
# to nothing, is never filled from a developer's `.env` (app/env.py).
BLANKED = (
    "LANGSMITH_API_KEY",
    "SENTRY_DSN",
    "SENTRY_HOOK_SECRET",
    "GITHUB_DISPATCH_TOKEN",
    "RESEND_API_KEY",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GITHUB_CLIENT_ID",
    "GITHUB_CLIENT_SECRET",
    "JSEARCH_API_KEY",
    "BRAVE_API_KEY",
    "OPENAI_API_KEY",
    "INDEXNOW_KEY",
)


class BenchServeError(RuntimeError):
    pass


def bench_caddyfile(source: str, public_port: int, app_port: int, password_hash: str) -> str:
    """The live site's main block (the first in deploy/Caddyfile), for this machine. Pure.
    Everything that decides what is open and what asks for the password is kept as it is."""
    start = source.find("hiringradar.app {")
    if start == -1:
        raise BenchServeError("deploy/Caddyfile: no block for the site's main address")
    depth, end = 0, None
    for i in range(start, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        raise BenchServeError("deploy/Caddyfile: the main site block does not close")
    block = source[start:end]
    for needed in ("127.0.0.1:8000", "REPLACE_WITH_BCRYPT_HASH"):
        if needed not in block:
            raise BenchServeError(f"deploy/Caddyfile: expected {needed!r} in the main site block")
    block = block.replace("hiringradar.app {", f"http://127.0.0.1:{public_port} {{", 1)
    block = block.replace("127.0.0.1:8000", f"127.0.0.1:{app_port}")
    block = block.replace("REPLACE_WITH_BCRYPT_HASH", password_hash)
    block = block.replace("/opt/hiring-radar/app/web/dist", f'"{ROOT / "web" / "dist"}"')
    # A deploy's "wait up to 30s for the app to come back" would only slow a failing bench.
    block = re.sub(r"lb_try_duration \d+s", "lb_try_duration 2s", block)
    return "{\n\tadmin off\n\tauto_https off\n}\n\n" + block + "\n"


class Mailbox:
    """Stands in for the mail service: keeps every email the app sends."""

    def __init__(self):
        self._lock = threading.Lock()
        self._mail: list[dict] = []

    def send(self, to: str, subject: str, text: str) -> None:
        with self._lock:
            self._mail.append({"to": to, "subject": subject, "text": text})

    def all(self) -> list[dict]:
        with self._lock:
            return list(self._mail)

    def clear(self) -> None:
        with self._lock:
            self._mail.clear()


def bench_app(db_path: Path, site: str, mailbox: Mailbox):
    """The app as the live server builds it, with accounts on and the fake email box."""
    os.environ["HIRING_RADAR_DB"] = str(db_path)
    os.environ["ANTHROPIC_API_KEY"] = "bench-not-a-real-key"
    os.environ["HIRING_RADAR_HASH_SECRET"] = "bench-only-hash-secret"
    for key in BLANKED:
        os.environ[key] = ""
    import sqlite3

    from app import accounts
    from app.api import create_app

    app = create_app(
        db_path=db_path,
        account_settings=accounts.Settings(
            enabled=True,
            site=site,
            # Bench-only identifiers so the Google and GitHub buttons appear and redirect
            # to their real authorize URLs; the browser suite stops at the redirect and
            # never contacts Google or GitHub (HIR-1008).
            google_client_id="bench-google-client-id",
            google_client_secret="bench-google-client-secret",
            github_client_id="bench-github-client-id",
            github_client_secret="bench-github-client-secret",
        ),
        mailer=mailbox.send,
        # Playwright runs 140+ browser tests in parallel from 127.0.0.1 (HIR-1265).
        api_rate_burst=0,
    )

    # Registered after create_app, so the site's catch-all page route would answer first:
    # put them at the front of the route list instead.
    def get_mail():
        return mailbox.all()

    def delete_mail():
        mailbox.clear()
        return {"cleared": True}

    def expire_links():
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "UPDATE login_token SET created_at = '2000-01-01T00:00:00Z',"
                " expires_at = '2000-01-01T00:15:00Z'"
            )
            conn.commit()
        return {"expired": True}

    app.add_api_route(MAIL_PATH, get_mail, methods=["GET"], include_in_schema=False)
    app.add_api_route(MAIL_PATH, delete_mail, methods=["DELETE"], include_in_schema=False)
    app.add_api_route(EXPIRE_LINKS_PATH, expire_links, methods=["POST"], include_in_schema=False)
    added = app.router.routes[-3:]
    del app.router.routes[-3:]
    app.router.routes[0:0] = added
    return app


def _hash_password(caddy: str, password: str) -> str:
    out = subprocess.run(
        [caddy, "hash-password", "--plaintext", password],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def serve(directory: Path, public_port: int, app_port: int, rebuild: bool = True) -> None:
    import uvicorn

    caddy = shutil.which("caddy")
    if caddy is None:
        raise BenchServeError(
            "caddy is not installed: the bench runs the site behind its real web server config"
            " (brew install caddy / apt-get install caddy)"
        )
    if not (ROOT / "web" / "dist" / "index.html").exists():
        raise BenchServeError("web/dist is missing: run `npm run build` in web/ first")
    directory.mkdir(parents=True, exist_ok=True)
    db_path, manifest_path = directory / "bench.db", directory / "manifest.json"
    if rebuild or not db_path.exists():
        built = subprocess.run(
            [sys.executable, "-m", "testbench.build", "--db", db_path, "--manifest", manifest_path],
            cwd=ROOT,
            stdout=(directory / "build.log").open("w"),
            stderr=subprocess.STDOUT,
        )
        if built.returncode != 0:
            tail = (directory / "build.log").read_text()[-3000:]
            raise BenchServeError(f"the bench database did not build:\n{tail}")

    site, app_url = f"http://127.0.0.1:{public_port}", f"http://127.0.0.1:{app_port}"
    app = bench_app(db_path, site, Mailbox())
    from app.admin import MCP_PAGE as admin_mcp_page

    caddyfile = directory / "Caddyfile"
    caddyfile.write_text(
        bench_caddyfile(
            CADDYFILE.read_text(), public_port, app_port, _hash_password(caddy, ADMIN_PASSWORD)
        )
    )
    (directory / "bench.json").write_text(
        json.dumps(
            {
                "site": site,
                "app": app_url,
                "manifest": str(manifest_path),
                "database": str(db_path),
                "mail": f"{site}{MAIL_PATH}",
                # The pages' addresses are given here, not written in the browser suite:
                # nothing under web/ names the admin page (tests/test_admin.py).
                "admin": {
                    "username": ADMIN_USER,
                    "password": ADMIN_PASSWORD,
                    "pages": ["/admin", admin_mcp_page],
                },
            },
            indent=2,
        )
        + "\n"
    )
    web = subprocess.Popen(
        [caddy, "run", "--config", str(caddyfile), "--adapter", "caddyfile"],
        stdout=(directory / "caddy.log").open("w"),
        stderr=subprocess.STDOUT,
    )
    # Playwright stops its web server with SIGTERM; uvicorn turns it into a clean exit.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        print(f"bench site on {site} (app on {app_url}, files in {directory})", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=app_port, log_level="warning")
    except KeyboardInterrupt:
        pass
    finally:
        web.terminate()
        try:
            web.wait(timeout=10)
        except subprocess.TimeoutExpired:
            web.kill()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", type=Path, default=Path("/tmp/hr-bench"), help="scratch folder")
    ap.add_argument("--port", type=int, default=8010, help="the site's port (the web server)")
    ap.add_argument("--app-port", type=int, default=8011, help="the app's own port, behind it")
    ap.add_argument("--keep", action="store_true", help="reuse the database already in --dir")
    args = ap.parse_args(argv)
    try:
        serve(args.dir, args.port, args.app_port, rebuild=not args.keep)
    except BenchServeError as e:
        sys.exit(f"bench: {e}")


if __name__ == "__main__":
    main()

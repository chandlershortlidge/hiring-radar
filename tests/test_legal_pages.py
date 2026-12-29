"""The privacy notice and the Impressum (HIR-476): served at /datenschutz and /impressum,
linked from every page's footer, and true about what the site does.

The text itself is legal text Chandler approved; these tests pin the parts that must stay in
step with the code and the server's settings, so a change to one without the other fails
here: every outside service the site sends data to is named, and every promised deletion
period is the one the server is set to.
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from tests.test_api import TAX

ROOT = Path(__file__).resolve().parent.parent
PRIVACY = (ROOT / "app" / "legal" / "datenschutz.html").read_text()
IMPRINT = (ROOT / "app" / "legal" / "impressum.html").read_text()


def sections(html: str) -> tuple[str, str]:
    de = re.search(r'<section id="deutsch" lang="de">(.*?)</section>', html, re.S)
    en = re.search(r'<section id="english" lang="en">(.*?)</section>', html, re.S)
    assert de and en
    return de.group(1), en.group(1)


@pytest.fixture
def client(tmp_path, monkeypatch):
    # With a built site present, so the catch-all route that serves the app is in play too.
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>")
    monkeypatch.setattr("app.api.WEB_DIST", dist)
    return TestClient(create_app(tmp_path / "t.db", TAX))


@pytest.mark.parametrize(
    "path, heading", [("/datenschutz", "Datenschutz"), ("/impressum", "Impressum")]
)
def test_each_page_is_served_as_html_by_the_server_not_the_app(client, path, heading):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert heading in r.text and "<html>app</html>" not in r.text


def test_the_footer_on_every_page_links_to_both():
    shell = (ROOT / "web" / "index.html").read_text()
    footer = re.search(r"<footer.*?</footer>", shell, re.S).group(0)
    assert 'href="/impressum"' in footer and 'href="/datenschutz"' in footer


@pytest.mark.parametrize("html", [PRIVACY, IMPRINT], ids=["privacy", "imprint"])
def test_each_page_has_german_and_english_and_the_contact_but_no_phone(html):
    de, en = sections(html)
    for part in (de, en):
        assert "Chandler Shortlidge" in part and "87463 Dietmannsried" in part
        assert "mailto:kontakt@hiringradar.app" in part
    assert "Telefon" not in html and "Phone" not in html
    assert "[" not in re.sub(r"<[^>]+>", "", html), "a generator placeholder is left in"
    assert 'href="/impressum"' in html and 'href="/datenschutz"' in html


def test_the_privacy_notice_says_no_analytics_and_drops_the_generator_claim_that_it_has_some():
    """Verify cookieless Cloudflare Web Analytics disclosure replaced 'no analytics' (HIR-82)
    without reintroducing tracking/profiling generator boilerplate."""
    de, en = sections(PRIVACY)
    assert "Cloudflare Web Analytics" in de and "Cloudflare Web Analytics" in en
    assert "ohne Cookies" in de and "without cookies" in en
    assert "statistisch ausgewertet werden" not in de
    assert "zur Analyse Ihres Nutzerverhaltens verwendet" not in de


# Every outside service the site sends a visitor's data to, found from the code, and the
# name the notice must give it. A new service in the code without a line here fails the
# next test's search for it; a line here whose service left the code fails too.
SERVICES = {
    "Sentry": lambda: (
        "@sentry/react" in (ROOT / "web" / "package.json").read_text()
        and "sentry_sdk" in (ROOT / "app" / "error_reports.py").read_text()
    ),
    "Google Cloud EMEA Limited": lambda: (
        "europe-west3" in (ROOT / "deploy" / "README.md").read_text()
    ),
    "Cloudflare": lambda: "Cloudflare" in (ROOT / "deploy" / "README.md").read_text(),
}
# Specified for accounts (HIR-559) before the code exists; checked again when it ships (HIR-564).
ACCOUNT_SERVICES = ("Google Ireland Limited", "Resend", "GitHub, Inc.")


@pytest.mark.parametrize("name", list(SERVICES))
def test_every_outside_service_in_the_code_is_named_in_both_languages(name):
    assert SERVICES[name](), f"{name} is no longer in the code: update the notice and this list"
    de, en = sections(PRIVACY)
    assert name in de and name in en


@pytest.mark.parametrize("name", ACCOUNT_SERVICES)
def test_the_sign_in_services_are_named(name):
    de, en = sections(PRIVACY)
    assert name in de and name in en


def test_the_github_section_promises_what_the_code_does():
    """HIR-657: the scopes the notice names are the ones the sign-in asks for, and it says
    no repository is touched and the GitHub key is not kept."""
    from app.accounts import GITHUB_SCOPE

    de, en = sections(PRIVACY)
    for scope in GITHUB_SCOPE.split():
        assert f"„{scope}“" in de and f"“{scope}”" in en
    assert "Repositories" in de and "repositories" in en
    assert "speichern ihn nicht" in de and "is not stored" in en


def test_the_google_section_names_exactly_the_scopes_the_code_asks_for():
    """HIR-680: the notice said Google sends name and picture ("profile"); the sign-in
    asks only for "openid email". Every scope named in the section is one the code sends,
    and every scope the code sends is named."""
    from app.accounts import GOOGLE_SCOPE

    de, en = sections(PRIVACY)
    de_google = de.split("<h3>Anmeldung mit Google</h3>")[1].split("<h3>")[0]
    en_google = en.split("<h3>Sign in with Google</h3>")[1].split("<h3>")[0]
    asked = set(GOOGLE_SCOPE.split())
    named_de = set(re.findall(r"„([^“]+)“", de_google.split("Berechtigungen", 1)[1].split(")")[0]))
    named_en = set(re.findall(r"“([^”]+)”", en_google.split("scopes", 1)[1].split(")")[0]))
    assert named_de == asked and named_en == asked
    assert "Profilbild" not in de_google and "profile picture" not in en_google


def test_the_browser_loads_nothing_from_google_or_another_outside_host():
    shell = (ROOT / "web" / "index.html").read_text()
    assert not re.search(r'<(script|link)[^>]+(src|href)="https?://(?!hiringradar\.app)', shell)
    sources = " ".join(
        p.read_text() for p in (ROOT / "web" / "src").glob("*.js*") if ".test." not in p.name
    )
    assert "fonts.googleapis.com" not in sources and "fonts.gstatic.com" not in sources


def test_the_promised_log_deletion_is_what_the_server_is_set_to():
    conf = (ROOT / "deploy" / "journald-retention.conf").read_text()
    assert "MaxRetentionSec=14day" in conf
    deploy = (ROOT / "deploy" / "remote-deploy.sh").read_text()
    assert "deploy/journald-retention.conf" in deploy and "journald.conf.d" in deploy
    de, en = sections(PRIVACY)
    assert (
        "nach 14 Tagen automatisch gelöscht" in de and "deleted automatically after 14 days" in en
    )


def test_the_promised_backup_deletion_is_the_bucket_lifecycle():
    rule = json.loads((ROOT / "deploy" / "gcs-lifecycle.json").read_text())["rule"][0]
    assert rule["action"]["type"] == "Delete"
    days = rule["condition"]["age"]
    de, en = sections(PRIVACY)
    assert (
        f"nach {days} Tagen automatisch gelöscht" in de
        and f"deleted automatically after {days} days" in en
    )


def test_the_sentry_promises_match_its_settings():
    """The notice says no user details, no cookies, no query strings, no replay: the two SDKs'
    settings must still say the same."""
    browser = (ROOT / "web" / "src" / "errorReports.js").read_text()
    server = (ROOT / "app" / "error_reports.py").read_text()
    assert (
        "sendDefaultPii: false" in browser
        and "cookies: false" in browser
        and "urlQueryParams: false" in browser
    )
    assert "Replay" not in browser.replace("No tracing, no session replay", "")
    assert '"user_info": False' in server and '"cookies": {"mode": "off"}' in server
    de, en = sections(PRIVACY)
    assert "ohne Such- und Filterbegriffe" in de and "without search and filter terms" in en


def test_the_cv_promise_matches_the_code():
    """The notice says a CV never leaves the browser: the reader has no network call."""
    reader = (ROOT / "web" / "src" / "cvText.js").read_text() + (
        ROOT / "web" / "src" / "cvSkills.js"
    ).read_text()
    assert "fetch(" not in reader and "XMLHttpRequest" not in reader and "api." not in reader
    de, en = sections(PRIVACY)
    assert "weder hochgeladen noch gespeichert" in de and "not uploaded or stored" in en


@pytest.mark.parametrize("html", [PRIVACY, IMPRINT], ids=["datenschutz", "impressum"])
def test_each_page_keeps_the_light_or_dark_pick_from_the_site_header(html):
    # Night mode (HIR-555): a visitor who picked a look with the site's sun/moon switch sees
    # the legal pages in that look too, not only in their device's setting. The pick is the
    # one the app stores (web/src/theme.js), read before the page draws.
    key = re.search(
        r'const KEY = "([^"]+)"', (ROOT / "web" / "src" / "theme.js").read_text()
    ).group(1)
    head = html.split("<style>")[0]
    assert f'localStorage.getItem("{key}")' in head
    css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    dark = re.search(r":root\.theme-dark \{([^}]*)\}", css)
    device = re.search(
        r"prefers-color-scheme: dark\) \{\s*:root:not\(\.theme-light\) \{([^}]*)\}", css
    )
    assert dark and device and dark.group(1) == device.group(1)


def test_the_account_cookie_lifetimes_and_theme_storage_match_the_code():
    """HIR-564: the notice must cover the short-lived sign-in cookies (OAuth state and email
    sign-in link guard) with the exact limits from app/accounts.py, and name the browser-stored
    light/dark appearance pick in both languages."""
    from app.accounts import OAUTH_MINUTES
    from app.invariants import LOGIN_LINK_MINUTES, SESSION_DAYS

    de, en = sections(PRIVACY)
    assert f"nach {SESSION_DAYS} Tagen" in de and f"after {SESSION_DAYS} days" in en
    assert f"höchstens {OAUTH_MINUTES} Minuten" in de and f"at most {OAUTH_MINUTES} minutes" in en
    assert (
        f"höchstens {LOGIN_LINK_MINUTES} Minuten" in de
        and f"at most {LOGIN_LINK_MINUTES} minutes" in en
    )
    assert "ein einziges, technisch notwendiges Cookie" not in de
    assert "a single, technically necessary cookie" not in en
    assert "The only cookie this website sets" not in en
    assert "helle bzw. dunkle Erscheinungsbild" in de
    assert "light and dark appearance" in en


def test_the_privacy_notice_dates_match_across_languages():
    """HIR-564: German and English 'as of' dates stay in sync and reflect the 29 Dec 2026 update."""
    de, en = sections(PRIVACY)
    assert "Stand: 29. Dezember 2026" in de
    assert "As of 29 December 2026" in en

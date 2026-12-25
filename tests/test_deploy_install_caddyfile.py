"""Tests for deploy/install-caddyfile.sh (HIR-473): every deploy makes the web server's
config match deploy/Caddyfile, keeping the password hash already on the server.

Before this, each change to the Caddyfile (opening the MCP server, the admin login, the
move to hiringradar.app) was a step someone had to run on the server after the merge.

A temporary folder stands in for /etc/caddy, and fake `caddy` and `systemctl` on PATH
record what they were asked to do; nothing touches this machine's Caddy.
"""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
SCRIPT = DEPLOY / "install-caddyfile.sh"
CADDYFILE = DEPLOY / "Caddyfile"
PLACEHOLDER = "REPLACE_WITH_BCRYPT_HASH"
# A real bcrypt hash's shape: `$` and `/` are what would break a sed substitution.
HASH = "$2a$14$Zk3/8m.Qx9vW1yR4tU7oPeJ$abc/def.ghiJKLmnoPQRstuVWxyz0123456"

FAKE = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$FAKE_CALLS"
case "$(basename "$0") $1" in
  "caddy validate") exit "${FAKE_VALIDATE_EXIT:-0}" ;;
  "systemctl reload")
    n=$(grep -c '^systemctl reload' "$FAKE_CALLS")
    [ "$n" -le "${FAKE_RELOAD_FAILS:-0}" ] && exit 1
    exit 0 ;;
esac
exit 0
"""


def served(user="chandler", hash_=HASH, src=CADDYFILE):
    """The file the server holds when it matches the repo: the repo's, with the password."""
    return src.read_text().replace(f"chandler {PLACEHOLDER}", f"{user} {hash_}")


def server(tmp_path, text):
    etc = tmp_path / "etc-caddy"
    etc.mkdir()
    dest = etc / "Caddyfile"
    dest.write_text(text)
    return dest


def run(tmp_path, *args, validate_exit="0", reload_fails="0"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name in ("caddy", "systemctl"):
        fake = bin_dir / name
        fake.write_text(FAKE)
        fake.chmod(0o755)
    calls = tmp_path / "calls"
    calls.write_text("")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_CALLS": str(calls),
        "FAKE_VALIDATE_EXIT": validate_exit,
        "FAKE_RELOAD_FAILS": reload_fails,
        "CADDYFILE_OWNER": "",
    }
    p = subprocess.run(
        ["bash", str(SCRIPT), *map(str, args)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return p, calls.read_text().splitlines()


def test_the_repo_caddyfile_has_exactly_one_password_placeholder():
    lines = [l for l in CADDYFILE.read_text().splitlines() if PLACEHOLDER in l]
    assert len(lines) == 1 and lines[0].split() == ["chandler", PLACEHOLDER]


def test_identical_config_installs_nothing_and_does_not_reload(tmp_path):
    dest = server(tmp_path, served())
    before = dest.stat().st_mtime_ns
    p, calls = run(tmp_path, CADDYFILE, dest)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "same       Caddyfile"
    assert calls == []
    assert dest.stat().st_mtime_ns == before
    assert not (dest.parent / "Caddyfile.before-deploy").exists()


def test_a_changed_config_is_installed_with_the_servers_hash_kept_byte_for_byte(tmp_path):
    old = served().replace("lb_try_duration 30s", "lb_try_duration 5s", 1)
    dest = server(tmp_path, old)
    p, calls = run(tmp_path, CADDYFILE, dest)
    assert p.returncode == 0, p.stderr
    assert "installed  Caddyfile (differed from the server's copy)" in p.stdout
    assert dest.read_text() == served()
    assert f"\t\t\tchandler {HASH}\n" in dest.read_text()
    assert PLACEHOLDER not in dest.read_text()
    assert (dest.parent / "Caddyfile.before-deploy").read_text() == old
    assert dest.stat().st_mode & 0o777 == 0o644
    # Caddy checks the new file before it is installed, then reloads.
    assert len(calls) == 2
    assert calls[0].startswith("caddy validate --config ") and calls[0].endswith(
        "--adapter caddyfile"
    )
    assert calls[1] == "systemctl reload caddy"


def test_the_servers_user_name_is_kept_too(tmp_path):
    """provision.sh lets the server use another user name than the repo's `chandler`."""
    dest = server(tmp_path, served(user="admin").replace("30s", "9s", 1))
    p, _ = run(tmp_path, CADDYFILE, dest)
    assert p.returncode == 0, p.stderr
    assert dest.read_text() == served(user="admin")


def test_a_config_caddy_rejects_is_not_installed(tmp_path):
    old = served().replace("30s", "9s", 1)
    dest = server(tmp_path, old)
    p, calls = run(tmp_path, CADDYFILE, dest, validate_exit="1")
    assert p.returncode != 0
    assert "keeps its current config" in p.stderr
    assert dest.read_text() == old
    assert not (dest.parent / "Caddyfile.before-deploy").exists()
    assert not any(c.startswith("systemctl") for c in calls)


def test_a_server_without_a_password_line_gets_nothing_written(tmp_path):
    old = CADDYFILE.read_text()  # still the placeholder: no hash to keep
    dest = server(tmp_path, old)
    p, calls = run(tmp_path, CADDYFILE, dest)
    assert p.returncode != 0
    assert "no password hash to keep" in p.stderr
    assert dest.read_text() == old
    assert calls == []


def test_a_missing_server_file_gets_nothing_written(tmp_path):
    dest = tmp_path / "etc-caddy" / "Caddyfile"
    p, calls = run(tmp_path, CADDYFILE, dest)
    assert p.returncode != 0 and "no password hash to keep" in p.stderr
    assert not dest.exists() and calls == []


def test_a_source_without_the_placeholder_is_refused(tmp_path):
    src = tmp_path / "Caddyfile"
    src.write_text(served(hash_="$2a$14$someoneputarealhashinthereponotallowed"))
    old = served().replace("30s", "9s", 1)
    dest = server(tmp_path, old)
    p, calls = run(tmp_path, src, dest)
    assert p.returncode != 0
    assert dest.read_text() == old and calls == []


def test_a_failed_reload_puts_the_previous_config_back(tmp_path):
    old = served().replace("30s", "9s", 1)
    dest = server(tmp_path, old)
    p, calls = run(tmp_path, CADDYFILE, dest, reload_fails="1")
    assert p.returncode != 0
    assert "putting the previous one back" in p.stderr
    assert dest.read_text() == old
    assert calls[-2:] == ["systemctl reload caddy", "systemctl reload caddy"]


def test_restore_puts_the_before_deploy_copy_back_and_reloads(tmp_path):
    old = served().replace("30s", "9s", 1)
    dest = server(tmp_path, old)
    run(tmp_path, CADDYFILE, dest)
    assert dest.read_text() == served()
    p, calls = run(tmp_path, "--restore", dest)
    assert p.returncode == 0, p.stderr
    assert "restored   Caddyfile" in p.stdout
    assert dest.read_text() == old
    assert calls == ["systemctl reload caddy"]


def test_restore_without_a_copy_fails_loudly(tmp_path):
    dest = server(tmp_path, served())
    p, calls = run(tmp_path, "--restore", dest)
    assert p.returncode != 0 and "no " in p.stderr and calls == []


def test_the_deploy_installs_before_the_restart_and_checks_the_password_after():
    text = (DEPLOY / "remote-deploy.sh").read_text()
    step = text.index('bash "$APP/deploy/install-caddyfile.sh" | tee')
    assert step < text.index("systemctl restart hiring-radar")
    check = text.index('if [ "$caddy_installed" = yes ]; then')
    assert text.index("wait-for-app.sh") < check < text.index("✓ deployed")
    assert '"$admin" != 401' in text and '"$mcp" = 401' in text
    assert 'install-caddyfile.sh" --restore' in text[check:]
    # The old inline step, which only warned and kept no undo copy, is gone.
    assert "sed -e" not in text.split("→ web server config")[1].split("→ log retention")[0]
    assert "set -euo pipefail" in text


def test_the_deploy_guide_no_longer_says_the_caddyfile_is_applied_by_hand():
    text = (DEPLOY / "README.md").read_text()
    assert "no deploy touches it" not in text
    assert "No deploy touches the web server's config" not in text
    assert "install-caddyfile.sh" in text


def _setup_remote_deploy_env(tmp_path, server_caddyfile):
    """Build an isolated fake APP and PATH so deploy/remote-deploy.sh can run end-to-end."""
    app_dir = tmp_path / "app"
    deploy_dir = app_dir / "deploy"
    deploy_dir.mkdir(parents=True)
    for name in (
        "remote-deploy.sh",
        "install-caddyfile.sh",
        "Caddyfile",
        "journald-retention.conf",
    ):
        dst = deploy_dir / name
        dst.write_text((DEPLOY / name).read_text())
        if name.endswith(".sh"):
            dst.chmod(0o755)
    for stub in ("install-dist.sh", "install-units.sh"):
        p = deploy_dir / stub
        p.write_text("#!/usr/bin/env bash\nexit 0\n")
        p.chmod(0o755)
    wait_stub = deploy_dir / "wait-for-app.sh"
    wait_stub.write_text('#!/usr/bin/env bash\nexit "${FAKE_SMOKE_EXIT:-0}"\n')
    wait_stub.chmod(0o755)

    journald_conf = tmp_path / "hiring-radar-retention.conf"
    journald_conf.write_text((DEPLOY / "journald-retention.conf").read_text())

    dest = server(tmp_path, server_caddyfile)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "sudo").write_text(
        '#!/usr/bin/env bash\nwhile [ $# -gt 0 ]; do\n  case "$1" in\n    -u) shift 2 ;;\n    -H) shift ;;\n    *) break ;;\n  esac\ndone\nexec "$@"\n'
    )
    (bin_dir / "uv").write_text("#!/usr/bin/env bash\nexit 0\n")
    (bin_dir / "git").write_text("#!/usr/bin/env bash\necho abc1234\n")
    (bin_dir / "journalctl").write_text("#!/usr/bin/env bash\nexit 0\n")
    (bin_dir / "caddy").write_text(
        '#!/usr/bin/env bash\necho "caddy $*" >> "$FAKE_CALLS"\nexit 0\n'
    )
    (bin_dir / "systemctl").write_text(
        '#!/usr/bin/env bash\necho "systemctl $*" >> "$FAKE_CALLS"\nif [ "$1 $2" = "restart hiring-radar" ]; then\n  exit "${FAKE_RESTART_EXIT:-0}"\nfi\nexit 0\n'
    )
    (bin_dir / "curl").write_text(
        '#!/usr/bin/env bash\necho "curl $*" >> "$FAKE_CALLS"\nurl="${@: -1}"\ncase "$url" in\n  */admin) printf "%s" "${FAKE_ADMIN_CODE:-401}" ;;\n  */mcp) printf "%s" "${FAKE_MCP_CODE:-200}" ;;\n  *) printf "200" ;;\nesac\n'
    )
    for f in bin_dir.iterdir():
        f.chmod(0o755)

    return app_dir, dest, journald_conf, bin_dir


def _run_remote_deploy(
    tmp_path,
    app_dir,
    dest,
    journald_conf,
    bin_dir,
    *,
    smoke_exit="0",
    restart_exit="0",
    admin_code="401",
    mcp_code="200",
):
    tarball = tmp_path / "web-dist.tgz"
    tarball.write_bytes(b"")
    calls = tmp_path / "deploy_calls"
    calls.write_text("")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "APP": str(app_dir),
        "JOURNALD_CONF": str(journald_conf),
        "CADDYFILE_DEST": str(dest),
        "CADDYFILE_OWNER": "",
        "ENV_FILE": str(tmp_path / "no-env-file"),
        "FAKE_CALLS": str(calls),
        "FAKE_SMOKE_EXIT": smoke_exit,
        "FAKE_RESTART_EXIT": restart_exit,
        "FAKE_ADMIN_CODE": admin_code,
        "FAKE_MCP_CODE": mcp_code,
    }
    p = subprocess.run(
        ["bash", str(app_dir / "deploy" / "remote-deploy.sh"), str(tarball)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return p, calls.read_text().splitlines()


def test_smoke_failure_after_caddyfile_install_restores_old_config_and_rerun_checks_password(
    tmp_path,
):
    """HIR-1092: a failed smoke check after installing a new Caddyfile puts the previous
    Caddyfile back before exiting 1, so an unchecked config is never left live and a second
    run of the same release re-installs it and runs the /admin password check.
    """
    old = served().replace("lb_try_duration 30s", "lb_try_duration 5s", 1)
    app_dir, dest, journald_conf, bin_dir = _setup_remote_deploy_env(tmp_path, old)

    # Run 1: new Caddyfile is installed, then smoke check fails.
    p1, calls1 = _run_remote_deploy(
        tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="1", admin_code="200"
    )
    assert p1.returncode == 1
    assert "installed  Caddyfile" in p1.stdout
    assert "restored   Caddyfile" in p1.stdout
    assert "putting the previous one back" in p1.stderr
    assert dest.read_text() == old
    assert calls1.count("systemctl reload caddy") == 2
    assert not any(c.startswith("curl ") for c in calls1)

    # Run 2: same release re-runs, smoke passes, /admin answers 200 -> check runs and restores.
    p2, calls2 = _run_remote_deploy(
        tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="0", admin_code="200"
    )
    assert p2.returncode == 1
    assert "installed  Caddyfile" in p2.stdout
    assert "→ web server check" in p2.stdout
    assert "/admin answers 200" in p2.stdout
    assert "restored   Caddyfile" in p2.stdout
    assert dest.read_text() == old
    # Restored once by the web server check, not a second time by the EXIT trap.
    assert calls2.count("systemctl reload caddy") == 2

    # Run 3: same release with /admin properly returning 401 -> installs, verifies, succeeds.
    p3, calls3 = _run_remote_deploy(
        tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="0", admin_code="401"
    )
    assert p3.returncode == 0, p3.stderr
    assert "installed  Caddyfile" in p3.stdout
    assert "→ web server check" in p3.stdout
    assert "✓ deployed abc1234" in p3.stdout
    assert dest.read_text() == served()
    assert calls3.count("systemctl reload caddy") == 1


def test_restart_failure_after_caddyfile_install_restores_old_config(tmp_path):
    """Any failure between installing a new Caddyfile and the web server check restores it."""
    old = served().replace("lb_try_duration 30s", "lb_try_duration 5s", 1)
    app_dir, dest, journald_conf, bin_dir = _setup_remote_deploy_env(tmp_path, old)

    p, calls = _run_remote_deploy(tmp_path, app_dir, dest, journald_conf, bin_dir, restart_exit="1")
    assert p.returncode != 0
    assert "restored   Caddyfile" in p.stdout
    assert dest.read_text() == old
    assert calls.count("systemctl reload caddy") == 2


def test_smoke_failure_without_caddyfile_change_does_not_restore(tmp_path):
    app_dir, dest, journald_conf, bin_dir = _setup_remote_deploy_env(tmp_path, served())

    p, calls = _run_remote_deploy(tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="1")
    assert p.returncode == 1
    assert "same       Caddyfile" in p.stdout
    assert "restored" not in p.stdout
    assert "systemctl reload caddy" not in calls


def test_the_three_guides_describe_what_a_deploy_applies():
    readme = (DEPLOY / "README.md").read_text()
    assert "touches nothing else in `/etc`" not in readme
    assert "before HIR-473" not in readme
    assert "before 4 Dec (`cdf4a4ac`)" in readme
    assert "log-retention file" in readme

    decision = (
        ROOT / "decisions" / "2026-11-27-hir-473-deploy-applies-the-caddyfile.md"
    ).read_text()
    assert "before 4 Dec (`cdf4a4ac`)" in decision

    agents = (ROOT / "AGENTS.md").read_text()
    assert "a deploy does not apply them" not in agents
    assert "Every deploy applies both the units" in agents


def test_mcp_502_fails_web_server_check_and_restores_caddyfile(tmp_path):
    """HIR-1305: a 5xx response on /mcp through Caddy must fail the deploy and restore Caddyfile."""
    old = served().replace("lb_try_duration 30s", "lb_try_duration 5s", 1)
    app_dir, dest, journald_conf, bin_dir = _setup_remote_deploy_env(tmp_path, old)

    p, calls = _run_remote_deploy(
        tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="0", mcp_code="502"
    )
    assert p.returncode == 1
    assert "→ web server check" in p.stdout
    assert "restored   Caddyfile" in p.stdout
    assert dest.read_text() == old
    assert calls.count("systemctl reload caddy") == 2


def test_unchanged_caddyfile_still_runs_live_health_check_and_rejects_mcp_502(tmp_path):
    """HIR-1305: every deploy runs a live health check through Caddy even when Caddyfile is same."""
    app_dir, dest, journald_conf, bin_dir = _setup_remote_deploy_env(tmp_path, served())

    p_bad, _ = _run_remote_deploy(
        tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="0", mcp_code="502"
    )
    assert p_bad.returncode == 1
    assert "→ live health check" in p_bad.stdout
    assert "live health check through Caddy failed" in p_bad.stderr

    p_ok, _ = _run_remote_deploy(
        tmp_path, app_dir, dest, journald_conf, bin_dir, smoke_exit="0", mcp_code="200"
    )
    assert p_ok.returncode == 0, p_ok.stderr
    assert "→ live health check" in p_ok.stdout
    assert "✓ deployed abc1234" in p_ok.stdout

"""Tests for deploy/install-dist.sh (HIR-758): a deploy puts the new web build in place
without a moment where the site has no page files.

Before this, the deploy deleted web/dist and then unpacked the new build. On 10 Dec the
server was slow and for at least 20 s every page load got a server error, because
index.html was missing.

A temporary folder stands in for the server's web/ folder; real tarballs are built here
in the same shape the deploy job sends (a top folder `dist/`).
"""

import io
import os
import subprocess
import sys
import tarfile
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "install-dist.sh"


def tarball(tmp_path, name, files):
    """A gzipped tarball like the deploy's: every file under a top folder `dist/`."""
    path = tmp_path / name
    with tarfile.open(path, "w:gz") as tar:
        for rel, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"dist/{rel}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def build(tmp_path, version):
    return tarball(
        tmp_path,
        f"web-dist-{version}.tgz",
        {"index.html": f"<html>{version}</html>", f"assets/app-{version}.js": version},
    )


def web_folder(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "package.json").write_text("{}")  # the rest of web/ must be left alone
    return web


def run(web, tgz, env=None):
    return subprocess.run(
        ["bash", str(SCRIPT), str(web), str(tgz)],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )


def shims(tmp_path, **scripts):
    """A PATH whose first folder holds stand-in commands, e.g. python3 that always fails."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in scripts.items():
        fake = bin_dir / name
        fake.write_text("#!/usr/bin/env bash\n" + body)
        fake.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}


NO_PYTHON = "exit 1\n"
REAL_MV = subprocess.run(
    ["bash", "-c", "command -v mv"], capture_output=True, text=True
).stdout.strip()
# macOS's mv has no -T (HIR-903): this one refuses it, as the Mac's would.
BSD_MV = f'for a in "$@"; do [ "$a" = -T ] && {{ echo "mv: illegal option -- T" >&2; exit 64; }}; done\nexec {REAL_MV} "$@"\n'


def test_first_install_puts_the_build_in_place(tmp_path):
    web = web_folder(tmp_path)
    p = run(web, build(tmp_path, "v1"))
    assert p.returncode == 0, p.stderr
    assert (web / "dist" / "index.html").read_text() == "<html>v1</html>"


def test_a_deploy_replaces_the_build_and_leaves_no_folders_behind(tmp_path):
    web = web_folder(tmp_path)
    for v in ("v1", "v2", "v3"):
        p = run(web, build(tmp_path, v))
        assert p.returncode == 0, p.stderr
    assert (web / "dist" / "index.html").read_text() == "<html>v3</html>"
    assert sorted(x.name for x in (web / "dist" / "assets").iterdir()) == ["app-v3.js"]
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_a_broken_tarball_stops_the_deploy_and_keeps_the_old_build(tmp_path):
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v1")).returncode == 0
    bad = tmp_path / "truncated.tgz"
    bad.write_bytes(build(tmp_path, "v2").read_bytes()[:40])
    p = run(web, bad)
    assert p.returncode != 0
    assert (web / "dist" / "index.html").read_text() == "<html>v1</html>"
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_a_build_without_its_main_page_is_refused(tmp_path):
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v1")).returncode == 0
    p = run(web, tarball(tmp_path, "empty.tgz", {"assets/x.js": "x"}))
    assert p.returncode != 0 and "index.html" in p.stderr
    assert (web / "dist" / "index.html").read_text() == "<html>v1</html>"
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_leftovers_from_a_killed_run_are_cleaned_up(tmp_path):
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v1")).returncode == 0
    (web / ".dist-new.abc123" / "dist").mkdir(parents=True)
    (web / ".dist-old").mkdir()
    assert run(web, build(tmp_path, "v2")).returncode == 0
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_without_python_the_two_rename_fallback_still_swaps(tmp_path):
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v1")).returncode == 0
    env = shims(tmp_path, python3=NO_PYTHON)
    p = run(web, build(tmp_path, "v2"), env=env)
    assert p.returncode == 0, p.stderr
    assert "two renames" in p.stdout
    assert (web / "dist" / "index.html").read_text() == "<html>v2</html>"
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_with_a_mac_style_mv_and_no_exchange_installs_and_swaps(tmp_path):
    """On macOS mv has no -T and the kernel has no renameat2 (HIR-903): the script still works."""
    web = web_folder(tmp_path)
    env = shims(tmp_path, python3=NO_PYTHON, mv=BSD_MV)
    for v in ("v1", "v2"):
        p = run(web, build(tmp_path, v), env=env)
        assert p.returncode == 0, p.stderr
    assert "two renames" in p.stdout
    assert (web / "dist" / "index.html").read_text() == "<html>v2</html>"
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_if_the_second_rename_fails_the_old_build_is_put_back(tmp_path):
    """Before HIR-903 the clean-up deleted the set-aside old build too, leaving no dist at all."""
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v1")).returncode == 0
    # mv that fails when its source (first non-option argument) is the new build.
    fail_new = (
        'for a in "$@"; do case "$a" in -*) continue;; *.dist-new.*) echo "mv: failed" >&2; '
        f'exit 1;; *) break;; esac; done\nexec {REAL_MV} "$@"\n'
    )
    env = shims(tmp_path, python3=NO_PYTHON, mv=fail_new)
    p = run(web, build(tmp_path, "v2"), env=env)
    assert p.returncode != 0
    assert (web / "dist" / "index.html").read_text() == "<html>v1</html>"
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


def test_a_run_killed_between_the_two_renames_is_repaired_by_the_next(tmp_path):
    """Killed after setting the old build aside: the next run puts it back, even if that run fails."""
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v1")).returncode == 0
    (web / "dist").rename(web / ".dist-old")
    (web / ".dist-new.abc123" / "dist").mkdir(parents=True)
    bad = tmp_path / "truncated.tgz"
    bad.write_bytes(build(tmp_path, "v2").read_bytes()[:40])
    assert run(web, bad).returncode != 0
    assert (web / "dist" / "index.html").read_text() == "<html>v1</html>"
    assert sorted(x.name for x in web.iterdir()) == ["dist", "package.json"]


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="the one-step swap needs Linux's renameat2; elsewhere (macOS) the script falls "
    "back to two renames, covered by the tests above. The server and the pull-request "
    "checks run Linux, so this still runs there.",
)
def test_the_main_page_is_there_at_every_moment_of_a_deploy(tmp_path):
    """A reader opens index.html as fast as it can while ten deploys run: it never misses."""
    web = web_folder(tmp_path)
    assert run(web, build(tmp_path, "v0")).returncode == 0
    builds = [build(tmp_path, f"v{i}") for i in range(1, 11)]
    index = web / "dist" / "index.html"
    misses, reads, stop = [], [0], threading.Event()

    def reader():
        while not stop.is_set():
            try:
                index.read_text()
                reads[0] += 1
            except FileNotFoundError:
                misses.append(1)

    t = threading.Thread(target=reader)
    t.start()
    try:
        outs = [run(web, tgz) for tgz in builds]
    finally:
        stop.set()
        t.join()
    assert all(p.returncode == 0 for p in outs), [p.stderr for p in outs]
    assert all("one step" in p.stdout for p in outs), [p.stdout for p in outs]
    assert reads[0] > 0 and misses == []
    assert index.read_text() == "<html>v10</html>"


def test_the_deploy_uses_the_swap_and_no_longer_deletes_the_live_build():
    text = (ROOT / "deploy" / "remote-deploy.sh").read_text()
    assert 'deploy/install-dist.sh" "$APP/web" "$DIST_TARBALL"' in text
    assert 'rm -rf "$APP/web/dist"' not in text
    assert text.index("install-dist.sh") < text.index("systemctl restart hiring-radar")

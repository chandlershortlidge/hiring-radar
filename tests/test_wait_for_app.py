"""Tests for deploy/wait-for-app.sh (HIR-969): the deploy's wait for the restarted app is
a clock, and a server that accepts but never answers cannot hold it open.

Real sockets on 127.0.0.1 stand in for the app; short WAIT/TRY values keep it fast.
"""

import http.server
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "wait-for-app.sh"
REMOTE_DEPLOY = ROOT / "deploy" / "remote-deploy.sh"


def run(url, wait=3, try_s=1, pause=1):
    env = {
        **os.environ,
        "WAIT_SECONDS": str(wait),
        "TRY_SECONDS": str(try_s),
        "PAUSE_SECONDS": str(pause),
    }
    start = time.monotonic()
    p = subprocess.run(
        ["bash", str(SCRIPT), url], env=env, capture_output=True, text=True, timeout=60
    )
    return p, time.monotonic() - start


def silent_server():
    """Accepts connections and never sends a byte back."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(16)
    held = []
    stop = threading.Event()

    def accept():
        s.settimeout(0.2)
        while not stop.is_set():
            try:
                held.append(s.accept()[0])
            except OSError:
                pass

    threading.Thread(target=accept, daemon=True).start()

    def close():
        stop.set()
        for c in held:
            c.close()
        s.close()

    return s.getsockname()[1], close


def test_a_server_that_accepts_and_never_answers_fails_by_the_deadline():
    port, close = silent_server()
    try:
        p, took = run(f"http://127.0.0.1:{port}/api/stats", wait=3, try_s=1)
    finally:
        close()
    assert p.returncode == 1
    assert took < 6, f"took {took:.1f}s with a 3 s deadline"
    assert "did not answer" in p.stderr


def test_one_slow_try_cannot_run_past_the_deadline():
    # Each try may take up to 10 s, but only 2 s are left in all.
    port, close = silent_server()
    try:
        p, took = run(f"http://127.0.0.1:{port}/", wait=2, try_s=10)
    finally:
        close()
    assert p.returncode == 1
    assert took < 5, f"took {took:.1f}s with a 2 s deadline"


def test_nothing_listening_fails_by_the_deadline_not_by_a_count_of_tries():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens here now
    p, took = run(f"http://127.0.0.1:{port}/", wait=2, try_s=1, pause=1)
    assert p.returncode == 1
    assert 1.5 < took < 5


def test_an_app_that_answers_passes_at_once():
    class Ok(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        p, took = run(f"http://127.0.0.1:{srv.server_port}/api/stats", wait=30)
    finally:
        srv.shutdown()
    assert p.returncode == 0
    assert took < 5


def test_the_deploy_uses_this_wait_with_the_four_minute_default():
    text = REMOTE_DEPLOY.read_text()
    assert 'deploy/wait-for-app.sh" http://127.0.0.1:8000/api/stats' in text
    assert "seq 1 240" not in text
    script = SCRIPT.read_text()
    assert "WAIT=${WAIT_SECONDS:-240}" in script
    assert "TRY=${TRY_SECONDS:-5}" in script

"""Tests for stripping query strings from uvicorn's access log (HIR-1029)."""

import io
import logging
import socket
import threading
import time

import httpx
import uvicorn

from app import access_log


def _make_record(msg, args=()):
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=args,
        exc_info=None,
    )


def test_filter_strips_query_from_uvicorn_5_tuple_args():
    flt = access_log.StripQueryFilter()
    rec = _make_record(
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:54321", "GET", "/api/auth/email/callback?token=abc", "1.1", 302),
    )
    assert flt.filter(rec) is True
    assert rec.args == ("127.0.0.1:54321", "GET", "/api/auth/email/callback", "1.1", 302)
    formatted = rec.getMessage()
    assert "GET /api/auth/email/callback HTTP/1.1" in formatted
    assert "302" in formatted
    assert "abc" not in formatted
    assert "?token=" not in formatted


def test_filter_handles_root_trailing_qmark_and_no_query():
    flt = access_log.StripQueryFilter()

    cases = [
        ("/api/stats", "/api/stats"),
        ("/api/jobs?city=Berlin&sort=match&text=llm", "/api/jobs"),
        ("/?token=secret", "/"),
        ("/api/auth/email/callback?", "/api/auth/email/callback"),
    ]
    for raw_path, expected_path in cases:
        rec = _make_record(
            '%s - "%s %s HTTP/%s" %d',
            ("127.0.0.1:1234", "GET", raw_path, "1.1", 200),
        )
        assert flt.filter(rec) is True
        assert rec.args[2] == expected_path


def test_filter_strips_query_from_preformatted_msg():
    flt = access_log.StripQueryFilter()
    rec = _make_record(
        '127.0.0.1:54321 - "GET /api/auth/email/callback?token=abc HTTP/1.1" 302',
    )
    assert flt.filter(rec) is True
    msg = rec.getMessage()
    assert msg == '127.0.0.1:54321 - "GET /api/auth/email/callback HTTP/1.1" 302'
    assert "abc" not in msg
    assert "?token=" not in msg


def test_filter_preserves_preformatted_msg_without_query():
    flt = access_log.StripQueryFilter()
    line = '127.0.0.1:54321 - "GET /api/stats HTTP/1.1" 200'
    rec = _make_record(line)
    assert flt.filter(rec) is True
    assert rec.getMessage() == line


def test_log_config_does_not_mutate_uvicorn_default():
    original = dict(uvicorn.config.LOGGING_CONFIG)
    original_filters = original.get("filters")
    original_access_filters = uvicorn.config.LOGGING_CONFIG["loggers"]["uvicorn.access"].get(
        "filters"
    )

    cfg = access_log.log_config(uvicorn.config.LOGGING_CONFIG)

    assert "strip_query" in cfg["filters"]
    assert "strip_query" in cfg["loggers"]["uvicorn.access"]["filters"]
    assert uvicorn.config.LOGGING_CONFIG.get("filters") == original_filters
    assert (
        uvicorn.config.LOGGING_CONFIG["loggers"]["uvicorn.access"].get("filters")
        == original_access_filters
    )


def test_uvicorn_access_formatter_strips_query_via_dict_config():
    cfg = access_log.log_config(uvicorn.config.LOGGING_CONFIG)
    uvicorn.Config(app=lambda *a: None, log_config=cfg, use_colors=False).configure_logging()

    logger = logging.getLogger("uvicorn.access")
    handler = logger.handlers[0]
    buf = io.StringIO()
    old_stream = handler.stream
    handler.setStream(buf)
    try:
        logger.info(
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1:12345",
            "GET",
            "/api/auth/email/callback?token=abc",
            "1.1",
            302,
        )
        logger.info(
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1:12345",
            "GET",
            "/api/stats",
            "1.1",
            200,
        )
    finally:
        handler.setStream(old_stream)

    output = buf.getvalue()
    assert 'GET /api/auth/email/callback HTTP/1.1" 302' in output
    assert "abc" not in output
    assert "?token=" not in output
    assert 'GET /api/stats HTTP/1.1" 200' in output


def test_real_uvicorn_server_strips_sign_in_token_from_access_log():
    async def minimal_asgi(scope, receive, send):
        assert scope["type"] == "http"
        status = 302 if scope["path"] == "/api/auth/email/callback" else 200
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    cfg = access_log.log_config(uvicorn.config.LOGGING_CONFIG)
    config = uvicorn.Config(minimal_asgi, log_config=cfg, use_colors=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    assert server.started

    logger = logging.getLogger("uvicorn.access")
    handler = logger.handlers[0]
    buf = io.StringIO()
    old_stream = handler.stream
    handler.setStream(buf)
    try:
        r1 = httpx.get(
            f"http://127.0.0.1:{port}/api/auth/email/callback?token=abc",
            follow_redirects=False,
        )
        r2 = httpx.get(f"http://127.0.0.1:{port}/api/stats")
        assert r1.status_code == 302
        assert r2.status_code == 200
    finally:
        handler.setStream(old_stream)
        server.should_exit = True
        thread.join(5)
        sock.close()

    output = buf.getvalue()
    assert 'GET /api/auth/email/callback HTTP/1.1" 302' in output
    assert "abc" not in output
    assert "?token=" not in output
    assert 'GET /api/stats HTTP/1.1" 200' in output


def test_cmd_serve_passes_stripped_log_config(monkeypatch):
    from app import __main__ as cli

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: calls.append(k))
    monkeypatch.setattr(cli, "open_db", lambda: type("C", (), {"close": lambda self: None})())
    cli.cmd_serve(type("A", (), dict(host="127.0.0.1", port=8000, reload=False, workers=2))())
    assert len(calls) == 1
    log_cfg = calls[0]["log_config"]
    assert log_cfg["filters"]["strip_query"]["()"] == "app.access_log.StripQueryFilter"
    assert "strip_query" in log_cfg["loggers"]["uvicorn.access"]["filters"]

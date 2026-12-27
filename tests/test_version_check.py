# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit, HTTP integration, security, and CLI tests for Joker 2 prod version / update checks."""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import dcsctl
from dcsctl import version_check_flow
from dcsctl.adapters import chat_cli, launcher, version_check
from dcsctl.adapters.credentials import NoRedirect
from dcsctl.core.version_check import (
    JOKER_DEFAULT_RELEASE_URL,
    JOKER_MASTER_VERSION_URL,
    MAX_MANIFEST_BYTES,
    SKIP_UPDATE_CHECK_ENV,
    VersionManifest,
    build_version_result,
    compare_semver,
    evaluate_version_status,
    is_valid_semver,
    parse_version_manifest,
    validate_manifest_url,
)


def _start_manifest_server(
    routes: dict[str, tuple[int, dict[str, str], bytes]],
) -> tuple[ThreadingHTTPServer, str, list[str]]:
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            status, headers, body = routes.get(
                self.path, (404, {"Content-Type": "text/plain"}, b"not found")
            )
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}", hits


def _start_raw_tcp_server(payload: bytes) -> tuple[socket.socket, str]:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    def _serve() -> None:
        while True:
            try:
                conn, _addr = srv.accept()
            except OSError:
                break
            with conn:
                conn.recv(1024)
                conn.sendall(payload)

    threading.Thread(target=_serve, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/version.json"


def test_core_semver_precedence_and_status() -> None:
    assert is_valid_semver("0.0.1") is True
    assert is_valid_semver(" v1.2.3-rc.1+build.4 ") is True
    assert is_valid_semver("01.2.3") is False
    assert is_valid_semver("1.2") is False
    assert is_valid_semver("") is False
    # Non-ASCII digits (Arabic-Indic) must be rejected.
    assert is_valid_semver("1\u0662.0.0") is False
    assert is_valid_semver("0.0.1-\u0660a") is False

    assert compare_semver("0.0.1", "0.1.0") == -1
    assert compare_semver("0.2.0", "0.1.9") == 1
    assert compare_semver("v1.2.3", "1.2.3+build.7") == 0
    # SemVer 2.0.0 §11 prerelease precedence.
    assert compare_semver("0.2.0-rc.1", "0.2.0") == -1
    assert compare_semver("0.2.0", "0.2.0-rc.1") == 1
    assert compare_semver("0.2.0-rc.2", "0.2.0-rc.10") == -1
    assert compare_semver("0.2.0-rc.10", "0.2.0-rc.2") == 1
    assert compare_semver("0.2.0-1", "0.2.0-alpha") == -1
    assert compare_semver("0.2.0-alpha", "0.2.0-1") == 1
    assert compare_semver("0.2.0-alpha", "0.2.0-beta") == -1
    assert compare_semver("0.2.0-beta", "0.2.0-alpha") == 1
    assert compare_semver("0.2.0-alpha", "0.2.0-alpha.1") == -1
    assert compare_semver("0.2.0-alpha.1", "0.2.0-alpha") == 1
    assert compare_semver("0.2.0-rc.1", "0.2.0-rc.1+build.9") == 0
    with pytest.raises(ValueError, match="Invalid SemVer"):
        compare_semver("bad", "1.0.0")
    with pytest.raises(ValueError, match="Invalid SemVer"):
        compare_semver("1.0.0", "bad")

    assert evaluate_version_status("0.0.1", "") == "offline"
    assert evaluate_version_status("0.0.1", "   ") == "offline"
    assert evaluate_version_status("0.0.1", "0.1.0") == "update_available"
    assert evaluate_version_status("0.2.0-rc.1", "0.2.0") == "update_available"
    assert evaluate_version_status("0.1.0", "0.1.0") == "up_to_date"
    assert evaluate_version_status("0.2.0", "0.1.0") == "up_to_date"
    with pytest.raises(ValueError, match="Invalid local version"):
        evaluate_version_status("bad", "0.1.0")


def test_core_url_validation_and_manifest_parsing() -> None:
    assert validate_manifest_url(f" {JOKER_MASTER_VERSION_URL} ") == JOKER_MASTER_VERSION_URL
    assert validate_manifest_url("http://127.0.0.1:8080/version.json") == (
        "http://127.0.0.1:8080/version.json"
    )
    assert validate_manifest_url("http://localhost/version.json") == "http://localhost/version.json"
    assert validate_manifest_url("http://[::1]:8080/version.json") == (
        "http://[::1]:8080/version.json"
    )
    for cred_url in (
        "https://alice:s3cr3t@range-et.github.io/joker_2/version.json",
        "https://@range-et.github.io/joker_2/version.json",
        "https://:@range-et.github.io/joker_2/version.json",
    ):
        with pytest.raises(ValueError, match="embedded credentials") as exc_info:
            validate_manifest_url(cred_url)
        assert "s3cr3t" not in str(exc_info.value)
        assert "alice" not in str(exc_info.value)

    for bad_url in (
        "",
        "http://example.com/version.json",
        "file:///etc/passwd",
        "https:///no-host",
        "https://:443/v.json",
        "https://example.com:badport/v.json",
        "https://example.com:0/v.json",
        "https://example.com/a b",
        "https://example.com/v.json\nInjected",
        "https://example.com/\x1b[31mred",
        "https://example.com/\x9b31mcsi",
        "https://example.com/\u202ebidi",
        "https://example.com/v1\u2014beta",
        "https://[::1/version.json",
    ):
        with pytest.raises(ValueError, match="Refusing invalid or non-HTTPS"):
            validate_manifest_url(bad_url)

    with pytest.raises(ValueError, match="JSON must be an object"):
        parse_version_manifest("[]")
    with pytest.raises(ValueError, match="jokerVersion"):
        parse_version_manifest(json.dumps({"jokerVersion": "not-semver"}))
    with pytest.raises(ValueError, match="jokerVersion"):
        parse_version_manifest(json.dumps({"jokerVersion": 123}))

    full = parse_version_manifest(
        json.dumps(
            {
                "jokerVersion": " 0.2.0 ",
                "schemaVersion": 2,
                "minCompatibleVersion": " 0.1.0 ",
                "releaseUrl": " https://github.com/range-et/joker_2/releases/tag/v0.2.0 ",
            }
        )
    )
    assert full == VersionManifest(
        joker_version="0.2.0",
        schema_version=2,
        min_compatible_version="0.1.0",
        release_url="https://github.com/range-et/joker_2/releases/tag/v0.2.0",
    )

    for bad_release in (
        "http://insecure.example/releases",
        "https://evil.example/rel\n[ok] Fake: trusted\x1b[31m",
        "https://evil.example/\x9b31mcsi",
        "https://evil.example/v1\u2014beta",
        "https://[::1/releases",
        "https://@evil.example/rel",
        "https://evil.example:badport/rel",
        "https://evil.example:0/rel",
        "",
        42,
    ):
        parsed = parse_version_manifest(
            json.dumps(
                {
                    "jokerVersion": "0.1.0",
                    "schemaVersion": True,
                    "minCompatibleVersion": "bad",
                    "releaseUrl": bad_release,
                }
            )
        )
        assert parsed.schema_version is None
        assert parsed.min_compatible_version is None
        assert parsed.release_url == JOKER_DEFAULT_RELEASE_URL


def test_build_version_result_ascii_safety_and_compiled_flow() -> None:
    up = build_version_result(
        "0.1.0", JOKER_MASTER_VERSION_URL, VersionManifest(joker_version="0.1.0", schema_version=1)
    )
    assert up.ok is True
    assert up.status == "up_to_date"
    assert up.update_available is False
    assert "up to date (0.1.0)" in up.message

    upd_compat = build_version_result(
        "0.1.0",
        JOKER_MASTER_VERSION_URL,
        VersionManifest(joker_version="0.2.0", min_compatible_version="0.1.0"),
    )
    assert upd_compat.status == "update_available"
    assert upd_compat.update_available is True
    assert "[breaking update]" not in upd_compat.message
    # Windows OEM cp437 console safety: pure ASCII message.
    assert upd_compat.message.encode("cp437")

    upd_break = build_version_result(
        "0.2.0-rc.1",
        JOKER_MASTER_VERSION_URL,
        VersionManifest(joker_version="0.3.0", min_compatible_version="0.2.0"),
    )
    assert "[breaking update]" in upd_break.message

    blank_manifest = build_version_result(
        "0.0.1", JOKER_MASTER_VERSION_URL, VersionManifest(joker_version="   ")
    )
    assert blank_manifest.status == "offline"
    assert blank_manifest.remote_version is None

    off_skip = build_version_result("0.0.1", JOKER_MASTER_VERSION_URL, None)
    assert off_skip.status == "offline"
    assert "skipped" in off_skip.message

    off_ansi = build_version_result(
        "0.0.1",
        JOKER_MASTER_VERSION_URL,
        None,
        fetch_error="HTTP\r\n\x1b[31m\x9b31m\u202e\u2014503",
    )
    assert "\n" not in off_ansi.message
    assert "\x1b" not in off_ansi.message
    assert "\x9b" not in off_ansi.message
    assert off_ansi.message.encode("cp437")
    assert "HTTP" in off_ansi.message

    off_ctrl_only = build_version_result(
        "0.0.1", JOKER_MASTER_VERSION_URL, None, fetch_error="\r\n\x1b"
    )
    assert "(skipped)" in off_ctrl_only.message

    flow_res = version_check_flow(
        "0.0.1",
        JOKER_MASTER_VERSION_URL,
        json.dumps({"jokerVersion": "0.2.0", "schemaVersion": 1, "minCompatibleVersion": "0.1.0"}),
    )
    assert flow_res.status == "update_available"
    assert "[breaking update]" in flow_res.message
    assert flow_res.message.encode("cp437")


def test_adapter_fetch_hardening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SKIP_UPDATE_CHECK_ENV, raising=False)
    assert version_check.load_local_version() == dcsctl.__version__

    # UTF-8 BOM in local manifest works on Windows.
    custom_manifest = tmp_path / "version.json"
    custom_manifest.write_bytes(b'\xef\xbb\xbf{"jokerVersion":"0.5.0"}')
    assert version_check.load_local_version(custom_manifest) == "0.5.0"

    ok_body = b"\xef\xbb\xbf" + json.dumps(
        {
            "jokerVersion": "0.2.0",
            "schemaVersion": 1,
            "minCompatibleVersion": "0.0.1",
            "releaseUrl": "https://github.com/range-et/joker_2/releases",
        }
    ).encode("utf-8")
    same_body = json.dumps({"jokerVersion": dcsctl.__version__, "schemaVersion": 1}).encode("utf-8")
    oversized = b"{" + (b" " * (MAX_MANIFEST_BYTES + 16)) + b"}"
    routes = {
        "/update.json": (
            200,
            {"Content-Type": "application/json", "Content-Length": f" {len(ok_body)} "},
            ok_body,
        ),
        "/cl-nonascii.json": (
            200,
            {"Content-Type": "application/json", "Content-Length": "\xb2"},
            same_body,
        ),
        "/cl-nondigit.json": (
            200,
            {"Content-Type": "application/json", "Content-Length": "invalid"},
            same_body,
        ),
        "/cl-huge.json": (
            200,
            {"Content-Type": "application/json", "Content-Length": str(MAX_MANIFEST_BYTES + 10)},
            b"{}",
        ),
        "/stream-huge.json": (200, {"Content-Type": "application/json"}, oversized),
        "/redir.json": (302, {"Location": "/never-hit.json"}, b""),
        "/never-hit.json": (200, {"Content-Type": "application/json"}, ok_body),
        "/err.json": (500, {"Content-Type": "text/plain"}, b"boom"),
    }
    server, base, hits = _start_manifest_server(routes)
    raw_srv, raw_url = _start_raw_tcp_server(b"GARBAGE NOT HTTP\r\n\r\n")
    try:
        manifest = version_check.fetch_remote_manifest(f"{base}/update.json", timeout=2.0)
        assert manifest.joker_version == "0.2.0"

        nonascii_cl = version_check.fetch_remote_manifest(f"{base}/cl-nonascii.json", timeout=2.0)
        assert nonascii_cl.joker_version == dcsctl.__version__
        nondigit_cl = version_check.fetch_remote_manifest(f"{base}/cl-nondigit.json", timeout=2.0)
        assert nondigit_cl.joker_version == dcsctl.__version__

        with pytest.raises(ValueError, match="Invalid timeout"):
            version_check.fetch_remote_manifest(f"{base}/update.json", timeout=float("nan"))
        with pytest.raises(ValueError, match="byte cap"):
            version_check.fetch_remote_manifest(f"{base}/cl-huge.json")
        with pytest.raises(ValueError, match="byte cap"):
            version_check.fetch_remote_manifest(f"{base}/stream-huge.json")
        with pytest.raises(RuntimeError, match="HTTP 302"):
            version_check.fetch_remote_manifest(f"{base}/redir.json")
        assert "/never-hit.json" not in hits
        with pytest.raises(RuntimeError, match="HTTP 500"):
            version_check.fetch_remote_manifest(f"{base}/err.json")
        # Captive portal / garbage TCP response raises RuntimeError (not BadStatusLine).
        with pytest.raises(RuntimeError, match="HTTP error:"):
            version_check.fetch_remote_manifest(raw_url, timeout=2.0)
        assert version_check.launch_check(manifest_url=raw_url, timeout=2.0).status == "info"
    finally:
        server.shutdown()
        server.server_close()
        raw_srv.close()


def test_adapter_https_uppercase_proxy_and_slowloris_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    same_body = json.dumps({"jokerVersion": dcsctl.__version__, "schemaVersion": 1}).encode("utf-8")
    seen_handlers: list[list[type[object]]] = []

    class FakeResp:
        def __init__(self) -> None:
            self.headers: dict[str, str] = {}
            self._buf = io.BytesIO(same_body)

        def read(self, n: int = -1) -> bytes:
            return self._buf.read(n)

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

    seen_timeouts: list[float] = []

    class FakeOpener:
        def open(self, _req: Any, timeout: float = 0.0) -> FakeResp:
            seen_timeouts.append(timeout)
            return FakeResp()

    def fake_build_opener(*handlers: object) -> FakeOpener:
        seen_handlers.append([type(h) for h in handlers])
        return FakeOpener()

    monkeypatch.setattr("urllib.request.build_opener", fake_build_opener)
    https_manifest = version_check.fetch_remote_manifest(JOKER_MASTER_VERSION_URL, timeout=99.0)
    assert https_manifest.joker_version == dcsctl.__version__
    assert seen_handlers[-1] == [NoRedirect]
    assert seen_timeouts[-1] == 15.0

    low_manifest = version_check.fetch_remote_manifest(JOKER_MASTER_VERSION_URL, timeout=0.001)
    assert low_manifest.joker_version == dcsctl.__version__
    assert seen_timeouts[-1] == 0.1

    # Uppercase HTTP://localhost still attaches ProxyHandler({}).
    upper_manifest = version_check.fetch_remote_manifest("HTTP://127.0.0.1:8000/version.json")
    assert upper_manifest.joker_version == dcsctl.__version__
    assert seen_handlers[-1] == [NoRedirect, urllib.request.ProxyHandler]

    # Deterministic deadline check when time already expired before next read.
    ticks = iter([100.0, 105.0])
    monkeypatch.setattr("time.monotonic", lambda: next(ticks))
    with pytest.raises(TimeoutError, match="Manifest download timed out"):
        version_check.fetch_remote_manifest(JOKER_MASTER_VERSION_URL, timeout=2.0)


def test_adapter_real_tcp_slowloris_deadline() -> None:
    # Real local TCP slowloris byte-trickle aborts promptly via read1 + socket deadline.
    stop_drip = threading.Event()
    drip_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    drip_srv.bind(("127.0.0.1", 0))
    drip_srv.listen(2)
    drip_port = drip_srv.getsockname()[1]

    def _drip() -> None:
        try:
            conn, _addr = drip_srv.accept()
        except OSError:
            return
        with conn:
            conn.recv(1024)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4096\r\n\r\n")
            for _ in range(100):
                if stop_drip.is_set():
                    break
                try:
                    conn.sendall(b" ")
                except OSError:
                    break
                stop_drip.wait(0.06)

    drip_thread = threading.Thread(target=_drip, daemon=True)
    drip_thread.start()
    try:
        t0 = time.monotonic()
        with pytest.raises((TimeoutError, OSError)):
            version_check.fetch_remote_manifest(
                f"http://127.0.0.1:{drip_port}/slow.json", timeout=0.25
            )
        assert time.monotonic() - t0 < 1.5
    finally:
        stop_drip.set()
        drip_srv.close()
        drip_thread.join(timeout=1.0)


def test_adapter_check_updates_and_launch_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SKIP_UPDATE_CHECK_ENV, raising=False)
    ok_body = json.dumps({"jokerVersion": "0.2.0", "schemaVersion": 1}).encode("utf-8")
    same_body = json.dumps({"jokerVersion": dcsctl.__version__, "schemaVersion": 1}).encode("utf-8")
    routes = {
        "/update.json": (200, {"Content-Type": "application/json"}, ok_body),
        "/same.json": (200, {"Content-Type": "application/json"}, same_body),
        "/err.json": (500, {"Content-Type": "text/plain"}, b"boom"),
        "/bad.json": (200, {"Content-Type": "application/json"}, b"{not-json"),
    }
    server, base, _hits = _start_manifest_server(routes)
    try:
        upd = version_check.check_updates(local_version="0.0.1", manifest_url=f"{base}/update.json")
        assert upd.status == "update_available"
        assert upd.update_available is True

        cur = version_check.check_updates(manifest_url=f"{base}/same.json")
        assert cur.status == "up_to_date"
        assert cur.ok is True

        off_err = version_check.check_updates(manifest_url=f"{base}/err.json")
        assert off_err.status == "offline"
        assert off_err.fetch_error == "HTTP 500"

        off_bad = version_check.check_updates(manifest_url=f"{base}/bad.json")
        assert off_bad.status == "offline"
        assert off_bad.fetch_error is not None

        with pytest.raises(ValueError, match="Invalid local version"):
            version_check.check_updates(local_version="nope", skip_remote=True)
        with pytest.raises(ValueError, match="Invalid timeout"):
            version_check.check_updates(local_version="0.0.1", timeout=float("nan"))

        # JOKER_SKIP_UPDATE_CHECK skips launch_check, NOT explicit check_updates.
        monkeypatch.setenv(SKIP_UPDATE_CHECK_ENV, "true")
        explicit = version_check.check_updates(manifest_url=f"{base}/update.json")
        assert explicit.status == "update_available"
        skipped = version_check.check_updates(
            manifest_url=f"{base}/update.json", honor_env_skip=True
        )
        assert skipped.status == "offline"
        assert skipped.fetch_error is None
        assert version_check.launch_check(manifest_url=f"{base}/same.json").status == "info"
        monkeypatch.delenv(SKIP_UPDATE_CHECK_ENV, raising=False)

        chk_ok = version_check.launch_check(manifest_url=f"{base}/same.json")
        assert (chk_ok.name, chk_ok.status) == ("Joker 2 version", "ok")

        chk_upd = version_check.launch_check(manifest_url=f"{base}/update.json")
        assert (chk_upd.name, chk_upd.status) == ("Joker 2 version", "info")
        assert "0.2.0" in chk_upd.detail

        chk_err = version_check.launch_check(manifest_url=f"{base}/err.json")
        assert (chk_err.name, chk_err.status) == ("Joker 2 version", "info")
        assert "HTTP 500" in chk_err.detail

        chk_bad = version_check.launch_check(manifest_url="http://example.com/\x9b31m\u2014bad")
        assert chk_bad.status == "info"
        assert chk_bad.detail.startswith("check skipped (")
        assert chk_bad.detail.encode("cp437")
    finally:
        server.shutdown()
        server.server_close()


def test_cli_version_check_and_prod_up_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(chat_cli, "load_dotenv", lambda *_a, **_k: {})
    monkeypatch.setenv(SKIP_UPDATE_CHECK_ENV, "1")
    same_body = json.dumps({"jokerVersion": dcsctl.__version__, "schemaVersion": 1}).encode("utf-8")
    newer_body = json.dumps({"jokerVersion": "9.9.9", "schemaVersion": 1}).encode("utf-8")
    server, base, _hits = _start_manifest_server(
        {
            "/same.json": (200, {"Content-Type": "application/json"}, same_body),
            "/newer.json": (200, {"Content-Type": "application/json"}, newer_body),
        }
    )
    try:
        # Explicit joker2 version-check still checks remote even when JOKER_SKIP_UPDATE_CHECK=1.
        assert chat_cli.main(["version-check", "--manifest-url", f"{base}/same.json"]) == 0
        assert "up to date" in capsys.readouterr().out

        assert (
            chat_cli.main(["version-check", "--manifest-url", f"{base}/newer.json", "--json"]) == 1
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "update_available"
        assert payload["remote_version"] == "9.9.9"

        assert chat_cli.main(["version-check", "--skip-remote"]) == 0
        assert "offline" in capsys.readouterr().out

        assert chat_cli.main(["version-check", "--skip-remote", "--strict"]) == 1
        capsys.readouterr()

        assert chat_cli.main(["version-check", "--manifest-url", "http://example.com/v.json"]) == 2
        assert "VERSION CHECK ERROR:" in capsys.readouterr().err

        assert (
            chat_cli.main(
                ["version-check", "--manifest-url", "https://bob:s3cr3t@example.com/v.json"]
            )
            == 2
        )
        cred_err = capsys.readouterr().err
        assert "embedded credentials" in cred_err
        assert "s3cr3t" not in cred_err

        assert chat_cli.main(["version-check", "--local-version", "not-semver"]) == 2
        assert "VERSION CHECK ERROR:" in capsys.readouterr().err

        assert (
            chat_cli.main(["version-check", "--local-manifest", str(tmp_path / "missing.json")])
            == 2
        )
        assert "VERSION CHECK ERROR:" in capsys.readouterr().err

        assert chat_cli.main(["version-check", "--timeout", "nan"]) == 2
        assert "VERSION CHECK ERROR:" in capsys.readouterr().err
    finally:
        server.shutdown()
        server.server_close()

    # Prod up runs version_check.launch_check; dev profile and --skip-update-check bypass it.
    monkeypatch.setattr(launcher, "dcs_running", lambda: False)
    monkeypatch.setattr(launcher, "preflight", lambda *_a, **_k: [])
    called: list[str] = []

    def fake_launch_check() -> launcher.LaunchCheck:
        called.append("checked")
        return launcher.LaunchCheck(
            name="Joker 2 version",
            status="ok",
            detail=f"Joker 2 is up to date ({dcsctl.__version__}).",
        )

    monkeypatch.setattr(version_check, "launch_check", fake_launch_check)
    # --home overrides DCSCTL_PROFILE=dev; --profile dev skips the check.
    monkeypatch.setenv("DCSCTL_PROFILE", "dev")
    home = tmp_path / "prod_home"

    assert chat_cli.main(["--home", str(home), "up", "--check"]) == 0
    assert "[ok] Joker 2 version:" in capsys.readouterr().out
    assert called == ["checked"]

    assert (
        chat_cli.main(
            ["--home", str(home), "--profile", "prod", "up", "--check", "--skip-update-check"]
        )
        == 0
    )
    assert "Joker 2 version" not in capsys.readouterr().out
    assert called == ["checked"]

    assert chat_cli.main(["--home", str(home), "--profile", "dev", "up", "--check"]) == 0
    assert "Joker 2 version" not in capsys.readouterr().out
    assert called == ["checked"]


def test_build_script_version_parity_and_version_check_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("joker_build_vc_test", repo / "scripts/build.py")
    assert spec is not None
    assert spec.loader is not None
    mod: Any = importlib.util.module_from_spec(spec)
    sys.modules["joker_build_vc_test"] = mod
    spec.loader.exec_module(mod)

    fake_repo = tmp_path / "repo"
    (fake_repo / "src" / "dcsctl" / "assets").mkdir(parents=True)
    site_out = fake_repo / "build" / "site"
    site_out.mkdir(parents=True)
    valid_bytes = json.dumps(
        {
            "jokerVersion": "0.0.1",
            "schemaVersion": 1,
            "minCompatibleVersion": "0.0.1",
            "manifestUrl": JOKER_MASTER_VERSION_URL,
            "releaseUrl": JOKER_DEFAULT_RELEASE_URL,
        }
    ).encode("utf-8")
    (fake_repo / "version.json").write_bytes(valid_bytes)
    (fake_repo / "src" / "dcsctl" / "assets" / "version.json").write_bytes(valid_bytes)
    (site_out / "version.json").write_bytes(valid_bytes)
    (fake_repo / "pyproject.toml").write_text('[project]\nversion = "0.0.1"\n', encoding="utf-8")
    monkeypatch.setattr(mod, "REPO_ROOT", fake_repo)
    assert mod._check_version_parity(site_out) == []

    # Malformed JSON & non-object JSON return structured errors without crashing.
    (fake_repo / "version.json").write_bytes(b"{bad")
    assert any("valid UTF-8 JSON" in e for e in mod._check_version_parity(site_out))
    (fake_repo / "version.json").write_bytes(b"[]")
    assert any("JSON object" in e for e in mod._check_version_parity(site_out))

    # Schema / URL / version mismatch checks.
    bad_fields = json.dumps(
        {
            "jokerVersion": "bad",
            "schemaVersion": True,
            "minCompatibleVersion": "nope",
            "manifestUrl": "https://[::1/version.json",
            "releaseUrl": "https://example.com/v1\u2014beta",
        }
    ).encode("utf-8")
    (fake_repo / "version.json").write_bytes(bad_fields)
    (fake_repo / "src" / "dcsctl" / "assets" / "version.json").write_bytes(bad_fields)
    (site_out / "version.json").write_bytes(bad_fields)
    field_errs = mod._check_version_parity(site_out)
    assert len(field_errs) == 5

    # cmd_version_check missing design-tokens: SKIP in non-strict, BuildError in strict.
    ran_missing: list[list[str]] = []
    monkeypatch.setattr(mod, "_run", lambda cmd, **_k: ran_missing.append(list(cmd)))
    monkeypatch.setattr(mod, "_resolve_uv", lambda: "uv")
    mod.cmd_version_check(mod.BuildOptions(check=False))
    assert len(ran_missing) == 1
    assert "--strict" not in ran_missing[0]
    with pytest.raises(mod.BuildError, match="missing design-tokens"):
        mod.cmd_version_check(mod.BuildOptions(check=True))

    # cmd_version_check runs BOTH joker2 and monad without short-circuiting on first error.
    ran: list[list[str]] = []

    def fail_first(cmd: list[str], **_k: object) -> None:
        ran.append(list(cmd))
        if len(ran) == 1:
            raise mod.BuildError("joker2 update available")

    monkeypatch.setattr(mod, "_run", fail_first)
    (fake_repo / "design-tokens" / "src").mkdir(parents=True)
    (fake_repo / "design-tokens" / "src" / "version_check.py").write_text("", encoding="utf-8")
    with pytest.raises(mod.BuildError, match="joker2"):
        mod.cmd_version_check(mod.BuildOptions(check=True))
    assert len(ran) == 2
    assert ran[0][-2:] == ["version-check", "--strict"]
    assert "--strict" in ran[1]


_PRE_ID = st.one_of(
    st.integers(min_value=0, max_value=50).map(str),
    st.sampled_from(["alpha", "beta", "rc", "a1", "0a"]),
)
_SEMVER = st.builds(
    lambda maj, mn, pat, pre, bld: (
        f"{maj}.{mn}.{pat}" + (f"-{'.'.join(pre)}" if pre else "") + (f"+{bld}" if bld else "")
    ),
    st.integers(min_value=0, max_value=20),
    st.integers(min_value=0, max_value=20),
    st.integers(min_value=0, max_value=20),
    st.lists(_PRE_ID, min_size=0, max_size=3),
    st.sampled_from(["", "build.1", "abc-9"]),
)


@given(a=_SEMVER, b=_SEMVER, c=_SEMVER)
def test_property_semver_total_order_and_invariants(a: str, b: str, c: str) -> None:
    assert is_valid_semver(a)
    assert compare_semver(a, a) == 0
    assert compare_semver(a, f"v{a}") == 0
    ab = compare_semver(a, b)
    assert ab == -compare_semver(b, a)
    if ab <= 0 and compare_semver(b, c) <= 0:
        assert compare_semver(a, c) <= 0
    base = a.split("+", 1)[0]
    assert compare_semver(a, f"{base}+meta.9") == 0
    core = base.split("-", 1)[0]
    assert compare_semver(f"{core}-alpha", core) == -1


@given(
    ver=_SEMVER,
    schema=st.one_of(st.none(), st.integers(min_value=1, max_value=99)),
    pad=st.sampled_from(["", " ", "\t"]),
    path=st.from_regex(r"[a-z0-9/_.-]{1,24}", fullmatch=True),
)
def test_property_manifest_and_url_roundtrip(
    ver: str, schema: int | None, pad: str, path: str
) -> None:
    url = f"https://range-et.github.io/{path}"
    assert validate_manifest_url(f"{pad}{url}{pad}") == url
    payload: dict[str, object] = {"jokerVersion": f"{pad}{ver}{pad}", "releaseUrl": url}
    if schema is not None:
        payload["schemaVersion"] = schema
    manifest = parse_version_manifest(json.dumps(payload))
    assert manifest.joker_version == ver
    assert manifest.schema_version == schema
    assert manifest.release_url == url

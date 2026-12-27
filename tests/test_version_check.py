# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit, HTTP integration, and CLI tests for Joker 2 prod version / update checks."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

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


def test_core_semver_status_url_and_manifest_parsing() -> None:
    assert is_valid_semver("0.0.1") is True
    assert is_valid_semver(" v1.2.3-rc.1+build.4 ") is True
    assert is_valid_semver("01.2.3") is False
    assert is_valid_semver("1.2") is False
    assert is_valid_semver("") is False

    assert compare_semver("0.0.1", "0.1.0") == -1
    assert compare_semver("0.2.0", "0.1.9") == 1
    assert compare_semver("v1.2.3", "1.2.3-alpha.1+7") == 0
    with pytest.raises(ValueError, match="Invalid SemVer"):
        compare_semver("bad", "1.0.0")
    with pytest.raises(ValueError, match="Invalid SemVer"):
        compare_semver("1.0.0", "bad")

    assert evaluate_version_status("0.0.1", "") == "offline"
    assert evaluate_version_status("0.0.1", "   ") == "offline"
    assert evaluate_version_status("0.0.1", "0.1.0") == "update_available"
    assert evaluate_version_status("0.1.0", "0.1.0") == "up_to_date"
    assert evaluate_version_status("0.2.0", "0.1.0") == "up_to_date"
    with pytest.raises(ValueError, match="Invalid local version"):
        evaluate_version_status("bad", "0.1.0")

    assert validate_manifest_url(f" {JOKER_MASTER_VERSION_URL} ") == JOKER_MASTER_VERSION_URL
    assert validate_manifest_url("http://127.0.0.1:8080/version.json") == (
        "http://127.0.0.1:8080/version.json"
    )
    assert validate_manifest_url("http://localhost/version.json") == "http://localhost/version.json"
    for bad_url in (
        "",
        "http://example.com/version.json",
        "file:///etc/passwd",
        "https://user:pass@range-et.github.io/joker_2/version.json",
        "https://:pass@range-et.github.io/joker_2/version.json",
        "https:///no-host",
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

    fallback = parse_version_manifest(
        json.dumps(
            {
                "jokerVersion": "0.1.0",
                "schemaVersion": True,
                "minCompatibleVersion": "bad",
                "releaseUrl": "http://insecure.example/releases",
            }
        )
    )
    assert fallback.schema_version is None
    assert fallback.min_compatible_version is None
    assert fallback.release_url == JOKER_DEFAULT_RELEASE_URL

    non_str_rel = parse_version_manifest(
        json.dumps({"jokerVersion": "0.1.0", "schemaVersion": 0, "releaseUrl": 42})
    )
    assert non_str_rel.schema_version is None
    assert non_str_rel.release_url == JOKER_DEFAULT_RELEASE_URL

    cred_rel = parse_version_manifest(
        json.dumps(
            {"jokerVersion": "0.1.0", "releaseUrl": "https://u:p@github.com/range-et/joker_2"}
        )
    )
    assert cred_rel.release_url == JOKER_DEFAULT_RELEASE_URL


def test_build_version_result_and_compiled_flow() -> None:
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

    upd_break = build_version_result(
        "0.0.1",
        JOKER_MASTER_VERSION_URL,
        VersionManifest(joker_version="0.2.0", min_compatible_version="0.1.0"),
    )
    assert "[breaking update]" in upd_break.message

    off_skip = build_version_result("0.0.1", JOKER_MASTER_VERSION_URL, None)
    assert off_skip.status == "offline"
    assert "skipped" in off_skip.message

    off_err = build_version_result("0.0.1", JOKER_MASTER_VERSION_URL, None, fetch_error="HTTP 503")
    assert "HTTP 503" in off_err.message
    assert off_err.fetch_error == "HTTP 503"

    flow_res = version_check_flow(
        "0.0.1",
        JOKER_MASTER_VERSION_URL,
        json.dumps({"jokerVersion": "0.2.0", "schemaVersion": 1, "minCompatibleVersion": "0.1.0"}),
    )
    assert flow_res.status == "update_available"
    assert "[breaking update]" in flow_res.message


def test_adapter_fetch_hardening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SKIP_UPDATE_CHECK_ENV, raising=False)
    assert version_check.load_local_version() == dcsctl.__version__

    custom_manifest = tmp_path / "version.json"
    custom_manifest.write_text(json.dumps({"jokerVersion": "0.5.0"}), encoding="utf-8")
    assert version_check.load_local_version(custom_manifest) == "0.5.0"

    ok_body = json.dumps(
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
            {"Content-Type": "application/json", "Content-Length": str(len(ok_body))},
            ok_body,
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
    try:
        manifest = version_check.fetch_remote_manifest(f"{base}/update.json", timeout=2.0)
        assert manifest.joker_version == "0.2.0"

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
    finally:
        server.shutdown()
        server.server_close()

    # HTTPS URL path uses NoRedirect without ProxyHandler override.
    seen_handlers: list[type[object]] = []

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

    class FakeOpener:
        def open(self, _req: Any, timeout: float = 0.0) -> FakeResp:
            assert 0.1 <= timeout <= 15.0
            return FakeResp()

    def fake_build_opener(*handlers: object) -> FakeOpener:
        seen_handlers.extend(type(h) for h in handlers)
        return FakeOpener()

    monkeypatch.setattr("urllib.request.build_opener", fake_build_opener)
    https_manifest = version_check.fetch_remote_manifest(JOKER_MASTER_VERSION_URL, timeout=99.0)
    assert https_manifest.joker_version == dcsctl.__version__
    assert seen_handlers == [NoRedirect]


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

        monkeypatch.setenv(SKIP_UPDATE_CHECK_ENV, "true")
        skipped = version_check.check_updates(manifest_url=f"{base}/update.json")
        assert skipped.status == "offline"
        assert skipped.fetch_error is None
        monkeypatch.delenv(SKIP_UPDATE_CHECK_ENV, raising=False)

        chk_ok = version_check.launch_check(manifest_url=f"{base}/same.json")
        assert (chk_ok.name, chk_ok.status) == ("Joker 2 version", "ok")

        chk_upd = version_check.launch_check(manifest_url=f"{base}/update.json")
        assert (chk_upd.name, chk_upd.status) == ("Joker 2 version", "info")
        assert "0.2.0" in chk_upd.detail

        chk_bad = version_check.launch_check(manifest_url="http://example.com/version.json")
        assert chk_bad.status == "info"
        assert chk_bad.detail.startswith("check skipped (")
    finally:
        server.shutdown()
        server.server_close()


def test_cli_version_check_and_prod_up_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(SKIP_UPDATE_CHECK_ENV, raising=False)
    same_body = json.dumps({"jokerVersion": dcsctl.__version__, "schemaVersion": 1}).encode("utf-8")
    newer_body = json.dumps({"jokerVersion": "9.9.9", "schemaVersion": 1}).encode("utf-8")
    server, base, _hits = _start_manifest_server(
        {
            "/same.json": (200, {"Content-Type": "application/json"}, same_body),
            "/newer.json": (200, {"Content-Type": "application/json"}, newer_body),
        }
    )
    try:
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
    monkeypatch.delenv("DCSCTL_PROFILE", raising=False)
    home = tmp_path / "prod_home"

    assert chat_cli.main(["--home", str(home), "--profile", "prod", "up", "--check"]) == 0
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
    manifest_bytes = json.dumps({"jokerVersion": "0.0.1"}).encode("utf-8")
    (fake_repo / "version.json").write_bytes(manifest_bytes)
    (fake_repo / "src" / "dcsctl" / "assets" / "version.json").write_bytes(manifest_bytes)
    (site_out / "version.json").write_bytes(manifest_bytes)
    (fake_repo / "pyproject.toml").write_text('[project]\nversion = "0.0.1"\n', encoding="utf-8")
    monkeypatch.setattr(mod, "REPO_ROOT", fake_repo)

    assert mod._check_version_parity(site_out) == []

    (site_out / "version.json").write_bytes(b"{}")
    (fake_repo / "pyproject.toml").write_text('[project]\nversion = "9.9.9"\n', encoding="utf-8")
    errs = mod._check_version_parity(site_out)
    assert len(errs) == 2

    ran: list[list[str]] = []
    monkeypatch.setattr(mod, "_run", lambda cmd, **_k: ran.append(list(cmd)))
    monkeypatch.setattr(mod, "_resolve_uv", lambda: "uv")
    (fake_repo / "design-tokens" / "src").mkdir(parents=True)
    (fake_repo / "design-tokens" / "src" / "version_check.py").write_text("", encoding="utf-8")
    mod.cmd_version_check(mod.BuildOptions(check=True))
    assert len(ran) == 2
    assert ran[0][-2:] == ["version-check", "--strict"]
    assert "--strict" in ran[1]

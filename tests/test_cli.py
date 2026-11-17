# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI behaviour through ``main()`` with synthetic fixtures only."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from dcsctl import cli
from dcsctl.adapters import controllers, dcs_paths
from dcsctl.cli import main


def run_json(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = main([*argv, "--json"])
    out = capsys.readouterr().out
    envelope: dict[str, Any] = json.loads(out)
    assert set(envelope) == {"schema_version", "command", "ok", "result", "error"}
    assert envelope["schema_version"] == 1
    assert envelope["ok"] is (code == 0)
    return code, envelope


def test_capabilities_are_reported_honestly(capsys: pytest.CaptureFixture[str]) -> None:
    code, env = run_json(capsys, "capabilities")
    assert code == 0
    status = {c["id"]: c["status"] for c in env["result"]["capabilities"]}
    assert status["axis.analyze"] == "available"
    assert status["devices.list"] == "available"
    assert status["bindings.audit"] == "not_implemented"
    assert status["bindings.edit"] == "not_implemented"


def test_native_export_audit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "device.html"
    path.write_text("<tr><td>JOY_X</td><td>Roll</td><td>Axes</td><td>a2</td></tr>")
    code, env = run_json(capsys, "bindings", "audit-export", str(path))
    assert code == 0
    assert env["result"]["assigned_combos"] == 1
    assert env["result"]["conflicts"] == []


def test_axis_analyze_clean_stick(capsys: pytest.CaptureFixture[str], fixtures: Path) -> None:
    code, env = run_json(capsys, "axis", "analyze", str(fixtures / "axis/stick_pitch.json"))
    assert code == 0
    assert env["command"] == "axis.analyze"
    assert env["error"] is None
    assert env["result"]["findings"] == []
    assert env["result"]["suggested_deadzone_percent"] == 1


def test_axis_analyze_worn_rudder(capsys: pytest.CaptureFixture[str], fixtures: Path) -> None:
    # Range 0..1023: normalised = 2v/1023 - 1. Sweep low 30, rest 536..546, mean 540.2.
    _, env = run_json(capsys, "axis", "analyze", str(fixtures / "axis/worn_rudder.json"))
    result = env["result"]
    assert result["findings"] == [
        {"code": "low_end_not_reached", "value": -0.941349},  # -963/1023
        {"code": "rest_noise", "value": 0.01955},  # 20/1023
        {"code": "center_offset", "value": 0.056109},  # 57.4/1023
    ]
    assert result["rest_peak_deviation"] == 0.067449  # 69/1023
    assert result["suggested_deadzone_percent"] == 7


def test_axis_analyze_human_output(capsys: pytest.CaptureFixture[str], fixtures: Path) -> None:
    assert main(["axis", "analyze", str(fixtures / "axis/worn_rudder.json")]) == 0
    out = capsys.readouterr().out
    assert "Synthetic pedals / Rz (self-centering)" in out
    assert "suggested deadzone: 7% of half-range" in out
    assert "rest position off center by +5.61%" in out


def test_axis_analyze_rejects_invalid_recording(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"schema_version": 1, "sweep": [1.5]}', encoding="utf-8")
    code, env = run_json(capsys, "axis", "analyze", str(bad))
    assert code == 3
    assert env["result"] is None
    assert env["error"]["code"] == "invalid_input"
    assert "sweep.0: Input should be a valid integer" in env["error"]["details"]
    assert any(d.startswith("device:") for d in env["error"]["details"])


def test_axis_analyze_rejects_non_json(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff\xfe not json")
    code, env = run_json(capsys, "axis", "analyze", str(bad))
    assert (code, env["error"]["code"]) == (3, "invalid_input")


def test_axis_analyze_refuses_oversized_input(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    fixtures: Path,
) -> None:
    path = fixtures / "axis/stick_pitch.json"
    monkeypatch.setattr(cli, "MAX_INPUT_BYTES", path.stat().st_size - 1)
    code, env = run_json(capsys, "axis", "analyze", str(path))
    assert (code, env["error"]["code"]) == (3, "invalid_input")
    assert "larger than" in env["error"]["message"]


def test_axis_analyze_missing_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code = main(["axis", "analyze", str(tmp_path / "missing.json")])
    assert code == 4
    assert capsys.readouterr().err.startswith("error[not_found]: File not found")


def test_dcs_locate_lists_only_dcs_user_dirs(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    saved = tmp_path / "Saved Games ✈ Ünïcode"
    (saved / "DCS.openbeta" / "Config" / "Input" / "F-15C").mkdir(parents=True)
    (saved / "DCS.openbeta" / "Config" / "Input" / "P-51D").mkdir()
    (saved / "DCS.openbeta" / "Config" / "Input" / "notes.txt").write_text("x", encoding="utf-8")
    (saved / "DCS").mkdir()
    (saved / "DCS-BIOS").mkdir()
    (saved / "dcs.txt").write_text("not a dir", encoding="utf-8")
    before = sorted(p.relative_to(saved) for p in saved.rglob("*"))

    code, env = run_json(capsys, "dcs", "locate", "--saved-games", str(saved))

    assert code == 0
    assert env["result"]["saved_games"] == str(saved)
    assert env["result"]["user_dirs"] == [
        {
            "name": "DCS",
            "path": str(saved / "DCS"),
            "has_input_config": False,
            "input_profiles": [],
        },
        {
            "name": "DCS.openbeta",
            "path": str(saved / "DCS.openbeta"),
            "has_input_config": True,
            "input_profiles": ["F-15C", "P-51D"],
        },
    ]
    assert sorted(p.relative_to(saved) for p in saved.rglob("*")) == before


def test_dcs_locate_human_output(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    (tmp_path / "DCS" / "Config" / "Input" / "F-15C").mkdir(parents=True)
    assert main(["dcs", "locate", "--saved-games", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "DCS: Config/Input present" in out
    assert "input profiles: F-15C" in out


def test_dcs_locate_empty_and_missing(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["dcs", "locate", "--saved-games", str(tmp_path)]) == 0
    assert "No DCS user directories" in capsys.readouterr().out
    code, env = run_json(capsys, "dcs", "locate", "--saved-games", str(tmp_path / "nope"))
    assert (code, env["error"]["code"]) == (4, "not_found")


def test_dcs_locate_reports_io_errors(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(saved_games: Path) -> None:
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(dcs_paths, "find_dcs_user_dirs", denied)
    code, env = run_json(capsys, "dcs", "locate", "--saved-games", str(tmp_path))
    assert (code, env["error"]["code"]) == (7, "io_error")


def test_dcs_locate_needs_windows_for_discovery(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    code, env = run_json(capsys, "dcs", "locate")
    assert (code, env["error"]["code"]) == (6, "unsupported_platform")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows known-folder API")
def test_saved_games_known_folder_resolves_on_windows() -> None:
    path = dcs_paths.saved_games_dir()
    assert path.is_absolute()
    assert path.is_dir()


def test_devices_list_handles_no_devices_and_unsupported_platform(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    with monkeypatch.context() as patch:
        patch.setattr(controllers, "enumerate_controllers", lambda: ())
        code, env = run_json(capsys, "devices", "list")
        assert code == 0
        assert env["result"] == {"devices": []}
    monkeypatch.setattr(sys, "platform", "linux")
    code, env = run_json(capsys, "devices", "list")
    assert code == 6
    assert env["error"]["code"] == "unsupported_platform"


def test_bindings_audit_is_not_implemented(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bindings", "audit", "--aircraft", "F-15C"]) == 5
    assert "bindings.audit is not implemented yet" in capsys.readouterr().err


def test_usage_errors_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    for argv in ([], ["axis"], ["bindings", "audit"], ["nope"]):
        with pytest.raises(SystemExit) as exc:
            main(argv)
        assert exc.value.code == 2
    capsys.readouterr()


def test_module_entry_point_runs_as_a_process() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "dcsctl", "capabilities", "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["command"] == "capabilities"

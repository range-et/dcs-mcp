# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI integration tests for inspection, transaction commands and runtime adapters."""

import json
from pathlib import Path

import pytest

from dcsctl.adapters import actions, bios, controllers, transactions
from dcsctl.cli import main
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl
from dcsctl.core.models import AxisRecording


def test_binding_inspect_preview_apply_restore_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())
    relative = "TEST/joystick/Stick.diff.lua"
    file = tmp_path / "Config" / "Input" / relative
    file.parent.mkdir(parents=True)
    original = (
        b'local diff={axisDiffs={a1={name="Pitch",'
        b"changed={{filter={deadzone=0.02}}}}}}\r\nreturn diff\r\n"
    )
    file.write_bytes(original)
    base = ["--dcs-dir", str(tmp_path), "--json"]
    assert main(["bindings", "inspect", "--aircraft", "TEST", *base]) == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result["effective_bindings"] is False
    assert result["files"][0]["changes"][0]["name"] == "Pitch"
    assert main(["bindings", "reference", "--aircraft", "TEST", *base]) == 0
    capsys.readouterr()
    plan = {
        "schema_version": 1,
        "files": [
            {
                "relative_path": relative,
                "sha256": transactions.digest(original),
                "changes": [
                    {"path": ["axisDiffs", "a1", "changed", 1, "filter", "deadzone"], "value": 0.05}
                ],
            }
        ],
    }
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan))
    assert main(["bindings", "preview", str(plan_file), *base]) == 0
    assert "0.05" in json.loads(capsys.readouterr().out)["result"]["diff"]
    assert file.read_bytes() == original
    assert main(["bindings", "apply", str(plan_file), *base]) == 0
    backup = json.loads(capsys.readouterr().out)["result"]["backup_id"]
    assert file.read_bytes() == original.replace(b".02", b".05")
    assert main(["bindings", "restore", backup, *base]) == 0
    capsys.readouterr()
    assert file.read_bytes() == original
    assert main(["bindings", "recover", *base]) == 0
    assert json.loads(capsys.readouterr().out)["result"]["recovered"] == []


@pytest.mark.parametrize("aircraft", ["../escape", "MISSING"])
def test_inspection_errors_are_enveloped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], aircraft: str
) -> None:
    assert main(
        ["bindings", "inspect", "--aircraft", aircraft, "--dcs-dir", str(tmp_path), "--json"]
    ) in (3, 4)
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_bad_plan_error_is_enveloped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "plan.json"
    file.write_text('{"schema_version":999}')
    assert main(["bindings", "preview", str(file), "--dcs-dir", str(tmp_path), "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_input"


def test_bios_and_telemetry_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = BiosCatalog(
        aircraft="TEST",
        modules=("Test",),
        definition_hashes={},
        controls=(
            BiosControl(
                identifier="LIGHT",
                module="Test",
                category="Panel",
                description="Light",
                inputs=(),
                outputs=(),
            ),
        ),
    )
    monkeypatch.setattr(bios, "load_catalog", lambda *args: catalog)
    assert (
        main(["bios", "controls", "--aircraft", "TEST", "--dcs-dir", str(tmp_path), "--json"]) == 0
    )
    assert json.loads(capsys.readouterr().out)["result"]["controls"][0]["identifier"] == "LIGHT"
    monkeypatch.setattr(bios, "snapshot", lambda *args: {"state": "no_data"})
    assert (
        main(["telemetry", "snapshot", "--aircraft", "TEST", "--dcs-dir", str(tmp_path), "--json"])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["result"]["state"] == "no_data"


def test_action_cli_passes_opt_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def action(path: Path, aircraft: str, value: int, allow: bool) -> dict[str, bool]:
        assert (path, aircraft, value, allow) == (tmp_path, "P-51D", 1, True)
        return {"confirmed": True}

    monkeypatch.setattr(actions, "set_light", action)
    assert (
        main(
            [
                "cockpit",
                "lights",
                "--aircraft",
                "P-51D",
                "--value",
                "1",
                "--allow-live",
                "--dcs-dir",
                str(tmp_path),
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["result"]["confirmed"] is True


def test_axis_sample_writes_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = AxisRecording(
        schema_version=1,
        device="Test",
        axis="x",
        logical_min=0,
        logical_max=100,
        self_centering=False,
        sweep=(0, 50, 100),
    )
    monkeypatch.setattr(controllers, "sample", lambda *args: record)
    path = tmp_path / "recording.json"
    args = ["axis", "sample", "--device", "test", "--axis", "x", "--output", str(path), "--json"]
    assert main(args) == 0
    capsys.readouterr()
    assert json.loads(path.read_text())["sweep"] == [0, 50, 100]
    assert main(args) == 7
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "io_error"

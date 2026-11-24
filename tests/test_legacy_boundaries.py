# SPDX-License-Identifier: GPL-3.0-or-later
"""Failure-path contracts for existing adapters and deterministic core boundaries."""

import ctypes
import importlib
import io
import json
import os
import runpy
import sys
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dcsctl import cli
from dcsctl.adapters import (
    actions,
    bindings,
    bios,
    controllers,
    dcs_paths,
    dcs_runtime,
    hook_install,
    transactions,
    tx16s_hid,
)
from dcsctl.core import binding_edit, capabilities, input_export
from dcsctl.core.axis import analyze_axis
from dcsctl.core.errors import InvalidInputError, IoError, NotFoundError, UnsupportedPlatformError
from dcsctl.core.lua_data import parse
from dcsctl.core.models import AxisRecording


def test_entrypoint_preserves_cli_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "main", lambda: 23)
    with pytest.raises(SystemExit) as error:
        runpy.run_module("dcsctl", run_name="__main__")
    assert error.value.code == 23


def test_core_invalid_edit_shapes_and_ignored_untouched_data() -> None:
    binding_edit._filter({"invert": True})
    with pytest.raises(InvalidInputError, match="command must"):
        binding_edit._command(1, axis=False)
    with pytest.raises(InvalidInputError, match="group must"):
        binding_edit.validate_edits(parse("return {keyDiffs=1}"), [("keyDiffs",)], {"d1"})
    before = parse(
        "return {keyDiffs=1, axisDiffs={[1]={},a1=2,a2={added=3},"
        'a3={added={1,{key="X",reformers=2}}}}}'
    )
    assert binding_edit._combinations(before, ("added",)) == {"a2": set(), "a3": set()}
    with pytest.raises(InvalidInputError, match="does not exist"):
        parse("return {x=1}").at(("missing",))
    document = parse("return {x={nested=1}}")
    document.value["x"] = 1  # A consumer invalidated the cached span's ancestry.
    with pytest.raises(InvalidInputError, match="Invalid edit path"):
        document.scalar_edit(("x", "nested"), 2)
    with pytest.raises(InvalidInputError, match="Number exceeds size limit"):
        parse("return {x=" + "1" * 5000 + "}")
    with pytest.raises(InvalidInputError, match="No valid"):
        input_export.command_rows("Outside table text")
    with pytest.raises(UnsupportedPlatformError):
        capabilities.require("devices.list", "unsupported")


def test_hid_backend_import_and_platform_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = object()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(importlib, "import_module", lambda name: expected)
    assert tx16s_hid._api() is expected
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(UnsupportedPlatformError):
        tx16s_hid._api()


def test_winmm_declares_abi_and_resolves_registry_names(monkeypatch: pytest.MonkeyPatch) -> None:
    api = SimpleNamespace(
        joyGetDevCapsW=MagicMock(), joyGetPosEx=MagicMock(), joyGetNumDevs=MagicMock()
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: api, raising=False)
    assert controllers._api() is api
    assert len(api.joyGetDevCapsW.argtypes) == 3
    registry = SimpleNamespace(
        OpenKey=MagicMock(),
        QueryValueEx=MagicMock(return_value=("OEM name", 1)),
        HKEY_CURRENT_USER=1,
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    caps = controllers.JoyCaps()
    caps.name = "Fallback"
    assert controllers._name(caps) == "OEM name"
    registry.OpenKey.side_effect = OSError("missing key")
    assert controllers._name(caps) == "Fallback"
    monkeypatch.setattr(sys, "platform", "linux")
    assert controllers._name(caps) == "Fallback"


def test_known_folder_failure_frees_native_pointer(monkeypatch: pytest.MonkeyPatch) -> None:
    # ctypes.wintypes uses host C longs; emulate Windows' fixed-width DWORD on Linux.
    monkeypatch.setattr(wintypes, "DWORD", ctypes.c_uint32)
    call = MagicMock(return_value=-1)
    free = MagicMock()
    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(
            shell32=SimpleNamespace(SHGetKnownFolderPath=call),
            ole32=SimpleNamespace(CoTaskMemFree=free),
        ),
        raising=False,
    )
    function = vars(dcs_paths).get("_known_folder_saved_games")
    if function is None:
        monkeypatch.setattr(sys, "platform", "win32")
        function = runpy.run_path(dcs_paths.__file__)["_known_folder_saved_games"]
    with pytest.raises(NotFoundError, match="HRESULT"):
        function()
    free.assert_called_once()
    monkeypatch.setattr(sys, "platform", "linux")
    namespace = runpy.run_path(dcs_paths.__file__)
    with pytest.raises(UnsupportedPlatformError):
        namespace["saved_games_dir"]()


def test_known_folder_success_frees_pointer_on_every_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wintypes, "DWORD", ctypes.c_uint32)
    monkeypatch.setattr(sys, "platform", "win32")
    free = MagicMock()
    buffer = ctypes.create_unicode_buffer(str(tmp_path))

    def get_path(_guid: object, _flags: int, _token: object, result: object) -> int:
        pointer = ctypes.cast(result, ctypes.POINTER(ctypes.c_void_p))  # type: ignore[arg-type]
        pointer[0] = ctypes.addressof(buffer)
        return 0

    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(
            shell32=SimpleNamespace(SHGetKnownFolderPath=MagicMock(side_effect=get_path)),
            ole32=SimpleNamespace(CoTaskMemFree=free),
        ),
        raising=False,
    )
    namespace = runpy.run_path(dcs_paths.__file__)
    assert namespace["saved_games_dir"]() == tmp_path
    free.assert_called_once()


@pytest.mark.parametrize("clock", ["nan", "-1", "oops", ""])
def test_bridge_rejects_bad_clocks_before_writing(tmp_path: Path, clock: str) -> None:
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text(
        f"protocol=1\nsession=one\nrequest_seq=0\nreal_time={clock}\n"
    )
    with pytest.raises(InvalidInputError, match="Malformed"):
        dcs_runtime.send_request(tmp_path, "pause")
    assert not (folder / "request.txt").exists()


def test_bridge_unknown_and_stale_refused(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match="Unknown"):
        dcs_runtime.send_request(tmp_path, "anything arbitrary")
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    path = folder / "status.txt"
    path.write_text("protocol=1\nsession=one\nrequest_seq=0\nreal_time=1\n")
    os.utime(path, (1, 1))
    with pytest.raises(InvalidInputError, match="stale"):
        dcs_runtime.send_request(tmp_path, "pause")


def test_screenshot_absent_folder_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dcs_runtime, "send_request", lambda *_args: None)
    monkeypatch.setattr(dcs_runtime, "wait_for", lambda predicate, *_args: predicate())
    with pytest.raises(IoError, match="No game screenshot"):
        dcs_runtime.game_screenshot(tmp_path, "test", tmp_path / "output")


def test_bios_definition_links_and_io_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_resolve = Path.resolve
    monkeypatch.setattr(
        Path,
        "resolve",
        lambda p: tmp_path.parent / "outside.json" if p.name == "linked.json" else real_resolve(p),
    )
    with pytest.raises(InvalidInputError, match="escapes"):
        bios._document(tmp_path, "linked")
    monkeypatch.setattr(Path, "open", MagicMock(side_effect=PermissionError("locked")))
    with pytest.raises(IoError, match="Cannot read"):
        bios._document(tmp_path, "locked")


def test_bios_catalogue_caps_total_control_count(tmp_path: Path) -> None:
    (tmp_path / "AircraftAliases.json").write_text('{"TEST":["Test"]}')
    (tmp_path / "MetadataStart.json").write_text("{}")
    (tmp_path / "MetadataEnd.json").write_text("{}")
    document = {"Group": {str(i): {"identifier": f"CTRL{i}"} for i in range(10001)}}
    (tmp_path / "Test.json").write_text(json.dumps(document))
    with pytest.raises(InvalidInputError, match="Too many"):
        bios.load_catalog(tmp_path, "TEST")


def test_binding_reference_display_tolerates_optional_shapes() -> None:
    assert "override reference" in bindings.reference({"aircraft": "TEST"})
    assert "device" in bindings.reference(
        {"aircraft": "TEST", "files": [None, {"device": "device"}]}
    )


def test_cli_nonterminal_errors_and_permission_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = io.StringIO()
    monkeypatch.setattr(sys, "stdout", output)
    assert cli.main(["capabilities", "--json"]) == 0
    assert json.loads(output.getvalue())["ok"]
    monkeypatch.setattr(Path, "open", MagicMock(side_effect=PermissionError("locked")))
    assert cli.main(["axis", "analyze", str(tmp_path / "data.json")]) == 7


def test_hook_paths_and_empty_uninstall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())
    with pytest.raises(InvalidInputError, match="escapes"):
        hook_install._safe(tmp_path / "profile", tmp_path / "outside")
    assert hook_install.change(tmp_path, None) == ["hook is not installed"]
    with pytest.raises(InvalidInputError, match="Unknown hook"):
        hook_install.change(tmp_path, None, kind="unknown")  # type: ignore[arg-type]
    monkeypatch.setattr(Path, "is_symlink", lambda p: p.name == "linked")
    with pytest.raises(InvalidInputError, match="Linked"):
        hook_install._safe(tmp_path, tmp_path / "linked")


def test_posix_action_and_transaction_locks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = MagicMock()
    module = SimpleNamespace(flock=lock, LOCK_EX=2, LOCK_NB=4)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(importlib, "import_module", lambda name: module)
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())
    with actions._action_lock(tmp_path), transactions._lock(tmp_path):
        assert lock.call_count == 2
    assert all(call.args[1] == 6 for call in lock.call_args_list)


def test_windows_action_and_transaction_locks_on_every_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = MagicMock()
    module = SimpleNamespace(locking=lock, LK_NBLCK=2)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(importlib, "import_module", lambda _: module)
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())
    with actions._action_lock(tmp_path), transactions._lock(tmp_path):
        assert lock.call_count == 2
    assert all(call.args[1:] == (2, 1) for call in lock.call_args_list)


@pytest.mark.parametrize("kind", ["action_dir", "action_lock", "backup_dir", "backup_lock"])
def test_lock_locations_refuse_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())
    resolve = Path.resolve
    linked = tmp_path / "dcsctl" if kind == "action_dir" else tmp_path / "dcsctl/backups"
    if kind.endswith("dir"):
        monkeypatch.setattr(
            Path, "resolve", lambda p: tmp_path / "elsewhere" if p == linked else resolve(p)
        )
    else:
        name = "action.lock" if kind == "action_lock" else ".lock"
        monkeypatch.setattr(Path, "is_symlink", lambda p: p.name == name)
    context = (
        actions._action_lock(tmp_path)
        if kind.startswith("action")
        else transactions._lock(tmp_path)
    )
    with pytest.raises(InvalidInputError, match="Linked"), context:
        pytest.fail("linked lock must not enter")


def test_transaction_read_bounds_and_link_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "test.diff.lua"
    path.write_bytes(b"1234")
    monkeypatch.setattr(transactions, "MAX_BYTES", 3)
    with pytest.raises(InvalidInputError, match="size"):
        transactions._read(path)
    monkeypatch.setattr(Path, "is_symlink", lambda _: True)
    with pytest.raises(InvalidInputError, match="Linked"):
        transactions._read(path)


def test_transaction_target_escape_and_in_tree_link_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolve = Path.resolve
    monkeypatch.setattr(
        Path,
        "resolve",
        lambda p: tmp_path.parent / p.name if p.name.endswith(".lua") else resolve(p),
    )
    with pytest.raises(InvalidInputError, match="escapes"):
        transactions._target(tmp_path, "test.diff.lua")
    monkeypatch.setattr(Path, "resolve", resolve)
    monkeypatch.setattr(Path, "is_symlink", lambda p: p.name == "test.diff.lua")
    with pytest.raises(InvalidInputError, match="Linked configuration"):
        transactions._target(tmp_path, "test.diff.lua")


@pytest.mark.parametrize("content", [b"\xff", b"return {axisDiffs=1}", b"return {keyDiffs={d1=1}}"])
def test_binding_inspection_rejects_corrupt_files(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "Config/Input/TEST/joystick/device.diff.lua"
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    with pytest.raises(InvalidInputError):
        bindings.inspect(tmp_path, "TEST")


def test_binding_inspection_refuses_linked_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "Config/Input/TEST/joystick/device.diff.lua"
    path.parent.mkdir(parents=True)
    path.write_text("return {}")
    resolve = Path.resolve
    monkeypatch.setattr(
        Path, "resolve", lambda p: tmp_path / "outside.lua" if p == path else resolve(p)
    )
    with pytest.raises(InvalidInputError, match="escapes"):
        bindings.inspect(tmp_path, "TEST")


def test_cli_oversize_plan_and_error_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "plan.json"
    path.write_bytes(b"1234")
    monkeypatch.setattr(cli, "MAX_INPUT_BYTES", 3)
    assert cli.main(["bindings", "preview", str(path), "--dcs-dir", str(tmp_path)]) == 3
    assert "exceeds size limit" in capsys.readouterr().err

    def fail(_args: object) -> None:
        raise IoError("failed", ["specific recovery detail"])

    monkeypatch.setattr(cli, "_capabilities", fail)
    assert cli.main(["capabilities"]) == 7
    assert "specific recovery detail" in capsys.readouterr().err


def test_sweep_only_report_omits_unobserved_rest_statistics() -> None:
    recording = AxisRecording(
        schema_version=1,
        device="throttle",
        axis="x",
        logical_min=0,
        logical_max=100,
        self_centering=False,
        sweep=(0, 100),
    )
    text = cli._format_axis_report(analyze_axis(recording))
    assert "rest noise" not in text
    assert "center offset" not in text
    assert "suggested deadzone" not in text

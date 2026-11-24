from pathlib import Path

import pytest

from dcsctl.adapters import hook_install as hi
from dcsctl.adapters import transactions
from dcsctl.core.errors import InvalidInputError


@pytest.fixture(autouse=True)
def closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())


def test_upgrade_idempotence_and_restore(tmp_path: Path) -> None:
    target = tmp_path / "Scripts/Hooks/dcsctl-hook.lua"
    target.parent.mkdir(parents=True)
    original = b"-- foreign\r\n\xff"
    target.write_bytes(original)
    hi.change(tmp_path, b"version one")
    assert hi.change(tmp_path, b"version one") == ["hook is already installed"]
    hi.change(tmp_path, b"version two")
    assert target.read_bytes() == b"version two"
    hi.change(tmp_path, None)
    assert target.read_bytes() == original
    hi.change(tmp_path, None)
    hi.change(tmp_path, b"version three")
    hi.change(tmp_path, None)
    assert target.read_bytes() == original


@pytest.mark.parametrize("operation", [b"upgrade", None])
def test_external_edit_refused(tmp_path: Path, operation: bytes | None) -> None:
    hi.change(tmp_path, b"ours")
    target = tmp_path / "Scripts/Hooks/dcsctl-hook.lua"
    target.write_bytes(b"external")
    with pytest.raises(InvalidInputError, match="externally edited"):
        hi.change(tmp_path, operation)
    assert target.read_bytes() == b"external"


def test_corrupt_backup_refused(tmp_path: Path) -> None:
    target = tmp_path / "Scripts/Hooks/dcsctl-hook.lua"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original")
    hi.change(tmp_path, b"ours")
    next((tmp_path / "dcsctl/backups/hook-install").glob("[0-9a-f]*.bin")).write_bytes(b"damaged")
    with pytest.raises(InvalidInputError, match="backup"):
        hi.change(tmp_path, None)
    assert target.read_bytes() == b"ours"


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
def test_interrupted_install_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    atomic = transactions._atomic
    calls = 0

    def fail(path: Path, data: bytes) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise OSError("simulated crash")
        atomic(path, data)

    monkeypatch.setattr(hi, "_atomic", fail)
    with pytest.raises(OSError, match="simulated crash"):
        hi.change(tmp_path, b"ours")
    monkeypatch.setattr(hi, "_atomic", atomic)
    hi.change(tmp_path, b"ours")
    assert (tmp_path / "Scripts/Hooks/dcsctl-hook.lua").read_bytes() == b"ours"
    hi.change(tmp_path, None)
    assert not (tmp_path / "Scripts/Hooks/dcsctl-hook.lua").exists()


def test_unjournalled_marker_is_not_ownership(tmp_path: Path) -> None:
    target = tmp_path / "Scripts/Hooks/dcsctl-hook.lua"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"-- dcsctl bridge hook\nforeign edits")
    with pytest.raises(InvalidInputError, match="no installation journal"):
        hi.change(tmp_path, None)


def test_running_dcs_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: (object(),))
    with pytest.raises(InvalidInputError, match="Close DCS"):
        hi.change(tmp_path, b"ours")


def test_pending_removal_preserves_later_external_edit(tmp_path: Path) -> None:
    hi.change(tmp_path, b"ours")
    folder = tmp_path / "dcsctl/backups/hook-install"
    path = folder / "journal.json"
    journal = hi.HookJournal.model_validate_json(path.read_bytes()).model_copy(
        update={"phase": "removing"}
    )
    path.write_text(journal.model_dump_json())
    target = tmp_path / "Scripts/Hooks/dcsctl-hook.lua"
    target.write_bytes(b"external")
    with pytest.raises(InvalidInputError, match="pending removal"):
        hi.change(tmp_path, None)
    assert target.read_bytes() == b"external"


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_interrupted_restore_preserves_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    target = tmp_path / "Scripts/Hooks/dcsctl-hook.lua"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original")
    hi.change(tmp_path, b"ours")
    atomic = transactions._atomic
    calls = 0

    def fail(path: Path, data: bytes) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise OSError("simulated crash")
        atomic(path, data)

    monkeypatch.setattr(hi, "_atomic", fail)
    with pytest.raises(OSError, match="simulated crash"):
        hi.change(tmp_path, None)
    monkeypatch.setattr(hi, "_atomic", atomic)
    hi.change(tmp_path, None)
    assert target.read_bytes() == b"original"


def test_damaged_pending_payload_and_external_edit(tmp_path: Path) -> None:
    hi.change(tmp_path, b"ours")
    folder = tmp_path / "dcsctl/backups/hook-install"
    journal = hi.HookJournal.model_validate_json((folder / "journal.json").read_bytes())
    hi._save(folder / "journal.json", journal.model_copy(update={"phase": "installing"}))
    (folder / "payload.bin").write_bytes(b"damaged")
    with pytest.raises(InvalidInputError, match="payload"):
        hi.change(tmp_path, None)
    (folder / "payload.bin").write_bytes(b"ours")
    (tmp_path / "Scripts/Hooks/dcsctl-hook.lua").write_bytes(b"external")
    with pytest.raises(InvalidInputError, match="pending installation"):
        hi.change(tmp_path, None)

# SPDX-License-Identifier: GPL-3.0-or-later
"""Real temporary files, injected write failures, external edits, and repeat restore."""

from pathlib import Path

import pytest

from dcsctl.adapters import transactions as tx
from dcsctl.core.change_plan import ChangePlan, FileChange, Journal, ScalarChange
from dcsctl.core.errors import InvalidInputError, IoError


def test_interrupted_restore_is_pending_and_recoverable(
    setup: tuple[Path, ChangePlan], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, plan = setup
    originals = {p: p.read_bytes() for p in root.rglob("*.lua")}
    transaction = tx.apply(root, plan)
    atomic = tx._atomic
    writes = 0

    def fail_second(path: Path, data: bytes) -> None:
        nonlocal writes
        if path.suffix == ".lua":
            writes += 1
            if writes == 2:
                raise OSError("interrupted restore")
        atomic(path, data)

    monkeypatch.setattr(tx, "_atomic", fail_second)
    with pytest.raises(OSError, match="interrupted restore"):
        tx.restore(root, transaction)
    assert sum(p.read_bytes() == data for p, data in originals.items()) == 1
    # Use a freshly hashed plan so the pending-journal guard is what rejects it.
    fresh = plan.model_copy(
        update={
            "files": tuple(
                f.model_copy(
                    update={
                        "sha256": tx.digest((root / "Config/Input" / f.relative_path).read_bytes())
                    }
                )
                for f in plan.files
            )
        }
    )
    with pytest.raises(InvalidInputError, match="recover first"):
        tx.apply(root, fresh)
    monkeypatch.setattr(tx, "_atomic", atomic)
    assert tx.recover(root) == [transaction]
    assert {p: p.read_bytes() for p in originals} == originals
    assert tx.recover(root) == []


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, ChangePlan]:
    monkeypatch.setattr(tx, "running_dcs", lambda: ())
    files = []
    for name in ["one", "two"]:
        relative = f"TEST/joystick/{name}.diff.lua"
        path = tmp_path / "Config" / "Input" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        original = b'local diff = {deadzone = 0.02, unknown = "preserve"}\r\nreturn diff\r\n'
        path.write_bytes(original)
        files.append(
            FileChange(
                relative_path=relative,
                sha256=tx.digest(original),
                changes=(ScalarChange(path=("deadzone",), value=0.05),),
            )
        )
    return tmp_path, ChangePlan(schema_version=1, files=tuple(files))


def test_preview_apply_restore_and_repeat(setup: tuple[Path, ChangePlan]) -> None:
    root, plan = setup
    before = {p: p.read_bytes() for p in root.rglob("*.lua")}
    assert "+local diff = {deadzone = 0.05" in tx.preview(root, plan)
    assert not (root / "dcsctl").exists()
    transaction = tx.apply(root, plan)
    for p, data in before.items():
        assert p.read_bytes() == data.replace(b"0.02", b"0.05")
    tx.restore(root, transaction)
    tx.restore(root, transaction)
    assert {p: p.read_bytes() for p in before} == before
    assert tx.recover(root) == []


def test_non_utf8_target_refused_before_changes(setup: tuple[Path, ChangePlan]) -> None:
    root, plan = setup
    file = plan.files[0]
    path = root / "Config/Input" / file.relative_path
    path.write_bytes(b"\xff")
    file = file.model_copy(update={"sha256": tx.digest(b"\xff")})
    with pytest.raises(InvalidInputError, match="UTF-8"):
        tx.prepare(root, plan.model_copy(update={"files": (file,)}))


def test_unknown_backup_folder_is_not_treated_as_transaction(
    setup: tuple[Path, ChangePlan],
) -> None:
    root, _ = setup
    folder = root / "dcsctl/backups/unknown"
    folder.mkdir(parents=True)
    (folder / "journal.json").write_text("{}")
    with pytest.raises(InvalidInputError, match="Unexpected"):
        tx.recover(root)


def test_restore_rejects_folder_outside_transaction_root(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match="Linked transaction"):
        tx._rollback(tmp_path, tmp_path / "outside", Journal(state="restored", entries=()))


def test_restore_detects_external_edit_after_validation(
    setup: tuple[Path, ChangePlan],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, plan = setup
    ident = tx.apply(root, plan)
    journal = tx._journal
    target = root / "Config/Input" / plan.files[0].relative_path

    def racing(folder: Path, record: Journal) -> None:
        journal(folder, record)
        if record.state == "restoring":
            target.write_bytes(b"external change")

    monkeypatch.setattr(tx, "_journal", racing)
    with pytest.raises(InvalidInputError, match="during restore"):
        tx.restore(root, ident)
    assert target.read_bytes() == b"external change"


def test_apply_detects_external_edit_and_retains_recovery_journal(
    setup: tuple[Path, ChangePlan],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, plan = setup
    journal = tx._journal
    target = root / "Config/Input" / plan.files[0].relative_path

    def racing(folder: Path, record: Journal) -> None:
        journal(folder, record)
        if record.state == "committing":
            target.write_bytes(b"external change")

    monkeypatch.setattr(tx, "_journal", racing)
    with pytest.raises(IoError, match="recovery required"):
        tx.apply(root, plan)
    assert target.read_bytes() == b"external change"
    assert list((root / "dcsctl/backups").glob("*/journal.json"))


def test_binding_transactions_coexist_with_hook_journal(setup: tuple[Path, ChangePlan]) -> None:
    from dcsctl.adapters.hook_install import change  # noqa: PLC0415

    root, plan = setup
    change(root, b"synthetic hook")
    change(root, b"synthetic chat hook", kind="chat")
    journal = root / "dcsctl/backups/hook-install/journal.json"
    before = journal.read_bytes()
    transaction = tx.apply(root, plan)
    tx.restore(root, transaction)
    assert tx.recover(root) == []
    assert journal.read_bytes() == before
    change(root, None)


@pytest.mark.parametrize("fail_at", range(1, 8))
def test_fault_injection_never_loses_originals(
    setup: tuple[Path, ChangePlan], monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    root, plan = setup
    before = {p: p.read_bytes() for p in root.rglob("*.lua")}
    atomic = tx._atomic
    calls = 0

    def fail(path: Path, data: bytes) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise OSError("injected disk error")
        atomic(path, data)

    monkeypatch.setattr(tx, "_atomic", fail)
    try:
        transaction = tx.apply(root, plan)
    except (OSError, IoError):
        pass
    else:
        tx.restore(root, transaction)
    assert {p: p.read_bytes() for p in before} == before


def test_crash_journal_recovers_partial_commit(
    setup: tuple[Path, ChangePlan], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, plan = setup
    atomic = tx._atomic

    def crash(path: Path, data: bytes) -> None:
        if path.name == "two.diff.lua":
            raise KeyboardInterrupt
        atomic(path, data)

    monkeypatch.setattr(tx, "_atomic", crash)
    with pytest.raises(KeyboardInterrupt):
        tx.apply(root, plan)
    monkeypatch.setattr(tx, "_atomic", atomic)
    with pytest.raises(InvalidInputError, match=r"changed|Interrupted"):
        tx.apply(root, plan)
    recovered = tx.recover(root)
    assert len(recovered) == 1
    assert all(b"deadzone = 0.02" in p.read_bytes() for p in root.rglob("*.diff.lua"))


def test_damaged_backup_or_external_edit_is_not_overwritten(setup: tuple[Path, ChangePlan]) -> None:
    root, plan = setup
    transaction = tx.apply(root, plan)
    path = root / "Config" / "Input" / plan.files[0].relative_path
    path.write_bytes(b"external modification")
    with pytest.raises(InvalidInputError, match="External"):
        tx.restore(root, transaction)
    assert path.read_bytes() == b"external modification"
    backup = root / "dcsctl" / "backups" / transaction / "0.before"
    backup.write_bytes(b"damaged")
    with pytest.raises(InvalidInputError, match="Damaged"):
        tx.restore(root, transaction)


@pytest.mark.parametrize(
    "relative", ["../outside.diff.lua", "C:/outside.diff.lua", "TEST/file.txt"]
)
def test_escape_is_rejected_before_any_write(setup: tuple[Path, ChangePlan], relative: str) -> None:
    root, plan = setup
    bad = plan.model_copy(
        update={"files": (plan.files[0].model_copy(update={"relative_path": relative}),)}
    )
    with pytest.raises(InvalidInputError):
        tx.apply(root, bad)
    assert not (root / "dcsctl").exists()


def test_running_game_prevents_all_writes(
    setup: tuple[Path, ChangePlan], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, plan = setup
    monkeypatch.setattr(tx, "running_dcs", lambda: ("running",))
    with pytest.raises(InvalidInputError, match="Close DCS"):
        tx.apply(root, plan)
    assert not (root / "dcsctl").exists()


def test_concurrent_transaction_lock(setup: tuple[Path, ChangePlan]) -> None:
    root, plan = setup
    with tx._lock(root), pytest.raises(IoError, match="active"):
        tx.apply(root, plan)


def test_duplicate_file_and_scalar_paths_are_rejected(setup: tuple[Path, ChangePlan]) -> None:
    root, plan = setup
    with pytest.raises(InvalidInputError, match="same target"):
        tx.prepare(root, plan.model_copy(update={"files": (plan.files[0], plan.files[0])}))
    duplicate = plan.files[0].model_copy(update={"changes": plan.files[0].changes * 2})
    with pytest.raises(InvalidInputError, match="Duplicate scalar"):
        tx.prepare(root, plan.model_copy(update={"files": (duplicate,)}))


def test_invalid_restore_id(setup: tuple[Path, ChangePlan]) -> None:
    with pytest.raises(InvalidInputError):
        tx.restore(setup[0], "../secret")

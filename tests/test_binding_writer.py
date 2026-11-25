from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from dcsctl.adapters import transactions as tx
from dcsctl.cli import main
from dcsctl.core.binding_edit import validate_edits, validate_new_conflicts
from dcsctl.core.change_plan import BindingFileChange, BindingPlan, ScalarChange, TableChange
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.lua_data import parse, scalar


@given(st.text(alphabet="abc xyzé中\n\t", max_size=80))
def test_insert_remove_preserves_unknown_bytes(value: str) -> None:
    original = f"return {{ -- keep\r\n unknown = {scalar(value)}; }}\r\n"
    edited = parse(original).table_edit(("new",), "insert", '{[1]={key="JOY_BTN3"}}')
    assert parse(edited).value["unknown"] == value
    removed = parse(edited).table_edit(("new",), "remove")
    assert parse(removed).value == parse(original).value
    # The only residual byte is the insertion's space, never a changed original byte.
    assert removed.replace("{  -- keep", "{ -- keep", 1) == original


@pytest.mark.parametrize(
    "source",
    [
        "return {a={},b={}}",
        "return {a={} -- keep\n ; b={}}",
        "return {b={},a={}}",
        "return {a={}}",
    ],
)
def test_remove_member_with_and_without_separator(source: str) -> None:
    edited = parse(source).table_edit(("a",), "remove")
    assert "a" not in parse(edited).value
    assert ("-- keep" in edited) == ("-- keep" in source)


@pytest.mark.parametrize(
    ("path", "op", "literal"),
    [
        ((), "insert", "{}"),
        (("a",), "insert", "{}"),
        (("missing",), "remove", None),
        (("a",), "remove", "{}"),
        (("a",), "replace", None),
        (("a",), "replace", "os.execute('bad')"),
        (("scalar",), "replace", "{}"),
        (("scalar", "child"), "insert", "{}"),
    ],
)
def test_bad_edits_are_refused(path: tuple[str, ...], op: str, literal: str | None) -> None:
    with pytest.raises(InvalidInputError):
        parse("return {a={},scalar=1}").table_edit(path, op, literal)  # type: ignore[arg-type]


def test_implicit_arrays_cannot_be_renumbered_silently() -> None:
    with pytest.raises(InvalidInputError, match="implicit"):
        parse('return {"first", "second"}').table_edit((1,), "remove")
    assert parse(parse("return {a={}}").table_edit(("a",), "replace", "{} -- comment")).value == {
        "a": {}
    }


@pytest.fixture
def binding_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, str]:
    monkeypatch.setattr(tx, "running_dcs", lambda: ())
    path = tmp_path / "Config/Input/TEST/joystick/Device.diff.lua"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'return { keyDiffs = { d1 = {name="Original"} }, unknown = 19 }\r\n')
    reference = tmp_path / "InputLayoutsTxt/TEST/Device.html"
    reference.parent.mkdir(parents=True)
    reference.write_text("<tr><td></td><td>Command</td><td>Test</td><td>d1</td></tr>")
    return tmp_path, path, tx.digest(reference.read_bytes())


def plan_for(path: Path, reference: str, *changes: TableChange) -> BindingPlan:
    return BindingPlan(
        schema_version=2,
        provenance="Synthetic native reference",
        files=(
            BindingFileChange(
                relative_path="TEST/joystick/Device.diff.lua",
                sha256=tx.digest(path.read_bytes()),
                reference_sha256=reference,
                changes=changes,
            ),
        ),
    )


def test_v2_scalar_edit_preserves_unrelated_fields(binding_files: tuple[Path, Path, str]) -> None:
    root, path, reference = binding_files
    plan = BindingPlan(
        schema_version=2,
        provenance="synthetic",
        files=(
            BindingFileChange(
                relative_path="TEST/joystick/Device.diff.lua",
                sha256=tx.digest(path.read_bytes()),
                reference_sha256=reference,
                changes=(ScalarChange(path=("keyDiffs", "d1", "name"), value="Updated"),),
            ),
        ),
    )
    prepared = tx.prepare(root, plan)
    assert b'name="Updated"' in prepared[0].replacement
    assert b"unknown = 19" in prepared[0].replacement


@pytest.mark.parametrize("invalid", ["layout", "linked", "utf8"])
def test_native_reference_boundary_errors(
    binding_files: tuple[Path, Path, str],
    monkeypatch: pytest.MonkeyPatch,
    invalid: str,
) -> None:
    root, path, digest = binding_files
    file = plan_for(path, digest, TableChange(path=("keyDiffs", "d1"), operation="remove")).files[0]
    if invalid == "layout":
        file = file.model_copy(update={"relative_path": "TEST/device.diff.lua"})
    elif invalid == "linked":
        monkeypatch.setattr(Path, "is_symlink", lambda p: p.name == "InputLayoutsTxt")
    else:
        (root / "InputLayoutsTxt/TEST/Device.html").write_bytes(b"\xff")
        file = file.model_copy(update={"reference_sha256": tx.digest(b"\xff")})
    with pytest.raises(InvalidInputError):
        tx._reference_commands(root, file)


def test_v2_preview_apply_restore(binding_files: tuple[Path, Path, str]) -> None:
    root, path, reference = binding_files
    before = path.read_bytes()
    plan = plan_for(
        path,
        reference,
        TableChange(
            path=("keyDiffs", "d1", "added"),
            operation="insert",
            literal='{[1]={key="JOY_BTN3",reformers={[1]="LShift"}}}',
        ),
    )
    assert "JOY_BTN3" in tx.preview(root, plan)
    assert path.read_bytes() == before
    transaction = tx.apply(root, plan)
    assert parse(path.read_text()).value["unknown"] == 19
    with pytest.raises(InvalidInputError, match="changed since"):
        tx.apply(root, plan)
    tx.restore(root, transaction)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "literal",
    [
        '{[2]={key="JOY_X"}}',
        "{[1]={key=3}}",
        '{[1]={key=""}}',
        '{[1]={key="JOY_X",reformers={[1]=false}}}',
        '{[1]={key="JOY_X",reformers={[1]="Shift",[2]="Shift"}}}',
        '{[1]={key="JOY_X"},[2]={key="JOY_X"}}',
        '{[1]={key="JOY_X",filter={deadzone=2}}}',
        '{[1]={key="JOY_X",filter={invert=1}}}',
        '{[1]={key="JOY_X",filter={curvature={[1]=false}}}}',
        '{[1]={key="JOY_X",filter=false}}',
    ],
)
def test_semantic_rejection_leaves_files_untouched(
    binding_files: tuple[Path, Path, str], literal: str
) -> None:
    root, path, reference = binding_files
    before = path.read_bytes()
    plan = plan_for(
        path,
        reference,
        TableChange(path=("keyDiffs", "d1", "added"), operation="insert", literal=literal),
    )
    with pytest.raises(InvalidInputError):
        tx.preview(root, plan)
    assert path.read_bytes() == before
    assert not (root / "dcsctl").exists()


def test_unknown_command_and_stale_reference(binding_files: tuple[Path, Path, str]) -> None:
    root, path, reference = binding_files
    change = TableChange(path=("keyDiffs", "unknown"), operation="insert", literal="{}")
    with pytest.raises(InvalidInputError, match="absent"):
        tx.preview(root, plan_for(path, reference, change))
    with pytest.raises(InvalidInputError, match="reference changed"):
        tx.preview(root, plan_for(path, "0" * 64, change))


def test_table_plan_shape_is_strict() -> None:
    with pytest.raises(ValidationError):
        TableChange(path=("keyDiffs",), operation="remove", literal="{}")
    with pytest.raises(ValidationError):
        TableChange(path=("keyDiffs",), operation="replace")


def test_new_native_conflict_needs_explicit_removal() -> None:
    before = parse("return {keyDiffs={}}")
    after = parse('return {keyDiffs={d1={added={[1]={key="JOY_BTN1"}}}}}')
    with pytest.raises(InvalidInputError, match="conflicts"):
        validate_new_conflicts(before, after, {"JOY_BTN1": ["old"]})
    fixed = parse(
        'return {keyDiffs={d1={added={[1]={key="JOY_BTN1"}}},old={removed={[1]={key="JOY_BTN1"}}}}}'
    )
    validate_new_conflicts(before, fixed, {"JOY_BTN1": ["old"]})
    # A modified chord is distinct from the plain button.
    modified = parse(
        'return {keyDiffs={d1={added={[1]={key="JOY_BTN1",reformers={[1]="LShift"}}}}}}'
    )
    validate_new_conflicts(before, modified, {"JOY_BTN1": ["old"]})


def test_new_explicit_conflict_is_refused() -> None:
    before = parse('return {keyDiffs={old={added={[1]={key="A"}}}}}')
    after = parse('return {keyDiffs={old={added={[1]={key="A"}}},new={added={[1]={key="A"}}}}}')
    with pytest.raises(InvalidInputError, match="conflicts"):
        validate_new_conflicts(before, after, {})
    validate_new_conflicts(after, after, {})  # unrelated edits do not invent a new conflict


def test_plan_v2_cli_preview_is_read_only(
    binding_files: tuple[Path, Path, str], capsys: pytest.CaptureFixture[str]
) -> None:
    root, path, reference = binding_files
    plan = plan_for(path, reference, TableChange(path=("keyDiffs", "d1"), operation="remove"))
    file = root / "plan.json"
    file.write_text(plan.model_dump_json())
    before = path.read_bytes()
    assert main(["bindings", "preview", str(file), "--dcs-dir", str(root)]) == 0
    assert "Original" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_parent_child_edits_are_refused(binding_files: tuple[Path, Path, str]) -> None:
    root, path, reference = binding_files
    plan = plan_for(
        path,
        reference,
        TableChange(path=("keyDiffs", "d1"), operation="replace", literal="{}"),
        TableChange(path=("keyDiffs", "d1", "added"), operation="insert", literal="{}"),
    )
    with pytest.raises(InvalidInputError, match="Overlapping"):
        tx.preview(root, plan)


@pytest.mark.parametrize("target", [("unknown",), ("keyDiffs", "d1", "name")])
def test_plan_scopes(binding_files: tuple[Path, Path, str], target: tuple[str, ...]) -> None:
    root, path, reference = binding_files
    plan = plan_for(path, reference, TableChange(path=target, operation="replace", literal="{}"))
    with pytest.raises(InvalidInputError):
        tx.preview(root, plan)


def test_axis_tuning_literal_is_accepted(binding_files: tuple[Path, Path, str]) -> None:
    root, path, reference = binding_files
    path.write_text('return {axisDiffs={a1={name="Pitch"}}}')
    native = root / "InputLayoutsTxt/TEST/Device.html"
    native.write_text("<tr><td></td><td>Pitch</td><td>Axes</td><td>a1</td></tr>")
    reference = tx.digest(native.read_bytes())
    literal = '{[1]={key="JOY_Y",filter={deadzone=0,curvature={[1]=-0.2},invert=true}}}'
    plan = plan_for(
        path,
        reference,
        TableChange(path=("axisDiffs", "a1", "added"), operation="insert", literal=literal),
    )
    assert "curvature" in tx.preview(root, plan)


@pytest.mark.parametrize(
    "filter_literal",
    [
        "false",
        "{deadzone=-0.01}",
        "{deadzone=true}",
        "{saturationX=1.01}",
        "{saturationY='1'}",
        "{invert=1}",
        "{slider=0}",
        "{hardwareDetent='false'}",
        "{curvature={}}",
        "{curvature={[1]=false}}",
        "{curvature={[2]=0}}",
        "{curvature={[1]=-1.01}}",
        "{curvature={[1]=1.01}}",
    ],
)
def test_invalid_axis_filter_values(filter_literal: str) -> None:
    document = parse(
        'return {axisDiffs={a1={added={[1]={key="JOY_Y",filter=' + filter_literal + "}}}}}"
    )
    with pytest.raises(InvalidInputError):
        validate_edits(document, [("axisDiffs", "a1")], {"a1"})


def test_axis_filter_boundaries_and_group_mismatch() -> None:
    document = parse(
        'return {axisDiffs={a1={added={[1]={key="JOY_Y",'
        "filter={deadzone=0,saturationX=1,saturationY=0,"
        "curvature={[1]=-1,[2]=1},invert=false}}}}}}"
    )
    validate_edits(document, [("axisDiffs", "a1")], {"a1"})
    with pytest.raises(InvalidInputError, match="binding group"):
        validate_edits(parse("return {keyDiffs={a1={}}}"), [("keyDiffs", "a1")], {"a1"})


def test_insertion_preserves_adjacent_member() -> None:
    source = "return{existing={}}"
    edited = parse(source).table_edit(("new",), "insert", "{}")
    assert parse(edited).value == {"new": {}, "existing": {}}


@pytest.mark.parametrize("operation", ["insert", "remove"])
def test_nested_implicit_array_refuses_members(operation: str) -> None:
    with pytest.raises(InvalidInputError, match="implicit"):
        parse("return {nested={{}}}").table_edit(
            ("nested", 2 if operation == "insert" else 1),
            operation,  # type: ignore[arg-type]
            "{}" if operation == "insert" else None,
        )


def test_whole_group_checks_all_command_identities() -> None:
    validate_edits(parse("return {}"), [("keyDiffs",)], set())
    validate_edits(parse("return {keyDiffs={d1={}}}"), [("keyDiffs",)], {"d1"})
    with pytest.raises(InvalidInputError, match="reference"):
        validate_edits(parse("return {keyDiffs={d1={},d2={}}}"), [("keyDiffs",)], {"d1"})


def test_changed_chords_check_native_conflicts() -> None:
    after = parse('return {keyDiffs={d1={changed={[1]={key="A",reformers={[1]="Shift"}}}}}}')
    reference = {"A + Shift": ["d2"]}
    with pytest.raises(InvalidInputError, match="conflicts"):
        validate_new_conflicts(parse("return {}"), after, reference)
    validate_new_conflicts(after, after, reference)


def test_removed_combinations_are_validated_without_added_list() -> None:
    with pytest.raises(InvalidInputError):
        validate_edits(
            parse("return {keyDiffs={d1={removed={[1]=false}}}}"), [("keyDiffs", "d1")], {"d1"}
        )

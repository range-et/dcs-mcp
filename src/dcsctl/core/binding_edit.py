# SPDX-License-Identifier: GPL-3.0-or-later
"""Semantic validation for explicit binding-table edits, not default resolution."""

from dcsctl.core.errors import InvalidInputError
from dcsctl.core.lua_data import DataPath, Document, LuaValue

GROUPS = ("keyDiffs", "axisDiffs")
OPERATIONS = ("added", "removed", "changed")


def _array(value: LuaValue) -> list[LuaValue]:
    if not isinstance(value, dict) or set(value) != set(range(1, len(value) + 1)):
        raise InvalidInputError("Binding lists must have contiguous integer keys starting at 1.")
    return [value[i] for i in range(1, len(value) + 1)]


def _filter(value: LuaValue) -> None:
    if not isinstance(value, dict):
        raise InvalidInputError("Axis filter must be a table.")
    for name in ("deadzone", "saturationX", "saturationY"):
        if name in value:
            number = value[name]
            if (
                isinstance(number, bool)
                or not isinstance(number, (int, float))
                or not 0 <= number <= 1
            ):
                raise InvalidInputError(f"Axis {name} must be a number in [0, 1].")
    for name in ("invert", "slider", "hardwareDetent"):
        if name in value and type(value[name]) is not bool:
            raise InvalidInputError(f"Axis {name} must be boolean.")
    if "curvature" in value:
        curve = _array(value["curvature"])
        if not curve or any(
            isinstance(n, bool) or not isinstance(n, (int, float)) or not -1 <= n <= 1
            for n in curve
        ):
            raise InvalidInputError("Axis curvature values must be numbers in [-1, 1].")


def _command(value: LuaValue, *, axis: bool) -> None:
    if not isinstance(value, dict):
        raise InvalidInputError("Binding command must be a table.")
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for operation in OPERATIONS:
        if operation not in value:
            continue
        for combo in _array(value[operation]):
            if not isinstance(combo, dict) or not isinstance(combo.get("key"), str):
                raise InvalidInputError("Each binding needs a string key.")
            key = combo["key"]
            if not isinstance(key, str) or not key.strip() or len(key) > 200:
                raise InvalidInputError("Binding key must be nonempty and bounded.")
            modifiers = _array(combo.get("reformers", {}))
            if any(not isinstance(m, str) or not m.strip() for m in modifiers):
                raise InvalidInputError("Reformers must be nonempty strings.")
            strings = tuple(sorted(str(m) for m in modifiers))
            identity = (key, strings)
            if identity in seen or len(set(strings)) != len(strings):
                raise InvalidInputError("Duplicate or contradictory binding combination.")
            seen.add(identity)
            if "filter" in combo:
                if not axis:
                    raise InvalidInputError("Axis filters cannot be assigned to key commands.")
                _filter(combo["filter"])


def validate_edits(document: Document, paths: list[DataPath], commands: set[str]) -> None:
    """Validate touched commands against a hash-bound native command reference.

    Removing an override restores the installed default; it does not unbind that
    default. Explicit `removed` lists are needed to suppress default assignments.
    """
    touched: set[tuple[str, str]] = set()
    for path in paths:
        if path[0] not in GROUPS:
            raise InvalidInputError("Binding plan edits must stay in keyDiffs or axisDiffs.")
        group = document.value.get(str(path[0]), {})
        if not isinstance(group, dict):
            raise InvalidInputError("Binding group must be a table.")
        keys = list(group) if len(path) == 1 else [path[1]]
        for key in keys:
            if not isinstance(key, str) or key not in commands:
                raise InvalidInputError("Command is absent from the native input reference.")
            if not key.startswith("a" if path[0] == "axisDiffs" else "d"):
                raise InvalidInputError("Command hash does not match the binding group.")
            touched.add((str(path[0]), key))
    for group, key in touched:
        table = document.value.get(group, {})
        if isinstance(table, dict) and key in table:
            _command(table[key], axis=group == "axisDiffs")


def _combinations(
    document: Document, operations: tuple[str, ...]
) -> dict[str, set[tuple[str, ...]]]:
    result: dict[str, set[tuple[str, ...]]] = {}
    for group in GROUPS:
        table = document.value.get(group, {})
        if not isinstance(table, dict):
            continue
        for command, value in table.items():
            if not isinstance(command, str) or not isinstance(value, dict):
                continue
            combinations = result.setdefault(command, set())
            for operation in operations:
                combos = value.get(operation, {})
                if not isinstance(combos, dict):
                    continue
                for combo in combos.values():
                    if isinstance(combo, dict) and isinstance(combo.get("key"), str):
                        modifiers = combo.get("reformers", {})
                        if isinstance(modifiers, dict):
                            combinations.add(
                                tuple(sorted([str(combo["key"]), *map(str, modifiers.values())]))
                            )
    return result


def validate_new_conflicts(
    before: Document,
    after: Document,
    reference: dict[str, list[str]],
) -> None:
    previous = _combinations(before, ("added", "changed"))
    assigned = _combinations(after, ("added", "changed"))
    removed = _combinations(after, ("removed",))
    native = {tuple(sorted(combo.split(" + "))): owners for combo, owners in reference.items()}
    for command, combos in assigned.items():
        for combo in combos - previous.get(command, set()):
            owners = set(native.get(combo, []))
            owners.update(other for other, values in assigned.items() if combo in values)
            for other in owners - {command}:
                if combo in assigned.get(other, set()) or combo not in removed.get(other, set()):
                    raise InvalidInputError(
                        "New binding conflicts with another command; "
                        "remove its assignment explicitly."
                    )

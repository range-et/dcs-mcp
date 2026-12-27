# SPDX-License-Identifier: GPL-3.0-or-later
"""Protocol, cancellation and catalogue regressions from individual mutant review."""

import math
import threading
from pathlib import Path

import pytest

from dcsctl.adapters import native_commands as native
from dcsctl.core.errors import InvalidInputError


def bridge(root: Path, *, aircraft: str = "F-15C", sequence: int = 0, last: str = "") -> None:
    (root / "dcsctl").mkdir(exist_ok=True)
    (root / "dcsctl/status.txt").write_text(
        f"protocol=1\nsession=one\naircraft={aircraft}\npaused=false\nmultiplayer=false\n"
        f"request_seq={sequence}\nlast={last}\n",
        encoding="utf-8",
    )


def test_ack_wait_has_five_second_deadline_and_bounded_polling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge(tmp_path)
    ticks = [0]
    monkeypatch.setattr("dcsctl.adapters.native_commands.time.monotonic", lambda: ticks[0] / 10)
    stop = threading.Event()

    def wait(timeout: float | None = None) -> bool:
        assert timeout is not None
        assert math.isfinite(timeout)
        assert 0 < timeout <= 0.1
        ticks[0] += 1
        return False

    monkeypatch.setattr(stop, "wait", wait)
    with pytest.raises(InvalidInputError, match="timed out"):
        native._wait(tmp_path, "one", 9, "bind B1 sent", stop)
    assert ticks[0] == 50


def test_ack_without_last_is_a_refusal_not_an_attribute_error(tmp_path: Path) -> None:
    bridge(tmp_path, sequence=9)
    path = tmp_path / "dcsctl/status.txt"
    path.write_text(path.read_text().replace("last=\n", ""))
    with pytest.raises(InvalidInputError, match=r"Hook did not accept command: $"):
        native._wait(tmp_path, "one", 9, "bind B1 sent", threading.Event())


def test_catalogue_refresh_uses_same_profile_and_utf8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge(tmp_path)

    def send(root: Path, wire: str, *, expected_session: str | None = None) -> int:
        assert (root, wire, expected_session) == (tmp_path, "catalog F-15C", "one")
        (root / "dcsctl/catalog-F-15C.tsv").write_text(
            "1\tone\tF-15C\nB1\tÉclairage\tSystèmes\t\n", encoding="utf-8"
        )
        bridge(root, sequence=9, last="catalog F-15C ready")
        return 9

    monkeypatch.setattr(native, "send_request", send)
    assert native.catalogue(tmp_path, "F-15C") == [native.Binding("B1", "Éclairage", "Systèmes")]


def test_catalogue_limit_is_inclusive(tmp_path: Path) -> None:
    bridge(tmp_path)
    prefix = "1\tone\tF-15C\nB1\tTest\t"
    suffix = "\t\n"
    category = "x" * (2_000_000 - len(prefix) - len(suffix))
    (tmp_path / "dcsctl/catalog-F-15C.tsv").write_text(prefix + category + suffix)
    assert native.catalogue(tmp_path, "F-15C")[0].category == category


@pytest.mark.parametrize("released", [False, True])
def test_native_reply_distinguishes_dispatch_from_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, released: bool
) -> None:
    bridge(tmp_path)
    (tmp_path / "dcsctl/catalog-F-15C.tsv").write_text("1\tone\tF-15C\nB1\tTest\tSystems\t\n")

    def send(root: Path, wire: str, *, expected_session: str | None = None) -> int:
        bridge(root, sequence=3, last=wire + (" sent and released" if released else " sent"))
        return 3

    monkeypatch.setattr(native, "send_request", send)
    result = native.execute(
        tmp_path, "F-15C", "B1", True, threading.Event(), expected_session="one"
    )
    status = result.split(": ")[1].split(".")[0]
    assert status == ("sent and released" if released else "sent")
    assert "effect unverified" in result


@pytest.mark.parametrize("axis", [False, True])
def test_cancelled_request_never_loads_catalogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, axis: bool
) -> None:
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(
        native, "catalogue", lambda *_: pytest.fail("cancelled before catalogue IO")
    )
    monkeypatch.setattr(
        native, "jester_catalogue", lambda *_: pytest.fail("cancelled before game-file IO")
    )
    executor = native.execute_axis if axis else native.execute_jester
    aircraft, identifier = ("F-15C", "axis_x") if axis else ("F-14BU", "10047")
    with pytest.raises(InvalidInputError):
        executor(tmp_path, aircraft, identifier, 0, True, stop, expected_session="one")


def jester_file(root: Path) -> None:
    source = root / "Mods/aircraft/F14/Cockpit/command_defs.lua"
    source.parent.mkdir(parents=True)
    source.write_text(
        "-- é\n"
        + "\n".join(
            f"PROXY_Test_{n} = {n},"
            for n in (10099, 10000, 10035, 10036, 10047, 10048, 10080, 10088, 10089)
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("aircraft", ["F-14B", "F-14BU"])
def test_jester_exact_boundaries_and_browsable_names(tmp_path: Path, aircraft: str) -> None:
    jester_file(tmp_path)
    result = native.jester_catalogue(aircraft, tmp_path)
    expected = [10000, 10035, *([10036, 10047] if aircraft == "F-14BU" else []), 10080, 10088]
    assert [b.identifier for b in result] == [str(n) for n in expected]
    assert [b.description for b in result] == [f"Test {n}" for n in expected]
    assert all(b.category == "Jester/Iceman" for b in result)


@pytest.mark.parametrize("value", [0.0, 0.5])
def test_jester_bounded_lasing_preserves_actual_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: float
) -> None:
    jester_file(tmp_path)
    bridge(tmp_path, aircraft="F-14BU")
    monkeypatch.setattr(native, "find_install", type("Install", (), {"path": str(tmp_path)}))
    wire = f"jester 10047_{value:.6f}"
    calls: list[str] = []

    def send(root: Path, message: str, *, expected_session: str | None = None) -> int:
        assert (root, message, expected_session) == (tmp_path, wire, "one")
        calls.append(message)
        bridge(root, aircraft="F-14BU", sequence=7, last=message + " sent")
        return 7

    monkeypatch.setattr(native, "send_request", send)
    result = native.execute_jester(
        tmp_path, "F-14BU", "10047", value, True, threading.Event(), expected_session="one"
    )
    assert "response and aircraft effect unverified" in result
    assert calls == [wire]


def test_catalogue_missing_session_keeps_empty_expectation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "dcsctl").mkdir()

    def reject(_root: Path, _wire: str, *, expected_session: str | None = None) -> int:
        # Preserve absence of identity at request start even if the bridge starts later.
        assert expected_session == ""
        raise InvalidInputError("no initial session")

    monkeypatch.setattr(native, "send_request", reject)
    with pytest.raises(InvalidInputError, match="initial session"):
        native.catalogue(tmp_path, "F-15C")


@pytest.mark.parametrize("kind", ["native", "jester"])
def test_utf8_reader_is_independent_of_windows_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    bridge(tmp_path)
    jester_file(tmp_path)
    definitions = tmp_path / "Mods/aircraft/F14/Cockpit/command_defs.lua"
    definitions.write_text(
        definitions.read_text(encoding="utf-8").replace(" = ", "\u2003=\u2003"), encoding="utf-8"
    )
    (tmp_path / "dcsctl/catalog-F-15C.tsv").write_text(
        "1\tone\tF-15C\nB1\tÉclairage\tSystèmes\t\n", encoding="utf-8"
    )
    original = Path.read_text

    def windows_read(path: Path, encoding: str | None = None, errors: str | None = None) -> str:
        # DCS runs on Windows, where the active locale need not be UTF-8.
        return original(path, encoding=encoding or "cp1252", errors=errors)

    monkeypatch.setattr(Path, "read_text", windows_read)
    if kind == "native":
        assert native.catalogue(tmp_path, "F-15C")[0].description == "Éclairage"
    else:
        assert native.jester_catalogue("F-14BU", tmp_path)


@pytest.mark.parametrize(
    ("data", "guidance"),
    [("", "empty"), ("B1\tmissing fields\n", "Malformed"), ("../bad\tD\tC\t\n", "Malformed")],
)
def test_bad_catalogue_explains_why_it_was_rejected(
    tmp_path: Path, data: str, guidance: str
) -> None:
    bridge(tmp_path)
    (tmp_path / "dcsctl/catalog-F-15C.tsv").write_text("1\tone\tF-15C\n" + data)
    with pytest.raises(InvalidInputError, match=guidance):
        native.catalogue(tmp_path, "F-15C")


def test_unavailable_binding_preserves_installed_reason(tmp_path: Path) -> None:
    bridge(tmp_path)
    (tmp_path / "dcsctl/catalog-F-15C.tsv").write_text(
        "1\tone\tF-15C\nB1\tHold button\tSystems\tmissing release mapping\n"
    )
    with pytest.raises(InvalidInputError, match="missing release mapping"):
        native.execute(tmp_path, "F-15C", "B1", True, threading.Event(), expected_session="one")
    assert not (tmp_path / "dcsctl/request.txt").exists()


@pytest.mark.parametrize("aircraft", sorted(native.F14))
def test_jester_complete_proxy_domain_is_restricted_by_variant(
    tmp_path: Path, aircraft: str
) -> None:
    source = tmp_path / "Mods/aircraft/F14/Cockpit/command_defs.lua"
    source.parent.mkdir(parents=True)
    source.write_text("\n".join(f"PROXY_Test_{n} = {n}," for n in range(10000, 10101)))
    allowed = [n for n in (*range(10000, 10036), *range(10080, 10089)) if n != 10023]
    if aircraft == "F-14BU":
        allowed.extend(range(10036, 10048))
    assert {int(b.identifier) for b in native.jester_catalogue(aircraft, tmp_path)} == set(allowed)

# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic catalogue and acknowledgement boundaries; no game assets or live sends."""

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from dcsctl.adapters import native_commands
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def native_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, dict[str, str], list[str]]:
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "catalog-F-15C.tsv").write_text(
        "1\tone\tF-15C\nB1\tSynthetic switch\tPanel\t\nB2\tBlocked hold\tPanel\tno release\n",
        encoding="utf-8",
    )
    state = {"session": "one", "request_seq": "0", "last": ""}
    sent: list[str] = []
    monkeypatch.setattr(native_commands, "bridge_status", lambda _path: dict(state))
    monkeypatch.setattr(native_commands, "live_session", lambda *_args: state["session"])

    def send(_root: Path, line: str, *, expected_session: str | None = None) -> int:
        assert expected_session == state["session"]
        sent.append(line)
        state.update(request_seq="1", last=line + " sent")
        return 1

    monkeypatch.setattr(native_commands, "send_request", send)
    return tmp_path, state, sent


def test_catalogue_preserves_disabled_reason_without_sending(
    native_env: tuple[Path, dict[str, str], list[str]],
) -> None:
    root, _, sent = native_env
    bindings = native_commands.catalogue(root, "F-15C")
    assert [b.identifier for b in bindings] == ["B1", "B2"]
    assert bindings[1].unavailable == "no release"
    assert sent == []


def test_catalogue_size_and_persistent_session_mismatch(
    native_env: tuple[Path, dict[str, str], list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = native_env
    path = root / "dcsctl/catalog-F-15C.tsv"
    path.write_text("x" * 2_000_001)
    with pytest.raises(InvalidInputError, match="size limit"):
        native_commands.catalogue(root, "F-15C")
    path.write_text("1\twrong\tF-15C\n")
    monkeypatch.setattr(native_commands, "_wait", lambda *_: "catalog F-15C ready")
    with pytest.raises(InvalidInputError, match="session mismatch"):
        native_commands.catalogue(root, "F-15C", refresh=True)


def test_jester_rejects_other_aircraft() -> None:
    with pytest.raises(InvalidInputError, match="F-14"):
        native_commands.jester_catalogue("P-51D")


@pytest.mark.parametrize(
    "data",
    ["1\tone\tF-15C\n", "1\tone\tF-15C\n../bad\tD\tC\t\n", "1\tone\tF-15C\nB1\tmissing fields\n"],
)
def test_malformed_rows_and_empty_catalogue_rejected(
    native_env: tuple[Path, dict[str, str], list[str]], data: str
) -> None:
    root, _, sent = native_env
    (root / "dcsctl/catalog-F-15C.tsv").write_text(data)
    with pytest.raises(InvalidInputError):
        native_commands.catalogue(root, "F-15C")
    assert sent == []


def test_stale_catalogue_requests_current_session_once(
    native_env: tuple[Path, dict[str, str], list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, state, sent = native_env
    state["session"] = "new"

    def send(_root: Path, line: str, *, expected_session: str | None = None) -> int:
        assert expected_session == "new"
        sent.append(line)
        (root / "dcsctl/catalog-F-15C.tsv").write_text("1\tnew\tF-15C\nB3\tNew switch\tPanel\t\n")
        state.update(request_seq="5", last="catalog F-15C ready")
        return 5

    monkeypatch.setattr(native_commands, "send_request", send)
    assert native_commands.catalogue(root, "F-15C")[0].identifier == "B3"
    assert sent == ["catalog F-15C"]


def test_native_exec_is_one_shot_and_effect_unverified(
    native_env: tuple[Path, dict[str, str], list[str]],
) -> None:
    root, _, sent = native_env
    text = native_commands.execute(
        root, "F-15C", "B1", True, threading.Event(), expected_session="one"
    )
    assert sent == ["bind B1"]
    assert "effect unverified" in text


def test_wait_tolerates_transient_empty_bridge_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    states = iter([{}, {"session": "one", "request_seq": "1", "last": "bind B1 sent"}])
    monkeypatch.setattr(native_commands, "bridge_status", lambda _p: next(states))
    assert (
        native_commands._wait(tmp_path, "one", 1, "bind B1 sent", threading.Event())
        == "bind B1 sent"
    )


@pytest.mark.parametrize(
    ("aircraft", "identifier", "allow", "expected", "guidance"),
    [
        ("A-10C_2", "B1", True, "one", "requires FC3"),
        ("F-15C", "UNKNOWN", True, "one", "Unknown native binding"),
        ("F-15C", "B2", True, "one", "no release"),
        ("F-15C", "B1", False, "one", "disabled or cancelled"),
        ("F-15C", "B1", True, "old", "Session changed"),
    ],
)
def test_native_guard_failures_send_nothing(  # noqa: PLR0917 - parameter matrix
    native_env: tuple[Path, dict[str, str], list[str]],
    aircraft: str,
    identifier: str,
    allow: bool,
    expected: str,
    guidance: str,
) -> None:
    root, _, sent = native_env
    with pytest.raises(InvalidInputError, match=guidance):
        native_commands.execute(
            root, aircraft, identifier, allow, threading.Event(), expected_session=expected
        )
    assert sent == []


def test_cancel_before_send_and_after_send_do_not_retry(
    native_env: tuple[Path, dict[str, str], list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, state, sent = native_env
    stop = threading.Event()
    stop.set()
    with pytest.raises(InvalidInputError, match="cancelled"):
        native_commands.execute(root, "F-15C", "B1", True, stop, expected_session="one")
    assert sent == []
    stop.clear()

    def send(_root: Path, line: str, *, expected_session: str | None = None) -> int:
        sent.append(line)
        stop.set()
        state["request_seq"] = "1"
        return 1

    monkeypatch.setattr(native_commands, "send_request", send)
    text = native_commands.execute(root, "F-15C", "B1", True, stop, expected_session="one")
    assert "Cancelled after sending" in text
    assert sent == ["bind B1"]


def test_wait_requires_exact_sequence_and_accepts_release_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    states = iter(
        [
            {"session": "one", "request_seq": "4", "last": "bind B1 sent"},
            {"session": "one", "request_seq": "5", "last": "pending release"},
            {"session": "one", "request_seq": "5", "last": "bind B1 sent"},
        ]
    )
    monkeypatch.setattr(native_commands, "bridge_status", lambda _root: next(states))
    assert (
        native_commands._wait(tmp_path, "one", 5, "bind B1 sent", threading.Event())
        == "bind B1 sent"
    )


@pytest.mark.parametrize(
    ("state", "guidance"),
    [
        ({"session": "two", "request_seq": "1", "last": "bind B1 sent"}, "outcome unverified"),
        ({"session": "one", "request_seq": "1", "last": "refused"}, "refused"),
    ],
)
def test_wait_rejects_session_change_or_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: dict[str, str], guidance: str
) -> None:
    monkeypatch.setattr(native_commands, "bridge_status", lambda _root: state)
    with pytest.raises(InvalidInputError, match=guidance):
        native_commands._wait(tmp_path, "one", 1, "bind B1 sent", threading.Event())


def test_wait_times_out_without_resending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([0.0, 0.0, 6.0])
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(
        native_commands, "bridge_status", lambda _root: {"session": "one", "request_seq": "0"}
    )
    with pytest.raises(InvalidInputError, match="timed out"):
        native_commands._wait(tmp_path, "one", 1, "bind B1 sent", threading.Event())


@pytest.fixture
def jester_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "Mods/aircraft/F14/Cockpit/command_defs.lua"
    path.parent.mkdir(parents=True)
    path.write_text(
        "commands = { PROXY_TEST = 10000, PROXY_BU_TEST = 10036, "
        "PROXY_LASE = 10047, PROXY_OTHER_TEST = 10080, PROXY_IGNORED = 10099, "
        "PROXY_UNKNOWN = 10070, NOT_PROXY = 10002, }"
    )
    monkeypatch.setattr(
        native_commands, "find_install", lambda: SimpleNamespace(path=str(tmp_path))
    )
    return tmp_path


def test_jester_uses_installed_ids_and_variant_limits(jester_install: Path) -> None:
    assert [b.identifier for b in native_commands.jester_catalogue("F-14B")] == ["10000", "10080"]
    assert [b.identifier for b in native_commands.jester_catalogue("F-14BU", jester_install)] == [
        "10000",
        "10036",
        "10047",
        "10080",
    ]
    with pytest.raises(InvalidInputError, match="F-14"):
        native_commands.jester_catalogue("P-51D", jester_install)


@pytest.mark.parametrize("value", [-1.0, 0.0, 1.0])
def test_jester_boundaries_send_once_without_claiming_response(
    native_env: tuple[Path, dict[str, str], list[str]], jester_install: Path, value: float
) -> None:
    root, _, sent = native_env
    text = native_commands.execute_jester(
        root, "F-14B", "10000", value, True, threading.Event(), expected_session="one"
    )
    assert sent == [f"jester 10000_{value:.6f}"]
    assert "response and aircraft effect unverified" in text


def test_jester_session_change_never_sends(
    native_env: tuple[Path, dict[str, str], list[str]], jester_install: Path
) -> None:
    root, _, sent = native_env
    with pytest.raises(InvalidInputError, match="Session changed"):
        native_commands.execute_jester(
            root, "F-14B", "10000", 1, True, threading.Event(), expected_session="old"
        )
    assert not sent


@pytest.mark.parametrize(
    ("identifier", "value", "allow", "guidance"),
    [
        ("10000", float("nan"), True, "finite value"),
        ("10000", float("inf"), True, "finite value"),
        ("10000", 1.01, True, "finite value"),
        ("10000", -1.01, True, "finite value"),
        ("10000", 0.0, False, "opt-in"),
        ("10070", 0.0, True, "installed catalogue"),
        ("10047", -1.0, True, "bounded lasing duration"),
    ],
)
def test_jester_invalid_or_indefinite_commands_are_refused(  # noqa: PLR0917 - parameter matrix
    native_env: tuple[Path, dict[str, str], list[str]],
    jester_install: Path,
    identifier: str,
    value: float,
    allow: bool,
    guidance: str,
) -> None:
    root, _, sent = native_env
    with pytest.raises(InvalidInputError, match=guidance):
        native_commands.execute_jester(
            root, "F-14BU", identifier, value, allow, threading.Event(), expected_session="one"
        )
    assert sent == []


@pytest.fixture
def axis_env(
    native_env: tuple[Path, dict[str, str], list[str]],
) -> tuple[Path, dict[str, str], list[str]]:
    root, _, _ = native_env
    path = root / "dcsctl/catalog-F-15C.tsv"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(
            "axis_pitch\tSynthetic pitch\tAxes\t\n"
            "axis_blocked\tUnavailable axis\tAxes\tunsupported\n"
        )
    return native_env


@pytest.mark.parametrize("value", [-1.0, 0.0, 1.0])
def test_axis_boundaries_send_once_without_neutral_or_effect_claim(
    axis_env: tuple[Path, dict[str, str], list[str]],
    value: float,
) -> None:
    root, _, sent = axis_env
    reply = native_commands.execute_axis(
        root, "F-15C", "axis_pitch", value, True, threading.Event(), expected_session="one"
    )
    assert sent == [f"axis axis_pitch_{value:.6f}"]
    assert "effect unverified" in reply
    assert "No automatic return to neutral" in reply


@pytest.mark.parametrize(
    ("identifier", "value", "allow", "session", "guidance"),
    [
        ("axis_pitch", float("nan"), True, "one", "finite value"),
        ("axis_pitch", float("inf"), True, "one", "finite value"),
        ("axis_pitch", -1.01, True, "one", "finite value"),
        ("axis_pitch", 1.01, True, "one", "finite value"),
        ("axis_pitch", 0.0, False, "one", "opt-in"),
        ("axis_pitch", 0.0, True, "old", "Session changed"),
        ("B1", 0.0, True, "one", "Unknown or unavailable axis"),
        ("axis_missing", 0.0, True, "one", "Unknown or unavailable axis"),
        ("axis_blocked", 0.0, True, "one", "Unknown or unavailable axis"),
    ],
)
def test_axis_guards_send_nothing(  # noqa: PLR0917 - parameter matrix
    axis_env: tuple[Path, dict[str, str], list[str]],
    identifier: str,
    value: float,
    allow: bool,
    session: str,
    guidance: str,
) -> None:
    root, _, sent = axis_env
    with pytest.raises(InvalidInputError, match=guidance):
        native_commands.execute_axis(
            root, "F-15C", identifier, value, allow, threading.Event(), expected_session=session
        )
    assert sent == []


def test_key_executor_rejects_axis_identifier(
    axis_env: tuple[Path, dict[str, str], list[str]],
) -> None:
    root, _, sent = axis_env
    with pytest.raises(InvalidInputError):
        native_commands.execute(
            root, "F-15C", "axis_pitch", True, threading.Event(), expected_session="one"
        )
    assert sent == []


def test_axis_cancellation_before_and_after_send(
    axis_env: tuple[Path, dict[str, str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _, sent = axis_env
    stop = threading.Event()
    stop.set()
    with pytest.raises(InvalidInputError):
        native_commands.execute_axis(
            root, "F-15C", "axis_pitch", 0.5, True, stop, expected_session="one"
        )
    assert sent == []
    stop.clear()

    def send(_root: Path, wire: str, *, expected_session: str | None = None) -> int:
        assert expected_session == "one"
        sent.append(wire)
        stop.set()
        return 9

    monkeypatch.setattr(native_commands, "send_request", send)
    reply = native_commands.execute_axis(
        root, "F-15C", "axis_pitch", 0.5, True, stop, expected_session="one"
    )
    assert "Cancelled after sending" in reply
    assert sent == ["axis axis_pitch_0.500000"]


def test_axis_uses_exact_sequence_and_rejects_refused_ack(
    axis_env: tuple[Path, dict[str, str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, state, sent = axis_env

    def send(_root: Path, wire: str, *, expected_session: str | None = None) -> int:
        sent.append(wire)
        state.update(request_seq="13", last="axis refused")
        return 13

    monkeypatch.setattr(native_commands, "send_request", send)
    with pytest.raises(InvalidInputError, match="did not accept"):
        native_commands.execute_axis(
            root, "F-15C", "axis_pitch", 0.5, True, threading.Event(), expected_session="one"
        )
    assert sent == ["axis axis_pitch_0.500000"]

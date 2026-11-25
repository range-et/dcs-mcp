# SPDX-License-Identifier: GPL-3.0-or-later
"""Real persisted chat turns with mocked recognition and final aircraft executors."""

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    catalog_tools,
    chat_backend,
    command_chat,
    command_dialogue,
    native_commands,
    needle_commands,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.natural_commands import (
    Airbrake,
    Browse,
    CatalogAction,
    Flaps,
    Gear,
    Lights,
    Throttle,
)


def write_status(
    profile: Path,
    session: str = "one",
    aircraft: str = "F-15C",
    *,
    paused: bool = False,
) -> None:
    folder = profile / "dcsctl"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "status.txt").write_text(
        f"protocol=1\nsession={session}\naircraft={aircraft}\n"
        f"paused={str(paused).lower()}\nmultiplayer=false\n"
    )


@pytest.fixture
def dialogue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    profile = tmp_path / "profile"
    write_status(profile)
    store = ChatStore(tmp_path / "history")
    store.save_settings(ChatSettings(router="needle", dcs_dir=str(profile), allow_commands=True))
    chat = store.new_chat()
    stop = threading.Event()
    clock = [100.0]
    monkeypatch.setattr(command_dialogue, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(command_dialogue, "_pending", {})
    native = MagicMock(return_value="Navigation lights toggle sent; effect unverified.")
    axis = MagicMock(return_value="Maximum throttle sent; effect unverified.")

    def recognize(_aircraft: str, text: str) -> Lights | Throttle | None:
        normalized = text.casefold().strip()
        if "light" in normalized:
            intent = Lights(
                kind="navigation" if "navigation" in normalized else "unspecified", state="on"
            )
            raise needle_commands.UncertainIntentError(intent)
        if "afterburner" in normalized:
            raise needle_commands.UncertainIntentError(Throttle(setting="afterburner"))
        return None

    recognizer = MagicMock(side_effect=recognize)
    monkeypatch.setattr(chat_backend, "try_reply", lambda *_args: None)
    monkeypatch.setattr(chat_backend, "needle_proposal", lambda *_args: None)
    monkeypatch.setattr(needle_commands, "recognize", recognizer)
    monkeypatch.setattr(catalog_tools, "recognize", lambda *_args: None)
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_args: [
            native_commands.Binding("NAV", "Navigation lights", "Systems"),
            native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis"),
        ],
    )
    monkeypatch.setattr(native_commands, "execute", native)
    monkeypatch.setattr(native_commands, "execute_axis", axis)

    def turn(text: str, chat_id: str = chat) -> str:
        store.append(chat_id, "user", text)
        answer = chat_backend.respond(store, chat_id, text, stop)
        store.append(chat_id, "assistant", answer)
        return answer

    return SimpleNamespace(
        store=store,
        chat=chat,
        profile=profile,
        stop=stop,
        native=native,
        axis=axis,
        recognize=recognizer,
        turn=turn,
        clock=clock,
    )


def test_all_lights_navigation_yes_preserves_context_and_sends_once(
    dialogue: SimpleNamespace,
) -> None:
    assert "light" in dialogue.turn("all lights on").casefold()
    dialogue.native.assert_not_called()
    assert "toggle" in dialogue.turn("navigation lights").casefold()
    dialogue.native.assert_not_called()
    assert "sent" in dialogue.turn("yes").casefold()
    dialogue.native.assert_called_once_with(
        dialogue.profile, "F-15C", "NAV", True, dialogue.stop, expected_session="one"
    )
    dialogue.turn("yes")
    assert dialogue.native.call_count == 1


def test_navigation_on_requires_explicit_confirmation_for_toggle(dialogue: SimpleNamespace) -> None:
    question = dialogue.turn("navigation lights on")
    assert "toggle" in question.casefold()
    dialogue.native.assert_not_called()
    calls = dialogue.recognize.call_count
    dialogue.turn("yes")
    assert dialogue.recognize.call_count == calls
    dialogue.native.assert_called_once()


def test_afterburner_yes_confirms_exact_both_engine_maximum(dialogue: SimpleNamespace) -> None:
    question = dialogue.turn("afterburner")
    assert "maximum" in question.casefold()
    dialogue.axis.assert_not_called()
    dialogue.turn("yes")
    dialogue.axis.assert_called_once_with(
        dialogue.profile,
        "F-15C",
        "axis_a2004cdnil",
        -1.0,
        True,
        dialogue.stop,
        expected_session="one",
    )


def test_no_discards_proposal_and_later_yes_cannot_replay(dialogue: SimpleNamespace) -> None:
    dialogue.turn("navigation lights on")
    assert "cancel" in dialogue.turn("no").casefold()
    dialogue.turn("yes")
    dialogue.native.assert_not_called()


def test_confirmation_is_isolated_between_chats(dialogue: SimpleNamespace) -> None:
    dialogue.turn("navigation lights on")
    other = dialogue.store.new_chat()
    dialogue.turn("yes", other)
    dialogue.native.assert_not_called()
    dialogue.turn("yes")
    dialogue.native.assert_called_once()


def test_new_aircraft_session_invalidates_pending_confirmation(dialogue: SimpleNamespace) -> None:
    dialogue.turn("navigation lights on")
    write_status(dialogue.profile, session="two")
    answer = dialogue.turn("yes")
    assert "sent" in answer.casefold()
    dialogue.native.assert_not_called()


def test_revoked_permission_cannot_be_bypassed_by_yes(dialogue: SimpleNamespace) -> None:
    dialogue.turn("afterburner")
    settings = dialogue.store.settings().model_copy(update={"allow_commands": False})
    dialogue.store.save_settings(settings)
    dialogue.turn("yes")
    dialogue.axis.assert_not_called()


def test_cancelled_confirmation_does_not_dispatch(dialogue: SimpleNamespace) -> None:
    dialogue.turn("navigation lights on")
    dialogue.stop.set()
    with pytest.raises(InterruptedError):
        dialogue.turn("yes")
    dialogue.native.assert_not_called()


def test_expired_confirmation_is_consumed_and_not_replayed(dialogue: SimpleNamespace) -> None:
    dialogue.turn("navigation lights on")
    dialogue.clock[0] += command_dialogue.TTL
    assert "expired" in dialogue.turn("yes").casefold()
    assert "no pending" in dialogue.turn("yes").casefold()
    dialogue.native.assert_not_called()


def test_paused_confirmation_can_resume_once_after_unpause(dialogue: SimpleNamespace) -> None:
    dialogue.turn("navigation lights on")
    write_status(dialogue.profile, paused=True)
    assert "paused" in dialogue.turn("yes").casefold()
    dialogue.native.assert_not_called()
    write_status(dialogue.profile)
    dialogue.turn("yes please!")
    dialogue.native.assert_called_once()


@pytest.mark.parametrize("changes", [{"router": "deterministic"}, {"dcs_dir": ""}])
def test_changed_routing_invalidates_confirmation(
    dialogue: SimpleNamespace,
    changes: dict[str, str],
) -> None:
    dialogue.turn("navigation lights on")
    dialogue.store.save_settings(dialogue.store.settings().model_copy(update=changes))
    assert "routing changed" in dialogue.turn("yes").casefold()
    dialogue.native.assert_not_called()


def test_stop_between_backend_and_dialogue_checks_consumes_without_action(
    dialogue: SimpleNamespace,
) -> None:
    dialogue.turn("navigation lights on")
    dialogue.stop.set()
    with pytest.raises(InterruptedError):
        command_dialogue.handle(dialogue.store, dialogue.chat, "yes", dialogue.stop)
    dialogue.stop.clear()
    assert "no pending" in dialogue.turn("yes").casefold()
    dialogue.native.assert_not_called()


def test_yes_to_light_group_question_repeats_question_without_guessing(
    dialogue: SimpleNamespace,
) -> None:
    first = dialogue.turn("all lights on")
    assert dialogue.turn("yes") == first
    dialogue.native.assert_not_called()
    dialogue.turn("nav")
    dialogue.turn("confirm")
    dialogue.native.assert_called_once()


@pytest.mark.parametrize("first", ["all lights on", "navigation lights on"])
def test_unrelated_turn_discards_old_confirmation(dialogue: SimpleNamespace, first: str) -> None:
    dialogue.turn(first)
    dialogue.turn("hello")
    assert "no pending" in dialogue.turn("yes").casefold()
    dialogue.native.assert_not_called()


def test_expired_and_oldest_pending_entries_are_evicted(
    dialogue: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dialogue.turn("navigation lights on")
    dialogue.clock[0] += command_dialogue.TTL
    second = dialogue.store.new_chat()
    dialogue.turn("navigation lights on", second)
    assert "no pending" in dialogue.turn("yes").casefold()
    monkeypatch.setattr(command_dialogue, "LIMIT", 1)
    dialogue.turn("navigation lights on")
    assert "no pending" in dialogue.turn("yes", second).casefold()
    dialogue.native.assert_not_called()


@pytest.mark.parametrize(
    ("intent", "words"),
    [
        (Lights(kind="cockpit", state="on"), "cockpit lights"),
        (Gear(state="down"), "gear down"),
        (Airbrake(state="extend"), "airbrake"),
        (Flaps(position="landing"), "landing"),
        (Throttle(setting="idle"), "idle"),
        (Throttle(setting="increase"), "one step"),
        (Throttle(setting="decrease"), "one step"),
        (Throttle(setting="afterburner_off"), "no verified detent"),
        (Throttle(setting="afterburner"), "maximum"),
        (Throttle(setting="maximum"), "maximum"),
    ],
)
def test_confirmation_description_names_specific_action(
    intent: Lights | Throttle | Airbrake | Flaps | Gear,
    words: str,
) -> None:
    assert words in command_dialogue.describe(intent).casefold()


def test_browse_and_certain_proposals_do_not_create_pending_confirmation(
    dialogue: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listing = MagicMock(return_value="installed controls")
    monkeypatch.setattr(command_chat, "listing", listing)
    dialogue.recognize.side_effect = None
    dialogue.recognize.return_value = Browse(query="lights")
    assert dialogue.turn("show controls") == "installed controls"
    dialogue.recognize.return_value = Lights(kind="navigation", state="toggle")
    dialogue.turn("toggle navigation lights")
    dialogue.native.assert_called_once()
    assert "no pending" in dialogue.turn("yes").casefold()


def test_unavailable_light_kind_and_nonafterburning_aircraft_do_not_offer_yes(
    dialogue: SimpleNamespace,
) -> None:
    dialogue.recognize.side_effect = needle_commands.UncertainIntentError(
        Lights(kind="cockpit", state="on")
    )
    assert "no reviewed" in dialogue.turn("cockpit lights on").casefold()
    assert "no pending" in dialogue.turn("yes").casefold()
    write_status(dialogue.profile, aircraft="P-51D")
    dialogue.recognize.side_effect = needle_commands.UncertainIntentError(
        Throttle(setting="afterburner")
    )
    assert "no afterburner" in dialogue.turn("afterburner").casefold()
    assert "no pending" in dialogue.turn("yes").casefold()
    dialogue.axis.assert_not_called()


def test_explicit_full_afterburner_uncertainty_still_requires_confirmation(
    dialogue: SimpleNamespace,
) -> None:
    dialogue.recognize.side_effect = needle_commands.UncertainIntentError(
        Throttle(setting="full_afterburner")
    )
    assert "maximum" in dialogue.turn("full afterburner").casefold()
    dialogue.axis.assert_not_called()
    dialogue.turn("yes")
    dialogue.axis.assert_called_once()


@pytest.mark.parametrize("axis", [False, True])
def test_catalogue_proposal_confirmation_names_value_and_revalidates_before_dispatch(
    dialogue: SimpleNamespace,
    axis: bool,
) -> None:
    action = CatalogAction(
        source="axis" if axis else "native",
        identifier="axis_a2004cdnil" if axis else "NAV",
        interface="axis" if axis else "bind",
        label="Throttle Both" if axis else "Toggle navigation lights",
        value=0.25 if axis else None,
    )
    dialogue.recognize.side_effect = needle_commands.UncertainIntentError(action)
    question = dialogue.turn("move this installed control")
    assert action.label in question
    if axis:
        assert "0.25" in question
    dialogue.native.assert_not_called()
    dialogue.axis.assert_not_called()
    dialogue.turn("yes")
    executor = dialogue.axis if axis else dialogue.native
    executor.assert_called_once()
    assert executor.call_args.kwargs["expected_session"] == "one"
    dialogue.turn("yes")
    assert executor.call_count == 1


def test_certain_catalogue_toggle_still_requires_user_confirmation(
    dialogue: SimpleNamespace,
) -> None:
    dialogue.recognize.side_effect = None
    dialogue.recognize.return_value = CatalogAction(
        source="native", identifier="RADAR", interface="bind", label="Radar On/Off"
    )
    question = dialogue.turn("switch radar on")
    assert "Radar On/Off" in question
    assert "yes or no" in question
    dialogue.native.assert_not_called()
    dialogue.turn("no")
    dialogue.native.assert_not_called()

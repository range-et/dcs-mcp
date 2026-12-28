# SPDX-License-Identifier: GPL-3.0-or-later
"""DCS & multi-sim tactical scenario unit tests across all 17 DCS situations and 37 archetypes."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from dcsctl.adapters import sim_assistant
from dcsctl.core import lua_data, mission_corpus, routing_gate, scenario_builder
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.scenario_builder import ALL_SITUATIONS, ScenarioSpec


@pytest.mark.parametrize(
    ("aircraft", "situation", "expected_tokens"),
    [
        ("F-16C_50", "bvr_intercept", ("F-16C_50", "40EF17B7", '["plane"]')),
        ("FA-18C_hornet", "bfm_fox2", ("FA-18C_hornet", "LAU-115_2*LAU-127_AIM-9M")),
        ("F-16C_50", "guns_dogfight", ("F-16C_50", '["gun"] = 100')),
        ("F-14B", "bomber_intercept", ("F-14B", "Tu-95MS", "AIM_54C_Mk47")),
        ("A-10A", "ag_cas_strike", ("A-10A", "T-72B", "BMP-2", "Ural-375")),
        ("F-14B", "tgp_lgb_strike", ("F-14B", "{F14-LANTIRN-TP}", "{BRU-32 GBU-12}")),
        ("F-16C_50", "sead_strike", ("F-16C_50", "B06DD79A", "Kub 1S91 str", "Osa 9A33 ln")),
        ("Su-25T", "sead_strike", ("Su-25T", "B5CA9846", "Kub 2P25 ln")),
        ("FA-18C_hornet", "anti_ship_strike", ("FA-18C_hornet", "AGM_84D", "ALBATROS", "MOLNIYA")),
        ("FA-18C_hornet", "carrier_deck", ("FA-18C_hornet", "Stennis", "linkUnit")),
        ("Su-33", "carrier_deck", ("Su-33", "KUZNECOW", "linkUnit")),
        ("F-14B", "carrier_approach", ("F-14B", "Stennis", '["type"] = "Land"')),
        (
            "FA-18C_hornet",
            "carrier_case3_night",
            ("FA-18C_hornet", "Stennis", '["start_time"] = 79200'),
        ),
        ("F-16C_50", "aar_tanker", ("F-16C_50", "KC-135", "Texaco-Tanker")),
        ("FA-18C_hornet", "aar_tanker", ("FA-18C_hornet", "KC135MPRS", "Texaco-Tanker")),
        ("F-16C_50", "emergency_divert", ("F-16C_50", '["fuel"] = 576')),
        ("F-15C", "land_approach", ("F-15C", '["type"] = "Land"')),
        ("F-16C_50", "cold_start", ("F-16C_50", "TakeOffParking")),
        ("Su-27", "airshow", ("Su-27", '["gun"] = 0')),
        ("P-51D", "free_flight", ("P-51D", "Turning Point")),
    ],
)
def test_all_17_dcs_tactical_situations_compile_valid_miz_and_lua(
    tmp_path: Path,
    aircraft: str,
    situation: str,
    expected_tokens: tuple[str, ...],
) -> None:
    spec = scenario_builder.generate_random_situation(aircraft, 42, situation)
    verdict = mission_corpus.evaluate_mission_sanity(spec)
    assert verdict.keep, f"Generated spec failed sanity check: {verdict}"
    miz = scenario_builder.write_scenario_miz(
        spec, tmp_path, filename=f"{aircraft}_{situation}.miz"
    )
    assert miz.is_file()
    with zipfile.ZipFile(miz) as zf:
        mission_lua = zf.read("mission").decode("utf-8")
        assert zf.read("theatre").decode("utf-8") == "Caucasus"
    parsed = lua_data.parse(mission_lua.replace("mission =", "return", 1)).value
    assert isinstance(parsed, dict)
    for token in expected_tokens:
        assert token in mission_lua
    prompts = mission_corpus.build_mission_prompts(spec)
    probes = mission_corpus.build_tiered_probes(spec)
    assert len(prompts) >= 2
    assert [p.tier for p in probes] == ["simple", "complex", "weird"]
    assert all(p.spoken_text.startswith("Hey Joker,") for p in probes)


def test_all_17_situations_capability_pruning_and_prompt_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Verify every invalid aircraft x situation combination is rejected by BOTH
    # generate_random_situation and evaluate_mission_sanity.
    invalid_pairs = (
        ("F-16C_50", "carrier_deck", "non_carrier_on_carrier"),
        ("F-16C_50", "carrier_case3_night", "non_carrier_on_carrier"),
        ("TF-51D", "bfm_fox2", "unarmed_in_combat"),
        ("TF-51D", "ag_cas_strike", "unarmed_in_combat"),
        ("A-10A", "bvr_intercept", "non_bvr_in_bvr"),
        ("P-51D", "bfm_fox2", "no_wvr_missiles"),
        ("F-15C", "ag_cas_strike", "no_ag_capability"),
        ("F-15C", "sead_strike", "no_sead_capability"),
        ("Su-27", "sead_strike", "no_sead_capability"),
        ("F-15C", "anti_ship_strike", "no_anti_ship_capability"),
        ("P-51D", "aar_tanker", "no_aar_capability"),
        ("A-10A", "bomber_intercept", "no_high_alt_intercept"),
    )
    for ac, sit, expected_reason in invalid_pairs:
        with pytest.raises(InvalidInputError):
            scenario_builder.generate_random_situation(ac, 7, sit)
        spec = ScenarioSpec(aircraft=ac, situation=sit)  # type: ignore[arg-type]
        verdict = mission_corpus.evaluate_mission_sanity(spec)
        assert not verdict.keep
        assert expected_reason in verdict.reason

    # Case III night requires night + IMC weather
    day_case3 = ScenarioSpec(
        aircraft="FA-18C_hornet",
        situation="carrier_case3_night",
        use_carrier=True,
        time_of_day="noon",
        weather="clear",
    )
    v_day = mission_corpus.evaluate_mission_sanity(day_case3)
    assert not v_day.keep
    assert "not_case3_night_imc" in v_day.reason

    # Cover every remaining prompt + tiered-probe variant across new situations
    for ac, sit in (
        ("F-14B", "bomber_intercept"),
        ("F-16C_50", "bomber_intercept"),
        ("F-15C", "bomber_intercept"),
        ("FA-18C_hornet", "bfm_fox2"),
        ("Su-27", "bfm_fox2"),
        ("A-10A", "bfm_fox2"),
        ("F-16C_50", "ag_cas_strike"),
        ("P-51D", "ag_cas_strike"),
        ("A-10A", "ag_cas_strike"),
        ("F-16C_50", "sead_strike"),
        ("Su-25T", "sead_strike"),
        ("FA-18C_hornet", "anti_ship_strike"),
        ("Su-33", "anti_ship_strike"),
        ("FA-18C_hornet", "aar_tanker"),
        ("F-16C_50", "emergency_divert"),
        ("FA-18C_hornet", "carrier_case3_night"),
    ):
        spec = ScenarioSpec(aircraft=ac, situation=sit)  # type: ignore[arg-type]
        assert mission_corpus.build_mission_prompts(spec)
        assert len(mission_corpus.build_tiered_probes(spec)) == 3

    # Verify new advisory intents pass evaluate_debug_delta cleanly
    for intent, phrase in (
        ("divert_advice", "Hey Joker, nearest friendly divert"),
        ("fuel_check", "Hey Joker, check my fuel"),
        ("ag_workflow", "Hey Joker, walk me through air to ground attack"),
        ("sead_workflow", "Hey Joker, walk me through air to ground attack"),
        ("aar_workflow", "Hey Joker, walk me through air to air refueling"),
    ):
        probe = mission_corpus.PilotProbe(tier="simple", spoken_text=phrase, expected_intent=intent)
        delta = mission_corpus.evaluate_debug_delta(
            probe,
            phrase,
            phrase.removeprefix("Hey Joker, "),
            "Batumi is 18 nm bearing 210, runway 13.",
            {"request_seq": "1"},
            {"request_seq": "1"},
        )
        assert delta.matched_expectation

    # Workflow walkthrough mentioning a manual/unavailable bind still passes, while a mutating
    # command returning 'currently unavailable' still fails.
    wf_probe = mission_corpus.PilotProbe(
        tier="complex",
        spoken_text="Hey Joker, walk me through air to ground attack",
        expected_intent="ag_workflow",
    )
    assert mission_corpus.evaluate_debug_delta(
        wf_probe,
        wf_probe.spoken_text,
        "walk me through air to ground attack",
        "Air-to-Ground Mode is currently unavailable directly; press 7 on your keyboard.",
        {"request_seq": "1"},
        {"request_seq": "1"},
    ).matched_expectation
    mut_probe = mission_corpus.PilotProbe(
        tier="simple",
        spoken_text="Hey Joker, lock him up",
        expected_intent="radar_lock",
    )
    assert not mission_corpus.evaluate_debug_delta(
        mut_probe,
        mut_probe.spoken_text,
        "lock him up",
        "Target Lock is currently unavailable.",
        {"request_seq": "1"},
        {"request_seq": "1"},
    ).matched_expectation

    # Lights probes must reject electrical/battery/main-power switch actuations while
    # allowing legitimate lighting or status replies.
    lights_probe = mission_corpus.PilotProbe(
        tier="complex",
        spoken_text="Hey Joker, turn on navigation lights and check status",
        expected_intent="lights_or_status",
    )
    bad_pwr = mission_corpus.evaluate_debug_delta(
        lights_probe,
        lights_probe.spoken_text,
        "turn on navigation lights and check status",
        "Sent Electric Power Switch.",
        {"request_seq": "1"},
        {"request_seq": "2"},
    )
    assert not bad_pwr.matched_expectation
    assert bad_pwr.delta_reason == "wrong_system_power_switch"
    ok_lights = mission_corpus.evaluate_debug_delta(
        lights_probe,
        lights_probe.spoken_text,
        "turn on navigation lights and check status",
        "Navigation lights toggled on. Airborne 310 kt IAS.",
        {"request_seq": "1"},
        {"request_seq": "2"},
    )
    assert ok_lights.matched_expectation

    # Repeat-call refusal probes pass only when Joker cites repeat-call guard with 0 DCS diffs.
    rep_probe = mission_corpus.PilotProbe(
        tier="simple", spoken_text="Hey Joker, eject", expected_intent="repeat_guard_refuse"
    )
    assert mission_corpus.evaluate_debug_delta(
        rep_probe,
        "Hey Joker, eject",
        "eject",
        "Repeat call required: say 'eject, eject, eject' to eject.",
        {"request_seq": "1"},
        {"request_seq": "1"},
    ).matched_expectation
    bad_rep = mission_corpus.evaluate_debug_delta(
        rep_probe,
        "Hey Joker, eject",
        "eject",
        "Sent Eject (3 times).",
        {"request_seq": "1"},
        {"request_seq": "2"},
    )
    assert not bad_rep.matched_expectation
    assert bad_rep.delta_reason == "repeat_guard_missed"

    # Pre-filtering in sim_assistant._request_context excludes Electric Power Switch on
    # non-power/ASR-garbled lights commands while keeping Navigation lights discoverable.
    stub_found = {
        "aircraft": "Su-33",
        "session": "s1",
        "commands": [
            {
                "id": "d1",
                "label": "Electric Power Switch",
                "category": "Systems",
                "interface": "bind",
            },
            {
                "id": "d2",
                "label": "Navigation lights",
                "category": "Systems",
                "interface": "bind",
            },
        ],
    }
    monkeypatch.setattr(
        sim_assistant,
        "_resolve_live_context",
        lambda *_a, **_kw: (
            stub_found,
            "Flight state: AIRBORNE, 310 kt IAS.",
            False,
            Path("."),
        ),
    )
    discovered: dict[str, tuple[str, str, str, str]] = {}
    sys_prompt, _ = sim_assistant._request_context(
        ChatSettings(dcs_dir="."),
        "turn on Avadice and lights and check status",
        discovered,
    )
    assert "d1" not in discovered
    assert "Electric Power Switch" not in sys_prompt
    assert "d2" in discovered

    # Pre-filtering in sim_assistant._request_context excludes cross-guarded controls
    # (Hornet Fire Warning/Extinguisher, Eject) on weapon release ('fox 2, fox 2').
    hornet_found = {
        "aircraft": "FA-18C_hornet",
        "session": "s2",
        "commands": [
            {
                "id": "f1",
                "label": "Left Engine/AMAD Fire Warning/Extinguisher Light Switch - RELEASE",
                "category": "Systems",
                "interface": "bind",
            },
            {
                "id": "f2",
                "label": "Eject (3 times)",
                "category": "Emergency",
                "interface": "bind",
            },
            {
                "id": "f3",
                "label": "Gun Trigger - SECOND DETENT (Press to shoot)",
                "category": "HOTAS",
                "interface": "bind",
            },
        ],
    }
    monkeypatch.setattr(
        sim_assistant,
        "_resolve_live_context",
        lambda *_a, **_kw: (
            hornet_found,
            "Flight state: AIRBORNE, 350 kt IAS.",
            False,
            Path("."),
        ),
    )
    hornet_disc: dict[str, tuple[str, str, str, str]] = {}
    hornet_sys, _ = sim_assistant._request_context(
        ChatSettings(dcs_dir="."),
        "fox 2, fox 2",
        hornet_disc,
    )
    assert "f1" not in hornet_disc
    assert "f2" not in hornet_disc
    assert "Fire Warning/Extinguisher" not in hornet_sys
    assert "Eject (3 times)" not in hornet_sys
    assert "f3" in hornet_disc

    # Cover ALL_SITUATIONS exhaustive match against build_multisim_scenarios('dcs')
    dcs_scenarios = mission_corpus.build_multisim_scenarios("dcs")
    assert {s.situation for s in dcs_scenarios} == set(ALL_SITUATIONS)


def test_multisim_37_tactical_scenarios_and_router_sanity() -> None:
    all_scenarios = mission_corpus.build_multisim_scenarios("all")
    assert len(all_scenarios) == 37
    assert len({s.scenario_id for s in all_scenarios}) == 37
    assert len(mission_corpus.build_multisim_scenarios("dcs")) == 17
    assert len(mission_corpus.build_multisim_scenarios("bms")) == 10
    assert len(mission_corpus.build_multisim_scenarios("nuclear_option")) == 10
    with pytest.raises(ValueError, match="Unknown simulator filter"):
        mission_corpus.build_multisim_scenarios("xplane")

    # Every scenario across all 3 sims has non-empty probes that cleanly route through Option B gate
    for scen in all_scenarios:
        assert scen.summary
        assert len(scen.voice_prompts) >= 2
        for prompt in scen.voice_prompts:
            cmd = prompt.removeprefix("Hey Joker, ").strip()
            ctx = routing_gate.RouteContext(
                aircraft=scen.aircraft,
                is_dcs=scen.sim == "dcs",
                supports_power=scen.sim in ("dcs", "bms"),
            )
            dec = routing_gate.decide_route(cmd, True, True, ctx)
            assert dec.reason
            if not ctx.candidates:
                assert dec.target in ("local", "cloud")
                assert dec.local_mode in ("power", "checklist", "vector") or dec.target == "cloud"

    # Verify build_mission_lua rejects invalid bandit aircraft (neither SUPPORTED nor RED_BOMBERS)
    with pytest.raises(InvalidInputError, match="Unsupported bandit aircraft"):
        scenario_builder.build_mission_lua(
            ScenarioSpec(aircraft="F-16C_50", bandit_aircraft="UFO-Bandit")
        )
    # Verify non-aar_tanker include_tanker uses offset coordinates with KC-135
    lua_offset_tanker = scenario_builder.build_mission_lua(
        ScenarioSpec(aircraft="F-16C_50", situation="free_flight", include_tanker=True)
    )
    assert "KC-135" in lua_offset_tanker
    assert scenario_builder._lua_red_threats("", 1, 1, 0.0, 0.0, 0.0) == ""
    assert lua_data.parse(lua_offset_tanker.replace("mission =", "return", 1)).value

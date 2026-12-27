# SPDX-License-Identifier: GPL-3.0-or-later
"""Coverage for lifted Slate v3 flows, Random Situation Generator, and Combat Brain upgrades."""

from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import dcsctl
from dcsctl.adapters import auto_cms, cockpit_ops, dcs_runtime, dcs_tools, slash_commands
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core import assists, clickable, lua_data, scenario_builder
from dcsctl.core.assists import CombatBrainProfile, FlightContext, ThreatState
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError, InvalidInputError


def test_compiled_slate_v3_flows() -> None:
    st_launch = {
        "aircraft": "F-16C_50",
        "session": "s1",
        "paused": "false",
        "multiplayer": "false",
        "flight.ias_mps": "200",
        "flight.altitude_agl_m": "1500",
        "flight.mechanical.gear.value": "0",
        "flight.snares.chaff": "30",
        "flight.snares.flare": "30",
        "flight.threat.missile_launch": "true",
        "flight.threat.bearing_deg": "60",
    }
    dec = dcsctl.dcs_combat_brain_flow(st_launch, 0.0, 10.0, True)
    assert dec.action == "both"
    assert "break right" in dec.callout

    ctx_txt = dcsctl.dcs_flight_context_flow(
        {
            "aircraft": "F-16C_50",
            "session": "s1",
            "flight.ias_mps": "180.0",
            "flight.altitude_agl_m": "1000.0",
            "flight.mechanical.gear.value": "0",
            "flight.payload.gun_rounds": "510",
            "flight.payload.missiles": "0",
        },
        "1 hostile",
    )
    assert "0 missiles (guns only)" in ctx_txt
    assert "1 hostile" in ctx_txt

    ev = dcsctl.evasion_callout_flow(
        {
            "flight.self.Heading": "0.0",
            "flight.altitude_agl_m": "1000",
            "flight.threat.radar_lock": "true",
            "flight.threat.bearing_deg": "30.0",
        }
    )
    assert "turn left to notch" in ev

    assert dcsctl.wake_command_flow("Hey Joker, gear down") == "gear down"
    assert dcsctl.wake_command_flow("[BLANK_AUDIO]") is None

    pres = dcsctl.reply_presentation_flow("1-1", 8, "JOKER", "**Master Arm** ON.\n[Debug] x")
    assert pres.hud_wire == "1-1\n8\nok\nJOKER\nMaster Arm ON."
    assert pres.spoken_text == "Master Arm ON."

    sample_lua = 'elements["PNT_392"] = default_axis(_("HMCS Symbology Intensity Knob"))'
    assert dcsctl.clickable_highlight_flow(sample_lua, "hmcs", 1) == "1_PNT_392"
    assert dcsctl.clickable_highlight_flow(sample_lua, "nonexistent", 1) == ""
    assert clickable.build_highlight_wire(()) == ""

    rsum = dcsctl.random_situation_flow("FA-18C_hornet", 42, "carrier_approach")
    assert rsum["has_player"] is True
    assert rsum["has_carrier"] is True


def test_combat_brain_upgrades_and_edge_branches() -> None:
    # Low-altitude 12 o'clock launch warns watch altitude instead of diving into terrain.
    low_ctx = FlightContext(
        airborne=True,
        altitude_agl_ft=400.0,
        heading_deg=0.0,
        flaps_down=True,
        aoa_deg=8.1,
        vertical_speed_fpm=-700.0,
    )
    assert "watch altitude" in assists.advise_evasion(
        low_ctx, ThreatState(missile_launch=True, bearing_deg=5.0)
    )
    fmt = assists.format_flight_context(
        low_ctx,
        ThreatState(radar_lock=True, bearing_deg=90.0, bearing_frame="compass", emitters=3),
    )
    assert "flaps DOWN" in fmt
    assert "AoA 8.1 deg" in fmt
    assert "VSI -700 fpm" in fmt
    assert "true 090 (3 emitters)" in fmt

    # Independent launch cooldown: recent lock at t=9.5 does NOT starve missile launch at t=10.0.
    high_ctx = FlightContext(airborne=True, altitude_agl_ft=5000.0, heading_deg=0.0)
    d_launch = assists.decide_auto_cms(
        high_ctx,
        ThreatState(missile_launch=True, bearing_deg=60.0, chaff_count=10, flare_count=10),
        last_dispense_at=9.5,
        now=10.0,
        last_launch_at=0.0,
    )
    assert d_launch.action == "both"
    d_multi = assists.decide_auto_cms(
        high_ctx,
        ThreatState(radar_lock=True, emitters=2, bearing_deg=30.0, chaff_count=10),
        last_dispense_at=0.0,
        now=10.0,
    )
    assert d_multi.action == "chaff"
    assert "Multiple spikes" in d_multi.callout

    # Storm-safe carrier deck (46 kt headwind with gear down at 65 ft ASL is NOT airborne).
    deck = assists.parse_dcs_flight_state(
        {
            "aircraft": "FA-18C_hornet",
            "flight.ias_mps": "24.0",
            "flight.altitude_agl_m": "20.0",
            "flight.mechanical.gear.value": "1.0",
            "flight.mechanical.flaps.value": "0.5",
            "flight.aoa_rad": "0.1",
            "flight.vertical_speed_mps": "0.0",
        }
    )
    assert deck.airborne is False
    assert deck.flaps_down is True
    assert deck.aoa_deg is not None
    assert deck.vertical_speed_fpm == 0.0
    # Non-finite threat values safely ignored.
    thr_nan = assists.parse_dcs_threat_state(
        {"flight.threat.bearing_deg": "", "flight.threat.emitters": "nan"}
    )
    assert thr_nan.bearing_deg is None
    assert thr_nan.emitters == 0


def test_random_situation_generator_all_modes_and_lua_validity() -> None:
    with pytest.raises(InvalidInputError, match="Unsupported scenario aircraft"):
        scenario_builder.generate_random_situation("UnknownJet", 1)
    with pytest.raises(InvalidInputError, match="Unsupported situation"):
        scenario_builder.generate_random_situation("F-16C_50", 1, "space_battle")
    with pytest.raises(InvalidInputError, match="not carrier-capable"):
        scenario_builder.generate_random_situation("F-16C_50", 1, "carrier_deck")
    with pytest.raises(InvalidInputError, match="not carrier-capable"):
        scenario_builder.build_mission_lua(
            scenario_builder.ScenarioSpec(aircraft="F-16C_50", use_carrier=True)
        )

    for ac, sit in (
        ("F-16C_50", "land_approach"),
        ("FA-18C_hornet", "carrier_deck"),
        ("F-14B", "carrier_approach"),
        ("Su-33", "carrier_deck"),
        ("F-16C_50", "guns_dogfight"),
        ("P-51D", "guns_dogfight"),
        ("F-15C", "bvr_intercept"),
        ("Su-27", "airshow"),
        ("F-16C_50", "cold_start"),
        ("F-16C_50", "free_flight"),
        ("F-14B", "any"),
        ("P-51D", "any"),
    ):
        spec = scenario_builder.generate_random_situation(ac, 17, sit)
        lua_src = scenario_builder.build_mission_lua(spec)
        parsed = lua_data.parse(lua_src.replace("mission =", "return", 1)).value
        assert isinstance(parsed, dict)
        assert ac in lua_src
    for wx in ("clear", "scattered", "overcast", "storm", "windy", "fog"):
        w_lua = scenario_builder._lua_weather(wx, 210)
        assert '"dir"] = 210' in w_lua
    # Default envelope weather fallback
    env = scenario_builder._lua_mission_envelope(43200, 0.0, 0.0, "", "")
    assert "Preset1" in env


def test_auto_cms_dual_fc3_non_cms_and_independent_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fl_tool = Tool("native", "fl", "bind", "Countermeasures Flares Dispense", "CMS", "")
    ch_tool = Tool("native", "ch", "bind", "Countermeasures Chaff Dispense", "CMS", "")
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (fl_tool, ch_tool))
    both_cmds = auto_cms.pick_dcs_cms_commands(tmp_path, "Su-27", "both")
    assert len(both_cmds) == 2
    # Only chaff left -> picks chaff only; only flare left -> picks flare only; none left -> empty
    assert (
        len(auto_cms.pick_dcs_cms_commands(tmp_path, "Su-27", "both", ThreatState(flare_count=0)))
        == 1
    )
    assert (
        len(auto_cms.pick_dcs_cms_commands(tmp_path, "Su-27", "both", ThreatState(chaff_count=0)))
        == 1
    )
    assert (
        auto_cms.pick_dcs_cms_commands(
            tmp_path, "Su-27", "both", ThreatState(chaff_count=0, flare_count=0)
        )
        == ()
    )
    # Single tool matching flare-only or chaff-only doesn't duplicate; missing one returns the other
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (fl_tool,))
    assert len(auto_cms.pick_dcs_cms_commands(tmp_path, "Su-27", "both")) == 1
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (ch_tool,))
    assert len(auto_cms.pick_dcs_cms_commands(tmp_path, "Su-27", "both")) == 1
    # Generic countermeasure dispense button matches flare/chaff without duplicating in 'both'
    generic = Tool("native", "gen", "bind", "Countermeasure Dispense", "CMS", "")
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (generic,))
    assert len(auto_cms.pick_dcs_cms_commands(tmp_path, "Su-27", "both")) == 1
    # Non-DCS-only enabled_sims skips DCS status check
    bms_only = ChatSettings(
        dcs_dir=str(tmp_path),
        cockpit_commands=True,
        auto_countermeasures=True,
        enabled_sims=("bms",),
    )
    assert auto_cms.AutoCmsController().step(bms_only, threading.Event(), now=10.0) is None

    # Non-CMS aircraft (P-51D) emits advisory evasion callout without false dispense/winchester.
    ctrl = auto_cms.AutoCmsController()
    settings = ChatSettings(
        dcs_dir=str(tmp_path),
        cockpit_commands=True,
        auto_countermeasures=True,
        enabled_sims=("dcs",),
    )
    stop = threading.Event()
    monkeypatch.setattr(
        auto_cms,
        "read_dcs_state",
        lambda *_a, **_k: (
            FlightContext(
                sim="dcs", aircraft="P-51D", session="s-p51", airborne=True, altitude_agl_ft=4000.0
            ),
            ThreatState(missile_launch=True, bearing_deg=60.0, chaff_count=0, flare_count=0),
        ),
    )
    monkeypatch.setattr(dcs_tools, "commands", MagicMock(side_effect=DcsctlError("no cms")))
    d_p51 = ctrl.step(settings, stop, now=10.0)
    assert d_p51 is not None
    assert d_p51.action == "none"
    assert d_p51.reason == "advisory"
    assert d_p51.bingo_alert == ""
    assert "break right" in d_p51.callout
    # Cached non-CMS lookup hit on second call
    assert ctrl._has_dcs_cms(str(tmp_path), "P-51D") is False
    # Disabled auto_dispense profile skips _has_dcs_cms cleanly
    d_prof = ctrl.step(settings, stop, now=20.0, profile=CombatBrainProfile(auto_dispense=False))
    assert d_prof is not None
    assert d_prof.action == "none"


def test_slash_random_scenario_and_cockpit_ops_random_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "Mods" / "aircraft" / "FA-18C").mkdir(parents=True)
    monkeypatch.setattr(dcs_runtime, "find_install", MagicMock(side_effect=DcsctlError("none")))
    store = ChatStore(tmp_path)
    stop = threading.Event()
    assert "Usage" in (
        slash_commands._ops_slash(store, tmp_path, "c1", "scenario", "random", stop) or ""
    )
    out_r1 = slash_commands._ops_slash(store, tmp_path, "c1", "scenario", "random fa18 42", stop)
    assert out_r1 is not None
    assert "Random scenario ready" in out_r1
    out_r2 = slash_commands._ops_slash(
        store, tmp_path, "c1", "scenario", "random fa18 carrier_approach 42", stop
    )
    assert out_r2 is not None
    assert "carrier_approach" in out_r2
    out_wx = slash_commands._ops_slash(
        store, tmp_path, "c1", "scenario", "fa18 approach dusk storm carrier", stop
    )
    assert out_wx is not None
    assert "Scenario ready" in out_wx
    # Invalid explicit scenario payload raises InvalidInputError
    with pytest.raises(InvalidInputError):
        cockpit_ops.build_scenario(tmp_path, "fa18", airfield="mars")
    # Default seed when situation='random' without explicit seed
    r_def = cockpit_ops.build_scenario(tmp_path, "fa18", situation="random")
    assert Path(r_def["path"]).exists()
    # Explicit parameters are honored even when seed=0 or situation is provided (M3)
    (tmp_path / "Mods" / "aircraft" / "F-16C").mkdir(parents=True, exist_ok=True)
    exp = cockpit_ops.build_scenario(
        tmp_path,
        "f16",
        airfield="batumi",
        start_mode="hot",
        time_of_day="night",
        weather="overcast",
        bandit_aircraft="MiG-29A",
        include_awacs=False,
        include_tanker=True,
        seed=0,
    )
    assert exp["airfield"] == "batumi"
    assert exp["start_mode"] == "hot"
    assert exp["time_of_day"] == "night"
    assert exp["weather"] == "overcast"
    assert exp["bandit_aircraft"] == "MiG-29A"
    assert exp["include_awacs"] is False
    assert exp["include_tanker"] is True
    ov = cockpit_ops.build_scenario(
        tmp_path, "fa18", situation="guns_dogfight", weather="overcast", seed=7
    )
    assert ov["situation"] == "guns_dogfight"
    assert ov["weather"] == "overcast"


def test_mission_corpus_pruner_prompts_and_flow_full_coverage() -> None:
    from dcsctl.core import mission_corpus  # noqa: PLC0415
    from dcsctl.core.scenario_builder import ScenarioSpec  # noqa: PLC0415

    # Exercise flow both kept and pruned (F-16C on carrier)
    entries = [dcsctl.mission_corpus_flow(s, "F-16C_50") for s in range(1, 80)]
    kept_entry = next(e for e in entries if e["keep"])
    assert kept_entry["keep"] is True
    pruned_entry = next(
        e for e in entries if not e["keep"] and "non_carrier_on_carrier" in str(e["reason"])
    )
    assert pruned_entry["keep"] is False
    assert pruned_entry["prompts"] == []

    # Sample across all default aircraft and situations to cover propose_corpus_candidate
    seen_sits = set()
    for seed in range(1, 400):
        spec = mission_corpus.propose_corpus_candidate(seed)
        seen_sits.add(spec.situation)
    assert len(seen_sits) == 17
    assert (
        mission_corpus.propose_corpus_candidate(1, ",").aircraft
        in mission_corpus.DEFAULT_CORPUS_AIRCRAFT
    )

    # Exercise every single pruning rule + kept tag branch in evaluate_mission_sanity
    assert (
        "unsupported_aircraft"
        in mission_corpus.evaluate_mission_sanity(ScenarioSpec(aircraft="UFO-99")).reason
    )
    assert (
        "non_carrier_on_carrier"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(aircraft="F-16C_50", situation="carrier_deck", use_carrier=True)
        ).reason
    )
    assert (
        "unarmed_in_combat"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(aircraft="TF-51D", situation="guns_dogfight")
        ).reason
    )
    assert (
        "non_bvr_in_bvr"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(aircraft="A-10A", situation="bvr_intercept")
        ).reason
    )
    assert (
        "era_mismatch"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(aircraft="P-51D", situation="guns_dogfight", bandit_aircraft="Su-27")
        ).reason
    )
    assert (
        "night_or_imc_airshow"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(aircraft="Su-27", situation="airshow", weather="fog")
        ).reason
    )
    assert (
        "warbird_night_imc"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(
                aircraft="P-51D",
                situation="land_approach",
                time_of_day="night",
                weather="storm",
            )
        ).reason
    )
    assert (
        "attack_jet_high_alt_dogfight"
        in mission_corpus.evaluate_mission_sanity(
            ScenarioSpec(
                aircraft="A-10A",
                situation="guns_dogfight",
                bandit_aircraft="MiG-29A",
                bandit_altitude_ft=25000.0,
            )
        ).reason
    )
    v_bvr = mission_corpus.evaluate_mission_sanity(
        ScenarioSpec(
            aircraft="F-16C_50",
            situation="bvr_intercept",
            weapons_mode="combat",
            bandit_aircraft="MiG-29A",
        )
    )
    assert v_bvr.keep
    assert "combat" in v_bvr.tags
    assert "clickable" in v_bvr.tags
    v_car = mission_corpus.evaluate_mission_sanity(
        ScenarioSpec(aircraft="Su-33", situation="carrier_approach", use_carrier=True)
    )
    assert v_car.keep
    assert "carrier" in v_car.tags
    assert "clickable" not in v_car.tags

    # Exercise every prompt derivation branch
    assert "take over for Jester" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-14B", situation="bvr_intercept")
    )
    assert "master arm on" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-16C_50", situation="bvr_intercept")
    )
    assert "how many missiles do I have" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-15C", situation="bvr_intercept")
    )
    assert "take over for Jester" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-14B", situation="guns_dogfight")
    )
    assert "dogfight mode" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-16C_50", situation="guns_dogfight")
    )
    assert "how many rounds do I have" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="P-51D", situation="guns_dogfight")
    )
    assert "lock him up" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="Su-27", situation="guns_dogfight")
    )
    assert "status" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="A-10A", situation="guns_dogfight")
    )
    assert "gear down" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="Su-33", situation="carrier_approach", use_carrier=True)
    )
    assert "gear down, flaps down" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="FA-18C_hornet", situation="carrier_approach", use_carrier=True)
    )
    assert "flaps down" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="FA-18C_hornet", situation="carrier_deck", use_carrier=True)
    )
    assert "turn on landing lights" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-16C_50", situation="land_approach", time_of_day="night")
    )
    assert "brakes" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-16C_50", situation="land_approach", time_of_day="noon")
    )
    assert "show me where the battery switch is" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-16C_50", situation="cold_start")
    )
    assert "turn on navigation lights" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="F-15C", situation="cold_start")
    )
    assert "brakes" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="Su-27", situation="airshow", start_mode="airborne")
    )
    assert "flaps down" in mission_corpus.build_mission_prompts(
        ScenarioSpec(aircraft="Su-27", situation="airshow", start_mode="runway")
    )

    # Verify authentic BVR combat pylons appear in compiled mission Lua
    bvr_lua = scenario_builder.build_mission_lua(
        ScenarioSpec(
            aircraft="F-16C_50",
            situation="bvr_intercept",
            start_mode="airborne",
            weapons_mode="combat",
            bandit_aircraft="MiG-29A",
        )
    )
    assert "40EF17B7-F508-45de-8566-6FFECC0C1AB8" in bvr_lua


def test_tiered_voice_probes_and_debug_delta_flow() -> None:
    from dcsctl.core import mission_corpus  # noqa: PLC0415
    from dcsctl.core.scenario_builder import ScenarioSpec  # noqa: PLC0415

    # Cover every PROBE_CATALOG branch in build_tiered_probes
    for ac, sit, mode, tod in (
        ("F-14B", "bvr_intercept", "airborne", "noon"),
        ("F-16C_50", "bvr_intercept", "airborne", "noon"),
        ("F-15C", "bvr_intercept", "airborne", "noon"),
        ("F-14B", "guns_dogfight", "airborne", "noon"),
        ("F-16C_50", "guns_dogfight", "airborne", "noon"),
        ("P-51D", "guns_dogfight", "airborne", "noon"),
        ("Su-27", "guns_dogfight", "airborne", "noon"),
        ("A-10A", "guns_dogfight", "airborne", "noon"),
        ("FA-18C_hornet", "carrier_approach", "approach", "night"),
        ("FA-18C_hornet", "carrier_deck", "cold", "noon"),
        ("F-16C_50", "land_approach", "approach", "night"),
        ("F-16C_50", "land_approach", "approach", "noon"),
        ("F-16C_50", "cold_start", "cold", "noon"),
        ("F-15C", "cold_start", "cold", "noon"),
        ("Su-27", "airshow", "airborne", "noon"),
        ("Su-27", "airshow", "runway", "noon"),
    ):
        probes = mission_corpus.build_tiered_probes(
            ScenarioSpec(aircraft=ac, situation=sit, start_mode=mode, time_of_day=tod)  # type: ignore[arg-type]
        )
        assert [p.tier for p in probes] == ["simple", "complex", "weird"]

    # Cover every delta verdict branch via lifted Slate v3 voice_debug_delta_flow
    p_sb = mission_corpus.PilotProbe(
        tier="weird",
        spoken_text="Hey Joker, pop the boards",
        expected_intent="speedbrake_extend",
    )
    ok_d = dcsctl.voice_debug_delta_flow(
        p_sb,
        "Hey Joker, pop the boards",
        "Speed Brake Switch - EXTEND sent.",
        {"request_seq": "1", "flight.mechanical.speedbrakes.value": "0.0"},
        {"request_seq": "2", "flight.mechanical.speedbrakes.value": "1.0", "last": "bind sb sent"},
    )
    assert ok_d.matched_expectation
    assert ok_d.delta_reason == "ok"
    assert "speedbrake:0.0->1.0" in ok_d.telemetry_changed

    miss_d = dcsctl.voice_debug_delta_flow(p_sb, "[BLANK_AUDIO]", "", {}, {})
    assert not miss_d.matched_expectation
    assert miss_d.delta_reason == "wake_missed"

    err_d = dcsctl.voice_debug_delta_flow(
        p_sb, "Hey Joker, pop the boards", "Unavailable: offline", {}, {}
    )
    assert not err_d.matched_expectation
    assert err_d.delta_reason.startswith("error_reply:")

    wb_d = dcsctl.voice_debug_delta_flow(
        p_sb, "Hey Joker, pop the boards", "Wheel Brake ON: sent.", {}, {}
    )
    assert not wb_d.matched_expectation
    assert wb_d.delta_reason == "airborne_wheel_brake"

    noop_d = dcsctl.voice_debug_delta_flow(
        p_sb, "Hey Joker, pop the boards", "Roger, standing by.", {}, {}
    )
    assert not noop_d.matched_expectation
    assert noop_d.delta_reason == "no_dcs_effect"

    # Sub-0.05 flap aerodynamic jitter is filtered out; garbled ASR is flagged as asr_garbled
    jitter_d = dcsctl.voice_debug_delta_flow(
        p_sb,
        "Hey Joker, pop the boy",
        "Roger.",
        {"flight.mechanical.flaps.value": "0.050"},
        {"flight.mechanical.flaps.value": "0.058"},
    )
    assert jitter_d.telemetry_changed == ()
    assert not jitter_d.matched_expectation
    assert jitter_d.delta_reason == "asr_garbled"

    # Warbird approach selects lights_on weird probe instead of non-existent speedbrake
    wb_probes = mission_corpus.build_tiered_probes(
        ScenarioSpec(aircraft="P-51D", situation="land_approach", start_mode="approach")
    )
    assert wb_probes[2].expected_intent == "lights_on"
    # Warbird approach Lua uses 85 m/s approach speed
    wb_lua = scenario_builder.build_mission_lua(
        ScenarioSpec(aircraft="P-51D", situation="land_approach", start_mode="approach")
    )
    assert '["speed"] = 85.0' in wb_lua


def test_multisim_assistant_routing_and_ops_more_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import sim_registry  # noqa: PLC0415
    from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin  # noqa: PLC0415

    sent_no: list[str] = []
    tel_path = tmp_path / "telemetry.json"
    tel_path.write_text(
        '{"aircraft": "FS-20 Vortex", "session": "no-1", "airborne": true, '
        '"paused": false, "multiplayer": false, '
        '"ias_kt": 420.0, "altitude_agl_ft": 3500.0, "flare_count": 24, "chaff_count": 12}',
        encoding="utf-8",
    )
    plug = NuclearOptionPlugin(
        telemetry_path=tel_path,
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda b: sent_no.append(b.name),
    )
    monkeypatch.setattr(
        sim_registry, "load_plugin", lambda sid: plug if sid == "nuclear_option" else None
    )
    monkeypatch.setattr(plug, "is_running", lambda: True)

    # list_active_sim_controls resolves live telemetry + ranked targeting/guns/boards controls
    found_lock = sim_registry.list_active_sim_controls(("dcs", "nuclear_option"), "lock target")
    assert found_lock is not None
    assert found_lock["sim"] == "nuclear_option"
    assert found_lock["aircraft"] == "FS-20 Vortex"
    assert found_lock["commands"][0]["label"] == "Select"
    assert "420 kt IAS" in found_lock["live_ctx"]

    found_guns = sim_registry.list_active_sim_controls(("nuclear_option",), "select guns")
    assert found_guns is not None
    assert any(c["label"] in ("Link Guns", "Next Weapon") for c in found_guns["commands"][:3])

    # execute_sim_control dispatches through plugin and validates malformed / disabled / unavailable
    cid = found_lock["commands"][0]["id"]
    out = sim_registry.execute_sim_control(cid, ("dcs", "nuclear_option"))
    assert "Select" in out
    assert sent_no == ["Select"]

    # dcs_tools.execute routes sim:* commands cleanly with semantic guard
    st = ChatSettings(cockpit_commands=True, enabled_sims=("dcs", "nuclear_option"))
    out2 = dcs_tools.execute(
        st, cid, None, "FS-20 Vortex", "no-1", threading.Event(), user_text="lock that guy"
    )
    assert "Select" in out2
    with pytest.raises(InvalidInputError, match="question_or_negated"):
        dcs_tools.execute(
            st, cid, None, "FS-20 Vortex", "no-1", threading.Event(), user_text="should I lock?"
        )

    # dcs_tools.execute with empty user_text skips semantic_guard cleanly
    out_empty = dcs_tools.execute(st, cid, None, "FS-20 Vortex", "no-1", threading.Event())
    assert "Select" in out_empty

    # H4 regression: 'drop flares' ranks Countermeasures #1 above Cancel
    found_flares = sim_registry.list_active_sim_controls(("nuclear_option",), "drop flares")
    assert found_flares is not None
    assert found_flares["commands"][0]["label"] == "Countermeasures"


def test_multisim_fail_closed_multiplayer_and_staleness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import sim_registry  # noqa: PLC0415
    from dcsctl.core.assists import ThreatState  # noqa: PLC0415
    from dcsctl.core.control_index import ControlEntry  # noqa: PLC0415
    from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin  # noqa: PLC0415

    tel_path = tmp_path / "telemetry.json"
    plug = NuclearOptionPlugin(
        telemetry_path=tel_path,
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda _b: None,
    )
    monkeypatch.setattr(
        sim_registry, "load_plugin", lambda sid: plug if sid == "nuclear_option" else None
    )
    monkeypatch.setattr(plug, "is_running", lambda: True)
    cid = "sim:nuclear_option:7"

    # Menu/2D UI (read_state is None) -> browse-only offline session & execute fails closed
    menu_found = sim_registry.list_active_sim_controls(("dcs", "nuclear_option"), "gear")
    assert menu_found is not None
    assert menu_found["session"] == "offline"
    assert "MENU/2D (Nuclear Option" in menu_found["live_ctx"]
    with pytest.raises(InvalidInputError, match="not in an active flight session"):
        sim_registry.execute_sim_control(cid, ("nuclear_option",))

    # Multiplayer telemetry is fail-closed across list, execute, and plugin
    tel_path.write_text(
        '{"aircraft": "FS-20 Vortex", "session": "no-mp", "multiplayer": true}',
        encoding="utf-8",
    )
    mp_found = sim_registry.list_active_sim_controls(("nuclear_option",), "gear")
    assert mp_found is not None
    assert mp_found["session"] == "offline"
    assert "MULTIPLAYER" in mp_found["live_ctx"]
    with pytest.raises(InvalidInputError, match="multiplayer"):
        sim_registry.execute_sim_control(cid, ("nuclear_option",))
    with pytest.raises(InvalidInputError, match="multiplayer"):
        plug.execute_control("gear")
    with pytest.raises(InvalidInputError, match="multiplayer"):
        plug.dispense_cms("flare", ThreatState(ir_threat=True))

    # Staleness, human-label destructive guard, unknown/refused conversion, and non-prefixed ID
    tel_path.write_text(
        '{"aircraft": "FS-20 Vortex", "session": "no-1", "airborne": true, '
        '"paused": false, "multiplayer": false}',
        encoding="utf-8",
    )
    assert "Gear" in plug.execute_control("nuclear_option:11")
    with pytest.raises(InvalidInputError, match="Aircraft/session changed"):
        sim_registry.execute_sim_control(cid, ("nuclear_option",), aircraft="Other", session="no-1")
    with pytest.raises(InvalidInputError, match="Repeat call required"):
        sim_registry.execute_sim_control("sim:nuclear_option:16", ("nuclear_option",))
    with pytest.raises(InvalidInputError, match="Unknown Nuclear Option"):
        sim_registry.execute_sim_control(
            "sim:nuclear_option:missing_ctrl", ("nuclear_option",), user_text="press button"
        )
    # Non-prefixed control_id gets sim:<sim_id>:<id> cleanly
    monkeypatch.setattr(
        plug,
        "list_controls",
        lambda *_a, **_k: [
            ControlEntry(
                control_id="plain_id",
                aircraft="FS-20 Vortex",
                source="rewired",
                identifier="plain_id",
                interface="keybind",
                label="Gear",
                category="Flight",
            )
        ],
    )
    plain_res = sim_registry.list_active_sim_controls(("nuclear_option",), "gear")
    assert plain_res is not None
    assert plain_res["commands"][0]["id"] == "sim:nuclear_option:plain_id"

    # Error branches for execute_sim_control & list_active_sim_controls
    with pytest.raises(InvalidInputError, match="Malformed"):
        sim_registry.execute_sim_control("bad", ("nuclear_option",))
    with pytest.raises(InvalidInputError, match="not enabled"):
        sim_registry.execute_sim_control(cid, ("dcs",))
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _sid: None)
    with pytest.raises(InvalidInputError, match="unavailable"):
        sim_registry.execute_sim_control(cid, ("nuclear_option",))
    assert sim_registry.list_active_sim_controls(("dcs", "nuclear_option"), "gear") is None


def test_multisim_eager_mode_blocks_negated_and_hallucinated_eject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import sim_registry  # noqa: PLC0415
    from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin  # noqa: PLC0415

    tel_path = tmp_path / "telemetry.json"
    tel_path.write_text(
        '{"aircraft": "FS-20 Vortex", "session": "no-1", "airborne": true, '
        '"paused": false, "multiplayer": false}',
        encoding="utf-8",
    )
    plug = NuclearOptionPlugin(
        telemetry_path=tel_path,
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda _b: None,
    )
    monkeypatch.setattr(
        sim_registry, "load_plugin", lambda sid: plug if sid == "nuclear_option" else None
    )
    with pytest.raises(InvalidInputError, match="question_or_negated"):
        sim_registry.execute_sim_control(
            "sim:nuclear_option:eject",
            ("nuclear_option",),
            user_text="don't eject",
            allow_destructive=True,
        )
    with pytest.raises(InvalidInputError, match="destructive_command_blocked"):
        sim_registry.execute_sim_control(
            "sim:nuclear_option:eject",
            ("nuclear_option",),
            user_text="turn on nav lights",
            allow_destructive=True,
        )
    with pytest.raises(InvalidInputError, match="Repeat call required"):
        sim_registry.execute_sim_control(
            "sim:nuclear_option:eject",
            ("nuclear_option",),
            user_text="eject",
            allow_destructive=False,
        )
    assert "Eject" in sim_registry.execute_sim_control(
        "sim:nuclear_option:eject",
        ("nuclear_option",),
        user_text="eject, eject, eject",
        allow_destructive=False,
    )
    with pytest.raises(InvalidInputError, match="Repeat call required"):
        sim_registry.execute_sim_control(
            "sim:nuclear_option:fire",
            ("nuclear_option",),
            user_text="fox 2",
            allow_destructive=False,
        )
    assert "Fire" in sim_registry.execute_sim_control(
        "sim:nuclear_option:fire",
        ("nuclear_option",),
        user_text="fox 2, fox 2",
        allow_destructive=False,
    )
    assert "Eject" in sim_registry.execute_sim_control(
        "sim:nuclear_option:eject",
        ("nuclear_option",),
        user_text="eject",
        allow_destructive=True,
    )


def test_step_tool_multisim_search_fallback_and_ops_more_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import sim_assistant, sim_registry  # noqa: PLC0415
    from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin  # noqa: PLC0415

    tel_path = tmp_path / "telemetry.json"
    tel_path.write_text(
        '{"aircraft": "FS-20 Vortex", "session": "no-1", "paused": false, "multiplayer": false}',
        encoding="utf-8",
    )
    plug = NuclearOptionPlugin(
        telemetry_path=tel_path,
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda _b: None,
    )
    monkeypatch.setattr(
        sim_registry, "load_plugin", lambda sid: plug if sid == "nuclear_option" else None
    )
    monkeypatch.setattr(plug, "is_running", lambda: True)

    store = ChatStore(tmp_path)
    store.save_settings(
        store.settings().model_copy(
            update={"dcs_dir": "", "cockpit_commands": True, "enabled_sims": ("nuclear_option",)}
        )
    )
    sys_ej, _ = sim_assistant._request_context(store.settings(), "eject now", {})
    assert "[BLOCKED] Eject:" in sys_ej
    assert "Live aircraft: FS-20 Vortex [nuclear_option] (session no-1)." in sys_ej
    from dcsctl.core.routing_gate import extract_route_signals  # noqa: PLC0415

    sys_empty, _ = sim_assistant._request_context(store.settings(), "zzzzzz_no_match", {})
    sig_empty = extract_route_signals(sys_empty)
    assert sig_empty.is_dcs is False
    assert sig_empty.supports_power is False

    dcs_and_no = store.settings().model_copy(update={"enabled_sims": ("dcs", "nuclear_option")})
    disc: dict[str, tuple[str, str, str, str]] = {}
    search_item = {"function": {"name": "search_commands", "arguments": '{"query": "lock"}'}}
    monkeypatch.setattr(
        sim_assistant, "call", lambda *_a: (_ for _ in ()).throw(InvalidInputError("offline"))
    )
    done_s, _, res_s = sim_assistant._step_tool(
        store, dcs_and_no, search_item, "k", False, disc, threading.Event()
    )
    assert done_s is None
    assert res_s["sim"] == "nuclear_option"
    assert disc

    monkeypatch.setattr(sim_assistant, "call", lambda *_a: {"session": "offline", "commands": []})
    done_o, _, res_o = sim_assistant._step_tool(
        store, dcs_and_no, search_item, "k", False, {}, threading.Event()
    )
    assert done_o is None
    assert res_o["sim"] == "nuclear_option"

    monkeypatch.setattr(sim_registry, "load_plugin", lambda _sid: None)
    monkeypatch.setattr(
        sim_assistant, "call", lambda *_a: (_ for _ in ()).throw(InvalidInputError("dcs down"))
    )
    _, _, err_res = sim_assistant._step_tool(
        store, dcs_and_no, search_item, "k", False, {}, threading.Event()
    )
    assert "dcs down" in err_res["unavailable"]

    done, payload = sim_assistant._ops_tool(
        store,
        store.settings(),
        "set_auto_cms",
        {"enabled": True, "more_steps": True},
        threading.Event(),
    )
    assert done is None
    assert payload == {"executed": "Auto countermeasures enabled."}


def test_debug_delta_edge_branches_and_scenario_overflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.core import mission_corpus  # noqa: PLC0415

    p_brk = mission_corpus.PilotProbe(
        tier="weird", spoken_text="Hey Joker, pop the boards", expected_intent="speedbrake_extend"
    )
    # Non-float mechanical value falls back to moved=True
    d_str = mission_corpus.evaluate_debug_delta(
        p_brk,
        "Hey Joker, pop the boards",
        "pop the boards",
        "Airbrake On: sent",
        {"flight.mechanical.gear.value": "up", "request_seq": "2"},
        {"flight.mechanical.gear.value": "down", "request_seq": "3"},
    )
    assert d_str.matched_expectation
    assert "gear:up->down" in d_str.telemetry_changed

    # Cockpit exit (request_seq dropping to 0) is caught as left_cockpit
    d_exit = mission_corpus.evaluate_debug_delta(
        p_brk,
        "Hey Joker, pop the boards",
        "pop the boards",
        "Enter the cockpit first.",
        {"request_seq": "4"},
        {"request_seq": "0"},
    )
    assert not d_exit.matched_expectation
    assert d_exit.delta_reason == "left_cockpit"

    # Airbrake Off on speedbrake_extend is caught as wrong_speedbrake_direction
    d_dir = mission_corpus.evaluate_debug_delta(
        p_brk,
        "Hey Joker, pop the boards",
        "pop the boards",
        "Airbrake Off: sent.",
        {"request_seq": "2"},
        {"request_seq": "3"},
    )
    assert not d_dir.matched_expectation
    assert d_dir.delta_reason == "wrong_speedbrake_direction"

    # write_scenario_miz raises cleanly when all 999 auto-numbered filenames exist
    monkeypatch.setattr(Path, "exists", lambda _self: True)
    with pytest.raises(InvalidInputError, match="Too many matching scenario files"):
        scenario_builder.write_scenario_miz(
            scenario_builder.ScenarioSpec(aircraft="F-16C_50"), tmp_path
        )


def test_submodule_flows_and_shared_sim_helpers(tmp_path: Path) -> None:
    from dcsctl.adapters import launcher  # noqa: PLC0415
    from dcsctl.core.semantic_guard import answer_grounding_flow  # noqa: PLC0415
    from dcsctl.sims import guard_singleplayer_unpaused, strip_sim_prefix  # noqa: PLC0415

    assert answer_grounding_flow("Lower gear", "Wilco.", True, False) != ""
    assert answer_grounding_flow("How much fuel?", "4000 lbs.", False, False) != ""
    assert answer_grounding_flow("Lower gear", "Gear Down sent.", True, True) == ""

    spec = dcs_tools.random_scenario_flow("f16", 7, "guns_dogfight")
    assert spec.aircraft == "F-16C_50"
    assert spec.situation == "guns_dogfight"

    res = launcher.preflight_report_flow(
        tmp_path / "home",
        tmp_path / "dcs",
        ChatSettings(),
        False,
        True,
    )
    assert res.checks
    assert res.report

    with pytest.raises(InvalidInputError, match="unavailable"):
        guard_singleplayer_unpaused(None, "Demo")
    assert strip_sim_prefix("bms:SimGear", "bms") == "SimGear"
    assert strip_sim_prefix("SimGear", "bms") == "SimGear"

    # Unarmed TF-51D excludes guns_dogfight; non-BVR rejects explicit BVR.
    from dcsctl.core.mission_corpus import (  # noqa: PLC0415
        build_coverage_grid,
        evaluate_mission_sanity,
    )
    from dcsctl.core.scenario_builder import generate_random_situation  # noqa: PLC0415

    for s in range(1, 20):
        assert generate_random_situation("TF-51D", s, "any").situation != "guns_dogfight"
    with pytest.raises(InvalidInputError, match="not BVR-capable"):
        generate_random_situation("A-10A", 1, "bvr_intercept")
    with pytest.raises(InvalidInputError, match="unarmed"):
        generate_random_situation("TF-51D", 1, "guns_dogfight")
    # Every applicable DCS cell in the 300-cell coverage grid passes mission sanity.
    for cell in build_coverage_grid():
        if cell.sim == "dcs" and cell.applicable:
            spec = generate_random_situation(cell.aircraft, 7, cell.situation)
            verdict = evaluate_mission_sanity(spec)
            assert verdict.keep, f"{cell.cell_id} failed sanity: {verdict.reason}"

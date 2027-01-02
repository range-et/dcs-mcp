# SPDX-License-Identifier: GPL-3.0-or-later
"""Segregated DCS micro-mission corpus generator, holistic pruner, and live voice/hot-load runner.

Folder hygiene:
  All generated .miz files live strictly under ``%LOCALAPPDATA%\\dcsctl\\mission_corpus``
  (or an explicit ``--corpus-dir`` outside ``Saved Games\\DCS\\Missions``) so they NEVER
  mingle with user-created missions.

Subcommands:
  generate  Sample unconstrained micro-missions, prune unrealistic/nonsensical ones
            (e.g., F-16C on a carrier, unarmed TF-51D in combat, warbird in BVR),
            and materialize ``--target-kept`` validated .miz files under ``kept/<category>/``.
  play      Play kept micro-missions live in real DCS World using fast in-process
            ``a_load_mission`` hot-swapping (with graceful DCS restart fallback).
            In ``--voice`` mode (default), synthesizes tiered human pilot commands
            (simple / complex / weird) through Kokoro-82M TTS -> 16 kHz PCM ->
            Faster-Whisper STT -> Joker wake flow -> OpenRouter LLM -> live DCS cockpit,
            recording exact expectation-vs-execution DebugDelta diffs per turn.
  prune     Permanently prune a mission ID found unplayable/stupid in DCS runtime.
  report    Summarize corpus hygiene, prune breakdown, live pass rates, and debug deltas.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dcsctl
from dcsctl.adapters import (  # noqa: TID251
    chat_backend,
    credentials,
    dcs_paths,
    dcs_runtime,
    dcs_tools,
    launcher,
    mission_tools,
    sim_registry,
    tts,
    voice,
)
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.assists import auto_cms
from dcsctl.core import lua_data, mission_corpus, scenario_builder
from dcsctl.core.voice import SAMPLE_RATE_HZ

_PILOT_VOICES: tuple[str, ...] = ("af_heart", "af_bella", "af_nova", "af_sky")


class _VoiceLoopback:
    """Cached Kokoro-82M TTS -> 16 kHz PCM16 -> Faster-Whisper STT voice harness."""

    def __init__(self, stt_model: str = "base.en") -> None:
        import kokoro_onnx  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415

        model_dir = tts.default_kokoro_dir()
        model_path = model_dir / "kokoro-v1.0.int8.onnx"
        voices_path = model_dir / "voices-v1.0.bin"
        if not (model_path.is_file() and voices_path.is_file()):
            raise SystemExit(f"Kokoro voice assets missing in {model_dir}")
        self._np = np
        self._kokoro = kokoro_onnx.Kokoro(str(model_path), str(voices_path))
        self._stt = voice.FasterWhisperTranscriber()
        self._stt_model: Any = stt_model

    def speak_and_hear(self, phrase: str, speaker: str = "af_heart") -> str:
        np = self._np
        samples, sr = self._kokoro.create(phrase, voice=speaker, speed=1.02, lang="en-us")
        arr = np.asarray(samples, dtype=np.float32)
        target_len = max(1, round(len(arr) * SAMPLE_RATE_HZ / float(sr)))
        x_old = np.linspace(0.0, 1.0, num=len(arr), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
        resampled = np.interp(x_new, x_old, arr)
        pcm16 = (np.clip(resampled, -1.0, 1.0) * 32767.0).astype("<i2")
        pad = np.zeros(int(SAMPLE_RATE_HZ * 0.25), dtype="<i2")
        audio = np.concatenate([pad, pcm16, pad]).tobytes()
        return self._stt.transcribe(audio, self._stt_model)


def _default_corpus_dir() -> Path:
    return dcs_paths.local_data_dir("mission_corpus")


def _assert_hygienic_dir(corpus_dir: Path, dcs_profile: Path | None = None) -> None:
    resolved = corpus_dir.resolve()
    parts_low = [p.casefold() for p in resolved.parts]
    if "saved games" in parts_low and "missions" in parts_low:
        raise SystemExit(
            f"Refusing automated mission corpus inside Saved Games\\...\\Missions: {resolved}"
        )
    if dcs_profile is not None:
        missions_dir = (dcs_profile / "Missions").resolve()
        if resolved.is_relative_to(missions_dir):
            raise SystemExit(
                f"Refusing automated mission corpus inside DCS profile Missions dir: {resolved}"
            )


def _load_key() -> str:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return env_key or credentials.load(default_home("prod"))


def _any_other_sim_running() -> list[str]:
    names: list[str] = []
    for sid in ("nuclear_option", "bms"):
        plug = sim_registry.load_plugin(sid)
        if plug is not None and plug.is_running():
            names.append(sid)
    return names


def _manifest_path(corpus_dir: Path) -> Path:
    return corpus_dir / "manifest.json"


def _load_manifest(corpus_dir: Path) -> dict[str, Any]:
    mp = _manifest_path(corpus_dir)
    if mp.is_file():
        return json.loads(mp.read_text(encoding="utf-8"))
    return {
        "version": 1,
        "created_utc": datetime.now(UTC).isoformat(),
        "next_seed": 1,
        "kept": [],
        "pruned_count": 0,
        "pruned_reasons": {},
    }


def _save_manifest(corpus_dir: Path, manifest: dict[str, Any]) -> None:
    corpus_dir.mkdir(parents=True, exist_ok=True)
    tmp = corpus_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    tmp.replace(_manifest_path(corpus_dir))


def _installed_aircraft(dcs_profile: Path) -> frozenset[str]:
    from dcsctl.adapters import cockpit_ops  # noqa: PLC0415, TID251

    return cockpit_ops._installed_aircraft(dcs_profile) or frozenset()


def cmd_generate(args: argparse.Namespace) -> int:  # noqa: PLR0915
    corpus_dir: Path = args.corpus_dir
    dcs_profile = Path(args.profile_dcs)
    _assert_hygienic_dir(corpus_dir, dcs_profile)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest(corpus_dir)
    kept_list: list[dict[str, Any]] = list(manifest.get("kept", []))
    existing_seeds = {int(item["seed"]) for item in kept_list}
    pruned_reasons: Counter[str] = Counter(manifest.get("pruned_reasons", {}))
    pruned_count = int(manifest.get("pruned_count", 0))
    seed = int(args.seed_start if args.seed_start is not None else manifest.get("next_seed", 1))

    installed = _installed_aircraft(dcs_profile)
    if args.aircraft:
        pool = tuple(a.strip() for a in args.aircraft.split(",") if a.strip())
    elif installed:
        pool = tuple(sorted(installed & scenario_builder.SUPPORTED))
    else:
        pool = mission_corpus.DEFAULT_CORPUS_AIRCRAFT
    aircraft_csv = ",".join(pool)
    target_total = args.target_kept if not args.append else len(kept_list) + args.append
    per_sit = int(getattr(args, "per_situation", 0) or 0)
    sit_counts: Counter[str] = Counter(str(item["category"]) for item in kept_list)
    all_sits = set(scenario_builder.ALL_SITUATIONS)

    pruned_log = corpus_dir / "pruned.jsonl"
    new_kept = 0
    new_pruned = 0

    max_attempts = max(4000, max(target_total, per_sit * len(all_sits)) * 30)
    attempts = 0
    with pruned_log.open("a", encoding="utf-8") as pf:
        while (
            len(kept_list) < target_total
            or (per_sit > 0 and any(sit_counts[s] < per_sit for s in all_sits))
        ) and attempts < max_attempts:
            attempts += 1
            if seed in existing_seeds:
                seed += 1
                continue
            entry = dcsctl.mission_corpus_flow(seed, aircraft_csv)
            spec = mission_corpus.propose_corpus_candidate(seed, aircraft_csv)
            if not entry["keep"]:
                reason_key = str(entry["reason"]).split(":", 1)[0].strip()
                pruned_reasons[reason_key] += 1
                pruned_count += 1
                new_pruned += 1
                pf.write(json.dumps(entry) + "\n")
                seed += 1
                continue

            cat = str(entry["category"])
            if per_sit > 0 and len(kept_list) >= target_total and sit_counts[cat] >= per_sit:
                seed += 1
                continue
            cat_dir = corpus_dir / "kept" / cat
            cat_dir.mkdir(parents=True, exist_ok=True)
            stem = f"m{seed:04d}_{spec.aircraft}_{cat}_{spec.time_of_day}_{spec.weather}"
            miz_path = scenario_builder.write_scenario_miz(
                spec,
                cat_dir,
                filename=f"{stem}.miz",
                overwrite=True,
                installed_aircraft=installed or None,
            )
            with zipfile.ZipFile(miz_path) as zf:
                lua_src = zf.read("mission").decode("utf-8")
            parsed = lua_data.parse(lua_src.replace("mission =", "return", 1)).value
            if not isinstance(parsed, dict):
                raise RuntimeError(f"Generated invalid mission Lua for seed {seed}")

            meta = {
                **entry,
                "id": stem,
                "miz": str(miz_path),
                "spec": spec.model_dump(),
                "live_status": "unrun",
                "live_runs": 0,
            }
            (cat_dir / f"{stem}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            kept_list.append(meta)
            sit_counts[cat] += 1
            existing_seeds.add(seed)
            new_kept += 1
            seed += 1

    manifest["next_seed"] = seed
    manifest["updated_utc"] = datetime.now(UTC).isoformat()
    manifest["kept"] = kept_list
    manifest["pruned_count"] = pruned_count
    manifest["pruned_reasons"] = dict(sorted(pruned_reasons.items()))
    _save_manifest(corpus_dir, manifest)

    cats = Counter(item["category"] for item in kept_list)
    aircraft_counts = Counter(item["aircraft"] for item in kept_list)
    print(
        json.dumps(
            {
                "corpus_dir": str(corpus_dir),
                "new_kept": new_kept,
                "new_pruned": new_pruned,
                "total_kept": len(kept_list),
                "total_pruned": pruned_count,
                "categories": dict(sorted(cats.items())),
                "aircraft_variety": len(aircraft_counts),
                "pruned_reasons": dict(sorted(pruned_reasons.items())),
            },
            indent=2,
        )
    )
    return 0


def _run_one_loaded_mission(  # noqa: PLR0912, PLR0913, PLR0915
    dcs_profile: Path,
    store: ChatStore,
    stop: threading.Event,
    key: str,
    item: dict[str, Any],
    *,
    pause_fn: Any,
    model: str,
    voice_loop: _VoiceLoopback | None,
) -> dict[str, Any]:
    t_mission = time.monotonic()
    spec = scenario_builder.ScenarioSpec.model_validate(item["spec"])
    expected_ac = spec.aircraft
    res: dict[str, Any] = {
        "id": item["id"],
        "seed": item["seed"],
        "aircraft": expected_ac,
        "category": item["category"],
        "weather": item["weather"],
        "time_of_day": item["time_of_day"],
        "voice_mode": voice_loop is not None,
        "utc": datetime.now(UTC).isoformat(),
        "ok": False,
        "issues": [],
    }
    try:
        pause_fn(False)
        time.sleep(2.5)
        status = dcs_runtime.bridge_status(dcs_profile)
        live_ac = status.get("aircraft", "")
        res["live_aircraft"] = live_ac
        res["session"] = status.get("session", "")
        res["telemetry"] = {
            "ias_mps": status.get("flight.ias_mps"),
            "agl_m": status.get("flight.altitude_agl_m"),
            "gear": status.get("flight.mechanical.gear.value"),
            "flaps": status.get("flight.mechanical.flaps.value"),
            "speedbrake": status.get("flight.mechanical.speedbrakes.value"),
            "missiles": status.get("flight.payload.missiles"),
            "gun_rounds": status.get("flight.payload.gun_rounds"),
            "chaff": status.get("flight.snares.chaff"),
            "flare": status.get("flight.snares.flare"),
        }
        if live_ac != expected_ac:
            res["issues"].append(f"aircraft_mismatch:expected={expected_ac},got={live_ac}")

        flow_ctx = dcsctl.dcs_flight_context_flow(status, "")
        sim_threat = {
            **status,
            "flight.threat.missile_launch": "true",
            "flight.threat.bearing_deg": "60",
        }
        cb_dec = dcsctl.dcs_combat_brain_flow(sim_threat, 0.0, 10.0, True)
        ev_txt = dcsctl.evasion_callout_flow(sim_threat)
        res["flow_context"] = flow_ctx
        res["flow_evasion"] = ev_txt
        res["flow_cb_action"] = cb_dec.action
        if not flow_ctx:
            res["issues"].append("empty_flight_context")
        if not ev_txt:
            res["issues"].append("empty_evasion_callout")

        cmds = dcs_tools.commands(dcs_profile, live_ac or expected_ac)
        res["command_count"] = len(cmds)
        if not cmds:
            res["issues"].append("zero_commands_in_catalogue")

        cms_cmds = auto_cms.pick_dcs_cms_commands(dcs_profile, live_ac or expected_ac, "both")
        res["cms_command_count"] = len(cms_cmds)
        if spec.weapons_mode in (
            "combat",
            "wvr_missile",
        ) and expected_ac in scenario_builder.PYLON_LOADOUTS.get(spec.weapons_mode, {}):
            msls = int(float(status.get("flight.payload.missiles") or "0"))
            if msls <= 0:
                res["issues"].append(f"{spec.weapons_mode}_zero_missiles_loaded:{expected_ac}")

        probes = mission_corpus.build_tiered_probes(spec)
        speaker = _PILOT_VOICES[(spec.seed or 0) % len(_PILOT_VOICES)]
        chat_id = store.new_chat(f"Corpus {item['id']}")
        deltas: list[dict[str, Any]] = []
        try:
            for probe in probes:
                t0 = time.monotonic()
                before_st = dcs_runtime.bridge_status(dcs_profile)
                if voice_loop is not None:
                    pause_fn(True)
                    try:
                        raw_transcript = voice_loop.speak_and_hear(
                            probe.spoken_text, speaker=speaker
                        )
                    finally:
                        pause_fn(False)
                else:
                    raw_transcript = probe.spoken_text
                wake_cmd = dcsctl.wake_command_flow(raw_transcript)
                if wake_cmd:
                    reply = chat_backend.respond(store, chat_id, wake_cmd, stop, key)
                    time.sleep(0.6)
                else:
                    reply = ""
                after_st = dcs_runtime.bridge_status(dcs_profile)
                delta = dcsctl.voice_debug_delta_flow(
                    probe, raw_transcript, reply, before_st, after_st
                )
                dt = round(time.monotonic() - t0, 2)
                row = {**delta.model_dump(), "speaker": speaker, "seconds": dt}
                deltas.append(row)
                if not delta.matched_expectation:
                    res["issues"].append(
                        f"{probe.tier}[{probe.expected_intent}]:{delta.delta_reason}"
                    )
                chg = ",".join(delta.telemetry_changed) or "none"
                print(
                    f"  [{probe.tier:7s}|{probe.expected_intent:18s} {dt:4.1f}s] "
                    f"SAY:{probe.spoken_text!r} -> STT:{raw_transcript!r} -> "
                    f"JOKER:{reply[:75]!r} | DELTA:{delta.delta_reason} ({chg})",
                    flush=True,
                )
        finally:
            store.delete(chat_id)
        res["deltas"] = deltas
        res["model"] = model
        res["duration_s"] = round(time.monotonic() - t_mission, 2)
        res["ok"] = len(res["issues"]) == 0
    except Exception as exc:
        res["issues"].append(f"exception:{type(exc).__name__}:{exc}")
        res["duration_s"] = round(time.monotonic() - t_mission, 2)
    return res


def cmd_play(args: argparse.Namespace) -> int:  # noqa: PLR0912, PLR0915
    corpus_dir: Path = args.corpus_dir
    dcs_profile = Path(args.profile_dcs)
    _assert_hygienic_dir(corpus_dir, dcs_profile)
    manifest = _load_manifest(corpus_dir)
    kept_list: list[dict[str, Any]] = list(manifest.get("kept", []))
    if not kept_list:
        raise SystemExit("No kept missions in corpus. Run `generate` first.")

    other_sims = _any_other_sim_running()
    if other_sims:
        raise SystemExit(f"Refusing to run DCS corpus while other sims are running: {other_sims}")
    if dcs_runtime.running_dcs():
        raise SystemExit("DCS is already running; close DCS before starting corpus batch.")

    for kind in ("bridge", "chat"):
        if launcher.hook_state(dcs_profile, kind) != "current":
            raise SystemExit(
                f"DCS hook {kind!r} is not current. Run `uv run dcsctl bridge install`."
            )

    key = _load_key()
    auth = launcher.probe_openrouter_key(key)
    if auth.status != "ok":
        raise SystemExit(f"OpenRouter auth probe failed: {auth.detail}")

    voice_loop = _VoiceLoopback(args.stt_model) if args.voice else None

    cats_filter = (
        {c.strip() for c in args.categories.split(",") if c.strip()} if args.categories else None
    )
    ac_filter = (
        {a.strip() for a in args.aircraft.split(",") if a.strip()} if args.aircraft else None
    )

    selected: list[dict[str, Any]] = []
    for item in kept_list:
        if item.get("live_status") == "runtime_pruned":
            continue
        if args.only_unrun and item.get("live_status", "unrun") != "unrun":
            continue
        if args.only_failed and item.get("live_status") != "fail":
            continue
        if cats_filter and item["category"] not in cats_filter:
            continue
        if ac_filter and item["aircraft"] not in ac_filter:
            continue
        selected.append(item)

    per_cat = int(getattr(args, "per_category", 0) or 0)
    if per_cat > 0:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for item in selected:
            buckets.setdefault(str(item["category"]), []).append(item)
        balanced: list[dict[str, Any]] = []
        for cat_name in sorted(buckets):
            balanced.extend(buckets[cat_name][:per_cat])
        selected = balanced

    batch = selected[args.offset : args.offset + args.batch_size]
    if not batch:
        print("No matching missions to run in this batch.")
        return 0

    store = ChatStore(default_home("dev"))
    prev_settings = store.settings()
    stop = threading.Event()
    missions = mission_tools.MissionTools(store, stop)
    runs_log = corpus_dir / "runs.jsonl"
    stage_dir = dcs_profile / "dcsctl" / "stage"

    results: list[dict[str, Any]] = []
    dcs_open = False
    loaded_in_session = 0

    def _close_dcs(*, force: bool = False) -> None:
        nonlocal dcs_open, loaded_in_session
        if dcs_open or force:
            try:
                missions.close()
            except Exception as exc:
                print(f"[warn] missions.close(): {exc}", flush=True)
            deadline = time.monotonic() + 45.0
            while time.monotonic() < deadline and dcs_runtime.running_dcs():
                time.sleep(1.0)
            dcs_open = False
            loaded_in_session = 0
            time.sleep(2.0)

    try:
        for ch in store.chats():
            if str(ch.get("title", "")).startswith("Corpus "):
                store.delete(str(ch["id"]))
        store.save_settings(
            prev_settings.model_copy(
                update={
                    "dcs_dir": str(dcs_profile),
                    "cockpit_commands": True,
                    "auto_countermeasures": True,
                    "cloud_model": args.model,
                    "local_interpreter": "none",
                    "voice_tts_enabled": False,
                }
            )
        )
        for idx, item in enumerate(batch, start=1):
            miz_path = Path(item["miz"])
            print(
                f"\n=== [{idx}/{len(batch)}] {item['id']} ({item['aircraft']} | "
                f"{item['category']} | {item['time_of_day']} {item['weather']}) ===",
                flush=True,
            )
            if dcs_open and loaded_in_session >= args.recycle_every:
                print(f"[recycle] Recycling DCS after {loaded_in_session} missions...", flush=True)
                _close_dcs()

            loaded_ok = False
            load_err = ""
            if dcs_open and args.hot_load:
                try:
                    t_load = time.monotonic()
                    slot = f"slot_{idx % 2}"
                    dcs_runtime.stage_and_load_mission(
                        dcs_profile, miz_path, stage_name=slot, timeout=args.load_timeout
                    )
                    print(
                        f"  [hot-load:{slot}] loaded in {time.monotonic() - t_load:.1f}s",
                        flush=True,
                    )
                    loaded_ok = True
                    loaded_in_session += 1
                except Exception as exc:
                    load_err = f"hot_load_fallback:{exc}"
                    print(f"  [hot-load failed: {exc}] Restarting DCS cleanly...", flush=True)
                    _close_dcs()

            if not loaded_ok:
                cold_timer = threading.Timer(115.0, stop.set)
                cold_timer.start()
                try:
                    t_load = time.monotonic()
                    missions.start(str(miz_path))
                    print(
                        f"  [cold-start] DCS loaded in {time.monotonic() - t_load:.1f}s",
                        flush=True,
                    )
                    dcs_open = True
                    loaded_ok = True
                    loaded_in_session = 1
                except Exception as exc:
                    load_err = f"cold_start_failed:{exc}"
                    print(f"  [cold-start failed: {exc}]", flush=True)
                    _close_dcs(force=True)
                finally:
                    cold_timer.cancel()
                    stop.clear()

            if loaded_ok:
                res = _run_one_loaded_mission(
                    dcs_profile,
                    store,
                    stop,
                    key,
                    item,
                    pause_fn=missions.pause,
                    model=args.model,
                    voice_loop=voice_loop,
                )
                if load_err:
                    res["load_note"] = load_err
            else:
                res = {
                    "id": item["id"],
                    "seed": item["seed"],
                    "aircraft": item["aircraft"],
                    "category": item["category"],
                    "utc": datetime.now(UTC).isoformat(),
                    "ok": False,
                    "issues": [load_err or "load_failed"],
                }

            results.append(res)
            with runs_log.open("a", encoding="utf-8") as rf:
                rf.write(json.dumps(res) + "\n")

            item["live_status"] = "pass" if res["ok"] else "fail"
            item["live_runs"] = int(item.get("live_runs", 0)) + 1
            item["last_run_utc"] = res["utc"]
            item["last_issues"] = res["issues"]
            _save_manifest(corpus_dir, manifest)

            if not args.hot_load:
                _close_dcs()
    finally:
        try:
            _close_dcs()
        finally:
            store.save_settings(prev_settings)
            for slot in ("active", "slot_0", "slot_1"):
                (stage_dir / f"{slot}.miz").unlink(missing_ok=True)

    passed = sum(1 for r in results if r["ok"])
    issue_counts: Counter[str] = Counter()
    tier_pass: Counter[str] = Counter()
    tier_total: Counter[str] = Counter()
    for r in results:
        for iss in r.get("issues", []):
            issue_counts[iss] += 1
        for d in r.get("deltas", []):
            t = str(d.get("tier", ""))
            tier_total[t] += 1
            if d.get("matched_expectation"):
                tier_pass[t] += 1
    print("\n=== BATCH SUMMARY ===")
    print(
        json.dumps(
            {
                "batch_run": len(results),
                "passed": passed,
                "failed": len(results) - passed,
                "tier_pass": {t: f"{tier_pass[t]}/{tier_total[t]}" for t in sorted(tier_total)},
                "top_issues": issue_counts.most_common(25),
            },
            indent=2,
        )
    )
    return 0 if passed == len(results) else 1


def cmd_prune(args: argparse.Namespace) -> int:
    corpus_dir: Path = args.corpus_dir
    _assert_hygienic_dir(corpus_dir, Path(args.profile_dcs))
    manifest = _load_manifest(corpus_dir)
    kept: list[dict[str, Any]] = list(manifest.get("kept", []))
    pruned_reasons: Counter[str] = Counter(manifest.get("pruned_reasons", {}))
    removed = 0
    remaining: list[dict[str, Any]] = []
    with (corpus_dir / "pruned.jsonl").open("a", encoding="utf-8") as pf:
        corpus_resolved = corpus_dir.resolve()
        for item in kept:
            if item["id"] == args.mission_id:
                miz_path = Path(item["miz"]).resolve()
                if not miz_path.is_relative_to(corpus_resolved):
                    raise SystemExit(
                        f"Refusing to delete manifest path outside corpus_dir: {miz_path}"
                    )
                miz_path.unlink(missing_ok=True)
                miz_path.with_suffix(".json").unlink(missing_ok=True)
                pf.write(
                    json.dumps(
                        {
                            **item,
                            "keep": False,
                            "category": "pruned",
                            "reason": f"runtime_pruned: {args.reason}",
                        }
                    )
                    + "\n"
                )
                pruned_reasons["runtime_pruned"] += 1
                removed += 1
            else:
                remaining.append(item)
    manifest["kept"] = remaining
    manifest["pruned_count"] = int(manifest.get("pruned_count", 0)) + removed
    manifest["pruned_reasons"] = dict(sorted(pruned_reasons.items()))
    _save_manifest(corpus_dir, manifest)
    print(json.dumps({"pruned": removed, "mission_id": args.mission_id, "reason": args.reason}))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    corpus_dir: Path = args.corpus_dir
    _assert_hygienic_dir(corpus_dir, Path(args.profile_dcs))
    manifest = _load_manifest(corpus_dir)
    kept = manifest.get("kept", [])
    by_status = Counter(item.get("live_status", "unrun") for item in kept)
    by_cat = Counter(item["category"] for item in kept)
    by_ac = Counter(item["aircraft"] for item in kept)
    issue_counts: Counter[str] = Counter()
    for item in kept:
        if item.get("live_status") == "fail":
            for iss in item.get("last_issues", []):
                issue_counts[iss] += 1
    print(
        json.dumps(
            {
                "corpus_dir": str(corpus_dir),
                "total_kept": len(kept),
                "total_pruned": manifest.get("pruned_count", 0),
                "pruned_reasons": manifest.get("pruned_reasons", {}),
                "live_status": dict(sorted(by_status.items())),
                "categories": dict(sorted(by_cat.items())),
                "aircraft_count": len(by_ac),
                "coverage_grid": dcsctl.grid_matrix_flow(),
                "top_live_issues": issue_counts.most_common(25),
            },
            indent=2,
        )
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-dir", type=Path, default=_default_corpus_dir())
    parser.add_argument("--profile-dcs", default=str(Path.home() / "Saved Games" / "DCS"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--target-kept", type=int, default=100)
    p_gen.add_argument("--per-situation", type=int, default=0)
    p_gen.add_argument("--append", type=int, default=0)
    p_gen.add_argument("--seed-start", type=int, default=None)
    p_gen.add_argument("--aircraft", default="")

    p_play = sub.add_parser("play")
    p_play.add_argument("--batch-size", type=int, default=20)
    p_play.add_argument("--per-category", type=int, default=0)
    p_play.add_argument("--offset", type=int, default=0)
    p_play.add_argument("--recycle-every", type=int, default=20)
    p_play.add_argument("--load-timeout", type=float, default=45.0)
    p_play.add_argument("--model", default="openai/gpt-4.1-mini")
    p_play.add_argument("--stt-model", default="base.en")
    p_play.add_argument("--categories", default="")
    p_play.add_argument("--aircraft", default="")
    p_play.add_argument("--only-unrun", action="store_true")
    p_play.add_argument("--only-failed", action="store_true")
    p_play.add_argument("--voice", dest="voice", action="store_true", default=True)
    p_play.add_argument("--no-voice", dest="voice", action="store_false")
    p_play.add_argument("--hot-load", dest="hot_load", action="store_true", default=True)
    p_play.add_argument("--no-hot-load", dest="hot_load", action="store_false")

    p_prune = sub.add_parser("prune")
    p_prune.add_argument("mission_id")
    p_prune.add_argument("--reason", required=True)

    sub.add_parser("report")

    args = parser.parse_args()
    if args.cmd == "generate":
        return cmd_generate(args)
    if args.cmd == "play":
        return cmd_play(args)
    if args.cmd == "prune":
        return cmd_prune(args)
    return cmd_report(args)


if __name__ == "__main__":
    sys.exit(main())

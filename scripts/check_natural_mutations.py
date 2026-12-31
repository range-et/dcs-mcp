# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused guard mutations in temporary source copies, never the working application.

Run with the development environment's Python. Requires pytest and the test dependencies.
This is a bounded, named regression campaign, not an exhaustive mutation score.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess  # noqa: TID251 - isolated test subprocesses, never simulator commands
import sys
import tempfile
from pathlib import Path

SIM_ASSISTANT = "src/dcsctl/adapters/sim_assistant.py"
SEMANTIC_GUARD = "src/dcsctl/core/semantic_guard.py"
SIM_REGISTRY = "src/dcsctl/adapters/sim_registry.py"
DCS_TOOLS = "src/dcsctl/adapters/dcs_tools.py"
NUCLEAR_OPTION = "src/dcsctl/sims/nuclear_option.py"
TRACE_RECORD = "src/dcsctl/core/trace_record.py"
VERSION_CHECK_CORE = "src/dcsctl/core/version_check.py"
VERSION_CHECK_ADAPTER = "src/dcsctl/adapters/version_check.py"
CATALOGUE = "src/dcsctl/adapters/catalog_tools.py"
MUTATIONS = [
    (
        "unknown-module-no-fallback",
        "src/dcsctl/core/aircraft_modules.py",
        "return next((module for module in MODULES if aircraft in module.aircraft), None)",
        "return next((module for module in MODULES if aircraft in module.aircraft), MODULES[0])",
    ),
    (
        "unified-cockpit-permission",
        "src/dcsctl/core/chat.py",
        "return self.allow_commands if self.cockpit_commands is None else self.cockpit_commands",
        "return self.allow_commands",
    ),
    (
        "unified-gear-permission",
        "src/dcsctl/core/chat.py",
        "return self.allow_gear if self.cockpit_commands is None else self.cockpit_commands",
        "return self.allow_gear",
    ),
    (
        "semantic-question-block",
        SEMANTIC_GUARD,
        "\n    if is_question_or_negated_action(user_text):",
        "\n    if False:",
    ),
    (
        "semantic-opposite-direction",
        SEMANTIC_GUARD,
        "\n        return 'opposite_direction'",
        "\n        return ''",
    ),
    (
        "semantic-electrical-power-guard",
        SEMANTIC_GUARD,
        "\n        return 'electrical_power_mismatch'",
        "\n        return ''",
    ),
    (
        "semantic-repeat-eject-guard",
        SEMANTIC_GUARD,
        "\n        ok = max(len(re.findall(r'\\beject\\b', u)), "
        "len(re.findall(r'\\bbail\\s*out\\b', u))) >= 3",
        "\n        ok = max(len(re.findall(r'\\beject\\b', u)), "
        "len(re.findall(r'\\bbail\\s*out\\b', u))) >= 1",
    ),
    (
        "semantic-repeat-weapon-guard",
        SEMANTIC_GUARD,
        "\n            ok = any(fox.count(tok) >= 2 for tok in set(fox))",
        "\n            ok = any(fox.count(tok) >= 1 for tok in set(fox))",
    ),
    (
        "semantic-single-utterance-cutoff-bypass",
        SEMANTIC_GUARD,
        "\n        ok = any(cuts.count(tok) >= 2 for tok in set(cuts))",
        "\n        ok = len(cuts) >= 1",
    ),
    (
        "semantic-pickle-selector-mismatch",
        SEMANTIC_GUARD,
        "\n    if (ck and user_text.strip() and uk != ck) "
        "or (lbl_l and uk and not ck and not fox_sel_ok and not fuel_ok):",
        "\n    if ck and user_text.strip() and uk != ck:",
    ),
    (
        "sim-registry-numeric-id-bypass",
        SIM_REGISTRY,
        'or ident_l in (needle, f"action_{needle}")',
        "or ident_l == needle",
    ),
    (
        "semantic-canopy-jettison-pull-stow",
        SEMANTIC_GUARD,
        "\n    stow_safe = ('stow' in lbl and 'pull' not in lbl and 'release' not in lbl) "
        "or ('stow' in lbl and is_zero)",
        "\n    stow_safe = 'stow' in lbl",
    ),
    (
        "semantic-negation-hard-override",
        SEMANTIC_GUARD,
        "\n    if bare in ('wait', 'hold') or bool(re.match(r'^(?:no|nope)\\b', text)) "
        "or bool(re.search(r\"\\b(?:do\\s+not|don'?t|dont|never|abort|"
        'negative|belay|disregard|hold\\s+off|cancel\\s+that|stop\\s+that)\\b", text)):',
        "\n    if False:",
    ),
    (
        "semantic-engine-feed-knob-off",
        SEMANTIC_GUARD,
        "\n    lbl_cut = bool(re.search("
        r"r'\b(?:fuel|engine|throttle)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown)\b"
        r"|\bthrottle\s*(?:\([^)]+\)\s*)?-\s*(?:cut[\s-]*)?off\b"
        r"|\bengines?\s+(?:(?:left|right)\s+)?stop\b"
        r"|\bfuel\s*:\s*master\b|\bidle\s*/\s*off\b|\bidle\s+cut[\s-]*off\b(?!\s*/)"
        r"|\b(?:engine|eng)\s+feed\b[^\n]*\b(?:off|cut|shut)\b(?!\s*/)|\bsimengfeedoff\b', lbl))",
        "\n    lbl_cut = bool(re.search("
        r"r'\b(?:fuel|engine|throttle)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown)\b"
        r"|\bthrottle\s*(?:\([^)]+\)\s*)?-\s*off\b"
        r"|\bengines?\s+(?:(?:left|right)\s+)?stop\b"
        r"|\bfuel\s*:\s*master\b|\bidle\s*/\s*off\b', lbl))",
    ),
    (
        "dcs-tools-empty-user-text-guard",
        DCS_TOOLS,
        "\n    if not eager:\n"
        "        ctrl_st, ctrl_cue = evaluate_repeat_guard('', tool.label, value)",
        "\n    if False:\n        ctrl_st, ctrl_cue = evaluate_repeat_guard('', tool.label, value)",
    ),
    (
        "sim-assistant-ops-tool-stale-settings",
        SIM_ASSISTANT,
        "\n    if _settings_stale(store, settings):\n"
        "        raise ValueError("
        "'Settings changed during interpretation. Repeat the request.')",
        "\n    if False:\n"
        "        raise ValueError("
        "'Settings changed during interpretation. Repeat the request.')",
    ),
    (
        "no-chaff-zero-no-flare",
        NUCLEAR_OPTION,
        'if action == "chaff" and threat.chaff_count == 0 and station != "jammer":',
        "if False:",
    ),
    (
        "semantic-fuel-master-polarity",
        SEMANTIC_GUARD,
        "\n    if ('engine feed' in lbl and is_zero) or ('fuel master' in combined "
        "and (is_one or bool(re.search(r'\\b(?:off|cut|shut)\\b', combined)))):",
        "\n    if ('engine feed' in lbl and is_zero):",
    ),
    (
        "semantic-ag-lock-su25t",
        SEMANTIC_GUARD,
        "\n        if combat_lock and caps is not None "
        "and caps.aa_radar == 'none' and not ag_lock_ok:",
        "\n        if combat_lock and caps is not None and caps.aa_radar == 'none':",
    ),
    (
        "throttle-percent-range",
        SEMANTIC_GUARD,
        "\n    if percent < 0.0 or percent > 100.0:",
        "\n    if False:",
    ),
    (
        "trace-secret-redaction",
        TRACE_RECORD,
        "    out = re.sub(r'sk-or-v1-[A-Za-z0-9_-]+', '[REDACTED_KEY]', text)",
        "    out = text",
    ),
]

CATALOGUE_MUTATIONS = [
    (
        "catalogue-fixed-identity",
        CATALOGUE,
        "if checked != action:",
        "if False:",
    ),
    (
        "catalogue-unavailable-tool",
        CATALOGUE,
        "if set(arguments) != expected or self.unavailable:",
        "if set(arguments) != expected:",
    ),
]


FLIGHT_STEP = "src/dcsctl/adapters/flight_step.py"
MISSION_AGENT = "src/dcsctl/adapters/mission_agent.py"
MISSION_HOOK = "src/dcsctl/lua/dcsctl-hook.lua"
MISSION_MUTATIONS = [
    (
        "step-permission",
        FLIGHT_STEP,
        "if not settings.commands_enabled or stop.is_set():",
        "if stop.is_set():",
    ),
    ("step-duplicate-axis", FLIGHT_STEP, "or axis.command_id in seen", ""),
    (
        "step-session",
        FLIGHT_STEP,
        'if (state["aircraft"], state["session"]) != (args.aircraft, args.session):',
        "if False:",
    ),
    (
        "step-single-player",
        FLIGHT_STEP,
        'if state.get("multiplayer") != "false" or stop.is_set():',
        "if stop.is_set():",
    ),
    ("step-cancel", FLIGHT_STEP, "if stop.wait(0.1):", "if False:"),
    (
        "step-observed-pause",
        FLIGHT_STEP,
        'if state.get("last") == "step completed" and state.get("paused") == "true":',
        'if state.get("last") == "step accepted":',
    ),
    (
        "model-mutating-batch",
        MISSION_AGENT,
        "\n            if rejected:",
        "\n            if False:",
    ),
    ("hook-step-duration", MISSION_HOOK, "or duration > 10", ""),
    ("hook-step-axis-range", MISSION_HOOK, "or seen[hash] or #axes >= 4", "or #axes >= 4"),
    (
        "hook-step-pause",
        MISSION_HOOK,
        "if api.getModelTime() >= s.until_time then",
        "if false then",
    ),
]


GREPTILE_MUTATIONS = [
    (
        "forget-new-owner",
        "src/dcsctl/adapters/mission_tools.py",
        "                if same_owner:",
        "                if True:",
    ),
    (
        "owner-write-unlocked",
        "src/dcsctl/adapters/mission_tools.py",
        "            with _action_lock(self.store.path.parent):",
        "            if True:",
    ),
    (
        "owner-remove-unlocked",
        "src/dcsctl/adapters/mission_tools.py",
        "\n        with _action_lock(self.store.path.parent):",
        "\n        if True:",
    ),
    (
        "browse-executes",
        "src/dcsctl/adapters/slash_commands.py",
        '\n    if head not in ("commands", "help") and query',
        "\n    if query",
    ),
    (
        "owner-file-only",
        "src/dcsctl/adapters/mission_tools.py",
        "        owner = self._owner\n",
        "        owner = None\n",
    ),
    (
        "cleanup-keeps-success",
        "src/dcsctl/adapters/mission_agent.py",
        '            result["outcome"] = "failed"',
        '            result["outcome"] = result["agent_outcome"]',
    ),
    (
        "pause-keeps-step",
        "src/dcsctl/lua/dcsctl-hook.lua",
        '      if cmd == "pause" then flight_step = nil end',
        "      -- mutation: keep interrupted step",
    ),
    (
        "sample-log-order",
        "scripts/evaluate_waypoint_run.py",
        '    samples.sort(key=lambda sample: sample["fields"]["sample_model_time_s"])',
        "    # mutation: retain log order",
    ),
    (
        "mixed-sessions",
        "scripts/evaluate_waypoint_run.py",
        "    if len(sessions) != 1:",
        "    if False:",
    ),
    (
        "desktop-user-token",
        "src/dcsctl/adapters/chat_ui.py",
        '("user", self.colors["strata-info"])',
        '("user", self.colors["strata-warning"])',
    ),
    (
        "native-warning-token",
        "src/dcsctl/lua/dcsctl-chat-hook.lua",
        "typing.text.color = strata['strata-warning']",
        "typing.text.color = strata['strata-text-primary']",
    ),
    (
        "version-check-https-bypass",
        VERSION_CHECK_CORE,
        "\n    if not parsed.hostname or port == 0 "
        "or (parsed.scheme != 'https' and not is_local_http):",
        "\n    if not parsed.hostname or port == 0:",
    ),
    (
        "version-check-credentials-redact",
        VERSION_CHECK_CORE,
        "\n        raise ValueError('Refusing manifest URL with embedded credentials.')",
        "\n        raise ValueError(f'Refusing manifest URL: {cleaned!r}')",
    ),
    (
        "version-check-prerelease-strip",
        VERSION_CHECK_CORE,
        "\n    if not pa:\n        return 1",
        "\n    if not pa:\n        return 0",
    ),
    (
        "version-check-breaking-flag",
        VERSION_CHECK_CORE,
        "\n        breaking = ' [breaking update]' "
        "if min_compat is not None and compare_semver(local_clean, min_compat) < 0 else ''",
        "\n        breaking = ''",
    ),
    (
        "version-check-env-skip-manual",
        VERSION_CHECK_ADAPTER,
        "\n    env_skip = honor_env_skip and "
        "os.environ.get(SKIP_UPDATE_CHECK_ENV, '').strip().lower() in ('1', 'true', 'yes')",
        "\n    env_skip = "
        "os.environ.get(SKIP_UPDATE_CHECK_ENV, '').strip().lower() in ('1', 'true', 'yes')",
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--campaign",
        choices=("natural", "catalogue-dialogue", "mission", "greptile"),
        default="natural",
    )
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    mutations = {
        "natural": MUTATIONS,
        "catalogue-dialogue": CATALOGUE_MUTATIONS,
        "mission": MISSION_MUTATIONS,
        "greptile": GREPTILE_MUTATIONS,
    }[args.campaign]
    sources = {
        path: (repo / path).read_text(encoding="utf-8")
        for path in dict.fromkeys(m[1] for m in mutations)
    }
    test_files = [
        "tests/test_aircraft_modules.py",
        "tests/test_chat.py",
        "tests/test_chucks_exhaustive_matrix.py",
        "tests/test_controls_and_semantics.py",
        "tests/test_sim_assistant.py",
        "tests/test_catalog_tools.py",
        "tests/test_unattended_gates.py",
    ]
    if args.campaign == "mission":
        test_files = [
            "tests/test_mission.py",
            "tests/test_lua_hook.py",
            "tests/test_dcs_runtime.py",
        ]
    if args.campaign == "greptile":
        test_files = [
            "tests/test_slash_commands.py",
            "tests/test_mission.py",
            "tests/test_mission_evidence.py",
            "tests/test_chat_ui.py",
            "tests/test_chat_hook.py",
            "tests/test_design_tokens.py",
            "tests/test_version_check.py",
        ]
    for name, path, old, _new in mutations:
        if sources[path].count(old) != 1:
            raise ValueError(f"{name}: expected exactly one source match; review this mutation")
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="joker2-natural-mutations-") as folder:
        isolated = Path(folder)
        shutil.copytree(
            repo / "src", isolated / "src", ignore=shutil.ignore_patterns("__pycache__")
        )
        shutil.copytree(
            repo / "tests", isolated / "tests", ignore=shutil.ignore_patterns("__pycache__")
        )
        shutil.copyfile(repo / "pyproject.toml", isolated / "pyproject.toml")
        if args.campaign == "greptile":
            shutil.copytree(repo / "scripts", isolated / "scripts")
            (isolated / "design-tokens/build").mkdir(parents=True)
            shutil.copyfile(
                repo / "design-tokens/build/monad.css", isolated / "design-tokens/build/monad.css"
            )
        environment = {
            **os.environ,
            "PYTHONPATH": str(isolated / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--no-cov",
            "-p",
            "no:cacheprovider",
            *test_files,
        ]
        # Explicit import provenance check prevents accidentally testing the editable live package.
        provenance = subprocess.run(
            [
                sys.executable,
                "-c",
                "from dcsctl.adapters import sim_assistant; print(sim_assistant.__file__)",
            ],
            cwd=isolated,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        )
        if Path(provenance.stdout.strip()).resolve() != (isolated / SIM_ASSISTANT).resolve():
            raise RuntimeError("Isolated module import provenance did not match")
        baseline = subprocess.run(  # noqa: S603 - fixed interpreter and pytest command
            command,
            cwd=isolated,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if baseline.returncode:
            raise RuntimeError(f"Baseline tests failed:\n{baseline.stdout}\n{baseline.stderr}")
        print(baseline.stdout.strip().splitlines()[-1], flush=True)
        for name, path, old, new in mutations:
            target = isolated / path
            target.write_text(sources[path].replace(old, new), encoding="utf-8")
            try:
                process = subprocess.run(  # noqa: S603 - fixed interpreter and pytest command
                    command,
                    cwd=isolated,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                outcome = (
                    "killed"
                    if process.returncode == 1
                    else "survived"
                    if process.returncode == 0
                    else "error"
                )
                failures = [
                    line for line in process.stdout.splitlines() if line.startswith("FAILED ")
                ]
            except subprocess.TimeoutExpired:
                outcome, failures = "timeout", []
            finally:
                target.write_text(sources[path], encoding="utf-8")
            results.append(
                {
                    "id": name,
                    "file": path,
                    "before": old,
                    "after": new,
                    "outcome": outcome,
                    "failing_tests": failures,
                }
            )
            print(f"{name}: {outcome}", flush=True)
    report = {
        "source_sha256": {
            path: hashlib.sha256(text.encode()).hexdigest() for path, text in sources.items()
        },
        "campaign": args.campaign,
        "tests": test_files,
        "mutants": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return int(any(row["outcome"] != "killed" for row in results))


if __name__ == "__main__":
    raise SystemExit(main())

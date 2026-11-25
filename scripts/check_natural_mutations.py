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

NEEDLE = "src/dcsctl/adapters/needle_commands.py"
CLOUD = "src/dcsctl/adapters/cloud_commands.py"
CATALOGUE = "src/dcsctl/adapters/catalog_tools.py"
DIALOGUE = "src/dcsctl/adapters/command_dialogue.py"
MUTATIONS = [
    ("needle-confidence", NEEDLE, "if confidence < 0.75:", "if confidence < 0.1:"),
    (
        "needle-success",
        NEEDLE,
        'result.get("success") is not True',
        'result.get("success") is False',
    ),
    ("needle-suppressed", NEEDLE, 'or result.get("suppressed_calls")', "or False"),
    ("needle-validation", NEEDLE, 'or any(result.get("validation", {}).values())', "or False"),
    ("needle-duplicate", NEEDLE, "len(calls) != 1", "len(calls) < 1"),
    ("gear-permission", NEEDLE, "if not settings.allow_gear:", "if False:"),
    ("command-permission", NEEDLE, "if not settings.allow_commands:", "if False:"),
    ("gear-session", NEEDLE, "if session != initial_session:", "if False:"),
    (
        "dispatch-cancellation",
        NEEDLE,
        "if stop.is_set():\n"
        '        raise InterruptedError("Command cancelled during local recognition.")',
        'if False:\n        raise InterruptedError("Command cancelled during local recognition.")',
    ),
    ("conditional-command", NEEDLE, "if CONDITIONAL.search(text):", "if False:"),
    (
        "throttle-direction",
        NEEDLE,
        'value = -1.0 if intent.setting in ("maximum", "full_afterburner") else 1.0',
        'value = 1.0 if intent.setting in ("maximum", "full_afterburner") else -1.0',
    ),
    (
        "nonafterburning-aircraft",
        NEEDLE,
        'if "afterburner" in intent.setting and aircraft not in AFTERBURNING:',
        "if False:",
    ),
    (
        "cloud-duplicate",
        CLOUD,
        'if len(calls) != 1 or calls[0].get("type") != "function":',
        'if calls[0].get("type") != "function":',
    ),
    (
        "cloud-unknown-default",
        CLOUD,
        'name = call["name"]',
        'name = call["name"] if call["name"] in MODELS else "set_throttle"',
    ),
    (
        "cloud-extra-arguments",
        CLOUD,
        "return MODELS[name].model_validate_json(arguments)",
        "return MODELS[name].model_validate({k: v for k, v in json.loads(arguments).items() "
        "if k in MODELS[name].model_fields})",
    ),
    (
        "cloud-tool-type",
        CLOUD,
        'if len(calls) != 1 or calls[0].get("type") != "function":',
        "if len(calls) != 1:",
    ),
    (
        "cloud-before-cancellation",
        CLOUD,
        "if stop.is_set():\n"
        '        raise InterruptedError("Command cancelled before cloud interpretation.")',
        "if False:\n"
        '        raise InterruptedError("Command cancelled before cloud interpretation.")',
    ),
    (
        "cloud-after-cancellation",
        CLOUD,
        "if stop.is_set():\n"
        '        raise InterruptedError("Command cancelled during cloud interpretation.")',
        "if False:\n"
        '        raise InterruptedError("Command cancelled during cloud interpretation.")',
    ),
]

CATALOGUE_MUTATIONS = [
    ("catalogue-confidence", CATALOGUE, "confidence < 0.75", "confidence < 0.1"),
    (
        "catalogue-numeric-bounds",
        CATALOGUE,
        'if kind in ("number", "integer") and not spec["minimum"] <= value <= spec["maximum"]:',
        "if False:",
    ),
    (
        "catalogue-extra-arguments",
        CATALOGUE,
        "if set(arguments) != expected or self.unavailable:",
        "if self.unavailable:",
    ),
    (
        "catalogue-global-alias",
        CATALOGUE,
        "if names[tool.name] > 1 else tool",
        "if names[tool.name] > 1000 else tool",
    ),
    ("catalogue-retrieval-limit", CATALOGUE, "ranked[:limit]", "ranked[:]"),
    ("catalogue-direction", CATALOGUE, "score -= 0.8", "score += 0.8"),
    ("catalogue-fixed-identity", CATALOGUE, "if checked != action:", "if False:"),
    (
        "catalogue-ambiguous-name",
        CATALOGUE,
        "if len(matches) != 1:\n        return None",
        "if len(matches) < 1:\n        return None",
    ),
    (
        "catalogue-unavailable",
        CATALOGUE,
        "if set(arguments) != expected or self.unavailable:",
        "if set(arguments) != expected:",
    ),
    (
        "dialogue-one-shot",
        DIALOGUE,
        "pending = _pending.pop(key, None)",
        "pending = _pending.get(key, None)",
    ),
    (
        "dialogue-expiry",
        DIALOGUE,
        "if time.monotonic() >= pending.expires:",
        "if time.monotonic() > pending.expires:",
    ),
    (
        "dialogue-session",
        DIALOGUE,
        'if (status.get("aircraft"), status.get("session")) '
        "!= (pending.aircraft, pending.session):",
        "if False:",
    ),
    ("dialogue-confirmation", DIALOGUE, "if not confirmation:", "if False:"),
    ("dialogue-pause", DIALOGUE, 'if status.get("paused") == "true":', "if False:"),
    (
        "dialogue-chat-isolation",
        DIALOGUE,
        "return str(store.path.resolve()), chat",
        'return str(store.path.resolve()), ""',
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--campaign", choices=("natural", "catalogue-dialogue"), default="natural")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    mutations = MUTATIONS if args.campaign == "natural" else CATALOGUE_MUTATIONS
    sources = {
        path: (repo / path).read_text(encoding="utf-8")
        for path in dict.fromkeys(m[1] for m in mutations)
    }
    test_files = [
        "tests/test_natural_commands.py",
        "tests/test_cloud_commands.py",
        "tests/test_catalog_tools.py",
        "tests/test_command_dialogue.py",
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
                "from dcsctl.adapters import needle_commands; print(needle_commands.__file__)",
            ],
            cwd=isolated,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        )
        if Path(provenance.stdout.strip()).resolve() != (isolated / NEEDLE).resolve():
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

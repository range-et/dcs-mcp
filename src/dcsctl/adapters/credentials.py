# SPDX-License-Identifier: GPL-3.0-or-later
"""Local provider configuration; secrets never enter chat messages or tool results."""

import json
import os
from pathlib import Path


def load(home: Path) -> str:
    environment = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if environment:
        return environment
    path = home / "providers.json"
    if not path.exists():
        return ""
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data.get("openrouter_api_key", "")
    if not isinstance(value, str):
        raise ValueError("Invalid local provider configuration.")
    return value.strip()


def save(home: Path, key: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    path = home / "providers.json"
    temporary = home / "providers.tmp"
    temporary.write_text(json.dumps({"openrouter_api_key": key.strip()}), encoding="utf-8")
    temporary.replace(path)

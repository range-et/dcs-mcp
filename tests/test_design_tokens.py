# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared upstream token generation and native consumer regressions."""

import re
import runpy
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_ui_contains_no_literal_colors_or_fonts() -> None:
    desktop = (REPO / "src/dcsctl/adapters/chat_ui.py").read_text(encoding="utf-8")
    overlay = (REPO / "src/dcsctl/adapters/hud_overlay.py").read_text(encoding="utf-8")
    native = (REPO / "src/dcsctl/lua/dcsctl-chat-hook.lua").read_text(encoding="utf-8")
    native = re.sub(r"-- BEGIN GENERATED MONAD.*?-- END GENERATED MONAD", "", native, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{6}|Segoe UI", desktop + overlay)
    assert not re.search(r"#[0-9a-fA-F]{6}|0x[0-9a-fA-F]{8}|Segoe UI", native)


def test_generated_tokens_match_pinned_upstream() -> None:
    generator = runpy.run_path(str(REPO / "scripts/generate_ui_tokens.py"))
    python, lua = generator["render"](
        (REPO / "design-tokens/build/monad.css").read_text(encoding="utf-8")
    )
    assert (REPO / "src/dcsctl/adapters/ui_tokens.py").read_text(encoding="utf-8") == python
    assert lua in (REPO / "src/dcsctl/lua/dcsctl-chat-hook.lua").read_text(encoding="utf-8")

# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared upstream token generation and native consumer regressions."""

import re
import runpy
from pathlib import Path


def test_ui_contains_no_literal_colors_or_fonts() -> None:
    desktop = Path("src/dcsctl/adapters/chat_ui.py").read_text()
    native = Path("src/dcsctl/lua/dcsctl-chat-hook.lua").read_text()
    native = re.sub(r"-- BEGIN GENERATED MONAD.*?-- END GENERATED MONAD", "", native, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{6}|0x[0-9a-fA-F]{8}|Segoe UI", desktop + native)


def test_generated_tokens_match_pinned_upstream() -> None:
    generator = runpy.run_path("scripts/generate_ui_tokens.py")
    python, lua = generator["render"](Path("design-tokens/build/monad.css").read_text())
    assert Path("src/dcsctl/adapters/ui_tokens.py").read_text() == python
    assert lua in Path("src/dcsctl/lua/dcsctl-chat-hook.lua").read_text()

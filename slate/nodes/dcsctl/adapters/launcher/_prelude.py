# SPDX-License-Identifier: GPL-3.0-or-later
"""One-command start for Joker: preflight checks, hook install, local model and window."""

LFM_HOST = "127.0.0.1"
LFM_PORT = 8001
LFM_ARGS = ("--alias", "lfm", "--host", LFM_HOST, "--port", str(LFM_PORT), "--jinja", "-c", "8192", "-ngl", "99", "--parallel", "1")
HookKind = Literal["bridge", "chat"]
HOOK_KINDS: tuple[HookKind, ...] = ("bridge", "chat")
HOOK_FILES: dict[str, str] = {"bridge": "dcsctl-hook.lua", "chat": "dcsctl-chat-hook.lua"}
HOOK_NAMES: dict[str, str] = {"bridge": "Joker bridge hook", "chat": "Chat panel hook"}
BIOS_URL = "https://github.com/DCS-Skunkworks/dcs-bios/releases"

# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual Lua 5.1 chat hook with synthetic GUI and filesystem boundaries."""

from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from dcsctl.adapters import hook_install, transactions
from dcsctl.adapters.ui_tokens import THEMES
from dcsctl.core.hud_banner import infer_hud_tone


@pytest.fixture
def chat_lua() -> Any:
    lua = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    lua.execute(r"""
      files = {}; widgets = {}; now = 10; locked = false; logs = {}
      os.time = function() return 1234 end
      os.remove = function(p) files[p] = nil; return true end
      os.rename = function(a,b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {writedir=function() return 'test/' end, mkdir=function() end}
      net = {log=function(s) table.insert(logs,s) end}
      io.open = function(p, mode)
        if mode == 'rb' and not files[p] then return nil end
        if mode == 'wb' then files[p] = '' end
        return {read=function(self,n) return files[p]:sub(1,n) end,
          write=function(self,s) files[p]=s; return self end, close=function() end}
      end
      DCS = {getRealTime=function() return now end,
        setUserCallbacks=function(c) callbacks=c end,
        lockKeyboardInput=function(keys) locked=true; capturedKeys=keys end,
        unlockKeyboardInput=function() locked=false end}
      local function noop() end
      local function widget(text)
        local w = {text=text or '', focused=false, visible=true}
        for _, name in ipairs({'setDraggable','setResizable','setZOrder',
          'setMultiline','setTextWrapping','setReadOnly','setHasCursor','insertWidget'}) do
          w[name] = noop
        end
        function w:setBounds(x,y,width,height) self.bounds={x,y,width,height} end
        function w:getBounds() return unpack(self.bounds) end
        function w:getSkin() return {} end
        function w:setSkin(s) self.skin=s end
        function w:getText() return self.text end
        function w:setText(s) self.text=s; self.selection={0,0,0,0} end
        function w:getLineCount()
          local _, count = self.text:gsub('\n', '\n'); return count + 1
        end
        function w:getLineTextLength(line)
          local index = 0
          for text in (self.text .. '\n'):gmatch('(.-)\n') do
            if index == line then return #text end
            index = index + 1
          end
          error('invalid line')
        end
        function w:setSelectionNew(a,b,c,d) self.selection={a,b,c,d} end
        function w:setVisible(v) self.visible=v end
        function w:getFocused() return self.focused end
        function w:setFocused(v)
          self.focused=v; if self.focus then self.focus(self) end
        end
        function w:addFocusCallback(f) self.focus=f end
        function w:addKeyDownCallback(f) self.key=f end
        function w:addMouseUpCallback(f) self.click=f end
        function w:addHotKeyCallback(k,f) shortcut=k; hotkey=f end
        table.insert(widgets,w)
        return w
      end
      package.preload.Window = function() return {new=function(x,y,w,h,t)
        local obj=widget(t); obj:setBounds(x,y,w,h); obj.setHasCursor=noop; return obj end} end
      package.preload.EditBox = function() return {new=function(t)
        local obj=widget(t); obj.setHasCursor=nil; return obj end} end
      package.preload.Button = function() return {new=widget} end
      package.preload.Static = function() return {new=widget} end
      package.preload.Skin = function() return setmetatable({},
        {__index=function() return function()
          return {skinData={states={released={{text={}}}}}}
        end end}) end
      package.preload.Input = function() return {
        getDeviceKeys=function() return {1,2,3} end,
        getKeyboardDeviceName=function() return 'keyboard' end,
        getEnvTable=function() return {Actions={}} end} end
      package.preload.dxgui = function() return {AddMouseCallback=function(_,f) mouse=f end} end
    """)
    lua.execute(Path("src/dcsctl/lua/dcsctl-chat-hook.lua").read_text(encoding="utf-8"))
    lua.globals().callbacks.onSimulationFrame()
    return lua


def test_compose_submit_reply_and_dismiss(chat_lua: Any) -> None:
    g = chat_lua.globals()
    assert g.shortcut == "Ctrl+Alt+J"
    assert not g.locked


def test_compose_submit_round_trip(chat_lua: Any) -> None:
    g = chat_lua.globals()
    g.hotkey()
    assert g.locked
    entry = g.widgets[3]
    entry.setText(entry, "Hello assistant")
    entry.key(entry, "return")
    assert g.locked
    assert entry.focused
    request = g.files["test/dcsctl\\chat\\native-request.txt"]
    ident, text = request.split("\n", 1)
    assert text == "Hello assistant"
    g.hotkey()  # Hide while pending; a reply must not focus or reopen.
    g.files["test/dcsctl\\chat\\native-response.txt"] = ident + "\nHello pilot"
    g.now = 11
    g.callbacks.onSimulationFrame()
    assert "Hello pilot" in g.widgets[2].text
    assert not entry.visible
    assert not g.locked
    g.hotkey()
    assert g.locked
    entry.key(entry, "escape")
    assert not g.locked


def test_native_catalogue_completion_tab_and_stale_response(chat_lua: Any) -> None:
    g = chat_lua.globals()
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "/fl")
    g.now = 11
    g.callbacks.onSimulationFrame()
    ident = g.files["test/dcsctl\\chat\\complete-request.txt"].split("\n")[0]
    g.files["test/dcsctl\\chat\\complete-response.txt"] = ident + "\n/flaps\n/flaps up"
    g.now = 12
    g.callbacks.onSimulationFrame()
    assert "/flaps" in g.widgets[7].text
    entry.key(entry, "tab")
    assert entry.text == "/flaps"
    assert g.files["test/dcsctl\\chat\\native-request.txt"] is None
    entry.setText(entry, "/gear")
    entry.key(entry, "tab")
    assert entry.text == "/gear"


def test_wrong_reply_timeout_and_mission_stop(chat_lua: Any) -> None:
    g = chat_lua.globals()
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "test")
    entry.key(entry, "return")
    g.files["test/dcsctl\\chat\\native-response.txt"] = "999\nwrong reply"
    g.now = 11
    g.callbacks.onSimulationFrame()
    assert "wrong reply" not in g.widgets[2].text
    g.now = 200
    g.callbacks.onSimulationFrame()
    assert "timed out" in g.widgets[2].text
    g.hotkey()
    g.hotkey()
    assert g.locked
    g.callbacks.onSimulationStop()
    assert not g.locked
    assert not entry.visible


def test_callback_error_releases_keyboard(chat_lua: Any) -> None:
    g = chat_lua.globals()
    g.hotkey()
    chat_lua.execute("widgets[3].getText = function() error('synthetic failure') end")
    g.widgets[3].key(g.widgets[3], "return")
    assert not g.locked
    assert "disabled" in g.logs[len(g.logs)]


def test_successful_write_without_return_value(chat_lua: Any) -> None:
    # The live DCS writer persisted the full message but returned no success value.
    chat_lua.execute("""
      local open = io.open
      io.open = function(path, mode)
        local file = open(path, mode)
        if file and mode == 'wb' then
          file.write = function(self, text) files[path] = text end
        end
        return file
      end
    """)
    g = chat_lua.globals()
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "Hello copilot")
    entry.key(entry, "return")
    request = g.files["test/dcsctl\\chat\\native-request.txt"]
    assert request.endswith("\nHello copilot")
    assert "awaiting companion" in g.widgets[2].text
    assert g.locked
    g.files["test/dcsctl\\chat\\native-response.txt"] = request.split("\n")[0] + "\nReceived"
    g.now = 11
    g.callbacks.onSimulationFrame()
    assert "Assistant: Received" in g.widgets[2].text


def test_repeat_messages_keep_focus_and_pending_draft(chat_lua: Any) -> None:
    g = chat_lua.globals()
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "first")
    entry.key(entry, "return")
    original = g.files["test/dcsctl\\chat\\native-request.txt"]
    entry.setText(entry, "second")
    entry.key(entry, "return")
    assert entry.text == "second"
    assert g.files["test/dcsctl\\chat\\native-request.txt"] == original
    assert entry.focused
    assert g.locked
    g.files["test/dcsctl\\chat\\native-response.txt"] = original.split("\n")[0] + "\nreply"
    g.now = 11
    g.callbacks.onSimulationFrame()
    entry.key(entry, "return")
    assert g.files["test/dcsctl\\chat\\native-request.txt"].endswith("\nsecond")
    assert entry.focused
    assert g.locked
    entry.key(entry, "escape")
    assert not g.locked


def test_reply_does_not_reclaim_focus_after_outside_click(chat_lua: Any) -> None:
    g = chat_lua.globals()
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "test")
    entry.key(entry, "return")
    request = g.files["test/dcsctl\\chat\\native-request.txt"]
    g.mouse(1, 1)
    assert not entry.focused
    assert not g.locked
    g.files["test/dcsctl\\chat\\native-response.txt"] = request.split("\n")[0] + "\nreply"
    g.now = 11
    g.callbacks.onSimulationFrame()
    assert not entry.focused
    assert not g.locked


def test_focus_indicator_tracks_keyboard_capture_and_lifecycle(chat_lua: Any) -> None:
    g = chat_lua.globals()
    entry, indicator = g.widgets[3], g.widgets[6]
    assert not indicator.visible
    g.hotkey()
    assert indicator.visible
    assert indicator.text.startswith("TYPING")
    assert (
        indicator.skin.skinData.states.released[1].text.color
        == "0x" + THEMES["dark"]["strata-warning"][1:] + "ff"
    )
    assert list(g.capturedKeys.values()) == [1, 2, 3]
    g.mouse(1, 1)
    assert not g.locked
    assert not entry.focused
    assert indicator.text.startswith("FLIGHT KEYS ACTIVE")
    assert (
        indicator.skin.skinData.states.released[1].text.color
        == "0x" + THEMES["dark"]["strata-text-secondary"][1:] + "ff"
    )
    entry.setFocused(entry, True)
    assert g.locked
    assert indicator.text.startswith("TYPING")
    entry.setFocused(entry, False)  # Tab/click focus transfer also releases capture.
    assert not g.locked
    assert indicator.text.startswith("FLIGHT KEYS ACTIVE")
    entry.setFocused(entry, True)
    g.callbacks.onSimulationStop()
    assert not g.locked
    assert not indicator.visible


def test_long_transcript_follows_sends_replies_and_reopen_without_stealing_focus(
    chat_lua: Any,
) -> None:
    g = chat_lua.globals()
    transcript, entry = g.widgets[2], g.widgets[3]

    def assert_at_end() -> None:
        line = transcript.getLineCount(transcript) - 1
        column = transcript.getLineTextLength(transcript, line)
        assert list(transcript.selection.values()) == [line, column, line, column]

    g.hotkey()
    for index in range(4):
        entry.setText(entry, f"message {index}")
        entry.key(entry, "return")
        assert_at_end()
        assert entry.focused
        assert g.locked
        request = g.files["test/dcsctl\\chat\\native-request.txt"]
        g.mouse(1, 1)
        g.files["test/dcsctl\\chat\\native-response.txt"] = (
            request.split("\n")[0] + "\n" + "Long reply\n" * 900 + f"Latest {index}"
        )
        g.now += 1
        g.callbacks.onSimulationFrame()
        assert_at_end()
        assert transcript.text.endswith(f"Latest {index}")
        assert len(transcript.text) <= 24000
        assert not entry.focused
        assert not g.locked
        transcript.setSelectionNew(transcript, 0, 0, 0, 0)
        g.hotkey()  # Hide, then reopen at the latest message.
        g.hotkey()
        assert_at_end()
    entry.key(entry, "escape")
    assert not g.locked


@pytest.mark.parametrize("failure", ["partial_write", "rename"])
def test_failed_publish_preserves_draft_and_allows_retry(chat_lua: Any, failure: str) -> None:
    chat_lua.execute("saved_open = io.open; saved_rename = os.rename")
    if failure == "partial_write":
        chat_lua.execute("""
          io.open = function(path, mode)
            local file = saved_open(path, mode)
            if file and mode == 'wb' then
              file.write = function(self, text) files[path] = text:sub(1, 5); return self end
            end
            return file
          end
        """)
    else:
        chat_lua.execute("os.rename = function() return nil, 'synthetic rename failure' end")
    g = chat_lua.globals()
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "Keep my draft")
    entry.key(entry, "return")
    missing = g.files["test/dcsctl\\chat\\native-request.txt"]
    assert missing is None
    assert "failed" in g.widgets[2].text
    assert entry.text == "Keep my draft"
    assert not g.locked
    chat_lua.execute("io.open = saved_open; os.rename = saved_rename")
    entry.key(entry, "return")
    retried = g.files["test/dcsctl\\chat\\native-request.txt"]
    assert isinstance(retried, str)
    assert retried.endswith("\nKeep my draft")


def test_native_install_independent_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())
    hook_install.change(tmp_path, b"bridge")
    target = tmp_path / "Scripts/Hooks/dcsctl-chat-hook.lua"
    target.write_bytes(b"prior chat")
    hook_install.change(tmp_path, b"chat", kind="chat")
    assert target.read_bytes() == b"chat"
    hook_install.change(tmp_path, None, kind="chat")
    assert target.read_bytes() == b"prior chat"
    assert (tmp_path / "Scripts/Hooks/dcsctl-hook.lua").read_bytes() == b"bridge"


def test_top_center_hud_banner_polling_ttl_clear_and_non_focus(chat_lua: Any) -> None:
    g = chat_lua.globals()
    hud_window, hud_title, hud_body = g.widgets[8], g.widgets[9], g.widgets[10]
    status_window, status_label = g.widgets[11], g.widgets[12]
    assert not hud_window.visible
    assert not status_window.visible
    assert list(hud_window.bounds.values()) == [500, 46, 920, 84]
    assert not g.locked

    # Persistent status pill reads hud-status.txt without locking input, hides on removal.
    g.files["test/dcsctl\\chat\\hud-status.txt"] = "listening\n● JOKER LISTENING · FA-18C"
    g.now = 10.3
    g.callbacks.onSimulationFrame()
    assert status_window.visible
    assert status_label.text == "● JOKER LISTENING · FA-18C"
    assert not g.locked
    del g.files["test/dcsctl\\chat\\hud-status.txt"]
    g.now = 10.6
    g.callbacks.onSimulationFrame()
    assert not status_window.visible

    # New HUD banner shows top-center with separate title and body without locking keyboard input.
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = (
        "200-1\n5\nok\nJOKER\nRadar - STT Lock Enemy Ahead: sent."
    )
    g.now = 11
    g.callbacks.onSimulationFrame()
    assert hud_window.visible
    assert hud_title.visible
    assert hud_body.visible
    assert hud_title.text == "JOKER"
    assert hud_body.text == "Radar - STT Lock Enemy Ahead: sent."
    assert not g.locked

    # Auto-hides cleanly after TTL expires.
    g.now = 17
    g.callbacks.onSimulationFrame()
    assert not hud_window.visible
    assert not hud_title.visible
    assert not hud_body.visible

    # Explicit ttl=0 clears an active banner immediately.
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "200-2\n20\nlistening\nMIC\nListening..."
    g.now = 18
    g.callbacks.onSimulationFrame()
    assert hud_window.visible
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "200-3\n0\nok\n\n"
    g.now = 19
    g.callbacks.onSimulationFrame()
    assert not hud_window.visible

    # Simulation stop also hides any active banner and removes hud-banner.txt so it never reappears.
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "200-4\n20\nthinking\nYOU\nLock him up"
    g.now = 20
    g.callbacks.onSimulationFrame()
    assert hud_window.visible
    g.callbacks.onSimulationStop()
    assert not hud_window.visible
    assert g.files["test/dcsctl\\chat\\hud-banner.txt"] is None
    g.now = 21
    g.callbacks.onSimulationFrame()
    assert not hud_window.visible


def test_hud_utf8_truncation_and_blocked_tone_preserved(chat_lua: Any) -> None:
    g = chat_lua.globals()
    hud_title, hud_body = g.widgets[9], g.widgets[10]
    # 476 ASCII + '°' (bytes 477..478) splits '°' at 477-byte cutoff -> drops it before '...'
    # and word-wraps long single tokens to <=72 cols without horizontal overflow.
    utf8_split = ("A" * 476) + "°" + ("B" * 20)
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"200-5\n5\nok\nJOKER\n{utf8_split}"
    g.now = 22
    g.callbacks.onSimulationFrame()
    assert "°" not in hud_body.text
    assert hud_body.text.endswith("...")
    assert all(len(line) <= 72 for line in hud_body.text.splitlines())
    ok_skin = hud_title.skin
    # 70 ASCII + '°' fits complete '°' inside 72-byte line without clipping
    utf8_exact = ("A" * 70) + "°"
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"200-6\n5\nok\nJOKER\n{utf8_exact}"
    g.now = 22.5
    g.callbacks.onSimulationFrame()
    assert hud_body.text == ("A" * 70) + "°"

    # Matching-ID blocked HUD banner written with native-response.txt is NOT overwritten by ok.
    g.hotkey()
    entry = g.widgets[3]
    entry.setText(entry, "eject")
    entry.key(entry, "return")
    ident = g.files["test/dcsctl\\chat\\native-request.txt"].split("\n")[0]
    g.hotkey()  # hide chat while pending
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"{ident}\n8\nwarn\nBLOCKED\nEject blocked"
    g.files["test/dcsctl\\chat\\native-response.txt"] = f"{ident}\nRaw blocked reply"
    g.now = 23
    g.callbacks.onSimulationFrame()
    assert hud_title.text == "BLOCKED"
    assert hud_body.text == "Eject blocked"

    # Unrelated HUD event (different ID, e.g. mic banner) does not suppress native reply fallback,
    # and Lua infers error/warn tone directly from reply text (never flashes ok on blocked).
    g.hotkey()
    entry.setText(entry, "gear up")
    entry.key(entry, "return")
    ident2 = g.files["test/dcsctl\\chat\\native-request.txt"].split("\n")[0]
    g.hotkey()
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "9999-1\n3\nlistening\nMIC\nListening"
    g.files["test/dcsctl\\chat\\native-response.txt"] = f"{ident2}\nBlocked: destructive command"
    g.now = 24
    g.callbacks.onSimulationFrame()
    assert hud_title.text == "JOKER"
    assert hud_body.text == "Blocked: destructive command"
    assert hud_title.skin != ok_skin

    # Lead-byte boundary (nextByte >= 192: 477 ASCII + '°') keeps ASCII cleanly and wraps <=72 cols,
    # and empty title falls back to 'JOKER'.
    utf8_lead = ("A" * 477) + "°" + ("B" * 20)
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"200-7\n5\nok\n\n{utf8_lead}"
    g.now = 25
    g.callbacks.onSimulationFrame()
    assert hud_title.text == "JOKER"
    assert "°" not in hud_body.text
    assert hud_body.text.endswith("...")
    assert all(len(line) <= 72 for line in hud_body.text.splitlines())


def test_hud_persistent_history_survives_transient_ptt(chat_lua: Any) -> None:
    g = chat_lua.globals()
    hud_body = g.widgets[10]
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "200-8\n120\nok\nJOKER\nMaster Arm armed."
    g.now = 30
    g.callbacks.onSimulationFrame()
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "200-9\n2\nlistening\nMIC\nListening..."
    g.now = 31
    g.callbacks.onSimulationFrame()
    assert hud_body.text == "Listening..."
    g.now = 35
    g.callbacks.onSimulationFrame()
    hud_rows = [g.widgets[i] for i in range(13, 25)]
    assert any(r.visible and "Master Arm armed." in r.text for r in hud_rows)


def test_hud_infer_tone_distinguishes_warn_error_and_ok(chat_lua: Any) -> None:
    g = chat_lua.globals()
    entry, hud_title, hud_body = g.widgets[3], g.widgets[9], g.widgets[10]
    # Capture distinct Lua skin tables for ok, warn, and error (warn/error share color).
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "300-1\n5\nok\nOK\nOk baseline"
    g.now = 30
    g.callbacks.onSimulationFrame()
    ok_skin = hud_title.skin
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "300-2\n5\nwarn\nWARN\nWarn baseline"
    g.now = 31
    g.callbacks.onSimulationFrame()
    warn_skin = hud_title.skin
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "300-3\n5\nerror\nERR\nError baseline"
    g.now = 32
    g.callbacks.onSimulationFrame()
    err_skin = hud_title.skin
    assert warn_skin != err_skin
    assert warn_skin != ok_skin
    lua_same = chat_lua.eval("function(a, b) return rawequal(a, b) end")
    assert not lua_same(warn_skin, err_skin)
    assert not lua_same(warn_skin, ok_skin)

    for step, (reply, expected_skin) in enumerate(
        [
            ("Blocked: destructive command", err_skin),
            ("Request timed out waiting for sim", warn_skin),
            ("No matching command found", warn_skin),
            ("Gear down confirmed", ok_skin),
        ],
        start=1,
    ):
        g.hotkey()
        entry.setText(entry, f"cmd {step}")
        entry.key(entry, "return")
        ident = g.files["test/dcsctl\\chat\\native-request.txt"].split("\n")[0]
        g.hotkey()
        g.files["test/dcsctl\\chat\\native-response.txt"] = f"{ident}\n{reply}"
        g.now = 33 + step
        g.callbacks.onSimulationFrame()
        assert hud_title.text == "JOKER"
        assert hud_body.text == reply
        assert lua_same(hud_title.skin, expected_skin)


@pytest.mark.parametrize(
    ("screen_fn", "expected_x"),
    [
        ("function() return 2560, 1440 end", 720),
        ("function() return 3440, 1440 end", 1160),
        ("function() error('no screen') end", 500),
    ],
)
def test_hud_screen_size_centering_and_error_fallback(screen_fn: str, expected_x: int) -> None:
    lua = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    lua.execute(
        r"""
      files = {}; widgets = {}; now = 10; logs = {}
      os.time = function() return 1234 end
      os.remove = function(p) files[p] = nil; return true end
      os.rename = function(a,b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {writedir=function() return 'test/' end, mkdir=function() end}
      net = {log=function(s) table.insert(logs,s) end}
      io.open = function() return nil end
      DCS = {getRealTime=function() return now end,
        setUserCallbacks=function(c) callbacks=c end,
        lockKeyboardInput=function() end, unlockKeyboardInput=function() end}
      local function noop() end
      local function widget(text)
        local w = {text=text or '', visible=true}
        for _, name in ipairs({'setDraggable','setResizable','setZOrder',
          'setMultiline','setTextWrapping','setReadOnly','setHasCursor','insertWidget',
          'setSkin','addKeyDownCallback','addMouseUpCallback','addFocusCallback',
          'addHotKeyCallback','setFocused'}) do
          w[name] = noop
        end
        function w:setBounds(x,y,width,height) self.bounds={x,y,width,height} end
        function w:getBounds() return unpack(self.bounds) end
        function w:getSkin() return {} end
        function w:setText(s) self.text=s end
        function w:getText() return self.text end
        function w:setVisible(v) self.visible=v end
        table.insert(widgets, w); return w
      end
      package.preload.Window = function() return {new=function(x,y,w,h,t)
        local obj=widget(t); obj:setBounds(x,y,w,h); obj.setHasCursor=noop; return obj end} end
      package.preload.EditBox = function() return {new=function(t)
        local obj=widget(t); obj.setHasCursor=nil; return obj end} end
      package.preload.Button = function() return {new=widget} end
      package.preload.Static = function() return {new=widget} end
      package.preload.Skin = function() return setmetatable({},
        {__index=function() return function()
          return {skinData={states={released={{text={}}}}}}
        end end}) end
      package.preload.Input = function() return {
        getDeviceKeys=function() return {1,2,3} end,
        getKeyboardDeviceName=function() return 'keyboard' end,
        getEnvTable=function() return {Actions={}} end} end
      package.preload.dxgui = function() return {
        AddMouseCallback=function(_,f) mouse=f end,
        GetScreenSize="""
        + screen_fn
        + " } end\n"
    )
    lua.execute(Path("src/dcsctl/lua/dcsctl-chat-hook.lua").read_text(encoding="utf-8"))
    lua.globals().callbacks.onSimulationFrame()
    hud_win = lua.globals().widgets[8]
    assert hud_win.bounds[1] == expected_x


def _extract_lua_hud_helpers() -> Any:
    """Load the actual truncateUtf8 and inferHudTone functions from dcsctl-chat-hook.lua."""
    src = Path("src/dcsctl/lua/dcsctl-chat-hook.lua").read_text(encoding="utf-8")
    start = src.index("local function truncateUtf8")
    end = src.index("local function showHud")
    lua = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    lua.execute(src[start:end] + "\n_truncateUtf8 = truncateUtf8\n_inferHudTone = inferHudTone\n")
    return lua


_LUA_HUD_HELPERS = _extract_lua_hud_helpers()


@settings(max_examples=120)
@given(
    text=st.text(
        alphabet=st.characters(codec="utf-8", blacklist_characters="\x00"),
        max_size=180,
    ),
    max_bytes=st.integers(min_value=1, max_value=120),
)
def test_lua_truncate_utf8_properties(text: str, max_bytes: int) -> None:
    res = _LUA_HUD_HELPERS.globals()._truncateUtf8(text, max_bytes)
    assert isinstance(res, str)
    raw_in = text.encode("utf-8")
    raw_out = res.encode("utf-8")
    assert len(raw_out) <= max_bytes
    assert raw_in.startswith(raw_out)
    if len(raw_in) <= max_bytes:
        assert res == text


@settings(max_examples=120)
@given(
    prefix=st.sampled_from(
        [
            "",
            "  ",
            "\u00a0Blocked: ",
            "\u2003Blocked: ",
            "\ufeffBlocked: ",
            "Unavailable: ",
            "Blocked: ",
            "Command not confirmed: ",
            "OpenRouter ",
            "Language model unavailable ",
            "Request cancelled ",
            "No matching ",
            "Not configured ",
            "Timed out ",
            "Did not accept ",
            "No speech ",
            "Gear down ",
        ]
    ),
    body=st.text(
        alphabet=st.characters(codec="utf-8", blacklist_characters="\x00"),
        max_size=60,
    ),
)
def test_lua_infer_hud_tone_matches_python_property(prefix: str, body: str) -> None:
    sample = f"{prefix}{body}"
    lua_tone = _LUA_HUD_HELPERS.globals()._inferHudTone(sample)
    py_tone = infer_hud_tone(sample)
    assert lua_tone == py_tone
    assert lua_tone in {"ok", "warn", "error"}
    for non_ascii_lead in ("\u00a0Blocked: test", "\u2003Blocked: test", "\ufeffBlocked: test"):
        assert _LUA_HUD_HELPERS.globals()._inferHudTone(non_ascii_lead) == infer_hud_tone(
            non_ascii_lead
        )


def test_top_hud_banner_word_wraps_long_messages_without_clipping(chat_lua: Any) -> None:
    g = chat_lua.globals()
    hud_window, hud_body = g.widgets[8], g.widgets[10]
    long_msg = (
        "Missile launch at 2 o-clock, 6.4 NM, SA-3 inbound! "
        "Break right hard, drop nose, Auto-CMS dispensing chaff and flares automatically."
    )
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"300-1\n18\nwarn\nJOKER · CMS\n{long_msg}"
    g.now = 50.0
    g.callbacks.onSimulationFrame()
    assert hud_window.visible
    assert "\n" in hud_body.text
    assert all(len(line) <= 72 for line in hud_body.text.splitlines())
    assert list(hud_window.bounds.values())[3] >= 100


def test_top_hud_persistent_scrolling_log_and_status_underscore_cleanup(chat_lua: Any) -> None:
    g = chat_lua.globals()
    hud_window, hud_title, hud_body = g.widgets[8], g.widgets[9], g.widgets[10]
    status_label = g.widgets[12]

    # Status pill strips module suffixes and underscores so dxgui renders cleanly.
    g.files["test/dcsctl\\chat\\hud-status.txt"] = "ok\n● JOKER READY · FA-18C_hornet [BVR_COMBAT]"
    g.now = 60.0
    g.callbacks.onSimulationFrame()
    assert status_label.text == "● JOKER READY · FA-18C [BVR COMBAT]"

    # Persistent ttl>=120 appends rolling YOU/JOKER entries (latest at bottom), never dissolves,
    # and caps at 10 entries.
    for idx in range(1, 13):
        speaker = "YOU" if idx % 2 else "JOKER"
        g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"400-{idx}\n120\nok\n{speaker}\nMsg {idx}"
        g.now = 60.0 + idx * 0.5
        g.callbacks.onSimulationFrame()
    assert hud_window.visible
    assert hud_title.text == "JOKER"
    assert "YOU: Msg 1\n" not in hud_body.text
    assert "JOKER: Msg 2\n" not in hud_body.text
    assert "YOU: Msg 3\n" in hud_body.text
    assert hud_body.text.endswith("JOKER: Msg 12")
    # Never dissolves even 500s later
    g.now = 600.0
    g.callbacks.onSimulationFrame()
    assert hud_window.visible
    # Cleared explicitly with ttl=0
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = "400-99\n0\nok\n\n"
    g.now = 601.0
    g.callbacks.onSimulationFrame()
    assert not hud_window.visible


def test_top_hud_color_coded_multi_row_roles(chat_lua: Any) -> None:
    g = chat_lua.globals()
    # 12 dedicated single-line role-colored Static widgets live at indices 13..24 (no \n clipping).
    hud_rows = [g.widgets[i] for i in range(13, 25)]
    entries = [
        ("500-1", "thinking", "YOU", "Vector me to IP"),
        ("500-2", "ok", "JOKER · CMD", "Executed Master Arm ARM"),
        ("500-3", "ok", "JOKER · COACH", "Step 1/4: Press A/A"),
        ("500-4", "ok", "JOKER", "IP is heading 090, 20 NM."),
        ("500-5", "warn", "JOKER · CMS", "MISSILE LAUNCH 2 o'clock!"),
        ("500-6", "thinking", "JOKER · MIC LIVE", "Listening..."),
    ]
    for idx, (ident, tone, title, body) in enumerate(entries):
        g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"{ident}\n120\n{tone}\n{title}\n{body}"
        g.now = 700.0 + idx * 0.5
        g.callbacks.onSimulationFrame()
    visible_rows = [r for r in hud_rows if r.visible]
    assert len(visible_rows) == 6
    assert not g.widgets[9].visible  # redundant header hidden when color-coded rows render
    # Distinct vivid Monad HUD token colors for pilot, cmd/coach, joker, alert, info
    colors = [r.skin.skinData.states.released[1].text.color for r in visible_rows]
    assert colors[0] != colors[1]
    assert colors[1] == colors[2]
    assert colors[3] != colors[1]
    assert colors[4] != colors[1]
    assert colors[4] != colors[3]
    assert colors[5] != colors[0]
    assert visible_rows[4].skin.skinData.states.released[1].text.fontSize == 15
    assert "YOU: Vector me to IP" in visible_rows[0].text
    assert "JOKER · CMS: MISSILE LAUNCH" in visible_rows[4].text

    # [Debug] tails are stripped and long messages wrap across multiple single-line Static widgets!
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = (
        "500-7\n120\nok\nJOKER\nMaster Arm armed. [Debug] Aircraft: F-16C_50 | Module: F-16C"
    )
    g.now = 705.0
    g.callbacks.onSimulationFrame()
    latest_vis = [r for r in hud_rows if r.visible][-1]
    assert "[Debug]" not in latest_vis.text
    assert "Master Arm armed." in latest_vis.text

    huge = "word " * 120
    g.files["test/dcsctl\\chat\\hud-banner.txt"] = f"500-8\n120\nok\nJOKER\n{huge}"
    g.now = 706.0
    g.callbacks.onSimulationFrame()
    vis_after_huge = [r for r in hud_rows if r.visible]
    assert len(vis_after_huge) >= 4
    assert all("\n" not in r.text for r in vis_after_huge)
    assert vis_after_huge[-1].text.endswith("...")


def test_hud_status_heartbeat_staleness_expiry(chat_lua: Any) -> None:
    import time as _t  # noqa: PLC0415

    g = chat_lua.globals()
    status_window, status_label = g.widgets[11], g.widgets[12]

    # Fresh 3-line heartbeat shows status pill cleanly.
    g.files["test/dcsctl\\chat\\hud-status.txt"] = f"ok\n● JOKER READY · FA-18C\n{int(_t.time())}"
    g.now = 800.0
    g.callbacks.onSimulationFrame()
    assert status_window.visible
    assert status_label.text == "● JOKER READY · FA-18C"

    # Stale 3-line heartbeat (>8s old) auto-hides even if hud-status.txt still exists on disk.
    g.files["test/dcsctl\\chat\\hud-status.txt"] = "ok\n● JOKER READY · FA-18C\n1000"
    g.now = 800.5
    g.callbacks.onSimulationFrame()
    assert not status_window.visible

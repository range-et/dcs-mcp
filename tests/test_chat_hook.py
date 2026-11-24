# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual Lua 5.1 chat hook with synthetic GUI and filesystem boundaries."""

from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import hook_install, transactions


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
        lockKeyboardInput=function(keys) locked=true end,
        unlockKeyboardInput=function() locked=false end}
      local function noop() end
      local function widget(text)
        local w = {text=text or '', focused=false, visible=true}
        for _, name in ipairs({'setSkin','setDraggable','setResizable','setZOrder',
          'setMultiline','setTextWrapping','setReadOnly','setHasCursor','insertWidget'}) do
          w[name] = noop
        end
        function w:setBounds(x,y,width,height) self.bounds={x,y,width,height} end
        function w:getBounds() return unpack(self.bounds) end
        function w:getSkin() return {} end
        function w:getText() return self.text end
        function w:setText(s) self.text=s end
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
        local obj=widget(t); obj:setBounds(x,y,w,h); return obj end} end
      package.preload.EditBox = function() return {new=widget} end
      package.preload.Button = function() return {new=widget} end
      package.preload.Skin = function() return setmetatable({},
        {__index=function() return function() return {} end end}) end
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

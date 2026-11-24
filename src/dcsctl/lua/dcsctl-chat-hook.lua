-- SPDX-License-Identifier: GPL-3.0-or-later
-- Experimental, original GUI implementation. UI APIs verified against installed
-- dxgui bindings; interaction reference: https://github.com/rkusa/dcs-scratchpad
-- No cockpit commands. One bounded request at a time to the local companion.
local window, entry, transcript, send, dismiss, normalSkin
local hidden, locked, failed = true, false, false
local pending, issued, sequence, nextPoll = nil, 0, 0, 0
local api = DCS or Sim
local dir = lfs.writedir() .. 'dcsctl\\chat\\'
local requestPath, responsePath = dir .. 'native-request.txt', dir .. 'native-response.txt'
local boot = tostring(os.time()) .. '-' .. tostring(math.floor(api.getRealTime() * 1000))
local Input, Skin

local function release()
    if locked then
        api.unlockKeyboardInput(true)
        locked = false
    end
end

local function blur()
    release()
    if entry then entry:setFocused(false) end
end

local function hide()
    blur()
    hidden = true
    if window then
        window:setSkin(Skin.windowSkinChatMin())
        window:setHasCursor(false)
        for _, widget in ipairs({entry, transcript, send, dismiss}) do
            widget:setVisible(false)
        end
    end
end

local function append(text)
    local old = transcript:getText()
    transcript:setText((old .. '\n' .. text):sub(-24000))
end

local function guard(fn)
    return function(...)
        local ok, err = pcall(fn, ...)
        if not ok then
            pcall(release)
            failed = true
            pcall(hide)
            net.log('[dcsctl chat] disabled: ' .. tostring(err))
        end
    end
end

local function focus()
    if locked then return end
    local keys = Input.getDeviceKeys(Input.getKeyboardDeviceName())
    local actions = Input.getEnvTable().Actions
    -- Leave built-in multiplayer chat escape routes available.
    local keep = {}
    for _, name in ipairs({'iCommandChat', 'iCommandAllChat',
                          'iCommandFriendlyChat', 'iCommandChatShowHide'}) do
        if actions[name] then
            for _, key in ipairs(Input.getUiLayerCommandKeyboardKeys(actions[name])) do
                keep[key] = true
            end
        end
    end
    local filtered = {}
    for _, key in ipairs(keys) do
        if not keep[key] then filtered[#filtered + 1] = key end
    end
    locked = true
    api.lockKeyboardInput(filtered)
end

local function matchesFile(path, expected)
    local file = io.open(path, 'rb')
    if not file then return false end
    local actual = file:read(#expected + 1)
    file:close()
    return actual == expected
end

local function submit()
    local text = entry:getText()
    if pending then
        append('System: wait for the current reply; your draft is kept.')
        entry:setFocused(true)
        return
    end
    if not text:match('%S') then entry:setFocused(true); return end
    if #text > 4000 then append('System: message limit is 4000 UTF-8 bytes.'); return end
    sequence = sequence + 1
    local id = boot .. '-' .. tostring(sequence)
    local file = io.open(requestPath .. '.tmp', 'wb')
    if not file then append('System: cannot write local request.'); blur(); return end
    local wire = id .. '\n' .. text
    file:write(wire)
    file:close()
    -- DCS can persist a write without returning a truthy success value.
    -- Verify the closed file, including short writes, before publishing it.
    if not matchesFile(requestPath .. '.tmp', wire) then
        append('System: local write failed.'); blur(); return
    end
    os.remove(requestPath)
    os.rename(requestPath .. '.tmp', requestPath)
    if not matchesFile(requestPath, wire) then
        append('System: local request publish failed.'); blur(); return
    end
    pending, issued = id, api.getRealTime()
    append('You: ' .. text .. '\nSystem: awaiting companion/assistant...')
    entry:setText('')
    entry:setFocused(true)
end

local function create()
    Input, Skin = require('Input'), require('Skin')
    local Window, EditBox, Button = require('Window'), require('EditBox'), require('Button')
    lfs.mkdir(lfs.writedir() .. 'dcsctl')
    lfs.mkdir(dir)
    window = Window.new(40, 160, 440, 300, 'Joker 2')
    window.onClose = guard(hide)
    window:setSkin(Skin.windowSkin())
    normalSkin = window:getSkin()
    window:setDraggable(true)
    window:setResizable(false)
    window:setZOrder(112)
    transcript = EditBox.new('Joker 2 | Esc returns flight controls. Simulation keeps running.')
    transcript:setSkin(Skin.editBoxNew())
    transcript:setBounds(8, 8, 420, 200)
    transcript:setMultiline(true)
    transcript:setTextWrapping(true)
    transcript:setReadOnly(true)
    entry = EditBox.new('')
    entry:setSkin(Skin.editBoxNew())
    entry:setBounds(8, 216, 420, 28)
    entry:setMultiline(false)
    send, dismiss = Button.new('Send'), Button.new('Hide (Esc)')
    send:setSkin(Skin.buttonSkinAwacs())
    dismiss:setSkin(Skin.buttonSkinAwacs())
    send:setBounds(8, 252, 100, 26)
    dismiss:setBounds(316, 252, 112, 26)
    for _, widget in ipairs({transcript, entry, send, dismiss}) do window:insertWidget(widget) end
    entry:addFocusCallback(guard(function(self)
        if self:getFocused() then focus() else release() end
    end))
    entry:addKeyDownCallback(guard(function(_, key)
        if key == 'escape' then hide()
        elseif key == 'return' then submit() end
    end))
    send:addMouseUpCallback(guard(submit))
    dismiss:addMouseUpCallback(guard(hide))
    local shortcut = 'Ctrl+Alt+J'
    local config = io.open(dir .. 'hotkey.txt', 'rb')
    if config then
        local value = (config:read(100) or ''):match('^%s*(.-)%s*$')
        config:close()
        if #value > 0 and #value < 100 and value:match('^[%w%+%-]+$') then shortcut = value end
    end
    window:addHotKeyCallback(shortcut, guard(function()
        if failed then return end
        if not hidden then hide(); return end
        hidden = false
        window:setSkin(normalSkin)
        window:setHasCursor(true)
        for _, widget in ipairs({entry, transcript, send, dismiss}) do widget:setVisible(true) end
        entry:setFocused(true)
    end))
    require('dxgui').AddMouseCallback('down', guard(function(x, y)
        if hidden then return end
        local wx, wy, ww, wh = window:getBounds()
        if x < wx or x > wx + ww or y < wy or y > wy + wh then blur() end
    end))
    window:setVisible(true)
    hide()
    net.log('[dcsctl chat] ready; shortcut=' .. shortcut)
end

local callbacks = {}
callbacks.onSimulationFrame = guard(function()
    if failed then return end
    if not window then create() end
    local now = api.getRealTime()
    if now < nextPoll then return end
    nextPoll = now + 0.25
    if not pending then return end
    local file = io.open(responsePath, 'rb')
    if file then
        local wire = file:read(12066) or ''
        file:close()
        os.remove(responsePath)
        local id, text = wire:match('^([%d%-]+)\n(.*)$')
        if id == pending and #id <= 64 and #text <= 12000 then
            append('Assistant: ' .. text)
            pending = nil
        end
    end
    if pending and now - issued > 180 then
        append('System: reply timed out; command outcome unknown. Check the cockpit before retrying.')
        pending = nil
        os.remove(requestPath)
    end
end)
callbacks.onSimulationStop = guard(function()
    hide()
    pending = nil
    os.remove(requestPath)
    os.remove(responsePath)
end)
api.setUserCallbacks(callbacks)

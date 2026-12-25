-- BEGIN GENERATED MONAD (scripts/generate_ui_tokens.py)
local strata = {
  ['strata-bg'] = '0x0F1113ff',
  ['strata-layer-01'] = '0x171A1Eff',
  ['strata-text-primary'] = '0xEEF2F6ff',
  ['strata-text-secondary'] = '0xB6BFCCff',
  ['strata-info'] = '0x2B9ED1ff',
  ['strata-success'] = '0x6EAD45ff',
  ['strata-warning'] = '0xD7A12Aff',
}
-- END GENERATED MONAD
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Experimental, original GUI implementation. UI APIs verified against installed
-- dxgui bindings; interaction reference: https://github.com/rkusa/dcs-scratchpad
-- No cockpit commands. One bounded request at a time to the local companion.
local window, entry, transcript, send, dismiss, normalSkin
local focusStatus, typingSkin, flightSkin, completionHint
local hudWindow, hudTitle, hudBody, hudSkins, hudBodySkin
local completionText, completionId, completionChoice = '', '', ''
local completionSequence = 0
local hidden, locked, failed = true, false, false
local pending, issued, sequence, nextPoll = nil, 0, 0, 0
local hudSeen, hudExpires = '', 0
local api = DCS or Sim
local dir = lfs.writedir() .. 'dcsctl\\chat\\'
local requestPath, responsePath = dir .. 'native-request.txt', dir .. 'native-response.txt'
local hudPath = dir .. 'hud-banner.txt'
local boot = tostring(os.time()) .. '-' .. tostring(math.floor(api.getRealTime() * 1000))
local Input, Skin

local function showFocus()
    if not focusStatus then return end
    focusStatus:setText(locked and 'TYPING | Flight keys blocked | Esc to fly'
                              or 'FLIGHT KEYS ACTIVE | Click the box to type')
    focusStatus:setSkin(locked and typingSkin or flightSkin)
end

local function release()
    if locked then
        api.unlockKeyboardInput(true)
        locked = false
    end
    showFocus()
end

local function blur()
    release()
    if entry then entry:setFocused(false) end
end

local function hideHud()
    hudExpires = 0
    if hudWindow then hudWindow:setVisible(false) end
    if hudTitle then hudTitle:setVisible(false) end
    if hudBody then hudBody:setVisible(false) end
end

local function truncateUtf8(str, maxBytes)
    if #str <= maxBytes then return str end
    local nextByte = str:byte(maxBytes + 1)
    if not nextByte or nextByte < 128 or nextByte >= 192 then
        return str:sub(1, maxBytes)
    end
    local i = maxBytes
    while i > 0 and str:byte(i) >= 128 and str:byte(i) < 192 do
        i = i - 1
    end
    return i > 1 and str:sub(1, i - 1) or ''
end

local function inferHudTone(text)
    local s = text or ''
    while true do
        local stripped = s:gsub('^%s+', ''):gsub('^\194\160+', ''):gsub('^\239\187\191+', '')
        if stripped == s then break end
        s = stripped
    end
    local low = s:lower()
    local errPrefixes = {
        'unavailable:', 'blocked:', 'command not confirmed:',
        'openrouter', 'language model unavailable',
    }
    for _, prefix in ipairs(errPrefixes) do
        if low:sub(1, #prefix) == prefix then return 'error' end
    end
    local warnTerms = {
        'cancelled', 'no matching', 'not configured', 'unavailable',
        'expired', 'timed out', 'did not accept', 'no speech',
    }
    for _, term in ipairs(warnTerms) do
        if low:find(term, 1, true) then return 'warn' end
    end
    return 'ok'
end

local function showHud(tone, title, body, ttl)
    if not hudWindow or not hudTitle or not hudBody then return end
    local skin = hudSkins and (hudSkins[tone] or hudSkins.ok)
    if skin then hudTitle:setSkin(skin) end
    local cleanTitle = (title and #title > 0) and title:gsub('[\r\n]+', ' ') or 'JOKER'
    local cleanBody = (body or ''):gsub('[\r\n]+', ' ')
    if #cleanBody > 108 then cleanBody = truncateUtf8(cleanBody, 105):gsub('%s+$', '') .. '...' end
    hudTitle:setText(truncateUtf8(cleanTitle, 80))
    hudBody:setText(cleanBody)
    hudTitle:setVisible(true)
    hudBody:setVisible(true)
    hudWindow:setVisible(true)
    hudExpires = api.getRealTime() + math.max(1, math.min(30, ttl or 8))
end

local function pollHud(now)
    if hudExpires > 0 and now >= hudExpires then hideHud() end
    local file = io.open(hudPath, 'rb')
    if not file then return false end
    local wire = file:read(600) or ''
    file:close()
    local id, ttlStr, tone, title, body = wire:match('^([%d%-]+)\n(%d+)\n([a-z]+)\n([^\n]*)\n(.*)$')
    if not id or id == hudSeen then return false end
    hudSeen = id
    local ttl = tonumber(ttlStr) or 0
    if ttl <= 0 then hideHud(); return true end
    showHud(tone, title, body, ttl)
    return true
end

local function hide()
    blur()
    hidden = true
    if window then
        window:setSkin(Skin.windowSkinChatMin())
        window:setHasCursor(false)
        for _, widget in ipairs({entry, transcript, send, dismiss, focusStatus, completionHint}) do
            widget:setVisible(false)
        end
    end
end

local function complete()
    if hidden then return end
    local text = entry:getText()
    if text ~= completionText then
        completionText, completionChoice = text, ''
        completionHint:setText('')
        completionSequence = completionSequence + 1
        completionId = boot .. '-' .. tostring(completionSequence)
        local file = io.open(dir .. 'complete-request.tmp', 'wb')
        if file then
            file:write(completionId .. '\n' .. text:sub(1,4000))
            file:close()
            os.remove(dir .. 'complete-request.txt')
            os.rename(dir .. 'complete-request.tmp', dir .. 'complete-request.txt')
        end
    end
    local file = io.open(dir .. 'complete-response.txt', 'rb')
    if not file then return end
    local response = file:read(4096) or ''
    file:close()
    local id, choice = response:match('^([%d%-]+)\n([^\n]*)')
    if id == completionId and choice and #choice > #text
            and choice:sub(1,#text) == text:lower() then
        completionChoice = choice
        completionHint:setText(choice .. '  [Tab]')
    end
end

local function scrollToLatest()
    -- Use GUI character/line counts, not Lua byte offsets (UTF-8 and wrapping).
    local line = math.max(0, transcript:getLineCount() - 1)
    local column = transcript:getLineTextLength(line)
    transcript:setSelectionNew(line, column, line, column)
end

local function append(text)
    local old = transcript:getText()
    transcript:setText((old .. '\n' .. text):sub(-24000))
    scrollToLatest()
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
    -- Capture every keyboard key, including keys shared with UI chat bindings.
    -- Escape and the panel shortcut remain handled by the GUI callbacks.
    locked = true
    api.lockKeyboardInput(keys)
    showFocus()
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
    local Static = require('Static')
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
    transcript:setBounds(8, 8, 420, 150)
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
    focusStatus = Static.new('')
    focusStatus:setBounds(8, 188, 420, 22)
    typingSkin, flightSkin = Skin.staticSkin(), Skin.staticSkin()
    local typing = typingSkin.skinData.states.released[1]
    typing.text.color = strata['strata-warning']
    typing.bkg = {center_center = strata['strata-layer-01']}
    local flight = flightSkin.skinData.states.released[1]
    flight.text.color = strata['strata-text-secondary']
    flight.bkg = {center_center = strata['strata-bg']}
    completionHint = Static.new('')
    completionHint:setBounds(8, 162, 420, 22)
    local completionSkin = Skin.staticSkin()
    completionSkin.skinData.states.released[1].text.color = strata['strata-text-secondary']
    completionHint:setSkin(completionSkin)
    showFocus()
    for _, widget in ipairs({transcript, entry, send, dismiss, focusStatus, completionHint}) do
        window:insertWidget(widget)
    end
    entry:addFocusCallback(guard(function(self)
        if self:getFocused() then focus() else release() end
    end))
    entry:addKeyDownCallback(guard(function(_, key)
        if key == 'escape' then hide()
        elseif key == 'tab' and completionChoice ~= '' and entry:getText() == completionText then
            entry:setText(completionChoice)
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
        for _, widget in ipairs({entry, transcript, send, dismiss, focusStatus, completionHint}) do
            widget:setVisible(true)
        end
        scrollToLatest()
        entry:setFocused(true)
    end))
    local dxgui = require('dxgui')
    local sw = 1920
    if dxgui and type(dxgui.GetScreenSize) == 'function' then
        local ok, w = pcall(dxgui.GetScreenSize)
        if ok and type(w) == 'number' and w >= 800 then sw = w end
    end
    local hudW, hudH = 920, 84
    local hudX = math.max(20, math.floor((sw - hudW) / 2))
    hudWindow = Window.new(hudX, 16, hudW, hudH, '')
    hudWindow:setSkin(Skin.windowSkinChatMin())
    hudWindow:setDraggable(false)
    hudWindow:setResizable(false)
    hudWindow:setHasCursor(false)
    hudWindow:setZOrder(111)
    hudTitle = Static.new('')
    hudTitle:setBounds(14, 8, hudW - 28, 26)
    hudBody = Static.new('')
    hudBody:setBounds(14, 36, hudW - 28, 40)
    hudSkins = {}
    local toneColors = {
        listening = strata['strata-warning'],
        thinking = strata['strata-info'],
        ok = strata['strata-success'],
        warn = strata['strata-warning'],
        error = strata['strata-warning'],
    }
    local hudBg = strata['strata-bg']:gsub('ff$', 'dd')
    for tone, color in pairs(toneColors) do
        local s = Skin.staticSkin()
        local st = s.skinData.states.released[1]
        st.text.color = color
        st.text.fontSize = 16
        st.bkg = {center_center = hudBg}
        hudSkins[tone] = s
    end
    hudBodySkin = Skin.staticSkin()
    local bst = hudBodySkin.skinData.states.released[1]
    bst.text.color = strata['strata-text-primary']
    bst.text.fontSize = 15
    bst.bkg = {center_center = hudBg}
    hudTitle:setSkin(hudSkins.ok)
    hudBody:setSkin(hudBodySkin)
    hudWindow:insertWidget(hudTitle)
    hudWindow:insertWidget(hudBody)
    hideHud()
    dxgui.AddMouseCallback('down', guard(function(x, y)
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
    complete()
    pollHud(now)
    if not pending then return end
    local file = io.open(responsePath, 'rb')
    if file then
        local wire = file:read(12066) or ''
        file:close()
        os.remove(responsePath)
        local id, text = wire:match('^([%d%-]+)\n(.*)$')
        if id == pending and #id <= 64 and #text <= 12000 then
            append('Assistant: ' .. text)
            if hidden and hudSeen ~= id then showHud(inferHudTone(text), 'JOKER', truncateUtf8(text, 220), 8) end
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
    hideHud()
    hudSeen = ''
    pending = nil
    os.remove(requestPath)
    os.remove(responsePath)
    os.remove(hudPath)
end)
api.setUserCallbacks(callbacks)

-- BEGIN GENERATED MONAD (scripts/generate_ui_tokens.py)
local strata = {
  ['strata-bg'] = '0x0D0D0Cff',
  ['strata-layer-01'] = '0x151514ff',
  ['strata-text-primary'] = '0xF2F0E8ff',
  ['strata-text-secondary'] = '0xA6A49Dff',
  ['strata-info'] = '0x3586E8ff',
  ['strata-info-text'] = '0x3586E8ff',
  ['strata-success'] = '0x2FA35Eff',
  ['strata-success-text'] = '0x2FA35Eff',
  ['strata-warning'] = '0xE0A419ff',
  ['strata-warning-text'] = '0xE0A419ff',
  ['strata-error-text'] = '0xFF5263ff',
  ['strata-end-text'] = '0x9B6BE0ff',
}
-- END GENERATED MONAD
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Experimental, original GUI implementation. UI APIs verified against installed
-- dxgui bindings; interaction reference: https://github.com/rkusa/dcs-scratchpad
-- No cockpit commands. One bounded request at a time to the local companion.
local window, entry, transcript, send, dismiss, normalSkin
local focusStatus, typingSkin, flightSkin, completionHint
local hudWindow, hudTitle, hudBody, hudSkins, hudBodySkin, hudRows, hudRowSkins
local statusWindow, statusLabel, statusSeen
local completionText, completionId, completionChoice = '', '', ''
local completionSequence = 0
local hidden, locked, failed = true, false, false
local pending, issued, sequence, nextPoll = nil, 0, 0, 0
local hudSeen, hudExpires = '', 0
local hudHistorySeen = {}
local hudLines, hudEntries = {}, {}
local api = DCS or Sim
local dir = lfs.writedir() .. 'dcsctl\\chat\\'
local requestPath, responsePath = dir .. 'native-request.txt', dir .. 'native-response.txt'
local hudPath = dir .. 'hud-banner.txt'
local hudHistoryPath = dir .. 'hud-history.txt'
local statusPath = dir .. 'hud-status.txt'
local hudW, hudX = 920, 20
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

local function setWidgetsVisible(list, vis)
    if not list then return end
    for _, w in ipairs(list) do
        if w then w:setVisible(vis) end
    end
end

local function hideHud()
    hudExpires = 0
    hudLines = {}
    hudEntries = {}
    hudHistorySeen = {}
    setWidgetsVisible({hudWindow, hudTitle, hudBody}, false)
    setWidgetsVisible(hudRows, false)
end

local function scrollHudToLatest()
    if not hudBody or not hudBody.getLineCount
            or not hudBody.getLineTextLength or not hudBody.setSelectionNew then return end
    local line = math.max(0, hudBody:getLineCount() - 1)
    local column = hudBody:getLineTextLength(line)
    hudBody:setSelectionNew(line, column, line, column)
end

local function hideStatus()
    setWidgetsVisible({statusWindow, statusLabel}, false)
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
    local low = (text or ''):gsub('^%s+', ''):lower()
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
        'repeat call required',
    }
    for _, term in ipairs(warnTerms) do
        if low:find(term, 1, true) then return 'warn' end
    end
    return 'ok'
end

local function wrapHudText(text, maxCols, maxLines)
    local out, cur = {}, ''
    local truncated = false
    local function pushWord(w)
        if #cur == 0 then
            cur = w
        elseif #cur + 1 + #w <= maxCols then
            cur = cur .. ' ' .. w
        else
            out[#out + 1] = cur
            if #out >= maxLines then
                truncated = true
                cur = ''
                return false
            end
            cur = w
        end
        return true
    end
    for word in text:gmatch('%S+') do
        local rem = word
        while #rem > maxCols do
            local chunk = truncateUtf8(rem, maxCols)
            if #chunk == 0 then chunk = rem:sub(1, 1) end
            if not pushWord(chunk) then rem = ''; break end
            rem = rem:sub(#chunk + 1)
        end
        if truncated then break end
        if #rem > 0 and not pushWord(rem) then break end
    end
    if #cur > 0 then
        if #out < maxLines then
            out[#out + 1] = cur
        else
            truncated = true
        end
    end
    if #out == 0 then return '', 1, {''} end
    if truncated then
        local last = out[#out]
        if #last + 3 > maxCols then
            last = truncateUtf8(last, math.max(1, maxCols - 3)):gsub('%s+$', '')
        end
        out[#out] = last .. '...'
    end
    return table.concat(out, '\n'), #out, out
end

local function classifyHudRole(tone, title, body)
    local tLow = (title or ''):lower()
    local bLow = (body or ''):lower()
    if tone == 'error'
            or tLow:find('cms', 1, true) or tLow:find('alert', 1, true)
            or tLow:find('block', 1, true) or tLow:find('warn', 1, true)
            or bLow:find('missile launch', 1, true) or bLow:find('spiked', 1, true) then
        return 'alert'
    end
    if tLow == 'you' or tLow == 'pilot' or tLow:find('heard', 1, true)
            or tLow:find('voice', 1, true) or tLow == 'mic' then
        return 'pilot'
    end
    if tLow:find('cmd', 1, true) or tLow:find('exec', 1, true)
            or tLow:find('coach', 1, true) or tLow:find('box', 1, true)
            or bLow:find('[cmd]', 1, true) or bLow:find('boxed ', 1, true) then
        return 'cmd'
    end
    if tone == 'thinking' or tone == 'listening' then return 'info' end
    if tone == 'warn' then return 'alert' end
    return 'joker'
end

local function renderPersistentHud()
    if not hudWindow or not hudTitle or not hudBody or #hudEntries == 0 then
        hideHud()
        return
    end
    hudBody:setText(table.concat(hudLines, '\n'))
    scrollHudToLatest()
    if hudRows and #hudRows > 0 then
        hudTitle:setVisible(false)
        hudBody:setVisible(false)
        local y, rIdx = 6, 1
        for eIdx = 1, #hudEntries do
            local item = hudEntries[eIdx]
            local rskin = hudRowSkins and (hudRowSkins[item.role] or hudRowSkins.joker)
            local lines = item.lineList or {item.text}
            for lIdx = 1, #lines do
                if rIdx > #hudRows then break end
                local w = hudRows[rIdx]
                if rskin then w:setSkin(rskin) end
                w:setBounds(14, y, hudW - 28, 21)
                w:setText(lines[lIdx])
                w:setVisible(true)
                y = y + 21
                rIdx = rIdx + 1
            end
            y = y + 3
        end
        for idx = rIdx, #hudRows do hudRows[idx]:setVisible(false) end
        hudWindow:setBounds(hudX, 46, hudW, math.max(36, y + 4))
        hudWindow:setVisible(true)
        hudExpires = 0
        return
    end
    local bodyH = 156
    hudWindow:setBounds(hudX, 46, hudW, 38 + bodyH)
    hudTitle:setBounds(14, 6, hudW - 28, 24)
    hudBody:setBounds(14, 32, hudW - 28, bodyH)
    hudTitle:setVisible(true)
    hudBody:setVisible(true)
    hudWindow:setVisible(true)
    hudExpires = 0
end

local function showHud(tone, title, body, ttl)
    if not hudWindow or not hudTitle or not hudBody then return end
    local skin = hudSkins and (hudSkins[tone] or hudSkins.ok)
    if skin then hudTitle:setSkin(skin) end
    local cleanTitle = (title and #title > 0) and title:gsub('[\r\n]+', ' ') or 'JOKER'
    local rawBody = (body or ''):gsub('%s*%[Debug%].*$', '')
    local cleanBody = rawBody:gsub('[\r\n]+', ' '):gsub('%s+', ' '):match('^%s*(.-)%s*$') or ''
    if #cleanBody > 480 then cleanBody = truncateUtf8(cleanBody, 477):gsub('%s+$', '') .. '...' end
    local persist = (ttl or 18) >= 120
    local role = classifyHudRole(tone, cleanTitle, cleanBody)
    local rowCols = math.max(82, math.floor((hudW - 36) / 9.2))
    if persist then
        local wrapped = wrapHudText(cleanBody, rowCols, 5)
        hudLines[#hudLines + 1] = cleanTitle .. ': ' .. wrapped
        while #hudLines > 10 do table.remove(hudLines, 1) end
        local rowText, rowLineCount, rowLineList = wrapHudText(cleanTitle .. ': ' .. cleanBody, rowCols, 4)
        hudEntries[#hudEntries + 1] = {role = role, text = rowText, lines = rowLineCount, lineList = rowLineList}
        while #hudEntries > 6 do table.remove(hudEntries, 1) end
        local totalLines = 0
        for _, e in ipairs(hudEntries) do totalLines = totalLines + e.lines end
        while #hudEntries > 1 and totalLines > 12 do
            totalLines = totalLines - hudEntries[1].lines
            table.remove(hudEntries, 1)
        end
        hudTitle:setText(truncateUtf8(cleanTitle, 80))
        renderPersistentHud()
        return
    end
    setWidgetsVisible(hudRows, false)
    local wrapped, lines = wrapHudText(cleanBody, 72, 6)
    local bodyH = 24 * lines + 16
    local totalH = 38 + bodyH
    hudWindow:setBounds(hudX, 46, hudW, totalH)
    hudTitle:setBounds(14, 6, hudW - 28, 24)
    hudBody:setBounds(14, 32, hudW - 28, bodyH)
    hudTitle:setText(truncateUtf8(cleanTitle, 80))
    hudBody:setText(wrapped)
    scrollHudToLatest()
    hudTitle:setVisible(true)
    hudBody:setVisible(true)
    hudWindow:setVisible(true)
    hudExpires = api.getRealTime() + math.max(1, math.min(119, ttl or 18))
end

local function pollStatus()
    if not statusWindow or not statusLabel then return end
    local file = io.open(statusPath, 'rb')
    if not file then
        if statusSeen ~= nil then hideStatus(); statusSeen = nil end
        return
    end
    local wire = file:read(256) or ''
    file:close()
    local tone, text, tsStr = wire:match('^([a-z]+)\n([^\r\n]+)\n?(%d*)')
    if not tone or not text or #text == 0 then
        hideStatus()
        statusSeen = wire
        return
    end
    local ts = tonumber(tsStr)
    if ts and os and os.time and (os.time() - ts) > 8 then
        hideStatus()
        statusSeen = nil
        return
    end
    local visualKey = tone .. '\n' .. text
    if visualKey == statusSeen then return end
    statusSeen = visualKey
    local skin = hudSkins and (hudSkins[tone] or hudSkins.ok)
    if skin then statusLabel:setSkin(skin) end
    local displayText = text:gsub('_hornet', ''):gsub('_50', ''):gsub('_', ' ')
    statusLabel:setText(truncateUtf8(displayText, 116))
    statusLabel:setVisible(true)
    statusWindow:setVisible(true)
end

local function pollHudHistory()
    local hfile = io.open(hudHistoryPath, 'rb')
    if not hfile then return false end
    local hraw = hfile:read(8192) or ''
    hfile:close()
    local changed = false
    for line in hraw:gmatch('[^\r\n]+') do
        local eid, etone, etitle, ebody = line:match('^([^\t]+)\t([^\t]+)\t([^\t]*)\t(.+)$')
        if eid and not hudHistorySeen[eid] then
            hudHistorySeen[eid] = true
            showHud(etone, etitle, ebody, 120)
            changed = true
        end
    end
    return changed
end

local function pollHud(now)
    pollStatus()
    if hudExpires > 0 and now >= hudExpires then
        if #hudEntries > 0 then renderPersistentHud() else hideHud() end
    end
    local histChanged = pollHudHistory()
    local file = io.open(hudPath, 'rb')
    if not file then return histChanged end
    local wire = file:read(2560) or ''
    file:close()
    local id, ttlStr, tone, title, body = wire:match('^([%d%-]+)\n(%d+)\n([a-z]+)\n([^\n]*)\n(.*)$')
    if not id or id == hudSeen then return histChanged end
    hudSeen = id
    local ttl = tonumber(ttlStr) or 0
    if ttl <= 0 then hideHud(); return true end
    if ttl >= 120 and hudHistorySeen[id] then return true end
    if ttl >= 120 then hudHistorySeen[id] = true end
    showHud(tone, title, body, ttl)
    return true
end

local function hide()
    blur()
    hidden = true
    if window then
        window:setSkin(Skin.windowSkinChatMin())
        window:setHasCursor(false)
        setWidgetsVisible({entry, transcript, send, dismiss, focusStatus, completionHint}, false)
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
        setWidgetsVisible({entry, transcript, send, dismiss, focusStatus, completionHint}, true)
        scrollToLatest()
        entry:setFocused(true)
    end))
    local dxgui = require('dxgui')
    local sw = 1920
    if dxgui and type(dxgui.GetScreenSize) == 'function' then
        local ok, w = pcall(dxgui.GetScreenSize)
        if ok and type(w) == 'number' and w >= 800 then sw = w end
    end
    hudW = (sw >= 2400) and math.min(1120, sw - 80) or math.min(920, sw - 80)
    hudX = math.max(20, math.floor((sw - hudW) / 2))
    hudWindow = Window.new(hudX, 46, hudW, 84, '')
    hudWindow:setSkin(Skin.windowSkinChatMin())
    hudWindow:setDraggable(false)
    hudWindow:setResizable(false)
    hudWindow:setHasCursor(false)
    hudWindow:setZOrder(111)
    hudTitle = Static.new('')
    hudTitle:setBounds(14, 6, hudW - 28, 24)
    hudBody = EditBox.new('')
    hudBody:setBounds(14, 32, hudW - 28, 44)
    hudBody:setMultiline(true)
    hudBody:setTextWrapping(true)
    hudBody:setReadOnly(true)
    local statusW = (sw >= 2400) and math.min(720, sw - 80) or math.min(560, sw - 80)
    local statusX = math.max(20, math.floor((sw - statusW) / 2))
    statusWindow = Window.new(statusX, 12, statusW, 28, '')
    statusWindow:setSkin(Skin.windowSkinChatMin())
    statusWindow:setDraggable(false)
    statusWindow:setResizable(false)
    statusWindow:setHasCursor(false)
    statusWindow:setZOrder(111)
    statusLabel = Static.new('')
    statusLabel:setBounds(10, 2, statusW - 20, 24)
    statusWindow:insertWidget(statusLabel)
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
        st.text.horzAlign = {type = 'min'}
        st.bkg = {center_center = hudBg}
        hudSkins[tone] = s
    end
    hudBodySkin = Skin.editBoxNew()
    local bst = hudBodySkin.skinData and hudBodySkin.skinData.states
        and hudBodySkin.skinData.states.released and hudBodySkin.skinData.states.released[1]
    if bst and bst.text then
        bst.text.color = strata['strata-text-primary']
        bst.text.fontSize = 14
        bst.text.lineHeight = 1.15
        bst.text.horzAlign = {type = 'min'}
        bst.text.vertAlign = {type = 'min'}
        bst.bkg = {center_center = hudBg}
    end
    hudTitle:setSkin(hudSkins.ok)
    hudBody:setSkin(hudBodySkin)
    statusLabel:setSkin(hudSkins.ok)
    hudWindow:insertWidget(hudTitle)
    hudWindow:insertWidget(hudBody)
    hudRowSkins = {}
    local rowColors = {
        pilot = strata['strata-info-text'],
        cmd = strata['strata-warning-text'],
        joker = strata['strata-success-text'],
        alert = strata['strata-error-text'],
        info = strata['strata-end-text'],
    }
    for role, color in pairs(rowColors) do
        local rs = Skin.staticSkin()
        local rst = rs.skinData and rs.skinData.states
            and rs.skinData.states.released and rs.skinData.states.released[1]
        if rst and rst.text then
            rst.text.color = color
            rst.text.fontSize = (role == 'alert') and 15 or 14
            rst.text.lineHeight = 1.12
            rst.text.horzAlign = {type = 'min'}
            rst.text.vertAlign = {type = 'min'}
            rst.bkg = {center_center = (role == 'alert') and strata['strata-layer-01'] or hudBg}
        end
        hudRowSkins[role] = rs
    end
    hudRows = {}
    for idx = 1, 12 do
        local rw = Static.new('')
        rw:setBounds(14, 6 + (idx - 1) * 21, hudW - 28, 21)
        rw:setSkin(hudRowSkins.joker)
        rw:setVisible(false)
        hudWindow:insertWidget(rw)
        hudRows[idx] = rw
    end
    hideHud()
    hideStatus()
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
            if hidden and hudSeen ~= id then showHud(inferHudTone(text), 'JOKER', truncateUtf8(text, 480), 18) end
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
    hideStatus()
    hudSeen = ''
    statusSeen = nil
    pending = nil
    os.remove(requestPath)
    os.remove(responsePath)
    os.remove(hudPath)
    os.remove(hudHistoryPath)
    os.remove(statusPath)
end)
api.setUserCallbacks(callbacks)

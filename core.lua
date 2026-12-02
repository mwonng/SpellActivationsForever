-- SpellActivationsForever: lights up the action buttons of reactive abilities, the way the game's own
-- spell alerts do, for WoW Forever. Written from scratch for this client, where addons cannot read the
-- combat log; the idea is the one ClassicSpellActivations (d87) implements on Classic Era.
local ADDON, ns = ...

local f = CreateFrame("Frame")
ns.frame = f

local DEFAULTS = {
    mode = "usable",   -- "usable": the server's usable flag; "events": UNIT_COMBAT windows and checks; "both": either
    noPower = false,   -- also glow when the only thing missing is rage/mana/energy
    debug = false,
    spells = {},       -- [key] = false to disable an ability
}
local db

local tracked = {}  -- definitions of the abilities the player knows, in class order
local byName = {}   -- localized spell name -> definition
local sources = {}  -- key -> { usable = bool, window = expiry time, aura = bool, health = bool, creature = bool }
local state = {}    -- key -> true while the ability glows
local forced = nil  -- expiry time of /saf test

local GetTime = GetTime
local issecretvalue = issecretvalue or function() return false end

local function Plain(v)
    if v == nil or issecretvalue(v) then return nil end
    return v
end

local function Debug(...)
    if db and db.debug then print("|cff7fd5ffSAF|r", ...) end
end

local function Describe(v)
    if v == nil then return "none" end
    if issecretvalue(v) then return "hidden" end
    return tostring(v)
end

---------------------------------------------------------------------------
-- Spell resolution
---------------------------------------------------------------------------
local function SpellName(id)
    if C_Spell and C_Spell.GetSpellName then return C_Spell.GetSpellName(id) end
    if GetSpellInfo then return (GetSpellInfo(id)) end
end

-- The known spell's ID (the highest rank listed first wins), true when only the name is known, else false
local function SpellKnown(def)
    for _, id in ipairs(def.ids) do
        if IsPlayerSpell and IsPlayerSpell(id) then return id end
    end
    -- the IDs may differ in this client: a lookup by name finds the spell when it is in the spell book
    if C_Spell and C_Spell.GetSpellInfo then
        local info = C_Spell.GetSpellInfo(def.localName)
        if info then return Plain(info.spellID) or true end
    end
    return false
end

local function Resolve()
    local _, class = UnitClass("player")
    wipe(tracked)
    wipe(byName)
    for _, def in ipairs(ns.SPELLS[class] or {}) do
        local name
        for _, id in ipairs(def.ids) do
            name = SpellName(id)
            if name and name ~= "" then break end
        end
        def.localName = name or def.name
        local id = SpellKnown(def)
        def.known = id and true or false
        def.spellID = type(id) == "number" and id or nil
        if def.known then
            tracked[#tracked + 1] = def
            byName[def.localName] = def
            sources[def.key] = sources[def.key] or {}
        end
    end
end

local function Enabled(def)
    return db.spells[def.key] ~= false
end

---------------------------------------------------------------------------
-- Activation state
---------------------------------------------------------------------------
local function EventsActive(s)
    if s.window and s.window > GetTime() then return true end
    return s.aura or s.health or s.creature or false
end

local function IsActive(def)
    if not Enabled(def) then return false end
    if forced and forced > GetTime() then return true end
    local s = sources[def.key]
    if not s then return false end
    if s.cooldown then return false end
    if s.cast and s.cast > GetTime() then return false end -- the ability's own cooldown, counted from its cast
    local hasEvents = def.window or def.health or def.aura or def.creature
    if not def.usable then return EventsActive(s) end
    if not hasEvents then return s.usable or false end
    if db.mode == "events" then return EventsActive(s) end
    if db.mode == "both" then return (s.usable or false) or EventsActive(s) end
    return s.usable or false
end

local RefreshButtons -- forward

-- The buttons are redrawn when the glow state changes, and also when the ability's own cooldown starts or
-- ends while the state stays off: the Cooldown Manager item's game glow is hidden and shown on that alone
-- (a dark ability cast while the game's glow was on had kept it, nothing redrew the item: 2026-12-03)
local onCooldown = {}  -- [key] = OnOwnCooldown at the last evaluation
local OnOwnCooldown    -- forward (Buttons section)
local function Evaluate(def)
    local new = IsActive(def)
    local cooling = OnOwnCooldown(def.key)
    local changed = state[def.key] ~= new
    if not changed and onCooldown[def.key] == cooling then return end
    onCooldown[def.key] = cooling
    if changed then
        state[def.key] = new
        local s = sources[def.key] or {}
        Debug(def.localName, new and "on" or "off",
            "usable=" .. tostring(s.usable), "window=" .. tostring(s.window ~= nil and s.window > GetTime()),
            "aura=" .. tostring(s.aura), "health=" .. tostring(s.health), "creature=" .. tostring(s.creature),
            "cooldown=" .. tostring(s.cooldown), "cast=" .. tostring(s.cast ~= nil and s.cast > GetTime()))
    end
    RefreshButtons()
end

local function EvaluateAll()
    for _, def in ipairs(tracked) do Evaluate(def) end
end

---------------------------------------------------------------------------
-- Sources
---------------------------------------------------------------------------
local function CheckUsable()
    for _, def in ipairs(tracked) do
        if def.usable then
            local usable, noPower
            if C_Spell and C_Spell.IsSpellUsable then
                usable, noPower = C_Spell.IsSpellUsable(def.localName)
            elseif IsUsableSpell then
                usable, noPower = IsUsableSpell(def.localName)
            end
            usable, noPower = Plain(usable), Plain(noPower)
            sources[def.key].usable = (usable == true) or (db.noPower and noPower == true) or false
            Evaluate(def)
        end
    end
end

local function OpenWindow(def, duration)
    local s = sources[def.key]
    s.window = GetTime() + duration
    Evaluate(def)
    C_Timer.After(duration + 0.05, function() Evaluate(def) end)
end

local function CloseWindow(def)
    local s = sources[def.key]
    if s and s.window then
        s.window = nil
        Evaluate(def)
    end
end

-- UNIT_COMBAT: unit, event ("DODGE", "PARRY", "BLOCK", "WOUND", ...), flagText, amount, school
local function OnUnitCombat(unit, event, flagText)
    event, flagText = Plain(event), Plain(flagText)
    if not event then return end
    if event == "WOUND" and flagText and flagText:find("BLOCK") then event = "BLOCK" end
    for _, def in ipairs(tracked) do
        local w = def.window
        if w and w.unit == unit and w.events[event] then
            Debug("UNIT_COMBAT", unit, event, "->", def.localName)
            OpenWindow(def, w.duration)
        end
    end
end

-- The cast GUID carries the spell ID ("Cast-3-4479-0-7-11601-000197DD84": the fifth number); it stands in
-- when the spellID argument is hidden
local function CastSpellID(castGUID, spellID)
    spellID = Plain(spellID)
    if spellID then return spellID end
    castGUID = Plain(castGUID)
    if type(castGUID) == "string" then
        local id = castGUID:match("^Cast%-%d+%-%d+%-%d+%-%d+%-(%d+)%-")
        return id and tonumber(id) or nil
    end
end

local function DefForSpell(spellID)
    local name = SpellName(spellID)
    local def = name and byName[name]
    if def then return def end
    for _, d in ipairs(tracked) do
        for _, id in ipairs(d.ids) do
            if id == spellID then return d end
        end
    end
end

local function OnSpellCastSucceeded(unit, castGUID, spellID)
    spellID = CastSpellID(castGUID, spellID)
    if not spellID then return end
    local def = DefForSpell(spellID)
    if not def then return end
    if def.window then CloseWindow(def) end
    if def.cooldown then
        local s = sources[def.key]
        s.cast = GetTime() + def.cooldown
        Debug(def.localName, "cast: own cooldown for", def.cooldown, "s")
        Evaluate(def)
        C_Timer.After(def.cooldown + 0.05, function() Evaluate(def) end)
    end
end

local function CheckHealth()
    local exists = UnitExists("target") and not UnitIsFriend("player", "target") and not UnitIsDead("target")
    local fraction
    if exists then
        local h, m = Plain(UnitHealth("target")), Plain(UnitHealthMax("target"))
        if h and m and m > 0 then fraction = h / m end
    end
    for _, def in ipairs(tracked) do
        if def.health then
            sources[def.key].health = (fraction ~= nil and fraction > 0 and fraction < def.health.below) or false
            Evaluate(def)
        end
    end
end

local creatureNames
local function CheckCreature()
    if not creatureNames then
        creatureNames = {}
        local locale = GetLocale()
        for kind, names in pairs(ns.CREATURE_TYPES) do
            creatureNames[kind] = names[locale] or names.enUS
        end
    end
    local ctype = UnitExists("target") and not UnitIsDead("target") and Plain(UnitCreatureType("target")) or nil
    for _, def in ipairs(tracked) do
        if def.creature then
            local match = false
            if ctype then
                for _, kind in ipairs(def.creature) do
                    if creatureNames[kind] == ctype then match = true end
                end
            end
            sources[def.key].creature = match
            Evaluate(def)
        end
    end
end

-- No glow while the ability is on a cooldown of its own. The global cooldown does not count: its duration
-- is at most 1.5 s. In combat this client hides the cooldown numbers of most spells (startTime and duration
-- are secret values); what stays readable is isActive (some cooldown runs, the global one included) and the
-- GCD-filtered duration object of C_Spell.GetSpellCooldownDuration(spell, true), whose IsZero() tells a
-- cooldown of the spell's own from the global one. The isOnGCD flag is reliable only inside the
-- SPELL_UPDATE_COOLDOWN handler (ForeverAuras' finding: stale elsewhere), so it is the last resort there and
-- is not read from the other checks. When nothing can be read the last answer stands: the first build
-- answered "not on cooldown" then, and Revenge kept glowing through its 5 s cooldown while tanking (user
-- 2026-12-03). With hidden numbers no timer can be set for the end, so the check is repeated every POLL
-- seconds while such a cooldown runs.
local GLOBAL_COOLDOWN = 1.5
local POLL = 0.2
-- Returns on (true, false, or nil when it cannot be told) and the time left when the numbers are readable
local function CooldownState(def, fromEvent)
    if not (C_Spell and C_Spell.GetSpellCooldown) then return false end
    local spell = def.spellID or def.localName
    local cd = C_Spell.GetSpellCooldown(spell)
    if not cd then return false end
    local start, duration = Plain(cd.startTime), Plain(cd.duration)
    if start and duration then
        local left = start + duration - GetTime()
        if duration > GLOBAL_COOLDOWN and left > 0 then return true, left end
        return false
    end
    local active = Plain(cd.isActive)
    if active == false then return false end
    if C_Spell.GetSpellCooldownDuration then
        local d = C_Spell.GetSpellCooldownDuration(spell, true) -- the global cooldown filtered out
        local zero = d and d.IsZero and Plain(d:IsZero())
        if zero ~= nil then return not zero end
    end
    if fromEvent and active == true then
        local gcd = Plain(cd.isOnGCD)
        if gcd ~= nil then return not gcd end
    end
    return nil
end

local CheckCooldowns
local polling = false
local function Poll()
    polling = false
    CheckCooldowns()
end

function CheckCooldowns(fromEvent)
    local hidden = false
    for _, def in ipairs(tracked) do
        local s = sources[def.key]
        local on, left = CooldownState(def, fromEvent == true)
        if on == nil then on = s.cooldown or false end
        if on then
            if left then
                if not s.cooldown then C_Timer.After(left + 0.05, CheckCooldowns) end
            else
                hidden = true
            end
        end
        s.cooldown = on
        Evaluate(def)
    end
    if hidden and not polling then
        polling = true
        C_Timer.After(POLL, Poll)
    end
end

local function HasPlayerAura(spellID)
    if C_UnitAuras and C_UnitAuras.GetPlayerAuraBySpellID then
        return C_UnitAuras.GetPlayerAuraBySpellID(spellID) ~= nil
    end
    if AuraUtil and AuraUtil.ForEachAura then
        local found = false
        AuraUtil.ForEachAura("player", "HELPFUL", nil, function(_, _, _, _, _, _, _, _, _, id)
            if id == spellID then found = true return true end
        end)
        return found
    end
    return false
end

local function CheckAuras()
    for _, def in ipairs(tracked) do
        if def.aura then
            sources[def.key].aura = HasPlayerAura(def.aura)
            Evaluate(def)
        end
    end
end

---------------------------------------------------------------------------
-- Buttons
---------------------------------------------------------------------------
local BARS = { "ActionButton", "MultiBarBottomLeftButton", "MultiBarBottomRightButton", "MultiBarRightButton",
               "MultiBarLeftButton", "MultiBar5Button", "MultiBar6Button", "MultiBar7Button" }
local buttons = {} -- button -> true
local glowing = {} -- button -> key this addon lit it for
local ownAlerts = {} -- button -> this addon's alert frame

local function SpellIDOfButton(btn)
    if btn.GetSpellId then return btn:GetSpellId() end -- LibActionButton (Bartender, Dominos)
    if btn.GetSpellID then return btn:GetSpellID() end -- Cooldown Manager item (aura/override aware)
    local action = btn.action
    if not action then return end
    local kind, id, sub = GetActionInfo(action)
    if kind == "spell" then return id end
    if kind == "macro" then
        if sub == "spell" then return id end
        if GetMacroSpell then return GetMacroSpell(id) end
    end
end

-- In combat a Cooldown Manager item's GetSpellID() is a secret value (the saved log of 2026-12-03 had no
-- item line during the fight, only afterwards): the item could neither get this addon's glow (Victory Rush
-- never lit there) nor lose the game's glow on cooldown. The key read while it was plain is kept per item
-- and used while it is secret; a plain nil (the item reset) forgets it. Action buttons are not cached:
-- their slot can change in combat.
local items = {}     -- [frame] = true for Cooldown Manager items
local itemKeys = {}  -- [item] = key from the last plain GetSpellID
local function KeyForButton(btn)
    local raw = SpellIDOfButton(btn)
    local id = Plain(raw)
    if not id then
        if raw ~= nil and items[btn] then return itemKeys[btn] end
        if items[btn] then itemKeys[btn] = nil end
        return
    end
    local name = SpellName(id)
    local def = name and byName[name]
    local key = def and def.key
    if items[btn] then itemKeys[btn] = key end
    return key
end

local function BlizzardWantsGlow(btn)
    local id = Plain(SpellIDOfButton(btn))
    return id and C_SpellActivationOverlay and C_SpellActivationOverlay.IsSpellOverlayed
        and C_SpellActivationOverlay.IsSpellOverlayed(id) or false
end

-- Every button gets an alert frame of this addon's own. ActionButtonSpellAlertManager writes to the button
-- (SpellActivationAlert) and to its own activeAlerts table; done from addon code that taints the button, and
-- the game's secure code then fails on its secret values ("execution tainted by ..."): action bars that
-- disappear, lose their tooltips or cooldowns. A child frame created here touches nothing on the button.
local function OwnAlert(item)
    local alert = ownAlerts[item]
    if not alert then
        local ok, frame = pcall(CreateFrame, "Frame", nil, item, "ActionButtonSpellAlertTemplate")
        if ok and frame and frame.ProcStartAnim and frame.ProcLoop then
            alert = frame
        else -- no template in this client: the plain alert texture
            alert = CreateFrame("Frame", nil, item)
            local tex = alert:CreateTexture(nil, "OVERLAY")
            tex:SetTexture("Interface\\SpellActivationOverlay\\IconAlert")
            tex:SetTexCoord(0.00781250, 0.50781250, 0.27734375, 0.52734375)
            tex:SetAllPoints()
        end
        alert:Hide()
        alert:SetPoint("CENTER", item, "CENTER", 0, 0)
        ownAlerts[item] = alert
    end
    return alert
end

local function ShowOwnAlert(item)
    local alert = OwnAlert(item)
    if alert:IsShown() then return end
    local w, h = item:GetSize()
    alert:SetSize(w * 1.4, h * 1.4)
    alert:Show()
    if alert.ProcStartAnim then alert.ProcStartAnim:Play() end -- OnFinished starts ProcLoop
end

local function HideOwnAlert(item)
    local alert = ownAlerts[item]
    if alert and alert:IsShown() then
        alert:Hide()
        if alert.ProcStartAnim then alert.ProcStartAnim:Stop() end
    end
end

-- The game's own glow on a Cooldown Manager item follows the server's proc flag (IsSpellOverlayed) and
-- ignores the ability's cooldown: Revenge's item glowed through its 5 s cooldown while the action button,
-- the addon's own frame, stayed dark (user 2026-12-03, screenshot). While a tracked ability is on its own
-- cooldown (the cooldown API or its cast, not the condition sources: those are the game's call there) the
-- addon hides the game's alert frame on the item (item.SpellActivationAlert), and shows it again when the
-- cooldown is over, since the manager, still counting it active, will not. Hide/Show on that frame writes
-- nothing on the item; the taint rule above is about the manager's tables. Action buttons are left alone:
-- the game's glow there was never seen in this client, and the bars broke on far less.
local suppressed = {}  -- [item] = the game's alert frame the addon hid
function OnOwnCooldown(key)
    local s = key and sources[key]
    return s ~= nil and (s.cooldown == true or (s.cast ~= nil and s.cast > GetTime()))
end

local function KeepGameGlowOff(btn, dark)
    local alert = btn.SpellActivationAlert
    -- (2026-12-03, second build) whatever the game's reason for the alert: IsSpellOverlayed(GetSpellID())
    -- is this addon's guess at how the item decides, and the first build, which asked it, left the glow on
    if dark then
        if alert and not suppressed[btn] and alert:IsShown() then
            alert:Hide()
            suppressed[btn] = alert
        end
    elseif suppressed[btn] then
        local hidden = suppressed[btn]
        suppressed[btn] = nil
        if alert == hidden then alert:Show() end
    end
end

local function UpdateButton(btn)
    local key = KeyForButton(btn)
    local want = key and state[key] or false
    if items[btn] and key then pcall(KeepGameGlowOff, btn, OnOwnCooldown(key)) end
    if want and BlizzardWantsGlow(btn) then want = false end -- the game's own glow is already there
    if want then
        glowing[btn] = key
        ShowOwnAlert(btn)
    elseif glowing[btn] then
        glowing[btn] = nil
        HideOwnAlert(btn)
    end
end

RefreshButtons = function()
    for btn in pairs(buttons) do UpdateButton(btn) end
end

local function Register(btn)
    if not btn or buttons[btn] then return end
    buttons[btn] = true
    if btn.UpdateSpellAlert then
        hooksecurefunc(btn, "UpdateSpellAlert", UpdateButton) -- the game decides, then this addon adds its glow
    end
    if btn.RefreshOverlayGlow then
        -- Cooldown Manager items: the game refreshes the glow on data refresh and when the item changes spell
        items[btn] = true
        hooksecurefunc(btn, "RefreshOverlayGlow", UpdateButton)
    end
end

-- The Cooldown Manager's Essential and Utility bars (Blizzard_CooldownViewer) draw the same alert on their
-- item frames. The frames come from a pool: hook the viewer's acquire so new or reused items are tracked.
local VIEWERS = { "EssentialCooldownViewer", "UtilityCooldownViewer" }
local hookedViewers = {}
local function SetupCooldownViewers()
    local found = 0
    for _, name in ipairs(VIEWERS) do
        local viewer = _G[name]
        if viewer then found = found + 1 end
        if viewer and not hookedViewers[viewer] then
            hookedViewers[viewer] = true
            if type(viewer.OnAcquireItemFrame) == "function" then
                hooksecurefunc(viewer, "OnAcquireItemFrame", function(_, item) Register(item) UpdateButton(item) end)
            end
            local pool = viewer.itemFramePool
            if pool and pool.EnumerateActive then
                for item in pool:EnumerateActive() do Register(item) UpdateButton(item) end
            end
        end
    end
    return found == #VIEWERS
end

local function SetupButtons()
    for _, bar in ipairs(BARS) do
        for i = 1, 12 do Register(_G[bar .. i]) end
    end
    local LAB = LibStub and LibStub("LibActionButton-1.0", true)
    if LAB then
        if LAB.GetAllButtons then
            for btn in pairs(LAB:GetAllButtons()) do Register(btn) end
        end
        LAB:RegisterCallback("OnButtonUpdate", function(_, btn) Register(btn) UpdateButton(btn) end)
    end
    ns.viewersHooked = SetupCooldownViewers()
end

---------------------------------------------------------------------------
-- Events
---------------------------------------------------------------------------
local function Setup()
    Resolve()
    f:UnregisterAllEvents()
    if not ns.viewersHooked then f:RegisterEvent("ADDON_LOADED") end -- Blizzard_CooldownViewer may load later
    f:RegisterEvent("SPELLS_CHANGED")
    f:RegisterEvent("PLAYER_ENTERING_WORLD")
    -- the game shows and hides its own glow on these without going through the buttons' UpdateSpellAlert
    pcall(f.RegisterEvent, f, "SPELL_ACTIVATION_OVERLAY_GLOW_SHOW")
    pcall(f.RegisterEvent, f, "SPELL_ACTIVATION_OVERLAY_GLOW_HIDE")
    local wantUsable, wantCombat, wantHealth, wantAura, wantCreature, wantCast = false, false, false, false, false, false
    for _, def in ipairs(tracked) do
        wantUsable = wantUsable or def.usable or false
        wantCombat = wantCombat or def.window ~= nil
        wantHealth = wantHealth or def.health ~= nil
        wantAura = wantAura or def.aura ~= nil
        wantCreature = wantCreature or def.creature ~= nil
        wantCast = wantCast or def.cooldown ~= nil
    end
    if wantUsable then
        f:RegisterEvent("SPELL_UPDATE_USABLE")
        f:RegisterEvent("PLAYER_TARGET_CHANGED")
    end
    if wantCombat then f:RegisterUnitEvent("UNIT_COMBAT", "player", "target") end
    if wantCombat or wantCast then f:RegisterUnitEvent("UNIT_SPELLCAST_SUCCEEDED", "player") end
    if wantHealth or wantCreature then
        f:RegisterUnitEvent("UNIT_HEALTH", "target")
        f:RegisterEvent("PLAYER_TARGET_CHANGED")
    end
    if #tracked > 0 then f:RegisterEvent("SPELL_UPDATE_COOLDOWN") end
    if wantAura then f:RegisterUnitEvent("UNIT_AURA", "player") end
    CheckCooldowns()
    if wantUsable then CheckUsable() end
    if wantHealth then CheckHealth() end
    if wantCreature then CheckCreature() end
    if wantAura then CheckAuras() end
    EvaluateAll()
    Debug("tracking", #tracked, "abilities")
end

f:SetScript("OnEvent", function(self, event, ...)
    if event == "ADDON_LOADED" then
        local name = ...
        if name == "Blizzard_CooldownViewer" then
            ns.viewersHooked = SetupCooldownViewers()
            if ns.viewersHooked then self:UnregisterEvent("ADDON_LOADED") end
            return
        end
        if name ~= ADDON then return end
        SpellActivationsForeverDB = SpellActivationsForeverDB or {}
        db = SpellActivationsForeverDB
        for k, v in pairs(DEFAULTS) do
            if db[k] == nil then db[k] = type(v) == "table" and {} or v end
        end
        db.log = nil -- the diagnostic log of 2026-12-03 (0.3.1 dev), no longer written
        ns.db = db
        self:RegisterEvent("PLAYER_LOGIN")
    elseif event == "PLAYER_LOGIN" then
        SetupButtons()
        Setup()
    elseif event == "SPELLS_CHANGED" or event == "PLAYER_ENTERING_WORLD" then
        Setup()
    elseif event == "SPELL_UPDATE_USABLE" then
        CheckUsable()
        CheckCooldowns()
    elseif event == "SPELL_ACTIVATION_OVERLAY_GLOW_SHOW" or event == "SPELL_ACTIVATION_OVERLAY_GLOW_HIDE" then
        RefreshButtons()
    elseif event == "PLAYER_TARGET_CHANGED" then
        CheckCooldowns()
        CheckUsable()
        CheckHealth()
        CheckCreature()
    elseif event == "UNIT_HEALTH" then
        CheckHealth()
        CheckCreature()
    elseif event == "SPELL_UPDATE_COOLDOWN" then
        CheckCooldowns(true)
    elseif event == "UNIT_AURA" then
        CheckAuras()
    elseif event == "UNIT_COMBAT" then
        OnUnitCombat(...)
    elseif event == "UNIT_SPELLCAST_SUCCEEDED" then
        OnSpellCastSucceeded(...)
    end
end)
f:RegisterEvent("ADDON_LOADED")

---------------------------------------------------------------------------
-- Shared with options.lua and the tests
---------------------------------------------------------------------------
ns.tracked = tracked
ns.sources = sources
ns.state = state
ns.Setup = Setup
ns.EvaluateAll = EvaluateAll
ns.RefreshButtons = RefreshButtons
ns.IsActive = IsActive
ns.Enabled = Enabled

function ns.Test(seconds)
    forced = GetTime() + (seconds or 4)
    EvaluateAll()
    C_Timer.After((seconds or 4) + 0.05, EvaluateAll)
end

function ns.Status()
    print("|cff7fd5ffSpellActivationsForever|r mode: " .. db.mode .. (db.noPower and ", glow without power" or ""))
    if #tracked == 0 then print("  no reactive abilities known for this class") end
    for _, def in ipairs(tracked) do
        local s = sources[def.key] or {}
        local how = {}
        if def.usable then how[#how + 1] = "usable=" .. tostring(s.usable) end
        if def.window then
            local left = s.window and s.window - GetTime() or 0
            how[#how + 1] = "window=" .. (left > 0 and ("%.1fs"):format(left) or "no")
        end
        if def.health then how[#how + 1] = "health=" .. tostring(s.health) end
        if def.aura then how[#how + 1] = "aura=" .. tostring(s.aura) end
        if def.creature then how[#how + 1] = "creature=" .. tostring(s.creature) end
        if s.cooldown then how[#how + 1] = "on cooldown" end
        if s.cast and s.cast > GetTime() then how[#how + 1] = ("cast %.1fs ago"):format(def.cooldown - (s.cast - GetTime())) end
        print(("  %s%s: %s (%s)"):format(def.localName, Enabled(def) and "" or " [off]",
            state[def.key] and "|cff40ff40glowing|r" or "dark", table.concat(how, ", ")))
    end
end

-- "/saf cd": what the client hands out for each tracked ability's cooldown right now, and what the addon
-- made of it. Hidden (secret) fields are reported as "hidden", never read. For the Revenge-glows-on-cooldown
-- report (2026-12-03), to be run in combat while the cooldown runs.
function ns.CooldownDump()
    local say = function(...) print("|cff7fd5ffSAF cd|r", ...) end
    local inCombat = InCombatLockdown and InCombatLockdown() or false
    say("combat:", tostring(inCombat), "time:", ("%.1f"):format(GetTime()))
    if #tracked == 0 then say("no tracked abilities") end
    for _, def in ipairs(tracked) do
        local spell = def.spellID or def.localName
        local s = sources[def.key] or {}
        local restricted = C_Secrets and C_Secrets.ShouldSpellCooldownBeSecret
            and C_Secrets.ShouldSpellCooldownBeSecret(def.spellID or 0)
        say(def.localName, "id:", tostring(def.spellID), "restricted:", Describe(restricted),
            "addon: cooldown=" .. tostring(s.cooldown), "cast=" .. tostring(s.cast ~= nil and s.cast > GetTime()),
            "usable=" .. tostring(s.usable), state[def.key] and "glowing" or "dark")
        -- by ID (what the addon asks) and by name (what versions before 0.3.1 asked), to compare the two
        local keys = def.spellID and { def.spellID, def.localName } or { def.localName }
        for _, key in ipairs(keys) do
            local cd = C_Spell and C_Spell.GetSpellCooldown and C_Spell.GetSpellCooldown(key)
            if not cd then
                say("  GetSpellCooldown(" .. tostring(key) .. "): none")
            else
                local left = "n/a"
                if not issecretvalue(cd.startTime) and not issecretvalue(cd.duration)
                    and type(cd.startTime) == "number" and type(cd.duration) == "number" then
                    left = ("%.1f"):format(cd.startTime + cd.duration - GetTime())
                end
                say("  GetSpellCooldown(" .. tostring(key) .. "): isActive", Describe(cd.isActive), "isEnabled", Describe(cd.isEnabled),
                    "isOnGCD", Describe(cd.isOnGCD), "startTime", Describe(cd.startTime), "duration", Describe(cd.duration), "left", left)
            end
        end
        if C_Spell and C_Spell.GetSpellCooldownDuration then
            local filtered = C_Spell.GetSpellCooldownDuration(spell, true)
            local unfiltered = C_Spell.GetSpellCooldownDuration(spell, false)
            say("  duration object: without GCD IsZero", filtered and filtered.IsZero and Describe(filtered:IsZero()) or "none",
                "with GCD IsZero", unfiltered and unfiltered.IsZero and Describe(unfiltered:IsZero()) or "none")
        else
            say("  duration object: no C_Spell.GetSpellCooldownDuration")
        end
        if C_Spell and C_Spell.IsSpellUsable then
            local usable, noPower = C_Spell.IsSpellUsable(spell)
            say("  IsSpellUsable:", Describe(usable), "insufficient power:", Describe(noPower))
        end
    end
end

ns.internals = {
    db = function() return db end,
    buttons = buttons,
    glowing = glowing,
    ownAlerts = ownAlerts,
    SetupCooldownViewers = SetupCooldownViewers,
    byName = byName,
    KeyForButton = KeyForButton,
    CheckUsable = CheckUsable,
}

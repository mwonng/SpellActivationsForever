"""Offline tests for SpellActivationsForever: the addon runs in Lua 5.1 (lupa) against tools/wow_stub.lua.

    pip install lupa
    python tools/test.py
"""
import os
import unittest

from lupa.lua51 import LuaRuntime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(setup):
    lua = LuaRuntime(unpack_returned_tuples=True)
    with open(os.path.join(ROOT, "tools", "wow_stub.lua"), encoding="utf-8") as f:
        stub = lua.execute(f.read())
    setup(stub)
    ns = stub.Load(ROOT.replace("\\", "/"))
    stub.Fire("PLAYER_LOGIN")
    return lua, stub, ns


class Base(unittest.TestCase):
    cls = "WARRIOR"
    known = (11585, 11601, 20662)  # Overpower, Revenge, Execute

    def setUp(self):
        def setup(stub):
            stub["class"] = self.cls
            for sid in self.known:
                stub.known[sid] = True
            self.extra_setup(stub)
        self.lua, self.stub, self.ns = load(setup)
        self.G = self.lua.globals()

    def extra_setup(self, stub):
        pass

    # --- helpers
    def usable(self, name, usable, no_power=False):
        self.stub.usable[name] = self.lua.table(usable, no_power)
        self.stub.Fire("SPELL_UPDATE_USABLE")

    def button(self, i):
        return self.G["ActionButton%d" % i]

    def put_spell(self, slot, spell_id):
        self.stub.actions[slot] = self.lua.table("spell", spell_id)
        self.button(slot).UpdateSpellAlert(self.button(slot))

    def lit(self, frame):
        # the addon's own alert frame on a button or Cooldown Manager item
        alert = self.ns.internals.ownAlerts[frame]
        return bool(alert) and bool(alert.IsShown(alert))

    def glowing(self, i):
        return self.lit(self.button(i))

    def game_glow(self, i):
        return bool(self.stub.alerts[self.button(i)])

    def tearDown(self):
        # the game's alert manager writes on the frame: called from addon code it taints the action bars
        for call in self.stub.alertCalls.values():
            self.assertTrue(call[4], "ActionButtonSpellAlertManager was called from addon code")

    def set_cooldown(self, name, start, duration, active=None, on_gcd=None, zero=None):
        # zero: what the GCD-filtered duration object's IsZero() answers (None: derived from the numbers)
        self.stub.cooldowns[name] = self.lua.table(start, duration, active, on_gcd, zero)

    def cooldown(self, name, start, duration, active=None, on_gcd=None, zero=None):
        self.set_cooldown(name, start, duration, active, on_gcd, zero)
        self.stub.Fire("SPELL_UPDATE_COOLDOWN")

    def state(self, key):
        return bool(self.ns.state[key])

    def slash(self, msg):
        self.G.SlashCmdList.SPELLACTIVATIONSFOREVER(msg)

    def tracked_keys(self):
        return [d.key for d in self.ns.tracked.values()]


class Resolution(Base):
    def test_tracks_known_spells_only(self):
        self.assertEqual(self.tracked_keys(), ["Overpower", "Revenge", "Execute"])

    def test_unknown_class_tracks_nothing(self):
        self.cls = "MAGE"
        self.setUp()
        self.assertEqual(len(self.ns.tracked), 0)

    def test_spell_found_by_name_when_ids_differ(self):
        # the client's IDs for Overpower differ: not a player spell by ID, but the spell book has the name
        self.known = ()
        self.extra_setup = lambda stub: stub.bookNames.__setitem__("Overpower", True)
        self.setUp()
        self.assertEqual(self.tracked_keys(), ["Overpower"])


class UsableMode(Base):
    def test_glows_when_usable(self):
        self.put_spell(1, 11585)
        self.assertFalse(self.glowing(1))
        self.usable("Overpower", True)
        self.assertTrue(self.state("Overpower"))
        self.assertTrue(self.glowing(1))
        self.usable("Overpower", False)
        self.assertFalse(self.glowing(1))

    def test_no_power_ignored_by_default(self):
        self.put_spell(1, 11585)
        self.usable("Overpower", False, True)
        self.assertFalse(self.glowing(1))
        self.slash("nopower")
        self.assertTrue(self.glowing(1))

    def test_lower_rank_and_macro_buttons_glow(self):
        self.put_spell(1, 7384)                                     # rank 1 Overpower
        self.stub.actions[2] = self.lua.table("macro", 11585, "spell")  # macro whose id is the spell
        self.button(2).UpdateSpellAlert(self.button(2))
        self.stub.actions[3] = self.lua.table("macro", 7)           # macro resolved through GetMacroSpell
        self.stub.macroSpells[7] = 11584
        self.button(3).UpdateSpellAlert(self.button(3))
        self.usable("Overpower", True)
        self.assertTrue(self.glowing(1))
        self.assertTrue(self.glowing(2))
        self.assertTrue(self.glowing(3))

    def test_victory_rush_follows_the_usable_flag(self):
        self.known = (11585, 402927)
        self.setUp()
        self.assertEqual(self.tracked_keys(), ["Overpower", "VictoryRush"])
        self.put_spell(1, 402927)
        self.usable("Victory Rush", True)
        self.assertTrue(self.glowing(1))
        self.slash("mode events")  # no event source of its own: the flag is all there is
        self.assertTrue(self.glowing(1))
        self.usable("Victory Rush", False)
        self.assertFalse(self.glowing(1))

    def test_other_spells_untouched(self):
        self.put_spell(4, 772)  # Rend
        self.usable("Overpower", True)
        self.assertFalse(self.glowing(4))

    def test_secret_usable_value_is_not_an_error(self):
        self.put_spell(1, 11585)
        self.stub.usable["Overpower"] = self.lua.table(self.stub.Secret("usable"), False)
        self.stub.Fire("SPELL_UPDATE_USABLE")
        self.assertFalse(self.glowing(1))


class EventsMode(Base):
    def setUp(self):
        super().setUp()
        self.slash("mode events")
        self.put_spell(1, 11585)   # Overpower
        self.put_spell(2, 11601)   # Revenge

    def test_target_dodge_opens_window(self):
        self.stub.Fire("UNIT_COMBAT", "target", "DODGE", "", 0, 1)
        self.assertTrue(self.glowing(1))
        self.assertFalse(self.glowing(2))
        self.stub.Advance(5.1)
        self.assertFalse(self.glowing(1))

    def test_player_parry_block_dodge_open_revenge(self):
        for ev, flag in (("PARRY", ""), ("BLOCK", ""), ("DODGE", ""), ("WOUND", "BLOCK")):
            self.stub.Fire("UNIT_COMBAT", "player", ev, flag, 10, 1)
            self.assertTrue(self.glowing(2), ev)
            self.stub.Advance(6)
            self.assertFalse(self.glowing(2), ev)

    def test_player_dodge_does_not_open_overpower(self):
        self.stub.Fire("UNIT_COMBAT", "player", "DODGE", "", 0, 1)
        self.assertFalse(self.glowing(1))

    def test_cast_closes_window(self):
        self.stub.Fire("UNIT_COMBAT", "target", "DODGE", "", 0, 1)
        self.assertTrue(self.glowing(1))
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "cast-guid", 11585)
        self.assertFalse(self.glowing(1))

    def test_secret_cast_id_is_ignored(self):
        self.stub.Fire("UNIT_COMBAT", "target", "DODGE", "", 0, 1)
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "cast-guid", self.stub.Secret("spell"))
        self.assertTrue(self.glowing(1))

    def test_usable_flag_does_not_count_in_events_mode(self):
        self.usable("Overpower", True)
        self.assertFalse(self.glowing(1))

    def test_both_mode_takes_either(self):
        self.slash("mode both")
        self.usable("Overpower", True)
        self.assertTrue(self.glowing(1))
        self.usable("Overpower", False)
        self.assertFalse(self.glowing(1))
        self.stub.Fire("UNIT_COMBAT", "target", "DODGE", "", 0, 1)
        self.assertTrue(self.glowing(1))


class Execute(Base):
    def test_health_source_in_events_mode(self):
        self.slash("mode events")
        self.put_spell(3, 20662)
        self.stub.target = self.lua.table(health=50, healthMax=100)
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertFalse(self.glowing(3))
        self.stub.target.health = 15
        self.stub.Fire("UNIT_HEALTH", "target")
        self.assertTrue(self.glowing(3))
        self.stub.target = None
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertFalse(self.glowing(3))

    def test_secret_health_means_no_glow_rather_than_error(self):
        self.slash("mode events")
        self.put_spell(3, 20662)
        self.stub.target = self.lua.table(health=self.stub.Secret("hp"), healthMax=100)
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertFalse(self.glowing(3))

    def test_friendly_target_never_glows(self):
        self.slash("mode events")
        self.put_spell(3, 20662)
        self.stub.target = self.lua.table(health=5, healthMax=100, friend=True)
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertFalse(self.glowing(3))


class Buttons(Base):
    def test_slot_change_moves_the_glow(self):
        self.put_spell(1, 11585)
        self.usable("Overpower", True)
        self.assertTrue(self.glowing(1))
        self.put_spell(1, 772)   # Rend dragged onto the slot: the game's UpdateSpellAlert runs
        self.assertFalse(self.glowing(1))
        self.put_spell(5, 11585)
        self.assertTrue(self.glowing(5))

    def test_glow_is_the_addons_own_frame(self):
        button = self.button(1)
        button.tag = "me"
        keys_before = set(button.keys())
        self.put_spell(1, 11585)
        self.usable("Overpower", True)
        self.assertTrue(self.glowing(1))
        alert = self.ns.internals.ownAlerts[button]
        self.assertEqual(alert.template, "ActionButtonSpellAlertTemplate")
        self.assertEqual(alert.parent.tag, "me")
        self.assertEqual((alert.w, alert.h), (56, 56))
        self.assertTrue(alert.ProcLoop.IsPlaying(alert.ProcLoop), "loop animation runs after the birth one")
        self.usable("Overpower", False)
        self.assertFalse(self.glowing(1))
        self.assertEqual(set(button.keys()), keys_before, "nothing is written on the button")
        self.assertFalse(self.game_glow(1))

    def test_games_update_leaves_our_glow(self):
        self.put_spell(1, 11585)
        self.usable("Overpower", True)
        self.button(1).UpdateSpellAlert(self.button(1))  # the game hides its own alert; ours stays
        self.assertTrue(self.glowing(1))

    def test_games_own_glow_is_not_doubled(self):
        self.put_spell(1, 11585)
        self.stub.GameOverlay(11585, True)
        self.usable("Overpower", True)
        self.assertTrue(self.game_glow(1))
        self.assertFalse(self.glowing(1), "no second glow on top of the game's")
        self.stub.GameOverlay(11585, False)  # the game takes its glow away; ours takes over
        self.assertFalse(self.game_glow(1))
        self.assertTrue(self.glowing(1))
        self.stub.GameOverlay(11585, True)
        self.assertFalse(self.glowing(1))

    def test_games_own_glow_is_kept_when_ours_ends(self):
        self.put_spell(1, 11585)
        self.stub.overlayed[11585] = True
        self.button(1).UpdateSpellAlert(self.button(1))
        self.usable("Overpower", True)
        self.usable("Overpower", False)
        self.assertTrue(self.game_glow(1))
        self.assertFalse(self.glowing(1))

    def test_disabled_ability_does_not_glow(self):
        self.put_spell(1, 11585)
        self.slash("off overpower")
        self.usable("Overpower", True)
        self.assertFalse(self.glowing(1))
        self.slash("on Overpower")
        self.assertTrue(self.glowing(1))

    def test_test_command_lights_everything_for_a_moment(self):
        self.put_spell(1, 11585)
        self.put_spell(2, 11601)
        self.slash("test 2")
        self.assertTrue(self.glowing(1) and self.glowing(2))
        self.stub.Advance(2.1)
        self.assertFalse(self.glowing(1) or self.glowing(2))

    def test_status_lists_abilities(self):
        self.slash("status")
        text = "\n".join(self.stub.printed.values())
        self.assertIn("Overpower", text)
        self.assertIn("Revenge", text)
        self.assertIn("Execute", text)


class CooldownManager(Base):
    """The Cooldown Manager's Essential/Utility item frames glow like the action buttons."""

    def viewer(self, name="EssentialCooldownViewer"):
        return self.G[name]

    def add_item(self, spell_id, viewer="EssentialCooldownViewer"):
        v = self.viewer(viewer)
        return v.AddItem(v, spell_id)

    def test_item_glows_with_the_ability(self):
        item = self.add_item(11585)
        utility = self.add_item(11601, "UtilityCooldownViewer")
        self.assertFalse(self.lit(item))
        self.usable("Overpower", True)
        self.assertTrue(self.lit(item))
        self.assertFalse(self.lit(utility))
        self.usable("Revenge", True)
        self.assertTrue(self.lit(utility))
        self.usable("Overpower", False)
        self.assertFalse(self.lit(item))
        self.assertTrue(self.lit(utility))

    def test_item_present_before_login_is_found(self):
        # frames the viewer acquired before PLAYER_LOGIN are picked up from the pool, not only new ones
        self.extra_setup = lambda stub: stub.viewers.EssentialCooldownViewer.AddItem(stub.viewers.EssentialCooldownViewer, 11585)
        self.setUp()
        first = self.lua.eval("function(pool) for item in pool.EnumerateActive() do return item end end")
        item = first(self.viewer().itemFramePool)
        self.usable("Overpower", True)
        self.assertTrue(self.lit(item))

    def game_alert_shown(self, frame):
        alert = frame.SpellActivationAlert
        return bool(alert) and bool(alert.IsShown(alert))

    # The game's own glow on an item follows the server's proc flag and ignores the cooldown: the addon
    # hides it while the ability is on its own cooldown and gives it back afterwards (Revenge, 2026-12-03)
    def test_games_glow_hidden_while_the_ability_is_dark(self):
        item = self.add_item(11601)
        self.stub.overlayed[11601] = True
        item.RefreshOverlayGlow(item)
        self.assertTrue(self.game_alert_shown(item))  # the usable flag says no, the proc flag yes: the game's call
        self.usable("Revenge", True)  # may glow: the game's glow stays, none of the addon's own
        self.assertTrue(self.game_alert_shown(item))
        self.assertFalse(self.lit(item))
        self.cooldown("Revenge", 0, 5)  # dark: the game's glow goes
        self.assertFalse(self.game_alert_shown(item))
        self.assertFalse(self.lit(item))
        item.RefreshData(item)  # the game's refresh decides "show" again; the hook hides it again
        self.assertFalse(self.game_alert_shown(item))
        self.stub.Advance(5.1)  # cooldown over: the game's glow is back, still none of the addon's
        self.assertTrue(self.game_alert_shown(item))
        self.assertFalse(self.lit(item))
        self.stub.overlayed[11601] = None
        item.RefreshOverlayGlow(item)  # the proc ends: the game takes its alert away
        self.assertFalse(self.game_alert_shown(item))
        self.assertTrue(self.lit(item))  # usable still says yes: the addon's own glow now

    # In combat the item's GetSpellID() is secret: the key read before combat serves (2026-12-03)
    def test_item_spell_cached_while_secret_in_combat(self):
        self.known = (11585, 11601, 20662, 402927)
        self.setUp()
        item = self.add_item(402927)
        self.stub.secretItemSpells = True
        self.usable("Victory Rush", True)
        self.assertTrue(self.lit(item))
        self.usable("Victory Rush", False)
        self.assertFalse(self.lit(item))

    def test_games_glow_hidden_on_cooldown_while_the_item_spell_is_secret(self):
        item = self.add_item(11601)
        self.stub.secretItemSpells = True
        self.stub.overlayed[11601] = True
        item.RefreshOverlayGlow(item)
        self.usable("Revenge", True)
        self.assertTrue(self.game_alert_shown(item))
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-36972-0-12292837-6572-4078BE2544", 6572)
        self.assertFalse(self.game_alert_shown(item))
        self.stub.Advance(5.1)
        self.assertTrue(self.game_alert_shown(item))

    def test_item_acquired_while_secret_has_no_key(self):
        self.stub.secretItemSpells = True
        item = self.add_item(11601)
        self.usable("Revenge", True)
        self.assertFalse(self.lit(item))
        self.stub.secretItemSpells = False
        item.RefreshData(item)  # out of combat the game refreshes: the key is read and kept
        self.assertTrue(self.lit(item))

    def test_item_reset_forgets_the_cached_key(self):
        item = self.add_item(11601)
        self.usable("Revenge", True)
        self.assertTrue(self.lit(item))
        item.ResetCooldownData(item)  # the item is released: a plain nil spell
        item.RefreshOverlayGlow(item)
        self.assertFalse(self.lit(item))
        self.stub.secretItemSpells = True
        self.usable("Revenge", False)
        self.usable("Revenge", True)
        self.assertFalse(self.lit(item))  # nothing cached: a secret nil stays unknown

    def test_games_glow_hidden_by_a_cast_while_the_ability_was_dark(self):
        # the usable flag says no, the game's flag yes, the player casts: the state stays off, the item is
        # redrawn anyway and the game's glow goes for the cooldown
        item = self.add_item(11601)
        self.stub.overlayed[11601] = True
        item.RefreshOverlayGlow(item)
        self.assertTrue(self.game_alert_shown(item))
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-11601-000197DD84", 11601)
        self.assertFalse(self.game_alert_shown(item))
        self.stub.Advance(5.1)
        self.assertTrue(self.game_alert_shown(item))

    def test_games_glow_hidden_after_a_cast(self):
        item = self.add_item(11601)
        self.usable("Revenge", True)
        self.stub.overlayed[11601] = True
        item.RefreshOverlayGlow(item)
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-11601-000197DD84", 11601)
        self.assertFalse(self.game_alert_shown(item))
        self.stub.Advance(5.1)
        self.assertTrue(self.game_alert_shown(item))

    def test_games_glow_on_an_untracked_item_is_left_alone(self):
        item = self.add_item(772)  # Rend
        self.stub.overlayed[772] = True
        item.RefreshOverlayGlow(item)
        self.cooldown("Revenge", 0, 5)
        self.assertTrue(self.game_alert_shown(item))

    def test_games_glow_on_an_action_button_is_left_alone(self):
        self.put_spell(1, 11601)
        self.stub.overlayed[11601] = True
        self.button(1).UpdateSpellAlert(self.button(1))
        self.assertTrue(self.game_alert_shown(self.button(1)))
        self.cooldown("Revenge", 0, 5)
        self.assertTrue(self.game_alert_shown(self.button(1)))

    def test_games_refresh_leaves_our_glow(self):
        item = self.add_item(11585)
        self.usable("Overpower", True)
        item.RefreshData(item)  # the game's RefreshData hides its own alert (spell not overlayed); ours stays
        self.assertTrue(self.lit(item))
        alert = self.ns.internals.ownAlerts[item]
        self.assertTrue(alert.ProcLoop.IsPlaying(alert.ProcLoop), "loop animation runs after the birth one")
        self.assertEqual(alert.template, "ActionButtonSpellAlertTemplate")
        self.assertEqual((alert.w, alert.h), (70, 70))

    def test_nothing_is_written_on_the_item(self):
        # writes from addon code taint the item and break the viewer's secure code on secret values
        self.stub.alertCalls = self.lua.table()
        item = self.add_item(11585)
        item.tag = "me"
        keys_before = set(k for k in item.keys() if k != "viewer")
        self.usable("Overpower", True)
        self.assertTrue(self.lit(item))
        self.usable("Overpower", False)
        self.assertFalse(self.lit(item))
        self.assertEqual(set(k for k in item.keys() if k != "viewer"), keys_before)
        self.assertEqual(len(self.stub.alertCalls), 0, "the game's alert manager was not used on the item")
        self.assertEqual(self.ns.internals.ownAlerts[item].parent.tag, "me")

    def test_plain_texture_when_the_template_is_missing(self):
        self.extra_setup = lambda stub: stub.viewers.EssentialCooldownViewer.AddItem(stub.viewers.EssentialCooldownViewer, 11585)
        self.setUp()
        broken = self.lua.eval("function(orig) return function(kind, name, parent, template) "
                               "if template == 'ActionButtonSpellAlertTemplate' then error('unknown template') end "
                               "return orig(kind, name, parent, template) end end")
        self.G.CreateFrame = broken(self.G.CreateFrame)
        first = self.lua.eval("function(pool) for item in pool.EnumerateActive() do return item end end")
        item = first(self.viewer().itemFramePool)
        self.usable("Overpower", True)
        self.assertTrue(self.lit(item))
        self.assertIsNone(self.ns.internals.ownAlerts[item].ProcStartAnim)

    def test_item_changing_spell_moves_the_glow(self):
        item = self.add_item(11585)
        self.usable("Overpower", True)
        self.assertTrue(self.lit(item))
        item.SetCooldownSpell(item, 772)  # the item now shows Rend
        self.assertFalse(self.lit(item))
        item.SetCooldownSpell(item, 7384)  # back to Overpower (rank 1)
        self.assertTrue(self.lit(item))

    def test_pool_reuse_after_layout_refresh(self):
        item = self.add_item(11585)
        item.tag = "first"
        self.usable("Overpower", True)
        self.viewer().itemFramePool.ReleaseAll()
        reused = self.add_item(11601)  # the same frame comes back, now for Revenge
        self.assertEqual(reused.tag, "first")
        self.assertFalse(self.lit(reused))
        self.usable("Revenge", True)
        self.assertTrue(self.lit(reused))

    def test_games_own_glow_is_not_doubled(self):
        self.stub.overlayed[11585] = True
        item = self.add_item(11585)
        self.assertTrue(bool(self.stub.alerts[item]), "the game's glow")
        self.usable("Overpower", True)
        self.assertFalse(self.lit(item), "no second glow on top of the game's")
        self.stub.overlayed[11585] = None
        item.RefreshOverlayGlow(item)  # the game takes its glow away; ours takes over
        self.assertFalse(bool(self.stub.alerts[item]))
        self.assertTrue(self.lit(item))

    def test_secret_spell_id_is_not_an_error(self):
        item = self.add_item(self.stub.Secret("spell"))
        self.usable("Overpower", True)
        self.assertFalse(self.lit(item))

    def test_action_buttons_and_items_glow_together(self):
        self.put_spell(1, 11585)
        item = self.add_item(11585)
        self.slash("test 2")
        self.assertTrue(self.glowing(1) and self.lit(item))
        self.stub.Advance(2.1)
        self.assertFalse(self.glowing(1) or self.lit(item))

    def test_viewer_loading_after_login_is_hooked(self):
        # Blizzard_CooldownViewer is not there at login and loads afterwards
        self.extra_setup = lambda stub: stub.RemoveCooldownViewers()
        self.setUp()
        self.assertIsNone(self.G.EssentialCooldownViewer)
        self.assertFalse(bool(self.ns.viewersHooked))
        self.stub.CreateCooldownViewers()
        self.stub.Fire("ADDON_LOADED", "Blizzard_CooldownViewer")
        self.assertTrue(bool(self.ns.viewersHooked))
        item = self.add_item(11585)
        self.usable("Overpower", True)
        self.assertTrue(self.lit(item))


class Paladin(Base):
    cls = "PALADIN"
    known = (10314, 24275)

    def test_exorcism_follows_creature_type(self):
        self.put_spell(1, 10314)
        self.stub.target = self.lua.table(health=100, healthMax=100, creature="Undead")
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertTrue(self.glowing(1))
        self.stub.target.creature = "Beast"
        self.stub.Fire("UNIT_HEALTH", "target")
        self.assertFalse(self.glowing(1))

    def test_exorcism_dark_on_cooldown(self):
        self.put_spell(1, 10314)
        self.stub.target = self.lua.table(health=100, healthMax=100, creature="Demon")
        self.stub.cooldowns["Exorcism"] = self.lua.table(0, 15)
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertFalse(self.glowing(1))
        self.stub.Advance(15.1)
        self.stub.Fire("SPELL_UPDATE_COOLDOWN")
        self.assertTrue(self.glowing(1))

    def test_hammer_of_wrath_usable(self):
        self.put_spell(2, 24275)
        self.usable("Hammer of Wrath", True)
        self.assertTrue(self.glowing(2))

    def test_hammer_of_wrath_dark_while_on_cooldown(self):
        # the target stays below 20%, so the usable flag stays on after the cast
        self.put_spell(2, 24275)
        self.usable("Hammer of Wrath", True)
        self.cooldown("Hammer of Wrath", 0, 6)
        self.assertFalse(self.glowing(2))
        self.stub.Advance(6.1)  # no event needed: a timer re-checks when the cooldown ends
        self.assertTrue(self.glowing(2))


class Cooldown(Base):
    def test_global_cooldown_does_not_hide_the_glow(self):
        self.put_spell(1, 11585)
        self.usable("Overpower", True)
        self.cooldown("Overpower", 0, 1.5)
        self.assertTrue(self.glowing(1))

    def test_finished_cooldown_does_not_hide_the_glow(self):
        self.put_spell(1, 11585)
        self.stub.Advance(10)
        self.usable("Overpower", True)
        self.cooldown("Overpower", 2, 5)
        self.assertTrue(self.glowing(1))

    def test_hidden_timings_use_the_flags(self):
        self.put_spell(1, 11585)
        self.usable("Overpower", True)
        secret = self.stub.Secret
        self.cooldown("Overpower", secret("start"), secret("duration"), True, False)
        self.assertFalse(self.glowing(1))
        self.cooldown("Overpower", secret("start"), secret("duration"), True, True)  # only the global cooldown
        self.assertTrue(self.glowing(1))
        self.cooldown("Overpower", secret("start"), secret("duration"), False, False)
        self.assertTrue(self.glowing(1))

    def test_hidden_timings_without_flags_change_nothing(self):
        self.put_spell(1, 11585)
        self.usable("Overpower", True)
        secret = self.stub.Secret
        self.cooldown("Overpower", secret("start"), secret("duration"))
        self.assertTrue(self.glowing(1))
        self.cooldown("Overpower", secret("start"), secret("duration"), secret("active"), secret("gcd"))
        self.assertTrue(self.glowing(1))

    def test_window_ends_with_the_cooldown_when_the_cast_id_is_hidden(self):
        self.slash("mode events")
        self.put_spell(1, 11585)
        self.stub.Fire("UNIT_COMBAT", "target", "DODGE", "", 0, 1)
        self.assertTrue(self.glowing(1))
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "cast", self.stub.Secret("spell"))
        self.cooldown("Overpower", 0, 5)
        self.assertFalse(self.glowing(1))

    def test_test_command_ignores_the_cooldown(self):
        self.put_spell(1, 11585)
        self.cooldown("Overpower", 0, 5)
        self.slash("test 2")
        self.assertTrue(self.glowing(1))

    def test_status_names_the_cooldown(self):
        self.cooldown("Overpower", 0, 5)
        self.slash("status")
        self.assertIn("on cooldown", "\n".join(self.stub.printed.values()))

    # In combat the numbers are hidden; the GCD-filtered duration object still says whether a cooldown
    # other than the global one runs (Revenge glowing through its 5 s cooldown, 2026-12-03)
    def test_hidden_timings_use_the_filtered_duration(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        secret = self.stub.Secret
        self.cooldown("Revenge", secret("start"), secret("duration"), True, secret("gcd"), False)
        self.assertFalse(self.glowing(1))
        self.cooldown("Revenge", secret("start"), secret("duration"), True, secret("gcd"), True)  # GCD only
        self.assertTrue(self.glowing(1))
        # the duration object wins over a stale isOnGCD flag
        self.cooldown("Revenge", secret("start"), secret("duration"), True, True, False)
        self.assertFalse(self.glowing(1))

    def test_hidden_cooldown_ends_without_an_event(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        secret = self.stub.Secret
        self.cooldown("Revenge", secret("start"), secret("duration"), True, secret("gcd"), False)
        self.assertFalse(self.glowing(1))
        self.stub.Advance(1)
        self.assertFalse(self.glowing(1))
        self.set_cooldown("Revenge", 0, 0, False)  # the cooldown ran out; no event announces it
        self.stub.Advance(0.3)
        self.assertTrue(self.glowing(1))

    def test_unreadable_flags_keep_the_last_answer(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        secret = self.stub.Secret
        # the flags are read on the cooldown event only: set outside it they change nothing
        self.set_cooldown("Revenge", secret("start"), secret("duration"), True, False, secret("zero"))
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertTrue(self.glowing(1))
        self.stub.Fire("SPELL_UPDATE_COOLDOWN")
        self.assertFalse(self.glowing(1))
        # a flag going stale between events does not bring the glow back
        self.set_cooldown("Revenge", secret("start"), secret("duration"), True, True, secret("zero"))
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertFalse(self.glowing(1))
        # the cooldown is reported inactive: back on
        self.set_cooldown("Revenge", secret("start"), secret("duration"), False, False, secret("zero"))
        self.stub.Fire("PLAYER_TARGET_CHANGED")
        self.assertTrue(self.glowing(1))

    def test_cd_command_reports_hidden_fields_without_reading_them(self):
        secret = self.stub.Secret
        self.cooldown("Revenge", secret("start"), secret("duration"), True, secret("gcd"), False)
        self.slash("cd")
        out = "\n".join(self.stub.printed.values())
        self.assertIn("Revenge", out)
        self.assertIn("startTime hidden", out)
        self.assertIn("isOnGCD hidden", out)
        self.assertIn("without GCD IsZero false", out)
        self.assertIn("cooldown=true", out)

    # The cast itself starts the ability's own cooldown (def.cooldown), whatever the cooldown API says:
    # the condition met again right after a Revenge must not light it (user 2026-12-03)
    def test_cast_keeps_the_glow_off_for_the_own_cooldown(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        self.assertTrue(self.glowing(1))
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-11601-000197DD84", 11601)
        self.assertFalse(self.glowing(1))
        self.usable("Revenge", True)  # blocked again 2 s later: still on cooldown
        self.stub.Advance(2)
        self.assertFalse(self.glowing(1))
        self.stub.Advance(3.1)  # the timer, no event needed
        self.assertTrue(self.glowing(1))

    def test_cast_spell_id_comes_from_the_cast_guid_when_hidden(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-11601-000197DD84", self.stub.Secret("spell"))
        self.assertFalse(self.glowing(1))
        self.stub.Advance(5.1)
        self.assertTrue(self.glowing(1))
        # a lower rank's ID in the GUID counts too; an unrelated spell does not
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-6572-000197DD85", self.stub.Secret("spell"))
        self.assertFalse(self.glowing(1))
        self.stub.Advance(5.1)
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-772-000197DD86", self.stub.Secret("spell"))
        self.assertTrue(self.glowing(1))

    def test_cast_with_everything_hidden_changes_nothing(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", self.stub.Secret("guid"), self.stub.Secret("spell"))
        self.assertTrue(self.glowing(1))

    def test_execute_has_no_own_cooldown(self):
        self.put_spell(1, 20662)
        self.usable("Execute", True)
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-20662-000197DD84", 20662)
        self.assertTrue(self.glowing(1))

    def test_status_names_the_cast(self):
        self.stub.Fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-4479-0-7-11601-000197DD84", 11601)
        self.stub.Advance(1)
        self.slash("status")
        self.assertIn("cast 1.0s ago", "\n".join(self.stub.printed.values()))

    def test_cooldown_is_read_by_spell_id(self):
        self.put_spell(1, 11601)
        self.usable("Revenge", True)
        self.assertEqual(self.ns.tracked[2].spellID, 11601)
        self.cooldown("Revenge", 0, 5)
        self.assertFalse(self.glowing(1))


class Warlock(Base):
    cls = "WARLOCK"
    known = (25307,)

    def test_shadow_trance_lights_shadow_bolt(self):
        self.put_spell(1, 686)
        self.assertFalse(self.glowing(1))
        self.stub.auras[17941] = True
        self.stub.Fire("UNIT_AURA", "player")
        self.assertTrue(self.glowing(1))
        self.stub.auras[17941] = None
        self.stub.Fire("UNIT_AURA", "player")
        self.assertFalse(self.glowing(1))

    def test_usable_mode_does_not_light_shadow_bolt(self):
        self.put_spell(1, 686)
        self.usable("Shadow Bolt", True)
        self.assertFalse(self.glowing(1))


if __name__ == "__main__":
    unittest.main(verbosity=1)

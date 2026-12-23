"""Run with python -B tests/test_backend263.py <stock 263-019 root>.

Only Python sources and static catalog files are copied; no game is launched,
no profile is opened, and all backend imports run from a temporary directory.
"""
import json
import os
from pathlib import Path
import random
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]


def stage(source, root):
    backend = root / 'backend'
    backend.mkdir()
    for directory in (source / 'backend', PROJECT / 'payload' / 'backend', PROJECT / 'payload'):
        for src in directory.glob('*.py'):
            shutil.copyfile(src, backend / src.name)
    for name in ('modes.py', 'maps.py'):
        shutil.copyfile(PROJECT / 'release-assets' / name, backend / name)
    for name, entry in [('bots', 'install'), ('spawn_points', 'install_spawn')]:
        with (backend / (name + '.py')).open('a', encoding='utf8') as f:
            f.write(f'\nimport ai_loadout_compat\nai_loadout_compat.{entry}(globals())\n')
    data = root / 'data'
    for name in ('ai-loadout-catalog ai-names air-bot-airframes air-fuel-presets air-weapon-seekers air-flight-controls '
                 'battle-award-rules battle-pass-season24 battle-time-awards crew-qualifications '
                 'dynamic-battle-ratings ground-player-ai modification-catalog profile-progression '
                 'offline-crate-rules offline-inventory-catalog offline-gold-crate-catalog offline-booster-catalog '
                 'market-catalog cosmetic-catalog store-catalog unit-catalog vehicle-camouflage-catalog '
                 'respawn-support-catalog respawn-support-policy scout-rules-263 '
                 'world-target-catalog research-rules crew-slot-costs squadron-vehicles radio-message-ids '
                 'weapon-entitlements action-reward-data mode-worlds/catalog infantry/deployment '
                 'ww2-infantry/deployment coldwar-infantry/deployment').split():
        path = Path(name + '.json')
        (data / path.parent).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / 'data' / path, data / path)
    os.environ['AI_LOADOUT_COMPAT_ROOT'] = str(root)
    sys.path.insert(0, str(backend))
    sys.dont_write_bytecode = True


@unittest.skipUnless(__name__ == '__main__', 'Run this isolated suite with the stock 263-019 path')
class Backend(unittest.TestCase):
    def test_import_contract(self):
        self.assertEqual(Path(service.__file__).parent, root / 'backend')
        self.assertIs(service.make_bot_plan, bots.plan)
        self.assertIs(service.custom_lan_actors.plan, bots.plan)
        self.assertTrue(bots._ai_loadout_compat_installed)
        self.assertTrue(sp._ai_loadout_compat_spawn_installed)
        self.assertTrue(service.schema_compat.get_warnings() is not None)
        self.assertIn('offline_army_realistic', service.offline_scout.rules()['modes'])
        self.assertIn('offline_scout', service.ProfileStore.apply.__code__.co_names)
        self.assertIs(service.modifications.modifications, service.catalog_data.modifications)

    def test_sortie(self):
        bot = dict(army=1, persona='regular', lifeIndex=0, id='a', profileSeed=3)
        mode = dict(customSettings={}, difficulty='realistic')
        settings = dict(chance=50, transition=63, strict=True)
        doc = {'custom': {'army': {'airSortie': {'ally': settings}}}}
        with patch.object(compat, 'weights_document', return_value=doc):
            self.assertEqual(bots._transition_decision(bot, mode)['chance'], 63)
            settings['chance'] = 0
            self.assertEqual(bots._transition_decision(bot, mode)['chance'], 0)
            self.assertEqual(bots._transition_decision({**bot, 'army': 2}, mode)['chance'], 10)
        bot.update(lineup=['tank', 'tank'], explicitGroundRbPicks=['tank'])
        self.assertTrue(bots._unused_lineup_slot(bot, 'tank', ['tank']))
        self.assertFalse(bots._unused_lineup_slot(bot, 'tank', ['tank', 'tank']))

    def test_ground_picks_and_refill(self):
        tank = 'it_as_42_metropolitana'
        plane = 'su_30sm2'
        bot = dict(id='test', army=2, actor='enemy_0', country='country_france', era='modern',
                   unit='fr_embt', lineup=['fr_embt', 'fr_leclerc_azur', 'fr_leclerc_s2', 'tiger_had_block2_france'],
                   usedUnits=['fr_embt'], taskRoster={'roles': {}, 'aviationCategories': {}},
                   spawnPoints={'balance': 10000}, lifeIndex=0)
        mode = dict(id='offline_army_realistic', group='army', maxLives=0)
        with patch.object(compat, '_picks', return_value={tank: 100, plane: 100}):
            compat._apply_ground(bot, mode, catalog, 2)
        self.assertEqual(bot['lineup'], [tank] * 3 + [plane])
        self.assertEqual(bot['taskRoster']['aviationCategories'][plane], 'fighter')
        active = dict(modeRules=mode, botPlan=dict(teams=[dict(players=[bot])]))
        bot.update(departed=True, usedUnits=[tank] * 3)
        self.assertTrue(compat._refill_ground_bot(active, bot, catalog))
        self.assertEqual(bot['usedUnits'], [tank])
        self.assertEqual(bot['lineup'], [tank] * 3 + [plane])

    def test_sp_player_and_bots(self):
        doc = dict(player=dict(initialPoints=1300, costMultiplier=1),
                   bot=dict(initialPoints=1500, costMultiplier=2))
        with patch.object(compat, 'respawn_document', return_value=doc):
            for bots_only in (False, True):
                bot = dict(country='country_usa')
                unit = 'us_m2a4'
                mode = dict(id='offline_army_realistic', maxBattleRating=2, lineup=[unit])
                active = dict(country=bot['country'], modeRules=mode, botPlan=dict(teams=[dict(players=[bot])]))
                sp.initialize(active, bots_only=bots_only)
                account = bot['spawnPoints']
                self.assertEqual(account['balance'], 1500)
                self.assertEqual(sp.enabled(active), not bots_only)
                self.assertTrue(sp.bots_enabled(active))
                bot_price = sp.quote(active, unit, account=account)['cost']
                self.assertGreater(bot_price, 0)
                self.assertEqual(sp.spend(active, unit, 'bot:0', account=account), bot_price)
                if bots_only:
                    self.assertEqual(sp.quote(active, unit)['cost'], 0)
                else:
                    self.assertEqual(active['spawnPoints']['balance'], 1300)
                    price = active['spawnPoints']['quotes'][unit]['cost']
                    self.assertEqual(bot_price, 2 * price)
                    self.assertEqual(sp.spend(active, unit, 'life:0'), price)

    def test_air_modes(self):
        plane = 'p-26a_34_m2'
        group = [plane, 'bf2c_1']
        profile = dict(group='aviation', crewGroups={'aviation': group}, ownedUnits=group, options={})
        for nuclear in (False, True):
            profile['options']['nuclearEscalation'] = nuclear
            match = service.modes.make_match(profile, catalog, 'offline_aviation_realistic', plane, random.Random(1))
            active = dict(modeRules=match, lives=[dict(unit=plane)])
            self.assertEqual(service.modes.can_spawn(active, plane, catalog), nuclear)
            if nuclear:
                self.assertEqual(match['maxLives'], 0)
                world = service.maps.choose(profile, match, random.Random(1))
                self.assertIn(world['level'], service.maps.NUCLEAR_TDM_LEVELS)
                self.assertTrue(service.custom_battle_rules.apply_nuclear_map_fallback(match, {'level': 'other'}))
                self.assertFalse(match['nuclearEscalation'])
                self.assertEqual(match['lineup'], group)
            else:
                self.assertEqual(match['lineup'], [plane])

    def test_air_bot_lives(self):
        for nuclear, limit, cycles in ((True, 0, 30), (True, 1, 1), (False, 0, 1)):
            mode = dict(id='offline_aviation_realistic', difficulty='realistic', group='aviation',
                        maxLives=limit, maxBattleRating=14.0, nuclearEscalation=nuclear)
            mode['airAi'] = bots.air_bots.settings(mode, {})
            bot = dict(id='a', unit='su_30sm', army=2, lineup=['su_30sm'], usedUnits=['su_30sm'],
                       lifeIndex=0, airAi={'role': 'bvr'})
            active = dict(id='test', modeRules=mode, botPlan=dict(teams=[dict(players=[bot])]))
            with patch.object(bots.battle_backups, 'npc_candidates', return_value=[]), \
                 patch.object(bots.battle_backups, 'consume_npc', side_effect=AssertionError):
                for life in range(cycles):
                    bots.advance(dict(activeBattle=active), dict(battleId='test', botId='a', lifeIndex=life,
                                 confirmedDead=True), catalog)
                    self.assertEqual(bot['lifeIndex'], life + 1)
            self.assertEqual(bool(bot.get('departed')), cycles == 1)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    with TemporaryDirectory(prefix='backend263-') as tmp:
        root = Path(tmp)
        stage(Path(sys.argv.pop()).resolve(strict=True), root)
        import service
        import bots
        import spawn_points as sp
        import ai_loadout_compat as compat
        catalog = json.loads((root / 'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

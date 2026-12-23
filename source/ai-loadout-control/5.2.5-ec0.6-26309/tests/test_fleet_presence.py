"""Target-presence queue regression on real static WOP catalogs/maps."""
from pathlib import Path
import sys, json, shutil, unittest
from tempfile import TemporaryDirectory
from collections import Counter
from unittest.mock import patch
from test_backend263 import stage

@unittest.skipUnless(__name__ == '__main__', 'needs WOP static catalogs')
class FleetPresence(unittest.TestCase):
    def setUp(self):
        self.naval = {'enabled': True, 'maxPerTeam': 4, 'startMode': {'ally': 'ship', 'enemy': 'ship'},
                      'ally': [], 'enemy': []}
        self.presence = {
            'ally': {'enabled': True, 'queue': [
                {'unit': 'us_destroyer_fletcher', 'target': 2},
                {'unit': 'f6f-3', 'target': 1}], 'after': 'hold', 'fallback': ''},
            'enemy': {'enabled': True, 'queue': [
                {'unit': 'jp_destroyer_yugumo', 'target': 2},
                {'unit': 'g4m1', 'target': 1}], 'after': 'hold', 'fallback': ''},
        }
        self.rules = dict(group='fleet', id='offline_fleet_arcade', difficulty='arcade', era='ww2',
                          battleRating=4.7, minBattleRating=2.0, maxBattleRating=5.3, maxLives=3,
                          countries={'1': ['country_usa'], '2': ['country_japan']},
                          unit='us_destroyer_fletcher', lineup=['us_destroyer_fletcher'],
                          map={'id': 'fuego_islands_newbie_ndom_arcade_0'})
    def plan(self, count=12, presence=None):
        self.rules['lineup'] = [self.rules['unit']]
        section = {'navalAir': self.naval, 'presence': presence or self.presence}
        doc = {'arcade': {'fleet': section}}
        if isinstance(self.rules.get('customSettings'), dict):
            doc['custom'] = {'fleet': section}
        with patch.object(compat, 'weights_document', return_value=doc):
            plan = bots.plan({'selectedUnit': self.rules['unit']}, catalog, count, self.rules)
        self.profile = {'activeBattle': {'id': 'presence-test', 'modeRules': self.rules, 'botPlan': plan}}
        return plan
    def test_hold_order_and_target_respawn(self):
        plan = self.plan(12)
        for team, expected in ((plan['teams'][0], ['jp_destroyer_yugumo', 'jp_destroyer_yugumo', 'g4m1']),
                               (plan['teams'][1], ['us_destroyer_fletcher', 'us_destroyer_fletcher', 'f6f-3'])):
            self.assertEqual([p['unit'] for p in team['players']], expected)
            self.assertTrue(all(p['presenceUnit'] == p['unit'] for p in team['players']))
            self.assertTrue(all(p['presenceManaged'] for p in team['players']))
            for p in team['players']:
                bots.advance(self.profile, dict(battleId='presence-test', botId=p['id'],
                                                lifeIndex=p['lifeIndex'], confirmedDead=True,
                                                missionTime=20), catalog)
                self.assertEqual(p['unit'], p['presenceUnit'])
                self.assertEqual(p['lifeIndex'], 1)
    def test_fallback(self):
        self.presence['ally'].update(after='fallback', fallback='us_destroyer_farragut_1942')
        self.presence['enemy'].update(after='fallback', fallback='b6n2')
        plan = self.plan(8)
        for team, expected, fallback in (
                (plan['teams'][0], ['jp_destroyer_yugumo', 'jp_destroyer_yugumo', 'g4m1'], 'b6n2'),
                (plan['teams'][1], ['us_destroyer_fletcher', 'us_destroyer_fletcher', 'f6f-3'],
                 'us_destroyer_farragut_1942')):
            units = [p['unit'] for p in team['players']]
            self.assertEqual(units[:3], expected)
            self.assertEqual(units[3:], [fallback])
            self.assertTrue(all(p['presenceUnit'] == fallback for p in team['players'][3:]))
    def test_invalid_and_legacy(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 20},
            {'unit': 'f6f-3', 'target': 13}]
        plan = self.plan(4)
        self.assertEqual(len(plan['teams'][1]['players']), 2)
        self.presence['ally']['queue'] = []
        with self.assertRaisesRegex(ValueError, '目标队列为空'):
            self.plan()
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 1}]
        self.presence['ally']['after'] = 'fallback'
        self.presence['ally']['fallback'] = 'us_destroyer_fletcher'
        with self.assertRaisesRegex(ValueError, '兜底载具.*同时'):
            self.plan()
        self.naval['enabled'] = False
        self.presence['ally']['queue'] = [{'unit': 'f6f-3', 'target': 1}]
        with self.assertRaisesRegex(ValueError, '请先启用海战航空兵'):
            self.plan()

    def test_shared_spawn_quotas_and_full_target_lineup(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 1, 'maxSpawns': 2},
            {'unit': 'f6f-3', 'target': 1, 'maxSpawns': 1}]
        plan = self.plan(8)
        players = plan['teams'][1]['players']
        self.assertEqual([p['unit'] for p in players], ['us_destroyer_fletcher', 'f6f-3'])
        self.assertTrue(all(p['lineup'] == ['us_destroyer_fletcher', 'f6f-3'] for p in players))
        self.assertEqual(plan['presenceState']['1']['remaining'],
                         {'us_destroyer_fletcher': 1, 'f6f-3': 0})
        aircraft = next(p for p in players if p['unit'] == 'f6f-3')
        ship = next(p for p in players if p['unit'] == 'us_destroyer_fletcher')
        bots.advance(self.profile, dict(battleId='presence-test', botId=aircraft['id'],
                                        lifeIndex=aircraft['lifeIndex'], confirmedDead=True,
                                        missionTime=20), catalog)
        self.assertEqual(aircraft['unit'], 'us_destroyer_fletcher')
        self.assertEqual(plan['presenceState']['1']['remaining']['us_destroyer_fletcher'], 0)
        bots.advance(self.profile, dict(battleId='presence-test', botId=ship['id'],
                                        lifeIndex=ship['lifeIndex'], confirmedDead=True,
                                        missionTime=20), catalog)
        self.assertTrue(ship.get('departed'))

    def test_initial_in_field_is_capped_by_total_quota(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 3, 'maxSpawns': 2},
            {'unit': 'f6f-3', 'target': 1, 'maxSpawns': 1}]
        plan = self.plan(8)
        players = plan['teams'][1]['players']
        self.assertEqual([p['unit'] for p in players],
                         ['us_destroyer_fletcher', 'us_destroyer_fletcher', 'f6f-3'])
        self.assertEqual(plan['presenceState']['1']['remaining'],
                         {'us_destroyer_fletcher': 0, 'f6f-3': 0})

    def test_fallback_after_target_quota_exhausted(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 1, 'maxSpawns': 1}]
        self.presence['ally'].update(after='fallback', fallback='us_destroyer_farragut_1942')
        plan = self.plan(8)
        players = plan['teams'][1]['players']
        target_bot = next(p for p in players if p['unit'] == 'us_destroyer_fletcher')
        bots.advance(self.profile, dict(battleId='presence-test', botId=target_bot['id'],
                                        lifeIndex=target_bot['lifeIndex'], confirmedDead=True,
                                        missionTime=20), catalog)
        self.assertEqual(target_bot['unit'], 'us_destroyer_farragut_1942')

    def test_max_spawns_has_no_upper_limit(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 1, 'maxSpawns': 1000000}]
        plan = self.plan(8)
        self.assertEqual(plan['presenceState']['1']['remaining']['us_destroyer_fletcher'],
                         999999)

    def test_zero_max_spawns_means_unlimited(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 1, 'maxSpawns': 0}]
        plan = self.plan(8)
        player = plan['teams'][1]['players'][0]
        self.assertEqual(plan['presenceState']['1']['remaining']['us_destroyer_fletcher'], -1)
        for life in range(2):
            bots.advance(self.profile, dict(battleId='presence-test', botId=player['id'],
                                            lifeIndex=player['lifeIndex'], confirmedDead=True,
                                            missionTime=20), catalog)
            self.assertEqual(player['unit'], 'us_destroyer_fletcher')
            self.assertEqual(player['lifeIndex'], life + 1)
        self.assertFalse(player.get('departed'))
        self.assertEqual(plan['presenceState']['1']['remaining']['us_destroyer_fletcher'], -1)

    def test_ship_bot_can_respawn_as_air_target(self):
        self.presence['ally']['queue'] = [
            {'unit': 'us_destroyer_fletcher', 'target': 1, 'maxSpawns': 1},
            {'unit': 'f6f-3', 'target': 1, 'maxSpawns': 2}]
        plan = self.plan(8)
        ship = next(p for p in plan['teams'][1]['players']
                    if p['unit'] == 'us_destroyer_fletcher')
        bots.advance(self.profile, dict(battleId='presence-test', botId=ship['id'],
                                        lifeIndex=ship['lifeIndex'], confirmedDead=True,
                                        missionTime=20), catalog)
        self.assertEqual(ship['unit'], 'f6f-3')
        self.assertTrue(ship['navalAir'])
    def test_explicit_targets_ignore_ai_br_range(self):
        self.rules.update(customSettings={}, customAllowedGroups=['aviation', 'boats', 'ships'],
                          navalRoomBR={'min': 1.0, 'max': 4.3})
        self.presence['ally']['queue'] = [
            {'unit': 'us_battleship_iowa_class_iowa', 'target': 1},
            {'unit': 'f6f-3', 'target': 2}]
        self.presence['enemy']['queue'] = [{'unit': 'a6m6c', 'target': 2}]
        plan = self.plan(12)
        self.assertEqual([p['unit'] for p in plan['teams'][1]['players'][:3]],
                         ['us_battleship_iowa_class_iowa', 'f6f-3', 'f6f-3'])
        self.assertEqual([p['unit'] for p in plan['teams'][0]['players']],
                         ['a6m6c', 'a6m6c'])

    def test_presence_ship_target_does_not_require_auto_br_pool(self):
        # A low-BR enemy boat queue entry can be the only legal boat; the
        # automatic AI pool for a higher host BR window is empty and must not
        # be consulted for an explicit presence entry.
        self.rules.update(minBattleRating=5.0, maxBattleRating=7.0)
        self.presence['ally']['queue'] = [{'unit': 'us_destroyer_fletcher', 'target': 1}]
        self.presence['enemy']['queue'] = [{'unit': 'germ_frigate_koln_lubeck', 'target': 1}]
        plan = self.plan(4)
        self.assertEqual(plan['teams'][0]['players'][0]['unit'], 'germ_frigate_koln_lubeck')
        self.assertEqual(plan['teams'][1]['players'][0]['unit'], 'us_destroyer_fletcher')
        with patch.object(bots, 'configure_bot', side_effect=AssertionError('presence used automatic pool')):
            plan = self.plan(4)
        self.assertEqual(len(plan['teams'][0]['players']), 1)

    def test_high_br_presence_aircraft_on_both_sides(self):
        # BR 15 aircraft must be accepted on both sides even when the host's
        # automatic AI BR window is low (old code checked them as WWII era).
        self.rules.update(minBattleRating=2.0, maxBattleRating=5.3)
        self.presence['ally']['queue'] = [{'unit': 'f_35a_japan', 'target': 1}]
        self.presence['enemy']['queue'] = [{'unit': 'su_30sm', 'target': 1}]
        plan = self.plan(4)
        self.assertEqual(plan['teams'][0]['players'][0]['unit'], 'su_30sm')
        self.assertEqual(plan['teams'][1]['players'][0]['unit'], 'f_35a_japan')
        self.assertTrue(plan['teams'][0]['players'][0]['navalAir'])
        self.assertTrue(plan['teams'][1]['players'][0]['navalAir'])

    def test_presence_air_does_not_place_on_surface_berth(self):
        self.presence['ally']['queue'] = [{'unit': 'f6f-3', 'target': 2}]
        self.presence['enemy']['queue'] = [{'unit': 'a6m6c', 'target': 2}]
        with patch.object(bots.spawn_layouts.SpawnLayout, 'place',
                          side_effect=AssertionError('air presence used a surface berth')):
            plan = self.plan(4)
        self.assertEqual([p['unit'] for p in plan['teams'][0]['players']], ['a6m6c', 'a6m6c'])
        self.assertEqual([p['unit'] for p in plan['teams'][1]['players']], ['f6f-3', 'f6f-3'])

    def test_explicit_targets_can_ignore_room_countries(self):
        # Enemy side is Japanese-only in this room; a German submarine is
        # accepted only when the presence queue explicitly opts out.
        self.presence['enemy']['queue'] = [{'unit': 'germ_sub_type_7', 'target': 1}]
        self.presence['enemy']['ignoreRoomCountries'] = True
        plan = self.plan(8)
        self.assertEqual(plan['teams'][0]['players'][0]['unit'], 'germ_sub_type_7')
        self.presence['enemy']['ignoreRoomCountries'] = False
        with self.assertRaisesRegex(ValueError, '不属于本局该阵营'):
            self.plan(8)

    def test_high_rank_aircraft_are_not_blocked_in_naval_modes(self):
        import modes
        self.assertTrue(modes.naval_aircraft_allowed(self.rules, 'f_35a', catalog))

    def test_ec_independent_ai_queue_and_spawn_points(self):
        import modes, spawn_points
        ec_presence = {
            'ally': {'enabled': True, 'queue': [{'unit': 'f6f-3', 'target': 1}],
                     'after': 'hold', 'fallback': ''},
            'enemy': {'enabled': True, 'queue': [{'unit': 'a6m6c', 'target': 1}],
                      'after': 'hold', 'fallback': ''},
        }
        self.rules.update(navalEC=True, maxLives=0, lineup=['us_destroyer_fletcher', 'f6f-3'])
        section = {'navalAir': self.naval, 'presence': self.presence,
                   'ecPresence': ec_presence,
                   'ecSpawnPoints': {'initial': 900, 'surfaceStep': 75,
                                     'surfaceCap': 600, 'air': 1200, 'teamSize': 24}}
        doc = {'arcade': {'fleet': section}}
        with patch.object(compat, 'weights_document', return_value=doc):
            self.assertEqual(compat.naval_presence_settings(self.rules, 1)['queue'],
                             [{'unit': 'f6f-3', 'target': 1}])
            self.assertEqual(compat.naval_ec_spawn_points(self.rules),
                             {'initial': 900, 'surfaceStep': 75, 'surfaceCap': 600, 'air': 1200})
            self.assertEqual(compat.naval_ec_team_size(self.rules), 24)
            active = {'modeRules': self.rules, 'country': 'country_usa'}
            spawn_points.initialize_naval_ec(active, catalog)
            self.assertEqual(active['spawnPoints']['initial'], 900)
            self.assertEqual(active['spawnPoints']['balance'], 900)
            self.assertEqual(active['spawnPoints']['quotes']['f6f-3']['cost'], 1200)
        with patch.object(compat, 'weights_document', return_value={}):
            self.assertEqual(compat.naval_ec_team_size({'difficulty': 'arcade'}), 16)

    def test_ec_plan_uses_ec_target_queue(self):
        self.rules.update(navalEC=True, maxLives=0,
                          lineup=['us_destroyer_fletcher', 'f6f-3'])
        ec_presence = {
            'ally': {'enabled': True, 'queue': [{'unit': 'f6f-3', 'target': 2}],
                     'after': 'hold', 'fallback': ''},
            'enemy': {'enabled': True, 'queue': [{'unit': 'a6m6c', 'target': 2}],
                      'after': 'hold', 'fallback': ''},
        }
        doc = {'arcade': {'fleet': {'navalAir': self.naval,
                                    'presence': self.presence,
                                    'ecPresence': ec_presence}}}
        with patch.object(compat, 'weights_document', return_value=doc):
            plan = bots.plan({'selectedUnit': 'us_destroyer_fletcher'}, catalog, 8, self.rules)
        self.assertEqual([p['unit'] for p in plan['teams'][1]['players']],
                         ['f6f-3', 'f6f-3'])
        self.assertEqual([p['unit'] for p in plan['teams'][0]['players']],
                         ['a6m6c', 'a6m6c'])
if __name__ == '__main__':
    source = Path(sys.argv.pop()).resolve(strict=True)
    with TemporaryDirectory() as d:
        root = Path(d); stage(source, root)
        shutil.copyfile(source / 'data/arcade-naval-spawns.json', root / 'data/arcade-naval-spawns.json')
        import bots, ai_loadout_compat as compat
        catalog = json.loads((root / 'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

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
        self.presence['ally']['queue'][0]['target'] = 20
        with self.assertRaisesRegex(ValueError, '超过本队 AI 数量'):
            self.plan(8)
        self.presence['ally']['queue'][0]['target'] = 1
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
if __name__ == '__main__':
    source = Path(sys.argv.pop()).resolve(strict=True)
    with TemporaryDirectory() as d:
        root = Path(d); stage(source, root)
        shutil.copyfile(source / 'data/arcade-naval-spawns.json', root / 'data/arcade-naval-spawns.json')
        import bots, ai_loadout_compat as compat
        catalog = json.loads((root / 'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

"""Run: python -B tests/test_fleet_air.py <stock 263-019 root>. No profile or game writes."""
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


@unittest.skipUnless(__name__ == '__main__', 'Run with a stock 263-019 path')
class FleetAir(unittest.TestCase):
    def build(self, mode='realistic', settings=None, team_size=4, **extra):
        difficulty = 'realistic' if mode == 'custom' else mode
        rules = dict(group='fleet', id='offline_fleet_' + difficulty, difficulty=difficulty,
                     minBattleRating=2, maxBattleRating=5, battleRating=4.7, era='ww2',
                     maxLives=3 if difficulty == 'arcade' else 0,
                     countries={'1': ['country_usa'], '2': ['country_japan']},
                     map={'id': 'africa_gulf_ndom_' + difficulty + '_0'})
        if mode == 'custom':
            rules.update(customSettings={'maxRespawns': -1}, customAllowedGroups=['ships', 'aviation'])
        rules.update(extra)
        tm = [[1,0,0],[0,1,0],[0,0,1],[125,0,800]]
        rules['map']['playerNativeSpawnPoints'] = {'ships': [{'name': 'player', 'tm': tm}]}
        teams = []
        for army, (first, second) in enumerate([('us_destroyer_fletcher', 'us_cruiser_omaha_class_trenton'),
                                              ('jp_destroyer_yugumo', 'jp_destroyer_fubuki')], 1):
            players = [dict(id=f'{army}_{i}', army=army, actor=f'{army}_{i}', country=catalog[first]['country'],
                            unit=first, lineup=[first, second], lifeIndex=0, usedUnits=[first],
                            spawnTm=tm, spawnArea=f'berth_{i}', skill=2) for i in range(team_size)]
            teams.append(dict(army=army, players=players))
        doc = {mode: {'fleet': {'navalAir': settings}}} if settings is not None else {}
        with patch.object(compat, 'weights_document', return_value=doc):
            plan = compat.apply_plan({'teams': teams}, {}, catalog, rules)
        self.profile = {'activeBattle': {'id': 'battle', 'modeRules': rules, 'botPlan': plan}}
        return [t['players'] for t in teams]

    def advance(self, bot):
        bots.advance(self.profile, dict(battleId='battle', botId=bot['id'], lifeIndex=bot['lifeIndex'],
                                        confirmedDead=True, missionTime=60), catalog)

    def test_air_first_team_limit(self):
        for value, expected in ((0, 1), (9, 9), ('20', 20), (32, 32), (100, 32), ('bad', 2), (True, 2)):
            with self.subTest(value=value):
                settings = dict(maxPerTeam=value, ally=['f6f-3'], enemy=['b6n2'],
                                startMode=dict(ally='airFirst', enemy='airFirst'))
                for team in self.build(settings=settings, team_size=32):
                    self.assertEqual({b['navalAirLimit'] for b in team}, {expected})
                    self.assertEqual(sum(bool(b.get('navalAirStart')) for b in team), expected)

    def test_both_teams_modes_and_ship_return(self):
        for mode in ('realistic', 'arcade', 'custom'):
            with self.subTest(mode=mode):
                settings = dict(enabled=True, maxPerTeam=1, ally=['f6f-3'], enemy=['b6n2'])
                teams = self.build(mode, settings)
                for players, expected in zip(teams, ['f6f-3', 'b6n2']):
                    a,b = players[:2]
                    self.assertEqual(a['unit'], a['lineup'][0])
                    self.assertTrue(a['navalAir'])
                    original = (a['spawnTm'], a['spawnArea'])
                    a.update(weapon='ship_only', customMounts=['ship_only'])
                    self.advance(a)
                    self.assertEqual(a['unit'], expected)
                    self.assertNotIn('customMounts', a)
                    self.assertEqual(a['selectedRole'], 'ground_attack')
                    self.assertGreater(bots.spawn_points.data()['units'][expected]['weapons'][a['weapon']]['totalTorpedoMass'], 0)
                    self.advance(b)
                    self.assertEqual(b['unit'], b['lineup'][1])
                # Across serialization the same bot must retain its berth and
                # clear aircraft-only fields even with new GUI preferences.
                self.profile = json.loads(json.dumps(self.profile))
                for team in self.profile['activeBattle']['botPlan']['teams']:
                    a,b = team['players'][:2]
                    self.advance(a)
                    self.assertEqual(a['unit'], a['lineup'][1])
                    self.assertEqual((a['spawnTm'], a['spawnArea']), original)
                    for field in ('weapon', 'airAi', 'customMounts', 'selectedRole', 'airFuel'):
                        self.assertNotIn(field, a)
                    self.advance(b)
                    self.assertEqual(catalog[b['unit']]['shopGroup'], 'aviation')
                    self.advance(a)
                    self.assertTrue(a['departed'])

    def test_automatic_balance_and_limit(self):
        a,b,c,_ = self.build()[0]
        for bot in (a,b,c):
            self.advance(bot)
        self.assertEqual((a['selectedRole'], b['selectedRole']), ('ground_attack', 'air_defense'))
        self.assertEqual(catalog[b['unit']]['class'], 'exp_fighter')
        self.assertFalse(next(p['ground'] for p in bots.air_bots.payloads(b['unit']) if p['name']==b['weapon']))
        self.assertEqual(c['unit'], c['lineup'][1])
        with self.assertRaises(ValueError):
            bots.advance(self.profile, dict(battleId='battle', botId=a['id'], lifeIndex=0), catalog)

    def test_opt_out_and_ineligible(self):
        for mode in ('realistic', 'arcade', 'custom'):
            for overrides in (dict(settings={'enabled': False}), dict(maxLives=1),
                              dict(customAllowedGroups=['ships']), dict(countries={'1': [], '2': []}),
                              dict(settings={'ally':['b6n2', 'b_52h', 'bad_id', 'us_destroyer_fletcher']})):
                with self.subTest(mode=mode, overrides=overrides):
                    bot = self.build(mode, **overrides)[0][0]
                    self.assertNotIn('navalAir', bot)
                    self.assertEqual(len(bot['lineup']), 2)

    def test_limit_backup_and_custom_repeat(self):
        bot = self.build(maxLives=2)[0][0]
        self.advance(bot)
        self.advance(bot)
        self.assertTrue(bot['departed'])
        bot = self.build('custom', customSettings={'maxRespawns': -2})[0][0]
        for _ in range(7):
            self.advance(bot)
        self.assertFalse(bot.get('departed'))
        self.assertEqual(sum(catalog[n]['shopGroup']=='aviation' for n in bot['usedUnits']), 1)
        bot = self.build()[0][0]
        bot['lineup'].pop(1)
        bot.update(dailyFreeBackups={'balance': 1}, weapon='ship_weapon')
        self.advance(bot)
        self.advance(bot)
        self.assertEqual(bot['weapon'], 'ship_weapon')
        self.assertEqual(bot['dailyFreeBackups']['balance'], 0)

    def test_air_first_mixed_sides_and_slot_release(self):
        for mode in ('realistic', 'arcade', 'custom'):
            settings = dict(startMode={'ally': 'airFirst', 'enemy': 'ship'}, maxPerTeam=2)
            allies, enemies = self.build(mode, settings)
            self.assertEqual([bool(b.get('navalAirStart')) for b in allies], [True, True, False, False])
            self.assertTrue(all(not b.get('navalAirStart') for b in enemies))
            for b in allies[:2]:
                self.assertEqual(b['usedUnits'], [b['unit']])
                self.assertEqual(catalog[b['unit']]['shopGroup'], 'aviation')
                self.assertEqual(b['lineup'][0], b['unit'])
            self.advance(allies[2])
            self.assertEqual(allies[2]['unit'], allies[2]['lineup'][1])
            self.advance(allies[0])
            self.assertEqual(allies[0]['unit'], 'us_destroyer_fletcher')
            self.assertNotIn('weapon', allies[0])
            self.assertEqual(allies[0]['spawnArea'], 'berth_0')
            self.advance(allies[3])
            self.assertEqual(catalog[allies[3]['unit']]['shopGroup'], 'aviation')
            self.assertNotIn('navalAirStart', allies[3])
            self.advance(enemies[0])
            self.assertEqual(catalog[enemies[0]['unit']]['shopGroup'], 'aviation')

    def test_air_only_modes_lives_and_weapon_refresh(self):
        settings = dict(startMode={'ally':'airOnly', 'enemy':'airOnly'}, maxPerTeam=1,
                        ally=['f6f-3','p-40e'], enemy=['b6n2', 'g4m1'])
        for mode, extra, lives in (('arcade', {}, 2), ('realistic', {}, 2), ('custom', {}, 2),
                                   ('custom', dict(maxLives=1, customSettings={'maxRespawns':1}), 1),
                                   ('custom', dict(maxLives=3, customSettings={'maxRespawns':3}), 3),
                                   ('custom', dict(customSettings={'maxRespawns':-2}), 9)):
            self.build(mode, settings, **extra)
            self.profile = json.loads(json.dumps(self.profile))
            for team in self.profile['activeBattle']['botPlan']['teams']:
                for bot in team['players']:
                    self.assertTrue(bot['navalAirStart'])
                    self.assertNotIn('navalSurfaceGroup', bot)
                    self.assertTrue(all(catalog[n]['shopGroup']=='aviation' for n in bot['lineup']))
                    for _ in range(lives):
                        self.assertFalse(bot.get('departed'))
                        self.assertIn(bot['weapon'], [p['name'] for p in bots.air_bots.payloads(bot['unit'])])
                        self.advance(bot)
                    self.assertEqual(bool(bot.get('departed')), lives != 9)
                    self.assertEqual(len(bot['usedUnits']), lives + int(lives==9))

    def test_air_only_without_ship_pool_and_explicit_error(self):
        settings = dict(startMode={'enemy':'airOnly', 'ally':'ship'}, enemy=['b6n2'], maxPerTeam=1)
        match = dict(id='offline_fleet_realistic', group='fleet', difficulty='realistic',
                     countries={'1':['country_usa'], '2':['country_japan']},
                     unit='us_destroyer_fletcher', lineup=['us_destroyer_fletcher'],
                     minBattleRating=2, maxBattleRating=5, battleRating=4.7, era='ww2', maxLives=3,
                     map={'id':'africa_gulf_ndom_realistic_0'})
        pool = {n:v for n,v in catalog.items() if v.get('country')!='country_japan' or v['shopGroup']=='aviation'}
        with patch.object(compat, 'weights_document', return_value={'realistic':{'fleet':{'navalAir':settings}}}):
            plan = bots.plan({'selectedUnit':match['unit']}, pool, 8, match)
            self.assertIn('ships', match['map']['playerNativeSpawnPoints'])
            enemies = plan['teams'][0]['players']
            self.assertTrue(all(b['lineup']==['b6n2'] and b['navalAirStart'] for b in enemies))
            self.assertEqual(len({tuple(b['spawnTm'][3]) for b in enemies}), 4)
            self.assertTrue(all(catalog[b['unit']]['shopGroup']!='aviation' for b in plan['teams'][1]['players']))
            settings['enemy'] = ['f6f-3', 'unknown']
            with self.assertRaisesRegex(ValueError, '敌方.*没有合法机型'):
                bots.plan({'selectedUnit':match['unit']}, pool, 8, match)
        with self.assertRaisesRegex(ValueError, '敌方.*没有合法机型'):
            self.build('custom', settings, customAllowedGroups=['ships'])
        settings['enabled'] = False
        self.assertFalse(any(b.get('navalAir') for players in self.build('custom', settings) for b in players))

    def test_saved_controller_settings_to_native_plan(self):
        # Exercise the actual JSON boundary rather than mocking weights_document.
        import itertools
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gui'))
        import config_model as model
        modes = ('ship', 'airFirst', 'airOnly')
        for ally, enemy in itertools.product(modes, repeat=2):
            with self.subTest(ally=ally, enemy=enemy), TemporaryDirectory() as tmp:
                config = model.default_config()
                config['realistic']['fleet']['navalAir'].update(
                    startMode={'ally': ally, 'enemy': enemy}, maxPerTeam=2)
                with patch.object(model, 'validate_root', return_value=(True,'')):
                    path = model.save_config(tmp, config)
                self.assertEqual(path.name, compat.WEIGHTS_PATH.name)
                match = dict(group='fleet', difficulty='realistic', id='offline_fleet_realistic',
                             countries={'1':['country_usa'], '2':['country_japan']},
                             unit='us_destroyer_fletcher', lineup=['us_destroyer_fletcher'],
                             minBattleRating=2, maxBattleRating=5, battleRating=4.7, era='ww2', maxLives=3,
                             map={'id':'africa_gulf_ndom_realistic_0'})
                with patch.object(compat,'WEIGHTS_PATH',path), patch.object(compat,'_weights_cache',[None,None]):
                    plan = bots.plan({'selectedUnit':match['unit']}, catalog, 8, match)
                for team in plan['teams']:
                    mode = ally if team['army'] == 1 else enemy
                    flyers = [b for b in team['players'] if catalog[b['unit']]['shopGroup']=='aviation']
                    self.assertEqual(len(flyers), {'ship':0, 'airFirst':2, 'airOnly':4}[mode])
                    self.assertTrue(all(b['navalAirStart'] and b['unit']==b['lineup'][0] for b in flyers))
                    if mode == 'airOnly':
                        self.assertTrue(all(catalog[n]['shopGroup']=='aviation' for b in flyers for n in b['lineup']))

    def test_full_custom_air_only_no_bot_ship_dependencies(self):
        settings = {'startMode': {'ally':'airOnly','enemy':'airOnly'}, 'maxPerTeam':1}
        match = dict(group='fleet', difficulty='realistic', id='offline_fleet_realistic',
                     countries={'1':['country_usa'], '2':['country_japan']},
                     customAllowedGroups=['ships','aviation'], customSettings={'maxRespawns':-2},
                     unit='us_destroyer_fletcher', lineup=['us_destroyer_fletcher'],
                     minBattleRating=2, maxBattleRating=5, battleRating=4.7, era='ww2', maxLives=0,
                     map={'id':'africa_gulf_ndom_realistic_0'})
        config = {'custom':{'fleet':{'navalAir':settings}}}
        with patch.object(compat, 'weights_document', return_value=config), \
                patch.object(bots, 'configure_bot', side_effect=AssertionError('unexpected ship pick')):
            plan = bots.plan({'selectedUnit':match['unit']}, catalog, 63, match)
        self.assertEqual(match['lineup'], ['us_destroyer_fletcher'])
        actors = [b for t in plan['teams'] for b in t['players']]
        self.assertEqual(len(set(b['actor'] for b in actors)), 63)
        self.assertEqual(len(actors), 63)
        self.profile = {'activeBattle': dict(id='battle', modeRules=match, botPlan=plan)}
        for b in actors:
            self.assertTrue(b['navalAirStart'])
            self.advance(b)
            self.assertTrue(all(catalog[n]['shopGroup']=='aviation' for n in b['lineup']+b['usedUnits']))

    def test_manual_aircraft_list_ignores_automatic_br_window(self):
        # Explicitly listed aircraft are allowed above the host's automatic
        # (2.0-5.0 here) BR window; their own BR selects the air era/loadout.
        settings = {'enabled': True, 'maxPerTeam': 2,
                    'ally': ['f_15ex'], 'enemy': ['f_35a_japan'],
                    'startMode': {'ally': 'airFirst', 'enemy': 'airFirst'}}
        allies, enemies = self.build('custom', settings, team_size=2,
                                     customAllowedGroups=['ships', 'aviation'])
        self.assertEqual({b['unit'] for b in allies if b.get('navalAir')}, {'f_15ex'})
        self.assertEqual({b['unit'] for b in enemies if b.get('navalAir')}, {'f_35a_japan'})

    def test_native_map_and_plan_hook(self):
        for difficulty in ('arcade', 'realistic'):
            match = dict(id='offline_fleet_'+difficulty, group='fleet', difficulty=difficulty,
                         countries={'1':['country_usa'], '2':['country_japan']},
                         unit='us_destroyer_fletcher', lineup=['us_destroyer_fletcher'],
                         minBattleRating=2, maxBattleRating=5, battleRating=4.7, era='ww2', maxLives=3,
                         map={'id':'africa_gulf_ndom_'+difficulty+'_0'})
            plan = bots.plan({'selectedUnit': match['unit']}, catalog, 8, match)
            self.profile = {'activeBattle': dict(id='battle', modeRules=match, botPlan=plan)}
            for team in plan['teams']:
                self.assertEqual(len({tuple(b['spawnTm'][3]) for b in team['players']}), 4)
                self.assertTrue(all(b['navalAir'] for b in team['players']))
                for bot in team['players']:
                    self.advance(bot)
                self.assertEqual(sum(catalog[b['unit']]['shopGroup']=='aviation' for b in team['players']), 2)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    from test_backend263 import stage
    with TemporaryDirectory(prefix='fleet-air-') as tmp:
        root = Path(tmp)
        source = Path(sys.argv.pop()).resolve(strict=True)
        stage(source, root)
        shutil.copyfile(source / 'data/arcade-naval-spawns.json', root / 'data/arcade-naval-spawns.json')
        import bots
        import ai_loadout_compat as compat
        catalog = json.loads((root / 'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

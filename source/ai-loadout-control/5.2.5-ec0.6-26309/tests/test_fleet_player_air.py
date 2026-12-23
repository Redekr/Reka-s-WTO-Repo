"""Run: python -B tests/test_fleet_player_air.py <stock 263-019 root>."""
import json
from pathlib import Path
import random
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


@unittest.skipUnless(__name__ == '__main__', 'Run with a stock 263-019 path')
class PlayerFleetAir(unittest.TestCase):
    def profile(self, *units, group='aviation'):
        return dict(group=group, crewGroups={group:list(units)}, selectedUnit=units[0],
                    ownedUnits=list(units), country='country_usa', options={})

    def match(self, p, difficulty='realistic'):
        return modes.make_match(p, catalog, 'offline_fleet_'+difficulty, p['selectedUnit'], random.Random(3))

    def test_air_only_full_flow(self):
        store = object.__new__(service.ProfileStore)
        store.catalog = catalog
        for difficulty in ('arcade', 'realistic'):
            for group in ('aviation', 'fleet'):
                with self.subTest(difficulty=difficulty, group=group):
                    p = self.profile('f6f-3','p-40e','p-40f_10',group=group)
                    m = self.match(p, difficulty)
                    self.assertTrue(m['navalPlayerAir'])
                    self.assertEqual((m['unit'],m['crewGroup']), ('f6f-3',group))
                    m['map'] = maps.choose(p,m,random.Random(2),catalog_units=catalog)
                    plan = bots.plan(p,catalog,31,m)
                    self.assertEqual(len(plan['teams'][0]['players']),16)
                    self.assertEqual(set(m['map']['playerNativeSpawnPoints']),{'aviation'})
                    active = dict(modeRules=m, unit=m['unit'], country=p['country'], crewGroup=group,
                                  deploymentPending=True, lives=[dict(unit=m['unit'])])
                    allowed = lambda unit: store._battle_unit_allowed(p,active,unit)
                    self.assertTrue(allowed(m['unit']))
                    active['deploymentPending'] = False
                    self.assertFalse(allowed(m['unit']))
                    self.assertTrue(allowed('p-40e'))
                    p['crewGroups'][group].remove('p-40e')
                    self.assertFalse(allowed('p-40e'))
                    p['crewGroups'][group].append('p-40e')
                    p['ownedUnits'].remove('p-40e')
                    self.assertFalse(allowed('p-40e'))
                    active['lives'].append(dict(unit='p-40e'))
                    self.assertFalse(allowed('p-40f_10'))

    def test_mixed_lineup_and_switch(self):
        p = self.profile('f6f-3','us_destroyer_fletcher','f_15ex','a6m2_zero',group='fleet')
        m = self.match(p)
        self.assertEqual(m['unit'],'f6f-3')
        self.assertEqual(m['lineup'],['f6f-3','us_destroyer_fletcher','f_15ex'])
        p['selectedUnit']='f_15ex'
        self.assertEqual(self.match(p)['unit'],'f_15ex')
        doc = {'realistic':{'fleet':{'navalAir':{'enabled':False}}}}
        with patch.object(compat,'weights_document',return_value=doc):
            p['selectedUnit']='f6f-3'
            self.assertEqual(self.match(p)['unit'],'us_destroyer_fletcher')
        with patch.object(compat, 'weights_document',
                          return_value={'realistic': {'fleet': {'navalAir': {'enabled': False}}}}):
            with self.assertRaises(ValueError):
                self.match(self.profile('f6f-3'))
        self.assertTrue(self.match(self.profile('f6f-3'),'arcade')['navalPlayerAir'])

    def test_f35_can_enter_naval_lineup(self):
        p = self.profile('f_35a', 'us_destroyer_fletcher', group='fleet')
        m = self.match(p)
        self.assertIn('f_35a', m['lineup'])
        self.assertEqual(m['unit'], 'f_35a')

    def test_high_br_preserves_air_and_map_rating(self):
        for difficulty in ('realistic','arcade'):
            p = self.profile('f_15ex')
            m = self.match(p, difficulty)
            self.assertEqual(m['battleRating'],15)
            self.assertEqual(m['maxBattleRating'],15)
            self.assertLess(m['navalSurfaceBR']['maxBattleRating'],15)
            m['map'] = maps.choose(p,m,random.Random(1),catalog_units=catalog)
            self.assertGreaterEqual(m['map']['geometryMaxBR'],15)
            plan = bots.plan(p,catalog,31,m)
            self.assertEqual(m['maxBattleRating'],15)
            for team in plan['teams']:
                for bot in team['players']:
                    self.assertIn(catalog[bot['unit']]['shopGroup'],('boats','ships'))

    def test_custom_room_rules(self):
        source = next(w['source'] for w in maps.load_catalog(root/'data/mode-worlds/catalog.json')['maps']
                      if w['id']=='africa_gulf_ndom_realistic_0')
        mission = {'difficulty':'realistic','isAirplanesAllowed':True,'isShipsAllowed':True,'maxRespawns':-1}
        room = dict(roomId='local',matchId='test',size=8,localMemberId=1,
                    public=dict(missionSource=source,mission=mission),
                    members=[dict(memberId=1,name='test',public=dict(operator=True,unit='f6f-3'))])
        p = self.profile('f6f-3','p-40e')
        def prepare():
            return custom_battle_rules.prepare(room,p,catalog,p['selectedUnit'])[0]
        m=prepare()
        self.assertEqual(m['unit'],'f6f-3')
        self.assertTrue(m['navalPlayerAir'])
        active=dict(modeRules=m,lives=[dict(unit=m['unit'])])
        self.assertFalse(modes.can_spawn(active,'f6f-3',catalog))
        self.assertTrue(modes.can_spawn(active,'p-40e',catalog))
        active['modeRules']['customSettings']['maxRespawns']=-2
        self.assertTrue(modes.can_spawn(active,'f6f-3',catalog))
        with patch.object(compat,'weights_document',return_value={'custom':{'fleet':{'navalAir':{'enabled':False}}}}):
            with self.assertRaises(ValueError):
                prepare()
        mission['isAirplanesAllowed']=False
        with self.assertRaises(ValueError):
            prepare()
        mission['isAirplanesAllowed']=True
        room['public']['mranks']={'max':1}
        with self.assertRaises(ValueError):
            prepare()

    def test_mixed_lineup_uses_combined_berth_capacity(self):
        worlds = maps.load_catalog(root/'data/mode-worlds/catalog.json')['maps']
        med = next(w for w in worlds if w['id']=='mediterranean_port_ndom_arcade_0')
        arab = next(w for w in worlds if w['id']=='arabian_north_coast_ndom_arcade_0')
        newbie = next(w for w in worlds if w['id']=='peleliu_ndom_arcade_0')
        lineup = ['ussr_cruiser_mikhail_kutuzov', 'ussr_d3']
        rules = {'lineup': lineup, 'navalPlayerAir': True}
        # 32 ship berths + 15/16 boat berths is enough for a mixed lineup.
        for bot_count in (7, 31, 63):
            self.assertTrue(maps.fleet_spawn_fits(med, rules, catalog, bot_count))
        # 16+16 berths cannot host a 63-bot room after the player's two reserves.
        self.assertTrue(maps.fleet_spawn_fits(arab, rules, catalog, 31))
        self.assertFalse(maps.fleet_spawn_fits(arab, rules, catalog, 63))
        # A boats-only map still cannot host a lineup containing a ship.
        self.assertFalse(maps.fleet_spawn_fits(newbie, rules, catalog, 31))
        self.assertTrue(maps.fleet_spawn_fits(
            newbie, {'lineup': ['ussr_d3'], 'navalPlayerAir': True}, catalog, 31))
        mission = {'difficulty': 'arcade', 'isAirplanesAllowed': True,
                   'isShipsAllowed': True, 'maxRespawns': -2}
        room = {'roomId': 'local', 'matchId': 'test', 'size': 32, 'localMemberId': 1,
                'public': {'missionSource': med['source'], 'mission': mission},
                'members': [{'memberId': 1, 'name': 'test',
                             'public': {'operator': True, 'unit': lineup[0], 'mrankDelta': 0}}]}
        profile = {'selectedUnit': lineup[0], 'group': 'fleet', 'country': 'country_ussr',
                   'crewGroups': {'fleet': lineup}, 'ownedUnits': lineup, 'options': {}}
        match, count = custom_battle_rules.prepare(room, profile, catalog, lineup[0])
        self.assertEqual(count, 31)
        self.assertEqual(spawn_layouts.surface_groups(match['lineup'], catalog),
                         {'ships', 'boats'})
        room['public']['missionSource'] = newbie['source']
        with self.assertRaisesRegex(ValueError, '没有适合当前编组的出生点'):
            custom_battle_rules.prepare(room, profile, catalog, lineup[0])

    def test_custom_room_forwards_configured_score_multiplier(self):
        source = next(w['source'] for w in maps.load_catalog(root/'data/mode-worlds/catalog.json')['maps']
                      if w['id']=='africa_gulf_ndom_arcade_0')
        settings = {'version': 1, 'modes': {'offline_fleet_realistic': {'ticketMultiplier': 5.0}}}
        (root/'data/ai-loadout-match-settings.json').write_text(
            json.dumps(settings), encoding='utf-8')
        mission = {'difficulty':'arcade','isAirplanesAllowed':True,'isShipsAllowed':True,'maxRespawns':-2}
        room = dict(roomId='local',matchId='test',size=8,localMemberId=1,
                    public=dict(missionSource=source,mission=mission),
                    members=[dict(memberId=1,name='test',public=dict(operator=True,unit='f6f-3'))])
        p = self.profile('f6f-3','us_destroyer_fletcher',group='fleet')
        match, _count = custom_battle_rules.prepare(room, p, catalog, p['selectedUnit'])
        self.assertEqual(match['customSettings']['scoreMultiplier'], 5.0)

    def test_player_br15_aircraft_can_enter_custom_room(self):
        source = next(w['source'] for w in maps.load_catalog(root/'data/mode-worlds/catalog.json')['maps']
                      if w['id']=='africa_gulf_ndom_arcade_0')
        mission = {'difficulty':'arcade','isAirplanesAllowed':True,'isShipsAllowed':True,'maxRespawns':-2}
        room = dict(roomId='local',matchId='test',size=8,localMemberId=1,
                    public=dict(missionSource=source,mission=mission),
                    members=[dict(memberId=1,name='test',public=dict(operator=True,unit='f_15ex'))])
        p = self.profile('f_15ex','us_destroyer_fletcher',group='fleet')
        match, count = custom_battle_rules.prepare(room, p, catalog, p['selectedUnit'])
        self.assertEqual(match['unit'], 'f_15ex')
        self.assertIn('f_15ex', match['lineup'])
        self.assertGreater(count, 0)

    def test_pure_aircraft_custom_room(self):
        source = next(w['source'] for w in maps.load_catalog(root/'data/mode-worlds/catalog.json')['maps']
                      if w['id']=='africa_gulf_ndom_arcade_0')
        mission = {'difficulty':'arcade','isAirplanesAllowed':True,'isShipsAllowed':False,'maxRespawns':-2}
        room = dict(roomId='local',matchId='test',size=8,localMemberId=1,
                    public=dict(missionSource=source,mission=mission),
                    members=[dict(memberId=1,name='test',public=dict(operator=True,unit='f6f-3'))])
        p = self.profile('f6f-3','f_15ex',group='fleet')
        match, count = custom_battle_rules.prepare(room, p, catalog, 'f6f-3')
        self.assertEqual(match['unit'], 'f6f-3')
        self.assertEqual(match['lineup'], ['f6f-3', 'f_15ex'])
        self.assertTrue(match['navalPlayerAir'])
        self.assertGreater(count, 0)

    def test_pure_aircraft_ec_lineup_uses_free_aircraft(self):
        p = self.profile('f6f-3','f_15ex',group='fleet')
        match = modes.make_match(p, catalog, 'offline_fleet_arcade', 'f6f-3', random.Random(3))
        match.update(navalEC=True, navalECArmy=1)
        unit = modes.prepare_naval_ec(match, catalog)
        self.assertEqual(unit, 'f6f-3')
        active = {'modeRules': match, 'country': 'country_usa'}
        spawn_points.initialize_naval_ec(active, catalog)
        quotes = active['spawnPoints']['quotes']
        policy = compat.naval_ec_spawn_points(match)
        self.assertEqual(quotes['f6f-3']['cost'], 0)
        self.assertEqual(quotes['f_15ex']['cost'], policy['air'])
        self.assertEqual(active['spawnPoints']['balance'], policy['initial'])
        self.assertTrue(modes.can_spawn(active, 'f6f-3', catalog))
        self.assertEqual(spawn_points.spend(active, 'f6f-3', 'life:0'), 0)
        self.assertEqual(active['spawnPoints']['balance'], policy['initial'])


if __name__ == '__main__':
    if len(sys.argv)!=2:
        raise SystemExit(__doc__)
    from test_backend263 import stage
    with TemporaryDirectory(prefix='fleet-player-') as tmp:
        root=Path(tmp)
        source=Path(sys.argv.pop()).resolve(strict=True)
        stage(source,root)
        shutil.copyfile(source/'data/arcade-naval-spawns.json',root/'data/arcade-naval-spawns.json')
        import service, bots, maps, modes, custom_battle_rules, spawn_layouts, spawn_points
        import ai_loadout_compat as compat
        catalog=json.loads((root/'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

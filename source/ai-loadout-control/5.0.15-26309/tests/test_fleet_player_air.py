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
        self.assertEqual(m['lineup'],['f6f-3','us_destroyer_fletcher'])
        p['selectedUnit']='f_15ex'
        self.assertEqual(self.match(p)['unit'],'us_destroyer_fletcher')
        doc = {'realistic':{'fleet':{'navalAir':{'enabled':False}}}}
        with patch.object(compat,'weights_document',return_value=doc):
            p['selectedUnit']='f6f-3'
            self.assertEqual(self.match(p)['unit'],'us_destroyer_fletcher')
            with self.assertRaises(ValueError):
                self.match(self.profile('f6f-3'))
            self.assertTrue(self.match(self.profile('f6f-3'),'arcade')['navalPlayerAir'])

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


if __name__ == '__main__':
    if len(sys.argv)!=2:
        raise SystemExit(__doc__)
    from test_backend263 import stage
    with TemporaryDirectory(prefix='fleet-player-') as tmp:
        root=Path(tmp)
        source=Path(sys.argv.pop()).resolve(strict=True)
        stage(source,root)
        shutil.copyfile(source/'data/arcade-naval-spawns.json',root/'data/arcade-naval-spawns.json')
        import service, bots, maps, modes, custom_battle_rules
        import ai_loadout_compat as compat
        catalog=json.loads((root/'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

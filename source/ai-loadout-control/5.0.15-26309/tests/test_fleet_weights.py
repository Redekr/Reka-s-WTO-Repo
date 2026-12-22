"""Offline replay of the two reported naval matches. No live profile access."""
from pathlib import Path
import sys, json, shutil, unittest
from tempfile import TemporaryDirectory
from collections import Counter
from unittest.mock import patch
from test_backend263 import stage

@unittest.skipUnless(__name__ == '__main__', 'needs WOP static catalogs')
class FleetWeights(unittest.TestCase):
    def setUp(self):
        self.section = dict(ally={'torpedo_boat':50,'gun_boat':50,'cruiser':0,'destroyer':0},
                            enemy={'torpedo_boat':32.3,'gun_boat':67.7},
                            fallback={'ally':'auto','enemy':'auto'},navalAir={'enabled':True,'maxPerTeam':2})
        self.rules = dict(group='fleet', id='offline_fleet_arcade', difficulty='arcade', era='ww2',
                          battleRating=4.7,minBattleRating=4.3,maxBattleRating=5.3,maxLives=3,
                          countries={'1':['country_usa','country_france','country_ussr','country_britain'],
                                     '2':['country_germany','country_italy','country_japan']},
                          unit='us_destroyer_farragut_1942',map={'id':'fuego_islands_newbie_ndom_arcade_0'})
    def plan(self, count=31):
        m=self.rules
        m['lineup']=[m['unit']]
        doc={'compatPriority':{'vehicleRatio':False},'arcade':{'fleet':self.section}}
        with patch.object(compat,'weights_document',return_value=doc):
            plan=bots.plan({'selectedUnit':m['unit']},catalog,count,m)
        self.profile={'activeBattle':dict(id='test',modeRules=m,botPlan=plan)}
        return {t['name']:t['players'] for t in plan['teams']}
    def check_boats(self, teams):
        for side,players in teams.items():
            first=Counter(compat._fleet_kind(p['unit'],catalog[p['unit']]) for p in players)
            print(self.rules['map']['id'],side,first)
            expected=len(players)*self.section[side]['torpedo_boat']/100
            self.assertLessEqual(abs(first['torpedo_boat']-expected),.5)
            self.assertEqual(len({tuple(p['spawnTm'][3]) for p in players}),len(players))
            for p in players:
                for n in p['lineup']:
                    if catalog[n]['shopGroup']!='aviation':
                        self.assertIn(compat._fleet_kind(n,catalog[n]),('torpedo_boat','gun_boat'))
                for _ in range(2):
                    if p.get('departed'):break
                    bots.advance(self.profile,dict(battleId='test',botId=p['id'],lifeIndex=p['lifeIndex'],confirmedDead=True,missionTime=50),catalog)
                    self.assertIn(catalog[p['unit']]['shopGroup'],('boats','aviation'))
    def test_fuego(self):
        self.check_boats(self.plan())
    def test_moresby_layout_only(self):
        data=source/'data/mode-worlds/wop_ec_berths.json'
        if not data.exists():self.skipTest('Optional EC geometry missing')
        self.rules.update(unit='germ_sub_type_7',minBattleRating=5.7,maxBattleRating=6.7,battleRating=6.0,map={'id':'wop_ec_moresby_arcade'})
        m=self.rules['countries'];m['1'],m['2']=m['2'],m['1']
        with patch.dict(bots.spawn_layouts.native_layouts(),{'wop_ec_moresby_arcade':json.loads(data.read_bytes())}):
            self.check_boats(self.plan(23))
    def test_strict_and_floor(self):
        self.rules.update(minBattleRating=5.7,maxBattleRating=6.7)
        self.section['fallback']['enemy']='none'
        with self.assertRaisesRegex(ValueError,'敌方'): self.plan()
        self.section['fallback']['enemy']='auto'
        self.section['brRange']={'enemy':{'min':5.7,'max':6.7}}
        with self.assertRaisesRegex(ValueError,'敌方'): self.plan()
    def test_picks(self):
        self.section['vehiclePicks']={'ally':{'enabled':True,'units':{'us_destroyer_farragut_1942':1,'us_pt6':0}}}
        self.section['brRange']={'ally':{'min':1,'max':6}}
        for p in self.plan()['ally']:
            self.assertEqual([n for n in p['lineup'] if catalog[n]['shopGroup']!='aviation'],['us_destroyer_farragut_1942'])
    def test_air_only_ignores_surface(self):
        self.section['navalAir']['startMode']={'enemy':'airOnly'}
        self.section['enemy']={'cruiser':0}
        self.assertTrue(all(catalog[n]['shopGroup']=='aviation' for p in self.plan()['enemy'] for n in p['lineup']))

if __name__=='__main__':
    source=Path(sys.argv.pop()).resolve(strict=True)
    with TemporaryDirectory() as d:
        root=Path(d);stage(source,root)
        shutil.copyfile(source/'data/arcade-naval-spawns.json',root/'data/arcade-naval-spawns.json')
        import bots,ai_loadout_compat as compat
        catalog=json.loads((root/'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

"""Per-sortie spawn-point ledger using the shipped respawn configuration.

The local cost adapter is versioned independently of SL/RP rewards. The client
does not ship the official server's get_unit_spawn_score implementation, so its
base-cost rounding remains a local policy subject to gameplay validation.
"""
from functools import lru_cache
import math
from pathlib import Path
from dynamic_battle_ratings import DATA as DYNAMIC_BR, MATCH_KEY
from schema_compat import load_catalog_tolerant

POLICY_VERSION=1


@lru_cache(maxsize=1)
def data():
    catalog = load_catalog_tolerant(
        Path(__file__).resolve().parents[1] / "data/respawn-support-catalog.json",
        name="respawn-support-catalog",
        required_types={
            "respawnPoints": dict, "supportPresets": list, "ucavRules": dict,
            "droneUnits": dict, "spawnScoreMultiplier": (int, float),
        },
        known_top_keys={
            "additionalVehicleSource", "battleRatingSource", "clientVersion", "economicRankMax",
            "economicRankSemantics", "schemaVersion", "sources", "supportFeature", "supportPresetMode",
            "supportUnits", "tankSupportUcavModification", "tankSupportUcavModifications", "unitFieldPolicy",
            "units", "unitsMissingFromMainCatalog",
        },
        entry_container="units",
        known_entry_keys={
            "country", "defaultBeltParam", "economicRank", "economicRankArcade", "economicRankHistorical",
            "economicRankShipArcade", "economicRankShipHistorical", "economicRankSimulation",
            "economicRankTankHistorical", "economicRankTankSimulation", "inShop", "isPresentInShop",
            "killStreak", "mainCatalogGroup", "modifications", "numSpawnsPerBattleArcade",
            "numSpawnsPerBattleHistorical", "numSpawnsPerBattleSimulation", "presentInMainCatalog",
            "rank", "showOnlyWhenBought", "spawnType", "supportGroups", "unitClass", "unitMoveType", "weapons",
        },
    )
    for unit, rules in DYNAMIC_BR.items():
        native = catalog['units'].get(unit)
        if native is not None:
            native.setdefault('weapons', {}).update(rules.get('weaponsForSpawnPoints', {}))
    return catalog


def enabled(active):
    return bool(active and active.get('spawnPoints',{}).get('enabled'))


def bots_enabled(active):
    state = (active or {}).get('spawnPoints', {})
    if state.get('navalEC'):return False
    return bool(state.get('enabled') or state.get('botsEnabled'))


def _account_enabled(active, account):
    if (active or {}).get('spawnPoints', {}).get('navalEC'):
        return enabled(active) and (account is None or account is active['spawnPoints'])
    return enabled(active) if account is None else bots_enabled(active)


def initialize_naval_ec(active, catalog):
    # Offline EC test policy, not a reconstruction of the server economy.
    # Minimum surface BR is always free; in a pure-aircraft line-up the lowest
    # BR aircraft is the free reference sortie instead. Step/cap/air/initial
    # values come from the controller's EC settings (defaults preserve the
    # original 450/50/450/653).
    import modes
    import ai_loadout_compat
    mode = active['modeRules']
    if not modes.is_naval_ec(mode):
        raise ValueError('Not a naval EC battle')
    policy = ai_loadout_compat.naval_ec_spawn_points(mode)
    steps = modes.naval_surface_steps(mode, catalog)
    floor = min(steps.values()) if steps else 0
    free_air = None if steps else modes.naval_ec_free_aircraft(mode, catalog)
    if not steps and (free_air is None or mode.get('navalPlayerAir') is not True):
        raise ValueError('海战无间断编队没有可用的水面舰艇或飞机。')
    quotes = {}
    for name in mode['lineup']:
        if name in steps:
            cost = min(policy['surfaceCap'], policy['surfaceStep'] * (steps[name] - floor))
        elif catalog[name]['shopGroup'] == 'aviation':
            cost = 0 if name == free_air else policy['air']
        else:
            raise ValueError('Invalid naval EC lineup')
        quotes[name] = dict(cost=cost, baseCost=cost, type=catalog[name]['shopGroup'],
                            weaponMultiplier=1.0, repeatMultiplier=1.0, fixedCost=True)
    active['spawnPoints'] = dict(enabled=True, botsEnabled=False, navalEC=True,
                                 initial=policy['initial'], balance=policy['initial'], earned=0, spent=0,
                                 country=active['country'],
                                 spawnCounts={}, spawns={}, quotes=quotes, policyVersion=POLICY_VERSION,
                                 supportOffers=[], nuclearOffersByCountry={})


def initialize(active, *, bots_only=False):
    if active.get('modeRules',{}).get('id')!='offline_army_realistic':
        raise ValueError('Spawn points require Ground Realistic mode')
    initial=int(data()['respawnPoints']['base_respawn_points_coef'])
    def account(country):
        return dict(initial=initial,balance=initial,earned=0,spent=0,spawnCounts={},spawns={},country=country)
    active['spawnPoints']={'enabled':not bots_only,'policyVersion':POLICY_VERSION,**account(active['country'])}
    if bots_only:
        active['spawnPoints']['botsEnabled'] = True
    active['modeRules']['sessionEconomicRank']=economic_rank(active)
    for team in active.get('botPlan',{}).get('teams',[]):
        for bot in team['players']:
            if bot.get('lanMemberId') is None:
                bot['spawnPoints']=account(bot['country'])
    refresh_quotes(active)


def interpolate(points,value):
    points=sorted(points)
    if not points:return 1.0
    if value<=points[0][0]:return float(points[0][1])
    for (x0,y0),(x1,y1) in zip(points,points[1:]):
        if value<=x1:return y0+(y1-y0)*(value-x0)/(x1-x0)
    return float(points[-1][1])


def _values(value):
    return value if isinstance(value,list) else [] if value is None else [value]


def _custom_weapon_capacity(definitions):
    """Combine each component's largest native quantity per hardpoint."""
    total = {}
    for block in _values(definitions.get('custom_presets')):
        for slot in _values(block.get('slot')):
            maximum = {}
            for preset in slot.values():
                if not isinstance(preset, dict):
                    continue
                for name, count in preset.items():
                    if name in definitions and type(count) in (int, float) and count > 0:
                        maximum[name] = max(maximum.get(name, 0), count)
            for name, count in maximum.items():
                total[name] = total.get(name, 0) + count
    return total


def weapon_multiplier(unit,weapon='',bullets=(),custom=None):
    """Port of ranks_common_shared.nut's weapon/belt multiplier calculation."""
    d=data();u=d['units'][unit];unit_class=u['unitClass']
    config=d['respawnPoints']['WeaponMul']
    def parameter(name):
        for key in (unit,unit_class,'Common'):
            if name in config.get(key,{}):return config[key][name]
        return None
    definitions=u.get('weapons',{})
    # The native tank deployment selector uses this shared placeholder, while
    # wpcost names the real default after the model (sometimes its master model).
    # Resolve only this documented ground alias; arbitrary presets still fail.
    if (weapon == 'tank_weapon_preset_default' and weapon not in definitions
            and u.get('mainCatalogGroup') == 'army'):
        defaults = [name for name in definitions if name.endswith('_default')]
        if len(defaults) == 1:
            weapon = defaults[0]
        elif len(definitions) == 1:
            # Some native tank destroyers use their bare unit ID as the
            # only preset, including Dicker Max and Sturer Emil.
            weapon = next(iter(definitions))
        elif not definitions:
            weapon = ''
    if custom:
        if not isinstance(custom,dict) or len(custom)>32:raise ValueError('Invalid custom spawn loadout')
        selected=[]
        capacity = None
        for name,count in custom.items():
            if name not in definitions or type(count) is not int or count < 1:
                raise ValueError('Unknown custom spawn weapon')
            if count > 200:
                # Countermeasure pods can declare hundreds of charges in one
                # slot, and the deployment UI aggregates matching components.
                if capacity is None:
                    capacity = _custom_weapon_capacity(definitions)
                if count > capacity.get(name, 0):
                    raise ValueError('Unknown custom spawn weapon')
            selected.append((definitions[name],count))
    elif weapon:
        if weapon not in definitions:raise ValueError('Unknown spawn weapon preset')
        selected=[(definitions[weapon],1)]
    else:selected=[]
    mass={name:sum(float(w.get(name,0))*count for w,count in selected) for name in
          ('totalBombRocketMass','totalNapalmBombMass','totalGuidedBombMass','totalTorpedoMass')}
    attrs=lambda name:[v for w,_count in selected for v in _values(w.get(name))]
    ordinary=1.0;ordinary_cap=1.0
    for attr,key in (('totalBombRocketMass','BombRocketWeapon'),('totalNapalmBombMass','NapalmBombWeapon'),
                     ('totalTorpedoMass','TorpedoWeapon')):
        points=(parameter(key) or {}).get('mass',[])
        if mass[attr]>0 and points:
            ordinary+=interpolate(points,mass[attr])-1
            ordinary_cap=max(ordinary_cap,points[-1][1])
    weapon_mul=min(ordinary,ordinary_cap)
    points=(parameter('GuidedBombWeapon') or {}).get('mass',[])
    if mass['totalGuidedBombMass']>0 and points:
        types=attrs('guidedBombVisibilityType');factors=parameter('GuidedBombVisibilityTypeMul') or {}
        visibility=max([1.0]+[float(factors.get(v,0)) for v in types])
        weapon_mul=max(weapon_mul,interpolate(points,mass['totalGuidedBombMass'])*visibility)
    atgm=attrs('atgmVisibilityType')
    if atgm:
        factors=parameter('AtgmVisibilityTypeMul') or {}
        weapon_mul=max([weapon_mul]+[float(factors.get(v,0)) for v in atgm])
        distance=max([0]+[float(w.get('atgmMaxDistance',0)) for w,_ in selected])
        points=(parameter('AtgmMaxDistanceMul') or {}).get('dist',[])
        if distance>0 and points:weapon_mul*=interpolate(points,distance)
        if any(w.get('atgmHasProximityFuse',False) for w,_ in selected):
            weapon_mul*=float(parameter('atgmHasProximityFuseMul') or 1)
    factors=parameter('AamGuidanceTypeMul') or {}
    weapon_mul=max([weapon_mul]+[float(factors.get(v,0)) for v in attrs('aamGuidanceType')])
    rocket_tnt=max([0]+[float(w.get('maxRocketTntMass',0)) for w,_ in selected])
    if parameter('largeRocketTntMass') is not None and rocket_tnt>=parameter('largeRocketTntMass'):
        weapon_mul=max(weapon_mul,float(parameter('largeRocketMul') or 1))
    if not isinstance(bullets,(list,tuple)) or len(bullets)>16:raise ValueError('Invalid spawn ammunition')
    belt_mul=1.0
    for bullet in bullets:
        if not isinstance(bullet,str):raise ValueError('Invalid spawn ammunition name')
        definition=u.get('modifications',{}).get(bullet,u.get('defaultBeltParam',{}).get(bullet,{}))
        belt_mul+=float(definition.get('spawnCostMul',1))-1
    return 1.0+(weapon_mul-1.0)+(belt_mul-1.0)


def economic_rank(active):
    # Native economic ranks enumerate the 1.0,1.3,1.7,2.0... BR steps.
    return max(0,int(round((active['modeRules']['maxBattleRating']-1)*3)))


def nuclear_offers(rank, country):
    for band in data()['supportPresets']:
        low,high=band['rankRange']
        if not low<=rank<=high:continue
        for native in _values(band.get(country)):
            yield dict(unit=native['unitName'],weapon=native['weapon'],kind='nuclear',
                       cost=band['spawnScoreToUse'],showAt=band['spawnScoreToShow'],
                       airSpawn=high<=24, country=country,rankRange=[low,high])


def support_offers(active,country=None):
    if (active or {}).get('spawnPoints', {}).get('navalEC'):return []
    if not (enabled(active) or (country is not None and bots_enabled(active))):return []
    country=country or active['country'];rank=economic_rank(active)
    result=list(nuclear_offers(rank, country))
    rules=data()['ucavRules'];mode=active['modeRules']
    minimum=mode.get('minMRankForUcav',rules['minimumSessionEconomicRankDefault'])
    if not mode.get('disableUcavSpawn',rules['disabledDefault']) and rank>=minimum:
        drones=[(name,definition) for name,definition in data()['droneUnits'].items()
                if definition.get('country')==country and definition.get('nativeTags',{}).get('type_strike_ucav')]
        drones.sort(key=lambda item:('_killstreak' not in item[0],item[0]))
        if drones:
            name,definition=drones[0]
            preset=next((w for w in definition['weapons'] if w.endswith('_default')),None)
            if preset is not None:
                policy = load_catalog_tolerant(
                    Path(__file__).resolve().parents[1] / 'data/respawn-support-policy.json',
                    name='respawn-support-policy', required_types={'strikeUav': dict}, known_top_keys=(),
                )
                price=policy['strikeUav']['defaultLoadoutCost']
                result.append(dict(unit=name,weapon=preset,kind='strike_uav',cost=price,showAt=0,
                                   country=country,minimumSessionEconomicRank=minimum))
    return result


def quote(active,unit,loadout=None,account=None):
    if not _account_enabled(active,account):return {'cost':0,'baseCost':0,'type':'','weaponMultiplier':1.0}
    if active['spawnPoints'].get('navalEC'):
        value = active['spawnPoints']['quotes'].get(unit)
        if value is None:raise ValueError('当前海战编队没有该载具')
        return dict(value)
    d=data();u=d['units'].get(unit)
    if not u:raise ValueError('Unknown spawn-point vehicle')
    account=account or active['spawnPoints'];loadout=loadout or {}
    offer=next((v for v in support_offers(active,account.get('country')) if v['unit']==unit),None)
    if offer:
        if loadout.get('weapon') and loadout['weapon']!=offer['weapon']:
            raise ValueError('Support vehicle requires its offered native loadout')
        return {'cost':offer['cost'],'baseCost':offer['cost'],'type':offer['kind'],'weaponMultiplier':1.0,
                'repeatMultiplier':1.0,'fixedCost':True}
    cfg=d['respawnPoints']['TankHistorical'];cls=u['unitClass']
    coefficients=cfg['respawn_cost_mul_by_exp_class']
    coefficient=coefficients.get(unit,coefficients.get(cls))
    if coefficient is None:raise ValueError('Unsupported spawn-point vehicle class')
    is_air=cls in ('exp_fighter','exp_bomber','exp_assault','exp_helicopter')
    # Ground RB has its own native aircraft/heli economic ranks. Generic Air
    # RB ranks can overprice a mixed-lineup aircraft by several BR steps.
    rating=1+float(u.get('economicRankTankHistorical',u['economicRankHistorical']))/3
    if unit in DYNAMIC_BR and MATCH_KEY in active['modeRules']:
        ranks = DYNAMIC_BR[unit]['baseSteps']
        base_rank = ranks.get('army', {}).get('realistic', ranks['realistic'])
        selected_steps = active['modeRules'].get(MATCH_KEY, {}).get(unit, 0) if account is active['spawnPoints'] else 0
        rating = 1 + (base_rank + selected_steps) / 3
    gap=min(float(cfg['max_br_diff']),max(0,active['modeRules']['maxBattleRating']-rating))
    base=d['respawnPoints']['base_respawn_points_coef']*coefficient*(1-gap*cfg['br_diff_mul_Air' if is_air else 'br_diff_mul_Tank'])
    # The missing official server base adapter is represented explicitly by a
    # local nearest-ten policy; native weapon and repeat factors stay exact.
    base=max(10,int(math.floor(base/10+.5))*10)
    spawn_type=u.get('spawnType') or cls
    repetitions=account.get('spawnCounts',{}).get(spawn_type,0)
    repeat=(1+repetitions)**float(cfg['spawn_pow'])
    multiplier=weapon_multiplier(unit,loadout.get('weapon',''),loadout.get('bullets',()),loadout.get('custom'))
    scout_mul=(account.get('scoutCostMultiplier',1.0) if is_air and unit in active['modeRules']['lineup'] else 1.0)
    cost=int(math.floor(base*repeat*multiplier*scout_mul+.5))
    return {'cost':cost,'baseCost':base,'type':spawn_type,'weaponMultiplier':multiplier,'repeatMultiplier':repeat,'scoutMultiplier':scout_mul}


def earn(active,event_id,score,account=None):
    if not _account_enabled(active,account):return
    if type(score) is not int or not 0<=score<=10000:raise ValueError('Invalid spawn-point action score')
    account=account or active['spawnPoints']
    ledger=account.setdefault('actions',{})
    amount=int(math.floor(score*float(data()['spawnScoreMultiplier'])+.5))
    if event_id in ledger:
        if ledger[event_id]!=amount:raise ValueError('Spawn-point event already recorded differently')
        return
    ledger[event_id]=amount;account['balance']+=amount;account['earned']+=amount


def spend(active,unit,life_id,loadout=None,account=None):
    if not _account_enabled(active,account):return 0
    account=account or active['spawnPoints']
    spawns=account['spawns']
    if life_id in spawns:
        if spawns[life_id]['unit']!=unit:raise ValueError('Spawn life already charged for another vehicle')
        return spawns[life_id]['cost']
    cost=quote(active,unit,loadout,account)
    if cost['cost']>account['balance']:raise ValueError('重生点不足')
    account['balance']-=cost['cost'];account['spent']+=cost['cost']
    account['spawnCounts'][cost['type']]=account['spawnCounts'].get(cost['type'],0)+1
    spawns[life_id]={'unit':unit,**cost}
    return cost['cost']


def refresh_quotes(active):
    if not bots_enabled(active):return
    state=active['spawnPoints']
    state['supportOffers']=support_offers(active)
    countries = {bot['country'] for team in active.get('botPlan', {}).get('teams', [])
                 for bot in team['players']}
    rank = economic_rank(active)
    state['nuclearOffersByCountry'] = {
        country: next(nuclear_offers(rank, country), None) for country in sorted(countries)
    }
    if not enabled(active):
        return
    state['quotes']={unit:quote(active,unit) for unit in active['modeRules']['lineup']}
    for offer in state['supportOffers']:
        state['quotes'][offer['unit']]=quote(active,offer['unit'])


def discount_after_scout_kill(active, has_airstrike, uav=False, count=1, account=None):
    if not enabled(active):return
    state=active['spawnPoints'] if account is None else account
    discount=.14 if has_airstrike else .07
    if uav:
        discount*=.5
    state['scoutCostMultiplier']=state.get('scoutCostMultiplier',1.0)*(round(1-discount,3)**count)
    if account is None:
        refresh_quotes(active)

# AI-LOADOUT-COMPAT-HOOK: v1 spawn_points
# Installed by 离线战局控制台 4.1.0; uninstall with the tool to restore this file.
try:
    import ai_loadout_compat
    ai_loadout_compat.install_spawn(globals())
except Exception:
    pass

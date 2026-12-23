"""Version 1 bot planning hook; vehicle control stays in the native game AI."""
import hashlib,random
import math
import spawn_points
import spawn_layouts
import ai_loadouts
import air_bots
import battle_backups
import great_war
import infantry
import task_actor_roster
from squadrons import nickname_key
from modes import bot_vehicle_allowed, primary_groups, vehicle_rating, rating_step
from dynamic_battle_ratings import required_steps
from pathlib import Path
from functools import lru_cache
from schema_compat import load_catalog_tolerant
NAME_POOL = load_catalog_tolerant(
    task_actor_roster.roster.project_root() / 'data/ai-names.json', name='ai-names',
    required_types={'names': list}, known_top_keys={'source', 'capturedAt', 'from', 'to', 'complete', 'count', 'imports'},
)['names']
NAME_INDEX = {nickname_key(name):index for index,name in enumerate(NAME_POOL)}
LANGUAGES=('zh','en','ru','de','fr','es','ja','pt')
REGULAR_TITLES=('title_promising_pilot','title_experienced_pilot','title_hornet',
                'title_demolition_man','title_champion','title_nine_lived',
                'title_anarchist','title_aaa','title_tank','title_tank_experienced')
PREMIUM_TITLES=('title_promising_pilot','title_nine_lived','title_anarchist','title_aaa','title_tank')

def title_for(persona, seed):
    # Stable local identity, native title IDs; never staff/event-only titles.
    pool=('title_god_of_war','title_lord_of_the_night') if persona=='veteran' else PREMIUM_TITLES if persona=='premium' else REGULAR_TITLES
    return random.Random(seed ^ 0x7469746c).choice(pool)

def identity(name):
    digest=hashlib.sha256(name.casefold().encode('utf8')).digest()
    roll=int.from_bytes(digest[9:13],'little')%100
    result = {'id':'bot-'+digest[:8].hex(),'language':LANGUAGES[digest[8]%len(LANGUAGES)],
        'persona':'veteran' if roll<20 else 'premium' if roll<50 else 'regular',
        'profileSeed':int.from_bytes(digest[13:17],'little'),
        'localUserId':str(2_000_000_000+int.from_bytes(digest[:6],'little'))}
    result['title']=title_for(result['persona'],result['profileSeed'])
    return result

INTERFACE = {
    "interfaceVersion": 1,
    "provider": "native-ai-v1",
    "planningEndpoint": "/v1/bots/plan",
    "authentication": "X-WTOFFLINE-Token",
    "supports": ["team-size", "vehicle-selection", "skill-level", "display-names"],
}


def ground_doctrine():
    """Read the enabled aiDoctrine policy without importing mod_loader eagerly."""
    import mod_loader
    doctrine = mod_loader.ACTIVE_POLICY.get("aiDoctrine")
    if isinstance(doctrine, dict):
        return doctrine.get("ground", {})
    if mod_loader.ACTIVE_POLICY.get("adaptiveGroundAi"):
        return mod_loader.BUILTIN_GROUND_AI_DOCTRINE["ground"]
    return {}


def doctrine_tactic(ground, index, team_size):
    """Map a bot index inside its team to capture/guerrilla per the mod doctrine.

    CaptureRatio selects the first N bots of a team for the capture group; the
    rest are guerrillas. AA vehicles never enter this grouping (handled by the
    caller). Returns None when no doctrine is enabled.
    """
    if not ground.get("enabled", False) or not isinstance(team_size, int) or team_size <= 0:
        return None
    capture_count = int(round(team_size * float(ground.get("captureRatio", 0.5))))
    if index < capture_count:
        return "capture"
    mode = ground.get("guerrillaMode", "flank")
    if mode == "mixed":
        return "flank" if (index - capture_count) % 2 == 0 else "overwatch"
    return mode

def plan(profile, catalog, bot_count=None, match=None, *, reserved_names=()):
    options = profile.get("options", {})
    name_pool = ([name for name in NAME_POOL if nickname_key(name) not in reserved_names]
                 if reserved_names else NAME_POOL)
    if match and match.get('group') == 'army':
        match['disableAiSpaa'] = options.get('disableAiSpaa') is True
    maximum_difficulty = (match or {}).get("matchServer") == "SA"
    if maximum_difficulty:
        options = {**options, "botDifficulty": "ace", "airAiDifficulty": dict.fromkeys(air_bots.ERAS, 2),
                   "groundAiDifficulty": {side: {"preset": "hardcore"} for side in ("enemy", "ally")}}
    if task_actor_roster.applies(match):
        plan = task_actor_roster.plan(profile, catalog, bot_count, match, name_pool, identity)
        import mod_loader
        if maximum_difficulty or mod_loader.ACTIVE_POLICY.get("adaptiveGroundAi"):
            import ground_ai_difficulty
            return ground_ai_difficulty.configure_roster(plan, match, options)
        doctrine = ground_doctrine()
        for team in plan["teams"]:
            ground = [bot for bot in team["players"] if not bot["antiAir"]]
            for index, bot in enumerate(ground):
                bot["tactic"] = doctrine_tactic(doctrine, index, len(ground)) or bot["tactic"]
        return plan
    count = options.get("botCount", 15) if bot_count is None else bot_count
    if type(count) is not int or not 0 <= count <= 63:
        raise ValueError("Invalid bot count")
    if match and match.get('id') in air_bots.MODES:
        match['airAi'] = air_bots.settings(match, options)
    cooperative = bool(match and match.get('cooperative'))
    great_war_event = great_war.is_event(match)
    infantry_event = infantry.is_event(match)
    if cooperative:
        # The client assault templates reserve wing 01 for the human and 02–08 for allies.
        count = 7
    skill = {"rookie": 1, "normal": 2, "veteran": 3, "ace": 4}[options.get("botDifficulty", "normal")]
    vehicle = profile.get("selectedUnit", "us_m2a4")
    if vehicle not in catalog:
        raise ValueError("Unknown bot planning vehicle")
    if not match and not bot_vehicle_allowed(options, catalog[vehicle]):
        country = catalog[vehicle]['country']
        difficulty = options.get('difficulty', 'arcade')
        br = vehicle_rating(vehicle, catalog[vehicle], difficulty, 'army')
        candidates = (name for name, unit in catalog.items() if unit.get('shopGroup') == 'army'
                      and unit.get('inShop') and bot_vehicle_allowed(options, unit))
        vehicle = min(candidates, key=lambda name: (catalog[name]['country'] != country,
            abs(vehicle_rating(name, catalog[name], difficulty, 'army') - br), name))
    if reserved_names:
        names = random.SystemRandom().sample(name_pool, count)
    else:
        exclude = NAME_INDEX.get(nickname_key(profile.get('name','')))
        indices = random.SystemRandom().sample(range(len(NAME_POOL) - (exclude is not None)), count)
        names = [NAME_POOL[i + (exclude is not None and i >= exclude)] for i in indices]
    enemy = 0 if cooperative else (count+1)//2
    rng=random.SystemRandom()
    separate_spawns = None
    naval_settings = None
    surface_match = match
    if match and match.get('group') == 'fleet' and not great_war_event and not infantry_event:
        from ai_loadout_compat import naval_air_settings
        naval_settings = naval_air_settings(match)
        if match.get('navalSurfaceBR') and 'customSettings' not in match:
            surface_match = {**match, **match['navalSurfaceBR']}
    if match and match.get('map') and not great_war_event and not infantry_event and (
            match['id'] == spawn_layouts.AIR_ARCADE or match['group'] == 'fleet'):
        separate_spawns = spawn_layouts.SpawnLayout(match, catalog)
        if match.get('navalPlayerAir') and not separate_spawns.player:
            # publish() requires a reference matrix. A player with no ship
            # uses the airborne area, not this berth, so don't consume a slot.
            separate_spawns.player['aviation'] = [_naval_anchors(separate_spawns, 1)[0]]

    presence_states = {}

    def players(values,army):
        result=[]
        presence = None
        presence_state = None
        if match and match.get('group') == 'fleet' and not great_war_event and not infantry_event:
            from ai_loadout_compat import naval_presence_settings
            presence = naval_presence_settings(match, army)
        only_air = presence is None and _naval_start_mode(naval_settings, army) == 'airOnly'
        fleet = None
        if (values and presence is None and match and match.get('group') == 'fleet'
                and not (only_air or great_war_event or infantry_event)):
            from ai_loadout_compat import fleet_surface_policy
            fleet = fleet_surface_policy(surface_match, catalog, army)
        presence_specs = None
        if presence is not None:
            presence_specs, presence_state = _naval_presence_specs(
                presence, match, catalog, army, len(values), surface_match, naval_settings)
            presence_states[str(army)] = presence_state
            values = values[:len(presence_specs)]
        remaining = {}
        if only_air and values:
            # Use surface geometry as a reference only. Keep the player's
            # native reservations and don't require any legal AI ships.
            anchors = _naval_anchors(separate_spawns, army)
        top_count = int(match is not None and army == 1
                        and abs(match['battleRating'] - match['maxBattleRating']) < .01)
        for index,name in enumerate(values):
            bot={'name':name,**identity(name),'army':army,
                'squadId':-1,
                'openingRadioAt':rng.randint(3,18) if profile.get('group')=='army' and rng.randrange(100)<5 else None}
            if great_war_event:
                great_war.configure_bot(bot, index, len(values), match, catalog)
            elif infantry_event:
                infantry.configure_bot(bot, index, len(values), match, catalog)
            elif only_air:
                anchor = anchors[index % len(anchors)]
                bot.update(actor=f"{'ally' if army==1 else 'enemy'}_{index}",
                           skill=skill if maximum_difficulty else {'veteran':3, 'premium':1}.get(bot['persona'], 2),
                           lifeIndex=0, trait='none', tactic='capture', era=match['era'], routeIndex=index%3,
                           spawnTm=spawn_layouts.pose(anchor['tm'], anchor['tm'][3]), spawnArea=anchor['name'])
            elif match:
                eligible_groups = separate_spawns.available_surface_groups(army) \
                    if separate_spawns is not None and not separate_spawns.air else None
                allow_top = cooperative or 'customSettings' in match or top_count < 4
                lineup = None
                if fleet is not None:
                    lineup = _fleet_lineup(fleet, catalog, eligible_groups, len(values)-index,
                                           remaining, allow_top, bot['persona'], rng)
                if presence_specs is not None:
                    spec = presence_specs[index]
                    # Target-presence entries are an explicit choice for both
                    # teams. They must not be validated against the automatic
                    # AI vehicle pool/BR window, and aircraft must not reserve
                    # a surface berth before being converted to an aircraft.
                    bot.update(
                        actor=f"{'ally' if army == 1 else 'enemy'}_{index}",
                        skill=skill if maximum_difficulty else
                        {'veteran': 3, 'premium': 1}.get(bot['persona'], 2),
                        lifeIndex=0, trait='none', tactic='capture', era=match['era'],
                        routeIndex=index % 3)
                    _apply_presence_bot(bot, spec, match, catalog, surface_match)
                    if separate_spawns is not None:
                        if spec['kind'] == 'air':
                            anchors = _naval_anchors(separate_spawns, army)
                            anchor = anchors[index % len(anchors)]
                            bot['spawnTm'] = spawn_layouts.pose(anchor['tm'], anchor['tm'][3])
                            bot['spawnArea'] = anchor['name']
                        else:
                            separate_spawns.place(bot)
                    bot['presenceManaged'] = True
                    bot['lineup'] = list(presence_state['lineup'])
                else:
                    configure_bot(bot, index, surface_match, catalog, rng, allow_top=allow_top,
                                  eligible_groups=eligible_groups, team_size=len(values), fleet_lineup=lineup)
                if maximum_difficulty:
                    bot['skill'] = skill
                if separate_spawns is not None and presence_specs is None:
                    separate_spawns.place(bot)
                if cooperative:
                    bot['actor'] = f"{match['playerWing']}{index + 2:02d}"
                if any(abs(vehicle_rating(n,catalog[n],match['difficulty'],match['group'])-surface_match['maxBattleRating'])<.01
                       for n in bot['lineup']):
                    top_count += 1
            result.append(bot)
        return result
    enemy_players = players(names[:enemy], 2)
    ally_players = players(names[enemy:], 1)
    teams = [
        {"name": "enemy", "army": 2, "count": len(enemy_players), "vehicle": vehicle, "skill": skill,
            "players": enemy_players},
        {"name": "ally", "army": 1, "count": len(ally_players), "vehicle": vehicle, "skill": skill,
            "players": ally_players},
    ]
    if separate_spawns is not None:
        separate_spawns.publish()
    result = {"interfaceVersion": 1, "provider": INTERFACE["provider"], "teams": teams}
    if presence_states:
        result["presenceState"] = presence_states
    if naval_settings is not None:
        configure_naval_air(result, match, catalog, naval_settings)
    return result


def _fleet_lineup(policy, catalog, groups, count, remaining, allow_top, persona, rng):
    """Hamilton quotas for the first life; subsequent slots respect the same berth and nation."""
    from ai_loadout_compat import fleet_surface_pools
    pools = fleet_surface_pools(policy, catalog, {'ships','boats'} if groups is None else groups, allow_top)
    if not pools:
        raise ValueError(f"海战{policy['side']} AI 没有符合设置的舰艇。请检查舰种权重、指定载具、国家、BR、兜底规则和地图泊位。")
    if not remaining or any(k not in pools and v for k,v in remaining.items()):
        total = sum(w for w, _ in pools.values())
        shares = {k: count * (w/total) for k,(w,_) in pools.items()}
        remaining.clear()
        remaining.update({k: int(value) for k,value in shares.items()})
        order = sorted(shares, key=lambda k: (shares[k]-remaining[k],rng.random()), reverse=True)
        for k in order[:count-sum(remaining.values())]:
            remaining[k] += 1
    keys = [k for k,v in remaining.items() if v]
    key = rng.choices(keys, weights=[remaining[k] for k in keys])[0]
    remaining[key] -= 1
    def choose(names):
        if policy['fallback']=='auto' and all(policy['ratings'][n] < policy['low']-.01 for n in names):
            best = max(policy['ratings'][n] for n in names)
            names = [n for n in names if policy['ratings'][n]==best]
        return rng.choice(names)
    first = choose(pools[key][1])
    group = catalog[first]['shopGroup']
    country = catalog[first]['country']
    size = rng.randint(6,8) if persona=='veteran' else rng.randint(1,2) if persona=='premium' else rng.randint(3,5)
    lineup = [first]
    for _ in range(1,size):
        available = {k:[n for n in names if n not in lineup and catalog[n]['shopGroup']==group
                        and catalog[n]['country']==country] for k,(_,names) in pools.items()}
        keys = [k for k,names in available.items() if names]
        if not keys:
            break
        key = rng.choices(keys, weights=[pools[k][0] for k in keys])[0]
        lineup.append(choose(available[key]))
    return lineup


def _presence_plane_choice(match, catalog, army, unit, index, ignore_countries=False):
    from ai_loadout_compat import naval_air_settings
    pools = _naval_sorties(match, catalog, army, [unit], ignore_br=True,
                           ignore_countries=ignore_countries)
    order = ('air_defense', 'ground_attack') if index % 2 else ('ground_attack', 'air_defense')
    for role in order:
        if pools.get(role):
            _name, weapon, _score = max(pools[role], key=lambda item: item[2])
            return {'weapon': weapon, 'selectedRole': role}
    return None


def _presence_unit_kind(match, catalog, army, unit, surface_match, air_settings,
                        ignore_countries=False):
    entry = catalog.get(unit)
    if not isinstance(entry, dict) or not entry.get('inShop') or entry.get('masterUnit') or entry.get('slaveUnits'):
        raise ValueError(f"海战目标队列中的 {unit} 不是可用的原生载具")
    if not ignore_countries and entry.get('country') not in match.get('countries', {}).get(str(army), ()):
        allowed_countries = match.get('countries', {}).get(str(army), ())
        raise ValueError(
            f"海战目标队列中的 {unit}（{entry.get('country', '未知国家')}）不属于本局该阵营；"
            f"该阵营允许国家：{', '.join(allowed_countries) or '无'}")
    group = entry.get('shopGroup')
    allowed_groups = match.get('customAllowedGroups')
    if allowed_groups is not None and group not in allowed_groups:
        raise ValueError(f"海战目标队列中的 {unit} 被本房间的载具类型设置禁用")
    if group in ('boats', 'ships'):
        if not bot_vehicle_allowed(surface_match, entry):
            raise ValueError(f"海战目标队列中的 {unit} 被本局规则禁用")
        return 'ship'
    if group == 'aviation' and entry.get('class') in ('exp_fighter', 'exp_assault', 'exp_bomber'):
        if air_settings is None:
            raise ValueError(f"海战目标队列包含飞机 {unit}，请先启用海战航空兵")
        if not any(_naval_sorties(match, catalog, army, [unit], ignore_br=True,
                                  ignore_countries=ignore_countries).values()):
            raise ValueError(f"海战目标队列中的飞机 {unit} 没有合法挂载或不符合类型限制")
        return 'air'
    raise ValueError(f"海战目标队列中的 {unit} 不是舰艇或固定翼飞机")


def _naval_presence_specs(settings, match, catalog, army, count, surface_match, air_settings):
    """Build initial target bots and shared per-unit generation counters.

    ``target`` is the initial in-field allocation, while ``maxSpawns`` is the
    shared per-side generation quota consumed by initial spawns and respawns.
    Every bot receives one copy of every target unit in its lineup.
    """
    side = '我方' if army == 1 else '敌方'
    ignore_countries = settings.get('ignoreRoomCountries', True) is True
    queue = settings.get('queue')
    if not isinstance(queue, list) or not queue:
        raise ValueError(f"海战{side}目标队列为空，请先配置至少一个目标载具")
    entries, seen, remaining = [], set(), {}
    for raw in queue:
        if not isinstance(raw, dict):
            raise ValueError(f"海战{side}目标队列格式无效")
        unit, target = raw.get('unit'), raw.get('target')
        if not isinstance(unit, str) or not unit:
            raise ValueError(f"海战{side}目标队列包含空载具 ID")
        if unit in seen:
            raise ValueError(f"海战{side}目标队列重复载具 {unit}；请合并目标数量")
        if type(target) is not int or not 1 <= target <= 32:
            raise ValueError(f"海战{side}目标队列中 {unit} 的目标在场数必须是 1–32")
        max_spawns = raw.get('maxSpawns', 0)
        if type(max_spawns) is not int or max_spawns < 0:
            raise ValueError(f"海战{side}目标队列中 {unit} 的总生成次数必须是非负整数")
        if not isinstance(catalog.get(unit), dict):
            raise ValueError(f"海战{side}目标队列中的 {unit} 不在游戏载具目录")
        kind = _presence_unit_kind(match, catalog, army, unit, surface_match, air_settings,
                                   ignore_countries=ignore_countries)
        seen.add(unit)
        entries.append({'unit': unit, 'kind': kind, 'target': target})
        # 0 is the UI's "unlimited for this battle" sentinel.
        remaining[unit] = max_spawns if max_spawns else -1
    after = settings.get('after', 'hold')
    if after not in ('fallback', 'hold'):
        raise ValueError(f"海战{side}目标队列的满足后行为无效")
    fallback = ''
    fallback_kind = None
    if after == 'fallback':
        fallback = settings.get('fallback')
        if not isinstance(fallback, str) or not fallback.strip():
            raise ValueError(f"海战{side}选择了指定载具兜底，但没有指定兜底载具")
        fallback = fallback.strip()
        if fallback in seen:
            raise ValueError(f"海战{side}兜底载具 {fallback} 不能同时出现在目标队列中")
        if not isinstance(catalog.get(fallback), dict):
            raise ValueError(f"海战{side}兜底载具 {fallback} 不在游戏载具目录")
        fallback_kind = _presence_unit_kind(match, catalog, army, fallback, surface_match,
                                            air_settings, ignore_countries=ignore_countries)

    def make_spec(unit, kind, index):
        spec = {'unit': unit, 'kind': kind}
        if kind == 'air':
            choice = _presence_plane_choice(match, catalog, army, unit, index,
                                            ignore_countries=ignore_countries)
            if not choice:
                raise ValueError(f"海战{side}目标飞机 {unit} 没有合法挂载")
            spec.update(choice)
        return spec

    specs, bots_left = [], count
    for entry in entries:
        quota = remaining[entry['unit']]
        n = min(entry['target'], bots_left) if quota < 0 else min(entry['target'], quota, bots_left)
        for _ in range(max(0, n)):
            specs.append(make_spec(entry['unit'], entry['kind'], len(specs)))
        if quota > 0:
            remaining[entry['unit']] = quota - max(0, n)
        bots_left -= max(0, n)
        if bots_left <= 0:
            break
    if bots_left > 0 and after == 'fallback':
        for _ in range(bots_left):
            specs.append(make_spec(fallback, fallback_kind, len(specs)))

    lineup = [entry['unit'] for entry in entries]
    if after == 'fallback' and fallback:
        lineup.append(fallback)
    state = {
        'queue': [{'unit': entry['unit'], 'kind': entry['kind']} for entry in entries],
        'remaining': remaining,
        'after': after,
        'fallback': fallback,
        'fallbackKind': fallback_kind,
        'ignoreCountries': ignore_countries,
        'lineup': lineup,
    }
    return specs, state


def _apply_presence_bot(bot, spec, match, catalog, surface_match, *,
                        initial=True, lineup=None, used_units=None):
    entry = catalog[spec['unit']]
    for key in ('weapon', 'selectedRole', 'custom', 'customMounts', 'airFuel', 'airAi',
                'navalAir', 'navalAirStart', 'navalAirUsed', 'navalSorties', 'navalAirPresets',
                'navalSurfaceState', 'navalSurfaceGroup', 'navalStartMode', 'navalAirLimit'):
        bot.pop(key, None)
    bot['country'] = entry['country']
    bot['usedUnits'] = list(used_units) if used_units is not None else [spec['unit']]
    bot['lineup'] = (list(lineup) if lineup is not None else
                     [spec['unit']] * (64 if not match.get('maxLives')
                                       else max(4, int(match['maxLives']))))
    bot['antiAir'] = False
    bot['presenceUnit'] = spec['unit']
    bot['presenceSlotKind'] = spec['kind']
    bot['unit'] = spec['unit']
    if spec['kind'] == 'ship':
        bot['navalSurfaceGroup'] = entry['shopGroup']
    else:
        from ai_loadout_compat import naval_air_settings
        cap = (naval_air_settings(match) or {}).get('maxPerTeam', 2)
        try:
            cap = max(1, min(32, int(cap)))
        except (TypeError, ValueError):
            cap = 2
        bot.update(navalAir=True, navalAirStart=initial, navalStartMode='airOnly',
                   navalAirLimit=cap, navalAirUsed=True,
                   navalAirPresets={spec['unit']: {
                       'weapon': spec['weapon'], 'selectedRole': spec['selectedRole']}},
                   weapon=spec['weapon'], selectedRole=spec['selectedRole'])


def configure_bot(bot, index, match, catalog, rng, allow_top=True, eligible_groups=None, team_size=None, fleet_lineup=None):
    """Choose real native vehicles; no ownership or rewards are granted to the user."""
    allowed = match['countries'][str(bot['army'])]
    primary = primary_groups(match)
    if eligible_groups is not None:
        primary = primary & eligible_groups
    air_config = match.get('airAi')
    def within_match(name, definition):
        br = vehicle_rating(name, definition, match['difficulty'], match['group'])
        return (match['minBattleRating']-.01 <= br <= match['maxBattleRating']+.01
                and (allow_top or br < match['maxBattleRating']-.01))

    pool = fleet_lineup or [n for n,v in catalog.items()
            if (air_bots.eligible(n, v, air_config) if air_config else v.get('inShop'))
            and not v.get('masterUnit') and not v.get('slaveUnits')
            and v['country'] in allowed and v.get('shopGroup') in primary
            and bot_vehicle_allowed(match, v)
            and within_match(n, v)]
    if not pool:
        raise ValueError('No legal AI vehicle for this country and battle rating')
    air_role = air_bots.desired_role(index, air_config['era']) if air_config else None
    preferred = air_bots.preferred_aircraft(pool, catalog, air_config, air_role) if air_config else pool
    country = rng.choice(sorted({catalog[n]['country'] for n in preferred}))
    pool = [n for n in pool if catalog[n]['country']==country]
    if bot['persona']=='premium':
        premium = [n for n in pool if catalog[n].get('gold') or catalog[n].get('gift') or catalog[n].get('event')]
        if air_config:
            compatible = [name for name in premium if name in preferred]
            pool = compatible or pool
        else:
            pool = premium or pool
    rng.shuffle(pool)
    if air_config:
        # Keep every later-life candidate in the same legal nation and BR
        # window, with a supported sortie first whenever the pool permits it.
        preferred = set(air_bots.preferred_aircraft(pool, catalog, air_config, air_role))
        pool.sort(key=lambda name: name not in preferred)
    size = rng.randint(6,8) if bot['persona']=='veteran' else rng.randint(1,2) if bot['persona']=='premium' else rng.randint(3,5)
    if match['group']=='aviation':size = 1 if match['difficulty']=='realistic' else size
    if eligible_groups is not None:
        # Later lives reuse the same berth, so keep its original surface class.
        group = catalog[pool[0]]['shopGroup']
        pool = [name for name in pool if catalog[name]['shopGroup'] == group]
    lineup = fleet_lineup or pool[:size]
    # Add aircraft to ground RB lineups; they are not spawned as ground vehicles.
    if match['group']=='army' and match['difficulty']=='realistic' and bot['persona']!='premium':
        air = [n for n,v in catalog.items() if v.get('inShop') and not v.get('masterUnit')
               and v['country']==country and v.get('shopGroup') in ('aviation','helicopters')
               and within_match(n, v)]
        rng.shuffle(air)
        lineup = lineup[:max(1,size-2)]+air[:2]
    trait_roll = rng.randrange(100)
    traits = [(2,'aa'),(5,'heli_rush'),(10,'cas'),(12,'scout'),(15,'flanker'),(20,'sniper'),(25,'power_vehicle')]
    trait = next((name for threshold,name in traits if trait_roll<threshold),'none') if match['group']=='army' else 'none'
    if trait == 'aa' and match.get('disableAiSpaa'):
        trait = 'none'
    if trait=='heli_rush' and match['era']=='ww2':trait='none'
    if trait=='aa':
        lineup.sort(key=lambda n:catalog[n].get('class')!='exp_SPAA')
    first=lineup[0]
    anti_air = catalog[first].get('class')=='exp_SPAA'
    # An enabled aiDoctrine splits ground AI into a capture group and a
    # guerrilla group; AA vehicles stay outside that grouping. Without a
    # doctrine the original trait/roll behaviour is preserved unchanged.
    assigned = doctrine_tactic(ground_doctrine(), index, team_size) if match['group']=='army' and not anti_air else None
    if assigned is not None:
        tactic = assigned
    else:
        tactical_roll=rng.randrange(100)
        tactic='flank' if trait=='flanker' or tactical_roll<30 else 'overwatch' if trait=='sniper' or (tactical_roll<60 and catalog[first].get('class') in ('exp_heavy_tank','exp_tank_destroyer')) else 'capture'
    bot.update(unit=first,country=country,lineup=lineup,usedUnits=[first],lifeIndex=0,trait=trait,tactic=tactic,
               antiAir=anti_air,
               actor=f"{'ally' if bot['army']==1 else 'enemy'}_{index}",
               skill=3 if bot['persona']=='veteran' else 1 if bot['persona']=='premium' else 2,
               era=match['era'],routeIndex=index%3)
    if air_config:
        air_bots.apply_sortie(bot, catalog, air_config, air_role)
    if match.get('id') == 'offline_aviation_realistic':
        configure_air_formation(bot, index, match)
        return
    points=[p for p in match.get('map',{}).get('blueSpawnPoints' if bot['army']==1 else 'redSpawnPoints',[])
            if not p.get('playerReserved')]
    slot=index
    if slot<len(points):
        # Spawn-area matrix axes encode the volume radius, not vehicle scale.
        # Keep the original stand position and heading with an orthonormal pose.
        source=points[slot]['tm']
        forward=source[0]
        length=(forward[0]**2+forward[2]**2)**.5
        if length<=0:raise ValueError('Native spawn has no horizontal heading')
        x,z=forward[0]/length,forward[2]/length
        bot['spawnTm']=[[x,0,z],[0,1,0],[-z,0,x],list(source[3])]
        bot['spawnArea']=points[slot]['name']


def configure_air_formation(bot, index, match):
    """Give each aircraft a separate approach."""
    world=match.get('map')
    if world:
        allied=bot['army']==1
        own=world['blueSpawn' if allied else 'redSpawn'][3]
        other=world['redSpawn' if allied else 'blueSpawn'][3]
        dx,dz=other[0]-own[0],other[2]-own[2]
        distance=math.hypot(dx,dz)
        x,z=(dx/distance,dz/distance) if distance>1 else (1,0)
        # The player uses the reserved center; AI use four columns and three
        # staggered flight levels, all aligned with the team's approach.
        column=(-2,-1,1,2)[index%4]
        row=index//4
        spacing=450 if match['maxBattleRating']>=10 else 300
        lateral=spacing*column
        depth=spacing*row
        bot['spawnTm']=[[x,0,z],[0,1,0],[-z,0,x],
            [own[0]-z*lateral-x*depth,own[1]+90*(row+1),own[2]+x*lateral-z*depth]]
        bot['spawnArea']='air_rb_formation'

def _naval_start_mode(settings, army):
    starts = (settings or {}).get('startMode')
    mode = starts.get('ally' if army == 1 else 'enemy') if isinstance(starts, dict) else None
    return mode if mode in ('airFirst', 'airOnly') else 'ship'


def _naval_anchors(layout, army):
    points = layout.points[str(army)] if layout is not None else {}
    anchors = {}
    for kind in ('ships', 'boats'):
        for point in points.get(kind, ()):
            anchors.setdefault(spawn_layouts.position_key(point), point)
    if not anchors:
        raise ValueError('当前海战地图缺少可供航空兵使用的出生位置。')
    return list(anchors.values())


def _naval_sorties(match, catalog, army, picks, ignore_br=False, ignore_countries=False):
    """Use full, native presets validated by air_bots, never custom-slot fragments."""
    countries = None if ignore_countries else match['countries'][str(army)]
    default_config = air_bots.settings(match, {})
    support = spawn_points.data()['units']
    sorties = {'ground_attack': [], 'air_defense': []}
    for name in (dict.fromkeys(picks) if picks else catalog):
        unit = catalog.get(name, {})
        if (unit.get('shopGroup') != 'aviation' or not unit.get('inShop')
                or unit.get('class') not in ('exp_fighter', 'exp_bomber', 'exp_assault')
                or unit.get('masterUnit') or unit.get('slaveUnits')
                or (countries is not None and unit.get('country') not in countries)):
            continue
        br = vehicle_rating(name, unit, match['difficulty'], 'fleet')
        # Explicit target/loadout picks ignore the host's BR window. Their
        # payload/era eligibility must follow the picked aircraft's own BR;
        # otherwise a BR 15 aircraft is checked as a low-BR (WWII) aircraft
        # and rejected before it can enter either side's queue.
        config = air_bots.settings({**match, 'maxBattleRating': max(1.0, br)}, {}) \
            if ignore_br else default_config
        if not ((ignore_br or match['minBattleRating']-.01 <= br <= match['maxBattleRating']+.01)
                and air_bots.eligible(name, unit, config)):
            continue
        weapons = support.get(name, {}).get('weapons', {})
        options = air_bots.payloads(name)
        def attack_score(p):
            data = weapons[p['name']]
            return (bool(data.get('totalTorpedoMass')), bool(p['bombs'] or p['guided']),
                    bool(data.get('atgmVisibilityType')), p['damage'])
        strike = [p for p in options if p['ground'] and not p['napalm']]
        if strike:
            weapon = max(strike, key=attack_score)
            sorties['ground_attack'].append((name, weapon['name'], attack_score(weapon)[:3]))
        if unit['class'] == 'exp_fighter':
            clean = [p for p in options if not p['ground']]
            if clean:
                weapon = max(clean, key=lambda p: (bool(p['guidance']), p['active'], p['default']))
                sorties['air_defense'].append((name, weapon['name'], ()))
    return sorties


_NAVAL_LOADOUT_FIELDS = ('weapon', 'selectedRole', 'custom', 'customMounts', 'airFuel', 'airAi')


def _launch_naval_air(bot, sortie, catalog):
    # Keep ship-specific fields only for a later return to this exact ship.
    fields = ('country', *_NAVAL_LOADOUT_FIELDS)
    bot['navalSurfaceState'] = {k: bot.pop(k) for k in fields if k in bot}
    bot['navalSurfaceState']['unit'] = bot['unit']
    bot.update(sortie, navalAirUsed=True, antiAir=False, country=catalog[sortie['unit']]['country'])


def _air_only_roster(bot, pools, index, match, catalog, defend):
    """Build a finite aircraft lineup and a preset per unit for native retries."""
    rng = random.Random(f"fleet-air-only:{bot['id']}:{bot['army']}")
    roles = ['ground_attack', 'air_defense']
    if defend or index % 2:
        roles.reverse()
    presets = {}
    for role in roles:
        candidates = list(pools[role])
        rng.shuffle(candidates)
        for name, weapon, _ in sorted(candidates, key=lambda p:p[2], reverse=True):
            presets.setdefault(name, dict(weapon=weapon, selectedRole=role))
    first = next(iter(presets))
    country = catalog[first]['country']
    size = 2 if 'customSettings' not in match else {'veteran': 8, 'premium': 2}.get(bot.get('persona'), 5)
    lineup = [n for n in presets if catalog[n]['country'] == country][:size]
    for key in (*_NAVAL_LOADOUT_FIELDS, 'navalSurfaceGroup', 'navalSurfaceState', 'navalSorties', 'navalAirLimit'):
        bot.pop(key, None)
    bot.update(unit=first, country=country, lineup=lineup, usedUnits=[first], antiAir=False,
               navalAir=True, navalAirStart=True, navalStartMode='airOnly',
               navalAirPresets={n:presets[n] for n in lineup}, **presets[first])


def configure_naval_air(plan, match, catalog, settings):
    """Set each team's initial vehicle and reserve airborne areas or return berths."""
    if match.get('group') != 'fleet' or settings.get('enabled', True) is not True:
        return
    allowed = ('aviation' in match.get('customAllowedGroups', ('aviation',))
               and bool(match.get('map', {}).get('playerNativeSpawnPoints')))
    cap = settings.get('maxPerTeam', 2)
    if isinstance(cap, str) and 1 <= len(cap.strip()) <= 3 and cap.strip().isascii() and cap.strip().isdigit():
        cap = int(cap)
    cap = min(32, max(1, cap)) if type(cap) is int else 2
    for team in plan['teams']:
        if any(b.get('presenceManaged') for b in team.get('players', [])):
            continue
        army = team['army']
        start = _naval_start_mode(settings, army)
        actors = [b for b in team['players'] if b.get('lanMemberId') is None]
        if not actors or (start == 'ship' and match.get('maxLives') == 1):
            continue
        picks = settings.get('ally' if army == 1 else 'enemy', [])
        valid = allowed and isinstance(picks, list) and all(isinstance(n, str) for n in picks)
        manual_air = valid and bool(picks)
        pools = _naval_sorties(match, catalog, army, picks, ignore_br=manual_air) if valid else {}
        if not any(pools.values()):
            if start == 'airOnly':
                side = '我方' if army == 1 else '敌方'
                raise ValueError(f'海战{side} AI 选择了仅飞机，但没有合法机型或挂载。请检查任务禁飞、阵营国家、分房权重和机型列表。')
            continue
        defend = army == 1 and _naval_start_mode(settings, 2) == 'airOnly'
        if start == 'airOnly':
            for index, bot in enumerate(actors):
                _air_only_roster(bot, pools, index, match, catalog, defend)
            team['vehicle'] = actors[0]['unit']
            continue
        launched = 0
        for bot in actors:
            if (bot.get('navalAir') or bot.get('lanMemberId') is not None or not bot.get('spawnTm')
                    or catalog[bot['unit']]['shopGroup'] not in ('boats', 'ships')):
                continue
            rng = random.Random(f"fleet:{bot['id']}:{army}")
            def rank(name):
                return rating_step(vehicle_rating(name, catalog[name], match['difficulty'], 'fleet'))
            ranks = {p[0]: rank(p[0]) for pool in pools.values() for p in pool}
            # AI aircraft remain capped to one BR step above the best ship.
            # An explicitly configured navalAir list is a manual choice and
            # bypasses this automatic-selection ceiling.
            ceiling = 1 + max(rank(n) for n in bot['lineup']
                              if catalog[n]['shopGroup'] in ('boats', 'ships'))
            choices = {}
            for role, candidates in pools.items():
                pool = (list(candidates) if manual_air
                        else [p for p in candidates if ranks[p[0]] <= ceiling])
                if not pool:
                    continue
                local = [p for p in pool if catalog[p[0]]['country'] == bot['country']] or pool
                best = max(p[2] for p in local)
                name, weapon, _ = rng.choice([p for p in local if p[2] == best])
                choices[role] = {'unit': name, 'weapon': weapon}
            if choices:
                bot.update(navalAir=True, navalStartMode=start, navalAirLimit=cap, navalSorties=choices,
                           navalSurfaceGroup=catalog[bot['unit']]['shopGroup'])
                for choice in choices.values():
                    if choice['unit'] not in bot['lineup']:
                        bot['lineup'].append(choice['unit'])
                if start == 'airFirst' and launched < cap:
                    role = 'air_defense' if defend or launched % 2 else 'ground_attack'
                    if role not in choices:
                        role = next(iter(choices))
                    _launch_naval_air(bot, dict(choices[role], selectedRole=role), catalog)
                    bot['navalAirStart'] = True
                    bot['usedUnits'] = [bot['unit']]
                    bot['lineup'].remove(bot['unit'])
                    bot['lineup'].insert(0, bot['unit'])
                    launched += 1


def _naval_next_air(active, bot, catalog):
    # One sortie per bot. Count reservations immediately (including pending
    # native respawns); a second death notification cannot take the same slot.
    if bot.get('navalAirUsed') or catalog[bot['unit']]['shopGroup'] not in ('boats', 'ships'):
        return None
    flying = [p for team in active['botPlan']['teams'] for p in team['players']
              if p['army'] == bot['army'] and not p.get('departed') and p.get('lanMemberId') is None
              and catalog.get(p['unit'], {}).get('shopGroup') == 'aviation']
    if len(flying) >= bot['navalAirLimit']:
        return None
    roles = ('ground_attack', 'air_defense')
    if sum(p.get('selectedRole') == roles[0] for p in flying) > len(flying)//2:
        roles = roles[::-1]
    for role in roles:
        choice = bot['navalSorties'].get(role)
        if choice and catalog.get(choice['unit'], {}).get('shopGroup') == 'aviation':
            return dict(choice, selectedRole=role)
    return None


def advance(profile, payload, catalog):
    active = profile.get('activeBattle')
    if not active or active.get('botPlan', {}).get('rosterPolicy') != task_actor_roster.POLICY:
        return _advance_actor(profile, payload, catalog)
    active, bot = _transition_subject(profile, payload)
    if active.get('deploymentPending'):
        raise ValueError('Task actors have not been released by initial deployment')
    if payload.get('confirmedDead') is not True or bot['id'] in _live_participants(active, payload):
        raise ValueError('Native mission actor death has not been confirmed')
    if payload.get('deadActor', bot['actor']) != bot['actor'] or payload.get('deadUnit', bot['unit']) != bot['unit']:
        raise ValueError('Death does not match the active mission actor and vehicle')
    death = {'actor': bot['actor'], 'unit': bot['unit'], 'lifeIndex': bot['lifeIndex']}
    if 'deadEid' in payload:
        if type(payload['deadEid']) is not int or not 0 < payload['deadEid'] < 0xffffffff:
            raise ValueError('Invalid native death entity id')
        death['eid'] = payload['deadEid']
    _advance_actor(profile, payload, catalog)
    if bot['lifeIndex'] == death['lifeIndex'] + 1:
        bot['lastConfirmedTaskDeath'] = death


def _unused_lineup_slot(bot, name, used):
    if bot.get('presenceUnit') == name:
        return used.count(name) < bot['lineup'].count(name)
    # Repeated explicit ground picks represent separate slots before backups.
    if name in bot.get('explicitGroundRbPicks', ()):
        return used.count(name) < bot['lineup'].count(name)
    return name not in used


def _advance_presence(profile, active, bot, payload, catalog, mode, next_life, used):
    """Respawn a target-presence bot using the shared per-unit quota."""
    state = active.get('botPlan', {}).get('presenceState', {}).get(str(bot['army']))
    if not isinstance(state, dict):
        return False
    limit = mode.get('maxLives', 0)
    if limit and next_life >= limit:
        bot['departed'] = True
        moment = payload.get('missionTime', 0)
        if type(moment) not in (int, float) or not math.isfinite(moment) or not 0 <= moment <= 86400:
            raise ValueError('Invalid AI departure time')
        bot['exitAt'] = moment + 1 + bot.get('profileSeed', 0) % 3
        bot['lifeIndex'] = next_life
        battle_backups.persist_npc(profile, bot)
        return True
    remaining = state.setdefault('remaining', {})
    chosen = None
    for entry in state.get('queue', []):
        unit, kind = entry.get('unit'), entry.get('kind')
        if not isinstance(unit, str) or kind not in ('ship', 'air'):
            continue
        quota = remaining.get(unit, 0)
        if quota != -1 and quota <= 0:
            continue
        spec = {'unit': unit, 'kind': kind}
        if kind == 'air':
            choice = _presence_plane_choice(mode or active.get('modeRules'), catalog,
                                            bot['army'], unit, next_life,
                                            ignore_countries=state.get('ignoreCountries', True))
            if not choice:
                continue
            spec.update(choice)
        chosen = (spec, unit)
        break
    if chosen is None and state.get('after') == 'fallback' and state.get('fallback'):
        unit = state['fallback']
        kind = state.get('fallbackKind')
        if kind in ('ship', 'air'):
            spec = {'unit': unit, 'kind': kind}
            if kind == 'air':
                choice = _presence_plane_choice(mode or active.get('modeRules'), catalog,
                                                bot['army'], unit, next_life,
                                                ignore_countries=state.get('ignoreCountries', True))
                if choice:
                    spec.update(choice)
                else:
                    spec = None
            if spec is not None:
                chosen = (spec, None)
    if chosen is None:
        bot['departed'] = True
        moment = payload.get('missionTime', 0)
        if type(moment) not in (int, float) or not math.isfinite(moment) or not 0 <= moment <= 86400:
            raise ValueError('Invalid AI departure time')
        bot['exitAt'] = moment + 1 + bot.get('profileSeed', 0) % 3
        bot['lifeIndex'] = next_life
        battle_backups.persist_npc(profile, bot)
        return True
    spec, quota_unit = chosen
    if quota_unit is not None and remaining.get(quota_unit, 0) > 0:
        remaining[quota_unit] -= 1
    used.append(spec['unit'])
    _apply_presence_bot(bot, spec, mode or active.get('modeRules'), catalog, mode or active.get('modeRules'),
                        initial=False, lineup=list(bot.get('lineup') or state.get('lineup', [])),
                        used_units=used)
    bot['lifeIndex'] = next_life
    battle_backups.persist_npc(profile, bot)
    return True


def _advance_actor(profile, payload, catalog):
    active=profile.get('activeBattle')
    if not active or active['id']!=payload.get('battleId') or not active.get('modeRules'):
        raise ValueError('No matched battle is active')
    bot=next((p for team in active['botPlan']['teams'] for p in team['players'] if p['id']==payload.get('botId')),None)
    if bot is None or bot.get('departed'):
        return
    if bot.get('lanMemberId') is not None:
        raise ValueError('Remote LAN actors receive their next life from the authoritative peer')
    life=payload.get('lifeIndex')
    if type(life) is not int or life!=bot['lifeIndex']:
        raise ValueError('AI life has already advanced')
    transition=bot.get('pendingTransition')
    if transition is not None or payload.get('transitionId') is not None:
        if transition is None or (payload.get('transitionId') is not None
                and payload['transitionId']!=transition['id']):
            raise ValueError('AI transition is no longer pending')
        if payload.get('confirmedDead') is not True:
            raise ValueError('AI transition requires confirmed native death')
        live=_live_participants(active,payload)
        if bot['id'] in live:
            raise ValueError('AI transition actor is still alive')
    mode=active['modeRules'];next_life=life+1
    from modes import is_naval_ec
    ec_repeat = is_naval_ec(mode)
    limit=mode['maxLives']
    used=bot.setdefault('usedUnits',[bot['unit']])
    if bot.get('presenceManaged') and _advance_presence(
            profile, active, bot, payload, catalog, mode, next_life, used):
        return
    if infantry.is_event(mode) and 'infantryUnits' in mode:
        # Offline participants occupy infantry slots. Use the same per-unit
        # allowances as the player's cards; never borrow a hangar backup.
        moment = payload.get('missionTime', 0)
        if type(moment) not in (int, float) or not math.isfinite(moment) or not 0 <= moment <= 86400:
            raise ValueError('Invalid AI departure time')
        if mode.get('squadSorties'):
            if (payload.get('confirmedDead') is not True or payload.get('deadActor') != bot['actor']
                    or payload.get('deadUnit') != bot['unit'] or type(payload.get('deadEid')) is not int
                    or not 0 < payload['deadEid'] < 0xffffffff):
                raise ValueError('步兵 AI 出战需要本生命的原生阵亡回执。')
            sortie = infantry.next_sortie(active, bot)
        else:
            choices = [u for u in bot['lineup'] if used.count(u) < mode['infantryUnits'][u]['uses']]
            unit = min(choices, key=used.count) if choices else None
            sortie = (unit, mode['infantryUnits'][unit]['presets'][0]) if unit else None
        if sortie:
            unit, weapon = sortie
            bot.update(unit=unit, weapon=weapon, antiAir=catalog[unit].get('class') == 'exp_SPAA')
            used.append(unit)
        else:
            bot.update(departed=True, exitAt=moment+1)
        bot['lifeIndex'] = next_life
        return
    if bot.get('spawnPoints') and spawn_points.bots_enabled(active) and mode.get('id')=='offline_army_realistic':
        _advance_with_spawn_points(active,bot,payload,catalog,next_life,used)
        battle_backups.persist_npc(profile,bot)
        return
    allowed_groups = primary_groups(mode)
    naval = mode.get('group') == 'fleet' and bot.get('navalAir') is True
    only_air = naval and bot.get('navalStartMode') == 'airOnly'
    if only_air:
        allowed_groups = {'aviation'}
        if 'customSettings' not in mode and not ec_repeat:
            limit = min(2, limit or 2)
    elif naval:
        # spawnTm / spawnArea remain the reserved berth. The native GUI uses
        # bot_naval_air_<actor> instead only while the unit is an aircraft.
        allowed_groups = {bot['navalSurfaceGroup']}
        sortie = _naval_next_air(active, bot, catalog) if not limit or next_life < limit else None
        if sortie:
            _launch_naval_air(bot, sortie, catalog)
            bot['lifeIndex'] = next_life
            used.append(bot['unit'])
            battle_backups.persist_npc(profile, bot)
            return
    elif mode.get('group') == 'fleet' and mode.get('map', {}).get('playerNativeSpawnPoints'):
        allowed_groups = {catalog[bot['unit']]['shopGroup']}
    air_config = mode.get('airAi')
    if air_config:
        from ai_loadout_compat import apply_cruise_altitude, custom_air_respawn_allowed

    def legal_next_unit(name):
        unit = catalog.get(name, {})
        return (unit.get('shopGroup') in allowed_groups and bot_vehicle_allowed(mode, unit)
                and (not air_config or custom_air_respawn_allowed(bot, mode, name)
                     or air_bots.eligible(name, unit, air_config)))

    # A saved lineup or backup can predate the normal-air special-unit filter.
    choices=[n for n in bot['lineup'] if _unused_lineup_slot(bot, n, used) and legal_next_unit(n)]
    custom = mode.get('customSettings')
    # Nuclear escalation has unlimited sorties but no custom-room settings.
    # Reuse only legal roster entries, never an unlisted special aircraft.
    nuclear_repeat = (custom is None and mode.get('nuclearEscalation') is True
                      and mode.get('id') == 'offline_aviation_realistic'
                      and mode.get('group') == 'aviation' and not limit)
    if not choices and (nuclear_repeat or ec_repeat):
        choices = sorted((n for n in bot['lineup'] if legal_next_unit(n)), key=used.count)
    if not choices and custom is not None and custom['maxRespawns'] != -1:
        choices = sorted((n for n in bot['lineup'] if legal_next_unit(n)), key=used.count)
    if not choices and custom is None and not nuclear_repeat and not ec_repeat:
        choices=[name for name in battle_backups.npc_candidates(bot,mode,catalog)
                 if legal_next_unit(name)]
    if (limit and next_life>=limit) or not choices:
        bot['departed']=True
        moment=payload.get('missionTime',0)
        if type(moment) not in (int,float) or not math.isfinite(moment) or not 0<=moment<=86400:
            raise ValueError('Invalid AI departure time')
        bot['exitAt']=moment+1+bot.get('profileSeed',0)%3
    else:
        if custom is None and not nuclear_repeat and not ec_repeat and not _unused_lineup_slot(bot, choices[0], used):
            battle_backups.consume_npc(bot,choices[0])
        bot['unit']=choices[0]
        if only_air:
            for key in _NAVAL_LOADOUT_FIELDS:
                bot.pop(key, None)
            bot.update(bot['navalAirPresets'][bot['unit']])
        elif naval and 'navalSurfaceState' in bot:
            for key in _NAVAL_LOADOUT_FIELDS:
                bot.pop(key, None)
            surface = bot.pop('navalSurfaceState')
            bot['country'] = catalog[bot['unit']]['country']
            # Only reuse a ship-specific preset when returning to that ship.
            if bot['unit'] == surface.get('unit', used[-2] if len(used) > 1 else None):
                bot.update(surface)
        if mode.get('airAi') is not None:
            bot.pop('weapon', None)
            bot.pop('customMounts', None)
            role = bot['airAi']['role']
            air_bots.apply_sortie(bot, catalog, mode['airAi'], role)
            apply_cruise_altitude(bot, mode, catalog)
        if great_war.is_event(mode) or infantry.is_event(mode):
            bot.pop('weapon', None)
            bot.pop('selectedRole', None)
        used.append(choices[0])
        bot['antiAir']=catalog[bot['unit']].get('class')=='exp_SPAA'
    bot['lifeIndex']=next_life
    battle_backups.persist_npc(profile,bot)


def _air_choice_roll(bot,life):
    # A saved identity and life select once; retries cannot reroll a decision.
    return random.Random(f"{bot.get('profileSeed',0)}:{bot['id']}:{life}:air").randrange(100)


def _transition_subject(profile,payload):
    active=profile.get('activeBattle')
    if not active or active.get('id')!=payload.get('battleId') or not active.get('modeRules'):
        raise ValueError('No matched battle is active')
    bot=next((p for t in active['botPlan']['teams'] for p in t['players']
              if p['id']==payload.get('botId')),None)
    if bot is None:raise ValueError('Unknown AI participant')
    if bot.get('lanMemberId') is not None:
        raise ValueError('Remote LAN actors receive their next life from the authoritative peer')
    if type(payload.get('lifeIndex')) is not int or payload['lifeIndex']!=bot['lifeIndex']:
        raise ValueError('AI life has already advanced')
    return active,bot


def _live_participants(active,payload):
    values=payload.get('liveBotIds')
    known={p['id'] for t in active['botPlan']['teams'] for p in t['players']}
    if not isinstance(values,list) or any(not isinstance(v,str) for v in values) \
            or len(values)!=len(set(values)) or not set(values)<=known:
        raise ValueError('AI transition requires the native live participant set')
    return set(values)


def _transition_decision(bot, mode=None):
    saved=bot.get('transitionDecision',{})
    # Only voluntary bailouts use these odds. A natural death follows the
    # normal next-life policy. Preserve a saved roll across upgrades/retries.
    chance={'veteran':5,'regular':10}.get(bot.get('persona'),0)
    if bot.get('taskRoster'):
        chance = task_actor_roster.config()['lifecycle']['abandonAirProbability'] * 100
    settings = task_actor_roster.controller_air_settings(mode or {}, bot)
    if settings['transition'] is not None:
        chance = settings['transition']
    if settings['strict'] and settings['chance'] == 0:
        chance = 0
    if bot.get('taskRoster'):
        if saved.get('lifeIndex') == bot['lifeIndex']:
            return {**saved, 'chance': chance}
        return {'lifeIndex': bot['lifeIndex'], 'roll': task_actor_roster.roll(bot, bot['lifeIndex'], 'abandonment'),
                'chance': chance}
    if saved.get('lifeIndex')==bot['lifeIndex']:return {**saved,'chance':chance}
    return {'lifeIndex':bot['lifeIndex'],'roll':_air_choice_roll(bot,bot['lifeIndex']+1),
            'chance':chance}


def _choice_loadout(choice):
    """Use the same validated mounts for affordability and the final SP debit."""
    loadout={'weapon':choice.get('weapon','')}
    if choice.get('customMounts') is not None:
        canonical=ai_loadouts.validate(choice['unit'],choice['customMounts'])
        if canonical['weapon']!=loadout['weapon'] or canonical['custom']!=choice.get('custom'):
            raise ValueError('AI custom loadout changed after validation')
        loadout['custom']=canonical['custom']
    elif choice.get('custom'):
        raise ValueError('AI custom loadout is missing native mounts')
    return loadout


def _nuclear_sortie(active, bot, payload, next_life):
    mode = active['modeRules']
    balance = bot['spawnPoints']['balance']
    if (balance < 2500 or active.get('nuclearDetonation')
            or 'aviation' not in mode.get('customAllowedGroups', ('aviation',))
            or payload.get('nuclearSpawnAvailable') is False
            or (mode['maxLives'] and next_life >= mode['maxLives'])):
        return None
    offer = next(spawn_points.nuclear_offers(spawn_points.economic_rank(active), bot['country']), None)
    if not offer or offer['cost'] > balance or offer['unit'] in bot.get('usedUnits', ()):
        return None
    return {**offer, 'role': 'nuclear', 'antiAir': False}


def propose_transition(profile,payload,catalog,*,record_eligible=False):
    """Pure plan for a living Ground RB actor; no life, inventory or SP changes."""
    active,bot=_transition_subject(profile,payload)
    live=_live_participants(active,payload)
    if bot['id'] not in live:raise ValueError('AI transition actor is not alive')
    mode=active['modeRules']
    if not spawn_points.bots_enabled(active) or not bot.get('spawnPoints') or active.get('deploymentPending') or active.get('nuclearDetonation') \
            or mode.get('id')!='offline_army_realistic' \
            or bot.get('departed') \
            or catalog.get(bot.get('unit'),{}).get('shopGroup')!='army':
        return None
    next_life = bot['lifeIndex'] + 1
    choice = _nuclear_sortie(active, bot, payload, next_life)
    roll = None
    previous = bot.get('lastTransition', {})
    if (previous.get('fromLife') == bot['lifeIndex'] and previous.get('role') == 'nuclear'
            and previous.get('status') == 'cancelled'):
        choice = None
    if choice is None:
        if payload.get('nuclearOnly') is True:
            return None
        task_roster = bool(bot.get('taskRoster'))
        if task_roster and bot.get('transitionDecision', {}).get('lifeIndex') == bot['lifeIndex']:
            return None
        if not task_roster and bot.get('persona') not in ('veteran','regular'):
            return None
        decision = _transition_decision(bot, mode)
        if decision.get('cancelled'):
            return None
        roll = decision['roll']
        choice = _spawn_point_choice(active, bot, payload, catalog, next_life,
                                     bot.get('usedUnits', [bot['unit']]), live, roll)
        if choice is None or choice['role'] == 'ground':
            return None
        if task_roster and record_eligible:
            bot['transitionDecision'] = decision
        ordinary_air = choice['role'] in ('cas','strike_uav','air_defense') and catalog[choice['unit']].get('shopGroup')!='army'
        if (task_roster or ordinary_air) and roll >= decision['chance']:
            return None
    # An ordinary AA-to-AA replacement is not an air/support transition.
    if catalog.get(choice['unit'],{}).get('shopGroup')=='army' \
            and (not choice['antiAir'] or bot.get('antiAir')):return None
    quote=spawn_points.quote(active,choice['unit'],_choice_loadout(choice),bot['spawnPoints'])
    identity=f"{active['id']}:{bot['id']}:{bot['lifeIndex']}:{choice['unit']}:{choice['weapon']}:{choice['role']}"
    return {key:choice[key] for key in ('unit','weapon','role','antiAir','custom','customMounts') if key in choice} | {
        'id':'transition-'+hashlib.sha256(identity.encode('utf8')).hexdigest()[:24],
        'fromLife':bot['lifeIndex'],'fromUnit':bot['unit'],'nextLife':bot['lifeIndex']+1,
        'cost':quote['cost'],'roll':roll}


def qualify_transition(profile,payload,catalog):
    """Reserve a proposal, never kill or replace its live actor and never charge."""
    active,bot=_transition_subject(profile,payload)
    pending=bot.get('pendingTransition')
    if pending is not None:
        live=_live_participants(active,payload)
        if bot['id'] not in live:raise ValueError('AI transition actor is not alive')
        if pending.get('fromLife')!=bot['lifeIndex'] or pending.get('fromUnit')!=bot['unit']:
            raise ValueError('AI transition belongs to another actor life')
        # A qualified native handoff keeps one identity until cancel/death.
        # New credits or threat changes are revalidated at the actual death.
        return dict(pending)
    proposal=propose_transition(profile,payload,catalog,record_eligible=True)
    # Persist the single draw even when funds/air choices are currently absent.
    # Credits can unlock a future proposal without rerolling its probability.
    if (spawn_points.bots_enabled(active) and not bot.get('taskRoster') and payload.get('nuclearOnly') is not True
            and (proposal is None or proposal['role'] != 'nuclear')):
        bot['transitionDecision']=_transition_decision(bot, active['modeRules'])
    if proposal is None:
        bot.pop('pendingTransition',None)
    else:
        bot['pendingTransition']=proposal
    return proposal


def cancel_transition(profile,payload):
    """Cancel a failed native handoff; the same life cannot retry abandonment."""
    _active,bot=_transition_subject(profile,payload)
    pending=bot.get('pendingTransition')
    if pending is None:return False
    if payload.get('transitionId')!=pending['id']:
        raise ValueError('AI transition is no longer pending')
    bot['lastTransition']={**pending,'status':'cancelled'}
    bot.pop('pendingTransition')
    if pending['role'] != 'nuclear':
        bot['transitionDecision']={**_transition_decision(bot, _active['modeRules']),'cancelled':True}
    return True


def _ground_cas_priority(components, era, category, defense):
    aa = any(weapon.get('aamGuidanceType') for weapon, _count in components)
    guidance = set()
    for weapon, _count in components:
        types = weapon.get('atgmVisibilityType', [])
        guidance.update([types] if isinstance(types, str) else types)
    seeker = bool(guidance.intersection(('infraRed', 'infraRedWithMITL', 'optic', 'opticWithMITL')))
    guided_bombs = sum(weapon.get('totalGuidedBombMass', 0) * count for weapon, count in components)
    bombing_mass = sum(weapon.get('totalBombRocketMass', 0) * count for weapon, count in components)
    # Stock metadata combines bomb/rocket mass. Only presets with an explicit
    # bomb count enter the per-bomb ranking, so rocket racks are never bombs.
    bomb_size = max((weapon.get('totalBombRocketMass', 0) / weapon['totalBombCount']
                     for weapon, _count in components if weapon.get('totalBombCount', 0) > 0), default=0)
    ag = bool(guidance or guided_bombs or bombing_mass or
              any(weapon.get('totalNapalmBombMass', 0) for weapon, _count in components))
    if defense:
        return (int(aa), int(not ag), int(seeker), 0, 0)
    if category == 'helicopter':
        return (int(bool(guidance)), int(seeker and era in ('near_modern', 'modern')),
                int(aa), int(ag), bombing_mass)
    if category == 'bomber' or era == 'ww2':
        return (int(bomb_size > 0), bomb_size, int(ag), bombing_mass, int(aa))
    return (int(ag), int(aa), int(seeker), guided_bombs if era == 'modern' else bomb_size,
            bomb_size + bombing_mass / 10000 if era == 'modern' else bombing_mass)


def _native_air_presets(unit,defense,*,include_custom=True,ground_cas=None):
    """Rank full presets and independently validated native custom mounts."""
    result=[]
    definitions=spawn_points.data()['units'].get(unit,{}).get('weapons',{})
    for name,weapon in definitions.items():
        if not isinstance(weapon,dict) or name=='custom_presets' or weapon.get('isWeaponForCustomSlot') \
                or weapon.get('hideInGui') or weapon.get('GameModeRestrictions') or weapon.get('totalNuclearYield',0) \
                or required_steps(unit, name):
            continue
        aa=bool(weapon.get('aamGuidanceType'))
        ag=bool(weapon.get('atgmVisibilityType') or weapon.get('totalGuidedBombMass',0)
                or weapon.get('totalBombRocketMass',0) or weapon.get('totalNapalmBombMass',0))
        guidance=weapon.get('aamGuidanceType',[])
        guidance=[guidance] if isinstance(guidance,str) else guidance
        fire_and_forget='arh' in guidance or weapon.get('atgmVisibilityType')=='infraRed'
        # Mixed presets retain self defense for CAS. An air-defense sortie
        # favors missiles without unnecessary ground ordnance, then mixed ones.
        priority=(int(aa),int(not ag),int(fire_and_forget)) if defense else \
                 (int(ag),int(aa),int(fire_and_forget))
        if ground_cas:
            priority = _ground_cas_priority([(weapon, 1)], *ground_cas, defense)
        result.append({'unit':unit,'weapon':name,'aam':aa,'groundAttack':ag,'priority':priority})
    if include_custom:
        for choice in ai_loadouts.candidates(unit,defense=defense):
            if required_steps(unit, choice['weapon'], choice['custom'], choice['customMounts']):
                continue
            if ground_cas:
                components = [(definitions[weapon], count) for weapon, count in choice['custom'].items()
                              if isinstance(definitions.get(weapon), dict)]
                if not components or len(components) != len(choice['custom']):
                    continue
                choice['priority'] = _ground_cas_priority(components, *ground_cas, defense)
            result.append(choice)
    # Keep an equally capable full preset: custom assembly is needed when the
    # aircraft has no full preset with the desired AA/AG combination.
    return sorted(result,key=lambda v:(tuple(-p for p in v['priority']),bool(v.get('custom')),v['weapon']))


def _spawn_point_choice(active,bot,payload,catalog,next_life,used,live=None,roll=None):
    """Pure affordable sortie choice, shared by death and living proposals."""
    mode=active['modeRules'];account=bot['spawnPoints']
    team=next(t for t in active['botPlan']['teams'] if bot in t['players'])
    reserve=max(2,math.ceil(len(team['players'])/3))
    def combat_ground(other):
        unit=catalog.get(other.get('unit'),{})
        pending=other.get('pendingTransition',{})
        reserved=pending.get('fromLife')==other.get('lifeIndex') \
            and pending.get('fromUnit')==other.get('unit')
        return not other.get('departed') and (live is None or other['id'] in live) \
            and not reserved and unit.get('shopGroup')=='army' and unit.get('class')!='exp_SPAA'
    ground_needed=sum(combat_ground(other) for other in team['players'] if other is not bot)<reserve
    friendly_nuclear=payload.get('friendlyNuclearActive') is True
    enemy_nuclear=payload.get('enemyNuclearActive') is True
    nuclear_response=friendly_nuclear or enemy_nuclear
    defense=nuclear_response or payload.get('enemyAirActive') is True
    response_role='nuclear_intercept' if enemy_nuclear else 'nuclear_escort' if friendly_nuclear else 'air_defense'
    room = mode.get('customSettings')
    explicit = bot.get('explicitGroundRbPicks', ())
    available = list(dict.fromkeys(name for name in bot['lineup'] if name in catalog
                 and (catalog[name].get('country') == bot['country'] or name in explicit)
                 and (_unused_lineup_slot(bot, name, used) or (room is not None and room['maxRespawns'] != -1))))
    if room is None:
        available.extend(name for name in battle_backups.npc_candidates(bot,mode,catalog)
                         if name not in available)
    else:
        available.sort(key=used.count)

    def affordable(choice):
        cost=spawn_points.quote(active,choice['unit'],_choice_loadout(choice),account)
        return cost['cost']<=account['balance']

    ground=[];air=[]
    for name in available:
        unit=catalog[name];group=unit.get('shopGroup')
        if 'customAllowedGroups' in mode and group not in mode['customAllowedGroups']:
            continue
        if group=='army':
            if not bot_vehicle_allowed(mode, unit):
                continue
            choice={'unit':name,'weapon':'','role':'ground','antiAir':unit.get('class')=='exp_SPAA'}
            if affordable(choice):ground.append(choice)
        elif group in ('aviation','helicopters') and bot.get('persona')!='premium':
            # Query every real preset: a heavy preset may be unaffordable while
            # a lighter native preset remains legal for the same aircraft.
            task = bot.get('taskRoster')
            category = task['aviationCategories'].get(name) if task else None
            ground_cas = (bot['era'], category) if category else None
            loadout_defense = nuclear_response or category == 'interceptor' if ground_cas else defense
            presets=[p for p in _native_air_presets(name,loadout_defense,ground_cas=ground_cas) if affordable(p)]
            if presets:
                pending = bot.get('pendingTransition') or {}
                choice = next((p for p in presets if pending.get('unit') == name
                               and pending.get('weapon') == p['weapon']), presets[0])
                choice.update(role=response_role if loadout_defense and defense else
                              'air_defense' if loadout_defense else 'cas', antiAir=False)
                air.append(choice)
    air.sort(key=lambda v:(tuple(-p for p in v['priority']),available.index(v['unit']),bool(v.get('custom')),v['weapon']))
    choice=None
    limited=mode['maxLives'] and next_life>=mode['maxLives']
    if bot.get('taskRoster'):
        if limited:
            return None
        if roll is not None or 'availableAirUnits' in payload:
            legal = payload.get('availableAirUnits')
            if not isinstance(legal, list) or any(not isinstance(unit, str) for unit in legal):
                return None
            air = [option for option in air if option['unit'] in legal]
        return task_actor_roster.choose_sortie(bot, ground, air, next_life, roll is not None,
                                               bot.get('pendingTransition'), match=mode)
    if not limited:
        settings = task_actor_roster.controller_air_settings(mode, bot)
        if ground_needed and not settings['ignoreReserve']:
            choice=next((g for g in ground if not g['antiAir']),ground[0] if ground else None)
        else:
            if defense:
                # Missile-equipped air is first choice; WWII aircraft can still
                # intercept with their guns when no missile or SPAA is available.
                choice=next((a for a in air if a['aam']),None)
                if choice is None:
                    choice=next((g for g in ground if g['antiAir']),None)
                    if choice is not None:choice={**choice,'role':response_role}
                if choice is None and air:choice=air[0]
            chance=15 if bot.get('persona')=='veteran' else 30 if bot.get('persona')=='regular' else 0
            configured = settings['transition' if roll is not None else 'chance']
            if configured is not None:
                chance = configured
            if settings['strict'] and settings['chance'] == 0:
                return ground[0] if ground else None
            attack=air[0] if air else None
            if (attack is None and not defense and bot.get('persona')!='premium'
                    and 'aviation' in mode.get('customAllowedGroups', ('aviation',))):
                # A native strike-drone offer is a CAS fallback, not an
                # interceptor or a nuclear delivery aircraft. Its rank,
                # country, enabled state and exact payload come from the offer.
                attack=next((dict(offer,role='strike_uav',antiAir=False)
                    for offer in spawn_points.support_offers(active,bot['country'])
                    if offer['kind']=='strike_uav' and offer['unit'] not in used
                    and type(offer.get('cost')) in (int,float) and math.isfinite(offer['cost'])
                    and offer['cost']>=0 and affordable(offer)),None)
            saved=bot.get('transitionDecision',{})
            draw=roll if roll is not None else saved['roll'] if saved.get('lifeIndex')==bot['lifeIndex'] \
                else _air_choice_roll(bot,next_life)
            if choice is None and attack and (not ground or draw<chance):
                choice=attack
            if choice is None and ground:choice=ground[0]
    return choice


def _advance_with_spawn_points(active,bot,payload,catalog,next_life,used):
    """Only the real-death caller advances and charges the next sortie."""
    live=_live_participants(active,payload) if 'liveBotIds' in payload else None
    choice=_nuclear_sortie(active,bot,payload,next_life)
    if choice is None:
        choice=_spawn_point_choice(active,bot,payload,catalog,next_life,used,live)
    pending=bot.get('pendingTransition')
    if choice is None:
        moment=payload.get('missionTime',0)
        if type(moment) not in (int,float) or not math.isfinite(moment) or not 0<=moment<=86400:
            raise ValueError('Invalid AI departure time')
        bot['departed']=True
        bot['exitAt']=moment+1+bot.get('profileSeed',0)%3
    else:
        spawn_points.spend(active,choice['unit'],f'life:{next_life}',
                           _choice_loadout(choice),bot['spawnPoints'])
        bot.update(unit=choice['unit'],weapon=choice['weapon'],selectedRole=choice['role'],antiAir=choice['antiAir'])
        for key in ('custom','customMounts'):
            bot.pop(key,None)
            if key in choice:
                bot[key]=choice[key]
        if 'customSettings' not in active['modeRules'] and not _unused_lineup_slot(bot, choice['unit'], used):
            battle_backups.consume_npc(bot,choice['unit'])
        used.append(choice['unit'])
        if 'taskSortieDecision' in choice:
            bot['lastTaskSortieDecision'] = choice['taskSortieDecision']
    if pending is not None:
        same=choice is not None and all(choice.get(key)==pending.get(key)
            for key in ('unit','weapon','role','antiAir','custom','customMounts'))
        bot['lastTransition']={**pending,'status':'consumed' if same else 'superseded'}
        bot.pop('pendingTransition',None)
    bot['lifeIndex']=next_life

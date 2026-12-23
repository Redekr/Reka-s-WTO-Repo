"""Local selection of original task assets; server rotation metadata stays explicit."""
import copy
from pathlib import Path
import random
import re

import modes
import spawn_layouts
from schema_compat import load_catalog_tolerant

ROOT=Path(__file__).resolve().parents[1]
# Air levels that have both an original Nuclear Escalation TDM task and a
# matching offline air mode-world.  Archipelago still needs an offline map
# layout before it can be selected by the WOP air battle launcher.
NUCLEAR_TDM_LEVELS = {
    'levels/air_kamchatka.bin',
    'levels/air_south_eastern_city.bin',
}
_catalog_key=None
_catalog=None

def load_catalog(path):
    global _catalog_key,_catalog
    stamp=path.stat()
    key=(str(path.resolve()),stamp.st_mtime_ns,stamp.st_size)
    if key!=_catalog_key:
        loaded=load_catalog_tolerant(
            path, name='mode-worlds', required_types={'maps': list},
            known_top_keys={'serverRotationAvailable', 'unsupported'},
            entry_container='maps', known_entry_keys={
                'airSpawn', 'airSpawnBand', 'airfields', 'blueSpawn', 'blueSpawnPoints', 'bombTargets',
                'boundary', 'captures', 'difficulty', 'file', 'geometryMaxBR', 'geometryMinBR',
                'groundTargets', 'group', 'heliSpawn', 'helipads', 'id', 'level', 'locName', 'maxBR',
                'minBR', 'redSpawn', 'redSpawnPoints', 'serverWeight', 'source', 'spawnLayout',
            },
        )
        _catalog=loaded
        _catalog_key=key
    return _catalog

def _in_mode(world, mode):
    return world['group'] == mode['group'] and world['difficulty'] == mode['difficulty']


def _in_rating(world, rating):
    return (world['geometryMinBR'] <= rating <= world['geometryMaxBR']
            and (world['minBR'] is None or world['minBR'] <= rating)
            and (world['maxBR'] is None or world['maxBR'] >= rating))


def _banned_levels(profile, mode_id):
    return set(profile.get('mapBans', {}).get(mode_id, ()))


def preferences(profile, mode_id):
    mode = modes.MODES.get(mode_id)
    if mode is None or mode.get('cooperative'):
        raise ValueError('此模式没有地图禁用设置。')
    path = ROOT/'data/mode-worlds/catalog.json'
    if not path.is_file():
        raise ValueError('没有找到离线地图列表。')

    banned = _banned_levels(profile, mode_id)
    levels = {}
    by_rating = {}
    for world in load_catalog(path)['maps']:
        if not _in_mode(world, mode):
            continue
        level = world['level']
        first = modes.rating_step(world['geometryMinBR'])
        last = modes.rating_step(world['geometryMaxBR'])
        for step in range(first, last + 1):
            rating = modes.step_rating(step)
            if not _in_rating(world, rating):
                continue
            by_rating.setdefault(step, set()).add(level)
            row = levels.setdefault(level, {'id': level, 'level': level, 'locName': world['locName'],
                                            'minBR': rating, 'maxBR': rating})
            row['minBR'] = min(row['minBR'], rating)
            row['maxBR'] = max(row['maxBR'], rating)

    enabled_pools = [pool - banned for pool in by_rating.values()]
    has_empty_pool = any(not pool for pool in enabled_pools)
    protected = {next(iter(pool)) for pool in enabled_pools if len(pool) == 1}
    return {'modeId': mode_id, 'maps': [
        {**levels[level], 'banned': level in banned, 'canBan': not has_empty_pool and level not in protected}
        for level in sorted(levels)]}


def set_banned(profile, payload):
    if set(payload) != {'modeId', 'mapId', 'banned'}:
        raise ValueError('无效的地图禁用设置。')
    mode_id, level, banned = (payload[key] for key in ('modeId', 'mapId', 'banned'))
    if not isinstance(mode_id, str) or not isinstance(level, str) or type(banned) is not bool:
        raise ValueError('无效的地图禁用设置。')
    row = next((row for row in preferences(profile, mode_id)['maps'] if row['id'] == level), None)
    if row is None:
        raise ValueError('这张地图不适用于所选模式。')
    if banned == row['banned']:
        return
    if banned and not row['canBan']:
        raise ValueError('每个分房至少需要启用一张可用地图。')

    bans = profile.setdefault('mapBans', {})
    updated = _banned_levels(profile, mode_id)
    if banned:
        updated.add(level)
    else:
        updated.discard(level)
    if updated:
        bans[mode_id] = sorted(updated)
    else:
        bans.pop(mode_id, None)


def fleet_spawn_fits(world, match, catalog_units, bot_count=31):
    """Return whether a fleet task can host this lineup and its AI roster.

    A fleet side can mix ships and boats.  Requiring 16 berths of every hull
    group in the player's lineup rejects otherwise valid maps (for example a
    map with 32 ship berths and 15 boat berths for a ship+boat lineup).  The
    planner assigns each bot to whichever hull group still has a free berth,
    so only the player's reserved berths and the combined AI berth capacity
    matter.  ``bot_count`` is the total number of AI bots; it defaults to 31
    for normal battles (16 per side).
    """
    required = spawn_layouts.surface_groups(match['lineup'], catalog_units)
    if required:
        layout = spawn_layouts.native_layouts().get(world['id'])
        if not layout:
            return False
        berths = {
            side: {
                group: len({spawn_layouts.position_key(point)
                            for point in layout.get(side, {}).get(group, ())})
                for group in ('ships', 'boats')
            }
            for side in ('1', '2')
        }
        # SpawnLayout reserves one berth per player lineup group on side 1.
        if any(berths[side][group] < 1 for side in berths for group in required):
            return False
        enemy = (bot_count + 1) // 2
        ally = bot_count - enemy
        if sum(berths['1'].values()) - len(required) < ally:
            return False
        if sum(berths['2'].values()) < enemy:
            return False
        return True
    if not match.get('navalPlayerAir'):
        return False
    # An empty set otherwise passes naval_layout_fits vacuously, even on
    # maps without any usable reference berth or sufficient AI positions.
    kinds = {kind for kind in ('ships', 'boats') if spawn_layouts.naval_layout_fits(world, {kind})}
    return bool(kinds) and all(kinds.intersection(groups) for groups in match.get('navalBotHullGroups', {}).values())


def _ec_world(match, physical):
    import json
    difficulty = match['difficulty']
    key = 'wop_ec_moresby_' + difficulty + '_t' + str(physical)
    directory = ROOT / 'data/mode-worlds'
    layout = json.loads((directory / 'wop_ec_berths.json').read_bytes())
    if not (ROOT / 'client/levels/port_moresby.bin').is_file():
        raise ValueError('莫尔兹比港地图不存在。')
    # Backend rosters and squad ledgers are always local-first. Native EC
    # remains in map coordinates; flip the two berth pools for a B start.
    if physical == 2:
        layout = {'1': layout['2'], '2': layout['1']}
    match['navalECArmy'] = physical
    spawn_layouts.native_layouts()[key] = layout
    match.update(template='naval_ec_moresby_b' if physical == 2 else 'naval_ec_moresby', timeLimit=180, navalEC=True, maxLives=0)
    return dict(id=key, group='fleet', difficulty=difficulty, spawnLayout=difficulty,
                file='wop_ec_moresby_b.blk' if physical == 2 else 'wop_ec_moresby.blk', level='levels/port_moresby.bin',
                source='gamedata/missions/cta/ships/enduring_confrontation/port_moresby_n2m.blk',
                locName='missions/_N2M;location/port_moresby', rotationMetadataVerified=False,
                blueSpawn=layout['1']['ships'][0]['tm'], redSpawn=layout['2']['ships'][0]['tm'],
                blueSpawnPoints=layout['1']['ships'], redSpawnPoints=layout['2']['ships'],
                airfields={'t1':[], 't2':[]}, helipads={'t1':[], 't2':[]}, airSpawn=None,
                heliSpawn=None, captures=[], boundary=None, geometryMinBR=1, geometryMaxBR=7.7,
                minBR=None, maxBR=None, serverWeight=None)


def choose(profile,match,rng=None,*,catalog_units=None):
    if (match.get('id') in ('offline_fleet_arcade','offline_fleet_realistic')
            and match.get('group') == 'fleet' and not match.get('eventId')
            and 'customSettings' not in match and match.get('difficulty') in ('arcade','realistic')
            and profile.get('options', {}).get('navalECArcade' if match['difficulty']=='arcade' else 'navalECRealistic') is True):
        options = profile['options']
        last = options.get('lastNavalECArmy')
        physical = 3 - last if last in (1, 2) else 2
        world = _ec_world(match, physical)
        options['lastNavalECArmy'] = physical
        return world
    path = ROOT/'data/mode-worlds/catalog.json'
    if not path.is_file():return None
    catalog=load_catalog(path)
    map_rating=match.get('maxBattleRating',match['battleRating']) \
        if match.get('id')=='offline_aviation_realistic' else match['battleRating']
    pool=[m for m in catalog['maps'] if _in_mode(m,match) and _in_rating(m,map_rating)]
    nuclear=bool(match.get('nuclearEscalation'))
    if nuclear:
        pool=[m for m in pool if m['level'] in NUCLEAR_TDM_LEVELS]
    if match['group']=='fleet' and catalog_units is not None:
        pool = [world for world in pool if fleet_spawn_fits(world, match, catalog_units)]
    if not pool:raise ValueError('所选模式没有可用的原版地图任务')
    banned = set() if nuclear else _banned_levels(profile, match.get('id'))
    pool = [world for world in pool if world['level'] not in banned]
    if not pool:
        raise ValueError('当前分房的地图均已禁用，请在地图偏好中启用至少一张。')
    if match['group']=='fleet' and catalog_units is not None and match.get('countries'):
        # Prefer layouts that can realize every available weighted category.
        # Do not re-enable banned levels or constrain air-only teams.
        from ai_loadout_compat import fleet_surface_policy, fleet_surface_pools, naval_air_settings
        starts = (naval_air_settings(match) or {}).get('startMode') or {}
        wanted = set()
        surface = {**match, **(match.get('navalSurfaceBR') or {})}
        for army, side in ((1,'ally'), (2,'enemy')):
            if isinstance(starts, dict) and starts.get(side)=='airOnly':
                continue
            policy = fleet_surface_policy(surface, catalog_units, army)
            if policy:
                pools = fleet_surface_pools(policy, catalog_units, {'ships','boats'})
                wanted.update(catalog_units[n]['shopGroup'] for _, names in pools.values() for n in names)
        if wanted:
            pool = [w for w in pool if spawn_layouts.naval_layout_fits(w, wanted)] or pool
    rng=rng or random.SystemRandom()
    levels=sorted({m['level'] for m in pool})
    level=rng.choice(levels)
    selected=copy.deepcopy(rng.choice([m for m in pool if m['level']==level]))
    prepare_spawn_sites(selected, match['group'], rng)
    selected['rotationMetadataVerified']=catalog.get('serverRotationAvailable',False)
    return selected


def prepare_spawn_sites(selected, group, rng, reserve_both=False):
    """Group each map's native stands by spawn site and reserve a player stand."""
    for key in ('blueSpawnPoints','redSpawnPoints'):
        groups={}
        for point in selected.get(key,[]):
            # Native maps use both _zone01/_zone_01 and numbered stand suffixes
            # such as spawn_01_hardcore_03. Reserve one stand per spawn site,
            # rather than reserving every stand and leaving all allies at the
            # same fallback position.
            site=re.sub(r'(?:_zone_?\d+|_\d+)$','',point['name'],flags=re.I)
            groups.setdefault(site,[]).append({**point, 'site':site} if group=='army' else point)
        batches=list(groups.values())
        rng.shuffle(batches)
        for batch in batches:
            rng.shuffle(batch)
            if (key=='blueSpawnPoints' or reserve_both) and batch:batch[0]={**batch[0],'playerReserved':True}
        selected[key]=[batch[index] for index in range(max(map(len,batches),default=0))
                       for batch in batches if index<len(batch)]
        if selected[key]:selected['blueSpawn' if key=='blueSpawnPoints' else 'redSpawn']=selected[key][0]['tm']

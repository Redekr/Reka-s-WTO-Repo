"""Runtime patches that turn the stock offline infantry mode into a scenario mode.

Nothing in the game directory is modified. ``runner.py`` starts the local profile
service, installs the import hook from ``hook.py`` and only then imports the
backend, so the stock ``make_match``/``selection`` are wrapped in memory. The
wrappers change behaviour only when ``scenario.json`` exists with ``enabled: true``;
any plugin failure is logged and the stock match is returned so the game stays
playable.
"""
import json
import re
import threading
import time
import traceback
from pathlib import Path

from wop_infantry_plugin import __version__ as PLUGIN_VERSION
from wop_infantry_plugin import scenario

PLUGIN_BUILD = '2026-12-18-r1'

PLUGIN_DIR = Path(__file__).resolve().parents[1]
ROOT = scenario.PROJECT_ROOT
STATUS_PATH = PLUGIN_DIR / 'status.json'
LOG_PATH = PLUGIN_DIR / 'plugin.log'
NATIVE_PRESETS_PATH = PLUGIN_DIR / 'vehicle-presets.json'
AIRCRAFT_PRESETS_PATH = PLUGIN_DIR / 'aircraft-presets.json'

_state = {'installed': False, 'applied': 0, 'last_error': None, 'native_presets': None}
_ai_target = threading.local()
_CUSTOM_PRESET = re.compile(r'^custom[A-Za-z0-9_]*$')

# Known gaps in vehicle-presets.json (the native export parser misses these
# units).  Keep this table in sync with gui/infantry_view.py; without it an AI
# queue containing the unit aborts apply_scenario and loses the rest of the
# scenario (saved custom loadouts, AI presets and AI queues).
VEHICLE_PRESET_FALLBACKS = {
    'ussr_btr_90_2004': ['tank_weapon_preset_default'],
}


def _log(message):
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open('a', encoding='utf8') as stream:
            stream.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {message}\n')
    except OSError:
        pass


def _write_status(**status):
    payload = {'installed': _state['installed'], 'applied': _state['applied'],
               'lastError': _state['last_error'], 'pluginDir': str(PLUGIN_DIR),
               'configPath': str(scenario.CONFIG_PATH), 'updated': time.time(),
               'pluginVersion': PLUGIN_VERSION, 'pluginBuild': PLUGIN_BUILD}
    payload.update(status)
    try:
        STATUS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf8')
    except OSError:
        pass


def _fail(message):
    _state['last_error'] = str(message)
    _log(f'error: {message}')
    _write_status(**{'lastError': _state['last_error']})
    return _state['last_error']


def native_presets():
    """Vehicle -> native weapon preset names, built from client/aces.vromfs.bin."""
    if _state['native_presets'] is None:
        table = {}
        try:
            table = json.loads(NATIVE_PRESETS_PATH.read_text(encoding='utf8')).get('units', {})
        except (OSError, ValueError):
            _log('vehicle-presets.json missing or invalid; only export-known vehicles work')
        _state['native_presets'] = table
    return _state['native_presets']


def scenario_active(config):
    return bool(config and config.get('enabled'))


def map_row_for(config):
    return scenario.MAPS[config['mapId']]


def _load_map_deployment(infantry, map_row):
    return infantry._load_deployment(infantry.ERA_DATA[map_row['native_era']]['path'])


def _deployment_catalog(infantry):
    """Map unit name -> export entry across every infantry era export."""
    units = {}
    for settings in infantry.ERA_DATA.values():
        try:
            deployment = infantry._load_deployment(settings['path'])
        except Exception:  # noqa: BLE001 - a missing era export must not break the others
            continue
        for name, entry in deployment['units'].items():
            units.setdefault(name, entry)
    return units


def _spawn_footprints(deployment, helipad):
    footprints = dict(deployment['footprints']['1'])
    if helipad is None:
        return footprints
    for group, base in deployment['bases']['1'].items():
        if base['kind'] != 'helicopter' or group not in helipad['stands']:
            continue
        tm = helipad['stands'][group]
        footprints[base['members'][0]] = dict(pos=tm[3], radiusSq=sum(x * x for x in tm[0]))
    return footprints


def _helipad_for(deployment, rank):
    bands = deployment.get('helipadBands') or []
    if not bands:
        return None
    for band in bands:
        if band['rankRange'][0] <= rank <= band['rankRange'][1]:
            return band
    return bands[0]


def _expand_play_boundary(text):
    """Replace the authored battle_area polygon with a map-covering square."""
    pattern = re.compile(
        r'((?:"battle_area\s+"|battle_area_ground)\s*\{.*?)'
        r'((?:[ \t]*polygonPoint:p3=[^\n]*\n)+)',
        re.S)
    match = pattern.search(text)
    if match is None:
        return text
    head = re.sub(r'topY:r=[^\n]*', 'topY:r=20000.0', match.group(1), count=1)
    points = ''.join(
        f'    polygonPoint:p3={x}, 0, {z}\n'
        for x, z in ((-30000, -30000), (30000, -30000), (30000, 30000), (-30000, 30000)))
    return text[:match.start()] + head + points + text[match.end():]


def _move_player_air_spawns(text, map_row):
    """Put the two authored air-spawn areas 1000m above the two helipads."""
    t1 = map_row.get('helipad_t1')
    t2 = map_row.get('helipad_t2')
    placements = [('t1_air_spawn_arcade', t1), ('t1_air_spawn_hardcore', t2 or t1)]
    for name, airfield in placements:
        if not airfield:
            continue
        x, y, z = airfield
        pattern = re.compile(
            rf'({re.escape(name)}\s*\{{.*?tm:m=\[\[[^\]]*\]\s*\[[^\]]*\]\s*\[[^\]]*\]\s*\[)([^\]]*)(\]\])',
            re.S)
        text = pattern.sub(lambda m: m.group(1) + f'{x:.3f}, {y + 1000.0:.2f}, {z:.3f}' + m.group(3), text, count=1)
    return text


def _disable_play_boundary(text):
    """Disable native map-area warning/kill for the infantry battle boundary."""
    pattern = re.compile(
        r'(missionBattleArea\s*\{[^}]*?area:t="(?:battle_area\s+|battle_area_ground)"[^}]*?\})',
        re.S)
    def repl(match):
        block = match.group(1)
        for field in ('ground', 'killOutOfBattleArea', 'mapArea', 'airMapArea', 'killArea'):
            block = re.sub(rf'\b{field}:b=(?:yes|no)', f'{field}:b=no', block)
        return block
    return pattern.sub(repl, text)


def _add_airfield_spawn(text, map_row):
    """Add a synthetic airfield area for first-wave fixed-wing takeoff.

    ``airfield_t1`` must be the *measured runway ground height* for the map
    (see ``DBGSPAWN ... respawn ground`` in the client log), not the centre of
    the imported airfield zone volume. The zone centre can sit tens of metres
    above the runway; respawning there drops a cold aircraft and it crashes.
    """
    airfield = map_row.get('airfield_t1')
    if not airfield or 't1_airfield_spawn{' in text:
        return text
    x, y, z = airfield
    area = (
        '  t1_airfield_spawn{\n'
        '    type:t="Sphere"\n'
        f'    tm:m=[[300.0, 0.0, 0.0] [0.0, 300.0, 0.0] [0.0, 0.0, 300.0] [{x:.3f}, {y + 1.0:.3f}, {z:.3f}]]\n'
        '    objLayer:i=0\n'
        '    props{\n'
        '    }\n'
        '  }\n\n'
    )
    marker = text.find('objLayers{')
    if marker < 0:
        return text
    close = text.rfind('}', 0, marker)
    if close < 0:
        return text
    return text[:close] + area + text[close:]


def _write_mission_variant(map_row, environment, weather):
    source = ROOT / map_row['data_dir'] / map_row['mission_file']
    if not source.is_file():
        raise scenario.ScenarioError(f'步兵任务文件缺失：{source.relative_to(ROOT).as_posix()}')
    text = scenario.mission_variant_text(source.read_text(encoding='utf8'), environment, weather)
    text = _move_player_air_spawns(text, map_row)
    text = _expand_play_boundary(text)
    text = _add_airfield_spawn(text, map_row)
    text = _disable_play_boundary(text)
    scenario.MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
    target = scenario.MISSIONS_DIR / f'{map_row["mission"]}_{environment}_{weather}.blk'
    target.write_text(text, encoding='utf8')
    return target


def _real_presets(name, native, config):
    """Presets the client will accept for this vehicle.

    Priority: explicit config override, the era export, the native unit BLK table
    built from client/aces.vromfs.bin, plus the player's saved custom loadouts
    (``custom0``...). Never fabricated.
    """
    override = (config.get('presets') or {}).get(name)
    rows = list(override) if override else []
    if not rows:
        rows = list(native.get('presets') or [])
    if not rows:
        rows = list(native_presets().get(name) or [])
    if not rows:
        rows = list(VEHICLE_PRESET_FALLBACKS.get(name) or [])
    if config.get('useSavedLoadouts', True):
        saved = scenario.saved_loadout_presets().get(name) or []
        rows.extend(entry for entry in saved if entry not in rows)
    if not rows:
        raise scenario.ScenarioError(
            f'无法确定 {name} 的武器预设；请在 scenario.json 的 presets 中显式指定该载具的预设名。')
    return rows


def _insert_vehicles(match, config, catalog, export_units):
    lineups = {army: list(names) for army, names in match['teamLineups'].items()}
    units = match['infantryUnits']
    if not config['keepEraVehicles']:
        lineups = {army: [name for name in names if units[name]['kind'] == 'human']
                   for army, names in lineups.items()}
    added = {}
    for army, picks in (('1', config['driverVehicles']), ('2', config['enemyVehicles'] or ())):
        for name in picks:
            if name not in lineups[army]:
                lineups[army].append(name)
            native = export_units.get(name) or {}
            kind = scenario.vehicle_kind(catalog[name]) or native.get('kind') or 'tank'
            entry = dict(kind=kind, presets=_real_presets(name, native, config),
                         uses=config['vehicleUses'], anyPreset=True)
            if army == '1' and config.get('playerOnlyVehicles'):
                entry['playerOnly'] = True
            if native.get('antiArmorPresets'):
                entry['antiArmorPresets'] = native['antiArmorPresets']
            units[name] = entry
            added[name] = kind
    for names in lineups.values():
        if not names:
            raise scenario.ScenarioError('所选时代没有可用的步兵单位。')
    countries = {army: list(rows) for army, rows in match['countries'].items()}
    for name in added:
        country = catalog[name]['country']
        for army in ('1', '2'):
            if country not in countries[army]:
                countries[army].append(country)
    match['teamLineups'] = lineups
    match['lineup'] = lineups['1']
    match['unit'] = lineups['1'][0]
    match['countries'] = countries
    return added


def _override_map(match, config, infantry, catalog):
    map_row = map_row_for(config)
    deployment = _load_map_deployment(infantry, map_row)
    kinds = {name: entry['kind'] for name, entry in match['infantryUnits'].items()
             if entry.get('anyPreset')}
    for army in ('1', '2'):
        available = {base['kind'] for base in deployment['bases'][army].values()}
        picks = config['driverVehicles'] if army == '1' else (config['enemyVehicles'] or ())
        for name in picks:
            kind = kinds.get(name, 'tank')
            if kind not in available:
                site = '直升机坪' if kind == 'helicopter' else '坦克机位'
                raise scenario.ScenarioError(f'{map_row["label"]} 没有{site}，无法出击 {name}。')
    difficulty = match['difficulty']
    ratings = []
    for names in match['teamLineups'].values():
        for name in names:
            unit = catalog.get(name) or {}
            value = (unit.get('battleRatings') or {}).get(difficulty, unit.get('battleRating'))
            if isinstance(value, (int, float)):
                ratings.append(float(value))
    if ratings:
        match['battleRating'] = match['maxBattleRating'] = max(ratings)
        match['minBattleRating'] = min(ratings)
    helipad = _helipad_for(deployment, match.get('sessionEconomicRank', 1))
    variant = _write_mission_variant(map_row, config['environment'], config['weather'])
    mode_map = {'level': map_row['level'], 'bases': deployment['bases'],
                'spawnFootprints': _spawn_footprints(deployment, helipad),
                'locName': map_row['loc_name'], 'captures': deployment.get('captures', []),
                'environment': config['environment'], 'weather': config['weather']}
    if helipad is not None:
        mode_map.update(helipadTemplate=helipad['file'], helipadStands=helipad['stands'],
                        helipadAnchors=helipad['anchors'])
    match['map'] = mode_map
    match['dataDir'] = variant.parent.relative_to(ROOT).as_posix()
    match['missionFile'] = variant.name
    match['mission'] = map_row['mission']
    match['scenarioId'] = (f'{map_row["mission"]}:{config["era"]}:'
                           f'{config["environment"]}:{config["weather"]}')
    match['timeLimit'] = _time_limit(config)
    return match


def _time_limit(config):
    try:
        import mod_loader
        minutes = mod_loader.ACTIVE_POLICY.get('battleMinutes')
        if isinstance(minutes, int):
            return min(90, max(5, minutes))
    except Exception:  # noqa: BLE001 - mod policy is optional
        pass
    return config['timeLimitMinutes']


# Units present in the catalog/char model but not in any infantry-era deployment.
# Their native preset lists were read from aces gamedata/units/humans/*.blk.
HUMAN_PRESET_FALLBACKS = {
    'ak_15': ['ak_15_default', 'ak_15_preset_2', 'ak_15_preset_3', 'ak_15_preset_4'],
    'ussr_pkp_pecheneg': [
        'ussr_pkp_pecheneg_default', 'ussr_pkp_pecheneg_preset_2',
        'ussr_pkp_pecheneg_preset_3', 'ussr_pkp_pecheneg_preset_4',
    ],
    'sv_98': ['svd_m_default', 'svd_m_preset_2'],
}


def _apply_player_infantry(match, config, infantry):
    """Optionally replace the human part of the player's lineup.

    ``None`` keeps the era's stock human lineup.  A list allows any catalog
    human unit, regardless of era/country, while vehicles keep their own
    lineup and AI team lineups remain untouched.
    """
    picked = config.get('playerInfantryUnits')
    if picked is None:
        return
    deployment_units = _deployment_catalog(infantry)
    selected = []
    for name in picked:
        entry = deployment_units.get(name)
        if entry is None:
            fallback_presets = HUMAN_PRESET_FALLBACKS.get(name)
            if fallback_presets:
                entry = {
                    'kind': 'human',
                    'presets': list(fallback_presets),
                    'uses': {'arcade': 2, 'realistic': 2},
                }
        if entry is None or entry.get('kind') != 'human':
            raise scenario.ScenarioError(f'跨时代枪械单位缺少部署数据：{name}')
        deployment_units[name] = entry
        if name not in selected:
            selected.append(name)
    units = match.setdefault('infantryUnits', {})
    # Keep every non-human unit (vehicles) in the player's lineup.
    vehicles = [name for name in (match.get('lineup') or [])
                if (units.get(name) or {}).get('kind') != 'human']
    difficulty = match.get('difficulty', 'arcade')
    for name in selected:
        entry = deployment_units[name]
        uses = entry.get('uses')
        if isinstance(uses, dict):
            uses = uses.get(difficulty, 2)
        normalized = dict(entry)
        normalized['uses'] = int(uses or 0)
        normalized.pop('economicRank', None)
        if isinstance(normalized.get('presets'), list):
            normalized['presets'] = list(normalized['presets'])
        units[name] = normalized
    match['lineup'] = selected + vehicles
    # Do NOT add the player's cross-era picks to teamLineups: the stock AI
    # roster builder uses teamLineups and would then spawn them as AI too.


def _human_infantry_entry(name, deployment_units, difficulty):
    """Normalize one deployment human entry for use in a match."""
    entry = deployment_units.get(name)
    if entry is None:
        fallback_presets = HUMAN_PRESET_FALLBACKS.get(name)
        if fallback_presets:
            entry = {
                'kind': 'human',
                'presets': list(fallback_presets),
                'uses': {'arcade': 2, 'realistic': 2},
            }
    if entry is None or entry.get('kind') != 'human':
        raise scenario.ScenarioError(f'跨时代枪械单位缺少部署数据：{name}')
    deployment_units[name] = entry
    uses = entry.get('uses')
    if isinstance(uses, dict):
        uses = uses.get(difficulty, 2)
    normalized = dict(entry)
    normalized['uses'] = int(uses or 0)
    normalized.pop('economicRank', None)
    if isinstance(normalized.get('presets'), list):
        normalized['presets'] = list(normalized['presets'])
    if isinstance(normalized.get('antiArmorPresets'), dict):
        normalized['antiArmorPresets'] = dict(normalized['antiArmorPresets'])
    return normalized


def _apply_ai_queues(match, config, infantry, catalog):
    """Apply explicit, ordered AI vehicle/infantry rosters for both armies.

    The player's own lineup is deliberately left untouched: this feature edits
    ``teamLineups`` (the stock AI roster source), not ``match['lineup']``.
    Each leaf that is null keeps the pre-existing behavior for that category.
    """
    queues = config.get('aiQueues') or {}
    if not any(
            (queue or {}).get('vehicles') is not None
            or (queue or {}).get('infantry') is not None
            for queue in queues.values()):
        return
    units = match.setdefault('infantryUnits', {})
    lineups = {army: list(names)
               for army, names in (match.get('teamLineups') or {}).items()}
    countries = {army: list(rows)
                 for army, rows in (match.get('countries') or {}).items()}
    deployment_units = _deployment_catalog(infantry)
    difficulty = match.get('difficulty', 'arcade')
    for army, side in (('1', 'ally'), ('2', 'enemy')):
        queue = queues.get(side) or {}
        if queue.get('vehicles') is None and queue.get('infantry') is None:
            continue
        current = list(lineups.get(army) or [])
        humans = [name for name in current
                  if (units.get(name) or {}).get('kind') == 'human']
        vehicles = [name for name in current
                    if (units.get(name) or {}).get('kind') in ('tank', 'helicopter')]
        others = [name for name in current if name not in humans and name not in vehicles]
        if queue.get('infantry') is not None:
            humans = []
            for name in queue['infantry']:
                units[name] = _human_infantry_entry(name, deployment_units, difficulty)
                humans.append(name)
                country = (catalog.get(name) or {}).get('country')
                if country and country not in countries.setdefault(army, []):
                    countries[army].append(country)
        if queue.get('vehicles') is not None:
            vehicles = []
            for name in queue['vehicles']:
                native = deployment_units.get(name) or {}
                kind = scenario.vehicle_kind(catalog[name]) or native.get('kind') or 'tank'
                units[name] = dict(
                    kind=kind, presets=_real_presets(name, native, config),
                    uses=config['vehicleUses'], anyPreset=True)
                if native.get('antiArmorPresets'):
                    units[name]['antiArmorPresets'] = dict(native['antiArmorPresets'])
                vehicles.append(name)
                country = (catalog.get(name) or {}).get('country')
                if country and country not in countries.setdefault(army, []):
                    countries[army].append(country)
        lineups[army] = humans + vehicles + others
    match['teamLineups'] = lineups
    match['countries'] = countries


FIXED_WING_CLASSES = ("exp_fighter", "exp_assault", "exp_bomber")


def _fixed_wing_uses(config):
    path = PLUGIN_DIR / 'fixedWingUses.txt'
    try:
        value = int(path.read_text(encoding='utf8').strip())
        if 1 <= value <= 99:
            return value
    except (OSError, ValueError):
        pass
    try:
        value = int(config.get('fixedWingUses', 3))
    except (TypeError, ValueError):
        value = 3
    return max(1, min(99, value))


def _aircraft_presets(name):
    try:
        table = json.loads(AIRCRAFT_PRESETS_PATH.read_text(encoding='utf8')).get('units', {})
    except (OSError, ValueError):
        return [f'{name}_default']
    presets = list(table.get(name) or [])
    default = f'{name}_default'
    # Do not prepend a fallback preset that the flight model does not have;
    # Tu-4 and some event aircraft have no *_default weapon preset.
    if not presets:
        presets = [default]
    return presets


def _apply_player_fixed_wing(match, config, catalog):
    """Experimental player-only fixed-wing support.

    Registers a synthetic airborne spawn (``player_air_spawn``) and airplane
    entries.  AI team lineups are intentionally untouched.
    """
    picked = config.get('fixedWingUnits')
    if not picked:
        return
    units = match.setdefault('infantryUnits', {})
    selected = []
    for name in picked:
        unit = catalog.get(name)
        if unit is None or unit.get('class') not in FIXED_WING_CLASSES:
            raise scenario.ScenarioError(f'固定翼单位数据缺失：{name}')
        selected.append(name)
        presets = _aircraft_presets(name)
        if config.get('useSavedLoadouts', True):
            try:
                for preset in scenario.saved_loadout_presets().get(name) or []:
                    if preset not in presets:
                        presets.append(preset)
            except Exception:
                pass
        units[name] = {
            'kind': 'airplane',
            'presets': presets,
            'uses': _fixed_wing_uses(config),
            'antiArmorPresets': {},
        }
    # Keep every existing non-air unit; put fixed-wing after firearms and
    # before ground vehicles.
    roster = list(match.get('lineup') or [])
    humans = [u for u in roster if (units.get(u) or {}).get('kind') == 'human']
    vehicles = [u for u in roster
                if u not in selected and (units.get(u) or {}).get('kind') not in ('human', 'airplane')]
    match['lineup'] = humans + selected + vehicles
    mode_map = match.setdefault('map', {})
    bases = mode_map.setdefault('bases', {}).setdefault('1', {})
    # Native changeUnit accepts authored airfield spawn targets; a synthetic
    # high-altitude area alone is rejected as native_unavailable. Kivu only
    # authors the hardcore target.
    airfield_target = 't1_airfield_spawn'
    bases['t1_airfield_spawn'] = {
        'kind': 'airplane',
        'label': '机场起飞',
        'members': [airfield_target],
    }
    has_t2 = bool(scenario.MAPS[config['mapId']].get('airfield_t2'))
    if has_t2:
        bases['t1_air_spawn'] = {
            'kind': 'airplane',
            'label': '一号停机坪上空 1000m',
            'members': ['t1_air_spawn_arcade'],
        }
        bases['t2_air_spawn'] = {
            'kind': 'airplane',
            'label': '二号停机坪上空 1000m',
            'members': ['t1_air_spawn_hardcore'],
        }
    else:
        bases['t1_air_spawn'] = {
            'kind': 'airplane',
            'label': '一号停机坪上空 1000m',
            'members': ['t1_air_spawn_hardcore'],
        }
    footprints = mode_map.setdefault('spawnFootprints', {})
    airfield = scenario.MAPS[config['mapId']].get('airfield_t1')
    if airfield:
        footprints[airfield_target] = {'pos': [airfield[0], airfield[1] + 1.0, airfield[2]], 'radiusSq': 25.0}
    for air_target, airfield2 in (('t1_air_spawn_arcade', scenario.MAPS[config['mapId']].get('airfield_t1')),
                                  ('t1_air_spawn_hardcore', scenario.MAPS[config['mapId']].get('airfield_t2') or scenario.MAPS[config['mapId']].get('airfield_t1'))):
        if airfield2:
            footprints.setdefault(air_target, {'pos': [airfield2[0], airfield2[1] + 1000.0, airfield2[2]], 'radiusSq': 100.0})
    match['fixedWingUnits'] = selected


def _apply_ai_loadout_config(match, config):
    """Attach AI-only preset restrictions and the team anti-tank target."""
    restrictions = {}
    for name, allowed in (config.get('infantryPresets') or {}).items():
        entry = (match.get('infantryUnits') or {}).get(name)
        if not isinstance(entry, dict) or entry.get('kind') != 'human':
            continue
        current = entry.get('presets') or []
        chosen = [preset for preset in current if preset in allowed]
        if not chosen:
            _log(f'infantryPresets[{name}] 在当前时代没有可用预设，已忽略')
            continue
        if len(chosen) == len(current):
            continue
        restrictions[name] = chosen
    if restrictions:
        match['aiInfantryPresets'] = restrictions
    target = config.get('teamAntiTankTarget')
    if type(target) is int:
        match['teamAntiTankTarget'] = target


def apply_scenario(infantry, match, config, catalog):
    """Return a match document adapted to the launcher configuration."""
    if not match or match.get('eventId') != infantry.EVENT_ID:
        return match
    deployment = _load_map_deployment(infantry, map_row_for(config))
    config = scenario.validate(config, catalog, map_bases=deployment['bases'])
    _insert_vehicles(match, config, catalog, _deployment_catalog(infantry))
    _apply_player_infantry(match, config, infantry)
    _apply_ai_queues(match, config, infantry, catalog)
    match['playerOnlyVehicles'] = bool(config.get('playerOnlyVehicles'))
    match['maxAiVehicles'] = int(config.get('maxAiVehicles') or 0)
    bonus = int(config.get('infantryUsesBonus') or 0)
    if bonus:
        for entry in match['infantryUnits'].values():
            if entry.get('kind') == 'human':
                entry['uses'] = min(99, int(entry.get('uses', 0)) + bonus)
    match = _override_map(match, config, infantry, catalog)
    _apply_player_fixed_wing(match, config, catalog)
    # Add every saved custom infantry loadout (custom0...) to the matching
    # human unit's preset list.  Without this the deployment client only sees
    # native presets and never sends a saved custom preset to the spawn path.
    if config.get('useSavedLoadouts', True):
        saved = scenario.saved_loadout_presets()
        for name, entry in (match.get('infantryUnits') or {}).items():
            if entry.get('kind') != 'human':
                continue
            presets = entry.setdefault('presets', [])
            for preset in saved.get(name, []):
                if preset not in presets:
                    presets.append(preset)
    # Restrict the presets an AI soldier may draw for each human unit.  The
    # player's shared infantryUnits entries are left untouched; the AI wrappers
    # pass filtered copies of the mode rules to the stock selectors.
    _apply_ai_loadout_config(match, config)
    match['era'] = config['era']
    match['infantryPluginVersion'] = PLUGIN_VERSION
    match['infantryPluginBuild'] = PLUGIN_BUILD
    return match


def _stock_match(infantry, side, catalog, difficulty, era):
    return infantry.__stock_make_match__(side, catalog, difficulty, era)


def _patch_make_match(infantry):
    original = infantry.make_match
    infantry.__stock_make_match__ = original

    def make_match(side, catalog, difficulty='arcade', era='modern'):
        try:
            config = scenario.load_config()
        except scenario.ScenarioError as error:
            # Fail open: a broken config must never disable the infantry event.
            _fail(f'配置读取失败，已回退原版步兵：{error}')
            return _stock_match(infantry, side, catalog, difficulty, era)
        if not scenario_active(config):
            _write_status(enabled=False)
            return _stock_match(infantry, side, catalog, difficulty, era)
        try:
            # The client's event button chooses an era, but the scenario file is
            # authoritative.  Build the stock match from the configured era;
            # otherwise only match['era'] changes while the infantry lineups,
            # names and vehicle cards remain from the clicked event.
            configured_era = config.get('era')
            stock_era = configured_era if configured_era in scenario.ERAS else era
            match = _stock_match(infantry, side, catalog, difficulty, stock_era)
            match = apply_scenario(infantry, match, config, catalog)
        except scenario.ScenarioError as error:
            _fail(f'场景配置无效，已回退原版步兵：{error}')
            return match
        except Exception as error:  # noqa: BLE001 - never break a sortie silently
            _state['last_error'] = f'{type(error).__name__}: {error}'
            _log(traceback.format_exc())
            _write_status(**{'lastError': _state['last_error']})
            return match
        _state['last_error'] = None
        _state['applied'] += 1
        _write_status(enabled=True, lastApplied=scenario.describe(config),
                      dataDir=match.get('dataDir'), missionFile=match.get('missionFile'),
                      pluginVersion=PLUGIN_VERSION, pluginBuild=PLUGIN_BUILD)
        _log(f'infantry scenario applied: plugin={PLUGIN_VERSION} build={PLUGIN_BUILD} {scenario.describe(config)}')
        return match

    infantry.make_match = make_match


def _count_ai_vehicles(active, excluded_id):
    rules = (active or {}).get('modeRules') or {}
    slots = rules.get('infantryUnits') or {}
    count = 0
    for team in (active or {}).get('botPlan', {}).get('teams', []):
        for other in team.get('players', []):
            if other.get('id') == excluded_id or other.get('departed'):
                continue
            unit = other.get('unit')
            if (slots.get(unit) or {}).get('kind') in ('tank', 'helicopter'):
                count += 1
    return count


def _restricted_ai_units(rules):
    """Return AI-only copies of human entries with preset rules applied.

    The player's shared entries stay untouched.  Saved custom presets
    (``custom0``...) are not in the deployment's ``antiArmorPresets`` table;
    for a unit with native anti-tank roles, allowed custom presets are added to
    the AI copy with the unit's launcher role (or its native role when it has
    no launcher role), so role-assigned soldiers can pick them and the team
    anti-tank target can count them.
    """
    restrictions = (rules or {}).get('aiInfantryPresets')
    units = (rules or {}).get('infantryUnits')
    if not isinstance(units, dict):
        return None
    if not isinstance(restrictions, dict):
        restrictions = {}
    result = None
    for name, entry in units.items():
        if not isinstance(entry, dict) or entry.get('kind') != 'human':
            continue
        allowed = restrictions.get(name)
        allowed_set = None
        if isinstance(allowed, (list, tuple)):
            allowed_set = {preset for preset in allowed if isinstance(preset, str)}
        current = entry.get('presets') or []
        if allowed_set is not None:
            presets = [preset for preset in current if preset in allowed_set]
            if not presets:
                continue
        else:
            presets = list(current)
        anti = entry.get('antiArmorPresets') if isinstance(entry.get('antiArmorPresets'), dict) else {}
        natives = {preset: role for preset, role in anti.items()
                   if allowed_set is None or preset in allowed_set}
        roles = []
        for role in anti.values():
            if isinstance(role, str) and role not in roles:
                roles.append(role)
        new_anti = dict(natives)
        if roles:
            custom_role = 'launcher' if 'launcher' in roles else roles[0]
            for preset in presets:
                if isinstance(preset, str) and _CUSTOM_PRESET.match(preset):
                    new_anti.setdefault(preset, custom_role)
        if allowed_set is None and new_anti == anti:
            continue
        if result is None:
            result = dict(units)
        copy = dict(entry)
        copy['presets'] = presets
        if new_anti or 'antiArmorPresets' in entry:
            copy['antiArmorPresets'] = new_anti
        result[name] = copy
    return result


def _ai_infantry_match(match):
    if not isinstance(match, dict):
        return match
    units = _restricted_ai_units(match)
    if units is None:
        return match
    copy = dict(match)
    copy['infantryUnits'] = units
    return copy


def _ai_infantry_active(active):
    if not isinstance(active, dict):
        return active
    rules = active.get('modeRules')
    units = _restricted_ai_units(rules)
    if units is None:
        return active
    new_rules = dict(rules)
    new_rules['infantryUnits'] = units
    copy = dict(active)
    copy['modeRules'] = new_rules
    return copy


def _patch_infantry_ai(infantry):
    """Player-only vehicles, AI vehicle cap, AI presets and anti-tank target."""
    if getattr(infantry, '__file_plugin_ai_patched__', False):
        return
    original_configure = infantry.configure_bot
    original_target = getattr(infantry, 'launcher_squad_target', None)
    if original_target is not None:
        def launcher_squad_target(team_size):
            target = getattr(_ai_target, 'value', None)
            if type(target) is int and target >= 0:
                return target
            return original_target(team_size)

        infantry.launcher_squad_target = launcher_squad_target
        infantry.__stock_launcher_squad_target__ = original_target

    def configure_bot(bot, index, team_size, match, catalog):
        ai_match = _ai_infantry_match(match)
        previous = getattr(_ai_target, 'value', None)
        _ai_target.value = (match or {}).get('teamAntiTankTarget')
        try:
            result = original_configure(bot, index, team_size, ai_match, catalog)
        finally:
            _ai_target.value = previous
        if match.get('playerOnlyVehicles') and bot.get('vehicleLineup'):
            bot['vehicleLineup'] = [
                name for name in bot['vehicleLineup']
                if not (match.get('infantryUnits', {}).get(name) or {}).get('playerOnly')
            ]
        return result

    infantry.__stock_configure_bot__ = original_configure
    infantry.configure_bot = configure_bot

    original_next = infantry.next_sortie

    def next_sortie(active, bot):
        rules = (active or {}).get('modeRules') or {}
        ai_active = _ai_infantry_active(active)
        previous = getattr(_ai_target, 'value', None)
        _ai_target.value = rules.get('teamAntiTankTarget')
        try:
            result = original_next(ai_active, bot)
            if not result:
                return result
            unit = result[0]
            slots = (ai_active.get('modeRules') or {}).get('infantryUnits') or {}
            if (slots.get(unit) or {}).get('kind') not in ('tank', 'helicopter'):
                return result
            limit = rules.get('maxAiVehicles') or 0
            if type(limit) is not int or limit <= 0:
                return result
            if _count_ai_vehicles(active, bot.get('id')) < limit:
                return result
            # The cap is reached: reroll the same seeded choice with no vehicle
            # candidates, so the bot takes a human card instead of being stuck.
            fallback = dict(bot)
            fallback['vehicleLineup'] = []
            return original_next(ai_active, fallback)
        finally:
            _ai_target.value = previous

    infantry.__stock_next_sortie__ = original_next
    infantry.next_sortie = next_sortie
    infantry.__file_plugin_ai_patched__ = True


def _patch_selection(infantry):
    original = infantry.selection

    def selection(active, payload):
        unit = payload.get('unit')
        rules = (active or {}).get('modeRules') or {}
        entry = (rules.get('infantryUnits') or {}).get(unit)
        if not entry or not entry.get('anyPreset'):
            return original(active, payload)
        weapon = payload.get('weapon')
        if not isinstance(weapon, str) or not weapon:
            raise ValueError('缺少所选载具的武器预设。')
        # Vehicles take their shell/belt from the native slotbar; the local
        # validator only needs the request to be internally consistent.
        saved = entry.get('presets')
        entry['presets'] = [weapon]
        try:
            return original(active, payload)
        finally:
            entry['presets'] = saved

    infantry.selection = selection


def scenario_bot_count():
    """Return (bot_count, size_name) for the active infantry scenario.

    The stock service hard-codes 15 bots for all non-Great-War events.  The
    normal-startup service hook calls this after install(infantry) so the event
    branch can use the configured team size without touching the client.
    """
    try:
        config = scenario.load_config()
        if not config or not config.get('enabled'):
            return (15, 'small')
        team = config.get('teamSize', 8)
        if team not in scenario.TEAM_SIZES:
            raise ValueError(f'unsupported teamSize: {team!r}')
        return (team * 2 - 1, f'infantry-{team}v{team}')
    except Exception:
        _log('scenario bot count failed; falling back to 15 bots')
        traceback.print_exc()
        return (15, 'small')


def install(infantry):
    """Idempotently wrap the stock infantry functions."""
    infantry.scenario_bot_count = scenario_bot_count
    if _state['installed'] or getattr(infantry, '__file_plugin_patched__', False):
        return _state
    _patch_make_match(infantry)
    _patch_selection(infantry)
    _patch_infantry_ai(infantry)
    infantry.__file_plugin_patched__ = True
    _state['installed'] = True
    _write_status(enabled=False)
    _log('infantry-scenario plugin installed')
    return _state

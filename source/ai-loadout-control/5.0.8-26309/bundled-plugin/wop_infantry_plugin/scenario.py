"""Scenario data model for the infantry-scenario plugin.

Pure data + validation. This module never imports the game backend, so it can be
reused by the launcher's CLI without starting a server.
"""
import json
import re
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent          # ...\redekr's fix\infantry-plugin\wop_infantry_plugin
PLUGIN_ROOT = PLUGIN_DIR.parent                        # ...\redekr's fix\infantry-plugin


def game_root():
    """Locate the installation root from the plugin folder, independent of depth."""
    for candidate in (PLUGIN_ROOT, *PLUGIN_ROOT.parents):
        if (candidate / 'backend' / 'service.py').is_file():
            return candidate
    return PLUGIN_ROOT.parents[1]


PROJECT_ROOT = game_root()
CONFIG_PATH = PLUGIN_ROOT / 'scenario.json'
MISSIONS_DIR = PLUGIN_ROOT / 'missions'

# The three native infantry missions. ``native_era`` names the era whose export
# owns the map geometry (spawn groups, tank stands, helicopter bands).
MAPS = {
    'almassa': dict(
        label='阿尔马萨（现代城区）', mission='almassa_infdom', data_dir='data/infantry',
        mission_file='almassa_infdom.blk', level='levels/hvg_al_massa.bin', airfield_t1=(-12923.6, 960.03, 16041.9), airfield_t2=(10701.2, 182.55, -16594.1), helipad_t1=(1645.3, 101.5, 6667.4), helipad_t2=(10544.4, 81.9844, 5396.65),
        loc_name='missions/almassa_infdom', native_era='modern'),
    'kivu': dict(
        label='基伍（冷战非洲）', mission='kivu_infdom', data_dir='data/coldwar-infantry',
        mission_file='kivu_infdom.blk', level='levels/hvg_africa_large.bin', helipad_t1=(-6203.57, 217.555, -1471.94), helipad_t2=(-11143.6, 288.568, -1527.78),
        loc_name='missions/kivu_infdom', native_era='coldwar'),
    'granitograd': dict(
        label='格但斯克（二战欧洲）', mission='granitograd_infdom', data_dir='data/ww2-infantry',
        mission_file='granitograd_infdom.blk', level='levels/hvg_granitograd.bin', airfield_t1=(2892.0, 230.78, 17762.3), airfield_t2=(-1407.9, 185.0, -13017.0), helipad_t1=(839.44, 177.6, 6943.95), helipad_t2=(-4685.1, 95.6, 10610.3),
        loc_name='event/cbt_human_combined_ab/name', native_era='ww2'),
}

ERAS = ('modern', 'coldwar', 'ww2')

# Mirrors the client's own option lists (scripts/options/optionsext.nut).
TIMES = ('Dawn', 'Morning', 'Noon', 'Day', 'Evening', 'Dusk', 'Night',
         '7', '8', '9', '10', '11', '12', '13', '14', '15', '16', '17', '18')
WEATHERS = ('clear', 'good', 'hazy', 'mist', 'thin_clouds', 'cloudy_windy', 'cloudy',
            'overcast', 'poor', 'blind', 'rain', 'thunder')

VEHICLE_GROUPS = ('army', 'helicopters')
VEHICLE_CLASSES = {
    'army': ('exp_tank', 'exp_heavy_tank', 'exp_tank_destroyer', 'exp_SPAA'),
    'helicopters': ('exp_helicopter',),
}
MAX_VEHICLES = 24
MAX_USES = 99
MAX_AI_VEHICLES = 12
MAX_INFANTRY_USES_BONUS = 20
# Supported offline infantry team sizes (per side, including the human player).
# Keep this list in sync with the GUI and the assessment: 24/32 are not enabled
# yet because their spawn-point density and performance are unverified.
TEAM_SIZES = (8, 12, 16)
MAX_TEAM_ANTI_TANK_TARGET = TEAM_SIZES[-1]

DEFAULT_SCENARIO = {
    'enabled': False,
    'mapId': 'almassa',
    'era': 'modern',
    'environment': 'Day',
    'weather': 'clear',
    'driverVehicles': [],
    'playerInfantryUnits': None,
    'infantryPresets': {},
    'teamAntiTankTarget': None,
    'fixedWingUnits': None,
    'fixedWingUses': 1,
    'enemyVehicles': None,
    'aiQueues': {
        'ally': {'vehicles': None, 'infantry': None},
        'enemy': {'vehicles': None, 'infantry': None},
    },
    'vehicleUses': 3,
    'keepEraVehicles': False,
    'timeLimitMinutes': 25,
    'teamSize': 8,
    'playerOnlyVehicles': False,
    'maxAiVehicles': 0,
    'infantryUsesBonus': 0,
    'presets': {},
    'useSavedLoadouts': True,
}


class ScenarioError(ValueError):
    """Invalid user configuration; the message is shown to the player."""


def default_config():
    return json.loads(json.dumps(DEFAULT_SCENARIO))


def load_config(path=None):
    """Return the stored scenario, or None when the config file does not exist."""
    path = Path(CONFIG_PATH if path is None else path)
    if not path.is_file():
        return None
    try:
        # PowerShell 5.1 may write a UTF-8 BOM; accept both.
        stored = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ScenarioError('无法读取步兵场景配置 scenario.json。') from error
    if not isinstance(stored, dict):
        raise ScenarioError('步兵场景配置必须是 JSON 对象。')
    unknown = set(stored) - set(DEFAULT_SCENARIO)
    if unknown:
        raise ScenarioError(f'步兵场景配置包含未知字段：{", ".join(sorted(unknown))}')
    config = default_config()
    config.update(stored)
    return config


def save_config(config, path=None):
    path = Path(CONFIG_PATH if path is None else path)
    unknown = set(config) - set(DEFAULT_SCENARIO)
    if unknown:
        raise ScenarioError(f'步兵场景配置包含未知字段：{", ".join(sorted(unknown))}')
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic replace so a crash can never leave a half-written config behind.
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    tmp.replace(path)
    return path


def vehicle_kind(unit):
    group = unit.get('shopGroup')
    if group in VEHICLE_GROUPS and unit.get('class') in VEHICLE_CLASSES[group]:
        return 'helicopter' if group == 'helicopters' else 'tank'
    return None


def _check_vehicles(names, catalog, field):
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ScenarioError(f'{field} 必须是单位名列表。')
    if len(names) > MAX_VEHICLES:
        raise ScenarioError(f'{field} 最多 {MAX_VEHICLES} 项。')
    seen, kinds = [], {}
    for name in names:
        if name in seen:
            raise ScenarioError(f'{field} 不能重复：{name}')
        unit = catalog.get(name)
        if unit is None:
            raise ScenarioError(f'{field} 包含未知载具：{name}')
        if unit.get('masterUnit'):
            raise ScenarioError(f'{name} 是分体防空发射车，须由雷达车进入战斗。')
        kind = vehicle_kind(unit)
        if kind is None:
            raise ScenarioError(f'{name} 不是可出击的地面载具或直升机。')
        seen.append(name)
        kinds[name] = kind
    return kinds


def _check_ai_humans(names, catalog, field):
    """Validate an explicit AI infantry queue; it must never be empty."""
    if not isinstance(names, list) or not names:
        raise ScenarioError(f'{field} 必须是非空步兵单位名列表，或 null 表示沿用原编成。')
    seen = set()
    for name in names:
        if not isinstance(name, str) or not name:
            raise ScenarioError(f'{field} 包含无效单位名。')
        if name in seen:
            raise ScenarioError(f'{field} 不能重复：{name}')
        unit = catalog.get(name)
        if unit is None or unit.get('class') != 'exp_human':
            raise ScenarioError(f'{field} 包含非步兵单位：{name}')
        seen.add(name)
    return list(names)


def validate(config, catalog, map_bases=None):
    """Normalise and validate a launcher configuration.

    :param catalog: ``data/unit-catalog.json`` ``units`` mapping
    :param map_bases: optional ``deployment['bases']`` of the selected map; used to
        reject vehicles that have no matching spawn site on that map
    """
    if not isinstance(config, dict):
        raise ScenarioError('步兵场景配置必须是 JSON 对象。')
    result = default_config()
    result.update(config)

    if type(result['enabled']) is not bool:
        raise ScenarioError('enabled 必须是 true/false。')
    if result['mapId'] not in MAPS:
        raise ScenarioError(f'未知地图：{result["mapId"]}，可选 ' + ', '.join(MAPS))
    if result['era'] not in ERAS:
        raise ScenarioError(f'未知时代：{result["era"]}，可选 ' + ', '.join(ERAS))
    if result['environment'] not in TIMES:
        raise ScenarioError(f'未知时段：{result["environment"]}')
    if result['weather'] not in WEATHERS:
        raise ScenarioError(f'未知天气：{result["weather"]}')
    if type(result['keepEraVehicles']) is not bool:
        raise ScenarioError('keepEraVehicles 必须是 true/false。')
    if type(result['vehicleUses']) is not int or not 1 <= result['vehicleUses'] <= MAX_USES:
        raise ScenarioError(f'vehicleUses 必须是 1~{MAX_USES} 的整数。')
    if type(result['timeLimitMinutes']) is not int or not 5 <= result['timeLimitMinutes'] <= 90:
        raise ScenarioError('timeLimitMinutes 必须是 5~90 的整数。')
    if type(result['teamSize']) is not int or result['teamSize'] not in TEAM_SIZES:
        allowed = ' / '.join(str(value) for value in TEAM_SIZES)
        raise ScenarioError(f'teamSize 必须是 {allowed} 之一。')
    if type(result['playerOnlyVehicles']) is not bool:
        raise ScenarioError('playerOnlyVehicles 必须是 true/false。')
    if type(result['maxAiVehicles']) is not int or not 0 <= result['maxAiVehicles'] <= MAX_AI_VEHICLES:
        raise ScenarioError(f'maxAiVehicles 必须是 0~{MAX_AI_VEHICLES} 的整数。')
    if type(result['infantryUsesBonus']) is not int or not 0 <= result['infantryUsesBonus'] <= MAX_INFANTRY_USES_BONUS:
        raise ScenarioError(f'infantryUsesBonus 必须是 0~{MAX_INFANTRY_USES_BONUS} 的整数。')
    if type(result['useSavedLoadouts']) is not bool:
        raise ScenarioError('useSavedLoadouts 必须是 true/false。')
    target = result.get('teamAntiTankTarget')
    if target is not None and (type(target) is not int
                               or not 0 <= target <= MAX_TEAM_ANTI_TANK_TARGET):
        raise ScenarioError(
            f'teamAntiTankTarget 必须是 0~{MAX_TEAM_ANTI_TANK_TARGET} 的整数，'
            '或 null 表示沿用原生公式。')
    infantry_presets = result.get('infantryPresets')
    if not isinstance(infantry_presets, dict):
        raise ScenarioError('infantryPresets 必须是 {枪械单位: [预设名...]} 的对象。')
    cleaned_presets = {}
    for unit, names in infantry_presets.items():
        if not isinstance(unit, str) or not unit:
            raise ScenarioError('infantryPresets 包含无效单位名。')
        definition = catalog.get(unit)
        if definition is None or definition.get('class') != 'exp_human':
            raise ScenarioError(f'infantryPresets 包含非枪械单位：{unit}')
        if not isinstance(names, list) or not names:
            raise ScenarioError(f'infantryPresets[{unit}] 必须是非空的预设名列表。')
        if any(not isinstance(name, str) or not name for name in names):
            raise ScenarioError(f'infantryPresets[{unit}] 包含无效预设名。')
        if len(set(names)) != len(names):
            raise ScenarioError(f'infantryPresets[{unit}] 包含重复预设名。')
        cleaned_presets[unit] = list(names)
    result['infantryPresets'] = cleaned_presets
    result['teamAntiTankTarget'] = target
    if not isinstance(result['presets'], dict):
        raise ScenarioError('presets 必须是 {载具名: [预设名...]} 的对象。')
    for unit, names in result['presets'].items():
        if not isinstance(names, list) or not names or any(not isinstance(n, str) or not n for n in names):
            raise ScenarioError(f'presets[{unit}] 必须是非空的预设名列表。')

    player_infantry = result.get('playerInfantryUnits')
    if player_infantry is not None:
        if not isinstance(player_infantry, list):
            raise ScenarioError('playerInfantryUnits 必须是单位名列表，或 null 表示沿用当前时代编成。')
        seen_human = set()
        for name in player_infantry:
            if not isinstance(name, str) or not name:
                raise ScenarioError('playerInfantryUnits 包含无效单位名。')
            if name in seen_human:
                raise ScenarioError(f'playerInfantryUnits 不能重复：{name}')
            unit = catalog.get(name)
            if unit is None or unit.get('class') != 'exp_human':
                raise ScenarioError(f'playerInfantryUnits 包含非步兵单位：{name}')
            seen_human.add(name)
        result['playerInfantryUnits'] = list(player_infantry)

    fixed_wing = result.get('fixedWingUnits')
    if fixed_wing is not None:
        if not isinstance(fixed_wing, list):
            raise ScenarioError('fixedWingUnits 必须是单位名列表，或 null 表示不启用固定翼。')
        seen_air = set()
        for name in fixed_wing:
            if not isinstance(name, str) or not name:
                raise ScenarioError('fixedWingUnits 包含无效单位名。')
            if name in seen_air:
                raise ScenarioError(f'fixedWingUnits 不能重复：{name}')
            unit = catalog.get(name)
            if unit is None or unit.get('class') not in ('exp_fighter', 'exp_assault', 'exp_bomber'):
                raise ScenarioError(f'fixedWingUnits 包含非固定翼单位：{name}')
            seen_air.add(name)
        result['fixedWingUnits'] = list(fixed_wing)
    if type(result.get('fixedWingUses')) is not int or not 1 <= result['fixedWingUses'] <= MAX_USES:
        raise ScenarioError(f'fixedWingUses 必须是 1~{MAX_USES} 的整数。')

    raw_queues = result.get('aiQueues')
    if raw_queues is None:
        raw_queues = {}
    if not isinstance(raw_queues, dict):
        raise ScenarioError(
            'aiQueues 必须是 {ally/enemy: {vehicles: 列表或null, infantry: 列表或null}} 的对象。')
    unknown_sides = set(raw_queues) - {'ally', 'enemy'}
    if unknown_sides:
        raise ScenarioError(f'aiQueues 包含未知阵营：{", ".join(sorted(unknown_sides))}')
    normalized_queues = {}
    queued_vehicle_kinds = {}
    for side in ('ally', 'enemy'):
        raw_queue = raw_queues.get(side)
        if raw_queue is None:
            raw_queue = {}
        if not isinstance(raw_queue, dict):
            raise ScenarioError(f'aiQueues.{side} 必须是对象。')
        unknown_fields = set(raw_queue) - {'vehicles', 'infantry'}
        if unknown_fields:
            raise ScenarioError(
                f'aiQueues.{side} 包含未知字段：{", ".join(sorted(unknown_fields))}')
        vehicles = raw_queue.get('vehicles')
        if vehicles is None:
            queued_vehicle_kinds[side] = {}
        else:
            queued_vehicle_kinds[side] = _check_vehicles(
                vehicles, catalog, f'aiQueues.{side}.vehicles')
            vehicles = list(vehicles)
        infantry = raw_queue.get('infantry')
        if infantry is not None:
            infantry = _check_ai_humans(infantry, catalog, f'aiQueues.{side}.infantry')
        normalized_queues[side] = {'vehicles': vehicles, 'infantry': infantry}
    result['aiQueues'] = normalized_queues

    driver = _check_vehicles(result['driverVehicles'], catalog, 'driverVehicles')
    enemy = (None if result['enemyVehicles'] is None
             else _check_vehicles(result['enemyVehicles'], catalog, 'enemyVehicles'))

    if map_bases is not None:
        kinds = {army: {base['kind'] for base in bases.values()} for army, bases in map_bases.items()}
        for army in kinds:
            picks = driver if army == '1' else (enemy or {})
            for name, kind in picks.items():
                if kind not in kinds[army]:
                    label = MAPS[result['mapId']]['label']
                    site = '直升机坪' if kind == 'helicopter' else '坦克机位'
                    raise ScenarioError(f'{label} 没有{site}，无法出击 {name}。')
        for side, army in (('ally', '1'), ('enemy', '2')):
            for name, kind in queued_vehicle_kinds[side].items():
                if kind not in kinds[army]:
                    label = MAPS[result['mapId']]['label']
                    site = '直升机坪' if kind == 'helicopter' else '坦克机位'
                    raise ScenarioError(
                        f'{label} 没有{site}，无法给 AI 队列配置 {name}。')

    result['driverVehicles'] = list(result['driverVehicles'])
    result['enemyVehicles'] = None if result['enemyVehicles'] is None else list(result['enemyVehicles'])
    return result


def mission_variant_text(source_text, environment, weather):
    """Return the mission BLK with only its top-level time and weather replaced."""
    text = source_text
    for key, value in (('environment', environment), ('weather', weather)):
        pattern = re.compile(rf'^(\s*){key}:t="[^"]*"', re.M)
        text, count = pattern.subn(rf'\g<1>{key}:t="{value}"', text, count=1)
        if not count:
            raise ScenarioError(f'步兵任务缺少 {key} 字段，无法应用场景设置。')
    return text


_SAVED_CACHE = {}


def saved_loadout_presets():
    """Vehicle -> saved custom preset names (``custom0``...) across local profiles.

    Read-only scan of ``Save/*/custom-loadouts/*.blk``; only top-level block names
    are read. Cached for the process lifetime.
    """
    # Re-scanned on every battle start: presets saved in the hangar between two
    # sorties must be visible without restarting the service.
    import re
    block = re.compile(r'(?m)^(custom[A-Za-z0-9_]*)\s*\{')
    table = {}
    for profile in sorted((PROJECT_ROOT / 'Save').glob('*')):
        folder = profile / 'custom-loadouts'
        if not folder.is_dir():
            continue
        for path in folder.glob('*.blk'):
            try:
                text = path.read_text(encoding='utf-8-sig', errors='replace')
            except OSError:
                continue
            names = block.findall(text)
            if names:
                table.setdefault(path.stem, [])
                table[path.stem].extend(n for n in names if n not in table[path.stem])
    return table


def describe(config):
    row = MAPS[config['mapId']]
    team = config.get('teamSize', 8)
    extras = []
    if config.get('playerOnlyVehicles'):
        extras.append('载具仅玩家')
    if config.get('maxAiVehicles'):
        extras.append(f'AI载具≤{config["maxAiVehicles"]}')
    if config.get('infantryUsesBonus'):
        extras.append(f'步兵+{config["infantryUsesBonus"]}次')
    if config.get('infantryPresets'):
        extras.append(f'AI枪械预设限制 {len(config["infantryPresets"])} 单位')
    if config.get('teamAntiTankTarget') is not None:
        extras.append(f'每队反坦克目标 {config.get("teamAntiTankTarget")}')
    player_inf = config.get('playerInfantryUnits')
    if player_inf is not None:
        extras.append(f'玩家枪械 {len(player_inf)} 种')
    fixed = config.get('fixedWingUnits')
    if fixed:
        extras.append(f'固定翼实验 {len(fixed)} 架')
    ai_queues = config.get('aiQueues') or {}
    queue_parts = []
    for side, label in (('ally', '友AI'), ('enemy', '敌AI')):
        queue = ai_queues.get(side) or {}
        if queue.get('vehicles') is None and queue.get('infantry') is None:
            continue
        vehicles = queue.get('vehicles')
        infantry = queue.get('infantry')
        queue_parts.append(
            f'{label} {len(vehicles) if vehicles is not None else "默认"}载/'
            f'{len(infantry) if infantry is not None else "默认"}步')
    if queue_parts:
        extras.append('AI队列 ' + '，'.join(queue_parts))
    suffix = (' · ' + ' · '.join(extras)) if extras else ''
    return (f'{row["label"]} · {config["era"]} · {config["environment"]} / {config["weather"]}'
            f' · {team}v{team} · 载具 {len(config["driverVehicles"])} 台'
            f' · 每台 {config["vehicleUses"]} 次{suffix}')

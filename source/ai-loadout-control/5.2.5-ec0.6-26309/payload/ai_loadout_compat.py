"""Controller hooks for the 2.63 offline battle backend.

The file is installed into the game's ``backend`` directory by 离线战局控制台
5.0.0-26309 and imported from the end of the package's ``bots.py`` /
``spawn_points.py``.  It only wraps existing functions:

* ``bots.plan`` post-processes the finished AI roster so the external GUI's
  explicit vehicle lists are honoured while every mod-specific field
  (air roles/loadouts, ground task roster, spawn areas, ...) is preserved.
* ``spawn_points.initialize`` / ``spawn_points.quote`` apply the external
  GUI's respawn-point economy on top of the package's own custom-loadout fix.

Removing this module and the two hook blocks restores the package byte for
byte.  All failures are logged and the untouched mod result is used.
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
from datetime import datetime
from pathlib import Path

HOOK_MARKER = "# AI-LOADOUT-COMPAT-HOOK:"
_HOOK_FLAG = "_ai_loadout_compat_installed"
_SPAWN_FLAG = "_ai_loadout_compat_spawn_installed"
_LOG = logging.getLogger("ai_loadout_compat")


def _find_root() -> Path:
    override = os.environ.get("AI_LOADOUT_COMPAT_ROOT")
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "data" / "unit-catalog.json").is_file():
            return parent
        if (parent / "data" / "client-build.json").is_file():
            return parent
    return here.parents[1]


ROOT = _find_root()
WEIGHTS_PATH = ROOT / "data" / "ai-loadout-weights.json"
CRUISE_PATH = ROOT / "data" / "ai-cruise-altitudes.json"
CRUISE_CLASSES = {"exp_fighter": "fighter", "exp_assault": "assault", "exp_bomber": "bomber"}
RESPAWN_PATH = ROOT / "data" / "ai-loadout-respawn.json"
ENTITLEMENTS_PATH = ROOT / "data" / "weapon-entitlements.json"

_weights_cache = [None, None]
_respawn_cache = [None, None]
_planner_cache = [None]
_kinds_cache = [None, None]
_entitled_custom_cache = [None, None]

GROUND_KINDS = ("medium", "heavy", "light", "td", "spaa")
AIR_KINDS = ("fighter", "assault", "bomber", "helicopter")
FLEET_KINDS = ('destroyer', 'cruiser', 'torpedo_boat', 'gun_boat', 'submarine_chaser',
               'torpedo_gun_boat', 'naval_ferry_barge', 'frigate', 'submarine')
_AIR_CLASS_KIND = {
    "exp_fighter": "fighter",
    "exp_assault": "assault",
    "exp_bomber": "bomber",
    "exp_helicopter": "helicopter",
}
_GROUND_CLASS_KIND = {
    "exp_light_tank": "light",
    "exp_medium_tank": "medium",
    "exp_tank": "medium",
    "exp_heavy_tank": "heavy",
    "exp_tank_destroyer": "td",
    "exp_SPAA": "spaa",
}


def _read_json(path, cache):
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return {}
    cached_stamp, cached = cache
    if cached_stamp == stamp and cached is not None:
        return cached
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    cache[0], cache[1] = stamp, raw
    return raw


def _diag(message):
    """Append a compact diagnostic line for the controller's log viewer."""
    try:
        path = ROOT / "data" / "custom-battle-debug.log"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} AI {message}\n")
    except OSError:
        pass


def weights_document() -> dict:
    return _read_json(WEIGHTS_PATH, _weights_cache)


def respawn_document() -> dict:
    return _read_json(RESPAWN_PATH, _respawn_cache)


def _mode(match) -> str:
    # Custom battle rooms carry customSettings; they must not silently reuse
    # the normal arcade/realistic AI lists.
    if isinstance((match or {}).get("customSettings"), dict):
        return "custom"
    return "arcade" if (match or {}).get("difficulty") == "arcade" else "realistic"


def _group(match) -> str:
    return (match or {}).get("group") or "army"


def _picks(match, group, army) -> dict | None:
    if not isinstance(match, dict) or not army:
        return None
    mode = _mode(match)
    section = weights_document().get(mode, {})
    if not isinstance(section, dict):
        return None
    section = section.get(group)
    if not isinstance(section, dict):
        return None
    table = section.get("vehiclePicks")
    if not isinstance(table, dict):
        return None
    key = {1: "ally", 2: "enemy"}.get(army)
    entry = table.get(key) if key else None
    if not (isinstance(entry, dict) and entry.get("enabled")):
        return None
    units = entry.get("units")
    if not isinstance(units, dict):
        return None
    result = {}
    for name, weight in units.items():
        try:
            value = float(weight)
        except (TypeError, ValueError):
            continue
        if value > 0:
            result[name] = value
    return result or None


def _ignore_room_countries(match, group, army) -> bool:
    if not _custom_room(match):
        return False
    key = {1: "ally", 2: "enemy"}.get(army)
    if not key:
        return False
    section = weights_document().get("custom", {}).get(group, {})
    picks = (section.get("vehiclePicks") or {}).get(key) or {}
    return bool(picks.get("ignoreRoomCountries"))


def _unit_kinds() -> dict:
    path = ROOT / "data" / "unit-kinds.json"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return {}
    cached_stamp, cached = _kinds_cache
    if cached_stamp == stamp and cached is not None:
        return cached
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    _kinds_cache[0], _kinds_cache[1] = stamp, raw
    return raw


def _ground_kind(name, unit) -> str | None:
    kind = _unit_kinds().get(name)
    if kind in GROUND_KINDS:
        return kind
    return _GROUND_CLASS_KIND.get((unit or {}).get("class"))


def _air_kind(unit) -> str | None:
    return _AIR_CLASS_KIND.get((unit or {}).get("class"))


def _fleet_kind(name, unit):
    if unit.get('shopGroup') not in ('ships', 'boats'):
        return None
    if '_sub_' in name.lower():
        return 'submarine'
    if '_frigate_' in name.lower():
        return 'frigate'
    kind = (unit.get('class') or '').removeprefix('exp_')
    if kind in ('battleship', 'battlecruiser', 'heavy_cruiser', 'light_cruiser'):
        return 'cruiser'
    return kind if kind in FLEET_KINDS else None


def _priority_vehicle_ratio() -> bool:
    priority = weights_document().get("compatPriority")
    return bool(isinstance(priority, dict) and priority.get("vehicleRatio"))


def _weights(match, group, army) -> dict | None:
    if not isinstance(match, dict) or not army:
        return None
    mode = _mode(match)
    section = weights_document().get(mode, {})
    section = section.get(group) if isinstance(section, dict) else None
    key = {1: "ally", 2: "enemy"}.get(army)
    source = section.get(key) if isinstance(section, dict) and key else None
    if not isinstance(source, dict):
        return None
    keys = GROUND_KINDS if group == "army" else FLEET_KINDS if group == 'fleet' else AIR_KINDS
    result = {}
    for key_name in keys:
        try:
            value = float(source.get(key_name, 0))
        except (TypeError, ValueError):
            continue
        if value > 0:
            result[key_name] = value
    return result or None


def _rating(unit, difficulty, group) -> float:
    specific = (unit or {}).get("battleRatingsByMode", {}).get(group, {})
    if difficulty in specific:
        try:
            return float(specific[difficulty])
        except (TypeError, ValueError):
            pass
    ratings = (unit or {}).get("battleRatings", {})
    try:
        return float(ratings.get(difficulty, (unit or {}).get("battleRating", 1)))
    except (TypeError, ValueError):
        return 1.0


def _br_range(match, group, army) -> tuple[float, float]:
    low = float((match or {}).get("minBattleRating", 1.0) or 1.0)
    high = float((match or {}).get("maxBattleRating", low) or low)
    mode = _mode(match)
    section = weights_document().get(mode, {}).get(group, {})
    table = section.get("brRange") if isinstance(section, dict) else None
    key = {1: "ally", 2: "enemy"}.get(army)
    limits = table.get(key) if isinstance(table, dict) and key else None
    if isinstance(limits, dict):
        for name, value in (("min", low), ("max", high)):
            try:
                number = float(limits.get(name))
            except (TypeError, ValueError):
                continue
            if number >= 1.0:
                if name == "min":
                    low = number
                else:
                    high = number
    if low > high:
        low, high = high, low
    return low, high


def _candidate_pools(catalog, match, group, army, low, high, country=None) -> dict:
    allowed = _allowed_countries(match, army)
    difficulty = _mode(match)
    pools = {}
    for name, unit in (catalog or {}).items():
        if not _valid_unit(name, unit, allowed, {group}):
            continue
        if country and unit.get("country") != country:
            continue
        kind = _ground_kind(name, unit) if group == "army" else _air_kind(unit)
        if kind is None:
            continue
        value = _rating(unit, difficulty, group)
        if low - .01 <= value <= high + .01:
            pools.setdefault(kind, []).append(name)
    return pools


def _choose_units(weights, pools, count, rng) -> list:
    """Weighted class sample without replacement; fall back across classes."""
    available = {kind: list(pools.get(kind) or ()) for kind in weights if pools.get(kind)}
    picked = []
    used = set()
    for _ in range(max(0, count)):
        live = {kind: [n for n in names if n not in used]
                for kind, names in available.items()}
        live = {kind: names for kind, names in live.items() if names and weights.get(kind, 0) > 0}
        if not live:
            break
        total = sum(weights[kind] for kind in live)
        draw = rng.random() * total
        chosen_kind = next(iter(live))
        for kind in live:
            draw -= weights[kind]
            if draw < 0:
                chosen_kind = kind
                break
        unit = rng.choice(live[chosen_kind])
        picked.append(unit)
        used.add(unit)
    return picked


def _allowed_countries(match, army) -> set:
    try:
        return set((match.get("countries") or {}).get(str(army)) or ())
    except AttributeError:
        return set()


def _custom_room(match) -> bool:
    return isinstance((match or {}).get("customSettings"), dict)


def _valid_unit(name, unit, allowed, groups) -> bool:
    if not isinstance(unit, dict) or not isinstance(name, str):
        return False
    if not unit.get("inShop") or unit.get("masterUnit") or unit.get("slaveUnits"):
        return False
    if unit.get("modId"):
        return False
    if unit.get("shopGroup") not in groups:
        return False
    if allowed and unit.get("country") not in allowed:
        return False
    if name.startswith(("nt_", "uav_", "ucav_")):
        return False
    return True


def _weighted_sample(pool: dict, count: int, rng: random.Random) -> list:
    """Weighted sample without replacement, capped at the available pool."""
    remaining = dict(pool)
    picked = []
    for _ in range(min(max(0, count), len(remaining))):
        names = list(remaining)
        total = sum(remaining.values())
        if total <= 0:
            break
        draw = rng.random() * total
        chosen = names[-1]
        for name in names:
            draw -= remaining[name]
            if draw < 0:
                chosen = name
                break
        picked.append(chosen)
        remaining.pop(chosen, None)
    return picked


def _weighted_slots(pool, count, rng):
    """Fill every slot; repeat a weighted draw only after exhausting the pool."""
    slots = []
    while pool and len(slots) < count:
        batch = _weighted_sample(pool, count - len(slots), rng)
        if not batch:
            break
        slots.extend(batch)
    return slots


def _ground_planner(catalog):
    import ground_player_ai  # type: ignore

    cached = _planner_cache[0]
    if cached is None or cached.catalog is not catalog:
        cached = _planner_cache[0] = ground_player_ai.Planner(catalog=catalog)
    return cached


def _ground_role(name, catalog):
    try:
        return _ground_planner(catalog).role(name)
    except Exception:
        return "main"


def _apply_ground(bot, match, catalog, army):
    picks = _picks(match, "army", army)
    if not picks:
        return
    catalog = catalog or {}
    # Explicit lists are normally authoritative, but a custom room's
    # country/BR rules are a hard constraint: use the intersection.
    allowed = _allowed_countries(match, army) if (_custom_room(match) and not _ignore_room_countries(match, "army", army)) else set()
    ordinary_rb = (not _custom_room(match) and match.get("id") == "offline_army_realistic"
                   and not match.get("eventId") and not match.get("cooperative"))
    pick_groups = ({"army", "aviation", "helicopters"} if _custom_room(match)
                   else {"army", "aviation"} if ordinary_rb else {"army"})
    valid = {name: weight for name, weight in picks.items()
             if _valid_unit(name, catalog.get(name), allowed, pick_groups)}
    if not valid:
        return
    air_groups = {"aviation", "helicopters"}
    ground_valid = {name: weight for name, weight in valid.items()
                    if catalog[name].get("shopGroup") == "army"}
    air_valid = {name: weight for name, weight in valid.items()
                 if catalog[name].get("shopGroup") in air_groups}
    if not ground_valid and not (ordinary_rb and air_valid):
        return
    # Explicit custom vehicle lists are authoritative.  Do not apply the
    # room BR window here: it silently reduced a multi-unit list to the one
    # high-BR unit, so every AI ended up with the same vehicle.  Country
    # filtering above remains the only room constraint for explicit lists.
    lineup = bot.get("lineup")
    if not isinstance(lineup, list) or not lineup:
        return
    ground = [n for n in lineup if catalog.get(n, {}).get("shopGroup") == "army"]
    if not ground:
        return
    country = bot.get("country")
    local = {n: w for n, w in ground_valid.items() if catalog[n].get("country") == country}
    pool = local or ground_valid
    if pool and not local:
        country = catalog[next(iter(pool))].get("country") or country
    rng = random.Random(f"ai-loadout:{match.get('id')}:{bot.get('id')}:{bot.get('army')}")
    chosen = (_weighted_slots if ordinary_rb else _weighted_sample)(pool, len(ground), rng)
    iterator = iter(chosen)
    new_lineup = []
    for name in lineup:
        if chosen and catalog.get(name, {}).get("shopGroup") == "army":
            try:
                new_lineup.append(next(iterator))
            except StopIteration:
                # An explicit list is authoritative: do not keep mod-picked
                # ground vehicles outside the list. Air members are preserved.
                continue
        else:
            new_lineup.append(name)
    # Replace the preserved air slots from the same army list.  If the list
    # has no aircraft, the original air members stay untouched.
    air_names = [name for name in new_lineup
                 if catalog.get(name, {}).get("shopGroup") in air_groups]
    roster = bot.get("taskRoster")
    air_categories = {}
    if ordinary_rb and air_names and air_valid and isinstance(roster, dict):
        planner = _ground_planner(catalog)
        weights = planner.config["airCategoryWeights"].get(bot.get("era"), {})
        air_categories = {name: planner.air_kind(name) or {
            "exp_fighter": "fighter", "exp_assault": "attack", "exp_bomber": "bomber",
        }.get(catalog[name].get("class")) for name in air_valid}
        air_valid = {name: weight for name, weight in air_valid.items()
                     if weights.get(air_categories[name], 0) > 0}
    air_chosen = []
    if air_names and air_valid:
        if not ordinary_rb:
            _diag(f"ground air slots match={match.get('id')} army={army} "
                  f"slots={len(air_names)} picks={len(air_valid)}")
        air_local = {n: w for n, w in air_valid.items() if catalog[n].get("country") == country}
        air_pool = air_local or air_valid
        air_rng = random.Random(f"ai-loadout-air:{match.get('id')}:{bot.get('id')}:{bot.get('army')}")
        air_chosen = _weighted_sample(air_pool, len(air_names), air_rng)
        air_iterator = iter(air_chosen)
        new_lineup = [next(air_iterator, name)
                      if catalog.get(name, {}).get("shopGroup") in air_groups else name
                      for name in new_lineup]
    if ordinary_rb and not (chosen or air_chosen):
        return
    first = next((n for n in new_lineup if catalog.get(n, {}).get("shopGroup") == "army"), None)
    if first is None:
        return
    # The mission actor requires a ground vehicle first; preserve the air members.
    if new_lineup[0] != first:
        new_lineup.remove(first)
        new_lineup.insert(0, first)
    bot["unit"] = first
    bot["country"] = catalog[first].get("country") or country
    bot["lineup"] = new_lineup
    bot["usedUnits"] = [first]
    bot["antiAir"] = catalog[first].get("class") == "exp_SPAA"
    if ordinary_rb and (chosen or air_chosen):
        # Authorize only explicit overrides to bypass the bot's country filter.
        bot["explicitGroundRbPicks"] = list(dict.fromkeys(chosen + air_chosen))
    if isinstance(roster, dict):
        roster["lineup"] = list(new_lineup)
        roster["firstUnit"] = first
        roster["country"] = bot["country"]
        roles = roster.get("roles")
        if isinstance(roles, dict):
            for name in new_lineup:
                if name not in roles:
                    roles[name] = "air" if catalog[name].get("shopGroup") in air_groups else _ground_role(name, catalog)
            if ordinary_rb:
                roster["roles"] = {name: roles[name] for name in new_lineup}
                roster["roleCounts"] = {role: sum(roles[name] == role for name in new_lineup)
                                        for role in ("light", "main", "destroyer", "antiair", "air")}
        if ordinary_rb:
            categories = roster.get("aviationCategories") or {}
            roster["aviationCategories"] = {
                name: air_categories.get(name, categories.get(name))
                for name in new_lineup if catalog[name].get("shopGroup") in air_groups
            }


def _apply_ground_weights(bot, match, catalog, army):
    """Apply our class weights/BR range to a mod-built ground lineup."""
    if not _priority_vehicle_ratio() or _picks(match, "army", army):
        return
    catalog = catalog or {}
    lineup = bot.get("lineup")
    if not isinstance(lineup, list) or not lineup:
        return
    ground = [n for n in lineup if catalog.get(n, {}).get("shopGroup") == "army"]
    if not ground:
        return
    weights = _weights(match, "army", army)
    if not weights:
        return
    low, high = _br_range(match, "army", army)
    country = bot.get("country")
    pools = _candidate_pools(catalog, match, "army", army, low, high, country=country)
    if not pools or sum(len(names) for names in pools.values()) < len(ground):
        pools = _candidate_pools(catalog, match, "army", army, low, high)
    # The configured fallback decides what happens when a class has no
    # candidate inside the room BR. Never widen BR: top tier must not receive
    # a WWII light/heavy tank. "auto" renormalizes over the classes that do
    # exist; a specific class substitutes that class's in-BR pool; "none"
    # removes the empty class from the draw.
    mode = _mode(match)
    side = {1: "ally", 2: "enemy"}.get(army)
    section = weights_document().get(mode, {}).get("army", {})
    fallback = (section.get("fallback") or {}).get(side, "auto") if isinstance(section, dict) else "auto"
    missing = [kind for kind in weights if not pools.get(kind)]
    effective = dict(weights)
    if missing:
        for kind in missing:
            if fallback in GROUND_KINDS and fallback != kind and pools.get(fallback):
                pools[kind] = list(pools[fallback])
            else:
                effective.pop(kind, None)
        _diag(f"ground weights fallback match={match.get('id')} army={army} fallback={fallback} missing={missing} filled={[k for k in missing if pools.get(k)]}")
    weights = effective
    if not any(pools.get(kind) for kind in weights):
        return
    rng = random.Random(f"ai-loadout-priority:{match.get('id')}:{bot.get('id')}:{bot.get('army')}")
    chosen = _choose_units(weights, pools, len(ground), rng)
    if not chosen:
        return
    iterator = iter(chosen)
    new_lineup = []
    for name in lineup:
        if catalog.get(name, {}).get("shopGroup") == "army":
            try:
                new_lineup.append(next(iterator))
            except StopIteration:
                continue
        else:
            new_lineup.append(name)
    first = next((n for n in new_lineup if catalog.get(n, {}).get("shopGroup") == "army"), None)
    if first is None:
        return
    if new_lineup[0] != first:
        new_lineup.remove(first)
        new_lineup.insert(0, first)
    bot["unit"] = first
    bot["country"] = catalog[first].get("country") or bot.get("country")
    bot["lineup"] = new_lineup
    bot["usedUnits"] = [first]
    bot["antiAir"] = catalog[first].get("class") == "exp_SPAA"
    roster = bot.get("taskRoster")
    if isinstance(roster, dict):
        roster["lineup"] = list(new_lineup)
        roster["firstUnit"] = first
        roster["country"] = bot["country"]
        roles = roster.get("roles")
        if isinstance(roles, dict):
            for name in new_lineup:
                if name not in roles:
                    roles[name] = _ground_role(name, catalog)


def _sortie_role(name, unit, config):
    """Pick a role that ``air_bots.apply_sortie`` actually supports.

    ``air_bots.aircraft_role`` returns the generic ``fighter`` role for
    fighters, but modern-era ``HEIGHTS`` only knows bvr/multipath/zone/ground.
    Passing the generic role made ``apply_sortie`` raise ``KeyError:
    'fighter'`` for every modern fighter, so the old rollback silently kept
    the mod's default aircraft instead of the controller list.
    """
    import air_bots  # type: ignore

    era = (config or {}).get("era", "modern")
    if era != "modern":
        return air_bots.aircraft_role(name, unit, era)
    for role in ("bvr", "multipath", "zone", "ground"):
        try:
            if air_bots.supports_role(name, unit, config, role):
                return role
        except Exception:
            continue
    return "multipath"


def _respawn_lineup(match, chosen):
    """Repeat the picked aircraft so native AI keeps the custom list on respawn.

    A custom room with ``maxRespawns = -2`` allows unlimited lives.  The
    native LAN actor respawn walks the plan's ``lineup``; a one-entry realistic
    aviation lineup therefore ran out after the first death.  Repeating the
    controller picks gives the native respawner enough custom entries without
    ever falling back to the mod's default aircraft.
    """
    chosen = list(chosen)
    custom = (match or {}).get("customSettings")
    if not chosen or not isinstance(custom, dict):
        return chosen
    try:
        respawns = int(custom.get("maxRespawns", -1))
    except (TypeError, ValueError):
        return chosen
    if respawns == -2:
        lives = 24
    elif respawns in (1, 2, 3):
        lives = respawns + 1
    else:
        return chosen
    return [chosen[index % len(chosen)] for index in range(max(lives, len(chosen)))]


def _cruise_settings():
    try:
        raw = json.loads(CRUISE_PATH.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {key: bounds for key, bounds in raw.items()
            if key in CRUISE_CLASSES.values() and isinstance(bounds, list)
            and len(bounds) == 2 and all(type(value) is int for value in bounds)
            and 500 <= bounds[0] <= bounds[1] <= 10000}


def apply_cruise_altitude(bot, match, catalog):
    """Apply settings frozen at battle start; not used in Ground RB sorties."""
    if match.get("group") != "aviation" or match.get("eventId") or match.get("nuclearEscalation"):
        return
    rule = bot.get("airAi")
    if not isinstance(rule, dict):
        return
    name = bot.get("unit")
    kind = CRUISE_CLASSES.get(catalog.get(name, {}).get("class"))
    bounds = (match.get("aiCruiseAltitudeByClass") or {}).get(kind)
    heavy = name == "b_52h" and custom_air_respawn_allowed(bot, match, name)
    if bounds is None and heavy:
        bounds = (3000, 5000)
    if bounds is not None:
        low, high = bounds
        if heavy:
            rule["clearance"] = min(low, max(rule["clearance"], 1000))
        low = max(low, rule["clearance"])
        rule.update(patrolMin=low, patrolMax=max(low, high))


def custom_air_respawn_allowed(bot, match, name):
    # The permanent conventional B-52H may be selected explicitly in custom
    # rooms, but its event tag still excludes it from default matchmaking.
    return (name == "b_52h" and match.get("group") == "aviation" and _custom_room(match)
            and name in bot.get("explicitCustomAirPicks", ()))


def _apply_air(bot, match, catalog, army, profile):
    picks = _picks(match, "aviation", army)
    if not picks:
        return
    catalog = catalog or {}
    # Explicit aviation lists are normally authoritative for country; a
    # custom room's allowed countries are still a hard constraint.
    allowed = _allowed_countries(match, army) if (_custom_room(match) and not _ignore_room_countries(match, "aviation", army)) else set()
    valid = {name: weight for name, weight in picks.items()
             if _valid_unit(name, catalog.get(name), allowed, {"aviation"})}
    if not valid:
        _diag(f"air picks rejected match={match.get('id')} army={army} "
              f"custom={_custom_room(match)} allowed={sorted(allowed)}")
        return
    # Explicit custom vehicle lists are authoritative.  Do not apply the
    # room BR window here: it silently reduced a multi-unit list to the one
    # high-BR unit, so every AI ended up with the same vehicle.  Country
    # filtering above remains the only room constraint for explicit lists.
    lineup = bot.get("lineup") if isinstance(bot.get("lineup"), list) else []
    slots = max(1, len(lineup))
    rng = random.Random(f"ai-loadout-air:{match.get('id')}:{bot.get('id')}:{bot.get('army')}")
    chosen = _weighted_sample(valid, slots, rng)
    if not chosen:
        return
    _diag(f"air apply match={match.get('id')} army={army} slots={slots} "
          f"chosen={chosen[:6]}")
    primary = chosen[0]
    # Commit the controller's pick before touching the sortie planner.  A
    # planner exception must not roll the AI back to the mod's default pool.
    bot["unit"] = primary
    bot["country"] = catalog[primary].get("country") or bot.get("country")
    bot["lineup"] = _respawn_lineup(match, chosen)
    bot["usedUnits"] = [primary]
    if _custom_room(match):
        bot["explicitCustomAirPicks"] = chosen
    try:
        import air_bots  # type: ignore

        config = match.get("airAi")
        if not isinstance(config, dict):
            config = air_bots.settings(match, (profile or {}).get("options", {}))
            match["airAi"] = config
        role = _sortie_role(primary, catalog[primary], config)
        air_bots.apply_sortie(bot, catalog, config, role)
    except Exception as exc:
        _diag(f"air sortie failed match={match.get('id')} army={army} "
              f"unit={primary} error={type(exc).__name__}: {exc}")
        _LOG.exception("air-loadout compatibility: sortie setup failed, unit kept")


def _apply_air_weights(bot, match, catalog, army, profile):
    """Apply our fighter/assault/bomber weights to a mod-built air lineup."""
    if not _priority_vehicle_ratio() or _picks(match, "aviation", army):
        return
    catalog = catalog or {}
    weights = _weights(match, "aviation", army)
    if not weights:
        return
    lineup = bot.get("lineup") if isinstance(bot.get("lineup"), list) else []
    slots = max(1, len(lineup))
    low, high = _br_range(match, "aviation", army)
    country = bot.get("country")
    pools = _candidate_pools(catalog, match, "aviation", army, low, high, country=country)
    if not pools or sum(len(names) for names in pools.values()) < slots:
        pools = _candidate_pools(catalog, match, "aviation", army, low, high)
    if not pools:
        return
    try:
        import air_bots  # type: ignore

        config = match.get("airAi")
        if not isinstance(config, dict):
            config = air_bots.settings(match, (profile or {}).get("options", {}))
            match["airAi"] = config
        eligible = {}
        for kind, names in pools.items():
            valid = []
            for name in names:
                try:
                    if air_bots.eligible(name, catalog[name], config):
                        valid.append(name)
                except Exception:
                    valid.append(name)
            if valid:
                eligible[kind] = valid
        pools = eligible
        if not pools:
            return
        rng = random.Random(f"ai-loadout-priority-air:{match.get('id')}:{bot.get('id')}:{bot.get('army')}")
        chosen = _choose_units(weights, pools, slots, rng)
        if not chosen:
            return
        primary = chosen[0]
        role = _sortie_role(primary, catalog[primary], config)
        bot["unit"] = primary
        bot["country"] = catalog[primary].get("country") or bot.get("country")
        bot["lineup"] = _respawn_lineup(match, chosen)
        bot["usedUnits"] = [primary]
        air_bots.apply_sortie(bot, catalog, config, role)
    except Exception:
        _LOG.exception("vehicle-ratio compatibility: air weights failed, keeping mod result")


def fleet_surface_policy(match, catalog, army):
    """Build side-specific primary/low-BR pools once, before choosing berths."""
    from modes import vehicle_rating
    side = 'ally' if army == 1 else 'enemy'
    section = weights_document().get(_mode(match), {}).get('fleet') or {}
    picks = (section.get('vehiclePicks') or {}).get(side) or {}
    explicit = bool(picks.get('enabled') and picks.get('units'))
    limits = (section.get('brRange') or {}).get(side) or {}
    custom = _custom_room(match)
    manual = any(limits.get(k) is not None for k in ('min','max'))
    kind_weights = section.get(side) or {}
    if not (explicit or manual or kind_weights):
        return None
    raw = picks['units'] if explicit else kind_weights or dict.fromkeys(FLEET_KINDS, 1)
    weights = {}
    for key, value in raw.items():
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if (explicit or key in FLEET_KINDS) and math.isfinite(value) and value > 0:
            weights[key] = value
    fallback = (section.get('fallback') or {}).get(side, 'auto')
    low, high = match['minBattleRating'], match['maxBattleRating']
    hard = (match.get('navalRoomBR') or {'min':low, 'max':high}) if custom else {'min':1., 'max':100.}
    floor = max(float(limits.get('min') or 1), hard['min'])
    low = floor if limits.get('min') is not None else max(low, floor)
    high = min(float(limits.get('max') or high), hard['max'])
    countries = _allowed_countries(match, army)
    ignore = custom and explicit and picks.get('ignoreRoomCountries') is True
    groups = {'ships', 'boats'}.intersection(match.get('customAllowedGroups', ('ships','boats')))
    main, reserve, substitute, ratings = {}, {}, [], {}
    for name, unit in catalog.items():
        if unit.get('shopGroup') not in groups or (not ignore and unit.get('country') not in countries):
            continue
        kind = _fleet_kind(name, unit)
        key = name if explicit else kind
        if not kind or (key not in weights and kind != fallback):
            continue
        if not _valid_unit(name, unit, set(), groups):
            continue
        br = vehicle_rating(name, unit, match['difficulty'], 'fleet')
        if not floor-.01 <= br <= high+.01:
            continue
        ratings[name] = br
        if br >= low-.01:
            if key in weights:
                main.setdefault(key, []).append(name)
            if kind == fallback:
                substitute.append(name)
        elif key in weights and fallback == 'auto':
            reserve.setdefault(key, []).append(name)
    return dict(weights=weights, main=main, reserve=reserve, substitute=substitute, ratings=ratings,
                fallback=fallback, capTop=not (manual or custom or explicit), low=low, high=high,
                side='我方' if army==1 else '敌方')


def fleet_surface_pools(policy, catalog, groups, allow_top=True):
    """Resolve missing classes only after berth, BR and country filtering."""
    def legal(names):
        return [n for n in names if catalog[n]['shopGroup'] in groups and
                (allow_top or not policy['capTop'] or policy['ratings'][n] < policy['high']-.01)]
    result = {}
    for key, weight in policy['weights'].items():
        units = legal(policy['main'].get(key, ()))
        if not units:
            units = legal(policy['reserve'].get(key, ()))
        if units:
            result[key] = (weight, units)
        elif policy['substitute']:
            units = legal(policy['substitute'])
            if units:
                prev = result.get(None, (0, ()))[0]
                result[None] = (weight + prev, units)
    return result


def naval_air_settings(match):
    """Take one settings snapshot before the planner tries to pick any ships."""
    mode = weights_document().get(_mode(match), {})
    fleet = mode.get('fleet', {}) if isinstance(mode, dict) else {}
    settings = fleet.get('navalAir', {}) if isinstance(fleet, dict) else {}
    return settings if isinstance(settings, dict) and settings.get('enabled', True) is True else None


def naval_presence_settings(match, army):
    """Return the ordered target-presence queue for one fleet side."""
    mode = weights_document().get(_mode(match), {})
    fleet = mode.get('fleet', {}) if isinstance(mode, dict) else {}
    if match.get('navalEC') and isinstance(fleet, dict):
        ec_presence = fleet.get('ecPresence', {})
        side = 'ally' if army == 1 else 'enemy'
        entry = ec_presence.get(side) if isinstance(ec_presence, dict) else None
        if isinstance(entry, dict) and entry.get('enabled'):
            return entry
    presence = fleet.get('presence', {}) if isinstance(fleet, dict) else {}
    side = 'ally' if army == 1 else 'enemy'
    entry = presence.get(side) if isinstance(presence, dict) else None
    if not isinstance(entry, dict) or not entry.get('enabled'):
        return None
    return entry


def naval_ec_spawn_points(match):
    """Editable Naval EC player SP policy; defaults preserve the 0.3 values."""
    defaults = {'initial': 450, 'surfaceStep': 50, 'surfaceCap': 450, 'air': 653}
    mode = weights_document().get(_mode(match), {})
    fleet = mode.get('fleet', {}) if isinstance(mode, dict) else {}
    source = fleet.get('ecSpawnPoints', {}) if isinstance(fleet, dict) else {}
    if not isinstance(source, dict):
        source = {}
    result = {}
    for key, default in defaults.items():
        try:
            value = int(source.get(key, default))
        except (TypeError, ValueError):
            value = default
        result[key] = min(100000, max(0, value))
    return result


def naval_ec_team_size(match):
    """Players per side (including the local player) for Naval EC, 1..32."""
    default = 16
    mode = weights_document().get(_mode(match), {})
    fleet = mode.get('fleet', {}) if isinstance(mode, dict) else {}
    source = fleet.get('ecSpawnPoints', {}) if isinstance(fleet, dict) else {}
    if not isinstance(source, dict):
        source = {}
    try:
        value = int(source.get('teamSize', default))
    except (TypeError, ValueError):
        value = default
    return min(32, max(1, value))


def apply_plan(result, profile, catalog, match):
    if not isinstance(result, dict) or not isinstance(match, dict):
        return result
    group = _group(match)
    if group == 'fleet':
        # Snapshot only at battle creation. A later GUI save must not alter
        # the capacity or candidates of an already running mission.
        import bots
        settings = naval_air_settings(match)
        if settings is not None:
            bots.configure_naval_air(result, match, catalog, settings)
        return result
    if group not in ("army", "aviation"):
        return result
    if group == "aviation":
        match["aiCruiseAltitudeByClass"] = _cruise_settings()
    if not match.get("_aiLoadoutDiag"):
        match["_aiLoadoutDiag"] = True
        _diag(f"apply_plan group={group} custom={_custom_room(match)} "
              f"armyPicks={len(_picks(match, 'army', 1) or {})}/"
              f"{len(_picks(match, 'army', 2) or {})} airPicks="
              f"{len(_picks(match, 'aviation', 1) or {})}/"
              f"{len(_picks(match, 'aviation', 2) or {})}")
    for team in result.get("teams") or ():
        if not isinstance(team, dict):
            continue
        army = team.get("army")
        for bot in team.get("players") or ():
            if not isinstance(bot, dict):
                continue
            try:
                if group == "army":
                    if _picks(match, "army", army):
                        _apply_ground(bot, match, catalog, army)
                    elif _priority_vehicle_ratio():
                        _apply_ground_weights(bot, match, catalog, army)
                else:
                    if _picks(match, "aviation", army):
                        _apply_air(bot, match, catalog, army, profile)
                    elif _priority_vehicle_ratio():
                        _apply_air_weights(bot, match, catalog, army, profile)
                    apply_cruise_altitude(bot, match, catalog)
            except Exception:
                _LOG.exception("vehicle-pick compatibility: skipped one bot")
    return result


def _install_custom_lan_plan(patched_plan) -> None:
    """Make custom_lan_actors use the wrapped bots.plan.

    custom_lan_actors imports ``plan`` once at module import.  If it was imported
    before this hook, rebind its module global; otherwise wrap its loader.
    """
    import importlib.abc
    import sys

    loaded = sys.modules.get("custom_lan_actors")
    if loaded is not None:
        try:
            setattr(loaded, "plan", patched_plan)
        except Exception:
            _LOG.exception("custom battle plan hook: rebind failed")
        return
    class _Loader(importlib.abc.Loader):
        def __init__(self, inner):
            self._inner = inner

        def create_module(self, spec):
            create = getattr(self._inner, "create_module", None)
            return create(spec) if callable(create) else None

        def exec_module(self, module):
            self._inner.exec_module(module)
            module.plan = patched_plan

    class _CustomLanFinder(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname != "custom_lan_actors":
                return None
            for finder in sys.meta_path:
                if finder is self or not hasattr(finder, "find_spec"):
                    continue
                spec = finder.find_spec(fullname, path, target)
                if spec is not None:
                    spec.loader = _Loader(spec.loader)
                    return spec
            return None

    if any(isinstance(f, _CustomLanFinder) for f in sys.meta_path):
        return
    sys.meta_path.insert(0, _CustomLanFinder())


def _should_refill_ground(mode, bot):
    """Whether a departed ground AI should receive a fresh legal lineup.

    The native next-life path only offers vehicles from ``bot['lineup']`` and
    ``battle_backups``.  Both are finite, so a bot whose five-vehicle lineup is
    spent departs after two or three deaths even when the room says unlimited
    respawns.  Custom ``-1`` means "one life per vehicle" and finite custom
    limits are still honoured; everything else gets a fresh pool.
    """
    mode = mode or {}
    if mode.get("group") != "army":
        return False
    if mode.get("eventId") or "infantryUnits" in mode:
        return False
    if bot.get("lanMemberId") is not None:
        return False
    custom = mode.get("customSettings")
    if isinstance(custom, dict):
        try:
            respawns = int(custom.get("maxRespawns", -1))
        except (TypeError, ValueError):
            return False
        if respawns == -1:
            return False
        try:
            limit = int(mode.get("maxLives") or 0)
        except (TypeError, ValueError):
            limit = 0
        if limit > 0 and int(bot.get("lifeIndex") or 0) >= limit:
            return False
    return True


def _refill_ground_bot(active, bot, catalog):
    """Give a departed ground bot a fresh country/BR-legal lineup."""
    mode = active.get("modeRules") or {}
    # Do not switch an explicitly configured bot back to the unrestricted pool
    # once its slots and backups run out. The existing refill rule starts a new cycle.
    if bot.get("explicitGroundRbPicks") and not _custom_room(mode):
        first = bot["lineup"][0]
        bot.update(unit=first, usedUnits=[first], departed=False,
                   antiAir=catalog[first].get("class") == "exp_SPAA")
        for key in ("exitAt", "weapon", "selectedRole", "airAi", "custom", "customMounts"):
            bot.pop(key, None)
        if isinstance(bot.get("spawnPoints"), dict):
            account = bot["spawnPoints"]
            account["balance"] = max(float(account.get("initial") or 0), 450.0)
        return True
    army = bot.get("army")
    country = bot.get("country")
    low, high = _br_range(mode, "army", army)
    pools = _candidate_pools(catalog, mode, "army", army, low, high, country=country)
    if not pools:
        pools = _candidate_pools(catalog, mode, "army", army, low, high)
    if not pools:
        return False
    weights = _weights(mode, "army", army)
    if not weights:
        weights = {kind: 1.0 for kind in pools}
    rng = random.Random(f"ai-loadout-refill:{active.get('id')}:{bot.get('id')}:"
                        f"{bot.get('lifeIndex')}")
    chosen = _choose_units(weights, pools, 8, rng)
    if not chosen:
        return False
    air = []
    for name in bot.get("lineup") or []:
        unit = catalog.get(name) or {}
        if unit.get("shopGroup") in ("aviation", "helicopters") and name not in chosen:
            air.append(name)
        if len(air) >= 2:
            break
    lineup = chosen + air
    first = chosen[0]
    bot.update(unit=first, country=catalog[first].get("country") or country,
               lineup=lineup, usedUnits=[first], departed=False,
               antiAir=catalog[first].get("class") == "exp_SPAA")
    for key in ("exitAt", "weapon", "selectedRole", "airAi", "custom", "customMounts"):
        bot.pop(key, None)
    account = bot.get("spawnPoints")
    if isinstance(account, dict):
        account["balance"] = max(float(account.get("initial") or 0), 450.0)
    roster = bot.get("taskRoster")
    if isinstance(roster, dict):
        roster["lineup"] = list(lineup)
        roster["firstUnit"] = first
        roster["country"] = bot["country"]
        roles = roster.get("roles")
        if isinstance(roles, dict):
            for name in lineup:
                if name not in roles:
                    roles[name] = _ground_role(name, catalog)
    return True


def _install_advance_diagnostics(module_globals) -> None:
    """Repair exhausted ground rosters and log custom-room next lives."""
    original = module_globals.get("advance")
    if not callable(original) or getattr(original, "_ai_loadout_diag", False):
        return

    def advance(profile, payload, catalog):
        succeeded = False
        try:
            result = original(profile, payload, catalog)
            succeeded = True
            return result
        finally:
            try:
                active = (profile or {}).get("activeBattle") or {}
                mode = active.get("modeRules") or {}
                bot_id = (payload or {}).get("botId")
                bot = next((p for team in (active.get("botPlan") or {}).get("teams") or ()
                            for p in team.get("players") or () if p.get("id") == bot_id), None)
                if bot is None:
                    return
                refilled = False
                if (succeeded and bot.get("departed")
                        and _should_refill_ground(mode, bot)):
                    try:
                        refilled = _refill_ground_bot(active, bot, catalog or {})
                    except Exception:
                        _LOG.exception("ground respawn refill failed")
                if _custom_room(mode) or refilled or bot.get('navalAir'):
                    settings = mode.get("customSettings") or {}
                    _diag(f"advance bot={bot_id} group={mode.get('group')} "
                          f"life={bot.get('lifeIndex')} unit={bot.get('unit')} "
                          f"lineup={len(bot.get('lineup') or [])} "
                          f"used={len(bot.get('usedUnits') or [])} "
                          f"departed={bool(bot.get('departed'))} "
                          f"refilled={refilled} "
                          f"maxLives={mode.get('maxLives')} "
                          f"respawns={settings.get('maxRespawns')}")
            except Exception:
                pass

    advance._ai_loadout_diag = True
    advance.__name__ = "advance"
    advance.__doc__ = getattr(original, "__doc__", None)
    module_globals["advance"] = advance


def install(module_globals):
    """Wrap the package's ``bots.plan`` (called from the appended hook)."""
    if module_globals.get(_HOOK_FLAG):
        return
    original = module_globals.get("plan")
    if not callable(original):
        return
    module_globals[_HOOK_FLAG] = True

    def plan(profile, catalog, bot_count=None, match=None, *, reserved_names=()):
        result = original(profile, catalog, bot_count, match, reserved_names=reserved_names)
        # The fleet planner handles both spawn allocation and sortie choice
        # in one pass. Do not mask an invalid air-only roster as a ship plan.
        if _group(match) == 'fleet':
            return result
        try:
            return apply_plan(result, profile, catalog, match)
        except Exception:
            _LOG.exception("vehicle-pick compatibility: plan post-process failed")
            return result

    _install_custom_lan_plan(plan)
    _install_advance_diagnostics(module_globals)

    plan.__name__ = "plan"
    plan.__doc__ = getattr(original, "__doc__", None)
    module_globals["plan"] = plan


# ── spawn-point economy ────────────────────────────────────────────────


def _number(value, default, low=0.0, high=10.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number < low or number > high:
        return default
    return number


def _initial(value, fallback):
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return int(fallback)


def _role_config(account):
    role = (account or {}).get("role") or "player"
    section = respawn_document().get(role)
    return section if isinstance(section, dict) else {}


def _class_of(module_globals, unit):
    try:
        data = module_globals.get("data")
        table = data()["units"] if callable(data) else {}
    except Exception:
        table = {}
    return (table.get(unit) or {}).get("unitClass", "")


def _apply_initialize(module_globals, active):
    if not isinstance(active, dict):
        return
    if (active.get("modeRules") or {}).get("id") != "offline_army_realistic":
        return
    state = active.get("spawnPoints")
    if not isinstance(state, dict) or not (state.get("enabled") or state.get("botsEnabled")):
        return
    config = respawn_document()
    if not config:
        return
    try:
        data = module_globals.get("data")
        defaults = int(data()["respawnPoints"]["base_respawn_points_coef"])
    except Exception:
        defaults = 450
    player_cfg = config.get("player") if isinstance(config.get("player"), dict) else {}
    bot_cfg = config.get("bot") if isinstance(config.get("bot"), dict) else {}
    player_initial = _initial(player_cfg.get("initialPoints"), defaults)
    bot_initial = _initial(bot_cfg.get("initialPoints"), player_initial)
    if state.get("enabled"):
        state["initial"] = player_initial
        state["balance"] = player_initial
    for team in (active.get("botPlan") or {}).get("teams") or ():
        for bot in team.get("players") or ():
            account = bot.get("spawnPoints")
            if isinstance(account, dict):
                account["initial"] = bot_initial
                account["balance"] = bot_initial


def _apply_quote(module_globals, result, active, unit, account):
    if not isinstance(result, dict) or result.get("fixedCost"):
        return result
    state = active.get("spawnPoints") if isinstance(active, dict) else None
    # 263 passes the player ledger explicitly during spend(), and bot ledgers
    # have no role field. Use identity so preview and debit select the same rate.
    bot = account is not None and account is not state
    if not state or not (state.get("enabled") or (bot and state.get("botsEnabled"))):
        return result
    config = _role_config({"role": "bot"} if bot else None)
    if not config:
        return result
    role_mul = _number(config.get("costMultiplier"), 1.0, 0.0)
    class_muls = config.get("classMultipliers")
    class_muls = class_muls if isinstance(class_muls, dict) else {}
    unit_class = _class_of(module_globals, unit)
    class_mul = _number(class_muls.get(unit, class_muls.get(unit_class)), 1.0, 0.0)
    air_mul = 1.0
    if unit_class in ("exp_fighter", "exp_bomber", "exp_assault", "exp_helicopter"):
        air_mul = _number(config.get("airCostMultiplier"), 1.0, 0.0)
    scale = role_mul * class_mul * air_mul
    if abs(scale - 1.0) > 1e-9:
        base = result.get("baseCost")
        if isinstance(base, (int, float)):
            result["baseCost"] = base * scale
        cost = result.get("cost")
        if isinstance(cost, (int, float)):
            result["cost"] = int(round(cost * scale))
    return result


def _entitled_custom_components():
    """Component names registered by custom weapon presets (entitlement slots).

    The shipped respawn catalog only knows standard/native weapons.  Tool-made
    custom mounts add components such as ``bombguns_rdk_us_b61_500t_variant``
    to ACES and weapon-entitlements; Ground RB's spawn-point validator must
    accept those same components when the client sends a custom loadout.
    """
    doc = _read_json(ENTITLEMENTS_PATH, _entitled_custom_cache)
    out = {}
    for unit, ur in (doc.get("units") or {}).items():
        if not isinstance(ur, dict):
            continue
        names = set()
        for slot in (ur.get("slots") or {}).values():
            if not isinstance(slot, dict):
                continue
            for entries in slot.values():
                parts = entries if isinstance(entries, list) else [entries]
                for part in parts:
                    if isinstance(part, dict):
                        for name in part:
                            if isinstance(name, str) and name:
                                names.add(name)
        if names:
            out[str(unit)] = names
    return out


_custom_spawn_logged = set()


def _prepare_custom_spawn_weapons(module_globals, unit, custom):
    """Teach spawn_points' weapon multiplier about entitled custom components.

    ``spawn_points.weapon_multiplier`` validates every component in the
    client-supplied ``custom`` map against the static respawn catalog and
    raises ``Unknown custom spawn weapon`` for tool-made weapons.  Accept only
    components that are actually present in this unit's entitlement slots,
    and give them a minimal synthetic definition (mass 0 => neutral cost
    multiplier).  The original validation still rejects unknown names.
    """
    if not isinstance(custom, dict) or not custom:
        return
    known = _entitled_custom_components().get(str(unit))
    if not known:
        return
    data = module_globals.get("data")
    if not callable(data):
        return
    catalog = data()
    u = (catalog.get("units") or {}).get(unit)
    if not isinstance(u, dict):
        return
    defs = u.get("weapons")
    if not isinstance(defs, dict):
        return
    missing = [name for name in custom if isinstance(name, str) and name not in defs and name in known]
    if not missing:
        return
    for name in missing:
        defs[name] = {
            "isWeaponForCustomSlot": True,
            "totalBombCount": 1,
            "totalBombRocketMass": 0,
            "totalNuclearYield": 0.0,
            "weaponDamage": 0,
            "weaponmask": 8,
        }
    capacity = {name: 200 for name in missing}
    entry = {"__entitled_custom__": capacity}
    cp = defs.get("custom_presets")
    if isinstance(cp, dict):
        slots = cp.get("slot")
        if isinstance(slots, list):
            slots.append(entry)
        elif isinstance(slots, dict):
            slots["__entitled_custom__"] = capacity
        else:
            cp["slot"] = [entry]
    elif isinstance(cp, list):
        cp.append({"slot": [entry]})
    else:
        defs["custom_presets"] = {"slot": [entry]}
    key = (str(unit), tuple(sorted(missing)))
    if key not in _custom_spawn_logged:
        _custom_spawn_logged.add(key)
        _diag(f"entitled custom spawn weapons accepted unit={unit} components={missing}")


def install_spawn(module_globals):
    """Wrap ``spawn_points.initialize`` and ``quote``."""
    if module_globals.get(_SPAWN_FLAG):
        return
    original_init = module_globals.get("initialize")
    original_quote = module_globals.get("quote")
    if not callable(original_init) or not callable(original_quote):
        return
    module_globals[_SPAWN_FLAG] = True
    original_mult = module_globals.get("weapon_multiplier")
    if callable(original_mult):
        def weapon_multiplier(unit, weapon='', bullets=(), custom=None):
            try:
                _prepare_custom_spawn_weapons(module_globals, unit, custom)
            except Exception:
                _LOG.exception("respawn compatibility: custom spawn weapon preparation failed")
            return original_mult(unit, weapon, bullets, custom)
        weapon_multiplier.__name__ = "weapon_multiplier"
        module_globals["weapon_multiplier"] = weapon_multiplier

    def initialize(active, *, bots_only=False):
        original_init(active, bots_only=bots_only)
        try:
            _apply_initialize(module_globals, active)
        except Exception:
            _LOG.exception("respawn compatibility: initialize post-process failed")

    def quote(active, unit, loadout=None, account=None):
        result = original_quote(active, unit, loadout, account)
        try:
            return _apply_quote(module_globals, result, active, unit, account)
        except Exception:
            _LOG.exception("respawn compatibility: quote post-process failed")
            return result

    initialize.__name__ = "initialize"
    quote.__name__ = "quote"
    module_globals["initialize"] = initialize
    module_globals["quote"] = quote

"""Adapt native room settings to the existing local sortie and reward pipeline."""
import copy
import json
import math
import random
import uuid
from pathlib import Path
from pathlib import PurePosixPath

import dynamic_battle_ratings
import maps
import modes
import spawn_layouts
from custom_lan_frames import teams_for


FLAGS = {"army": "isTanksAllowed", "aviation": "isAirplanesAllowed",
         "helicopters": "isHelicoptersAllowed", "boats": "isShipsAllowed",
         "ships": "isShipsAllowed"}
ENVIRONMENT_FLAGS = ("keepDead", "isLimitedAmmo", "isLimitedFuel", "optionalTakeOff",
                     "disableAirfields", "useKillStreaks", "allowEmptyTeams", "spawnAiTankOnTankMaps",
                     "isBotsAllowed", "useTankBots", "useShipBots", "hasTeamDesignation",
                     "takeoffMode", "weather", "environment", "killLimit", "timeLimit", "allowWebUi", "allowedTagsPreset")


def round_id(room):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"wto-custom:{room['roomId']}/{room['matchId']}"))


def _custom_score_multiplier(group):
    """Read the controller's score/ticket cap for custom-room matches.

    The custom-mode score editor is backed by the realistic shell of the
    group (``offline_<group>_realistic``). Arcade custom rooms use the native
    arcade mission blk, so the multiplier is forwarded through customSettings
    and applied by worldbuilder at mission creation. Realistic maps already
    carry the generated variant and are skipped by the client.
    """
    path = Path(__file__).resolve().parents[1] / "data" / "ai-loadout-match-settings.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        entry = ((document.get("modes") or {}).get(f"offline_{group}_realistic") or {})
        multiplier = float(entry.get("ticketMultiplier", 1.0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 1.0
    if not math.isfinite(multiplier) or not 0.05 <= multiplier <= 20.0:
        return 1.0
    return multiplier


def mission_worlds(public):
    if public.get("missionURL") or public.get("userMissionName"):
        raise ValueError("当前联机仅支持客户端内置任务。")
    mission = public.get("mission") or {}
    source = public.get("missionSource")
    if not isinstance(source, str):
        raise ValueError("房间未指定原版任务文件。")
    source = source.replace("\\", "/").lower()
    if source.startswith("content/pkg_main/"):
        source = source[len("content/pkg_main/"):]
    worlds = [world for world in maps.load_catalog(maps.ROOT/"data/mode-worlds/catalog.json")["maps"]
              if world["source"].lower() == source]
    postfix = (mission.get("postfix") or "").lower()
    if postfix and worlds and not PurePosixPath(source).stem.endswith(postfix):
        worlds = [w for w in worlds if ("missions/" + postfix) in w["locName"].lower().split(";")]
    if not worlds:
        raise ValueError(f"所选任务布局尚无本地部署数据：{mission.get('name') or source}。")
    return worlds


def apply_nuclear_map_fallback(match, world):
    """Run a normal air battle when Nuclear Escalation has no map wrapper.

    Nuclear Escalation only has dedicated TDM mission wrappers for the maps in
    ``maps.NUCLEAR_TDM_LEVELS`` (Kamchatka, South Eastern City).  Other custom
    room maps used to keep nuclearEscalation=true and fall through to the
    default air_skirmish template (Mozdok), silently ignoring the selected map.
    Downgrade such battles to ordinary air skirmish so the client reloads the
    selected map (worldbuilder copies level/locName when nuclearEscalation is
    false).
    """
    if not match.get("nuclearEscalation"):
        return False
    if world.get("level") in maps.NUCLEAR_TDM_LEVELS:
        return False
    loaners = set(match.get("nuclearLoaners") or ())
    match["nuclearEscalation"] = False
    match["nuclearLoaners"] = []
    if loaners:
        match["lineup"] = [name for name in match.get("lineup", []) if name not in loaners]
    if match.get("group") == "aviation":
        match["template"] = "air_skirmish"
        rating = match.get("battleRating")
        if isinstance(rating, (int, float)):
            match["era"] = ("ww2" if rating <= 7.7
                            else "coldwar" if rating <= 9.7 else "modern")
    match["maxLives"] = 1
    return True


def prepare(room, profile, catalog, selected):
    public = room["public"]
    mission = public["mission"]
    worlds = mission_worlds(public)
    group = worlds[0]["group"]
    difficulty = mission.get("difficulty") or "arcade"
    custom = mission.get("custDifficulty")
    if difficulty == "custom":
        if not isinstance(custom, (dict, str)) or not custom:
            raise ValueError("自定义难度缺少原生预设。")
        code = mission.get("customBaseDifficulty", custom.get("baseDifficulty") if isinstance(custom, dict) else None)
        difficulty = {0: "arcade", 1: "realistic", 2: "simulator"}.get(code)
    difficulty = {"hardcore": "simulator", "simulation": "simulator"}.get(difficulty, difficulty)
    if difficulty not in ("arcade", "realistic", "simulator"):
        raise ValueError("未知的自定义战斗难度。")
    base = "arcade" if difficulty == "arcade" else "realistic"
    sides = teams_for(room["members"])
    my_team = sides[room["localMemberId"]]
    if len(room["members"]) > 1 and group != "army":
        raise ValueError("多人实时同步目前仅支持陆战。")
    host = next((m for m in room["members"] if m["public"].get("operator")), None)
    if host is None or host["public"].get("unit") not in catalog:
        raise ValueError("房主没有选择有效的出战载具。")
    host_unit = host["public"]["unit"]
    # A ground custom room must start its native deployment with a ground
    # vehicle.  If the hangar currently has an aircraft selected, begin_battle
    # otherwise creates an air initial-deployment state (player_air_spawn) and
    # the whole deployment screen stays unusable even if the player then picks
    # a tank.  Keep the selected aircraft in the lineup, but start with the
    # first owned ground vehicle; the deployment screen can then select the
    # aircraft normally.
    start_unit = selected
    if group == "army" and catalog.get(selected, {}).get("shopGroup") != "army":
        owned = set(profile.get("ownedUnits", ()))
        country = catalog.get(selected, {}).get("country")
        candidates = [name for name in profile.get("crewGroups", {}).get("army", [])
                      if name in owned and catalog.get(name, {}).get("shopGroup") == "army"
                      and catalog.get(name, {}).get("country") == country]
        if not candidates:
            raise ValueError("陆战自定义首发需要机库中至少一辆同国家地面载具。")
        start_unit = candidates[0]
    rank = modes.vehicle_rating(host_unit, catalog[host_unit], difficulty, group, host["public"].get("mrankDelta", 0))
    pool = [w for w in worlds if w["difficulty"] == base] or worlds
    # A native task may import different geometry for different BR bands. All
    # members must use the same band regardless of their own selected vehicle.
    world = min(pool, key=lambda w: (max(w["geometryMinBR"] - rank, rank - w["geometryMaxBR"], 0), w["id"]))
    mode_id = f"offline_{group}_{base}"
    allowed = {kind for kind, flag in FLAGS.items() if mission.get(flag) is True}
    if not any(flag in mission for flag in FLAGS.values()):
        allowed = modes.allowed_groups(modes.MODES[mode_id])
    if group == "army":
        allowed.intersection_update(("army", "aviation", "helicopters"))
    if group == 'fleet':
        allowed.intersection_update(('boats', 'ships', 'aviation'))
    match = modes.make_match(profile, catalog, mode_id, start_unit, random.Random(round_id(room)), room_groups=allowed)
    if group == 'fleet' and not match.get('navalPlayerAir') and catalog[start_unit]['shopGroup'] == 'aviation':
        start_unit = next((n for n in match['lineup'] if catalog[n]['shopGroup'] in ('boats','ships')), None)
        if not start_unit:
            raise ValueError('当前海战未开启航空兵，首发需要同国家舰艇。')
    nuclear_map_fallback = apply_nuclear_map_fallback(match, world)
    countries = {}
    # Internal botPlan/eligibility sides are always local sides (1 = the
    # player's team, 2 = the opposing team).  The room's country_allies /
    # country_axis names describe the host's native sides, so flip which
    # setting feeds local side 1 when the local player joined team 2.
    for local_side, key in ((1, "country_allies" if my_team == 1 else "country_axis"),
                            (2, "country_axis" if my_team == 1 else "country_allies")):
        values = public.get(key) or list(modes.COUNTRIES)
        if not isinstance(values, list) or any(v not in modes.COUNTRIES for v in values):
            raise ValueError("房间阵营国家设置无效。")
        countries[str(local_side)] = values
    rank_limits = public.get("mranks") or {}
    min_step, max_step = rank_limits.get("min", 0), rank_limits.get("max", 100)
    if type(min_step) is not int or type(max_step) is not int or not 0 <= min_step <= max_step <= 100:
        raise ValueError("房间分房权重范围无效。")
    def eligible(name, side, delta):
        unit = catalog.get(name)
        if not unit or unit.get("shopGroup") not in allowed or unit["country"] not in countries[str(side)]:
            return False
        possible = {0, *(mod["steps"] for mod in dynamic_battle_ratings.DATA.get(name, {}).get("modifications", {}).values())}
        if type(delta) is not int or delta not in possible:
            return False
        step = modes.rating_step(modes.vehicle_rating(name, unit, difficulty, group, delta))
        return min_step <= step <= max_step
    for member in room["members"]:
        unit = member["public"].get("unit")
        side = 1 if sides[member["memberId"]] == my_team else 2
        if not eligible(unit, side, member["public"].get("mrankDelta", 0)):
            raise ValueError(f"玩家 {member['name']} 的载具不符合房间阵营、类型或权重设置。")
    if not eligible(selected, 1, dynamic_battle_ratings.selected_steps(profile, selected)):
        raise ValueError("当前载具不符合房间设置。")
    lineup = [name for name in profile["crewGroups"].get(profile["group"], [])
              if name in profile["ownedUnits"] and catalog.get(name, {}).get("country") == catalog[selected]["country"]
              and eligible(name, 1, dynamic_battle_ratings.selected_steps(profile, name))]
    if selected not in lineup or (group == 'fleet' and start_unit not in lineup):
        raise ValueError("请将出战载具编入当前乘员组。")
    respawns = mission.get("maxRespawns", -1)
    if type(respawns) is not int or respawns not in (-2, -1, 1, 2, 3):
        raise ValueError("房间重生次数无效。")
    rules = {key: mission[key] for key in ENVIRONMENT_FLAGS if key in mission}
    if mission.get("difficulty") == "custom":
        rules["custDifficulty"] = custom
    rules["maxRespawns"] = respawns
    score_multiplier = _custom_score_multiplier(group)
    if abs(score_multiplier - 1.0) > 1e-9:
        rules["scoreMultiplier"] = score_multiplier
    try:
        with (Path(__file__).resolve().parents[1] / "data" / "custom-battle-debug.log").open(
                "a", encoding="utf-8") as handle:
            handle.write(f"{__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')} "
                         f"AI custom rules group={group} respawns={respawns} "
                         f"countries={countries} allowed={sorted(allowed)}\n")
            if nuclear_map_fallback:
                handle.write(f"{__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')} "
                             f"AI nuclear map unsupported level={world.get('level')} "
                             f"-> switching to normal air battle\n")
    except OSError:
        pass
    # Build NPCs near the host's vehicle inside the same native room limits,
    # even if another member has a much higher vehicle in their hangar lineup.
    host_step = modes.rating_step(rank)
    bot_min_step = max(min_step, host_step - 3)
    bot_max_step = min(max_step, host_step + 3)
    match[dynamic_battle_ratings.MATCH_KEY] = {name: dynamic_battle_ratings.selected_steps(profile, name)
                                               for name in lineup if name in dynamic_battle_ratings.DATA}
    world = copy.deepcopy(world)
    if group == "army":
        maps.prepare_spawn_sites(world, group, random.Random(round_id(room)), reserve_both=True)
    match.update(unit=start_unit, lineup=lineup, map=world, difficulty=difficulty,
                 countries=countries, customSettings=rules, customAllowedGroups=sorted(allowed), maxLives=max(0, respawns),
                 minBattleRating=modes.step_rating(bot_min_step), maxBattleRating=modes.step_rating(bot_max_step),
                 sessionEconomicRank=bot_max_step,
                 groundPlayerAISeed=uuid.UUID(round_id(room)).int % (1<<63))
    vehicle_bot_option = {"army": "useTankBots", "fleet": "useShipBots"}.get(group)
    if rules.get("isBotsAllowed") is False or (vehicle_bot_option and rules.get(vehicle_bot_option) is False):
        bot_count = 0
    else:
        bot_count = max(0, min(64, room["size"]) - len(room["members"]))
        if group == "army":
            available = min(len(list(spawn_layouts.ground_stands(world, side))) for side in (1, 2))
            bot_count = min(bot_count, 2*max(0, available-len(room["members"])+1))
    if group == "fleet":
        # Keep hard room limits separate from the default host +/- 1 BR window.
        match['navalRoomBR'] = {'min': modes.step_rating(min_step), 'max': modes.step_rating(max_step)}
        if not maps.fleet_spawn_fits(world, match, catalog, bot_count):
            raise ValueError("所选海战任务没有适合当前编组的出生点。")
    if rules.get("timeLimit", 0) > 0:
        match["timeLimit"] = rules["timeLimit"]
    return match, bot_count

import "DataBlock" as DataBlock
from "dagor.math" import Point3
from "dagor.system" import get_arg_value_by_name
from "%globalScripts/logs.nut" import log
from "%scripts/offline/blkgetters.nut" import get_wpcost_blk
from "math" import sqrt, cos, sin, max

let airTickets = require("%scripts/offline/airtickets.nut")

local pendingBriefing = null
local airSpawnAreas = {}
local fleetParkingReady = false
local groundSpawnAreas = {}
local heliSpawnAreas = {}
local nativePlayerSpawns = {}
local hasAirArcadeSpawns = false
local botSpawnTargets = {}
local navalAirAreas = {}
local carrierActors = []

let getCarrierActors = @() clone carrierActors
let nativeTeamKey = @(active, isAlly = true) ((active?.modeRules.navalECArmy ?? active?.lanTeam ?? 1) == 1) == isAlly ? "t1" : "t2"

function botSpawnTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false)) {
    // A ship-first slot may become an aircraft only after its first death.
    // It still needs its own high-altitude formation area; use the shared
    // airborne volume only if the per-actor area was not built.
    if (navalAirAreas?[bot.actor] != null)
      return $"bot_naval_air_{bot.actor}"
    let side = bot.army == 1 ? "ally" : "enemy"
    let targets = botSpawnTargets?[side]
    let shared = targets?.air
    if (shared != null)
      return shared
    return $"bot_naval_air_{bot.actor}"
  }
  if (!["aviation", "helicopters"].contains(group))
    return $"bot_spawn_{bot.actor}"
  let side = bot.army == 1 ? "ally" : "enemy"
  let targets = botSpawnTargets?[side]
  // Nuclear delivery is a shared special volume regardless of origin.
  if (group == "aviation" && bot?.selectedRole == "nuclear")
    return targets?.nuclearSpawn
  // A ground bot that later takes a fixed-wing sortie still owns the
  // bot_spawn_<actor> area created at its tank spawn. Ground-roster bots have
  // taskRoster and must use the real airborne volume instead.
  if (group == "aviation" && bot?.taskRoster != null) {
    let bomber = (get_wpcost_blk()?[bot.unit]?.unitClass ?? "") == "exp_bomber"
    return bomber ? (targets?.bomber ?? targets?.air) : (targets?.air ?? $"bot_spawn_{bot.actor}")
  }
  if (group == "helicopters")
    return targets?.heli
  // Dedicated air bots keep their per-actor formation area. Returning the
  // shared volume for them put every aircraft on one point and broke life 2.
  return $"bot_spawn_{bot.actor}"
}

function botFlightTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false)) {
    if (navalAirAreas?[bot.actor] != null)
      return $"bot_naval_goal_{bot.actor}"
    let side = bot.army == 1 ? "ally" : "enemy"
    let targets = botSpawnTargets?[side]
    let shared = targets?.airObjective
    if (shared != null)
      return shared
    return $"bot_naval_goal_{bot.actor}"
  }
  if (group == "aviation" && hasAirArcadeSpawns)
    return "battle_center"
  let side = bot.army == 1 ? "ally" : "enemy"
  if (group == "aviation" && bot?.selectedRole == "nuclear")
    return botSpawnTargets?[side].nuclearObjective
  return group == "helicopters" ? botSpawnTargets?[side].heliObjective : botSpawnTargets?[side].airObjective
}

function botReturnRunway(bot) {
  let side = bot.army == 1 ? "ally" : "enemy"
  return botSpawnTargets?[side].returnRunway
}

function botNavalTarget(active, bot) {
  if (!(active?.modeRules.navalEC ?? false))
    return "battle_center"
  return require("%scripts/offline/ecnaval.nut").reinforcementTarget(active, bot)
}

function botNavalRoute(bot, target) {
  if (!(target ?? "").startswith("port_"))
    return ""
  return require("%scripts/offline/ecnaval.nut").routeName(bot, target)
}

function nativeSessionRank(active) {
  if (active?.modeRules.sessionEconomicRank != null)
    return active.modeRules.sessionEconomicRank
  // Use shipped economic-rank fields when an older saved match has no explicit
  // session index. Do not confuse research-tree tier with economic rank.
  local rank = 0
  let names = [active.unit]
  names.extend(active.modeRules?.lineup ?? [])
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players)
      names.extend(bot.lineup)
  foreach (name in names) {
    let value = get_wpcost_blk()?[name].economicRankHistorical
    if (value != null && value > rank)
      rank = value
  }
  return rank
}

function nearestSpawn(areas, mapPosition) {
  if (mapPosition == null)
    return null
  local nearest = null
  local nearestDistance = 1.0e30
  foreach (area in areas) {
    let position = area.position
    let dx = position.x - mapPosition.x
    let dz = position.z - mapPosition.z
    let distance = dx*dx + dz*dz
    if (distance < nearestDistance) {
      nearestDistance = distance
      nearest = area.target
    }
  }
  return nearest
}

let resolveGroundSpawn = @(position) nearestSpawn(groundSpawnAreas, position)

function alternateGroundSpawns(preferred) {
  let targets = []
  foreach (point in groundSpawnAreas)
    if (point.target != preferred && !targets.contains(point.target))
      targets.append(point.target)
  targets.sort(@(left, right) left <=> right)
  return ";".join(targets)
}
function resolveAirSpawn(position, unitName = null) {
  if (!hasAirArcadeSpawns || unitName == null)
    return nearestSpawn(airSpawnAreas, position)
  let unitClass = get_wpcost_blk()?[unitName].unitClass
  let bomber = ["exp_bomber", "exp_longrange_bomber"].contains(unitClass)
  let points = (bomber ? nativePlayerSpawns?.bomber : nativePlayerSpawns?.fighter)
    ?? nativePlayerSpawns?.fighter
  return points != null ? (nearestSpawn(points, position) ?? points?[0].target) : null
}

local navalEcFields = []

function resolveNavalEcAir(position) {
  // A runway marker is a ground pivot, NOT an air start. Only target aliases
  // registered in this mission. The standard player_air_spawn is always built.
  if (position != null) {
    let closeFields = navalEcFields.filter(function(site) {
      let dx = site.position.x - position.x
      let dz = site.position.z - position.z
      return dx*dx + dz*dz <= 2500.0*2500.0
    })
    let target = nearestSpawn(closeFields, position)
    if (target != null)
      return target
  }
  return "player_air_spawn"
}

function resolveFleetSpawn(position, group, ecLabel = "") {
  let points = nativePlayerSpawns?[group]
  if (points != null && ecLabel != "") {
    // Native Port Moresby intentionally reuses saipan_pt_port_NN_* labels.
    // Restrict nearest-berth selection to the selected port, not its map icon.
    foreach (port in ["01", "02", "03", "04", "05", "06"]) {
      let key = $"port_{port}_"
      if (!ecLabel.tolower().contains(key))
        continue
      let berths = points.filter(@(p) (p?.ecName ?? "").tolower().contains(key))
      if (berths.len() > 0) {
        let chosen = nearestSpawn(berths, position) ?? berths[0].target
        log($"WTOFFLINE NavalEC port={port} group={group} berth={chosen}")
        return chosen
      }
      log($"WTOFFLINE NavalEC no reserved berth for port={port} group={group}; using WOP fallback")
      break
    }
  }
  return points != null ? (nearestSpawn(points, position) ?? points?[0].target) : null
}
let resolveHeliSpawn = @(position) nearestSpawn(heliSpawnAreas, position)

function hasAirSpawnRespawnAction(block, depth = 0) {
  if (block == null || depth > 64)
    return false
  if (block.getBlockName() == "missionMarkAsRespawnPoint"
      && (block?.loc_name ?? "") == "missions/air_spawn")
    return true
  for (local i = 0; i < block.blockCount(); i++)
    if (hasAirSpawnRespawnAction(block.getBlock(i), depth + 1))
      return true
  return false
}

function addPlayerAirSpawnBase(full, original, active) {
  // Ground custom rooms ("military operation") may expose only the airfield in
  // the native respawn list even though the map carries air_spawn areas.  Add
  // one explicit selectable base for the local team's air spawn area.
  if (full.areas?["player_air_spawn"] == null)
    return
  // Korsun/BFD maps can expose native air_spawn areas for other BR bands while
  // the selected band has no selectable respawn base. Always register the
  // synthetic player_air_spawn point; the native list can still provide its
  // own entry when available.
  let trigger = full.triggers.addBlock("wtoffline_player_air_spawn")
  trigger.addBlock("events").addBlock("initMission")
  trigger.addBlock("conditions")
  let action = trigger.addBlock("actions").addBlock("missionMarkAsRespawnPoint")
  action.loc_name = "missions/air_spawn"
  action.target = "player_air_spawn"
  action.team = (active?.lanTeam ?? 1) == 2 ? "B" : "A"
  action.spawnEffect = false
  action.radius = -1.0
  action.isStrictSpawn = false
  action.isAirfield = false
  action.isUnit = false
  action.useExisting = false
  action.isIndividual = false
  action.removeAreas = false
  action.replaceAreas = false
  action.forceCreate = false
  action.ignoreTeamsOnReuse = false
  action.canSpawnOnNeutral = false
  action.showOnMap = true
  action.onlyOnePlayerPerSpawnPoint = false
  action.resetStrictSpawnIndex = false
  let tags = action.addBlock("tags")
  foreach (name in ["type_strike_ucav", "helicopter", "type_attack_helicopter",
      "type_utility_helicopter", "tank", "artillery", "aaa", "ship"])
    tags[name] = false
  log($"WTOFFLINE player air respawn base registered target=player_air_spawn team={action.team}")
}

function takeBriefing() {
  let result = pendingBriefing
  pendingBriefing = null
  return result
}

function queueBriefing(full) {
  // Freeze the final selected task (including Assault) before native loading;
  // never retain a borrowed child or use the builder's internal mission name.
  pendingBriefing = DataBlock()
  if (full.mission_settings?.briefing != null)
    pendingBriefing.setFrom(full.mission_settings.briefing)
  pendingBriefing.addBlock("wtoffline_mission").setFrom(full.mission_settings.mission)
  local hasMap = false
  foreach (part in pendingBriefing % "part")
    foreach (slide in part % "slide")
      hasMap = hasMap || (slide?.map ?? false)
  if (!hasMap) {
    let part = pendingBriefing.addNewBlock("part")
    part.event = ""
    let slide = part.addBlock("slide")
    slide.map = true
    slide.minTime = 4.0
  }
}

function location(matrix) {
  return Point3(matrix[3][0], matrix[3][1], matrix[3][2])
}

function place(tm, position, destination) {
  let delta = destination - position
  let length = sqrt(delta.x * delta.x + delta.z * delta.z)
  if (length > 1.0) {
    tm[0] = Point3(delta.x / length, 0.0, delta.z / length)
    tm[1] = Point3(0.0, 1.0, 0.0)
    tm[2] = Point3(-delta.z / length, 0.0, delta.x / length)
  }
  tm[3] = position
  return tm
}

// Separate actor-specific airborne aliases. Never move the original berth:
// the same participant can return to a surface vessel on a later life.
function prepareNavalFlight(full, bot, index, berth) {
  let center = full.areas.battle_center.tm[3]
  let height = 1500.0 + index * 90.0 + (bot.army == 1 ? 0.0 : 45.0)
  let origin = Point3(berth.x, height, berth.z)
  let objective = Point3(center.x, 1000.0, center.z)
  navalAirAreas[bot.actor] <- true
  let spawn = full.areas.addNewBlock($"bot_naval_air_{bot.actor}")
  spawn.type = "Sphere"
  spawn.tm = place(full.areas.battle_center.tm, origin, objective)
  spawn.addBlock("props")
  let goal = full.areas.addNewBlock($"bot_naval_goal_{bot.actor}")
  goal.type = "Sphere"
  goal.tm = place(full.areas.battle_center.tm, objective, origin)
  goal.addBlock("props")
}

// Separate from surface berths, bot flight paths and Air RB AGL correction.
function navalPlayerTm(full, selected) {
  let blue = location(selected.blueSpawn)
  let center = full.areas.battle_center.tm[3]
  let direction = place(full.areas.battle_center.tm, blue, center)[0]
  let start = Point3(blue.x - direction.x * 1500.0, 1300.0, blue.z - direction.z * 1500.0)
  return place(full.areas.battle_center.tm, start, center)
}

function prepare(full, active) {
  fleetParkingReady = false
  airSpawnAreas.clear()
  groundSpawnAreas.clear()
  heliSpawnAreas.clear()
  nativePlayerSpawns.clear()
  navalEcFields.clear()
  hasAirArcadeSpawns = active?.modeRules.id == "offline_aviation_arcade"
    && active?.modeRules.map.playerNativeSpawnPoints != null
  botSpawnTargets.clear()
  navalAirAreas.clear()
  carrierActors.clear()
  let selected = active?.modeRules.map
  if (selected == null)
    return null
  let original = DataBlock()
  let path = $"{get_arg_value_by_name("offlineProjectDir")}/data/mode-worlds/{selected.file}"
  if (!original.tryLoad(path, true))
    throw "无法读取匹配到的原版地图任务"
  for (local i = 0; i < original.units.blockCount(); i++) {
    let actor = original.units.getBlock(i)
    // These are exact source-defined aircraft-carrier actors, not escort
    // destroyers whose mission names also happen to contain "carrier".
    if ((actor?.unit_class ?? "").contains("aircraftcarrier_") && actor?.props.army == 1)
      carrierActors.append(actor.name)
  }
  let mission = full.mission_settings.mission
  let nativeMission = original.mission_settings.mission
  // Nuclear Escalation keeps the original TDM mission settings (stage
  // thresholds, custom HUD, score/time limits, briefing) while only borrowing
  // the air map's spawn geometry/areas from the mode-world.
  let nuclearEscalation = active?.modeRules?.nuclearEscalation ?? false
  let missionFields = ["level", "locName", "locDesc", "environment", "weather", "scoreLimit", "timeLimit", "type"]
  let difficultyFields = ["scoreLimit", "timeLimit", "useAlternativeMapCoord"]
  if (["aviation", "fleet"].contains(active.modeRules.group)) {
    let ticketFields = ["deathPenaltyMul", "deathPenaltyMulRounds", "deathPenaltyMulVar",
      "ctaDeathTicketPenalty", "ctaCaptureZoneEqualPenaltyMul", "ctaCaptureZoneDiffPenaltyExp"]
    missionFields.extend(ticketFields)
    difficultyFields.extend(ticketFields)
  }
  if (!nuclearEscalation) {
    foreach (key in missionFields)
      if (nativeMission?[key] != null)
        mission[key] = nativeMission[key]
    foreach (override in nativeMission % "mission")
      if (override?.difficulty == active.difficulty || (active?.customRoom != null
          && active.difficulty == "simulator" && override?.difficulty == "hardcore"))
        foreach (key in difficultyFields)
          if (override?[key] != null)
            mission[key] = override[key]
  }
  // User-requested longer ground matches: scale both initial ticket pools
  // together after the native per-difficulty scoreLimit has been selected.
  if (active?.customRoom == null && active.modeRules.group == "army" && (mission?.scoreLimit ?? 0) > 0)
    mission.scoreLimit = (mission.scoreLimit * 1.5).tointeger()
  // Custom-room score/ticket cap from the controller. Native mode variants
  // (_match_params/*) already carry their multiplier; don't apply it twice.
  if (active?.customRoom != null && !(selected?.file ?? "").startswith("_match_params/")) {
    let customScoreMultiplier = active?.modeRules?.customSettings?.scoreMultiplier ?? 1.0
    if (customScoreMultiplier > 0 && (mission?.scoreLimit ?? 0) > 0)
      mission.scoreLimit = max(1, (mission.scoreLimit * customScoreMultiplier).tointeger())
  }
  if (!nuclearEscalation)
    full.mission_settings.addBlock("briefing").setFrom(original.mission_settings.briefing)
  // queueBriefing captures loading metadata after final mission configuration.
  full.areas.setFrom(original.areas)
  let blue = location(selected.blueSpawn)
  let red = location(selected.redSpawn)
  for (local index = 0; index < full.units.blockCount(); index++) {
    let actor = full.units.getBlock(index)
    let enemy = actor.name.startswith("enemy")
    actor.tm = place(actor.tm, enemy ? red : blue, enemy ? blue : red)
  }
  let center = full.areas.addBlock("battle_center")
  center.type = "Sphere"
  let centerTm = full.units.getBlock(0).tm
  centerTm[3] = (blue + red) * 0.5
  center.tm = centerTm
  center.addBlock("props")
  // Keep the proven player/AI controller while replacing all route geometry.
  if (active.modeRules.group == "army") {
    let capture = selected.captures
    for (local index = 0; index < 3; index++) {
      foreach (side in ["ally", "enemy"]) {
        let route = full.wayPoints?[$"route_{side}_{index}"]
        if (route == null)
          continue
        let origin = side == "ally" ? blue : red
        let target = location(capture[index].tm)
        for (local n = 0; n < route.way.blockCount(); n++) {
          let point = route.way.getBlock(n)
          let tm = point.tm
          tm[3] = n == 0 ? origin : n == route.way.blockCount()-1 ? target : (origin + target) * 0.5
          point.tm = tm
        }
      }
    }
  }
  log($"WTOFFLINE original map selected id={selected.id} level={selected.level} source={selected.source}")
  return original
}

function hasEndAction(block) {
  if (block.getBlockName() == "missionCompleted" || block.getBlockName() == "missionFailed")
    return true
  for (local i = 0; i < block.blockCount(); i++)
    if (hasEndAction(block.getBlock(i)))
      return true
  return false
}

function addSpawnAlias(full, name, matrix, lift = 0.0) {
  if (matrix == null)
    return false
  let tm = full.units.getBlock(0).tm
  for (local i = 0; i < 4; i++)
    tm[i] = Point3(matrix[i][0], matrix[i][1], matrix[i][2])
  tm[3] = tm[3] + Point3(0.0, lift, 0.0)
  let alias = full.areas.addBlock(name)
  alias.type = "Sphere"
  alias.tm = tm
  alias.addBlock("props")
  return true
}

function addParkingAlias(full, original, name, site, parkingSlot = 0) {
  if (site == null)
    return false
  local actor = null
  for (local i = 0; i < original.units.blockCount(); i++)
    if (original.units.getBlock(i)?.name == site.name) {
      actor = original.units.getBlock(i)
      break
    }
  if (actor == null)
    return false
  let definition = DataBlock()
  if (!definition.tryLoad($"gamedata/objectgroups/{actor.unit_class.tolower()}.blk", true))
    return false
  let airfield = definition?.airfield
  if (airfield == null)
    return false
  let parking = airfield % "spawn"
  let runwayParking = name == "player_airfield_spawn" || name.startswith("player_ne_runway_") || name.startswith("bot_airfield_")
  let p = parking?[parkingSlot] ?? parking?[0] ?? (runwayParking ? airfield?.start : null)
  if (p == null)
    return false
  // Parking coordinates belong to the prefab, not to its object-group pivot.
  // This is the same first stand used by the native airfield repair respawn.
  let m = site.tm
  let position = Point3(
    m[3][0] + m[0][0]*p.x + m[1][0]*p.y + m[2][0]*p.z,
    m[3][1] + m[0][1]*p.x + m[1][1]*p.y + m[2][1]*p.z,
    m[3][2] + m[0][2]*p.x + m[1][2]*p.y + m[2][2]*p.z)
  if (!addSpawnAlias(full, name, m))
    return false
  let tm = full.areas[name].tm
  tm[3] = position
  if (runwayParking && airfield?.start != null && airfield?.end != null) {
    local direction = airfield.end - airfield.start
    let towardCenter = (airfield.start + airfield.end) * 0.5 - p
    if (direction.x*towardCenter.x + direction.z*towardCenter.z < 0)
      direction = direction * -1.0
    let dx = m[0][0]*direction.x + m[1][0]*direction.y + m[2][0]*direction.z
    let dz = m[0][2]*direction.x + m[1][2]*direction.y + m[2][2]*direction.z
    let distance = sqrt(dx*dx + dz*dz)
    if (distance > 0.001) {
      tm[0] = Point3(dx/distance, 0.0, dz/distance)
      tm[1] = Point3(0.0, 1.0, 0.0)
      tm[2] = Point3(-dz/distance, 0.0, dx/distance)
    }
  }
  full.areas[name].tm = tm
  return true
}

function normalizeBotAlias(full, name) {
  let tm = full.areas[name].tm
  let length = sqrt(tm[0].x*tm[0].x + tm[0].z*tm[0].z)
  local x = 0.0
  local z = 1.0
  if (length <= 0.001) {
    // Native air spawn volumes often carry a zero/vertical forward vector.
    // The old code rejected them, so targets.air fell back to bot_airfield_*.
    // Keep the volume and derive a sane horizontal facing from the map centre.
    if (!name.startswith("bot_air_spawn_") && !name.startswith("bot_bomber_spawn_")
        && !name.startswith("bot_nuclear_spawn_"))
      return false
    let centerArea = full.areas?["battle_center"]
    let center = centerArea?.tm != null ? centerArea.tm[3] : Point3(0, 0, 0)
    let dx = center.x - tm[3].x
    let dz = center.z - tm[3].z
    let distance = sqrt(dx*dx + dz*dz)
    if (distance > 0.001) {
      x = dx / distance
      z = dz / distance
    }
  }
  else {
    x = tm[0].x / length
    z = tm[0].z / length
  }
  tm[0] = Point3(x, 0.0, z)
  tm[1] = Point3(0.0, 1.0, 0.0)
  tm[2] = Point3(-z, 0.0, x)
  full.areas[name].tm = tm
  return true
}

function addBotSpawnAliases(full, original, active) {
  let selected = active.modeRules.map
  // Give each AI a separate navmesh destination as well as a separate final
  // stopping position. Sending every long route to the cap centre makes a
  // 16-player side queue behind the same vehicle before spreading at the end.
  foreach (side in active.botPlan.teams)
    foreach (slot, bot in side.players)
      foreach (index, cap in selected?.captures ?? []) {
        let lane = full.areas.addBlock($"bot_goal_{bot.actor}_{index}")
        lane.type = "Sphere"
        let tm = full.areas.battle_center.tm
        let axis = cap.tm[0]
        let radius = sqrt(axis[0]*axis[0] + axis[1]*axis[1] + axis[2]*axis[2])
        let distance = max(0.0, radius - 10.0) * 0.85 * sqrt((slot + 1.0) / (side.players.len() + 1.0))
        let angle = slot * 2.399963
        tm[3] = location(cap.tm) + Point3(cos(angle)*distance, 0.0, sin(angle)*distance)
        lane.tm = tm
        lane.addBlock("props")
      }
  if (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false) {
    let briefingArea = original.mission_settings?.briefing.part.slide.battleArea.target
    let source = original.areas?[briefingArea ?? "briefing_battlearea"]
    if (source != null)
      full.areas.addBlock("bot_nuclear_battle_zone").setFrom(source)
  }
  let rank = nativeSessionRank(active)
  // Original tank_templates/air_spawn_template.blk: RB <20 uses arcade,
  // >=20 hardcore, and >=32 top. The chosen area must exist on this map.
  let band = active.difficulty == "realistic" ? (rank >= 32 ? "top" : rank >= 20 ? "hardcore" : "arcade") : "arcade"
  foreach (side in ["ally", "enemy"]) {
    let army = nativeTeamKey(active, side == "ally")
    let targets = {air = null, bomber = null, heli = null, airObjective = null, heliObjective = null, nuclearObjective = null, nuclearSpawn = null, returnRunway = null}
    let airArea = original.areas?[$"{army}_air_spawn_{band}"]
    if (airArea?.tm != null) {
      let alias = $"bot_air_spawn_{side}"
      full.areas.addBlock(alias).setFrom(airArea)
      if (normalizeBotAlias(full, alias))
        targets.air = alias
    }
    if (band == "arcade") {
      let bomberArea = original.areas?[$"{army}_bombers_spawn_arcade"]
      if (bomberArea?.tm != null) {
        let alias = $"bot_bomber_spawn_{side}"
        full.areas.addBlock(alias).setFrom(bomberArea)
        if (normalizeBotAlias(full, alias))
          targets.bomber = alias
      }
    }
    let fields = selected?.airfields?[army] ?? []
    let field = fields?[0]
    targets.returnRunway = field?.name
    if (targets.air == null) {
      // Maps such as berlin_BfD_norespawn have no native air_spawn volume.
      // Build a real airborne volume instead of parking respawned AI at the
      // airfield; the player_air_spawn equivalent is created by prepare().
      let alias = $"bot_air_spawn_{side}"
      if (full.areas?[alias] == null) {
        let volume = full.areas.addBlock(alias)
        volume.type = "Sphere"
        let center = full.areas.battle_center.tm[3]
        let sign = side == "ally" ? -1.0 : 1.0
        let position = Point3(center.x + sign * 12000.0, center.y + 2500.0,
          center.z + sign * 4000.0)
        volume.tm = place(full.units.getBlock(0).tm, position, center)
        volume.addBlock("props")
      }
      if (normalizeBotAlias(full, alias))
        targets.air = alias
    }
    if (targets.air == null) {
      let alias = $"bot_airfield_{side}"
      if (addParkingAlias(full, original, alias, field, 1) && normalizeBotAlias(full, alias))
        targets.air = alias
    }
    let airOnAirfield = targets.air != null && targets.air.startswith("bot_airfield_")
    log($"WTOFFLINE AI air spawn side={side} army={army} band={band} native={airArea?.tm != null} chosen={targets.air ?? "none"} airfield={airOnAirfield}")
    let pads = selected?.helipads?[army] ?? []
    let pad = pads.findvalue(@(p) !p.name.contains("farspawn")) ?? pads?[0]
    let alias = $"bot_heli_{side}"
    // A helicopter needs a real same-side prefab stand. If this historical map
    // has no helipad, an actual airfield parking stand is still ground parking.
    if ((addParkingAlias(full, original, alias, pad, 1)
        || addParkingAlias(full, original, alias, field, 1)) && normalizeBotAlias(full, alias))
      targets.heli = alias
    foreach (kind, standName in {heli = targets.heli, air = targets.air}) {
      if (standName == null || (kind == "air" && !standName.startswith("bot_airfield_")))
        continue
      let lift = full.areas.addBlock($"{standName}_takeoff")
      lift.type = "Sphere"
      let tm = full.areas[standName].tm
      // Local AI departure policy: an overhead native movement target, 60m
      // above the stand. Native physics must actually lift the helicopter;
      // the bridge releases combat only after tracing real ground clearance.
      if (kind == "heli")
        tm[3] = tm[3] + Point3(0.0, 90.0, 0.0)
      else {
        let forward = Point3(tm[0].x, 0.0, tm[0].z)
        let length = sqrt(forward.x * forward.x + forward.z * forward.z)
        if (length > 0.001)
          tm[3] = tm[3] + forward * (2200.0 / length) + Point3(0.0, 500.0, 0.0)
      }
      lift.tm = tm
      lift.addBlock("props")
    }
    foreach (kind, spawn in {air = targets.air, heli = targets.heli}) {
      if (spawn == null)
        continue
      let name = $"bot_{kind}_objective_{side}"
      let goal = full.areas.addBlock(name)
      goal.type = "Sphere"
      let tm = full.areas.battle_center.tm
      let center = tm[3]
      let stand = full.areas[spawn].tm[3]
      // Aircraft retain the map's airborne altitude. The helicopter's +120m
      // endpoint reference is local cruise policy, not a terrain-clearance
      // guarantee or an official flight-model limit. Departure is staged first.
      let minimum = center.y + (kind == "heli" ? 120.0 : 350.0)
      let height = kind == "air" && !spawn.startswith("bot_airfield_")
        ? (stand.y > minimum ? stand.y : minimum)
        : (stand.y > center.y ? stand.y : center.y) + (kind == "heli" ? 120.0 : 350.0)
      tm[3] = Point3(center.x, height, center.z)
      goal.tm = tm
      goal.addBlock("props")
      targets[$"{kind}Objective"] = name
    }
    if ((active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false) && (targets.air != null || targets.bomber != null)) {
      let name = $"bot_nuclear_objective_{side}"
      let goal = full.areas.addBlock(name)
      goal.type = "Sphere"
      let tm = full.areas.battle_center.tm
      let zoneCenter = full.areas?.bot_nuclear_battle_zone.tm[3] ?? tm[3]
      tm[3] = Point3(zoneCenter.x, tm[3].y + 120.0, zoneCenter.z)
      goal.tm = tm
      goal.addBlock("props")
      targets.nuclearObjective = name
      let start = targets.air ?? targets.bomber
      if (start.startswith("bot_airfield_"))
        targets.nuclearSpawn = start
      else {
        let spawn = $"bot_nuclear_spawn_{side}"
        let area = full.areas.addBlock(spawn)
        area.setFrom(full.areas[start])
        area.tm = place(area.tm, area.tm[3], tm[3])
        targets.nuclearSpawn = spawn
      }
    }
    botSpawnTargets[side] <- targets
    log($"WTOFFLINE AI native spawn side={side} rank={rank} air={targets.air} bomber={targets.bomber} heli={targets.heli}")
  }
}

function captureCompatibility(block) {
  if (block.getBlockName() == "missionMarkAsCaptureZone" && block?.capture_tags != null)
    block.removeBlock("capture_tags")
  for (local i = 0; i < block.blockCount(); i++)
    captureCompatibility(block.getBlock(i))
}

function enableOfflineTicketActions(block) {
  if (block.getBlockName() == "gameMPChangeScore")
    block.ignoreSingleMissions = false
  for (local index = 0; index < block.blockCount(); index++)
    enableOfflineTicketActions(block.getBlock(index))
}

// The mission uses local army 1 for the human. Only cloned native blocks
// describe physical mission sides; generated local actors already use local sides.
function projectNativeSides(block) {
  if (block?.army == 1 || block?.army == 2)
    block.army = 3 - block.army
  foreach (key in ["team", "avoid_team"]) {
    let value = block?[key]
    if (value == "A" || value == "B")
      block[key] = value == "A" ? "B" : "A"
  }
  for (local i = 0; i < block.blockCount(); i++)
    projectNativeSides(block.getBlock(i))
}

let neRunways = {}
function resolveNeRunway(label) {
  return neRunways?[label]
}

function appendEnvironment(full, original, active) {
  neRunways.clear()
  if (original == null)
    return
  // Native respawn points and mission actors are authored for native team A.
  // When the local player joins native team B, every physical side must be
  // projected once.  Limiting this to army made air spawn points disappear.
  let reverseSides = active?.lanTeam == 2
  foreach (key in ["airfields", "variables", "mission_objectives"]) {
    if (original?[key] == null)
      continue
    let copied = full.addBlock(key)
    copied.setFrom(original[key])
    if (reverseSides)
      projectNativeSides(copied)
  }
  for (local i = 0; i < original.units.blockCount(); i++) {
    let block = original.units.getBlock(i)
    let copied = full.units.addNewBlock(block.getBlockName())
    copied.setFrom(block)
    if (reverseSides)
      projectNativeSides(copied)
  }
  // Original map scripts supply ground-target tickets, bombing areas, airfields,
  // and spawn registration. The player roster remains the local roster.
  let obsolete = ["victory", "defeat", "player_respawn"]
  for (local i = 0; i < original.triggers.blockCount(); i++) {
    let block = original.triggers.getBlock(i)
    let name = block.getBlockName()
    if (obsolete.contains(name) || name == "battle_start")
      continue
    if (hasEndAction(block))
      continue
    let copied = full.triggers.addBlock(name)
    copied.setFrom(block)
    if (reverseSides)
      projectNativeSides(copied)
    if (active.modeRules?.eventId == null && ["aviation", "fleet"].contains(active.modeRules.group))
      enableOfflineTicketActions(copied)
    // Cargo Port has always-awake enemy dummy helpers over C's map footprint.
    // Keep its native tank/helicopter capture filter so those objects cannot
    // capture or continuously contest C. Other map adaptations are unchanged.
    // Preserve native capture eligibility on every map. Removing capture_tags
    // admits hidden structure/dummy helpers, including urban capture footprints.
  }
  airTickets.prepare(full, active)
  // Avoid registering the old test-field capture zones on a new location.
  let actions = full.triggers.battle_start.actions
  full.triggers.removeBlock("show_objective")
  foreach (key in ["missionMarkAsCaptureZone", "missionBattleArea"])
    while (actions?[key] != null)
      actions.removeBlock(key)
  let selected = active.modeRules.map
  let fleetAir = active.modeRules.group == "fleet" && active.modeRules?.navalPlayerAir == true
  foreach (kind, nativePoints in selected?.playerNativeSpawnPoints ?? {}) {
    // These are reference surface coordinates, not aircraft spawn areas.
    if (fleetAir && kind == "aviation")
      continue
    let points = []
    foreach (index, point in nativePoints) {
      let target = $"player_native_spawn_{kind}_{index}"
      if (addSpawnAlias(full, target, point.tm) && normalizeBotAlias(full, target))
        points.append({target, position = location(point.tm), ecName = point?.name ?? ""})
    }
    nativePlayerSpawns[kind] <- points
  }
  let bluePoints = selected?.blueSpawnPoints ?? []
  let stands = {}
  foreach (point in bluePoints)
    if (point?.playerReserved ?? false)
      stands[point?.site ?? point.name] <- point.name
  foreach (point in bluePoints) {
    let target = stands?[point?.site ?? point.name]
    if (target != null)
      groundSpawnAreas[point.name] <- {target, position = location(point.tm)}
  }
  foreach (suffix in ["01", "02"]) {
    let point = bluePoints.findvalue(@(p) (p?.playerReserved ?? false)
      && (p.name.tolower().contains($"spawn{suffix}") || p.name.tolower().contains($"spawn_{suffix}")))
    addSpawnAlias(full, $"player_ground_spawn_{suffix}", point?.tm ?? selected.blueSpawn)
  }
  let nativeTeam = nativeTeamKey(active)
  let isSecondTeam = nativeTeam == "t2"
  let rank = nativeSessionRank(active)
  let airBand = active.difficulty != "arcade" ? (rank >= 32 ? "top" : rank >= 20 ? "hardcore" : "arcade") : "arcade"
  // The catalog's unqualified airSpawn and heliSpawn describe the first side.
  // Resolve the other side in the imported mission, including authored altitude.
  let nativeAir = original.areas?[$"{nativeTeam}_air_spawn_{airBand}"] ?? original.areas?[$"{nativeTeam}_air_spawn_arcade"]
  let nativeHeli = original.areas?[$"{nativeTeam}_heli_spawn_arcade"]
  let matrixArray = @(tm) [0,1,2,3].map(@(i) [tm[i].x, tm[i].y, tm[i].z])
  let airTm = !isSecondTeam ? selected?.airSpawn : nativeAir?.tm != null ? matrixArray(nativeAir.tm) : null
  let heliTm = !isSecondTeam ? selected?.heliSpawn : nativeHeli?.tm != null ? matrixArray(nativeHeli.tm) : null
  let pads = selected?.helipads?[nativeTeam] ?? []
  let near = pads.findvalue(@(p) !p.name.contains("farspawn"))
  let far = pads.findvalue(@(p) p.name.contains("farspawn")) ?? near
  if (near != null)
    heliSpawnAreas.near <- {target = "player_heli_near", position = location(near.tm)}
  if (far != null && far != near)
    heliSpawnAreas.far <- {target = "player_heli_far", position = location(far.tm)}
  let field = selected?.airfields?[nativeTeam]?[0]
  if (!addParkingAlias(full, original, "player_heli_near", near)
      && !addSpawnAlias(full, "player_heli_near", near?.tm ?? heliTm, 1.5))
    addParkingAlias(full, original, "player_heli_near", field)
  if (!addParkingAlias(full, original, "player_heli_far", far)
      && !addSpawnAlias(full, "player_heli_far", far?.tm ?? heliTm, 1.5))
    addParkingAlias(full, original, "player_heli_far", field)
  let hasParking = addParkingAlias(full, original, "player_airfield_spawn", field)
  fleetParkingReady = fleetAir && hasParking
  if (!hasParking && !fleetAir)
    addSpawnAlias(full, "player_airfield_spawn", field?.tm ?? airTm, 2.0)
  {
    let alias = full.areas.addBlock("player_air_spawn")
    alias.type = "Sphere"
    let tm = full.units.getBlock(0).tm
    let blue = location(selected.blueSpawn)
    tm[3] = airTm != null ? location(airTm) : Point3(blue.x, blue.y + 1500.0, blue.z - 1500.0)
    alias.tm = fleetAir ? navalPlayerTm(full, selected) : tm
    if (fleetAir) {
      airSpawnAreas.player_air_spawn <- {target = "player_air_spawn", position = alias.tm[3]}
      log($"WTOFFLINE fleet player air spawn team={nativeTeam} position={alias.tm[3]} parking={hasParking}")
    }
    alias.addBlock("props")
  }
  {
    let alias = full.areas.addBlock("player_heli_spawn")
    alias.type = "Sphere"
    let tm = full.units.getBlock(0).tm
    let blue = location(selected.blueSpawn)
    tm[3] = heliTm != null ? location(heliTm) : Point3(blue.x, blue.y + 50.0, blue.z - 500.0)
    alias.tm = tm
    alias.addBlock("props")
  }
  for (local i = 0; i < original.areas.blockCount(); i++) {
    let area = original.areas.getBlock(i)
    let nativeName = area.getBlockName()
    let name = nativeName.tolower()
    if (name.startswith($"{nativeTeam}_") && name.contains("spawn")
        && (name.contains("air") || name.contains("fighter") || name.contains("bomber"))
        && !name.contains("airfield") && area?.tm != null) {
      let position = area.tm[3]
      local target = nativeName
      if (fleetAir && position.y < 100.0)
        continue
      if (active.modeRules.group == "aviation" || fleetAir) {
        // Native multiplayer uses a broad spawn volume. The offline replacement
        // needs one exact point at that marker, including its authored altitude.
        target = $"player_air_point_{i}"
        let point = full.areas.addNewBlock(target)
        point.type = "Sphere"
        point.tm = place(full.units.getBlock(0).tm, position, full.areas.battle_center.tm[3])
        point.addBlock("props")
      }
      airSpawnAreas[nativeName] <- {target, position}
    }
  }
  // The imported nuclear TDM uses different fields from the ordinary air map.
  if (active?.modeRules.nuclearEscalation ?? false) {
    let sourceFile = full?.imports.import_record.file ?? ""
    let tdm = DataBlock()
    if (sourceFile != "" && tdm.tryLoad(sourceFile, true) && tdm?.units != null) {
      for (local n = 0; n < tdm.units.blockCount(); n++) {
        let siteActor = tdm.units.getBlock(n)
        let runway = siteActor?.name ?? ""
        for (local number = 0; number <= 5; number++) {
          let code = number == 0 ? "main" : $"0{number}"
          if (runway != $"{nativeTeam}_airfield_{code}" || siteActor?.tm == null)
            continue
          let label = number == 0 ? "missions/main_base" : $"missions/airfield_spawn{number}"
          let stand = $"player_ne_runway_{runway}"
          let site = {name = runway, tm = matrixArray(siteActor.tm)}
          if (addParkingAlias(full, tdm, stand, site) || addSpawnAlias(full, stand, site.tm)) {
            neRunways[label] <- {stand, runway}
            log($"WTOFFLINE NE runway registered label={label} runway={runway} stand={stand}")
          }
        }
      }
    }
    if (neRunways.len() == 0)
      log($"WTOFFLINE NE no runway definitions source={sourceFile}")
  }
  if ((active?.modeRules.navalEC ?? false) || (selected?.id ?? "").startswith("wop_ec_moresby_")) {
    // All three bands contain fixed candidate sites. The active fields are
    // chosen at runtime, so use the selected map point, not the visible number.
    let ecBand = rank < 8 ? "small" : rank < 20 ? "mid" : "high"
    let ecSource = $"gamedata/missions/cta/ships/enduring_confrontation/port_moresby/airfields/flt_fields_{ecBand}_template_part.blk"
    let ecFields = DataBlock()
    if (ecFields.tryLoad(ecSource, true) && ecFields?.units != null) {
      for (local n = 0; n < ecFields.units.blockCount(); n++) {
        let site = ecFields.units.getBlock(n)
        if (!(site?.name ?? "").startswith($"ft_{nativeTeam}_airfield_") || site?.tm == null)
          continue
        let pivot = site.tm[3]
        let position = Point3(pivot.x, max(1500.0, pivot.y + 1500.0), pivot.z)
        let target = $"player_air_point_ec_{n}"
        let area = full.areas.addNewBlock(target)
        area.type = "Sphere"
        area.tm = place(full.areas.battle_center.tm, position, full.areas.battle_center.tm[3])
        area.addBlock("props")
        navalEcFields.append({target, position})
      }
    }
    // Always ensure the fallback is an airborne area, even if airTm was a
    // ground-level matrix supplied by a different mode-world generator.
    full.areas.player_air_spawn.tm = navalPlayerTm(full, selected)
    log($"WTOFFLINE NavalEC air aliases={navalEcFields.len()} team={nativeTeam} band={ecBand} fallback=player_air_spawn")
  }
  addBotSpawnAliases(full, original, active)
  addPlayerAirSpawnBase(full, original, active)
}

return {resolveNavalEcAir, hasFleetParking = @() fleetParkingReady, navalPlayerTm, prepareNavalFlight, resolveNeRunway, prepare, appendEnvironment, queueBriefing, takeBriefing, resolveAirSpawn, resolveGroundSpawn, alternateGroundSpawns, resolveHeliSpawn, resolveFleetSpawn, botSpawnTarget, botFlightTarget, botNavalTarget, botNavalRoute, botReturnRunway, getCarrierActors}

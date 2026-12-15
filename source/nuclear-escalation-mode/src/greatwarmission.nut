import "DataBlock" as DataBlock
from "dagor.math" import Point3
from "math" import sqrt
from "string" import format
from "%globalScripts/logs.nut" import log

let builder = require("%scripts/offline/missionbuilder.nut")
let identity = require("%scripts/offline/botidentity.nut")
let bomberUnits = ["hp_12", "zeppelin"]
let fighterUnits = ["spad_13", "fokker_d7"]
let isAircraft = @(unit) bomberUnits.contains(unit) || fighterUnits.contains(unit)
let baseLogicPath = "gamedata/missions/templates/tank_templates/tank_base_logic_template.blk"
let airObjective = "offline_great_war_air_objective"
let playerSpawns = {}

function spawnName(unit, army, lane, slot) {
  if (bomberUnits.contains(unit))
    return $"t{army}_bomber_spawn"
  if (fighterUnits.contains(unit))
    return format("t%d_fighter_spawn_%02d", army, lane)
  return format("t%d_tankSpawn%02d_zone%02d", army, lane, slot)
}

function playerSpawnTarget(unit, armament) {
  let left = spawnName(unit, 1, 1, 1)
  let right = spawnName(unit, 1, 2, 1)
  if (left == right)
    return left
  let position = armament?.spawnPosition
  if (position == null)
    return (armament?.spawnName ?? "").contains("spawn_02") ? right : left
  let distance = function(name) {
    let point = playerSpawns?[name]
    if (point == null)
      return 1e30
    let dx = point.x - position.x
    let dz = point.z - position.z
    return dx * dx + dz * dz
  }
  return distance(left) <= distance(right) ? left : right
}

function botIndex(bot) {
  return bot.actor.slice(bot.actor.indexof("_") + 1).tointeger()
}

function botSpawnTarget(bot) {
  let index = botIndex(bot)
  return spawnName(bot.unit, bot.army, 1 + index % 2, 2 + index / 2)
}

function botActions(bot) {
  let actions = DataBlock()
  let air = isAircraft(bot.unit)
  let bomber = bomberUnits.contains(bot.unit)
  let lane = 1 + botIndex(bot) % 3
  let objective = format("dom_capture_area_%02d_hardcore", lane)
  let properties = actions.addNewBlock("unitSetProperties")
  properties.object = bot.actor
  properties.aiEnabled = true
  properties.avoidFriendlyFire = true
  properties.checkVisibilityTarget = true
  properties.attack_type = "fire_at_will"
  properties.targetAir = air && !bomber
  properties.targetGnd = !air || bomber
  if (air) {
    properties.enginesEnabled = true
    properties.startFullSpeed = true
    properties.lockSpeed = false
    properties.useAuxWeapon = true
  }
  else {
    properties.avoidObstacles = true
    properties.movementTraceRI = true
    properties.ignoreCollisions = false
  }
  let move = actions.addNewBlock("unitMoveTo")
  move.object = bot.actor
  move.target = air ? airObjective : objective
  move.move_type = "move"
  move.follow_target = false
  move.shouldKeepFormation = false
  if (air) {
    let attack = actions.addNewBlock("unitAttackTarget")
    attack.object = bot.actor
    attack.target = $"t{3 - bot.army}_players_squad"
    attack.playerAttracted = false
    attack.resetObjectToFollow = false
  }
  return actions
}

function copyChildren(source, destination) {
  for (local i = 0; i < source.blockCount(); i++) {
    let entry = source.getBlock(i)
    destination.addNewBlock(entry.getBlockName()).setFrom(entry)
  }
}

function replaceOnlineSlots(full) {
  // The shared original imports sleep the online dummy slots until a network
  // server owns them. Preserve their dependent map rules and use real actors.
  let baseLogic = DataBlock()
  if (!baseLogic.tryLoad(baseLogicPath, true))
    throw $"Great War requires {baseLogicPath}"
  let imports = DataBlock()
  for (local i = 0; i < full.imports.blockCount(); i++) {
    let entry = full.imports.getBlock(i)
    if (entry.file == baseLogicPath)
      copyChildren(baseLogic.imports, imports)
    else
      imports.addNewBlock(entry.getBlockName()).setFrom(entry)
  }
  full.imports.setFrom(imports)
  for (local i = 0; i < baseLogic.triggers.blockCount(); i++) {
    let entry = baseLogic.triggers.getBlock(i)
    if (entry.getBlockName() != "tank_base_template_init")
      full.triggers.addNewBlock(entry.getBlockName()).setFrom(entry)
  }
  let units = DataBlock()
  for (local i = 0; i < full.units.blockCount(); i++) {
    let entry = full.units.getBlock(i)
    if (entry?.unit_class == "aaa_dummy" && ["t1_player01", "t2_player01"].contains(entry?.name))
      continue
    units.addNewBlock(entry.getBlockName()).setFrom(entry)
  }
  full.units.setFrom(units)
}

function requireArea(full, name) {
  let area = full.areas?[name]
  if (area == null)
    throw $"Great War mission is missing the original area {name}"
  return area
}

function normalizedTm(area) {
  let tm = area.tm
  let axis = tm[0]
  let length = sqrt(axis.x * axis.x + axis.z * axis.z)
  if (length < 0.001)
    throw $"Great War area {area.getBlockName()} has no horizontal spawn direction"
  tm[0] = Point3(axis.x / length, 0, axis.z / length)
  tm[1] = Point3(0, 1, 0)
  tm[2] = Point3(-axis.z / length, 0, axis.x / length)
  return tm
}

function addActor(full, name, unit, weapon, army, areaName, delayed, bot = null, rules = null) {
  let air = isAircraft(unit)
  let actor = full.units.addNewBlock(air ? "armada" : "tankModels")
  actor.name = name
  actor.tm = normalizedTm(requireArea(full, areaName))
  actor.unit_class = unit
  actor.weapons = weapon
  actor.applyAllMods = true
  actor.crewSkillK = 1.0
  foreach (modification in builder.fullMods(unit))
    actor.addStr("modification", modification)
  let props = actor.addBlock("props")
  props.army = army
  props.count = 1
  props.isDelayed = delayed
  props.skill = bot?.skill ?? 4
  props.attack_type = "fire_at_will"
  if (air) {
    props.minimum_distance_to_earth = 70.0
    props.altLimit = 2000.0
    props.addBlock("plane").task = "FLY_WAYPOINT"
  }
  else {
    props.avoidObstacles = true
    props.ignoreCollisions = false
    props.moveSysTraceRI = true
    if (bot != null)
      require("%scripts/offline/botammo.nut").apply(actor, unit, false)
  }
  if (bot != null)
    props.uniqueName = identity.markerName(bot, rules)
}

function addSquad(full, name, area, members) {
  let squad = full.units.addNewBlock("squad")
  squad.name = name
  squad.tm = normalizedTm(area)
  let props = squad.addBlock("props")
  foreach (member in members)
    props.addStr("squad_members", member)
}

function prepare(active, projectDir, playerWeapon, defaultWeapon) {
  let rules = active.modeRules
  let missionName = rules.mission
  if (!["great_war_dom", "great_war_inv_dom"].contains(missionName)
      || !["entente", "empire"].contains(rules.side))
    throw "Invalid Great War mission or side"
  let assetName = rules.side == "empire" ? $"{missionName}_empire" : missionName
  let root = $"{projectDir}/data/great-war"
  let full = DataBlock()
  if (!full.tryLoad($"{root}/{assetName}.blk", true) || full?.entities == null)
    throw $"Great War original mission could not be loaded: {assetName}"
  let scene = DataBlock()
  if (!scene.tryLoad($"{root}/{full.entities}", true))
    throw $"Great War original infantry scene could not be loaded: {full.entities}"
  replaceOnlineSlots(full)
  let player = full.mission_settings.player
  player.clearData()
  player.army = 1
  player.addStr("wing", "player")
  full.mission_settings.player_teamB.clearData()
  full.mission_settings.player_teamB.army = 2

  playerSpawns.clear()
  foreach (unit in rules.lineup)
    foreach (lane in [1, 2]) {
      let areaName = spawnName(unit, 1, lane, 1)
      playerSpawns[areaName] <- requireArea(full, areaName).tm[3]
    }
  addActor(full, "player", active.unit, playerWeapon, 1, spawnName(active.unit, 1, 1, 1), false)
  let center = requireArea(full, "dom_capture_area_02_hardcore")
  let objective = full.areas.addNewBlock(airObjective)
  objective.type = "Sphere"
  let tm = center.tm
  let pivot = tm[3]
  tm[3] = Point3(pivot.x, 350.0, pivot.z)
  objective.tm = tm
  objective.addBlock("props")
  let start = full.triggers.addNewBlock("offline_great_war_participants")
  start.is_enabled = true
  let props = start.addBlock("props")
  props.actionsType = "PERFORM_ONE_BY_ONE"
  props.conditionsType = "ALL"
  props.enableAfterComplete = false
  start.addBlock("events").addBlock("initMission")
  let actions = start.addBlock("actions")
  local count = 1
  foreach (team in active.botPlan.teams) {
    let actors = team.army == 1 ? ["player"] : []
    foreach (bot in team.players) {
      let weapon = (bot?.weapon ?? "") != "" ? bot.weapon : defaultWeapon(bot.unit)
      addActor(full, bot.actor, bot.unit, weapon, team.army, botSpawnTarget(bot),
        active.deploymentPending, bot, rules)
      copyChildren(botActions(bot), actions)
      actors.append(bot.actor)
      count++
    }
    addSquad(full, $"t{team.army}_players_squad", center, actors)
  }
  addSquad(full, "all_players_squad", center, ["t1_players_squad", "t2_players_squad"])
  if (count != active.participantCount)
    throw $"Great War roster mismatch: {count}/{active.participantCount}"
  let mission = full.mission_settings.mission
  mission.name = missionName
  mission.locName = rules.map.locName
  mission.gt_versus = true
  mission.gt_cooperative = false
  mission.gt_mp_tickets = true
  mission.gt_mp_capture = true
  mission.allowEmptyTeams = true
  log($"WTOFFLINE Great War mission built side={rules.side} asset={assetName} actors={count} infantry={scene.blockCount()}")
  return full
}

return {prepare, botActions, botSpawnTarget, playerSpawnTarget}

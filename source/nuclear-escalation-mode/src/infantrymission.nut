import "DataBlock" as DataBlock
import "%sqstd/ecs.nut" as ecs
from "dagor.math" import Point2, Point3
from "dagor.random" import rnd
from "math" import sqrt, min, max
from "%globalScripts/logs.nut" import log

let identity = require("%scripts/offline/botidentity.nut")
// This module is loaded by loginwt during ECS registration, before flight.
let firstEntry = require("%scripts/offline/infantryentry.nut")
let liveBodies = ecs.SqQuery("wtoffline_infantry_spawn_occupants", {
  comps_ro = [["unit__missionName", ecs.TYPE_STRING], ["wtoffline_life__alive", ecs.TYPE_BOOL],
    ["wtoffline_life__delayed", ecs.TYPE_BOOL], ["wtoffline_life__pos", ecs.TYPE_POINT3]]
})

function groupsFor(rules, army, kind) {
  let bases = rules.map.bases[army.tostring()]
  let names = bases.keys().filter(@(key) bases[key].kind == kind)
  names.sort(@(a, b) bases[a].label <=> bases[b].label)
  return names
}

// Resolve once, before reserving a life. Both the native request and the life
// ledger receive this exact member, including the randomized automatic choice.
function playerSpawn(rules, unit, group) {
  let kind = rules.infantryUnits?[unit]?.kind
  let names = groupsFor(rules, 1, kind)
  if (names.len() == 0 || (group != null && !names.contains(group)))
    return null
  let occupied = []
  liveBodies(function(_eid, body) {
    if (body.wtoffline_life__alive && !body.wtoffline_life__delayed
        && !["player", "player_0"].contains(body.unit__missionName))
      occupied.append(body.wtoffline_life__pos)
  })
  let free = []
  foreach (name in group != null ? [group] : names)
    foreach (member in rules.map.bases["1"][name].members) {
      let area = rules.map.spawnFootprints[member]
      let center = Point3(area.pos[0], area.pos[1], area.pos[2])
      if (occupied.findindex(@(pos) (center - pos).lengthSq() <= area.radiusSq) == null)
        free.append({spawnGroup = name, spawnTarget = member})
    }
  return free.len() ? free[rnd() % free.len()] : null
}

function airObjective(bot) {
  let objectives = ["tvtower_capture_zone", "bazar_capture_zone", "palace_capture_zone"]
  let slot = bot.actor.slice(bot.actor.indexof("_") + 1).tointeger()
  return $"inf_air_{objectives[slot % objectives.len()]}"
}

function patrolOffset(area) {
  let tm = area.tm
  let center = tm[3]
  local lo = center.x, hi = center.x
  if (area.type == "Polygon")
    foreach (point in area % "polygonPoint") {
      lo = min(lo, point.x)
      hi = max(hi, point.x)
    }
  else {
    let radius = sqrt(tm[0].x * tm[0].x + tm[0].z * tm[0].z)
    lo -= radius
    hi += radius
  }
  let margin = max(6.0, (hi - lo) * 0.2)
  return [lo - margin, hi + margin]
}

function botSpawnTarget(rules, bot) {
  let army = bot.army.tostring()
  let kind = rules.infantryUnits?[bot.unit]?.kind
  if (kind == null)
    return null
  if (kind == "helicopter")
    return rules.map.bases[army]?[$"t{army}_helipad_farspawn"]?.kind == kind ? $"inf_heli_entry_t{army}" : null
  let groups = groupsFor(rules, bot.army, kind)
  if (!groups.len())
    return null
  let slot = bot.actor.slice(bot.actor.indexof("_") + 1).tointeger()
    + (bot.army == 1 ? 1 : 0) + bot.lifeIndex
  let members = rules.map.bases[army][groups[slot % groups.len()]].members
  return members[(slot / groups.len()) % members.len()]
}

// A builder mission can render a base without publishing its multiplayer
// selection ID. Match only clicks on the authored group, never an arbitrary
// map click to the globally nearest spawn. Tolerance comes from the map zoom.
function groupAtMapPoint(rules, unit, point, radiusSq) {
  let kind = rules.infantryUnits?[unit]?.kind
  local best = null
  local distance = radiusSq
  let compare = function(group, x, z) {
    let dx = point.x - x, dz = point.z - z
    let d = dx*dx + dz*dz
    if (d <= distance) {
      best = group
      distance = d
    }
  }
  foreach (name in groupsFor(rules, 1, kind)) {
    let pad = rules.map?.helipadAnchors?[name]
    if (pad != null) {
      compare(name, pad[0], pad[2])
      continue
    }
    let members = rules.map.bases["1"][name].members
    local x = 0.0, z = 0.0
    foreach (m in members) {
      let p = rules.map.spawnFootprints[m].pos
      compare(name, p[0], p[2])
      x += p[0]
      z += p[2]
    }
    compare(name, x / members.len(), z / members.len())
  }
  return best
}

function spawnTm(full, areaName) {
  let area = full.areas?[areaName]
  if (area == null)
    throw $"Infantry mission is missing spawn area {areaName}"
  let tm = area.tm
  let axis = tm[0]
  let len = sqrt(axis.x*axis.x + axis.z*axis.z)
  if (len < 0.001)
    throw $"Infantry spawn has no heading: {areaName}"
  tm[0] = Point3(axis.x/len, 0, axis.z/len)
  tm[1] = Point3(0, 1, 0)
  tm[2] = Point3(-axis.z/len, 0, axis.x/len)
  return tm
}

function addHuman(full, name, unit, army, areaName, bot, rules) {
  let definition = rules.infantryUnits[unit]
  if (definition.kind != "human")
    throw $"Invalid infantry starting actor {unit}"
  let actor = full.units.addNewBlock("humans")
  actor.name = name
  actor.tm = spawnTm(full, areaName)
  actor.unit_class = unit
  actor.objLayer = 0
  actor.closed_waypoints = false
  actor.isShipSpline = false
  actor.shipTurnRadius = 100.0
  actor.weapons = definition.presets[0]
  actor.bullets0 = ""
  actor.bullets1 = ""
  actor.bullets2 = ""
  actor.bullets3 = ""
  actor.bulletsCount0 = 0
  actor.bulletsCount1 = 0
  actor.bulletsCount2 = 0
  actor.bulletsCount3 = 0
  actor.crewSkillK = 1.0
  actor.applyAllMods = false
  if (bot != null) {
    actor.weapons = bot?.weapon ?? definition.presets[0]
    foreach (mod in firstEntry.humanPreset(unit, actor.weapons).mods)
      actor.addStr("modification", mod)
  }
  let props = actor.addBlock("props")
  props.army = army
  props.count = 1
  props.isDelayed = bot != null
  if (bot != null)
    props.accuracy = 0.85
  props.formation_type = "rows"
  props.formation_div = 3
  props.formation_step = Point2(2.5, 2.0)
  props.formation_noise = Point2(0.1, 0.1)
  props.uniqueName = bot != null ? identity.markerName(bot, rules) : ""
  props.attack_type = "fire_at_will"
  props.targetableByAi = true
  actor.addBlock("way")
  return actor
}

function prepareBases(full, rules) {
  // The native map exposes numeric IDs and localization names, not BLK group
  // names. Label the original individual points without changing their tags,
  // member lists or transforms. Drone/air/random marks keep their own rules.
  foreach (mark in full.triggers.init.actions % "missionMarkAsRespawnPoint") {
    let targets = mark % "target"
    if (targets.len() != 1 || (mark?.kamikazeResp ?? false))
      continue
    let army = mark?.team == "A" ? "1" : "2"
    let info = rules.map.bases[army]?[targets[0]]
    if (info == null)
      continue
    mark.loc_name = info.label
    if (info.kind == "helicopter") {
      let matrix = rules.map.helipadStands[targets[0]]
      if (full.areas?[info.members[0]] == null) {
        let tm = full.units.getBlock(0).tm
        for (local i = 0; i < 4; i++)
          tm[i] = Point3(matrix[i][0], matrix[i][1], matrix[i][2])
        let stand = full.areas.addNewBlock(info.members[0])
        stand.type = "Sphere"
        stand.tm = tm
        stand.addBlock("props")
      }
    }
    foreach (member in info.members) {
      if (full.areas?[member] == null)
        throw $"Missing infantry deployment area {member}"
    }
    if (info.kind == "human" && info.members.len() > 0) {
      // The authored area_squad origins for an entire side coincide at an
      // editor staging location. Keep the stands intact; anchor each marker
      // at the centre of its own four actual spawn areas.
      let squad = (full.units % "area_squad").findvalue(@(g) g.name == targets[0])
      if (squad != null) {
        local center = Point3(0, 0, 0)
        foreach (member in info.members)
          center += full.areas[member].tm[3]
        let tm = squad.tm
        tm[3] = center * (1.0 / info.members.len())
        squad.tm = tm
      }
    }
  }
}

function prepare(active, projectDir) {
  let dataDir = active.modeRules?.dataDir ?? "data/infantry"
  let missionFile = active.modeRules?.missionFile ?? "almassa_infdom.blk"
  let root = $"{projectDir}/{dataDir}"
  let full = DataBlock()
  if (!full.tryLoad($"{root}/{missionFile}", true))
    throw "Infantry mission file is missing"
  if (full?.mission_settings?.mission == null || full?.units == null || full?.areas == null)
    throw "Infantry mission structure is incomplete"

  // The imported 64-player template creates dummy_plane placeholders and an
  // empty deployment screen. The event supplies its own human actors instead.
  let imports = DataBlock()
  for (local i = 0; i < full.imports.blockCount(); i++) {
    let entry = full.imports.getBlock(i)
    if (entry?.file == "gamedata/missions/templates/player_unit_template_64.blk")
      continue
    let saved = imports.addNewBlock(entry.getBlockName())
    saved.setFrom(entry)
    if ((entry?.file == "gamedata/missions/cta/humans/templates/template_almassa_heli_spawns.blk"
         || entry?.file == "gamedata/missions/cta/humans/templates/template_granitograd_heli_spawns.blk"
         || entry?.file == "gamedata/missions/cta/humans/templates/template_kivu_heli_spawns.blk")
        && active.modeRules.map?.helipadTemplate != null)
      saved.file = active.modeRules.map.helipadTemplate
  }
  full.imports.setFrom(imports)

  let player = full.mission_settings.player
  player.clearData()
  player.army = 1
  player.addStr("wing", "offline_infantry_preview")
  let teamB = full.mission_settings.player_teamB
  teamB.clearData()
  teamB.army = 2

  let mission = full.mission_settings.mission
  // Apply launcher time limit and environment/weather to the actual native mission.
  if (active.modeRules?.timeLimit != null)
    mission.timeLimit = active.modeRules.timeLimit
  if (active.modeRules?.map?.environment != null)
    mission.environment = active.modeRules.map.environment
  if (active.modeRules?.map?.weather != null)
    mission.weather = active.modeRules.map.weather
  mission.name = active.modeRules?.mission ?? "almassa_infdom"
  mission.offlineInfantryBattle = active.id
  mission.locName = active.modeRules.map.locName
  mission.gt_versus = true
  mission.gt_cooperative = false
  mission.gt_mp_tickets = true
  mission.gt_mp_capture = true
  mission.allowEmptyTeams = true
  mission.enableLoneFightersMode = false
  mission.allowedUnitTypes.isHumansAllowed = true
  // WOP: fixed-wing/helis use native changeUnit and need their type allowed.
  mission.allowedUnitTypes.isAirplanesAllowed = true
  mission.allowedUnitTypes.isHelicoptersAllowed = true
  mission.country_allies = active.modeRules.side
  mission.country_axis = active.modeRules.side == "usa" ? "ussr" : "usa"
  let editSlots = mission.addBlock("editSlotbar")
  editSlots.keepOwnUnits = false
  foreach (army, lineup in active.modeRules.teamLineups) {
    let slots = editSlots.addBlock(active.modeRules.countries[army][0])
    foreach (name in lineup) {
      let slot = slots.addBlock(name)
      slot.crewSkillsPercent = 100
      slot.crewSpecialization = 2
      slot.allWeapons = true
      slot.allModifications = active.modeRules.infantryUnits[name].kind != "human"
    }
  }
  let playerCountry = active.modeRules.countries?["1"]?[0]
  let playerSlots = playerCountry != null ? editSlots?[playerCountry] : null
  if (playerSlots != null) {
    foreach (name in active.modeRules.lineup) {
      if (playerSlots?[name] != null)
        continue
      let slot = playerSlots.addBlock(name)
      slot.crewSkillsPercent = 100
      slot.crewSpecialization = 2
      slot.allWeapons = true
      slot.allModifications = active.modeRules.infantryUnits[name].kind != "human"
    }
  }
  prepareBases(full, active.modeRules)
  print($"WTOFFLINE plugin version={active.modeRules?.infantryPluginVersion ?? "?"} build={active.modeRules?.infantryPluginBuild ?? "?"} scenario={active.modeRules?.scenarioId ?? "?"}\n")
  foreach (name in active.modeRules.lineup) {
    let u = active.modeRules.infantryUnits?[name]
    if (u?.kind != "airplane")
      continue
    let presets = u?.presets ?? []
    let shown = presets.len() <= 6 ? ", ".join(presets.map(@(p) p.tostring()))
      : ", ".join(presets.slice(0, 6).map(@(p) p.tostring())) + $", ... ({presets.len()})"
    print($"WTOFFLINE diag fixed-wing name={name} uses={u?.uses ?? -1} presets=[{shown}]")
  }
  {
    let footprints = active.modeRules.map.spawnFootprints
    foreach (group, entry in active.modeRules.map.bases?["1"] ?? {}) {
      if (entry?.kind != "airplane")
        continue
      foreach (member in entry.members) {
        let area = full.areas?[member]
        if (area == null || area.tm == null)
          continue
        let center = area.tm[3]
        let previous = footprints?[member]
        footprints[member] <- {pos = [center.x, center.y, center.z],
          radiusSq = previous?.radiusSq ?? 100.0}
      }
    }
  }
  foreach (b in full.triggers.init.actions % "missionBattleArea")
    print($"WTOFFLINE diag boundary action area={b?.area} ground={b?.ground} kill={b?.killOutOfBattleArea} team={b?.team}")
  let boundaryActions = full.triggers.init.actions % "missionBattleArea"
  let boundary = boundaryActions.findvalue(@(b)
      (b?.ground ?? false) && (b?.killOutOfBattleArea ?? false)
      && (b?.team == null || b.team == "Both"))
    ?? boundaryActions.findvalue(@(b)
      ((b?.area ?? "") == "battle_area_ground" || (b?.area ?? "") == "battle_area ")
      && (b?.team == null || b.team == "Both"))
    ?? boundaryActions.findvalue(@(b)
      (b?.team == null || b.team == "Both") && full.areas?[b?.area]?.type == "Polygon")
  if (boundary == null || full.areas?[boundary.area]?.type != "Polygon")
    throw "Missing native infantry battle boundary"
  // The stock identifier includes a trailing space. A second stable name
  // references the same polygon for ECS tests, without adding a second boundary.
  full.areas.addNewBlock("infantry_play_boundary").setFrom(full.areas[boundary.area])
  foreach (b in full.triggers.init.actions % "missionBattleArea") {
    let a = full.areas?[b.area]
    print($"WTOFFLINE battle area area={b?.area} type={a?.type} blocks={a?.blockCount()}")
  }
  // WOP free-roam experiment: enlarge the native battle polygon via its
  // transform. Clamp is intentionally not applied; this is a test build.
  {
    let battleArea = full.areas[boundary.area]
    print($"WTOFFLINE battle polygon params={battleArea.paramCount()} blocks={battleArea.blockCount()}")
    for (local pi = 0; pi < battleArea.paramCount(); pi++)
      print($"WTOFFLINE polygon param {pi} {battleArea.getParamName(pi)}")
    let scale = 5.0
    let tm = battleArea.tm
    for (local i = 0; i < 3; i++)
      tm[i] = Point3(tm[i].x * scale, tm[i].y * scale, tm[i].z * scale)
    battleArea.tm = tm
    print($"WTOFFLINE battle polygon scaled tm0={tm[0]} tm3={tm[3]}")
  }
  // Experimental fixed-wing support: native air spawn target for infantry.
  {
    let tm = full.units.getBlock(0).tm
    let center = full.areas[boundary.area].tm[3]
    tm[3] = Point3(center.x, center.y + 1500.0, center.z)
    let air = full.areas.addNewBlock("player_air_spawn")
    air.type = "Sphere"
    air.tm = tm
    air.addBlock("props")
  }
  // Navigation volumes are not added to the player's selectable spawn list.
  foreach (army in [1, 2]) {
    let stand = $"player_heli_t{army}_helipad_farspawn"
    if (full.areas?[stand] != null) {
      let tm = spawnTm(full, stand)
      tm[3] = tm[3] + Point3(0, 300, 0)
      let area = full.areas.addNewBlock($"inf_heli_entry_t{army}")
      area.type = "Sphere"
      area.tm = tm
      area.addBlock("props")
    }
  }
  let canonicalZones = ["tvtower_capture_zone", "bazar_capture_zone", "palace_capture_zone"]
  local captureIndex = 0
  foreach (mark in full.triggers.init.actions % "missionMarkAsCaptureZone") {
    let source = full.areas?[mark.target]
    if (source?.tm == null)
      continue
    let names = [mark.target]
    if (captureIndex < canonicalZones.len() && canonicalZones[captureIndex] != mark.target)
      names.append(canonicalZones[captureIndex])
    captureIndex++
    let tm = spawnTm(full, mark.target)
    let center = tm[3]
    tm[3] = center + Point3(0, 300, 0)
    foreach (zone in names) {
      let air = full.areas.addNewBlock($"inf_air_{zone}")
      air.type = "Sphere"
      air.tm = tm
      air.addBlock("props")
    }
    foreach (side, x in patrolOffset(source)) {
      foreach (leg, dz in [-14.0, 14.0]) {
        tm[3] = Point3(x, center.y, center.z + dz)
        foreach (zone in names) {
          let patrol = full.areas.addNewBlock($"inf_patrol_{zone}_{side}_{leg}")
          patrol.type = "Sphere"
          patrol.tm = tm
          patrol.addBlock("props")
        }
      }
    }
  }
  // Use the map's original camera carrier for the picker. It is not a
  // playable soldier, has no squad, and does not occupy a ground spawn.
  let placeholders = DataBlock()
  if (!placeholders.tryLoad("gamedata/missions/templates/player_unit_template_64.blk", true))
    throw "Infantry deployment camera template is missing"
  let camera = (placeholders.units % "armada").findvalue(@(a) a.name == "t1_player01" && a.unit_class == "dummy_plane")
  if (camera == null)
    throw "No deployment camera in the native player template"
  let preview = full.units.addNewBlock("armada")
  preview.setFrom(camera)
  preview.name = player.wing
  preview.props.army = 1
  preview.props.aiEnabled = false
  preview.props.isImmortal = true
  preview.props.targetableByAi = false

  local ally = 0
  local enemy = 0
  foreach (team in active.botPlan.teams) {
    foreach (bot in team.players) {
      let isAlly = bot.army == 1
      addHuman(full, bot.actor, bot.unit, bot.army, botSpawnTarget(active.modeRules, bot), bot, active.modeRules)
      if (isAlly)
        ally++
      else
        enemy++
    }
  }
  log($"WTOFFLINE infantry mission prepared player={active.unit} allies={ally} enemies={enemy} level={mission.level}")
  return full
}

function entryTransform(active, target, directory) {
  let mission = DataBlock()
  if (!mission.tryLoad($"{directory}/native-infantry.blk", true)
      || mission?.mission_settings.mission.offlineInfantryBattle != active.id
      || mission?.mission_settings.player.wing != "offline_infantry_preview")
    throw "Spawn pose is not from the active infantry mission"
  return spawnTm(mission, target)
}

return {prepare, playerSpawn, botSpawnTarget, airObjective, groupsFor, groupAtMapPoint, firstEntry, entryTransform}

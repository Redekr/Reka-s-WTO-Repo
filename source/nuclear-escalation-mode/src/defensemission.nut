import "DataBlock" as DataBlock
from "dagor.math" import Point3
from "math" import sqrt
from "string" import format

function bindLocalParticipants(block, squadName, air) {
  // The original wave timer waits for an online player. In a local mission its
  // actual participants are the eight live units in the defense squad.
  if (block?.object == squadName && block?.object_type == "isOnline")
    block.object_type = "isAlive"
  for (local i = 0; i < block.blockCount(); i++)
    bindLocalParticipants(block.getBlock(i), squadName, air)
  if (air && block.getBlockName() == "actions" && block?.unitRespawn.object == "@bombers_wave_name") {
    let defend = block.addNewBlock("unitAttackTarget")
    defend.object = "offline_allied_pilots"
    defend.target = "@bombers_wave_name"
    defend.playerAttracted = false
  }
}

function prepare(active, playerWeapon, defaultWeapon) {
  let rules = active.modeRules
  let full = DataBlock()
  if (!full.tryLoad(rules.template, true))
    throw $"无法读取守卫任务 {rules.template}"
  let air = rules.group == "aviation"
  let disableSpaa = !air && (rules?.disableAiSpaa ?? false)
  let logicName = air ? "/air_survivor_pve_template.blk" : "/pve_logic_template.blk"
  local logicImport = null
  for (local i = 0; i < full.imports.blockCount(); i++) {
    let entry = full.imports.getBlock(i)
    if (entry.file.endswith(logicName))
      logicImport = entry
    else if (disableSpaa && entry.file.contains("/tank_presets/"))
      entry.addBlock("excludes").addStr("exclude", "enemy_spaa")
  }
  let logic = DataBlock()
  if (!logicImport || !logic.tryLoad(logicImport.file.tolower(), true))
    throw "无法读取守卫任务的原版单位模板"
  // Preserve the map's rank-specific wave imports and original objectives.
  // Copy the two adapted sections exactly once.
  logicImport.importUnits = false
  logicImport.importTriggers = false
  let squadName = air ? "all_players_squad" : "players_squad"
  for (local i = 0; i < logic.triggers.blockCount(); i++) {
    let source = logic.triggers.getBlock(i)
    let trigger = full.triggers.addNewBlock(source.getBlockName())
    trigger.setFrom(source)
    // Keep the wave timer's trigger target valid and suppress its SPAA respawn and hint.
    if (disableSpaa && trigger.getBlockName() == "spaa_spawn_logic")
      trigger.enemy_spaa_check_wave.actions.clearData()
    if (air && trigger.getBlockName() == "start_mission"
        && trigger?.actions.unitPutToSleep.target == squadName) {
      // The online mission sleeps dummy wings before the server replaces them.
      // The offline wings already contain the actual player's and allies' aircraft.
      trigger.actions.removeBlock("unitPutToSleep")
      let launch = trigger.actions.addNewBlock("unitSetProperties")
      launch.object = squadName
      launch.startFullSpeed = true
      launch.lockSpeed = false
    }
    bindLocalParticipants(trigger, squadName, air)
  }
  let playerName = $"{rules.playerWing}01"
  let playerSettings = full.mission_settings.player
  playerSettings.clearData()
  playerSettings.army = 1
  playerSettings.addStr("wing", playerName)
  let members = {}
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players)
      members[bot.actor] <- bot
  local placed = 0
  for (local i = 0; i < logic.units.blockCount(); i++) {
    let orig = logic.units.getBlock(i)
    let actor = full.units.addNewBlock(orig.getBlockName())
    actor.setFrom(orig)
    let name = actor?.name ?? ""
    if (name == squadName && actor.getBlockName() == "squad") {
      let props = actor.props
      while (props.paramExists("squad_members"))
        props.removeParam("squad_members")
      props.addStr("squad_members", playerName)
      foreach (team in active.botPlan.teams)
        foreach (bot in team.players)
          props.addStr("squad_members", bot.actor)
      continue
    }
    let isPlayer = name == playerName
    let bot = members?[name]
    if (!isPlayer && bot == null) {
      if (name.startswith(rules.playerWing) && (actor?.unit_class == "aaa_dummy" || actor?.unit_class == "dummy_plane"))
        actor.props.isDelayed = true
      continue
    }
    let slot = name.slice(rules.playerWing.len()).tointeger() - 1
    let areaName = air ? "t1_air_spawn" : format("spawnpoint%02d", slot + 1)
    let start = full.areas?[areaName]
    if (start == null)
      throw $"守卫任务缺少出生点 {areaName}"
    let areaTm = start.tm
    let forward = areaTm[0]
    let length = sqrt(forward.x * forward.x + forward.z * forward.z)
    if (length < 0.001)
      throw $"守卫任务出生点没有朝向 {areaName}"
    let tm = actor.tm
    tm[0] = Point3(forward.x / length, 0, forward.z / length)
    tm[1] = Point3(0, 1, 0)
    tm[2] = Point3(-forward.z / length, 0, forward.x / length)
    tm[3] = air ? areaTm[3] + tm[2] * ((slot % 4) * 90.0) - tm[0] * ((slot / 4) * 120.0) : areaTm[3]
    actor.tm = tm
    actor.unit_class = isPlayer ? active.unit : bot.unit
    actor.weapons = isPlayer ? playerWeapon : defaultWeapon(bot.unit)
    actor.props.army = 1
    actor.props.count = 1
    actor.props.isDelayed = false
    if (!isPlayer) {
      actor.props.skill = bot.skill
      actor.props.uniqueName = require("%scripts/offline/botidentity.nut").markerName(bot, rules)
      actor.applyAllMods = true
    }
    placed++
  }
  if (placed != 1 + members.len())
    throw "守卫任务未能放置全部小队成员"
  if (air) {
    let pilots = full.units.addNewBlock("squad")
    pilots.name = "offline_allied_pilots"
    let props = pilots.addBlock("props")
    foreach (id, _ in members)
      props.addStr("squad_members", id)
  }
  let mission = full.mission_settings.mission
  mission.name = rules.mission
  mission.gt_cooperative = true
  mission.gt_versus = false
  mission.addBlock("ranks").max = rules.sessionEconomicRank
  return full
}

return { prepare }

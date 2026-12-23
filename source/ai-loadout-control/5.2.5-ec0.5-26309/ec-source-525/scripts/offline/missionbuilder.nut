import "DataBlock" as DataBlock
from "dagor.math" import Point2, Point3
from "%scripts/offline/blkgetters.nut" import get_wpcost_blk
from "%globalScripts/logs.nut" import log
from "%scripts/dagui_library.nut" import getAircraftByName
from "unitCalculcation" import get_aircraft_fuel_consumption, get_aircraft_max_fuel

function copyBlock(block) {
  let owned = DataBlock()
  owned.setFrom(block)
  return owned
}

function hasDynamicBattleRating(unitName) {
  let unit = getAircraftByName(unitName)
  return unit != null && require("%scripts/unit/unitMrankSelectionState.nut").hasAnyAddMrankMod(unit)
}

function botWeapon(name) {
  let weapons = get_wpcost_blk()?[name].weapons
  let unit = hasDynamicBattleRating(name) ? getAircraftByName(name) : null
  let getRequirement = require("%scripts/weaponry/weaponryInfo.nut").getPresetMrankRequirement
  local result = ""
  local best = -1.0
  for (local i = 0; i < (weapons?.blockCount() ?? 0); i++) {
    let weapon = weapons.getBlock(i)
    let preset = weapon.getBlockName()
    if (preset == "custom_presets" || preset.startswith("weapons_")
        || (weapon?.isWeaponForCustomSlot ?? false) || (weapon?.hideInGui ?? false)
        || weapon?.GameModeRestrictions != null || (weapon?.totalNuclearYield ?? 0.0) > 0.0
        || (unit != null && getRequirement(unit, preset) > 0))
      continue
    // Prefer native air-to-air presets in air combat, including actual radar missiles.
    let score = (weapon?.aamGuidanceType != null ? 100.0 : 0.0)
      + (weapon?.mass_per_sec ?? 0.0) - (weapon?.totalBombRocketMass ?? 0.0) * 0.001
    if (score > best) {
      best = score
      result = preset
    }
  }
  return result
}

function botLoadout(bot) {
  local weapon = bot?.weapon ?? botWeapon(bot.unit)
  local mounts = bot?.customMounts ?? []
  if (bot?.airAi != null && bot?.airFuel != null) {
    // Same native max-fuel / full-modification consumption as the fuel slider.
    let difficulty = bot.airAi?.fuelDifficulty ?? "realistic"
    let consumption = get_aircraft_fuel_consumption(bot.unit, difficulty, true)
    let fullMinutes = consumption > 0.0 ? 60.0 * get_aircraft_max_fuel(bot.unit) / consumption : null
    if (fullMinutes != null && fullMinutes < 20.0) {
      weapon = bot.airFuel.weapon
      mounts = bot.airFuel.customMounts
      log($"WTOFFLINE air fuel tanks actor={bot.actor} unit={bot.unit} fullInternalMinutes={fullMinutes} tanks={bot.airFuel.tankCount} weapon={weapon}")
    }
  }
  // Use the original repeated Weapon{slot,preset} schema and character cache.
  // A mission-action custom_weapons child is not consumed by native changeUnit.
  let definition = DataBlock()
  definition["name"] = ""
  foreach (mount in mounts) {
    let entry = definition.addNewBlock("Weapon")
    entry.slot = mount.slot
    entry.preset = mount.preset
  }
  let unit = hasDynamicBattleRating(bot.unit) ? getAircraftByName(bot.unit) : null
  let getRequirement = require("%scripts/weaponry/weaponryInfo.nut").getPresetMrankRequirement
  if (unit != null && getRequirement(unit, weapon, definition) > 0)
    return botWeapon(bot.unit)
  if (mounts.len() > 0)
    require("%scripts/offline/loadouts.nut").applyBotCustom(bot.unit, weapon, definition)
  return weapon
}

function sourceTm(sources, name) {
  return (sources?[name] ?? sources[$"{name}_0"]).data.tm
}

function configureAirStart(full, active) {
  let mode = active.modeRules
  if (mode.id != "offline_aviation_realistic")
    return
  let actions = full.triggers.battle_start.actions
  let ecInit = full.triggers?.flt_parts_init.actions
  let airRegion = ecInit == null ? null : (ecInit % "missionBattleArea")
    .findvalue(@(area) (area?.airMapArea ?? false) && full.areas?[area?.area ?? ""] != null)
  if (airRegion != null) {
    // Refresh the native extent and grid without overriding the EC boundary flags.
    actions.addNewBlock("missionBattleArea").setFrom(airRegion)
  }
  else {
    let viewport = actions.addNewBlock("tacticalMapControl")
    viewport.follow_player = false
    viewport.use_scale = false
    actions.addNewBlock("tacticalMapForceZoom").zoom = 1.0
  }
  let variables = full.addBlock("variables")
  variables.offline_teams_released = false
  if (mode.era == "modern")
    return
  foreach (team in active.botPlan.teams) {
    let field = mode.map?.airfields?[team.army == 1 ? "t1" : "t2"]?[0]
    let fighters = team.players.filter(@(b) require("%scripts/offline/profile.nut").getUnitClass(b.unit) == "exp_fighter")
    if (field?.name == null || fighters.len() == 0)
      continue
    let group = full.units.addNewBlock("squad")
    group.name = $"runway_fighters_{team.name}"
    group.tm = full.areas.battle_center.tm
    let members = group.addBlock("props")
    foreach (bot in fighters)
      members.addStr("squad_members", bot.actor)
    let trigger = full.triggers.addNewBlock($"stage_{group.name}")
    trigger.is_enabled = true
    let props = trigger.addBlock("props")
    props.actionsType = "PERFORM_ONE_BY_ONE"
    props.conditionsType = "ALL"
    props.enableAfterComplete = false
    trigger.addBlock("events").addBlock("periodicEvent").time = 0.25
    let conditions = trigger.addBlock("conditions")
    foreach (name, value in {offline_teams_released = true, force_air_spawn = false}) {
      let condition = conditions.addNewBlock("varCompareBool")
      condition.var_value = name
      condition.value = value
      condition.comparasion_func = "equal"
    }
    let commands = trigger.addBlock("actions")
    let park = commands.addNewBlock("spawnOnAirfield")
    park.objects = group.name
    park.runwayName = field.name
    park.takeoffInterval = 2.0
    let takeoff = commands.addNewBlock("unitSetProperties")
    takeoff.object = group.name
    takeoff.enginesEnabled = true
    takeoff.stayOnGround = false
    takeoff.takeoffPermission = true
  }
}

function fullMods(unit, baseRating = false) {
  let result = []
  let aircraft = baseRating ? getAircraftByName(unit) : null
  let restricted = aircraft?.getModifications().filter(@(mod) mod.addMrank > 0).map(@(mod) mod.name) ?? []
  let definitions = get_wpcost_blk()?[unit].modifications
  for (local i = 0; i < (definitions?.blockCount() ?? 0); i++) {
    let item = definitions.getBlock(i)
    if ((item?.tier ?? 0) > 0 && !(item?.isExtra ?? false) && !restricted.contains(item.getBlockName()))
      result.append(item.getBlockName())
  }
  return result
}

function botFlightActions(bot, flightTarget, group, groundCas = false) {
  let actions = DataBlock()
  let role = bot?.selectedRole ?? "cas"
  let nuclear = role == "nuclear"
  let naval = group == "aviation" && (bot?.navalAir ?? false)
  let defense = ["air_defense", "nuclear_escort", "nuclear_intercept"].contains(role)
  if (groundCas && !nuclear) {
    actions.offlineCasRunway = require("%scripts/offline/worldbuilder.nut").botReturnRunway(bot) ?? ""
    actions.offlineCasBomber = get_wpcost_blk()?[bot.unit].unitClass == "exp_bomber"
    actions.offlineCasEra = bot?.era == "modern" ? 3 : bot?.era == "near_modern" ? 2 : bot?.era == "coldwar" ? 1 : 0
  }
  let properties = actions.addNewBlock("unitSetProperties")
  properties.object = bot.actor
  properties.aiEnabled = true
  properties.checkVisibilityTarget = true
  properties.avoidFriendlyFire = true
  properties.useSearchRadar = !nuclear
  properties.useAuxWeapon = true
  properties.enemyFireEvasion = "always"
  properties.targetAir = naval || (!nuclear && !(actions?.offlineCasBomber ?? false))
  properties.targetGnd = !defense && !nuclear
  properties.attack_type = nuclear ? "hold_fire" : "fire_at_will"
  if (["aviation", "helicopters"].contains(group)) {
    // Original unitSetProperties flight-state fields (Honolulu testflight and
    // Britain BFDN takeoff). Do not carry a ground actor's movement restrictions.
    properties.enginesEnabled = true
    properties.takeoffPermission = true
    properties.stayOnGround = false
    properties.cannotMove = false
    properties.lockSpeed = false
    if (naval || (group == "aviation" && bot?.airAi.fuelDifficulty == "arcade"))
      properties.startFullSpeed = true
    if (!nuclear && (!groundCas || group != "helicopters"))
      properties.throttle = 110.0
  }
  // These are native flight tasks. The caller runs them only after changeUnit's
  // initialized replacement has been placed; no ground MoveSys command is used.
  let move = actions.addNewBlock("unitMoveTo")
  move.object = bot.actor
  move.target = flightTarget
  move.move_type = "move"
  move.follow_target = false
  move.shouldKeepFormation = false
  move.fastClimb = false
  move.destTimeMode = false
  move.afterburner = group == "aviation"
  if (naval) {
    // Native visibility/target selection only. This squad is already built
    // by configure() for both armies, including the human on the allied side.
    let attack = actions.addNewBlock("unitAttackTarget")
    attack.object = bot.actor
    attack.target = bot.army == 1 ? "bot_air_targets_enemy" : "bot_air_targets_ally"
    attack.playerAttracted = false
    attack.resetObjectToFollow = true
    attack.targetDistMax = 40000.0
    log($"WTOFFLINE naval AI flight actor={bot.actor} unit={bot.unit} life={bot.lifeIndex} role={role} objective={flightTarget} targets={attack.target}")
  }
  // Do not impose a sea-level 350..500m band on mountainous ground maps.
  // The native terrain controller establishes the actual AGL corridor after
  // departure; target coordinates already contain the selected map's height.
  // Ordinary GroundRB aircraft acquire actual current entities after departure.
  // A mission-start squad can retain the old ground members after changeUnit;
  // keeping its follow target sends interceptors to that squad's spawn pivot.
  // Leave the native attack task last: a subsequent attack_type property can
  // replace the pilot's explicit attack mode with free-fire patrol behavior.
  return actions
}

// Naval EC reinforcement route. It mirrors the first-life ship properties and
// move order; the native respawn bridge executes it after the replacement is
// alive. `target` is an original mission port area (or battle_center fallback).
function botNavalActions(bot, target) {
  let actions = DataBlock()
  let properties = actions.addNewBlock("unitSetProperties")
  properties.object = bot.actor
  properties.aiEnabled = true
  properties.checkVisibilityTarget = true
  properties.targetAir = true
  properties.targetGnd = true
  properties.attack_type = "fire_at_will"
  properties.avoidFriendlyFire = true
  properties.avoidObstacles = true
  properties.advancedCollisionAvoidance = true
  properties.ignoreCollisions = false
  properties.movementTraceRI = true
  properties.lockSpeed = false
  // Same local policy speed as the first-life ship setup (30 km/h).
  properties.speed = 30.0
  let world = require("%scripts/offline/worldbuilder.nut")
  let route = world.botNavalRoute(bot, target)
  if (route != "") {
    let move = actions.addNewBlock("unitSetRoute")
    move.object = bot.actor
    move.route = route
    move.pos = $"{route}_start"
    move.teleportToStart = false
    move.object_var_name = ""
    move.object_var_comp_op = "equal"
  }
  else {
    let move = actions.addNewBlock("unitMoveTo")
    move.object = bot.actor
    move.target = target
    move.shouldKeepFormation = false
  }
  return actions
}

function botNuclearResponseActions(bot, friendlyActor, enemyActor) {
  let actions = DataBlock()
  if (enemyActor == null && friendlyActor == null)
    return actions
  let properties = actions.addNewBlock("unitSetProperties")
  properties.object = bot.actor
  properties.aiEnabled = true
  properties.checkVisibilityTarget = true
  properties.avoidFriendlyFire = true
  properties.useSearchRadar = true
  properties.targetAir = true
  properties.targetGnd = false
  properties.attack_type = "fire_at_will"
  // Original Guam escort task follows the actual bomber actor; neither this
  // task nor the interceptor teleports or supplies hidden target coordinates.
  let move = actions.addNewBlock("unitMoveTo")
  move.object = bot.actor
  move.target = enemyActor ?? friendlyActor
  move.follow_target = true
  move.shouldKeepFormation = enemyActor == null
  move.fastClimb = false
  move.destTimeMode = false
  let attack = actions.addNewBlock("unitAttackTarget")
  attack.object = bot.actor
  attack.target = enemyActor ?? (bot.army == 1 ? "bot_air_targets_enemy" : "bot_air_targets_ally")
  attack.playerAttracted = false
  return actions
}

function configureNavalAirStart(full, actions, actor, bot) {
  let world = require("%scripts/offline/worldbuilder.nut")
  let spawn = world.botSpawnTarget(bot, "aviation")
  let goal = world.botFlightTarget(bot, "aviation")
  actor.tm = full.areas[spawn].tm
  actor.dontOverrideHeight = true
  let plane = actor.props.addBlock("plane")
  plane.wing_formation = "Diamond"
  plane.row_distances = 3.0
  plane.col_distances = 3.0
  plane.super_formation = "Diamond"
  plane.super_row_distances = 1.5
  plane.super_col_distances = 1.5
  plane.ai_skill = "NORMAL"
  plane.task = "FLY_WAYPOINT"
  // Fleet releaseTeams wakes actors without the Air-RB radar-height pass.
  // Place this first wing once at mission start, before ordering it to fly.
  // Leave bot_spawn_<actor> at sea level for later ship changeUnit requests.
  let placeWing = actions.addNewBlock("unitRespawn")
  placeWing.object = bot.actor
  placeWing.target = spawn
  placeWing.delay = 0.0
  placeWing.needStopOnRespawn = false
  let flight = botFlightActions(bot, goal, "aviation")
  for (local i = 0; i < flight.blockCount(); i++) {
    let action = flight.getBlock(i)
    actions.addNewBlock(action.getBlockName()).setFrom(action)
  }
  log($"WTOFFLINE naval AI start actor={bot.actor} unit={bot.unit} spawn={spawn} position={actor.tm[3]} goal={goal}")
}

function configure(full, active) {
  let mode = active.modeRules
  let sources = {}
  for (local i = 0; i < full.units.blockCount(); i++) {
    let block = full.units.getBlock(i)
    sources[block.name] <- {kind = block.getBlockName(), data = copyBlock(block)}
  }
  let player = sources.player
  full.units.clearData()
  let fleetPilot = mode.group == "fleet" && mode?.navalPlayerAir == true && mode?.map != null
    && require("%scripts/offline/profile.nut").getUnitGroup(player.data.unit_class) == "aviation"
  let localActor = full.units.addBlock(fleetPilot ? "armada" : player.kind)
  localActor.setFrom(player.data)
  if (fleetPilot) {
    // Keep player.data.tm on the water: player_spawn below is a ship fallback.
    localActor.tm = require("%scripts/offline/worldbuilder.nut").navalPlayerTm(full, mode.map)
    localActor.dontOverrideHeight = true
    let pilot = localActor.props.addBlock("plane")
    pilot.wing_formation = "Diamond"
    pilot.row_distances = 3.0
    pilot.col_distances = 3.0
    pilot.super_formation = "Diamond"
    pilot.super_row_distances = 1.5
    pilot.super_col_distances = 1.5
    pilot.ai_skill = "NORMAL"
    pilot.task = "FLY_WAYPOINT"
    log($"WTOFFLINE naval player armada unit={localActor.unit_class} position={localActor.tm[3]}")
  }
  let playerSpawn = full.areas.addBlock("player_spawn")
  playerSpawn.type = "Sphere"
  playerSpawn.tm = player.data.tm
  playerSpawn.addBlock("props")
  let actions = full.triggers.battle_start.actions
  foreach (key in ["unitSetProperties", "unitSetRoute", "unitAttackTarget", "unitMoveTo"])
    while (actions?[key] != null)
      actions.removeBlock(key)
  foreach (team in active.botPlan.teams) {
    foreach (index, bot in team.players) {
      let source = sources?[team.name == "enemy" ? "enemy_0" : "ally_0"] ?? sources[team.name]
      let navalFirst = mode.group == "fleet" && (bot?.navalAir ?? false)
        && (bot?.navalAirStart ?? false) && (bot?.lifeIndex ?? 0) == 0 && bot?.lanMemberId == null
      let actor = full.units.addNewBlock(navalFirst ? "armada" : source.kind)
      actor.setFrom(source.data)
      if (mode?.navalEC ?? false)
        actor.props.army = team.army == 1 ? mode.navalECArmy : 3 - mode.navalECArmy
      actor.name = bot.actor
      // A remote member can enter in an aircraft. The army template is a tank
      // block. Keep its valid dormant vehicle until the first airborne pose.
      let airbornePeer = mode.group == "army" && bot?.lanInitialGroup != null && bot.lanInitialGroup != "army"
      let actorUnit = airbornePeer ? source.data.unit_class : bot.unit
      actor.unit_class = actorUnit
      if (!airbornePeer)
        actor.weapons = botLoadout(bot)
      let baseRating = hasDynamicBattleRating(actorUnit)
      actor.applyAllMods = !baseRating
      if (mode.group == "army")
        require("%scripts/offline/botammo.nut").apply(actor, actorUnit,
          require("%scripts/offline/profile.nut").getUnitClass(actorUnit) == "exp_tank_destroyer")
      foreach (modification in fullMods(actorUnit, baseRating))
        actor.addStr("modification", modification)
      actor.props.count = 1
      if (mode.group == "army")
        require("%scripts/customization/skins.nut").applyGroundBattleSkin(actor, actorUnit, mode?.map.level, true)
      actor.props.skill = bot.antiAir && mode?.matchServer != "SA" ? 1 : bot.skill
      // Air RB/custom does not set backend deploymentPending, so these AI were
      // created live at (0,0,0) and native RespawnAction never materialized
      // them. Keep the first armada delayed until releaseTeams places each
      // actor at bot_spawn_<actor>.
      actor.props.isDelayed = (active?.deploymentPending ?? false)
        || mode.id == "offline_aviation_realistic"
      // Keep the native actor respawn counter unlimited for custom -2 matches;
      // the default actor limit is otherwise reached after the second sortie.
      actor.props.maxRespawns = -2
      actor.props.avoidObstacles = true
      actor.props.advancedCollisionAvoidance = mode.group != "army"
      actor.props.ignoreCollisions = false
      actor.props.moveSysTraceRI = true
      let ordinaryGround = mode.id == "offline_army_realistic" && active?.botPlan.rosterPolicy == "ground-roster-v1" && bot?.taskRoster != null
      // Keep the native weapon/target solver alive for every ground actor.
      // forcePlayerPhysics drives the tank correctly but leaves the historical
      // AI unable to shoot; respawn must use the same value.
      if (mode.group == "army")
        actor.props.forcePlayerPhysics = false
      if (navalFirst || mode.id == "offline_aviation_realistic") {
        actor.props.altLimit = 20000.0
        // The native groundAhead reaction and the role's terrain controller
        // must use the same floor. A universal 350m floor fights 20-100m flight.
        actor.props.minimum_distance_to_earth = (bot?.airAi.clearance ?? 350.0).tofloat()
        for (local slot = 0; slot < 4; slot++)
          actor.setInt($"bulletsCount{slot}", 1000)
      }
      actor.props.uniqueName = require("%scripts/offline/botidentity.nut").markerName(bot, mode)
      let hideEnemyIndication = (mode.id == "offline_army_realistic" && team.army == 2)
        || (mode.group == "fleet" && team.army == 2
            && require("%scripts/offline/profile.nut").getUnitGroup(bot.unit) == "aviation")
      if (hideEnemyIndication) {
        actor.props.shouldDrawSmallIndForMissTarget = false
        let indication = actions.addNewBlock("unitSetIndication")
        indication.target = bot.actor
        indication.set = false
      }
      if (navalFirst || bot?.airAi != null)
        require("%scripts/offline/botcountermeasures.nut").apply(actor, bot.unit)
      actor.crewSkillK = 1.0
      let tm = actor.tm
      if (bot?.spawnTm != null)
        for (local axis = 0; axis < 4; axis++)
          tm[axis] = Point3(bot.spawnTm[axis][0], bot.spawnTm[axis][1], bot.spawnTm[axis][2])
      actor.tm = tm
      let spawnArea = full.areas.addNewBlock($"bot_spawn_{bot.actor}")
      spawnArea.type = "Sphere"
      spawnArea.tm = tm
      spawnArea.addBlock("props")
      // Every fleet slot may become an aircraft on a later life, including
      // a ship-first slot. Keep its per-actor formation area available.
      if (mode.group == "fleet")
        require("%scripts/offline/worldbuilder.nut").prepareNavalFlight(full, bot, index, tm[3])
      if (navalFirst) {
        configureNavalAirStart(full, actions, actor, bot)
        // Do not append the ship speed or a sea-level battle_center order.
        continue
      }
      let properties = actions.addNewBlock("unitSetProperties")
      properties.object = bot.actor
      let remote = bot?.lanMemberId != null
      properties.aiEnabled = !remote
      if (remote) {
        properties.cannotMove = true
        properties.attack_type = "dont_aim"
      }
      properties.checkVisibilityTarget = true
      properties.targetAir = true
      properties.targetGnd = true
      // Arcade tank AI is owned by the native pilot (the custom ground
      // controller is only enabled for offline_army_realistic). Without an
      // explicit attack type the native pilot only drives and never opens fire.
      if (bot?.airAi == null)
        properties.attack_type = "fire_at_will"
      if (hideEnemyIndication)
        properties.shouldDrawSmallIndForMissTarget = false
      properties.avoidFriendlyFire = true
      properties.avoidObstacles = true
      properties.advancedCollisionAvoidance = mode.group != "army"
      properties.ignoreCollisions = false
      // unitSetProperties uses a different name from actor.props.
      properties.movementTraceRI = true
      properties.lockSpeed = false
      // A universal 250km/h command makes heavily loaded modern aircraft stall.
      // Leave Air RB speed selection to the native pilot and real flight model.
      if (!ordinaryGround && bot?.airAi == null && mode.id != "offline_aviation_realistic")
        properties.speed = mode.group == "army" ? 70.0 : mode.group == "fleet" ? 30.0 : 250.0
      properties.accuracy = mode?.matchServer == "SA" ? 0.95
        : bot.antiAir ? 0.45 : bot.persona == "veteran" ? 0.95 : bot.persona == "premium" ? 0.6 : 0.85
      if (bot.antiAir)
        properties.effShootingRate = 0.45
      if (bot?.airAi != null) {
        // The native air participant system owns the pilot, but it still needs
        // the radar switch and an initial move/attack task. 4.10.7 + GUI 1.3.0
        // got these through the old mode.group branch; the airAi branch must
        // supply them itself.
        properties.accuracy = bot.airAi.accuracy
        properties.targetAir = true
        properties.targetGnd = false
        properties.startFullSpeed = true
        properties.useAuxWeapon = true
        properties.useSearchRadar = true
        properties.enemyFireEvasion = "always"
        properties.attack_type = "fire_at_will"
        let airTargets = bot.army == 1 ? "bot_air_targets_enemy" : "bot_air_targets_ally"
        let move = actions.addNewBlock("unitMoveTo")
        move.object = bot.actor
        move.target = "battle_center"
        move.shouldKeepFormation = false
        let attack = actions.addNewBlock("unitAttackTarget")
        attack.object = bot.actor
        attack.target = airTargets
        attack.playerAttracted = false
        attack.resetObjectToFollow = true
        attack.targetDistMax = 40000.0
      }
      else if (mode.group == "army" && !bot.antiAir) {
        let original = full.wayPoints?[$"route_{team.name}_{bot.routeIndex}"]
        if (original != null) {
          let routeName = $"route_{bot.actor}_individual"
          let route = full.wayPoints.addBlock(routeName)
          route.setFrom(original)
          route.way.getBlock(0).tm = tm
          for (local j = 1; j < route.way.blockCount(); j++) {
            let point = route.way.getBlock(j)
            let pointTm = point.tm
            let at = pointTm[3]
            // Native movement avoids obstacles; arbitrary offsets enter buildings.
            pointTm[3] = at
            point.tm = pointTm
            if (!ordinaryGround)
              point.props.speed = 70.0
          }
          // Ground navigation is owned by the objective controller. Running a
          // mission route at the same time keeps restoring its next waypoint
          // while the controller is trying to leave spawn or avoid an obstacle.
        }
        // Arcade has no ground objective controller. Give the native pilot both
        // a move order and a native attack target. Never inject this task into
        // the ordinary-ground controller path: that combination deadlocked the
        // native AI watchdog in 1.5.13.
        if (!ordinaryGround) {
          let groundTargets = bot.army == 1 ? "bot_air_targets_enemy" : "bot_air_targets_ally"
          let attack = actions.addNewBlock("unitAttackTarget")
          attack.object = bot.actor
          attack.target = groundTargets
          attack.playerAttracted = false
          attack.resetObjectToFollow = true
          attack.targetDistMax = 40000.0
          let move = actions.addNewBlock("unitMoveTo")
          move.object = bot.actor
          move.target = "battle_center"
          move.shouldKeepFormation = false
        }
        log($"WTOFFLINE ground setup actor={bot.actor} ordinary={ordinaryGround} task={bot?.taskRoster != null} roster={active?.botPlan.rosterPolicy ?? "none"} mode={mode.id} attack={!ordinaryGround} move={!ordinaryGround} forcePlayerPhysics={actor.props?.forcePlayerPhysics ?? false}")
      }
      else if (mode.group != "army") {
        let world = require("%scripts/offline/worldbuilder.nut")
        let ecFleet = mode?.navalEC && mode.group == "fleet"
        let routeTarget = ecFleet ? world.botNavalTarget(active, bot) : "battle_center"
        let route = ecFleet ? world.botNavalRoute(bot, routeTarget) : ""
        let useRoute = ecFleet && route != "" && full.wayPoints?[route] != null
        if (useRoute) {
          let move = actions.addNewBlock("unitSetRoute")
          move.object = bot.actor
          move.route = route
          move.pos = $"{route}_start"
          move.teleportToStart = false
          move.object_var_name = ""
          move.object_var_comp_op = "equal"
        }
        else {
          let move = actions.addNewBlock("unitMoveTo")
          move.object = bot.actor
          move.target = routeTarget
          move.shouldKeepFormation = false
        }
        if (ecFleet) {
          let routeLog = useRoute ? route : "none"
          log($"WTOFFLINE NavalEC AI initial route actor={bot.actor} life={bot.lifeIndex} target={routeTarget} route={routeLog}")
        }
      }
      log($"WTOFFLINE matched AI actor={bot.actor} country={bot.country} unit={bot.unit} persona={bot.persona} tactic={bot.tactic} airRole={bot?.airAi.role ?? "none"} airEra={bot?.airAi.era ?? "none"} weapon={actor.weapons} spawn={bot?.spawnArea ?? "template"} pos={tm[3]}")
    }
    // Native original victory and target actions can still refer to the whole side.
    let squad = full.units.addNewBlock("squad")
    squad.name = team.name
    squad.tm = sourceTm(sources, team.name)
    let members = squad.addBlock("props")
    foreach (bot in team.players)
      members.addStr("squad_members", bot.actor)
    // An air target task names the opposing side, including its local player.
    // Native visibility and targetAir/targetGnd choose an actual visible unit;
    // the GUI never supplies an opponent's live coordinates or a player lock.
    let airTargets = full.units.addNewBlock("squad")
    airTargets.name = $"bot_air_targets_{team.name}"
    airTargets.tm = sourceTm(sources, team.name)
    let targets = airTargets.addBlock("props")
    foreach (bot in team.players)
      targets.addStr("squad_members", bot.actor)
    if (team.army == 1)
      targets.addStr("squad_members", "player")
    if (mode.group == "aviation" && mode?.map != null) {
      // Original objective triggers name the multiplayer roster squads.
      // Bind those names to the actual offline roster, excluding background AI.
      let nativeRoster = full.units.addNewBlock("squad")
      nativeRoster.setFrom(airTargets)
      nativeRoster.name = $"t{team.army}_players_squad"
    }
  }
  local count = 0
  local playerCount = 0
  for (local i = 0; i < full.units.blockCount(); i++) {
    let actor = full.units.getBlock(i)
    if (actor.getBlockName() == "squad")
      continue
    count += actor?.props.count ?? 0
    if (actor?.name == "player")
      playerCount++
  }
  if (count != active.participantCount || playerCount != 1)
    throw $"生成的载具数量不正确：{count}/{active.participantCount}, player={playerCount}"
  log($"WTOFFLINE mission roster built actual={count} expected={active.participantCount} player={playerCount}")
  if (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false)
    foreach (team in active.botPlan.teams) {
      let target = full.units.addNewBlock("structures")
      target.name = $"bot_nuclear_target_{team.name}"
      target.tm = full.areas.battle_center.tm
      target.unit_class = "dummy_bombtarget"
      target.weapons = ""
      let props = target.addBlock("props")
      props.army = team.army
      props.count = 1
      props.formation_type = "rows"
      target.addBlock("way")
      // Indication toggles a forced/blinking marker, not the normal friendly
      // map icon. Original unitSetStealth hides only these auxiliary targets.
      let hide = actions.addNewBlock("unitSetStealth")
      hide.target = target.name
      hide.set = true
      hide.radius = 0.0
    }
  let mission = full.mission_settings.mission
  if (mode?.map == null)
    mission.timeLimit = mode.timeLimit
  mission.isLimitedFuel = mode.difficulty == "realistic"
  mission.isLimitedAmmo = mode.difficulty == "realistic"
  // A legacy skirmish group condition must not declare a wave victory before
  // this roster's unused vehicles are exhausted. The local director ends it.
  if (full.triggers?.victory != null)
    full.triggers.victory.is_enabled = false
}

return {configure, configureAirStart, botWeapon, botLoadout, fullMods, hasDynamicBattleRating, botFlightActions, botNavalActions, botNuclearResponseActions}

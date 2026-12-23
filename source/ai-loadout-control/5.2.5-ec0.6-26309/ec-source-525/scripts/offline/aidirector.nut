from "gameplayBinding" import isInFlight
from "%scripts/offline/playersession.nut" import getDirectory
import "%sqstd/ecs.nut" as ecs
import "DataBlock" as DataBlock
from "dagor.workcycle" import setTimeout
from "dagor.system" import get_arg_value_by_name
from "mission" import get_local_mplayer, get_mission_time
from "guiMission" import get_mp_tbl_teams
from "guiTacticalMap" import mapPosToWorldPos
from "dagor.math" import Point2
from "hudMessages" import HUD_MSG_OBJECTIVE
from "dagor.localize" import loc
from "math" import fabs, max, min
from "%globalScripts/logs.nut" import log
from "%globalScripts/missionTeamScores.nut" import ticketsTeamA, ticketsTeamB
from "%scripts/offline/squads.nut" import isLocalSquadmate
from "%scripts/offline/partyformation.nut" import groundTactic
// Ordinary Ground RB spawn requests
let useGroundSpawnAdmission = require("%scripts/offline/ground_spawn_scope.nut")
let profile = require("%scripts/offline/profile.nut")
let splitSamModels = profile.getLinkedUnits()
let builder = require("%scripts/offline/missionbuilder.nut")
let airParticipants = require("%scripts/offline/airparticipants.nut")
let worldBuilder = require("%scripts/offline/worldbuilder.nut")
let nuclearCinematic = require("%scripts/offline/nuclearcinematic.nut")
local endedBattle = null
local eliminationBattle = null
local eliminationRows = null
local playerHasRespawn = false
local nextTicketBleed = 0.0
let exhaustedTeams = {}
local identityBattle = null
local identityCursor = 0
// Native actors can disappear after a limited number of sorties without a
// death row reaching the GUI.  Track the last life we actually saw alive so a
// missing actor can be converted into one explicit next-life request.
local watchBattle = null
let watchSeenLife = {}
let watchSeenAt = {}
let watchLife2At = {}
let life2Requested = {}
// One confirmed death/advance per bot life. Native duplicate death rows used to
// issue several changeUnit calls for the same life, leaking native resources.
let handledLife = {}
let groundInactive = {}
let life2MissingSince = {}

function updateElimination(nativeRows, hasRespawn) {
  let id = profile.getProfile()?.activeBattle.id
  if (eliminationBattle != id) {
    eliminationBattle = id
    exhaustedTeams.clear()
    nextTicketBleed = 0.0
  }
  eliminationRows = nativeRows
  playerHasRespawn = hasRespawn
}

function bleedExhaustedTeams(active) {
  if (eliminationBattle != active.id || eliminationRows == null
      || (active?.deploymentPending ?? true) || endedBattle == active.id)
    return
  let air = active.modeRules?.eventId == null
    && ["offline_aviation_arcade", "offline_aviation_realistic"].contains(active.modeRules.id)
  let now = get_mission_time()
  // Air teams start the first debit as soon as their last sortie is exhausted.
  // Keep the established scheduler for other game modes.
  if (!air && now < nextTicketBleed)
    return
  if (!air)
    nextTicketBleed = now + 1.0
  let tickets = air ? null : get_mp_tbl_teams()
  foreach (side in active.botPlan.teams) {
    if (active?.customRoom != null && active?.modeRules?.customSettings?.allowEmptyTeams && side.players.len() == 0 && side.army == 2)
      continue
    // A pending next sortie is not an eliminated player. Conversely a real
    // living actor wins over a stale profile departure flag.
    let oneLife = active?.modeRules.maxLives == 1
    let anyBot = side.players.findvalue(function(bot) {
      let actual = eliminationRows.findvalue(@(row) !row.isLocal
        && row.actorName == bot.actor && row.aircraftName == bot.unit)
      if (actual != null && !actual.isDead && !actual.isDelayed && !(actual?.readyToDie ?? false))
        return true
      // Air exitAt delays the scoreboard departure display. It is assigned
      // only after the backend has found no legal next sortie.
      if (!air && (bot?.exitAt ?? 0) > now)
        return true
      if (oneLife && ((!air && actual?.readyToDie == true)
          || (actual?.isDead == true && actual.deaths > 0)))
        return false
      return !(bot?.departed ?? false)
    }) != null
    let alivePlayer = side.army == 1 && (playerHasRespawn || eliminationRows.findvalue(@(row)
      row.isLocal && !row.isDead && !row.isDelayed && !(row?.readyToDie ?? false)) != null)
    let ticketArmy = active?.modeRules.navalECArmy == 2 ? 3 - side.army : side.army
    let key = side.army.tostring()
    if (anyBot || alivePlayer) {
      if (key in exhaustedTeams)
        exhaustedTeams.$rawdelete(key)
      continue
    }
    // The HUD's mission score components track Builder's gameMPChangeScore.
    let current = air ? (side.army == 1 ? ticketsTeamA.get() : ticketsTeamB.get())
      : tickets?[ticketArmy - 1]?.tickets
    let starting = !(key in exhaustedTeams)
    if (starting) {
      let ticks = air ? 10.0 : 20.0
      exhaustedTeams[key] <- {step = max(1, ((current ?? 20) / ticks + 0.99).tointeger()), since = now, next = now}
      require("%scripts/hud/hudEventManager.nut").g_hud_event_manager.onHudEvent("HudMessage", {
        type = HUD_MSG_OBJECTIVE, id = 9800 + side.army,
        text = loc(side.army == 1 ? "NET_ALL_ALLIES_PLAYERS_DEAD" : "NET_ALL_AXIS_PLAYERS_DEAD")
      })
    }
    let state = exhaustedTeams[key]
    if ((current != null && current <= 0) || now - state.since >= 20.0) {
      endedBattle = active.id
      if (air)
        log($"WTOFFLINE air elimination complete team={side.army} tickets={current} won={side.army == 2}")
      ecs.g_entity_mgr.createEntity("wtoffline_end_battle_request", {wtoffline_end__won = side.army == 2})
      return
    }
    if (current == null || current <= 0 || (air && now < state.next))
      continue
    let amount = min(current, state.step)
    if (air) {
      state.next = now + 1.0
      if (starting)
        log($"WTOFFLINE air elimination bleed team={side.army} tickets={current} firstDebit={amount}")
    }
    ecs.g_entity_mgr.createEntity("wtoffline_team_ticket_request", {
      wtoffline_tickets__team = ticketArmy,
      wtoffline_tickets__amount = amount,
      wtoffline_tickets__allowBuilder = air
    })
  }
}
let pending = {}
let configured = {}
local transitionBattle = null
local transitionBusy = false
local transitionHandoff = null
local nextTransitionAt = 0.0
local transitionCursor = 0
let checkedTransitionBalances = {}
let checkedNuclearLives = {}
local transitionContextForTeam = null
local nextAirResponseAt = 0.0
local airResponseSerial = 0
let airResponses = {}
local airBoundary = null
let airBoundaryTracks = {}
let seenTransitions = {}
let transitionUnits = ecs.SqQuery("wtoffline_ai_transition_units", {
  comps_ro = [["unit__missionName", ecs.TYPE_STRING], ["unit__className", ecs.TYPE_STRING],
    ["wtoffline_life__alive", ecs.TYPE_BOOL, true], ["team", ecs.TYPE_INT, 0]]
})
let units = ecs.SqQuery("wtoffline_ai_configure", {
  comps_ro = [["unit__missionName", ecs.TYPE_STRING], ["unit__className", ecs.TYPE_STRING],
    ["team", ecs.TYPE_INT, 0]],
  comps_rw = [["task_speed__ordinary", ecs.TYPE_BOOL], ["wtoffline_ai__enabled", ecs.TYPE_BOOL], ["wtoffline_ai__persona", ecs.TYPE_INT],
    ["wtoffline_ai__era", ecs.TYPE_INT], ["wtoffline_ai__antiAir", ecs.TYPE_BOOL],
    ["wtoffline_sam__enabled", ecs.TYPE_BOOL], ["wtoffline_ai__tactic", ecs.TYPE_STRING],
    ["ground_ai__adaptive", ecs.TYPE_BOOL], ["ground_ai__reaction", ecs.TYPE_FLOAT],
    ["ground_ai__shooting", ecs.TYPE_FLOAT], ["ground_ai__capturePriority", ecs.TYPE_FLOAT],
    ["ground_ai__flankInclination", ecs.TYPE_FLOAT], ["ground_ai__closeCombat", ecs.TYPE_BOOL],
    ["ground_ai__squadCoordination", ecs.TYPE_BOOL]]
})

function findBot(active, id) {
  return active?.botPlan.teams.reduce(@(found, team) found
    ?? team.players.findvalue(@(bot) bot.id == id), null)
}

let stoppedForNuclear = @(active) nuclearCinematic.isActive() || active?.nuclearDetonation != null
let schedulingStopped = @(active) stoppedForNuclear(active) || profile.isAiBattleClosing(active?.id)

function nativeTransitionActor(bot, expectedEid = null) {
  local result = null
  transitionUnits(function(eid, comp) {
    if (comp.unit__missionName != bot.actor || !comp.wtoffline_life__alive
        || (expectedEid != null && eid != expectedEid))
      return
    let fullName = comp.unit__className
    let separator = fullName.indexof("/")
    let unitName = separator == null ? fullName : fullName.slice(separator + 1)
    if (unitName == bot.unit)
      result = {eid, actor = bot.actor, unit = unitName}
  })
  return result
}

function transitionDestination(bot, plan) {
  let next = bot.__merge({unit = plan.unit, weapon = plan.weapon, selectedRole = plan.role})
  let group = profile.getUnitGroup(plan.unit)
  let target = worldBuilder.botSpawnTarget(next, group)
  if (target == null || target == "")
    return false
  if (["aviation", "helicopters"].contains(group)) {
    let flightTarget = worldBuilder.botFlightTarget(next, group)
    return flightTarget != null && flightTarget != ""
  }
  return group == "army"
}

// Old battles may not have the per-country offer map yet. The service can
// qualify them, and the native destination is checked again before abandoning.
function nuclearSpawnAvailable(active, bot) {
  let limit = active.modeRules?.maxLives ?? 0
  if (limit > 0 && bot.lifeIndex + 1 >= limit)
    return false
  let offers = active.spawnPoints?.nuclearOffersByCountry
  if (offers == null)
    return null
  let offer = offers?[bot.country]
  return offer != null && !bot.usedUnits.contains(offer.unit)
    && transitionDestination(bot, {unit = offer.unit, weapon = offer.weapon, role = "nuclear"})
}

function availableAirUnits(bot) {
  return bot.lineup.filter(function(unit) {
    let group = profile.getUnitGroup(unit)
    if (!["aviation", "helicopters"].contains(group) || bot.usedUnits.contains(unit))
      return false
    return transitionDestination(bot, {unit, weapon = "", role = "cas"})
  })
}

function cancelTransitionHandoff() {
  let handoff = transitionHandoff
  if (handoff == null || transitionBusy)
    return
  let active = profile.getProfile()?.activeBattle
  let bot = findBot(active, handoff.botId)
  if (active?.id != handoff.battleId || bot?.lifeIndex != handoff.lifeIndex
      || bot?.pendingTransition.id != handoff.id) {
    transitionHandoff = null
    return
  }
  transitionBusy = true
  handoff.retryAt = get_mission_time() + 8.0
  profile.applyCommand("cancel_bot_transition", {battleId = handoff.battleId,
    botId = handoff.botId, lifeIndex = handoff.lifeIndex, transitionId = handoff.id}, function(success, result) {
    if (transitionBattle != handoff.battleId)
      return
    transitionBusy = false
    nextTransitionAt = get_mission_time() + 8.0
    if (success) {
      transitionHandoff = null
      log($"WTOFFLINE AI transition cancelled actor={handoff.actor}: {handoff.reason}")
    }
    else
      log($"WTOFFLINE AI transition cancellation rejected actor={handoff.actor}: {result}")
  })
}

function updateAirResponses(active, nativeRows, contextForTeam) {
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players) {
      let group = profile.getUnitGroup(bot.unit)
      if ((bot?.departed ?? false) || bot?.selectedRole == "nuclear"
          || !["aviation", "helicopters"].contains(group))
        continue
      let row = nativeRows.findvalue(@(value) !value.isLocal && !value.isDead
        && value.actorName == bot.actor && value.aircraftName == bot.unit)
      if (row == null || nativeTransitionActor(bot, row.eid) == null)
        continue
      let context = contextForTeam(row.team)
      let friendly = context.friendlyNuclearActor
      let enemy = context.enemyNuclearActor
      let key = $"{active.id}:{bot.id}:{row.eid}"
      let pair = friendly == null && enemy == null ? "" : $"{friendly}:{enemy}"
      let previous = airResponses?[key] ?? ""
      if (pair == previous)
        continue
      local actions = null
      if (pair != "")
        actions = builder.botNuclearResponseActions(bot, friendly, enemy)
      else {
        let target = worldBuilder.botFlightTarget(bot, group)
        if (target == null || target == "")
          continue
        actions = builder.botFlightActions(bot, target, group)
      }
      let path = $"{getDirectory()}/native-ai-response-{bot.id}-{bot.lifeIndex}-{airResponseSerial++}.blk"
      if (!actions.saveToTextFile(path))
        continue
      ecs.g_entity_mgr.createEntity("wtoffline_ai_air_response_request", {
        wtoffline_air_response__actor = bot.actor, wtoffline_air_response__unit = bot.unit,
        wtoffline_air_response__eid = row.eid, wtoffline_air_response__payload = path
      })
      airResponses[key] <- pair
      log($"WTOFFLINE AI live air response actor={bot.actor} restored={pair == ""} friendly={friendly} enemy={enemy}")
    }
}

function insideAirBoundary(boundary, x, z, inset) {
  let dx = x - boundary.origin.x
  let dz = z - boundary.origin.z
  let u = (dx * boundary.v.z - dz * boundary.v.x) / boundary.determinant
  let v = (dz * boundary.u.x - dx * boundary.u.z) / boundary.determinant
  return u >= inset && u <= 1.0 - inset && v >= inset && v <= 1.0 - inset
}

function readAirBoundary(active) {
  let world = active.modeRules?.map
  if (world == null)
    return null
  // Sample the full native tactical map, including rotated maps. Reject a
  // transient zoomed or unloaded transform that omits either team spawn.
  let origin = mapPosToWorldPos(Point2(0.0, 0.0))
  let right = mapPosToWorldPos(Point2(1.0, 0.0))
  let bottom = mapPosToWorldPos(Point2(0.0, 1.0))
  if (origin == null || right == null || bottom == null)
    return null
  let u = right - origin
  let v = bottom - origin
  let determinant = u.x * v.z - u.z * v.x
  if (!(fabs(determinant) > 1000000.0))
    return null
  let boundary = {origin, u, v, determinant}
  foreach (spawn in [world.blueSpawn[3], world.redSpawn[3]])
    if (!insideAirBoundary(boundary, spawn[0], spawn[2], -0.015))
      return null
  log($"WTOFFLINE AirRB boundary map={world.id} origin={origin} right={right} bottom={bottom}")
  return boundary
}

function updateAirBoundary(active, nativeRows, now) {
  airBoundary = airBoundary ?? readAirBoundary(active)
  if (airBoundary == null)
    return
  let center = airBoundary.origin + (airBoundary.u + airBoundary.v) * 0.5
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players) {
      let row = nativeRows.findvalue(@(r) !r.isLocal && !r.isDead && !r.isDelayed
        && !r.readyToDie && r.actorName == bot.actor && r.aircraftName == bot.unit)
      if (row?.nativePos == null)
        continue
      let position = row.nativePos
      let entityKey = row.eid.tostring()
      if (!(entityKey in airBoundaryTracks)) {
        airBoundaryTracks[entityKey] <- {position, time = now, returning = false,
          nextOrder = 0.0, point = center}
        continue
      }
      let track = airBoundaryTracks[entityKey]
      let movement = position - track.position
      let elapsed = now - track.time
      track.position = position
      track.time = now
      track.point = center
      if (elapsed <= 0.0 || elapsed > 3.0 || movement.lengthSq() > 9000000.0)
        continue
      let ahead = position + movement * (12.0 / elapsed)
      let inward = (center.x-position.x)*movement.x + (center.z-position.z)*movement.z
      // Actual outside starts a return. Prediction never seizes an ordinary
      // attack; it only confirms that an already returning aircraft is safe.
      if (track.returning && inward > 0.0
          && insideAirBoundary(airBoundary, position.x, position.z, 0.10)
          && insideAirBoundary(airBoundary, ahead.x, ahead.z, 0.10)) {
        track.returning = false
        log($"WTOFFLINE AirRB boundary clear actor={bot.actor} pos={position}")
        continue
      }
      if (track.returning || insideAirBoundary(airBoundary, position.x, position.z, 0.0))
        continue
      track.returning = true
      track.nextOrder = now + 4.0
      log($"WTOFFLINE AirRB boundary turn actor={bot.actor} pos={position} ahead={ahead}")
    }
}

// Native rows/context are supplied by combat, avoiding an import cycle. This
// path only qualifies a plan; the real death event owns advance_bot and its SP.
function considerTransitions(nativeRows, contextForTeam) {
  let active = profile.getProfile()?.activeBattle
  if (schedulingStopped(active))
    return
  let now = get_mission_time()
  if (transitionBattle != active?.id) {
    transitionBattle = active?.id
    transitionBusy = false
    transitionHandoff = null
    nextTransitionAt = 0.0
    transitionCursor = 0
    checkedTransitionBalances.clear()
    checkedNuclearLives.clear()
    nextAirResponseAt = 0.0
    airResponseSerial = 0
    airResponses.clear()
    airBoundary = null
    airBoundaryTracks.clear()
    seenTransitions.clear()
  }
  if (active == null)
    return
  if (active.modeRules?.airAi != null && !(active?.deploymentPending ?? true)
      && now > 1.0 && now >= nextAirResponseAt) {
    nextAirResponseAt = now + 0.5
    if (active.modeRules.id == "offline_aviation_realistic")
      updateAirBoundary(active, nativeRows, now)
    let bounds = airBoundary
    let objectiveInPlay = bounds == null ? null
      : @(point) insideAirBoundary(bounds, point.x, point.z, 0.0)
    airParticipants.update(active, nativeRows, now, airBoundaryTracks, objectiveInPlay)
  }
  transitionContextForTeam = contextForTeam
  if (active?.modeRules.id == "offline_army_realistic" && (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false)
      && !(active?.deploymentPending ?? true) && now >= 30.0 && now >= nextAirResponseAt) {
    nextAirResponseAt = now + 8.0
    updateAirResponses(active, nativeRows, contextForTeam)
  }
  if (transitionHandoff != null) {
    let handoff = transitionHandoff
    let bot = findBot(active, handoff.botId)
    if (bot?.lifeIndex != handoff.lifeIndex || bot?.pendingTransition.id != handoff.id)
      transitionHandoff = null
    else {
      if (handoff.actualDeath)
        return
      if (!handoff.actualDeath && now >= handoff.expiresAt) {
        handoff.reason = "native abandonment did not produce a death"
        handoff.cancel = true
      }
      if (handoff.cancel && !transitionBusy && now >= handoff.retryAt)
        cancelTransitionHandoff()
      return
    }
  }
  if (transitionBusy || now < nextTransitionAt
      || active?.modeRules.id != "offline_army_realistic" || !(active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false)
      || (active?.deploymentPending ?? true))
    return
  let candidates = []
  let nuclearCandidates = []
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players) {
      if (bot?.lanMemberId != null || (bot?.departed ?? false) || profile.getUnitGroup(bot.unit) != "army")
        continue
      let checkKey = $"{bot.id}:{bot.lifeIndex}"
      let balance = bot?.spawnPoints.balance ?? 0
      let planId = bot?.pendingTransition.id
      let taskRoster = bot?.taskRoster != null
      let nuclearAvailable = balance >= 2500 ? nuclearSpawnAvailable(active, bot) : null
      let nuclearOnly = planId != null ? bot.pendingTransition.role == "nuclear"
        : (balance >= 2500 && nuclearAvailable != false && !(checkKey in checkedNuclearLives))
      if (!nuclearOnly && (now < 30.0 || (!taskRoster && !["veteran", "regular"].contains(bot.persona))))
        continue
      if (!nuclearOnly && taskRoster && planId == null && (bot?.transitionDecision.lifeIndex == bot.lifeIndex
          || (checkKey in checkedTransitionBalances && checkedTransitionBalances[checkKey] == balance)))
        continue
      let row = nativeRows.findvalue(@(value) !value.isLocal && !value.isDead && !value.isDelayed
        && value.actorName == bot.actor && value.aircraftName == bot.unit)
      if (row == null || nativeTransitionActor(bot, row.eid) == null
          || (planId != null && planId in seenTransitions))
        continue
      let airUnits = taskRoster && !nuclearOnly ? availableAirUnits(bot) : null
      if (airUnits == null || airUnits.len() > 0)
        (nuclearOnly ? nuclearCandidates : candidates).append({
          bot, row, airUnits, checkKey, balance, nuclearOnly, nuclearAvailable
        })
    }
  nextTransitionAt = now + 8.0
  let eligible = nuclearCandidates.len() > 0 ? nuclearCandidates : candidates
  if (eligible.len() == 0)
    return
  let candidate = eligible[transitionCursor++ % eligible.len()]
  let bot = candidate.bot
  let expected = {eid = candidate.row.eid, unit = bot.unit, lifeIndex = bot.lifeIndex}
  let context = contextForTeam(candidate.row.team)
  let payload = {battleId = active.id, botId = bot.id, lifeIndex = bot.lifeIndex,
    liveBotIds = context.liveBotIds, friendlyNuclearActive = context.friendlyNuclearActive,
    enemyNuclearActive = context.enemyNuclearActive, enemyAirActive = context.enemyAirActive}
  if (candidate.nuclearOnly)
    payload.nuclearOnly <- true
  if (candidate.nuclearAvailable != null)
    payload.nuclearSpawnAvailable <- candidate.nuclearAvailable
  if (candidate.airUnits != null)
    payload.availableAirUnits <- candidate.airUnits
  if (candidate.nuclearOnly || candidate.airUnits != null)
    nextTransitionAt = now + 1.5
  transitionBusy = true
  profile.applyCommand("qualify_bot_transition", payload, function(success, result) {
    if (transitionBattle != active.id)
      return
    transitionBusy = false
    if (schedulingStopped(profile.getProfile()?.activeBattle))
      return
    if (!success) {
      log($"WTOFFLINE AI transition qualification rejected actor={bot.actor}: {result}")
      return
    }
    if (candidate.nuclearOnly)
      checkedNuclearLives[candidate.checkKey] <- true
    else if (candidate.airUnits != null)
      checkedTransitionBalances[candidate.checkKey] <- candidate.balance
    let current = profile.getProfile()?.activeBattle
    let currentBot = findBot(current, bot.id)
    let plan = currentBot?.pendingTransition
    if (current?.id != active.id || currentBot?.lifeIndex != expected.lifeIndex || plan == null
        || plan.fromLife != expected.lifeIndex || plan.fromUnit != expected.unit
        || plan.nextLife != expected.lifeIndex + 1 || plan.id in seenTransitions)
      return
    seenTransitions[plan.id] <- true
    transitionHandoff = {battleId = active.id, botId = bot.id, lifeIndex = expected.lifeIndex,
      id = plan.id, actor = bot.actor, eid = expected.eid, expiresAt = get_mission_time() + 5.0,
      actualDeath = false, cancel = false, reason = "", retryAt = 0.0}
    // The native bridge repeats all actor checks immediately before unitDamage.
    if (nativeTransitionActor(currentBot, expected.eid) == null || !transitionDestination(currentBot, plan)) {
      transitionHandoff.reason = "actor or native next-sortie area unavailable"
      transitionHandoff.cancel = true
      cancelTransitionHandoff()
      return
    }
    ecs.g_entity_mgr.createEntity("wtoffline_ai_transition_request", {
      wtoffline_transition__actor = bot.actor, wtoffline_transition__unit = expected.unit,
      wtoffline_transition__eid = expected.eid, wtoffline_transition__token = plan.id
    })
    log($"WTOFFLINE AI transition qualified actor={bot.actor} current={expected.unit} next={plan.unit} role={plan.role} cost={plan.cost}")
  })
}

local onDeath = null
onDeath = function(row, context = null, retry = 0) {
  let active = profile.getProfile()?.activeBattle
  let activeRules = active?.modeRules
  let diag = activeRules != null && activeRules.group == "aviation"
    && (activeRules?.customSettings != null || (activeRules.nuclearEscalation ?? false))
  if (row.isLocal || !row.isDead || active?.modeRules == null || schedulingStopped(active)) {
    if (diag && !row.isLocal)
      log($"WTOFFLINE AI death ignored actor={row.actorName} unit={row.aircraftName} local={row.isLocal} dead={row.isDead} nuclear={active == null || stoppedForNuclear(active)}")
    return
  }
  let bot = active.botPlan.teams.reduce(@(found, team) found
    ?? team.players.findvalue(@(player) player.actor == row.actorName), null)
  if (bot == null || bot?.lanMemberId != null || bot.unit != row.aircraftName || (bot?.departed ?? false)) {
    if (diag)
      log($"WTOFFLINE AI death ignored actor={row.actorName} deadUnit={row.aircraftName} bot={(bot?.id ?? "none")} planUnit={bot?.unit ?? "none"} lan={bot?.lanMemberId != null} departed={bot?.departed ?? false} life={bot?.lifeIndex ?? -1}")
    return
  }
  let key = $"{active.id}:{bot.id}:{bot.lifeIndex}"
  if ((handledLife?[bot.id] ?? -1) >= bot.lifeIndex) {
    log($"WTOFFLINE AI death duplicate ignored actor={row.actorName} bot={bot.id} life={bot.lifeIndex} handled={handledLife?[bot.id] ?? -1}")
    return
  }
  handledLife[bot.id] <- bot.lifeIndex
  if (key in pending) {
    if (diag)
      log($"WTOFFLINE AI death already pending actor={row.actorName} bot={bot.id} life={bot.lifeIndex} key={key}")
    return
  }
  if (diag)
    log($"WTOFFLINE AI next life request actor={row.actorName} deadUnit={row.aircraftName} bot={bot.id} life={bot.lifeIndex} retry={retry}")
  pending[key] <- true
  let deadRow = clone row
  if (transitionHandoff?.battleId == active.id && transitionHandoff?.botId == bot.id
      && transitionHandoff?.lifeIndex == bot.lifeIndex && transitionHandoff?.eid == row.eid)
    transitionHandoff.actualDeath = true
  let payload = {battleId = active.id, botId = bot.id, lifeIndex = bot.lifeIndex,
    missionTime = get_mission_time(), friendlyNuclearActive = context?.friendlyNuclearActive == true,
    enemyNuclearActive = context?.enemyNuclearActive == true, enemyAirActive = context?.enemyAirActive == true,
    confirmedDead = context?.confirmedDead == true, liveBotIds = context?.liveBotIds ?? []}
  if (bot?.taskRoster != null)
    payload.availableAirUnits <- availableAirUnits(bot)
  if (active?.modeRules.id == "offline_army_realistic" && (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false)) {
    let nuclearAvailable = nuclearSpawnAvailable(active, bot)
    if (nuclearAvailable != null)
      payload.nuclearSpawnAvailable <- nuclearAvailable
    if (nuclearAvailable == true && bot?.taskRoster != null)
      payload.availableAirUnits.append(active.spawnPoints.nuclearOffersByCountry[bot.country].unit)
  }
  if (active?.modeRules.squadSorties ?? false) {
    payload.deadActor <- row.actorName
    payload.deadUnit <- row.aircraftName
    payload.deadEid <- row.eid.tointeger() & 0xffffffff
  }
  // A timeout cancellation can already be queued ahead of this genuine death.
  // The confirmed-death path accepts no token in either resulting state; an
  // explicit token removed by that earlier cancel would reject a valid death.
  let cancelling = transitionHandoff?.battleId == active.id && transitionHandoff?.botId == bot.id
    && transitionHandoff?.lifeIndex == bot.lifeIndex && (transitionHandoff?.cancel ?? false)
  if (bot?.pendingTransition.id != null && !cancelling)
    payload.transitionId <- bot.pendingTransition.id
  local onAdvanced = null
  onAdvanced = function(success, result) {
    let activeRules = active?.modeRules
    if (schedulingStopped(profile.getProfile()?.activeBattle))
      return
    if (!success) {
      pending.$rawdelete(key)
      log($"WTOFFLINE AI next life rejected: {result}")
      let currentProfile = profile.getProfile()
      let current = currentProfile?.activeBattle
      let currentBot = findBot(current, bot.id)
      if (current?.id == active.id && currentBot?.lifeIndex == bot.lifeIndex + 1) {
        // The backend may have committed before a response was lost/refreshed.
        // Resume native spawning from that snapshot without another SP debit.
        onAdvanced(true, {profile = currentProfile})
        return
      }
      if (current?.id == active.id && currentBot?.lifeIndex == bot.lifeIndex
          && currentBot?.unit == deadRow.aircraftName && retry < 2) {
        setTimeout(1.0, function() {
          let freshProfile = profile.getProfile()
          let fresh = freshProfile?.activeBattle
          if (schedulingStopped(fresh))
            return
          let freshBot = findBot(fresh, bot.id)
          if (fresh?.id == active.id && freshBot?.lifeIndex == bot.lifeIndex + 1) {
            onAdvanced(true, {profile = freshProfile})
            return
          }
          if (fresh?.id != active.id || freshBot?.lifeIndex != bot.lifeIndex
              || freshBot?.unit != deadRow.aircraftName)
            return
          let freshContext = transitionContextForTeam != null
            ? transitionContextForTeam(deadRow.team).__merge({confirmedDead = true}) : context
          handledLife.$rawdelete(bot.id)
          onDeath(deadRow, freshContext, retry + 1)
        })
        return
      }
      if (transitionHandoff?.battleId == active.id && transitionHandoff?.botId == bot.id)
        transitionHandoff = null
      handledLife.$rawdelete(bot.id)
      log($"WTOFFLINE AI confirmed death advancement stopped actor={bot.actor} attempts={retry + 1}")
      return
    }
    let next = result.profile.activeBattle.botPlan.teams.reduce(@(found, team) found
      ?? team.players.findvalue(@(player) player.id == bot.id), null)
    if (next != null && next.lifeIndex >= 2)
      life2Requested[next.id] <- true
    if ((active?.modeRules.squadSorties ?? false) && next != null) {
      let kind = (next?.departed ?? false) ? "exhausted" : active.modeRules.infantryUnits[next.unit].kind
      log($"WTOFFLINE infantry next sortie actor={next.actor} spentEid={deadRow.eid} from={deadRow.aircraftName} life={next.lifeIndex} unit={next.unit} kind={kind}")
    }
    if (next == null || (next?.departed ?? false)) {
      if (activeRules != null && activeRules.group == "aviation"
          && (activeRules?.customSettings != null || (activeRules.nuclearEscalation ?? false)))
        log($"WTOFFLINE AI next life stopped actor={bot.actor} next={(next?.id ?? "none")} departed={next?.departed ?? true} life={next?.lifeIndex ?? -1} unit={next?.unit ?? "none"}")
      return
    }
    setTimeout(8.0, function() {
      let current = profile.getProfile()?.activeBattle
      if (current?.id != active.id || schedulingStopped(current))
        return
      let currentBot = current.botPlan.teams.reduce(@(found, team) found
        ?? team.players.findvalue(@(player) player.id == next.id), null)
      if (currentBot?.lifeIndex != next.lifeIndex || currentBot?.unit != next.unit || (currentBot?.departed ?? false))
        return
      let group = profile.getUnitGroup(next.unit)
      let air = ["aviation", "helicopters"].contains(group)
      let navalEC = (current.modeRules?.navalEC ?? false) && ["boats", "ships"].contains(group)
      let greatWar = current.modeRules?.eventId == "great_war"
        ? require("%scripts/offline/greatwarmission.nut") : null
      let infantry = current.modeRules?.infantryUnits != null
      let target = infantry ? require("%scripts/offline/infantrymission.nut").botSpawnTarget(current.modeRules, next)
        : greatWar != null ? greatWar.botSpawnTarget(next) : worldBuilder.botSpawnTarget(next, group)
      if (target == null) {
        log($"WTOFFLINE AI spawn unavailable actor={next.actor} unit={next.unit}: no native same-side stand/area")
        return
      }
      if (air && current.modeRules?.customSettings != null)
        log($"WTOFFLINE AI respawn target actor={next.actor} bot={next.id} life={next.lifeIndex} unit={next.unit} group={group} target={target} airfield={target.startswith("bot_airfield_")}")
      let request = DataBlock()
      request.object = next.actor
      request.object_type = "isKilled"
      request.target = target
      request.unit_class = next.unit
      request.model = next.unit
      // The native replacement actor otherwise stops reporting deaths after
      // two sorties. Carry the custom -2 counter into the changeUnit payload.
      request.maxRespawns = -2
      let respawnProps = request.addBlock("props")
      respawnProps.maxRespawns = -2
      log($"WTOFFLINE AI maxRespawns actor={next.actor} life={next.lifeIndex} value=-2")
      request.weaponPreset = builder.botLoadout(next)
      let human = infantry && current.modeRules.infantryUnits[next.unit].kind == "human"
      request.type = human ? "human" : group == "army" ? "tank" : ["ships", "boats"].contains(group) ? "ship" : "plane"
      let squadSortie = current.modeRules?.squadSorties ?? false
      if (squadSortie) {
        request.offlineSortieLife = next.lifeIndex
        request.offlineSortieTm = require("%scripts/offline/infantrymission.nut").entryTransform(current, target, getDirectory())
      }
      let baseRating = !infantry && greatWar == null && builder.hasDynamicBattleRating(next.unit)
      request.applyAllMods = !human && !baseRating
      request.crewSkillK = 1.0
      request.addBlock("props").advancedCollisionAvoidance = group != "army"
      if (current.modeRules?.matchServer == "SA")
        request.props.skill = 4
      request.props.ignoreCollisions = false
      request.props.moveSysTraceRI = true
      request.props.avoidObstacles = true
      if (!human && group == "army" && current.modeRules.id == "offline_army_realistic"
          && current?.botPlan.rosterPolicy == "ground-roster-v1" && next?.taskRoster != null
          && profile.getUnitClass(next.unit) != "exp_SPAA")
        request.props.forcePlayerPhysics = false
      if (!human && group == "army" && greatWar == null)
        require("%scripts/customization/skins.nut").applyGroundBattleSkin(request, next.unit, current?.modeRules.map.level, true)
      if (human) {
        foreach (mod in require("%scripts/offline/infantryentry.nut").humanPreset(next.unit, request.weaponPreset).mods)
          request.addStr("modification", mod)
      }
      else
        foreach (mod in builder.fullMods(next.unit, baseRating))
          request.addStr("modification", mod)
      for (local slot = 0; slot < 4; slot++)
        request[$"bulletsCount{slot}"] = 1000
      if (!human && group == "army")
        require("%scripts/offline/botammo.nut").apply(request, next.unit,
          profile.getUnitClass(next.unit) == "exp_tank_destroyer")
      if (air && current.modeRules.id == "offline_army_realistic" && next?.selectedRole != "nuclear") {
        require("%scripts/offline/botcasbelts.nut").apply(request, next.unit)
        require("%scripts/offline/botcountermeasures.nut").apply(request, next.unit)
      }
      let basePath = $"{getDirectory()}/native-ai-{next.id}-{next.lifeIndex}"
      let path = $"{basePath}.blk"
      local flightPayload = ""
      if (greatWar != null) {
        if (!greatWar.botActions(next).saveToTextFile($"{basePath}-flight.blk"))
          return
        flightPayload = $"{basePath}-flight.blk"
      }
      else if (air) {
        let flightTarget = infantry ? require("%scripts/offline/infantrymission.nut").airObjective(next)
          : worldBuilder.botFlightTarget(next, group)
        if (flightTarget == null) {
          log($"WTOFFLINE AI flight unavailable actor={next.actor}: no native flight objective")
          return
        }
        flightPayload = $"{basePath}-flight.blk"
        let groundCas = !infantry && current.modeRules.id == "offline_army_realistic"
        if (!builder.botFlightActions(next, flightTarget, group, groundCas).saveToTextFile(flightPayload))
          return
      }
      else if (navalEC) {
        // The respawn bridge replays this restricted action list after the
        // replacement ship is alive. Without it the second life has no route.
        let navalTarget = worldBuilder.botNavalTarget(current, next)
        if (navalTarget == null || navalTarget == "")
          return
        flightPayload = $"{basePath}-naval.blk"
        if (!builder.botNavalActions(next, navalTarget).saveToTextFile(flightPayload))
          flightPayload = ""
        else {
          let navalRoute = worldBuilder.botNavalRoute(next, navalTarget)
          let routeLog = navalRoute == "" ? "none" : navalRoute
          log($"WTOFFLINE NavalEC AI reinforcement route actor={next.actor} life={next.lifeIndex} target={navalTarget} route={routeLog}")
        }
      }
      if (!request.saveToTextFile(path))
        return
      let requestTemplate = squadSortie ? "wtoffline_bot_respawn_request+offline_infantry_sortie"
        : group == "army" && useGroundSpawnAdmission(current) ? "wtoffline_bot_respawn_request_ground_rb" : "wtoffline_bot_respawn_request"
      let fields = {
        wtoffline_bot__actor = next.actor, wtoffline_bot__unit = next.unit,
        wtoffline_bot__payload = path, wtoffline_bot__target = target,
        // The native bridge executes this restricted action list only after the
        // matching replacement is alive and placed at its requested spawn.
        wtoffline_bot__flightPayload = flightPayload,
        wtoffline_bot__combatSafety = !infantry && greatWar == null && air && next?.selectedRole != "nuclear",
        wtoffline_bot__groundAttack = !infantry && greatWar == null && air && ["cas", "strike_uav"].contains(next?.selectedRole ?? "cas"),
        // Let the native ground objective controller select its path after
        // placement, as on the first life; do not add a competing mission route.
        wtoffline_bot__route = ""
      }
      if (squadSortie) {
        fields.inf_sortie__life <- next.lifeIndex
        fields.inf_sortie__previous <- deadRow.eid
        fields.inf_sortie__army <- next.army
      }
      ecs.g_entity_mgr.createEntity(requestTemplate,fields)
      // A queued changeUnit can be silently ignored for the wing selector.
      // Retry the same committed life once, against the exact dead member.
      let navalFlight = current.modeRules.group == "fleet" && (next?.navalAir ?? false)
      if (group == "aviation" && (navalFlight || (current.modeRules.group == "aviation"
          && (current.modeRules?.customSettings.maxRespawns == -2 || (current.modeRules?.nuclearEscalation ?? false))))
          && deadRow.eid != ecs.INVALID_ENTITY_ID) {
        setTimeout(5.0, function() {
          let battle = profile.getProfile()?.activeBattle
          let actor = findBot(battle, next.id)
          if (!isInFlight() || battle?.id != current.id || schedulingStopped(battle)
              || actor?.lifeIndex != next.lifeIndex || actor?.unit != next.unit
              || (actor?.departed ?? false))
            return
          local deadMember = null
          local liveMember = false
          transitionUnits(function(eid, comp) {
            let nativeName = comp.unit__missionName
            if (nativeName != next.actor && nativeName != $"{next.actor}_0")
              return
            if (comp.team != (current.modeRules?.navalECArmy == 2 ? 3 - next.army : next.army))
              return
            if (comp.wtoffline_life__alive)
              liveMember = true
            else if (eid == deadRow.eid)
              deadMember = nativeName
          })
          if (liveMember || deadMember == null)
            return
          let retryPath = $"{basePath}-exact.blk"
          request.object = deadMember
          request.removeParam("object_type")
          request.isIndividual = true
          // For the same airframe, rearm the exact dead member through the
          // original unitRespawn action when changeUnit failed to materialize it.
          request.offlineReuseDeadAircraft = next.unit == deadRow.aircraftName
          if (!request.saveToTextFile(retryPath))
            return
          log($"WTOFFLINE custom air recovery actor={next.actor} member={deadMember} life={next.lifeIndex}")
          ecs.g_entity_mgr.createEntity(requestTemplate, fields.__merge({wtoffline_bot__payload = retryPath}))
        })
      }
    })
  }
  profile.applyCommand("advance_bot", payload, onAdvanced)
}

function tick() {
  let active = profile.getProfile()?.activeBattle
  if (active?.modeRules == null || schedulingStopped(active))
    return
  bleedExhaustedTeams(active)
  // Register exact live ECS identities in the original title renderer. This
  // includes all match types; it does not create a marker or alter detection.
  // Native event actors need their HUD identity even when they do not use
  // the optional writable ground-AI controller components.
  if (identityBattle != active.id) {
    identityBattle = active.id
    identityCursor = 0
  }
  let liveIdentities = []
  transitionUnits(function(eid, comp) {
    if (!comp.wtoffline_life__alive)
      return
    let bot = active.botPlan.teams.reduce(@(found, team) found
      ?? team.players.findvalue(@(value) comp.unit__missionName == value.actor
        || comp.unit__missionName == $"{value.actor}_0"), null)
    let fullName = comp.unit__className
    let separator = fullName.indexof("/")
    let unitName = separator == null ? fullName : fullName.slice(separator + 1)
    if (bot == null || unitName != bot.unit)
      return
    let squadmate = comp.team == (active.modeRules?.navalECArmy == 2 ? 3 - bot.army : bot.army) && isLocalSquadmate(active?.battleSquadState, bot.id)
    liveIdentities.append({bot, eid, squadmate})
  })
  // A missing facade must not consume the first parser slots every poll.
  // Rotate the starting identity while registerTitle keeps its 4 ms budget.
  let identityCount = liveIdentities.len()
  if (identityCount > 0) {
    let start = identityCursor % identityCount
    identityCursor = (start + 1) % identityCount
    for (local offset = 0; offset < identityCount; offset++) {
      let item = liveIdentities[(start + offset) % identityCount]
      let airLabels = ["offline_aviation_arcade", "offline_aviation_realistic"].contains(active.modeRules.id)
        && active.modeRules?.eventId != "great_war"
      // Exact live entities use the native detected-aircraft detail path.
      // Keep its model text, rather than replacing it with a generic role.
      require("%scripts/offline/botidentity.nut").registerTitle(item.bot, item.eid, active.id,
        airLabels || active.modeRules.id == "offline_aviation_realistic",
        profile.getUnitGroup(item.bot.unit) == "army",
        !airLabels && active.modeRules.id != "offline_army_realistic", item.squadmate)
    }
  }
  if (watchBattle != active.id) {
    watchBattle = active.id
    watchSeenLife.clear()
    watchSeenAt.clear()
    watchLife2At.clear()
    life2Requested.clear()
    life2MissingSince.clear()
    handledLife.clear()
    groundInactive.clear()
  }
  let liveBots = {}
  foreach (item in liveIdentities)
    liveBots[item.bot.id] <- true
  let now = get_mission_time()
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players) {
      let requestedLife2 = bot.lifeIndex >= 2 || (bot.id in life2Requested)
      if (requestedLife2 && now - (watchLife2At?[bot.id] ?? 0) >= 15.0) {
        watchLife2At[bot.id] <- now
        let life2Live = bot.id in liveBots
        log($"WTOFFLINE AI life2 plan actor={bot.actor} bot={bot.id} life={bot.lifeIndex} unit={bot.unit} live={life2Live} requested={bot.id in life2Requested} departed={bot?.departed ?? false}")
      }
      // Initial nuclear lives (lifeIndex 0) need this fallback too: native
      // worldAI aircraft deaths may not reach onDeath, while ordinary air modes
      // intentionally keep initial deaths on the normal death-row path.
      let allowInitialLife = active?.modeRules?.nuclearEscalation ?? false
      if (bot?.lanMemberId != null || (bot?.departed ?? false)
          || (bot.lifeIndex < 1 && !allowInitialLife))
        continue
      // Do not synthesize deaths from wtoffline_life__alive=false here.  A
      // valid replacement actor can be absent from that component list, and
      // the old 8-second fallback fabricated life 3..18 requests every tick.
      if (bot.lifeIndex >= 2)
        continue
      if (bot.id in liveBots) {
        watchSeenLife[bot.id] <- bot.lifeIndex
        watchSeenAt[bot.id] <- now
        continue
      }
      if (watchSeenLife?[bot.id] != bot.lifeIndex)
        continue
      if (now - (watchSeenAt?[bot.id] ?? now) < 8.0)
        continue
      let pendingKey = $"{active.id}:{bot.id}:{bot.lifeIndex}"
      if (pendingKey in pending)
        continue
      log($"WTOFFLINE AI actor missing actor={bot.actor} bot={bot.id} life={bot.lifeIndex} unit={bot.unit} -> next life request")
      watchSeenLife[bot.id] = -1
      onDeath({isLocal = false, isDead = true, actorName = bot.actor,
        aircraftName = bot.unit, team = team.army, eid = 0, deaths = 0}, {confirmedDead = true})
    }
  if (active.modeRules?.eventId == "great_war" || active.modeRules?.infantryUnits != null)
    return
  if (active.modeRules.group != "army")
    return
  units(function(_eid, comp) {
    let bot = active.botPlan.teams.reduce(@(found, team) found
      ?? team.players.findvalue(@(player) player.actor == comp.unit__missionName
        || $"{player.actor}_0" == comp.unit__missionName), null)
    if (bot == null)
      return
    if (bot?.lanMemberId != null) {
      comp.wtoffline_ai__enabled = false
      return
    }
    let taskActor = bot?.taskRoster != null
    comp.wtoffline_ai__persona = active.modeRules?.matchServer == "SA" ? 3
      : (taskActor ? bot?.skill : null) ?? (bot.persona == "veteran" ? 3 : bot.persona == "premium" ? 1 : 2)
    comp.wtoffline_ai__enabled = profile.getUnitGroup(bot.unit) == "army"
    let groundAA = comp.wtoffline_ai__enabled && profile.getUnitClass(bot.unit) == "exp_SPAA"
    let groundActor = comp.wtoffline_ai__enabled && comp.team == bot.army
      && (comp.unit__className == bot.unit || comp.unit__className.endswith($"/{bot.unit}"))
    let rating = groundActor ? profile.getUnitRating(bot.unit, active.modeRules.difficulty, "army") : 0.0
    let crushEligible = rating >= 4.0
    let rules = active.modeRules?.groundAi?[bot.army == 1 ? "ally" : "enemy"]
    let assignedTactic = rules != null && groundActor && !groundAA
      ? (bot?.tactic ?? comp.wtoffline_ai__tactic) : comp.wtoffline_ai__tactic
    let tactic = groundTactic(assignedTactic, active?.battleSquadState?.members,
      bot.id, bot.army, groundActor && !groundAA, crushEligible)
    if (tactic != comp.wtoffline_ai__tactic)
      comp.wtoffline_ai__tactic = tactic
    let airEra = bot.era == "modern" ? 3 : bot.era == "near_modern" ? 2 : bot.era == "coldwar" ? 1 : 0
    comp.wtoffline_ai__era = comp.wtoffline_ai__enabled && airEra == 3 ? 2 : airEra
    comp.task_speed__ordinary = comp.wtoffline_ai__enabled && active.modeRules.id == "offline_army_realistic"
      && active?.botPlan.rosterPolicy == "ground-roster-v1" && bot?.taskRoster != null
      && (comp.unit__className == bot.unit || comp.unit__className.endswith($"/{bot.unit}"))
    if (comp.wtoffline_ai__enabled && !comp.task_speed__ordinary) {
      let inactiveKey = $"{active.id}:{bot.id}:{bot.unit}"
      if (!(inactiveKey in groundInactive)) {
        groundInactive[inactiveKey] <- true
        log($"WTOFFLINE ground controller inactive actor={bot.actor} mode={active.modeRules.id} roster={active?.botPlan.rosterPolicy ?? "none"} task={bot?.taskRoster != null} unit={bot.unit} class={comp.unit__className}")
      }
    }
    if (!comp.wtoffline_ai__enabled) {
      let group = profile.getUnitGroup(bot.unit)
      let key = $"air:{active.id}:{bot.id}:{bot.lifeIndex}:{_eid}"
      if (["aviation", "helicopters"].contains(group) && bot?.selectedRole != "nuclear"
          && comp.unit__className.endswith(bot.unit) && !(key in configured)) {
        let path = $"{getDirectory()}/native-air-control-{bot.id}-{bot.lifeIndex}-{_eid}.blk"
        let actual = (clone bot).__merge({actor = comp.unit__missionName})
        let target = worldBuilder.botFlightTarget(bot, group)
        if (target != null && builder.botFlightActions(actual, target, group,
            active.modeRules.id == "offline_army_realistic").saveToTextFile(path)) {
          ecs.g_entity_mgr.createEntity("wtoffline_ai_air_response_request", {
            wtoffline_air_response__actor = comp.unit__missionName,
            wtoffline_air_response__unit = bot.unit, wtoffline_air_response__eid = _eid,
            wtoffline_air_response__payload = path, wtoffline_air_response__configureGround = true,
            wtoffline_air_response__helicopter = group == "helicopters",
            wtoffline_air_response__strike = ["cas", "strike_uav"].contains(bot?.selectedRole ?? "cas"),
            wtoffline_air_response__era = comp.wtoffline_ai__era
          })
          configured[key] <- true
          log($"WTOFFLINE bind actual GroundRB aircraft actor={comp.unit__missionName} eid={_eid}")
        }
      }
      return
    }
    comp.wtoffline_ai__antiAir = groundAA
    comp.ground_ai__adaptive = comp.task_speed__ordinary && !comp.wtoffline_ai__antiAir && rules != null
    comp.ground_ai__closeCombat = comp.ground_ai__adaptive && (rules?.closeCombat ?? false)
    comp.ground_ai__squadCoordination = comp.ground_ai__adaptive && bot.army == 2 && rules?.preset == "hardcore"
    comp.ground_ai__reaction = (rules?.reaction ?? 50) * 0.01
    comp.ground_ai__shooting = (rules?.shooting ?? 50) * 0.01
    comp.ground_ai__capturePriority = (rules?.capture ?? 58) * 0.01
    comp.ground_ai__flankInclination = (rules?.flank ?? 17) * 0.01
    comp.wtoffline_sam__enabled = comp.task_speed__ordinary
      && (splitSamModels?[bot.unit].slaveUnits ?? []).len() > 0
    let key = $"{active.id}:{bot.id}:{bot.lifeIndex}:{_eid}"
    if (!(key in configured)) {
      ecs.g_entity_mgr.createEntity("wtoffline_ai_config_request", {
        wtoffline_config__actor = bot.actor,
        wtoffline_config__formationSlot = bot.actor.slice(bot.actor.startswith("enemy_") ? 6 : 5).tointeger(),
        wtoffline_config__persona = comp.wtoffline_ai__persona,
        wtoffline_config__era = comp.wtoffline_ai__era,
        wtoffline_config__antiAir = comp.wtoffline_ai__antiAir,
        wtoffline_config__hideIndication = active.modeRules.id == "offline_army_realistic" && bot.army != 1
      })
      configured[key] <- true
      log($"WTOFFLINE AI configure actor={bot.actor} eid={_eid} aa={comp.wtoffline_ai__antiAir} br={rating} crush={crushEligible}")
    }
  })
}
return {tick, onDeath, considerTransitions, updateElimination}

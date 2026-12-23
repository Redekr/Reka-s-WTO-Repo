import "%sqstd/ecs.nut" as ecs
import "DataBlock" as DataBlock
from "dasevents" import EventAnyEntityDied, EventPlayerControlledUnitChanged
from "mission" import get_local_mplayer, GET_MPLAYERS_LIST, get_mission_time
from "unit" import is_player_unit_alive
from "gameplayBinding" import isInFlight
from "eventbus" import eventbus_send, eventbus_subscribe, eventbus_unsubscribe
from "dagor.workcycle" import setTimeout
from "dagor.system" import get_arg_value_by_name
from "guiMission" import MISSION_CAPTURED_ZONE, get_player_score_for_exp_events
from "hudMessages" import HUD_MSG_MULTIPLAYER_DMG, UT_Human
from "hitCamera" import HIT_CAMERA_START, DM_HIT_RESULT_NONE, DM_HIT_RESULT_KILL, DM_HIT_RESULT_INVULNERABLE
from "%globalScripts/logs.nut" import log
from "dagor.localize" import loc
from "%scripts/dagui_library.nut" import getAircraftByName
from "math" import max, fabs, clamp
from "string" import format
from "json" import object_to_json_string
from "%globalScripts/playerStateConsts.nut" import PLAYER_HAS_LEAVED_GAME, PLAYER_IN_RESPAWN, PLAYER_IN_FLIGHT
from "%globalScripts/expEventConsts.nut" import EXP_EVENT_KILL, EXP_EVENT_KILL_GROUND, EXP_EVENT_CRITICAL_HIT, EXP_EVENT_ASSIST, EXP_EVENT_CAPTURE_ZONE, EXP_EVENT_UNIT_DAMAGE, EXP_EVENT_DEATH
from "%globalScripts/expEventConsts.nut" import EXP_EVENT_DAMAGE_ZONE, EXP_EVENT_DESTROY_ZONE, EXP_EVENT_SEVERE_DAMAGE
from "%globalScripts/expEventConsts.nut" import EXP_EVENT_KILL_HUMAN
from "%globalScripts/expEventConsts.nut" import EXP_EVENT_OBJECTIVE
from "%globalScripts/expEventConsts.nut" import EXP_EVENT_SCOUT, EXP_EVENT_SCOUT_CRITICAL_HIT, EXP_EVENT_SCOUT_KILL, EXP_EVENT_SCOUT_KILL_UNKNOWN
import "blkGetters" as nativeBlocks

let profile = require("%scripts/offline/profile.nut")
let traceCustomRoomHits = get_arg_value_by_name("offlineLanGuiProbe") == "peer"
let spawnPoints = require("%scripts/offline/spawnpoints.nut")
let backups = require("%scripts/offline/backups.nut")
let worldTargets = require("%scripts/offline/worldtargets.nut")
let killFeedPolicy = require("%scripts/offline/killfeedpolicy.nut")
let airTickets = require("%scripts/offline/airtickets.nut")
let battleMarkers = require("%scripts/offline/deathmarkers.nut")
function canonicalTargetName(name) {
  return worldTargets.key(name) ?? profile.canonicalUnitName(name) ?? name
}
function unitGroup(name) {
  let slot = profile.getProfile()?.activeBattle.modeRules.infantryUnits?[name]
  if (slot != null)
    return slot.kind == "human" ? "human" : slot.kind == "helicopter" ? "helicopters" : "army"
  return worldTargets.group(name) ?? profile.getUnitGroup(profile.canonicalUnitName(name))
}
let unitClass = @(name) worldTargets.unitClass(name) ?? profile.getUnitClass(profile.canonicalUnitName(name))
// ECS query declarations must run during the VM's initial module load.
let aiDirector = require("%scripts/offline/aidirector.nut")
let infantryOwners = ecs.SqQuery("wtoffline_deployment_squad_owner", {
  comps_ro = [["base_player_id", ecs.TYPE_INT], ["squad_members_ui__controlledSquadEid", ecs.TYPE_EID]]
})
let infantrySquads = ecs.SqQuery("wtoffline_deployment_squad_life", {
  comps_ro = [["squad__isAlive", ecs.TYPE_BOOL], ["squad__ownerPlayer", ecs.TYPE_EID]]
})
local observedSquadLife = null
local eliminatedLocalSquad = null
let infantrySquadRecords = ecs.SqQuery("offline_infantry_roster_lives", {
  comps_ro = [["inf_record__root", ecs.TYPE_EID], ["inf_record__actor", ecs.TYPE_STRING],
    ["inf_record__armed", ecs.TYPE_BOOL], ["inf_record__members", ecs.TYPE_EID_LIST], ["inf_record__spent", ecs.TYPE_BOOL]]
})
let infantryMembers = ecs.SqQuery("offline_infantry_roster_member", {
  comps_ro = [["isAlive", ecs.TYPE_BOOL], ["inf_squad__root", ecs.TYPE_EID]]
})
let infantryPossession = ecs.SqQuery("offline_infantry_physical_possession", {
  comps_ro = [["base_player_id", ecs.TYPE_INT], ["possessed", ecs.TYPE_EID]]
})
function localInfantryControl() {
  let player = get_local_mplayer()
  if (player == null)
    return null
  return infantryPossession(@(owner, c) c.base_player_id == player.id ? {owner, body=c.possessed} : null)
}
function controlledAtDeath(control, body, possessedBy) {
  if (control == null || body == null || body == ecs.INVALID_ENTITY_ID)
    return false
  return possessedBy != null && possessedBy != ecs.INVALID_ENTITY_ID ? possessedBy == control.owner : body == control.body
}
function allowInfantryKillerCard(msg) {
  if (!(profile.getProfile()?.activeBattle.modeRules.squadSorties ?? false) || (msg?.isDebugData ?? false))
    return true
  let human = profile.getProfile()?.activeBattle.modeRules.infantryUnits?[msg?.victimUnitName ?? ""]?.kind == "human"
  if (!human)
    return true
  if (!(msg?.offlineVictimControlled ?? false))
    return false
  let held = localInfantryControl()?.body
  return held == null || held == ecs.INVALID_ENTITY_ID || (held.tointeger() & 0xffffffff) == msg?.victimEid
}
ecs.register_es("offline_infantry_card_on_control_change", {
  [EventPlayerControlledUnitChanged] = function(evt, _, _comp) {
    if ((profile.getProfile()?.activeBattle.modeRules.squadSorties ?? false)
        && evt.playerId == get_local_mplayer()?.id && evt.toEid != ecs.INVALID_ENTITY_ID)
      eventbus_send("offlineInfantryControlChanged", {body=evt.toEid.tointeger() & 0xffffffff})
  }
}, {})
let nuclearControl = require("%scripts/offline/nuclearcontrol.nut")
require("%scripts/offline/crewphysical.nut")
require("%scripts/offline/crewreplenish.nut")
let units = ecs.SqQuery("wtoffline_combat_units", {
  comps_ro = [["uid", ecs.TYPE_INT], ["unit__missionName", ecs.TYPE_STRING],
    ["unit__className", ecs.TYPE_STRING], ["team", ecs.TYPE_INT], ["wtoffline_life__alive", ecs.TYPE_BOOL, true],
    ["wtoffline_life__delayed", ecs.TYPE_BOOL, true],
    ["inf_squad__exhausted", ecs.TYPE_BOOL, false],
    ["wtoffline_life__readyToDie", ecs.TYPE_BOOL, false],
    ["wtoffline_life__bombs", ecs.TYPE_INT, -1], ["wtoffline_life__pos", ecs.TYPE_POINT3, null],
    ["wtoffline_life__combatAmmo", ecs.TYPE_INT, -1], ["wtoffline_life__airHealth", ecs.TYPE_INT, -1],
    ["wtoffline_life__nativeId", ecs.TYPE_INT, -1], ["wtoffline_life__airRocketAmmo", ecs.TYPE_INT, -1], ["wtoffline_ai__airMissileSerial", ecs.TYPE_INT, 0],
    ["wtoffline_ai__airMissileTarget", ecs.TYPE_INT, -1], ["wtoffline_ai__airEvading", ecs.TYPE_BOOL, false],
    ["ground_ai__candidate", ecs.TYPE_EID, ecs.INVALID_ENTITY_ID],
    ["wtoffline_life__projectileOwner", ecs.TYPE_EID, ecs.INVALID_ENTITY_ID],
    ["wtoffline_life__projectileAction", ecs.TYPE_STRING, ""],
    ["wtoffline_life__projectileName", ecs.TYPE_STRING, ""]]
})
let samComponents = ecs.SqQuery("wtoffline_sam_component_owner", {
  comps_ro = [["wtoffline_sam_launcher__master", ecs.TYPE_EID]]
})
let scoutLaunchers = ecs.SqQuery("wtoffline_scout_launcher", {
  comps_ro = [["wtoffline_sam_launcher__master", ecs.TYPE_EID],
    ["wtoffline_sam_launcher__active", ecs.TYPE_BOOL], ["unit__missionName", ecs.TYPE_STRING],
    ["unit__className", ecs.TYPE_STRING], ["team", ecs.TYPE_INT],
    ["wtoffline_life__alive", ecs.TYPE_BOOL, true], ["wtoffline_life__delayed", ecs.TYPE_BOOL, false],
    ["wtoffline_life__pos", ecs.TYPE_POINT3, null], ["transform", ecs.TYPE_MATRIX]]
})
let supportControls = ecs.SqQuery("wtoffline_combat_support_control", {
  comps_ro = [["wtoffline_control__id", ecs.TYPE_STRING], ["wtoffline_control__phase", ecs.TYPE_INT],
    ["wtoffline_control__groundEid", ecs.TYPE_EID], ["wtoffline_control__planeEid", ecs.TYPE_EID]]
})
const SUPPORT_ACTOR = "ally_player_support_nuclear"
const SUPPORT_UID = 1073741824
local battleId = null
local rosterDeathTickets = null
local projectileIndexBattle = null
local lastRosterCount = -1
local nuclearWarningArmed = false
local defenseRoster = []
let rows = {}
let playerSamLaunchers = {}
let actorAliases = {}
// Naval EC: a player may take control of a catapult floatplane that is not a
// roster participant or a deployment life. Bind only its attacker identity to
// the parent sortie; leaving the plane removes the binding again.
let controlledVehicles = {}
let warningEmitters = ecs.SqQuery("wtoffline_battlefield_sirens", {
  comps_rw = [["wtoffline_siren__armed", ecs.TYPE_BOOL]]
})

function setNuclearWarning(armed) {
  local count = 0
  warningEmitters(function(_eid, comp) {
    count++
    if (comp.wtoffline_siren__armed != armed)
      comp.wtoffline_siren__armed = armed
  })
  if (nuclearWarningArmed != armed) {
    nuclearWarningArmed = armed
    log($"WTOFFLINE nuclear warning armed={armed} emitters={count}")
  }
}
let previousEntities = {}
let infantryMemberRoots = {}
let worldEntities = {}
let seenDeaths = {}
let seenRecords = {}
let creditedInfantry = {}
let contributors = {}
let severeOwners = {}
let navalSevereOwners = {}
let fatalFeedback = {}
let passSupport = {}
let passMotion = ecs.SqQuery("wtoffline_battle_pass_local_motion", {
  comps_ro=[["pass__localUnit", ecs.TYPE_EID], ["pass__localSpeed", ecs.TYPE_FLOAT]]})
let capturedZones = {}
let usedUnits = []
let receivedDamageAt = {}
let recentEnemyHits = {}
local bailoutIntent = null
local objectiveSerial = 0
let bombingWatches = {}
let pendingBombing = {}
let airBombingLoadouts = {}
let airBombingLives = {}
let isStandardAirMode = @(active) active?.modeRules.eventId == null
  && ["offline_aviation_arcade", "offline_aviation_realistic"].contains(active?.modeRules.id)
// Published rank factors through rank VII, Gaijin server update 10.11.2021.
let airBombingRankFactors = {
  arcade = [2.5, 2.1, 1.4, 0.85, 0.7, 0.65, 0.6],
  realistic = [1.7, 1.2, 1.1, 1.0, 0.85, 0.75, 0.65]
}
let bombingScoreRemainders = {}
local nextBombingAt = 0.0
local nativeWeaponAuditCount = 0
let scoutingCodes = {scout = EXP_EVENT_SCOUT, scout_critical = EXP_EVENT_SCOUT_CRITICAL_HIT,
  scout_kill = EXP_EVENT_SCOUT_KILL, scout_kill_unknown = EXP_EVENT_SCOUT_KILL_UNKNOWN}
let scoutMarks = {}
let scoutAttempts = {}
let scoutRechecks = {}
let eidNumber = @(eid) eid.tostring().tointeger() & 0xffffffff
let scoutSnapshot = nativeBlocks?.get_local_scouting_state
local nextScoutAt = 0.0
let nativeDeathReports = []
let nuclearUnits = {}
local firstEnemyKill = null
let isActive = @() profile.enabled && isInFlight() && profile.getProfile()?.activeBattle != null
let crashCandidates = {}
let crashDeaths = {}
let crashWatches = {}
let crashReported = {}

function setRosterDeathTickets(mission) {
  rosterDeathTickets = null
  let active = profile.getProfile()?.activeBattle
  let mode = active?.modeRules
  let multiplier = mission?.deathPenaltyMul ?? 0.0
  if (mode?.map == null || mode?.eventId != null || !["aviation", "fleet"].contains(mode.group)
      || !(mission?.gt_mp_tickets ?? false) || multiplier <= 0.0)
    return
  let gameplay = DataBlock()
  if (!gameplay.tryLoad("config/gameplay.blk", true))
    return
  let penalty = mission?.ctaDeathTicketPenalty ?? gameplay?.cta.ctaDeathTicketPenalty ?? 0
  rosterDeathTickets = {battle = active.id, amount = (penalty * multiplier).tointeger()}
}

function debitAirObjective(team, rule, kind, actor) {
  if (rule == null || ![1, 2].contains(team))
    return
  ecs.g_entity_mgr.createEntity("wtoffline_team_ticket_request", {
    wtoffline_tickets__team = team,
    wtoffline_tickets__amount = rule.amount,
    wtoffline_tickets__allowBuilder = true,
    wtoffline_tickets__percent = rule.percent,
    wtoffline_tickets__valueVar = rule.valueVar
  })
  log($"WTOFFLINE air objective tickets kind={kind} team={team} actor={actor} amount={rule.amount} percent={rule.percent} var={rule.valueVar}")
}

// Translate between native EC teams and the local-first offline roster.
function ecRosterTeam(team) {
  if (team != 1 && team != 2)
    return team
  return profile.getProfile()?.activeBattle.modeRules.navalECArmy == 2 ? 3 - team : team
}

function debitRosterDeath(victim) {
  if ((rosterDeathTickets?.amount ?? 0) <= 0 || victim.isLocal || (victim?.isWorldAI ?? false))
    return
  let active = profile.getProfile()?.activeBattle
  if (active?.id != rosterDeathTickets.battle || (active?.deploymentPending ?? true))
    return
  let side = active.botPlan.teams.findvalue(@(team) team.army == ecRosterTeam(victim.team))
  if (side?.players.findvalue(@(bot) bot.actor == victim.actorName && bot.unit == victim.aircraftName) == null)
    return
  // The native death debit covers registered player-controlled units. Offline
  // roster bots are mission actors. Map objectives debit separately.
  ecs.g_entity_mgr.createEntity("wtoffline_team_ticket_request", {
    wtoffline_tickets__team = victim.team,
    wtoffline_tickets__amount = rosterDeathTickets.amount,
    wtoffline_tickets__allowBuilder = true
  })
  log($"WTOFFLINE roster death tickets team={victim.team} actor={victim.actorName} amount={rosterDeathTickets.amount}")
}

function supportIdentity(eid) {
  local result = null
  supportControls(function(_request, comp) {
    if (comp.wtoffline_control__phase >= 2 && comp.wtoffline_control__planeEid == eid)
      result = comp
  })
  return result
}

function controlledActor() {
  local actor = "player"
  supportControls(function(_request, comp) {
    if (comp.wtoffline_control__phase == 2)
      actor = SUPPORT_ACTOR
  })
  return actor
}

function entityRow(eid) {
  let participant = rows.findvalue(@(row) row.eid == eid) ?? previousEntities?[eid.tostring()]
  if (participant != null || eid == ecs.INVALID_ENTITY_ID)
    return participant
  let key = eid.tostring()
  if (profile.getProfile()?.activeBattle.modeRules.squadSorties ?? false) {
    let root = infantryMemberRoots?[key] ?? infantryMembers(eid, @(_, c) c.inf_squad__root)
    if (root != null && root != ecs.INVALID_ENTITY_ID && root != eid) {
      let owner = rows.findvalue(@(r) r.eid == root) ?? previousEntities?[root.tostring()]
      if (owner != null)
        return owner.__merge({eid, infantryRoot=root, counterRow=owner?.counterRow ?? owner,
          projectileOwner=ecs.INVALID_ENTITY_ID, projectileName="", projectileAction=""})
    }
  }
  if (key in worldEntities)
    return worldEntities[key]
  // Airfield AA and original ground targets are physical units, not online
  // participants. Resolve the exact authoritative offender EID for presentation
  // without inserting another player, name or score row into the 16/24 roster.
  units(function(actual, comp) {
    if (actual != eid || ![1, 2].contains(comp.team) || comp.unit__className == "")
      return
    let full = comp.unit__className
    let slash = full.indexof("/")
    let unit = slash == null ? full : full.slice(slash + 1)
    // World actors have no participant UID. A separate namespace prevents an
    // engine UID/control handoff from merging their contribution with a player.
    worldEntities[key] <- {eid, uid = -1 - eidNumber(eid), team = comp.team, aircraftName = unit,
      actorName = comp.unit__missionName, isLocal = false, isWorldAI = true,
      isDead = false, kills = 0, deaths = 0, airKills = 0, groundKills = 0, navalKills = 0,
      assists = 0, captures = 0, score = 0, scoreForExpEvents = {}, criticals = 0,
      lastCaptureAt = -100.0, bombs = comp.wtoffline_life__bombs, nativePos = null,
      projectileOwner = comp.wtoffline_life__projectileOwner, projectileAction = comp.wtoffline_life__projectileAction, projectileName = comp.wtoffline_life__projectileName}
    log($"WTOFFLINE physical world AI identity eid={eid} actor={comp.unit__missionName} unit={unit} team={comp.team}")
  })
  return worldEntities?[key]
}

// The plane is still the physical attacker for damage/ammunition/display, while
// counters and the reward ledger use the parent ship's active life. Never map
// the floatplane's own death onto the parent ship.
function controlledVehicleRow(eid) {
  let binding = controlledVehicles?[eid.tostring()]
  if (binding == null)
    return null
  let parent = binding.owner
  if (parent == null || parent.isDead)
    return null
  let physical = entityRow(eid)
  if (physical == null)
    return null
  return physical.__merge({eid, team = parent.team, uid = parent.uid, isLocal = parent.isLocal,
    actorName = parent.actorName, isWorldAI = false, counterRow = parent, rewardRow = parent,
    controlParentEid = parent.eid, controlledVehicle = true})
}

// Keep the physical launcher for damage and ammunition and credit the pilot of
// the radar vehicle that deployed it. Player and AI placement use separate paths.
function offenderRow(eid) {
  let controlled = controlledVehicleRow(eid)
  if (controlled != null)
    return controlled
  let component = entityRow(eid)
  if (component == null)
    return null
  local masterEid = ecs.INVALID_ENTITY_ID
  samComponents(eid, function(_eid, data) { masterEid = data.wtoffline_sam_launcher__master })
  let playerLauncher = playerSamLaunchers?[eid.tostring()]
  if (masterEid == ecs.INVALID_ENTITY_ID)
    masterEid = playerLauncher?.masterEid ?? ecs.INVALID_ENTITY_ID
  if (masterEid == ecs.INVALID_ENTITY_ID)
    return component
  let owner = entityRow(masterEid)
  if (owner == null || owner.team != component.team || (owner?.isWorldAI ?? false))
    return component
  return component.__merge({uid = owner.uid, actorName = owner.actorName, aircraftName = owner.aircraftName,
    isLocal = owner.isLocal, samLauncherUnitName = component.aircraftName, samMasterEid = masterEid,
    samMasterLifeIndex = playerLauncher?.lifeIndex, isWorldAI = false, counterRow = owner?.counterRow ?? owner})
}

// A projectile keeps the exact old full EID after its owner changes vehicle.
// Identity/model facts are frozen, while counters remain on that participant.
let lifeStats = {}
local lifeNoticeSerial = 0
let lifeFields = ["score", "airKills", "groundKills", "navalKills", "humanKills",
    "aiKills", "aiGroundKills", "aiNavalKills", "assists", "aiAssists", "captures", "infantryKills"]
let physicalSource = @(row) row?.samMasterEid ?? row?.infantryRoot ?? row.eid

function getLifeStats(row) {
  let key = physicalSource(row).tostring()
  if (!(key in lifeStats))
    lifeStats[key] <- {startedAt = null}
  return lifeStats[key]
}

function clearLifeNotification() {
  lifeNoticeSerial++
  eventbus_send("offlinePlayerLifeStatsClear", {})
}

let countersFor = @(row) row?.counterRow ?? row
function addCounter(row, field, amount = 1) {
  let counters = countersFor(row)
  counters[field] <- (counters?[field] ?? 0) + amount
  if (row.isLocal && lifeFields.contains(field)) {
    let life = getLifeStats(row)
    life[field] <- (life?[field] ?? 0) + amount
  }
}

function addKillCounters(row, group, world) {
  if (world) {
    addCounter(row, ["aviation", "helicopters"].contains(group) ? "aiKills"
      : ["boats", "ships"].contains(group) ? "aiNavalKills" : "aiGroundKills")
    return
  }
  addCounter(row, "kills")
  addCounter(row, group == "human" ? "humanKills"
    : ["aviation", "helicopters"].contains(group) ? "airKills"
    : ["boats", "ships"].contains(group) ? "navalKills" : "groundKills")
}

function localTotals() {
  let result = {kills = 0, deaths = 0, airKills = 0, groundKills = 0, navalKills = 0,
    aiKills = 0, aiGroundKills = 0, aiNavalKills = 0, aiAssists = 0,
    groundAirKills = 0, humanKills = 0, assists = 0, scoutKills = 0, captures = 0, score = 0, scoreForExpEvents = {}}
  foreach (row in rows) {
    if (!row.isLocal)
      continue
    foreach (field in ["kills", "deaths", "airKills", "groundKills", "navalKills", "assists", "captures", "score"])
      result[field] += row[field]
    result.scoutKills += row?.scoutKills ?? 0
    result.groundAirKills += row?.groundAirKills ?? 0
    result.humanKills += row?.humanKills ?? 0
    foreach (field in ["aiKills", "aiGroundKills", "aiNavalKills", "aiAssists"])
      result[field] += row?[field] ?? 0
    result.shipSevereDamage <- (result?.shipSevereDamage ?? 0) + (row?.shipSevereDamage ?? 0)
    foreach (key, amount in row.scoreForExpEvents)
      result.scoreForExpEvents[key] <- (result.scoreForExpEvents?[key] ?? 0) + amount
  }
  let saved = profile.getProfile()?.activeBattle.scoutProgress.scores
  result.scoutKills += profile.getProfile()?.activeBattle.scoutProgress.kills ?? 0
  foreach (kind, code in scoutingCodes) {
    let points = saved?[kind] ?? 0
    if (points > 0) {
      result.score += points
      let key = $"event{code}"
      result.scoreForExpEvents[key] <- (result.scoreForExpEvents?[key] ?? 0) + points
    }
  }
  return result
}

function resultFromCounters(total) {
  let killCounts = {air = total.airKills, ground = total.groundKills, naval = total.navalKills}
  if (profile.getProfile()?.activeBattle.modeRules.infantryUnits != null)
    killCounts.human <- total.humanKills
  return {kills = total.kills, deaths = total.deaths,
    actionCounters = {score = total.score, assists = total.assists, captures = total.captures},
    killCounts, aiKillCounts = {air = total.aiKills, ground = total.aiGroundKills, naval = total.aiNavalKills}}
}

let sourceEid = @(row) eidNumber(physicalSource(row))

function sourceLife(active, row) {
  let fullEid = sourceEid(row)
  let samIndex = row?.samMasterLifeIndex
  let samLife = samIndex == null ? null : active?.lives?[samIndex]
  if (samLife != null && samLife.unit == row.aircraftName && (samLife?.nativeEid ?? fullEid) == fullEid)
    return samIndex
  let flight = active?.supportFlights?[fullEid.tostring()]
  if (flight != null && flight.unit == row.aircraftName)
    return flight.lifeIndex
  let pending = active?.supportControl
  if (pending?.phase == "reserved" && pending.unit == row.aircraftName
      && pending.planeActor == row.actorName && supportIdentity(row.eid) != null)
    return pending.fromLifeIndex + 1
  local index = null
  foreach (i, life in active?.lives ?? [])
    if (life.unit == row.aircraftName && (life?.nativeEid == fullEid
        || (life?.nativeEid == null && row.actorName == "player" && !(life?.temporarySupport ?? false))))
      index = i
  return index
}

function airBombingEconomy(unitName, weapon, active) {
  let nativeEconomy = require("%appGlobals/econWeaponUtils.nut")
  let customWeapons = spawnPoints.customPreset(unitName, weapon).presetWeapons
  let weaponDamage = nativeEconomy.getWeaponDamage(unitName, weapon, customWeapons)
  let rank = require("%scripts/dagui_library.nut").getAircraftByName(unitName)?.rank ?? 0
  let ranks = airBombingRankFactors?[active.difficulty]
  let rankFactor = rank > 0 && ranks != null ? ranks?[rank - 1] : null
  return {presetFactor = nativeEconomy.getPresetRewardMul(unitName, weaponDamage), rankFactor}
}

// BH2: register once for the module, not once per vehicle. Only a complete,
// ordered packet followed by an actor-specific commit reaches the ledger.
let bh2 = { next = 0, word = 0, check = 0 }
function resetBH2() {
  bh2.next = 0
  bh2.word = 0
  bh2.check = 0
}
function bindBH2Digit(index, digit) {
  eventbus_subscribe($"WTOFFLINE_BH2_{index}_{digit}", function(...) {
    if (index == 0)
      resetBH2()
    if (index != bh2.next) {
      resetBH2()
      return
    }
    if (index < 7)
      bh2.word = bh2.word | (digit << (4 * index))
    bh2.check = bh2.check ^ digit
    bh2.next++
  })
}
for (local posBH2 = 0; posBH2 < 8; posBH2++)
  for (local nibBH2 = 0; nibBH2 < 16; nibBH2++)
    bindBH2Digit(posBH2, nibBH2)
function takeBH2(actorId) {
  local check = bh2.check
  let word = bh2.word
  let ready = bh2.next == 8
  resetBH2()
  for (local i = 0; i < 8; i++)
    check = check ^ ((actorId >> (4 * i)) & 15)
  let amount = word & 0x7ffffff
  if (!ready || check != 0 || amount <= 0 || amount > 100000000)
    return null
  return (word & 0x8000000) != 0 ? -amount / 100000000.0 : amount / 100000000.0
}

log("WTOFFLINE BaseHit v2 listener ready")
function watchNativeBombing(row) {
  if ((row?.isWorldAI ?? false) || !["aviation", "helicopters"].contains(unitGroup(row.aircraftName)))
    return
  let eid = row.eid
  let key = eid.tostring()
  if (key in bombingWatches)
    return
  let active = profile.getProfile()?.activeBattle
  if (!row.isLocal) {
    let bot = active?.botPlan.teams.reduce(@(found, team) found
      ?? team.players.findvalue(@(item) item.actor == row.actorName && item.unit == row.aircraftName), null)
    if (bot == null || !isStandardAirMode(active))
      return
    airBombingLoadouts[$"bot:{key}"] <- airBombingEconomy(row.aircraftName, bot.weapon, active)
  }
  let expectedBattle = battleId
  let name = $"WTOFFLINE_BH2_commit_{format("%08x", eidNumber(eid))}"
  let callback = function(...) {
    let value = takeBH2(eidNumber(eid))
    if (!isActive() || battleId != expectedBattle || !["float", "integer"].contains(typeof value))
      return
    let damage = fabs(value)
    if (!(damage > 0.0 && damage <= 1.0))
      return
    let destroyed = value < 0
    if (destroyed) {
      // Negative damage is the one real HP-to-zero transition. Debit here
      // independently of deferred score, rewards and sortie settlement.
      let battle = profile.getProfile()?.activeBattle
      let team = 3 - row.team
      debitAirObjective(team, airTickets.baseRule(battle, team), "base", row.actorName)
    }
    let batchKey = $"{key}:{destroyed}"
    if (!(batchKey in pendingBombing))
      pendingBombing[batchKey] <- {eid, damage = 0.0, destroyed = 0}
    pendingBombing[batchKey].damage += damage
    if (destroyed)
      pendingBombing[batchKey].destroyed++
  }
  bombingWatches[key] <- {name, callback}
  eventbus_subscribe(name, callback)
}

function flushNativeBombing(final = false) {
  let active = profile.getProfile()?.activeBattle
  if (active?.id != battleId || !(active?.useActionRewards ?? false) || pendingBombing.len() == 0)
    return
  foreach (key in pendingBombing.keys()) {
    let batch = pendingBombing[key]
    let row = entityRow(batch.eid)
    let lifeIndex = row?.isLocal == true
      ? (airBombingLives?[eidNumber(batch.eid)] ?? sourceLife(active, row)) : null
    if (row == null || (row.isLocal && lifeIndex == null)) {
      if (final)
        pendingBombing.$rawdelete(key)
      continue
    }
    let sourceEconomy = airBombingLoadouts?[row.isLocal ? lifeIndex : $"bot:{row.eid}"]
    let fallbackBaseScore = batch.damage * 450 + 100 * batch.destroyed
    // The native preset multiplier applies to both score and payment. Rank
    // changes are score-only. Preserve the existing baseline beyond known ranks.
    let rewardScore = fallbackBaseScore * (sourceEconomy?.presetFactor ?? 1.0)
    let rawScore = rewardScore * (sourceEconomy?.rankFactor ?? 1.0) + (bombingScoreRemainders?[key] ?? 0.0)
    let score = clamp((rawScore + 0.5).tointeger(), final ? 1 : 0, 10000)
    if (score == 0)
      continue
    pendingBombing.$rawdelete(key)
    bombingScoreRemainders[key] <- clamp(rawScore - score, -0.5, 0.5)
    let destroyed = batch.destroyed > 0
    let code = destroyed ? EXP_EVENT_DESTROY_ZONE : EXP_EVENT_DAMAGE_ZONE
    let kind = destroyed ? "destroy_zone" : "damage_zone"
    let counters = countersFor(row)
    let scoreKey = $"event{code}"
    addCounter(row, "score", score)
    counters.scoreForExpEvents[scoreKey] <- (counters.scoreForExpEvents?[scoreKey] ?? 0) + score
    // The native hook reports actual damage for roster bots as well as the
    // local player. Credit their own persistent match row, never the user's
    // currency ledger, and retain original preset/rank score multipliers.
    if (!row.isLocal) {
      log($"WTOFFLINE native bot base hit actor={row.actorName} kind={kind} damageFraction={batch.damage} score={score}")
      continue
    }
    let eventId = $"{battleId}:base-hit:{eidNumber(batch.eid)}:{objectiveSerial++}"
    let action = {battleId, eventId, kind, unit = row.aircraftName, target = row.aircraftName, score,
      nativeZoneDamageFraction = batch.damage, lifeIndex,
      nativeEid = eidNumber(batch.eid), time = get_mission_time()}
    if (sourceEconomy != null)
      action.airBombingRewardScore <- clamp(rewardScore, 0.0, 10000.0)
    profile.applyCommand("record_action", action, function(success, result) {
      let reward = success ? result.profile?.activeBattle.actionRewards?[eventId] : null
      if (reward != null && isActive() && profile.getProfile()?.activeBattle.id == action.battleId)
        eventbus_send("offlineCombatReward", {messageCode = code,
          counter = max(1, batch.destroyed), offlineCombat = true,
          warpoints = reward.silver, experience = reward.experience})
    })
    log($"WTOFFLINE native base hit kind={kind} damageFraction={batch.damage} score={score} source={batch.eid}")
  }
}

function matchPhysicalCrash(key) {
  let candidate = crashCandidates?[key]
  let death = crashDeaths?[key]
  if (candidate == null || death == null || key in crashReported || !isActive()
      || fabs(candidate - death.time) > 1.0)
    return
  // This joins a proven physical-crash callback and the exact entity's actual
  // dead transition. No reaction is generated from an unknown attacker alone.
  crashReported[key] <- true
  profile.applyCommand("record_air_crash", {battleId, eventId = $"{battleId}:aircrash:{key}",
    army = death.army, time = death.time, nativePhysicalCrash = true,
    liveBotIds = death.liveBotIds, victimBotId = death.victimBotId})
}

function watchPhysicalCrash(row) {
  let key = row.eid.tostring()
  if (key in crashWatches || !["aviation", "helicopters"].contains(profile.getUnitGroup(row.aircraftName)))
    return
  let expectedBattle = battleId
  let name = $"WTOFFLINE_AirCrash_{format("%08x", key.tointeger() & 0xffffffff)}"
  let callback = function(_) {
    if (!isActive() || battleId != expectedBattle)
      return
    crashCandidates[key] <- get_mission_time()
    matchPhysicalCrash(key)
  }
  crashWatches[key] <- {name, callback}
  eventbus_subscribe(name, callback)
}

function isNuclearUnit(name, actor) {
  let active = profile.getProfile()?.activeBattle
  let bot = active?.botPlan.teams.reduce(@(found, side) found
    ?? side.players.findvalue(@(player) player.actor == actor), null)
  if ((bot != null && bot.unit != name) || (bot == null && actor != "player" && actor != SUPPORT_ACTOR))
    return false
  // Do not classify a normal aircraft from an unused nuclear-capable preset.
  // The observed model and the actual selected mission preset must agree.
  let weapon = bot != null ? (bot?.weapon ?? "") : spawnPoints.offerFor(name)?.weapon ?? ""
  if (weapon == "")
    return false
  let definition = require("%scripts/offline/blkgetters.nut").get_wpcost_blk()?[name].weapons?[weapon]
  return (definition?.totalNuclearYield ?? 0.0) > 0.0
    || (bot != null ? bot?.selectedRole == "nuclear"
      : spawnPoints.offerFor(name)?.kind == "nuclear")
}

function airSituation(team) {
  let result = {friendlyNuclearActive = false, enemyNuclearActive = false, enemyAirActive = false,
    friendlyNuclearActor = null, enemyNuclearActor = null, liveBotIds = []}
  let active = profile.getProfile()?.activeBattle
  // Only native-observed living actors count, never a planned next sortie.
  foreach (row in rows) {
    if (row.isDead)
      continue
    let bot = active?.botPlan.teams.reduce(@(found, side) found
      ?? side.players.findvalue(@(player) player.actor == row.actorName), null)
    if (bot != null && bot.unit == row.aircraftName && !(bot?.departed ?? false))
      result.liveBotIds.append(bot.id)
    if (!["aviation", "helicopters"].contains(profile.getUnitGroup(row.aircraftName)))
      continue
    let nuclear = isNuclearUnit(row.aircraftName, row.actorName)
    if (row.team == team) {
      result.friendlyNuclearActive = result.friendlyNuclearActive || nuclear
      if (nuclear && result.friendlyNuclearActor == null)
        result.friendlyNuclearActor = row.actorName
    }
    else {
      result.enemyAirActive = true
      result.enemyNuclearActive = result.enemyNuclearActive || nuclear
      if (nuclear && result.enemyNuclearActor == null)
        result.enemyNuclearActor = row.actorName
    }
  }
  return result
}

function resetIfChanged() {
  let current = profile.getProfile()?.activeBattle
  if (current != null && projectileIndexBattle != current.id && isInFlight()) {
    ecs.g_entity_mgr.createEntity("wtoffline_projectile_index", {})
    if (current?.passTasks != null)
      ecs.g_entity_mgr.createEntity("wtoffline_pass_observer", {})
    projectileIndexBattle = current.id
  }
  if (current?.id == battleId)
    return
  battleId = current?.id
  clearLifeNotification()
  lifeStats.clear()
  battleMarkers.clearDeathMarkers()
  rows.clear()
  defenseRoster = []
  lastRosterCount = -1
  actorAliases.clear()
  controlledVehicles.clear()
  if (current?.modeRules.cooperative ?? false) {
    let wing = current.modeRules.playerWing
    actorAliases[$"{wing}01"] <- "player"
    actorAliases[$"{wing}01_0"] <- "player"
    foreach (team in current.botPlan.teams)
      foreach (bot in team.players) {
        actorAliases[bot.actor] <- bot.actor
        actorAliases[$"{bot.actor}_0"] <- bot.actor
      }
  }
  else if (["offline_aviation_arcade", "offline_aviation_realistic",
      "offline_fleet_arcade", "offline_fleet_realistic"].contains(current?.modeRules.id) || current?.modeRules.eventId == "great_war" || current?.modeRules.infantryUnits != null)
    foreach (team in current.botPlan.teams)
      foreach (bot in team.players)
        actorAliases[$"{bot.actor}_0"] <- bot.actor
  previousEntities.clear()
  playerSamLaunchers.clear()
  infantryMemberRoots.clear()
  worldEntities.clear()
  seenDeaths.clear()
  seenRecords.clear()
  creditedInfantry.clear()
  contributors.clear()
  severeOwners.clear()
  navalSevereOwners.clear()
  fatalFeedback.clear()
  passSupport.clear()
  capturedZones.clear()
  usedUnits.clear()
  receivedDamageAt.clear()
  recentEnemyHits.clear()
  bailoutIntent = null
  objectiveSerial = 0
  nextBombingAt = 0.0
  foreach (watch in bombingWatches)
    eventbus_unsubscribe(watch.name, watch.callback)
  resetBH2()
  bombingWatches.clear()
  pendingBombing.clear()
  airBombingLoadouts.clear()
  airBombingLives.clear()
  bombingScoreRemainders.clear()
  nativeWeaponAuditCount = 0
  scoutMarks.clear()
  scoutAttempts.clear()
  scoutRechecks.clear()
  nextScoutAt = 0.0
  nativeDeathReports.clear()
  firstEnemyKill = null
  foreach (watch in crashWatches)
    eventbus_unsubscribe(watch.name, watch.callback)
  crashWatches.clear()
  crashCandidates.clear()
  crashDeaths.clear()
  crashReported.clear()
  if (current?.unit != null)
    foreach (life in current?.lives ?? [{unit = current.unit}])
      if (!(current?.deploymentPending ?? false))
        usedUnits.append(life.unit)
}


// The launcher retains its physical EID for projectile attribution. Its owner's
// roster ID supplies the name, while the physical launcher supplies the model.
function killFeedPlayerId(row, localPlayer) {
  if (!killFeedPolicy.isParticipant(row))
    return -1
  let participant = row?.samLauncherUnitName == null ? row : countersFor(row)
  return participant.isLocal ? (localPlayer?.id ?? -1) : 1000 + participant.uid
}

function killFeedSquadNickname(active, row) {
  let state = active.battleSquadState
  if (!killFeedPolicy.isParticipant(row) || row.isLocal || ecRosterTeam(row.team) != state?.members.player.team)
    return ""
  let participant = countersFor(row)
  let side = active.botPlan.teams.findvalue(@(team) team.army == ecRosterTeam(row.team))
  let bot = side?.players.findvalue(@(entry) entry.actor == participant.actorName)
  let {isLocalSquadmate} = require("%scripts/offline/squads.nut")
  return isLocalSquadmate(state, bot?.id) ? (bot?.name ?? "") : ""
}

function withKillFeedSquadNicknames(data, offender, victim) {
  let active = profile.getProfile()?.activeBattle
  if (active?.id == null || active.id != battleId || active?.battleSquadState == null)
    return data
  let killer = killFeedSquadNickname(active, offender)
  let killed = killFeedSquadNickname(active, victim)
  if (killer == "" && killed == "")
    return data
  return data.__merge({offlineKillerSquadNickname = killer, offlineVictimSquadNickname = killed})
}

let killFeedUnitName = @(row) row?.samLauncherUnitName ?? row?.aircraftName ?? ""

function killFeedUnitLabel(row) {
  if (row == null)
    return ""
  let name = killFeedUnitName(row)
  if (row?.isWorldAI ?? false)
    return loc($"structures/{name}_1", loc($"{name}_1", loc($"{name}_0", loc("unit"))))
  return loc($"{name}_1")
}

function sendDeathMessage(message, snapshot, currentBattle) {
  if (!isActive() || battleId != currentBattle)
    return
  // Objective aircraft are not player-death events. Their mission score and
  // paid objective prompt were recorded separately; do not transport a hidden
  // player-kill message that another consumer could later interpret as one.
  if ((message?.offlineCombat ?? false) && !killFeedPolicy.shouldShow(message, false, false, false))
    return
  // Snapshot carries full generation-aware identities frozen at actual death.
  // Model/team and a later mutable roster row cannot identify the attacker.
  let report = nativeDeathReports.findvalue(@(item)
    killFeedPolicy.canMergeNative(snapshot, item, get_mission_time()))
  if (report != null) {
    // Exact native metadata can fill a missing field; it must not replace an
    // already captured real damage projectile with another hit's ammunition.
    if ((message?.killerProjectileName ?? "") == "") {
      if ((report.data?.killerProjectileName ?? "") != "")
        message.killerProjectileName <- report.data.killerProjectileName
      if (message.action != "crash" && killFeedPolicy.isAmmoAction(report.data?.action))
        message.action = report.data.action
    }
    if (report.data?.deathReason != null)
      message.deathReason <- report.data.deathReason
    foreach (key in ["weaponEcsTemplateName", "weaponModEcsTemplateNames"])
      if (report.data?[key] != null)
        message[key] <- report.data[key]
    nativeDeathReports.remove(nativeDeathReports.indexof(report))
  }
  log($"WTOFFLINE delivered kill feed {object_to_json_string(message)}")
  eventbus_send("offlineCombatKill", message)
}

function getCrewUnits() {
  let p = profile.getProfile()
  if ((p?.activeBattle.modeRules.eventId == "great_war" || p?.activeBattle.modeRules.infantryUnits != null
      || (p?.activeBattle.modeRules.nuclearEscalation ?? false)) && isActive())
    return clone p.activeBattle.modeRules.lineup
  let group = p?.activeBattle.crewGroup ?? p?.group ?? "army"
  let result = (p?.crewGroups?[group] ?? [])
    .filter(@(name) name != "" && profile.isOwned(name))
  foreach (offer in spawnPoints.slotOffers())
    if (!result.contains(offer.unit))
      result.append(offer.unit)
  return result
}

function rememberAirBombingLoadout(unitName, weapon) {
  let active = profile.getProfile()?.activeBattle
  if (!isStandardAirMode(active))
    return
  resetIfChanged()
  let lifeIndex = active.lives.len() - 1
  if (active.lives?[lifeIndex]?.unit != unitName)
    return
  // Native spawn code has already installed the selected custom definition.
  let nativeEconomy = require("%appGlobals/econWeaponUtils.nut")
  let customWeapons = spawnPoints.customPreset(unitName, weapon).presetWeapons
  let weaponDamage = nativeEconomy.getWeaponDamage(unitName, weapon, customWeapons)
  let rank = require("%scripts/dagui_library.nut").getAircraftByName(unitName)?.rank ?? 0
  let ranks = airBombingRankFactors?[active.difficulty]
  let rankFactor = rank > 0 && ranks != null ? ranks?[rank - 1] : null
  airBombingLoadouts[lifeIndex] <- {
    presetFactor = nativeEconomy.getPresetRewardMul(unitName, weaponDamage),
    rankFactor
  }
}

function infantryUsesLeft(active, name) {
  if (!(active?.modeRules.lineup.contains(name) ?? false))
    return 0
  return max(0, (active.modeRules.infantryUnits?[name]?.uses ?? 0)
    - active.lives.filter(@(life) life.unit == name).len())
}

function canSpawn(name) {
  resetIfChanged()
  let active = profile.getProfile()?.activeBattle
  let rules = active?.modeRules
  if (rules?.customSettings != null) {
    if (!isActive() || !rules.lineup.contains(name))
      return false
    let limit = rules.customSettings.maxRespawns
    let lives = active.deploymentPending ? [] : active.lives
    return limit == -1 ? lives.findvalue(@(life) life.unit == name) == null
      : limit == -2 || lives.len() < limit
  }
  if (rules?.infantryUnits != null)
    return isActive() && infantryUsesLeft(active, name) > 0
  // Naval EC: the server already filtered the lineup. No crew uses or spare limits.
  if (rules?.navalEC ?? false) {
    if (!isActive() || !rules.lineup.contains(name) || !spawnPoints.enabled())
      return false
    let ecPrice = spawnPoints.cost(name)
    return ecPrice != null && ecPrice >= 0 && ecPrice <= spawnPoints.balance()
  }
  if (!backups.navalAircraftAllowed(name, rules))
    return false
  if (rules?.eventId == "great_war")
    return isActive() && rules.lineup.contains(name) && !usedUnits.contains(name)
  if (rules?.nuclearEscalation ?? false) {
    // Online Nuclear Escalation is lineup-based and allows unlimited respawns.
    // Offline imports the legacy TDM event (unlimited respawns, B-52H/Tu-95M
    // stages). Let the player use every aircraft in the current air lineup,
    // any number of times: bypass usedUnits, backups and the air-RB one-life
    // branch below.
    if (!isActive() || !rules.lineup.contains(name))
      return false
    return true
  }
  if (spawnPoints.enabled()) {
    if (!isActive() || (usedUnits.contains(name) && !backups.eligible(name)))
      return false
    let offer = spawnPoints.offerFor(name)
    if (offer != null)
      return !(active?.deploymentPending ?? false) && spawnPoints.balance() >= max(offer.cost, offer?.showAt ?? 0)
    if (!rules.lineup.contains(name))
      return false
    let price = spawnPoints.cost(name, null, [], {addWeaponMul = false, addBulletMul = false})
    return price != null && price <= spawnPoints.balance()
  }
  if (rules != null) {
    if (!isActive() || !rules.lineup.contains(name) || (usedUnits.contains(name)
        && !backups.isFreeNavalReserve(name, rules) && !backups.eligible(name)))
      return false
    if (rules.id == "offline_aviation_realistic")
      return usedUnits.len() == 0 && name == rules.unit
    if (rules.group == "fleet") {
      let air = profile.getUnitGroup(name) == "aviation"
      return active.lives.filter(@(life) !(life?.resumedSupport ?? false)
        && (profile.getUnitGroup(life.unit) == "aviation") == air).len() < (air ? 2 : 3)
    }
    return rules.maxLives == 0 || active.lives.filter(@(life) !(life?.resumedSupport ?? false)).len() < rules.maxLives
  }
  let group = active?.crewGroup ?? profile.getProfile()?.group ?? "army"
  let allowed = {army = ["army"], aviation = ["aviation"], helicopters = ["helicopters"], fleet = ["boats", "ships"]}?[group] ?? []
  if (group == "army" && ["realistic", "simulator"].contains(active?.difficulty))
    allowed.extend(["aviation", "helicopters"])
  return isActive() && getCrewUnits().indexof(name) != null && usedUnits.indexof(name) == null
    && allowed.contains(profile.getUnitGroup(name))
    && usedUnits.len() < 3
}

function canPreview(name) {
  resetIfChanged()
  let active = profile.getProfile()?.activeBattle
  // Keep unaffordable units visible for preview; only canSpawn permits deployment.
  if (active?.modeRules.navalEC ?? false)
    return isActive() && active.modeRules.lineup.contains(name) && spawnPoints.cost(name) != null
  if (spawnPoints.enabled())
    return isActive() && (!usedUnits.contains(name) || backups.eligible(name))
      && (spawnPoints.offerFor(name) != null || active.modeRules.lineup.contains(name))
  return canSpawn(name)
}

function readyMask() {
  local mask = 0
  let country = profile.getLocalPlayerCountry()
  let crews = profile.getCrews().findvalue(@(value) value.country == country)?.crews ?? []
  foreach (crew in crews)
    if (canSpawn(crew.aircraft ?? ""))
      mask = mask | (1 << crew.idInCountry)
  return mask
}

function markSpawned(name) {
  resetIfChanged()
  if (usedUnits.indexof(name) == null)
    usedUnits.append(name)
}

function botName(row) {
  let side = ecRosterTeam(row.team) == 1 ? "ally" : "enemy"
  let team = profile.getProfile()?.activeBattle.botPlan.teams.findvalue(@(value) value.name == side)
  let assigned = team?.players.findvalue(@(bot) bot?.actor == row.actorName)
  if (assigned != null)
    return assigned.name
  local index = 0
  foreach (uid, candidate in rows)
    if (!candidate.isLocal && candidate.team == row.team && uid < row.uid)
      index++
  return team?.players?[index].name ?? $"Player{row.uid}"
}


function collect() {
  resetIfChanged()
  let player = get_local_mplayer()
  if (!isActive() || player == null)
    return
  let observed = {}
  let active = profile.getProfile()?.activeBattle
  units(function(eid, comp) {
    let nativeName = comp.unit__missionName
    let name = nativeName == "player_0" ? "player" : actorAliases?[nativeName] ?? nativeName
    if (!(nativeName in actorAliases || name == "player" || name.startswith("enemy") || name.startswith("ally")))
      return
    let localSupport = (name == SUPPORT_ACTOR || name == $"{SUPPORT_ACTOR}_0") && supportIdentity(eid) != null
    if (active?.modeRules != null && name != "player" && !localSupport
        && active.botPlan.teams.findvalue(@(team) team.players.findvalue(@(bot) bot.actor == name) != null) == null)
      return
    let prior = rows.findvalue(@(value) value.actorName == name)
    local uid = localSupport ? SUPPORT_UID : prior?.uid ?? comp.uid
    if (uid < 0)
      return
    // Native UIDs may be recycled when control changes. Only the planned actor
    // owns a participant row; never overwrite another actor's counters by UID.
    if (prior == null && uid in rows && rows[uid].actorName != name) {
      uid = rows.reduce(@(highest, row) max(highest, row.uid), 0) + 1
      while (uid in rows || uid == SUPPORT_UID)
        uid++
    }
    observed[uid] <- true
    if (!(uid in rows)) {
      rows[uid] <- {uid, eid, kills = 0, deaths = 0, airKills = 0, groundKills = 0, navalKills = 0,
        assists = 0, captures = 0, score = 0, criticals = 0, scoreForExpEvents = {}, lastCaptureAt = -100.0}
      log($"WTOFFLINE native roster actor={name} uid={uid} eid={eid} team={comp.team}")
    }
    let fullName = comp.unit__className
    let separator = fullName.indexof("/")
    let aircraftName = separator == null ? fullName : fullName.slice(separator + 1)
    if (rows[uid].eid != eid) {
      let previous = clone rows[uid]
      previous.counterRow <- rows[uid]
      previous.isDead = true
      previousEntities[previous.eid.tostring()] <- previous
    }
    rows[uid].__update({eid, team = comp.team, aircraftName,
      isDead = !comp.wtoffline_life__alive || comp.inf_squad__exhausted, isDelayed = comp.wtoffline_life__delayed,
      readyToDie = comp.wtoffline_life__readyToDie,
      isLocal = name == "player" || localSupport,
      actorName = localSupport ? SUPPORT_ACTOR : name,
      bombs = comp.wtoffline_life__bombs, nativePos = comp.wtoffline_life__pos,
      combatAmmo = comp.wtoffline_life__combatAmmo, airHealth = comp.wtoffline_life__airHealth,
      nativeId = comp.wtoffline_life__nativeId, airRocketAmmo = comp.wtoffline_life__airRocketAmmo, missileSerial = comp.wtoffline_ai__airMissileSerial,
      missileTarget = comp.wtoffline_ai__airMissileTarget, airEvading = comp.wtoffline_ai__airEvading,
      scoutTarget = comp.ground_ai__candidate,
      projectileOwner = comp.wtoffline_life__projectileOwner,
      projectileAction = comp.wtoffline_life__projectileAction, projectileName = comp.wtoffline_life__projectileName})
    if (eid.tostring() in worldEntities)
      worldEntities.$rawdelete(eid.tostring())
    let currentRow = rows[uid]
    if (currentRow.isLocal && !currentRow.isDead && !currentRow.isDelayed) {
      let life = getLifeStats(currentRow)
      if (life.startedAt == null)
        life.startedAt = get_mission_time()
    }
    watchPhysicalCrash(rows[uid])
    watchNativeBombing(rows[uid])
    if (comp.wtoffline_life__alive && !comp.inf_squad__exhausted && eid.tostring() in seenDeaths
        && !((active?.modeRules.squadSorties ?? false) && active.modeRules.infantryUnits?[aircraftName]?.kind == "human"))
      seenDeaths.$rawdelete(eid.tostring())
  })
  if (active?.modeRules.squadSorties ?? false)
    infantrySquadRecords(function(_, rec) {
      let members = rec.inf_record__members.getAll()
      foreach (member in members)
        if (member != ecs.INVALID_ENTITY_ID && member != rec.inf_record__root)
          infantryMemberRoots[member.tostring()] <- rec.inf_record__root
      let row = rows.findvalue(@(r) r.eid == rec.inf_record__root)
      if (row == null)
        return
      if (rec.inf_record__spent) {
        row.isDead = true
        return
      }
      foreach (member in members)
        if (infantryMembers(member, @(_eid, c) c.isAlive && c.inf_squad__root == rec.inf_record__root)) {
          observed[row.uid] <- true
          row.isDead = false
          break
        }
    })
  // A destroyed/despawned entity must not remain an alive reservation merely
  // because its last roster row is retained for scores.
  foreach (uid, row in rows)
    if (!(uid in observed))
      row.isDead = true
}

function nativeParticipant(data, isVictim) {
  // The native HUD producer supplies the final killing Unit's full ECS ID.
  // Its generation must resolve exactly, including frozen previous lives.
  // An unknown or world-AI ID must never fall back to player ID/model guesses.
  if (!isVictim && "offlineKillerEid" in data) {
    let eid = data.offlineKillerEid
    if (typeof eid != "integer" || eid == ecs.INVALID_ENTITY_ID)
      return null
    let row = offenderRow(eidNumber(eid))
    return killFeedPolicy.isParticipant(row) ? row : null
  }
  let localPlayer = get_local_mplayer()
  let name = data?[isVictim ? "victimUnitName" : "unitName"]
  let team = data?[isVictim ? "victimTeam" : "team"]
  let playerId = data?[isVictim ? "victimPlayerId" : "playerId"]
  let label = data?[isVictim ? "victimUnitNameLoc" : "unitNameLoc"]
  let matches = rows.filter(function(row) {
    if (row.aircraftName != name || row.team != team)
      return false
    if (row.isLocal)
      return localPlayer != null && playerId == localPlayer.id
    // A planned actor's unique native name is identity evidence; its aircraft
    // model, team or online -1 ID alone cannot identify a PlayerAI.
    let bot = profile.getProfile()?.activeBattle.botPlan.teams.reduce(@(found, side) found
      ?? side.players.findvalue(@(item) item.actor == row.actorName), null)
    return bot != null && (!isVictim || (data?.withVictimPlayerName ?? false))
      && require("%scripts/offline/botidentity.nut").matchesNativeName(bot, label)
  })
  return matches.len() == 1 ? matches.values()[0] : null
}


// Metadata attribution is distinct from feed participant visibility. A native
// airfield/world-AA killer still supplies exact ammunition for a player death.
function nativeOffenderMetadataEid(data) {
  if ("offlineKillerEid" in data) {
    let eid = data.offlineKillerEid
    return typeof eid == "integer" && eid != ecs.INVALID_ENTITY_ID ? eidNumber(eid) : null
  }
  return nativeParticipant(data, false)?.eid
}

function isNativeVictimParticipant(data) {
  // For destroyed ammunition the native victimPlayerId is its owner's ID.
  // A projectile with owner 0 is not a death of the local player's aircraft.
  if ((data?.victimUnitName ?? "") == "")
    return false
  let localPlayer = get_local_mplayer()
  if (localPlayer != null && localPlayer.id >= 0 && data?.victimPlayerId == localPlayer.id)
    return true
  collect()
  return nativeParticipant(data, true) != null
}

function isNativeOffenderParticipant(data) {
  if ("offlineKillerEid" in data) {
    collect()
    return nativeParticipant(data, false) != null
  }
  let localPlayer = get_local_mplayer()
  if (localPlayer != null && localPlayer.id >= 0 && data?.playerId == localPlayer.id)
    return true
  collect()
  return nativeParticipant(data, false) != null
}


// Keep the original destruction event and projectile facts. Use the same
// positively identified participants for their roster and squad presentation.
function nativeMessageWithParticipant(data) {
  if (!("offlineKillerEid" in data))
    return data
  collect()
  let offender = nativeParticipant(data, false)
  let message = withKillFeedSquadNicknames(data, offender, nativeParticipant(data, true))
  let playerId = killFeedPlayerId(offender, get_local_mplayer())
  return playerId < 0 ? message : message.__merge({playerId})
}


eventbus_subscribe("offlineNativeDeathMetadata", function(data) {
  if (!isActive())
    return
  resetIfChanged()
  collect()
  let victim = nativeParticipant(data, true)
  if (victim == null)
    return
  let offenderEid = nativeOffenderMetadataEid(data)
  if (nativeDeathReports.len() >= 32)
    nativeDeathReports.remove(0)
  nativeDeathReports.append({data = clone data, victimEid = victim.eid,
    offenderEid, time = get_mission_time()})
})


function airDamageOwner(victim) {
  let diff = profile.getProfile()?.activeBattle.difficulty
  let rule = require("%scripts/offline/blkgetters.nut").get_game_params_blk().difficulty_settings.baseDifficulty?[diff == "realistic" ? "medium" : diff == "simulator" ? "hard" : "easy"]
  let timer = rule?.lastOffenderTimer ?? 0.0
  local hit = recentEnemyHits?[victim.eid.tostring()]
  local critical = null
  foreach (fact in contributors?[victim.eid.tostring()] ?? {}) {
    if (!(fact?.critical ?? false))
      continue
    let actual = entityRow(fact?.eid ?? ecs.INVALID_ENTITY_ID)
    if (actual == null || actual.team == victim.team || get_mission_time() - fact.time > (rule?.criticalOffenderPriorityTimer ?? 0.0))
      continue
    if (critical == null || fact.time > critical.time)
      critical = {offender = actual.eid, time = fact.time}
  }
  if (critical != null)
    return critical.offender
  return hit != null && timer > 0.0 && get_mission_time() - hit.time <= timer ? hit.offender : null
}

function markBailoutIntent(start = true) {
  if (!isActive())
    return
  collect()
  if (!start) {
    if (!(get_local_mplayer()?.isDead ?? true))
      bailoutIntent = null
    return
  }
  let victim = rows.findvalue(@(row) row.isLocal && !row.isDead && row.actorName == controlledActor())
  if (victim == null || !["aviation", "helicopters"].contains(profile.getUnitGroup(victim.aircraftName)))
    return
  let owner = airDamageOwner(victim)
  bailoutIntent = owner == null ? null : {victim = victim.eid, offender = owner, at = get_mission_time()}
}


// Published base mission scores; full BR/difficulty reward scaling is separate.
// Sources: official server update 10.11.2021 and native damage eligibility.
function supportBoundaryResult(planeEid) {
  collect()
  let total = localTotals()
  let plane = rows.findvalue(@(row) row.isLocal && row.eid == planeEid && row.actorName == SUPPORT_ACTOR)
  if (plane != null)
    foreach (field in ["kills", "deaths", "airKills", "groundKills", "navalKills", "aiKills", "aiGroundKills", "aiNavalKills", "aiAssists", "assists", "captures", "score"])
      total[field] -= plane?[field] ?? 0
  return resultFromCounters(total)
}

function airMissionScore(active, source, kind, amount, credit) {
  if (!isStandardAirMode(active) || credit == null || amount <= 0
      || !["kill", "assist", "critical", "severe"].contains(kind))
    return amount
  let targetGroup = unitGroup(credit.target)
  let world = (credit?.targetIsWorldAI ?? false) || worldTargets.get(credit.target) != null
  if (world) {
    // A mission actor is separate from a roster participant even if it uses
    // the same airframe. Apply the installed native AI factor once to score;
    // the reward service uses the original amount for its existing economy.
    if (["aviation", "helicopters"].contains(targetGroup))
      return max(1, (amount * (require("%scripts/offline/blkgetters.nut").get_warpoints_blk()?.aiKillK ?? 0.3) + 0.5).tointeger())
    return active.difficulty == "realistic" && kind == "kill" && ["army", "boats", "ships"].contains(targetGroup)
      ? max(1, (amount * 0.75 + 0.5).tointeger()) : amount
  }
  if (!["aviation", "helicopters"].contains(targetGroup))
    return amount
  let sourceBR = profile.getUnitRating(source, active.difficulty, "aviation")
  let targetBR = profile.getUnitRating(credit.target, active.difficulty, "aviation")
  let steps = max(0, ((sourceBR - targetBR) * 3.0 + 0.5).tointeger())
  let modifier = clamp(1.0 - 0.014 * steps * steps, 0.1, 1.0)
  return max(1, (amount * modifier + 0.5).tointeger())
}

function addScore(row, kind, amount, victimGroup = null, credit = null) {
  let active = profile.getProfile()?.activeBattle
  let baseAmount = amount
  // A catapult floatplane is paid as part of its parent ship's sortie life.
  // The physical attacker identity (for damage and display) stays on `row`.
  let source = row?.rewardRow ?? row
  amount = airMissionScore(active, source.aircraftName, kind, amount, credit)
  let counters = countersFor(row)
  addCounter(row, "score", amount)
  let world = credit != null && ((credit?.targetIsWorldAI ?? false) || worldTargets.get(credit.target) != null)
  let targetGroup = credit != null ? unitGroup(credit.target) : victimGroup
  let missionAirKill = world && ["aviation", "helicopters"].contains(targetGroup) && kind == "kill"
  let code = missionAirKill || (world && kind == "assist") ? EXP_EVENT_OBJECTIVE
    : scoutingCodes?[kind] ?? (kind == "capture" ? EXP_EVENT_CAPTURE_ZONE : kind == "assist" ? EXP_EVENT_ASSIST
    : kind == "death" ? EXP_EVENT_DEATH : kind == "damage_received" ? EXP_EVENT_UNIT_DAMAGE
    : kind == "critical" ? EXP_EVENT_CRITICAL_HIT : kind == "severe" ? EXP_EVENT_SEVERE_DAMAGE
    : kind == "kill" && victimGroup == "human" ? EXP_EVENT_KILL_HUMAN
    : (victimGroup ?? profile.getUnitGroup(source.aircraftName)) == "army" ? EXP_EVENT_KILL_GROUND : EXP_EVENT_KILL)
  let key = $"event{code}"
  counters.scoreForExpEvents[key] <- (counters.scoreForExpEvents?[key] ?? 0) + amount
  if (row.isLocal && (active?.useActionRewards ?? false) && credit != null) {
    // An actual immediate post-switch hit can precede the ordinary GUI poll.
    // Queue the already native-confirmed control transaction before its action.
    if (source.actorName == SUPPORT_ACTOR && active?.supportControl.phase == "reserved")
      require("%scripts/offline/nuclearcontrol.nut").tick()
    let eventId = $"{active.id}:{kind}:{credit.id}"
    let displayKey = kind == "capture" ? amount.tostring() : unitClass(credit.target)
    let fullKillScore = targetGroup == "army" ? 180 : ["boats", "ships"].contains(targetGroup) ? 30 : 450
    let preview = (kind == "kill" && baseAmount != fullKillScore) || world || (active?.boosters ?? []).len() > 0
      ? null : active?.hudRewardQuotes?[source.aircraftName]?[kind]?[displayKey]
    let fatalAlreadyShown = kind == "kill" && credit.id in fatalFeedback
    if (!fatalAlreadyShown && preview != null && ["kill", "assist", "severe", "capture"].contains(kind))
      eventbus_send("offlineCombatReward", {messageCode = code, counter = 1, offlineCombat = true,
        warpoints = preview.silver, experience = preview.experience})
    let action = {battleId = active.id, eventId, kind,
      unit = source.aircraftName, target = credit.target, score = amount, time = get_mission_time(),
      firstKill = kind == "kill" && (credit?.firstKill ?? false),
      offenderIsPlayerControlled = true, targetIsPlayer = kind != "capture", targetIsBot = kind != "capture"}
    if (credit?.targetActor != null)
      action.targetActor <- credit.targetActor
    if (world)
      action.__update({targetIsWorldAI = true, targetIsPlayer = false, targetIsBot = false})
    if (baseAmount != amount)
      action.airBaseScore <- baseAmount
    if (credit?.severeKillCompletion ?? false)
      action.severeKillCompletion <- true
    if (credit?.nativeScout != null)
      action.nativeScout <- credit.nativeScout
    if (kind == "kill" && credit?.passFacts != null && !(credit?.severeKillCompletion ?? false))
      action.passFacts <- credit.passFacts
    let lifeIndex = sourceLife(active, source)
    if (lifeIndex != null) {
      action.lifeIndex <- lifeIndex
      action.nativeEid <- sourceEid(source)
    }
    if (credit?.targetBombs != null && credit.targetBombs >= 0) {
      action.targetHasSecondaryWeapon <- credit.targetBombs > 0
      if ((credit?.targetNuclear ?? false)
          || require("%scripts/offline/blkgetters.nut").get_unittags_blk()?[credit.target]?.tags?["nuclear_bomber"] == true)
        action.targetTags <- ["nuclear_bomber"]
    }
    profile.applyCommand("record_action", action, function(success, result) {
        let reward = success ? result.profile?.activeBattle.actionRewards?[eventId] : null
        if (!fatalAlreadyShown && preview == null && reward != null && amount > 0 && isActive()
            && (["kill", "assist", "severe", "capture"].contains(kind) || kind in scoutingCodes))
          eventbus_send("offlineCombatReward", {messageCode = code, counter = 1, offlineCombat = true,
            warpoints = reward.silver + (reward?.boosterSilver ?? 0),
            experience = reward.experience + (reward?.boosterExperience ?? 0)})
        if (success) {
          let ecBattle = result.profile?.activeBattle
          if ((ecBattle?.modeRules.navalEC ?? false) && ecBattle?.spawnPoints != null)
            log($"WTOFFLINE NavalEC SP kind={kind} unit={source.aircraftName} target={credit.target} score={amount} balance={ecBattle.spawnPoints.balance} earned={ecBattle.spawnPoints.earned}")
        }
      })
  }
  else if (!row.isLocal && (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false) && credit != null) {
    let bot = active.botPlan.teams.reduce(@(found, team) found
      ?? team.players.findvalue(@(player) player.actor == row.actorName), null)
    if (bot?.spawnPoints != null)
      profile.applyCommand("record_bot_action", {battleId = active.id,
        eventId = $"{active.id}:{bot.id}:{kind}:{credit.id}", botId = bot.id,
        lifeIndex = bot.lifeIndex, score = amount})
  }
  log($"WTOFFLINE combat credit uid={row.uid} kind={kind} scoreAdd={amount} score={row.score} assists={row.assists} captures={row.captures}")
}

function getPassKillFacts(killer, victim) {
  let unit = getAircraftByName(killer.aircraftName)
  if (unit == null)
    return {}
  let branch = unitGroup(unit.name)
  let facts = {light = branch == "army" && require("%scripts/unit/unitInfoRoles.nut").getUnitBasicRole(unit) == "light_tank"}
  if (branch == "army")
    passMotion(function(_eid, c) {
      if (c.pass__localUnit == killer.eid)
        facts.moving <- c.pass__localSpeed >= 30.0
    })
  if (branch != "aviation" || victim?.projectileOwner != killer.eid || victim?.projectileAction != "pass_gun")
    return facts
  let bullets = require("%scripts/weaponry/bulletsInfo.nut")
  let shot = (victim?.projectileName ?? "").tolower()
  let guns = []
  foreach (choice in bullets.getUnitLastBullets(unit)) {
    let set = bullets.getBulletsSetData(unit, choice.name)
    if (set == null || !["cannon", "machine_gun", "gun"].contains(set.weaponTrigger))
      continue
    let item = unit.getModifications().findvalue(@(v) v.name == choice.name) ?? {name=choice.name, type="bullets"}
    let match = shot != "" && (set.weaponBlkName.tolower().contains(shot) || choice.name.tolower() == shot ||
      set.bulletDataByType.findvalue(@(v) (v?.bulletName ?? "").tolower() == shot) != null)
    guns.append({match, large=set.caliber >= 35.0, stealth=bullets.isBulletsWithoutTracer(unit, item)})
  }
  let identified = shot == "" ? guns : guns.filter(@(v) v.match)
  if (identified.len() > 0) {
    facts.gun35 <- identified.findvalue(@(v) !v.large) == null
    facts.stealth <- identified.findvalue(@(v) !v.stealth) == null
  }
  return facts
}

function scoutingMode() {
  let active = profile.getProfile()?.activeBattle
  let mode = active?.modeRules.id
  return scoutSnapshot != null && !(active?.deploymentPending ?? false)
    && ["offline_army_arcade", "offline_army_realistic"].contains(mode) ? mode : null
}

function readScoutingRecords(state, mode) {
  let nowMs = state?.nowMs ?? 0
  let records = state?.records
  let now = get_mission_time()
  let expired = scoutMarks.keys().filter(@(key) scoutMarks[key].until <= now)
  foreach (key in expired)
    scoutMarks.$rawdelete(key)
  if (records == null || nowMs <= 0)
    return
  let byEid = {}
  foreach (row in rows)
    byEid[eidNumber(row.eid)] <- row
  for (local idx = 0; idx < (state?.recordCount ?? 0); idx++) {
    let record = records.getBlock(idx)
    let sourceEid = record.sourceEid & 0xffffffff
    let targetEid = record.targetEid & 0xffffffff
    let source = byEid?[sourceEid]
    let target = byEid?[targetEid]
    let remaining = (record.untilMs - nowMs) / 1000.0
    if (remaining <= 0.0 || source == null || target == null || target.isDead
        || source.team != record.team || target.team == source.team || unitGroup(target.aircraftName) != "army")
      continue
    let startMs = record.startMs
    let id = $"{sourceEid}:{targetEid}:{startMs}"
    let targetKey = target.eid.tostring()
    if (scoutMarks?[targetKey].id == id || (scoutMarks?[targetKey].offlineScout != null && scoutMarks[targetKey].until > now))
      continue
    let nativeScout = {targetEid, startMs, uav = record.uav != 0, killPermille = record.killPermille}
    // Arcade player scouting is already owned by the native award path.
    // Import its active mark for admission without submitting a realistic reward.
    let credit = source.isLocal && mode == "offline_army_arcade"
      ? null : {id, target = target.aircraftName, nativeScout}
    scoutMarks[targetKey] <- {id, sourceEid = source.eid, until = now + remaining, credit}
    if (credit != null)
      addScore(source, "scout", 30, "army", credit)
    log($"WTOFFLINE native scouting confirmed actor={source.actorName} target={target.actorName} seconds={remaining} uav={nativeScout.uav}")
  }
}

// The local mission returns an actor and entity, never a native award. Wait
// for the serialized action ledger before publishing counters or HUD rewards.
function recordPlayerScout(mark, kind, ally = null) {
  let active = profile.getProfile()?.activeBattle
  if (active?.id != mark.battle)
    return
  let detection = kind == "scout"
  let eventId = $"{active.id}:{kind}:{mark.id}"
  let action = {battleId = active.id, eventId, kind, unit = mark.source.aircraftName,
    nativeEid = sourceEid(mark.source), lifeIndex = mark.lifeIndex, target = mark.target,
    targetActor = mark.offlineScout.actor, offlineScout = mark.offlineScout,
    score = detection ? 30 : mark.assist, time = detection ? mark.time : get_mission_time(),
    offenderIsPlayerControlled = true, targetIsPlayer = true, targetIsBot = true}
  if (!detection)
    action.scoutAlly <- ally
  profile.applyCommand("record_action", action, function(success, result) {
    if (profile.getProfile()?.activeBattle.id != mark.battle || battleId != mark.battle)
      return
    let reward = success ? result?.profile.activeBattle.actionRewards?[eventId] : null
    if (reward?.offlineScout.targetEid != mark.offlineScout.targetEid || reward?.score != action.score) {
      log($"WTOFFLINE player scout rejected kind={kind} target={mark.offlineScout.actor} transport={success}")
      if (detection) {
        let key = mark.targetEid.tostring()
        if (scoutMarks?[key].id == mark.id)
          scoutMarks.$rawdelete(key)
        mark.failed()
      }
      return
    }
    mark.confirmed = true
    let code = scoutingCodes[kind]
    let counters = countersFor(mark.source)
    let key = $"event{code}"
    addCounter(mark.source, "score", reward.score)
    counters.scoreForExpEvents[key] <- (counters.scoreForExpEvents?[key] ?? 0) + reward.score
    if (!detection)
      addCounter(mark.source, "scoutKills")
    log($"WTOFFLINE player scout credited kind={kind} target={mark.offlineScout.actor} uav={mark.offlineScout.uav} score={reward.score}")
    if (isActive())
      eventbus_send("offlineCombatReward", {messageCode = code, counter = 1, offlineCombat = true,
        messageModifier = mark.offlineScout.uav && detection ? "uav_scout" : null,
        warpoints = reward.silver + (reward?.boosterSilver ?? 0),
        experience = reward.experience + (reward?.boosterExperience ?? 0)})
  })
}

// The roster contains the player controlling a split vehicle. Only the
// observed entity owns the icon, duplicate check and destruction assist.
function playerScoutTarget(eid) {
  if (eid == ecs.INVALID_ENTITY_ID)
    return null
  let direct = rows.findvalue(@(r) r.eid == eid)
  if (direct != null)
    return direct.isDead || direct.isDelayed ? null : direct
  local result = null
  scoutLaunchers(eid, function(actual, comp) {
    if (actual != eid || comp.team != 2 || !comp.wtoffline_sam_launcher__active
        || !comp.wtoffline_life__alive || comp.wtoffline_life__delayed)
      return
    let master = comp.wtoffline_sam_launcher__master
    if (master == ecs.INVALID_ENTITY_ID || master == eid)
      return
    let owner = rows.findvalue(@(r) r.eid == master && !r.isLocal && !r.isDead
      && !r.isDelayed && r.team == comp.team)
    if (owner == null || comp.unit__missionName == "" || comp.unit__className == "")
      return
    result = {eid, team = comp.team, isLocal = false, actorName = owner.actorName,
      aircraftName = owner.aircraftName, masterEid = master, physicalActor = comp.unit__missionName,
      physicalModel = comp.unit__className.split("/").top(),
      nativePos = comp.wtoffline_life__pos ?? comp.transform[3]}
  })
  return result
}

function submitPlayerScout(request, actor, eid, failed) {
  let active = profile.getProfile()?.activeBattle
  let now = get_mission_time()
  let source = rows.findvalue(@(r) r.isLocal && r.actorName == "player" && !r.isDead && !r.isDelayed)
  let target = playerScoutTarget(eid)
  if (!(active?.useActionRewards ?? false) || active.id != battleId || source == null || source.team != 1
      || unitGroup(source.aircraftName) != "army" || (!request.drone && source.aircraftName != request.unit)
      || target == null || target.team != 2 || target.isLocal || unitGroup(target.aircraftName) != "army"
      || (target?.physicalActor ?? target.actorName) != (actorAliases?[actor] ?? actor))
    return "当前目标不可侦察"
  let lifeIndex = sourceLife(active, source)
  if (lifeIndex == null)
    return "当前载具尚未部署"
  let key = eid.tostring()
  let mode = scoutingMode()
  if (mode != null)
    readScoutingRecords(scoutSnapshot(), mode)
  let previous = scoutMarks?[key]
  if (previous != null && previous.until > now && (previous?.offlineScout != null
      || previous.credit != null || !previous.id.startswith("indication:")))
    return "该目标已被侦察"
  let startMs = (now * 1000.0 + 0.5).tointeger()
  let number = eidNumber(eid)
  let mark = {id = $"local:{sourceEid(source)}:{number}:{startMs}", battle = active.id,
    source = source.__merge({counterRow = countersFor(source)}), sourceEid = source.eid,
    targetEid = eid, target = target.aircraftName, time = now, until = now + request.duration,
    lifeIndex, credit = null, confirmed = false, failed, nextUpdate = now,
    assist = max(1, (180.0 * request.killRate + 0.5).tointeger()),
    offlineScout = {targetEid = number, actor = target.actorName, startMs, uav = request.drone}}
  if (target?.masterEid != null) {
    mark.masterEid <- target.masterEid
    mark.physicalActor <- target.physicalActor
    mark.physicalModel <- target.physicalModel
    log($"WTOFFLINE scout component actor={mark.physicalActor} owner={target.actorName} model={mark.physicalModel}")
  }
  scoutMarks[key] <- mark
  recordPlayerScout(mark, "scout")
  return null
}

function updatePlayerScouts() {
  let now = get_mission_time()
  foreach (key in scoutMarks.keys()) {
    let mark = scoutMarks[key]
    if (mark?.offlineScout == null || now < mark.nextUpdate)
      continue
    let target = now >= mark.until ? null : playerScoutTarget(mark.targetEid)
    if (target == null || target.team != 2 || target.actorName != mark.offlineScout.actor
        || target?.masterEid != mark?.masterEid || target?.physicalActor != mark?.physicalActor
        || target?.physicalModel != mark?.physicalModel) {
      battleMarkers.refreshScoutContact(mark.targetEid, null, null)
      // Roster death can precede EventAnyEntityDied. Keep the exact entity
      // eligible for that event, without continuing to draw a dead contact.
      if (now >= mark.until)
        scoutMarks.$rawdelete(key)
      else
        mark.nextUpdate = now + 0.25
    }
    else if (mark.confirmed) {
      battleMarkers.refreshScoutContact(mark.targetEid, target.nativePos, mark?.physicalModel ?? mark.target)
      mark.nextUpdate = now + 0.25
    }
  }
}

function finishScoutingAssist(key, offender, fullKillScore, group) {
  let mark = scoutMarks?[key]
  if (mark == null)
    return
  scoutMarks.$rawdelete(key)
  if (mark?.offlineScout != null) {
    battleMarkers.refreshScoutContact(mark.targetEid, null, null)
    // The profile queue preserves order even for a kill in the same frame.
    if (mark.until > get_mission_time() && group == "army" && !offender.isLocal
        && offender.team == mark.source.team && offender.uid != mark.source.uid)
      recordPlayerScout(mark, "scout_kill", offender.actorName)
    return
  }
  let scout = entityRow(mark.sourceEid)
  if (mark.credit != null && mark.until >= get_mission_time()
      && scout != null && scout.team == offender.team && scout.uid != offender.uid) {
    addCounter(scout, "scoutKills")
    let points = max(1, (fullKillScore * mark.credit.nativeScout.killPermille / 1000.0 + 0.5).tointeger())
    addScore(scout, "scout_kill", points, group, mark.credit)
  }
}


function observeNativeScouting() {
  let now = get_mission_time()
  let mode = scoutingMode()
  if (mode == null || now < 1.25 || now < nextScoutAt)
    return
  nextScoutAt = now + 0.5
  let request = scoutSnapshot()
  if (request == null)
    return
  readScoutingRecords(request, mode)
  let tags = require("%scripts/offline/blkgetters.nut").get_unittags_blk()
  local best = null
  foreach (row in rows) {
    if (row.isLocal || row.isDead || row.isDelayed || row.nativePos == null
        || row.scoutTarget == ecs.INVALID_ENTITY_ID || unitGroup(row.aircraftName) != "army"
        || tags?[row.aircraftName]?.tags?.scout != true || (scoutAttempts?[row.eid.tostring()] ?? -1.0) > now)
      continue
    let target = rows.findvalue(@(r) r.eid == row.scoutTarget && !r.isDead && !r.isDelayed && r.team != row.team)
    if (target == null || unitGroup(target.aircraftName) != "army" || target.eid.tostring() in scoutMarks)
      continue
    if (best == null || (scoutAttempts?[row.eid.tostring()] ?? -1.0) < best.last)
      best = {row, target, last = scoutAttempts?[row.eid.tostring()] ?? -1.0}
  }
  if (best == null)
    return
  request.setInt("requestDetector", eidNumber(best.row.eid))
  request.setInt("requestTarget", eidNumber(best.target.eid))
  let result = scoutSnapshot()
  if (result == null || (result?.requestDetector ?? 0) != 0) {
    request.setInt("requestDetector", 0)
    return
  }
  let sourceKey = best.row.eid.tostring()
  if (result?.requestResult == 1) {
    scoutAttempts[sourceKey] <- now + 6.0
    if (sourceKey in scoutRechecks)
      scoutRechecks.$rawdelete(sourceKey)
    readScoutingRecords(result, mode)
    return
  }
  // Native state applies its own cooldown. Recheck only a still-visible target
  // before sending a local mission indication without scouting credit.
  scoutAttempts[sourceKey] <- now + 2.0
  if (best.row.team != 1 || best.target.team != 2)
    return
  let targetKey = best.target.eid.tostring()
  if (scoutRechecks?[sourceKey] != targetKey) {
    scoutRechecks[sourceKey] <- targetKey
    return
  }
  let duration = mode == "offline_army_realistic" ? 45.0 : 30.0
  ecs.g_entity_mgr.createEntity("wtoffline_scout_marker_request", {
    wtoffline_scout_marker__targetRaw = eidNumber(best.target.eid),
    wtoffline_scout_marker__duration = duration
  })
  scoutRechecks.$rawdelete(sourceKey)
  scoutAttempts[sourceKey] <- now + 6.0
  scoutMarks[targetKey] <- {id = $"indication:{sourceKey}:{targetKey}:{now}",
    sourceEid = best.row.eid, until = now + duration, credit = null}
}

function recordSquadDeath(victim, offender, assistants) {
  let active = profile.getProfile()?.activeBattle
  if (active?.battleSquadState == null)
    return
  let bots = active.botPlan.teams.reduce(@(all, team) all.extend(team.players), [])
  let identity = @(row) row.isLocal ? "player" : bots.findvalue(@(bot) bot.actor == row.actorName)?.id
  let killerId = identity(offender)
  let targetId = identity(victim)
  if (killerId == null || targetId == null)
    return
  let participants = [{id = "player", army = 1, unit = active.unit, actor = controlledActor()}]
  foreach (bot in bots)
    participants.append(bot)
  let roster = participants.map(function(member) {
    let observed = rows.findvalue(@(row) row.actorName == member.actor && row.aircraftName == member.unit)
    let point = observed?.nativePos
    return {id = member.id, team = member.army, unit = member.unit,
      alive = observed != null && !observed.isDead,
      position = point != null ? [point.x, point.y, point.z] : null}
  })
  let creditContext = {time = get_mission_time(), targetId, target = victim.aircraftName, roster}
  let death = $"{active.id}:squad:{victim.eid}:{victim.deaths}"
  let events = [creditContext.__merge({eventId = $"{death}:kill", kind = "kill", offenderId = killerId})]
  foreach (assistant in assistants) {
    let offenderId = identity(assistant)
    if (offenderId != null)
      events.append(creditContext.__merge({eventId = $"{death}:assist:{offenderId}", kind = "assist", offenderId, killerId}))
  }
  // One native death transports its qualified contributors together, before
  // advancing any participant to another life. This is not a kill heuristic.
  profile.applyCommand("record_squad_events", {battleId = active.id, events})
}

const ALLIED_HIT_MARK_RANGE_METERS = 1000.0

function sharesGroundContact(source) {
  if (ecRosterTeam(source?.team) != 1)
    return false
  if (source.isLocal)
    return true
  let localActor = controlledActor()
  let hero = rows.findvalue(@(row) row.isLocal && row.actorName == localActor && !row.isDead)
  let fromPos = source.nativePos
  let toPos = hero?.nativePos
  if (fromPos == null || toPos == null)
    return false
  let dx = fromPos.x - toPos.x
  let dz = fromPos.z - toPos.z
  return dx * dx + dz * dz <= ALLIED_HIT_MARK_RANGE_METERS * ALLIED_HIT_MARK_RANGE_METERS
}

function showHitMark(victim, offender) {
  let battle = profile.getProfile()?.activeBattle
  if (battle?.modeRules.group != "army" || (battle?.deploymentPending ?? false)
      || battle?.modeRules.infantryUnits != null || victim?.team != 2
      || victim.isDead || victim.nativePos == null || unitGroup(victim.aircraftName) != "army")
    return
  if (sharesGroundContact(offender))
    battleMarkers.addHitMark(victim.nativePos, victim.eid, victim.aircraftName, offender.isLocal)
}

// Native hit camera also reports direct local ricochets and non-penetrations.
// Those impacts need no positive part HP change to reveal the hit position.
eventbus_subscribe("on_hit_camera_event", function(data) {
  let result = data?.result
  let nativeId = data?.info.unitId
  if (!isActive() || data?.mode != HIT_CAMERA_START || result == null || nativeId == null || nativeId < 0
      || result == DM_HIT_RESULT_NONE || result == DM_HIT_RESULT_INVULNERABLE || result >= DM_HIT_RESULT_KILL)
    return
  collect()
  let victim = rows.findvalue(@(row) row.team == 2 && row?.nativeId == nativeId && !row.isDead)
  let localActor = controlledActor()
  let attacker = rows.findvalue(@(row) row.isLocal && row.actorName == localActor)
  showHitMark(victim, attacker)
})

function recordCritical(victim, offender, part, eventId) {
  if (victim.team == offender.team || victim.eid.tostring() in seenDeaths)
    return
  let target = victim.eid.tostring()
  if (!(target in contributors))
    contributors[target] <- {}
  let prior = contributors[target]?[offender.uid]
  let first = !(prior?.critical ?? false)
  contributors[target][offender.uid] <- {time = get_mission_time(), hitTime = prior?.hitTime ?? get_mission_time(),
    part, eid = offender.eid, critical = true}
  if (first) {
    addCounter(offender, "criticals")
    let world = victim?.isWorldAI ?? false
    addScore(offender, "critical", 60, null, {id = eventId,
      target = world ? canonicalTargetName(victim.aircraftName) : victim.aircraftName,
      targetIsWorldAI = victim?.isWorldAI ?? false})
  }
}

function recordInfantry(victimEid, offenderEid) {
  let active = profile.getProfile()?.activeBattle
  if (active?.modeRules.eventId != "great_war" || (active?.deploymentPending ?? true))
    return
  let casualty = victimEid.tostring()
  let offender = offenderRow(offenderEid)
  if (offender == null || casualty in creditedInfantry)
    return
  let counters = countersFor(offender)
  if ((counters?.infantryKills ?? 0) >= 100)
    return
  if (offender.isLocal) {
    let lifeIndex = sourceLife(active, offender)
    if (lifeIndex == null)
      return
    profile.applyCommand("record_great_war_infantry", {battleId = active.id, lifeIndex,
      unit = offender.aircraftName, nativeEid = offenderEid.tostring().tointeger() & 0xffffffff,
      victimEid = casualty.tointeger() & 0xffffffff})
  }
  creditedInfantry[casualty] <- true
  addCounter(offender, "infantryKills")
  addCounter(offender, "score", 5)
  let key = $"event{EXP_EVENT_KILL_HUMAN}"
  counters.scoreForExpEvents[key] <- (counters.scoreForExpEvents?[key] ?? 0) + 5
}

function isRandomSquadReporter(observer, team) {
  let active = profile.getProfile()?.activeBattle
  let squad = active?.battleSquadState
  let localMember = squad?.members.player
  if (!(localMember?.autoSquad ?? false) || localMember.team != ecRosterTeam(team))
    return false
  let actor = units(observer, @(_eid, row) row.team == team && row.wtoffline_life__alive
    ? actorAliases?[row.unit__missionName] ?? row.unit__missionName : null)
  if (actor == null)
    return false
  let side = active.botPlan.teams.findvalue(@(entry) entry.army == ecRosterTeam(team))
  let bot = side?.players.findvalue(@(entry) actor == entry.actor || actor == $"{entry.actor}_0")
  let {isLocalSquadmate} = require("%scripts/offline/squads.nut")
  return (squad.members?[bot?.id]?.autoSquad ?? false) && isLocalSquadmate(squad, bot?.id)
}

let ecsInspect = require_optional("ecs.inspect")
let getCompVal = @(eid, name, defVal) ecsInspect?.get_comp_val != null
  ? (ecsInspect.get_comp_val(eid, name) ?? defVal)
  : (ecs?["obsolete_dbg_get_comp_val"]?(eid, name, defVal) ?? defVal)

ecs.register_es("wtoffline_combat_records_es", {
  onInit = function(eid, comp) {
    if (!isActive())
      return
    let kind = comp.wtoffline_event__kind
    if (kind == "ec_control") {
      require("%scripts/offline/ecnaval.nut").note(comp.wtoffline_event__part,
        comp.wtoffline_event__participants)
      return
    }
    if (kind == "custom_lan_hit") {
      if (traceCustomRoomHits) {
        let attacker = getCompVal(comp.wtoffline_event__offender, "unit__missionName", "")
        if (attacker == "player" || attacker == "player_0") {
          let victim = getCompVal(comp.wtoffline_event__victim, "unit__missionName", "")
          log($"WTOFFLINE LAN QA native player hit target={victim} shooter={attacker} part={comp.wtoffline_event__part}")
        }
      }
      require("%scripts/offline/lanbattle.nut").recordHit(comp.wtoffline_event__victim, comp.wtoffline_event__part)
      return
    }
    if (kind == "tactical_player_ping" || kind == "ground_ai_laser_sample")
      return
    if (kind == "player_scout_response") {
      collect()
      require("%scripts/offline/scoutaction.nut").finishScout(comp.wtoffline_event__part,
        comp.wtoffline_event__victim, submitPlayerScout)
      return
    }
    if (kind == "tactical_squad_player_ping") {
      require("%scripts/offline/tacticalpings.nut").placeSquad(comp.wtoffline_event__part,
        comp.wtoffline_event__participants)
      return
    }
    if (kind == "tactical_contact" || kind == "tactical_contact_seen") {
      let team = comp.wtoffline_event__participants
      let observer = comp.wtoffline_event__offender
      require("%scripts/offline/tacticalpings.nut").reportContact(team, observer,
        comp.wtoffline_event__victim, comp.wtoffline_event__part, kind == "tactical_contact",
        isRandomSquadReporter(observer, team))
      return
    }
    collect()
    let key = eid.tostring()
    if (key in seenRecords)
      return
    seenRecords[key] <- true
    if (comp.wtoffline_event__kind == "sam_launcher_deployed") {
      let masterEid = comp.wtoffline_event__offender
      let slaveEid = comp.wtoffline_event__victim
      let master = entityRow(masterEid)
      if ((master?.isLocal ?? false) && master.actorName == "player"
          && slaveEid != ecs.INVALID_ENTITY_ID && slaveEid != masterEid
          && !(slaveEid.tostring() in playerSamLaunchers)) {
        // Preserve the launcher's physical identity even if it despawns with
        // a missile still in flight.
        let launcher = entityRow(slaveEid)
        if ((launcher?.isWorldAI ?? false) && launcher.team == master.team) {
          let lifeIndex = sourceLife(profile.getProfile()?.activeBattle, master)
          playerSamLaunchers[slaveEid.tostring()] <- {masterEid, lifeIndex}
        }
      }
      return
    }
    if (comp.wtoffline_event__kind == "inf_local_squad_spent") {
      let active = profile.getProfile()?.activeBattle
      let life = (active?.lives.len() ?? 0) > 0 ? active.lives.top() : null
      let root = comp.wtoffline_event__victim
      let row = rows.findvalue(@(r) r.eid == root && r.isLocal && r.aircraftName == life?.unit)
      if ((active?.modeRules.squadSorties ?? false) && row != null && life != null
          && !(eliminatedLocalSquad?.battle == active.id && eliminatedLocalSquad.life == active.lives.len())) {
        eliminatedLocalSquad = {battle=active.id, life=active.lives.len(), root}
        addCounter(row, "deaths")
      }
      return
    }
    if (comp.wtoffline_event__kind == "inf_squad_spent") {
      let active = profile.getProfile()?.activeBattle
      let root = comp.wtoffline_event__victim
      let row = rows.findvalue(@(r) r.eid == root && !r.isLocal && r.actorName == comp.wtoffline_event__part)
      if ((active?.modeRules.squadSorties ?? false) && row != null) {
        row.isDead = true
        addCounter(row, "deaths")
        debitRosterDeath(row)
        aiDirector.onDeath(row, {confirmedDead = true})
      }
      return
    }
    if (comp.wtoffline_event__kind == "spawn_ready") {
      let active = profile.getProfile()?.activeBattle
      if (isStandardAirMode(active)) {
        let lifeIndex = active.lives.len() - 1
        let nativeEid = eidNumber(comp.wtoffline_event__offender)
        if (nativeEid > 0 && active.lives?[lifeIndex]?.unit == comp.wtoffline_event__part)
          airBombingLives[nativeEid] <- lifeIndex
      }
      eventbus_send("offlineNativeRespawnReady", {unit = comp.wtoffline_event__part, token = comp.wtoffline_event__spawnToken,
        wingEid = eidNumber(comp.wtoffline_event__offender)})
      return
    }
    if (comp.wtoffline_event__kind == "spawn_failed") {
      eventbus_send("offlineNativeRespawnFailed", {reason = comp.wtoffline_event__part, token = comp.wtoffline_event__spawnToken})
      return
    }
    if (comp.wtoffline_event__kind == "infantry_kill") {
      recordInfantry(comp.wtoffline_event__victim, comp.wtoffline_event__offender)
      return
    }
    let victim = entityRow(comp.wtoffline_event__victim)
    let offender = offenderRow(comp.wtoffline_event__offender)
    if (victim == null || offender == null)
      return
    if (["pass_repair_assist", "pass_fire_assist"].contains(comp.wtoffline_event__kind)) {
      if (offender.isLocal && victim.team == offender.team && victim.eid != offender.eid)
        passSupport[offender.aircraftName] <- (passSupport?[offender.aircraftName] ?? 0) + 1
      return
    }
    if (comp.wtoffline_event__kind == "fatal_air") {
      let target = victim.eid.tostring()
      if (victim.team != offender.team && offender.isLocal && !(victim?.isWorldAI ?? false) && !(target in fatalFeedback)
          && ["aviation", "helicopters"].contains(unitGroup(victim.aircraftName))) {
        fatalFeedback[target] <- true
        eventbus_send("offlineCombatReward", {messageCode = EXP_EVENT_KILL, counter = 1,
          offlineCombat = true, warpoints = 0, experience = 0, offlineHideRewardAmount = true})
      }
      return
    }
    if (comp.wtoffline_event__kind == "naval_severe") {
      let target = victim.eid.tostring()
      let group = unitGroup(victim.aircraftName)
      if (profile.getProfile()?.activeBattle.modeRules.group != "fleet" || victim.team == offender.team
          || !["boats", "ships"].contains(group) || target in seenDeaths || target in navalSevereOwners)
        return
      navalSevereOwners[target] <- offender.eid
      addCounter(offender, "shipSevereDamage")
      let world = victim?.isWorldAI ?? false
      addScore(offender, "severe", 15, group, {id = target,
        target = world ? canonicalTargetName(victim.aircraftName) : victim.aircraftName,
        targetIsWorldAI = world})
      return
    }
    if (comp.wtoffline_event__kind == "severe") {
      // The severe 80/20 player-kill split and TAB pending-kill badge apply to
      // participants. Mission aircraft retain their ordinary AI destruction.
      if ((victim?.isWorldAI ?? false) || victim.team == offender.team
          || !["aviation", "helicopters"].contains(unitGroup(victim.aircraftName)))
        return
      let target = victim.eid.tostring()
      if (target in severeOwners)
        return
      severeOwners[target] <- offender.eid
      addCounter(offender, "airSevereDamage")
      addScore(offender, "severe", 360, unitGroup(victim.aircraftName), {id = target,
        target = victim.aircraftName, targetIsWorldAI = victim?.isWorldAI ?? false})
      return
    }
    if (comp.wtoffline_event__kind == "repair_assisted") {
      eventbus_send("WTOFFLINE.assistedRepairComplete", {actor = victim.actorName, eventId = key})
      return
    }
    if (comp.wtoffline_event__kind == "damage_received") {
      if (victim.team == offender.team || victim.eid.tostring() in seenDeaths)
        return
      let hit = $"{victim.eid}:{offender.eid}"
      let now = get_mission_time()
      if (now - (receivedDamageAt?[hit] ?? -100.0) < 0.05)
        return
      receivedDamageAt[hit] <- now
      recentEnemyHits[victim.eid.tostring()] <- {offender = offender.eid, time = now}
      showHitMark(victim, offender)
      let group = unitGroup(victim.aircraftName)
      if (["aviation", "helicopters"].contains(group)) {
        let target = victim.eid.tostring()
        if (!(target in contributors))
          contributors[target] <- {}
        let prior = contributors[target]?[offender.uid]
        contributors[target][offender.uid] <- (prior ?? {}).__merge({hitTime = now, eid = offender.eid})
      }
      let points = group == "army" ? 5 : ["boats", "ships"].contains(group) ? 1 : 0
      if (points > 0)
        addScore(victim, "damage_received", points, null, {id = key, target = offender.aircraftName})
      return
    }
    if (comp.wtoffline_event__kind == "capture") {
      if (get_mission_time() - offender.lastCaptureAt < 0.5)
        return
      let n = max(1, comp.wtoffline_event__participants)
      let naval = ["boats", "ships"].contains(profile.getUnitGroup(victim.aircraftName))
      let points = naval ? (200 + 67 * (n - 1)) / n : (300 + 200 * (n - 1)) / n
      addCounter(offender, "captures")
      offender.lastCaptureAt = get_mission_time()
      addScore(offender, "capture", points, null, {id = key, target = offender.aircraftName})
      return
    }
    if (comp.wtoffline_event__kind != "critical")
      return
    recordCritical(victim, offender, comp.wtoffline_event__part, key)
  }
}, {comps_ro = [["wtoffline_event__kind", ecs.TYPE_STRING], ["wtoffline_event__victim", ecs.TYPE_EID],
  ["wtoffline_event__offender", ecs.TYPE_EID], ["wtoffline_event__part", ecs.TYPE_STRING],
  ["wtoffline_event__participants", ecs.TYPE_INT], ["wtoffline_event__spawnToken", ecs.TYPE_STRING]]})

// The native hero-action flag is authoritative even when a ground capture's
// planar footprint differs from the visual area's three-dimensional volume.
eventbus_subscribe("offlineNativeCapture", function(data) {
  if (!isActive() || data?.eventId != MISSION_CAPTURED_ZONE)
    return
  // Naval EC uses the native EventZoneCaptured ownership change plus the
  // local unit's exact physical presence, published by the game bridge.
  if (profile.getProfile()?.activeBattle.modeRules.navalEC ?? false)
    return
  log($"WTOFFLINE native capture notification zone={data?.zoneName} hero={data?.isHeroAction} ownTeam={data?.isMyTeam}")
  collect()
  let zone = data?.zoneName ?? ""
  if (!(data?.isHeroAction ?? false)) {
    if (!(data?.isMyTeam ?? false))
      capturedZones[zone] <- false
    return
  }
  if (capturedZones?[zone] ?? false)
    return
  capturedZones[zone] <- true
  let expectedBattle = battleId
  let capturedAt = get_mission_time()
  collect()
  let actor = controlledActor()
  let captorEid = rows.findvalue(@(row) row.isLocal && row.actorName == actor)?.eid
  if (captorEid == null)
    return
  setTimeout(0.35, function() {
    if (!isActive() || battleId != expectedBattle)
      return
    collect()
    let row = entityRow(captorEid)
    if (row == null || row.lastCaptureAt >= capturedAt - 0.5)
      return
    addCounter(row, "captures")
    row.lastCaptureAt = capturedAt
    let naval = ["boats", "ships"].contains(profile.getUnitGroup(row.aircraftName))
    addScore(row, "capture", naval ? 200 : 300, null,
      {id = $"hero:{zone}:{capturedAt}", target = row.aircraftName})
    log($"WTOFFLINE native hero capture credited zone={zone}")
  })
})

function savedNativeScoutScore(active, eid) {
  local score = 0
  foreach (eventId, reward in active?.actionRewards ?? {})
    if (eventId.startswith("scout:") && reward?.nativeEid == eid)
      score += reward.score
  return score
}

function notifyLocalLifeEnded(victim) {
  let eid = eidNumber(victim.eid)
  if (nuclearControl.suppressKillerCard(eid))
    return
  let data = getLifeStats(victim)
  if (data?.shown ?? false)
    return
  data.shown <- true
  let currentBattle = battleId
  let serial = ++lifeNoticeSerial
  let unit = victim.aircraftName
  let endTime = get_mission_time()
  let lifetime = data.startedAt != null ? max(0.0, endTime - data.startedAt) : null
  // The native capture bridge waits briefly for its authoritative counterpart.
  setTimeout(0.4, function() {
    if (!isActive() || battleId != currentBattle || serial != lifeNoticeSerial)
      return
    flushNativeBombing()
    let player = {
      score = (data?.score ?? 0) + savedNativeScoutScore(profile.getProfile()?.activeBattle, eid),
      kills = (data?.airKills ?? 0) + (data?.aiKills ?? 0),
      groundKills = (data?.groundKills ?? 0) + (data?.aiGroundKills ?? 0),
      navalKills = (data?.navalKills ?? 0) + (data?.aiNavalKills ?? 0),
      humanKills = (data?.humanKills ?? 0) + (data?.infantryKills ?? 0),
      assists = (data?.assists ?? 0) + (data?.aiAssists ?? 0),
      captureZone = data?.captures ?? 0
    }
    eventbus_send("offlinePlayerLifeStats", {unit, lifetime, player})
    log("WTOFFLINE per-vehicle debrief unit=" + unit + " score=" + player.score)
  })
}

ecs.register_es("wtoffline_life_stats_on_control_change", {
  [EventPlayerControlledUnitChanged] = function(evt, _, _comp) {
    if (!isActive() || evt.playerId != get_local_mplayer()?.id)
      return
    if (evt.toEid != ecs.INVALID_ENTITY_ID)
      clearLifeNotification()
    let active = profile.getProfile()?.activeBattle
    if (!(active?.modeRules.navalEC ?? false))
      return
    collect()
    let previous = evt.fromEid == ecs.INVALID_ENTITY_ID ? null
      : controlledVehicles?[evt.fromEid.tostring()]
    if (evt.fromEid != ecs.INVALID_ENTITY_ID)
      controlledVehicles.$rawdelete(evt.fromEid.tostring())
    if (evt.toEid == ecs.INVALID_ENTITY_ID)
      return
    // Switching back to the ship (or another roster life) ends the plane bind.
    if (rows.findvalue(@(row) row.isLocal && row.eid == evt.toEid) != null) {
      controlledVehicles.$rawdelete(evt.toEid.tostring())
      return
    }
    let owner = rows.findvalue(@(row) row.isLocal && row.eid == evt.fromEid)
      ?? previous?.owner
    if (owner == null || owner.isDead)
      return
    controlledVehicles[evt.toEid.tostring()] <- {owner, at = get_mission_time()}
    log($"WTOFFLINE NavalEC controlled plane eid={evt.toEid} parentEid={owner.eid} parentUnit={owner.aircraftName}")
  }
}, {})

ecs.register_es("wtoffline_combat_deaths_es", {
  [EventAnyEntityDied] = function(evt, _eid, _comp) {
    if (!isActive())
      return
    collect()
    let key = evt.victim.tostring()
    if (key in seenDeaths)
      return
    let scoutMode = scoutingMode()
    if (scoutMode != null)
      readScoutingRecords(scoutSnapshot(), scoutMode)
    seenDeaths[key] <- true
    let victim = entityRow(evt.victim)
    let squadDeathRules = profile.getProfile()?.activeBattle.modeRules
    let isSquadRoot = victim != null && !(victim?.isWorldAI ?? false) && (squadDeathRules?.squadSorties ?? false)
      && squadDeathRules.infantryUnits?[victim.aircraftName]?.kind == "human"
    local offender = evt.offender == evt.victim ? victim : offenderRow(evt.offender)
    let severeOwner = offenderRow(severeOwners?[key] ?? ecs.INVALID_ENTITY_ID)
    if (severeOwner != null) {
      addCounter(severeOwner, "airSevereDamage", -1)
      if (offender == null || offender == victim)
        offender = severeOwner
    }
    if ((offender == null || offender == victim) && victim?.isLocal == true
        && bailoutIntent?.victim == evt.victim && get_mission_time() - bailoutIntent.at <= 10.0) {
      let actual = offenderRow(bailoutIntent.offender)
      if (actual != null && actual.team != victim.team)
        offender = actual
      bailoutIntent = null
    }
    if ((offender == null || offender == victim) && victim != null
        && profile.getProfile()?.activeBattle.modeRules.id == "offline_aviation_realistic"
        && unitGroup(victim.aircraftName) == "aviation") {
      let owner = airDamageOwner(victim)
      if (owner != null)
        offender = offenderRow(owner)
    }
    if (victim != null) {
      if (["army", "fleet"].contains(squadDeathRules?.group)
          && squadDeathRules?.infantryUnits == null
          && !isSquadRoot && !victim.isLocal && !(victim?.isWorldAI ?? false) && [1, 2].contains(victim.team)
          && ["army", "boats", "ships"].contains(unitGroup(victim.aircraftName))
          && (ecRosterTeam(victim.team) == 1 || sharesGroundContact(offender) || battleMarkers.hasHitMark(evt.victim)))
        battleMarkers.addDeathMark(victim.nativePos, ecRosterTeam(victim.team) == 1, evt.victim, victim.aircraftName)
      if (!isSquadRoot) {
        addCounter(victim, "deaths")
        victim.isDead = true
        debitRosterDeath(victim)
      }
      let active = profile.getProfile()?.activeBattle
      debitAirObjective(victim.team, airTickets.groundRule(active, victim, offender), "ground", victim.actorName)
    }
    if (victim != null && offender != null && victim.team != offender.team) {
      let group = unitGroup(victim.aircraftName)
      let world = victim?.isWorldAI ?? false
      addKillCounters(offender, group, world)
      // Original Ground Breaking rule: loss score is 30% of destruction score.
      let lossScore = group == "army" ? 54 : ["boats", "ships"].contains(group) ? 9 : 135
      addScore(victim, "death", lossScore, group, {id = key, target = offender.aircraftName, targetActor = offender.actorName})
      if (!world && ["aviation", "helicopters"].contains(group) && unitGroup(offender.aircraftName) == "army")
        addCounter(offender, "groundAirKills")
      let firstKill = !(victim?.isWorldAI ?? false) && firstEnemyKill == null
      if (firstKill)
        firstEnemyKill = key
      let deathCredit = {id = $"{victim.eid}:{victim.deaths}",
        target = world ? canonicalTargetName(victim.aircraftName) : victim.aircraftName, firstKill,
        targetActor = victim.actorName, targetBombs = victim.bombs,
        targetNuclear = isNuclearUnit(victim.aircraftName, victim.actorName), targetIsWorldAI = victim?.isWorldAI ?? false}
      if (offender.isLocal && profile.getProfile()?.activeBattle.passTasks != null && !deathCredit.targetIsWorldAI)
        deathCredit.passFacts <- getPassKillFacts(offender, victim)
      let fullKillScore = group == "army" ? 180 : group == "boats" || group == "ships" ? 30 : 450
      // Original severe damage pays80%; the same attacker's finish is20%,
      // while a teammate's finish pays40% and both receive one actual kill.
      let navalOwner = offenderRow(navalSevereOwners?[key] ?? ecs.INVALID_ENTITY_ID)
      let navalCompletion = navalOwner != null && navalOwner.team == offender.team
      let ownNavalCompletion = navalCompletion && navalOwner.uid == offender.uid
      let sameSevereOwner = severeOwner != null && countersFor(severeOwner) == countersFor(offender)
      let finalScore = ownNavalCompletion ? 15
        : severeOwner == null ? fullKillScore : sameSevereOwner ? 90 : 180
      addScore(offender, "kill", finalScore, group, deathCredit)
      finishScoutingAssist(key, offender, fullKillScore, group)
      if (severeOwner != null && !sameSevereOwner) {
        addKillCounters(severeOwner, group, world)
        if (!(victim?.isWorldAI ?? false) && unitGroup(severeOwner.aircraftName) == "army")
          addCounter(severeOwner, "groundAirKills")
        addScore(severeOwner, "kill", 0, group, deathCredit.__merge({severeKillCompletion = true}))
      }
      if (navalCompletion) {
        addCounter(navalOwner, "shipSevereDamage", -1)
        navalSevereOwners.$rawdelete(key)
        if (!ownNavalCompletion) {
          addCounter(navalOwner, "kills")
          addCounter(navalOwner, "navalKills")
          addScore(navalOwner, "kill", 0, group, deathCredit.__merge({severeKillCompletion = true, firstKill = false}))
        }
      }
      let target = victim.eid.tostring()
      let ground = group == "army"
      let diff = profile.getProfile()?.activeBattle.difficulty ?? "arcade"
      let nativeTimers = require("%scripts/offline/blkgetters.nut").get_game_params_blk().difficulty_settings.baseDifficulty
      let timers = nativeTimers?[diff == "realistic" ? "medium" : diff == "simulator" ? "hard" : "easy"]
      let criticalTimer = timers?.criticalOffenderPriorityTimer ?? 0.0
      let ordinaryTimer = timers?.lastOffenderTimer ?? 0.0
      let assistants = []
      foreach (uid, hit in contributors?[target] ?? {}) {
        let contributor = rows?[uid]
        if (contributor == null || uid == offender.uid || contributor == countersFor(severeOwner) || contributor.team == victim.team)
          continue
        // Ground disabling criticals survive the timer; an arbitrary hit does
        // not qualify. Naval survivability-crew contribution needs its own path.
        let critical = (hit?.critical ?? false) && get_mission_time() - (hit?.time ?? -100000.0) <= criticalTimer
        let recentHit = ordinaryTimer > 0.0 && get_mission_time() - (hit?.hitTime ?? -100000.0) <= ordinaryTimer
        if ((ground && (hit?.critical ?? false)) || ((group == "aviation" || group == "helicopters") && (critical || recentHit))) {
          addCounter(contributor, world ? "aiAssists" : "assists")
          assistants.append(contributor)
          addScore(contributor, "assist", ground ? 120 : 300, null, deathCredit)
        }
      }
      if (target in contributors)
        contributors.$rawdelete(target)
      recordSquadDeath(victim, offender, assistants)
    }
    if (victim != null) {
      if (["aviation", "helicopters"].contains(profile.getUnitGroup(victim.aircraftName))
          && (offender == null || offender == victim)) {
        let bots = profile.getProfile()?.activeBattle.botPlan.teams.reduce(@(all, team) all.extend(team.players), []) ?? []
        let nativeLive = []
        foreach (row in rows)
          if (!row.isDead && !row.isLocal) {
            let bot = bots.findvalue(@(value) value.actor == row.actorName && value.unit == row.aircraftName)
            if (bot != null)
              nativeLive.append(bot.id)
          }
        crashDeaths[victim.eid.tostring()] <- {army = victim.team, time = get_mission_time(), liveBotIds = nativeLive,
          victimBotId = bots.findvalue(@(bot) bot.actor == victim.actorName)?.id}
        matchPhysicalCrash(victim.eid.tostring())
      }
      // Credit the real death/assist/kill actions before advancing an AI life,
      // so its spawn-point ledger and next-vehicle decision see those events.
      if (victim.isLocal && !isSquadRoot && !(victim?.isWorldAI ?? false))
        notifyLocalLifeEnded(victim)
      let deathSnapshot = {victimEid = victim.eid, offenderEid = offender != victim ? offender?.eid : null}
      // Native WOP AI aircraft may carry isWorldAI, while TDM imported aircraft
      // squads also carry it. Only actors present in botPlan are AI bots that need
      // the normal next-life request; imported squads keep the old skip.
      let activeBattleNow = profile.getProfile()?.activeBattle
      let nuclearEscalation = activeBattleNow?.modeRules?.nuclearEscalation ?? false
      let knownBot = nuclearEscalation && activeBattleNow?.botPlan != null
        ? activeBattleNow.botPlan.teams.reduce(@(found, team) found
            ?? team.players.findvalue(@(player) player.actor == victim.actorName
                 && player.unit == victim.aircraftName), null)
        : null
      if (!isSquadRoot && (!(victim?.isWorldAI ?? false) || knownBot != null))
        aiDirector.onDeath(victim, airSituation(victim.team).__merge({confirmedDead = true}))
      let localPlayer = get_local_mplayer()
      let message = withKillFeedSquadNicknames({
        type = HUD_MSG_MULTIPLAYER_DMG, id = 2000000000 + seenDeaths.len(), isKill = true, offlineCombat = true,
        action = offender == null || offender == victim ? "crash" : "kill",
        playerId = killFeedPlayerId(offender, localPlayer), team = offender?.team ?? 0,
        unitName = killFeedUnitName(offender), unitNameLoc = killFeedUnitLabel(offender),
        victimPlayerId = killFeedPlayerId(victim, localPlayer), victimTeam = victim.team,
        victimEid = victim.eid.tostring().tointeger() & 0xffffffff,
        victimUnitName = victim.aircraftName, victimUnitNameLoc = killFeedUnitLabel(victim),
        offlineVictimParticipant = killFeedPolicy.isParticipant(victim)
        offlineVictimWorldAI = victim?.isWorldAI ?? false
        offlineOffenderParticipant = killFeedPolicy.isParticipant(offender)
        offlineVictimGround = isStandardAirMode(profile.getProfile()?.activeBattle)
          && offender != null && offender.team != victim.team && (victim?.isWorldAI ?? false)
          && unitGroup(victim.aircraftName) == "army"
      }, offender, victim)
      if (squadDeathRules?.infantryUnits != null) {
        if (squadDeathRules.infantryUnits?[victim.aircraftName]?.kind == "human")
          message.offlineVictimControlled <- victim.isLocal && controlledAtDeath(localInfantryControl(), evt.victim, evt?.victimPlayer)
        let nameAtDeath = @(r) !killFeedPolicy.isParticipant(r) ? "" : r.isLocal
          ? (profile.getProfile()?.name ?? localPlayer?.name ?? "") : botName(r)
        message.offlineKillerName <- nameAtDeath(offender)
        message.offlineVictimName <- nameAtDeath(victim)
        if (squadDeathRules.infantryUnits?[victim.aircraftName]?.kind == "human")
          message.victimUnitType <- UT_Human
        if (offender != null && squadDeathRules.infantryUnits?[offender.aircraftName]?.kind == "human")
          message.unitType <- UT_Human
      }
      if (offender != null && offender != victim && victim?.projectileOwner == offender.eid
          && killFeedPolicy.isAmmoAction(victim?.projectileAction))
        message.action = victim.projectileAction
      if (offender != null && victim?.projectileOwner == offender.eid && (victim?.projectileName ?? "") != "")
        message.killerProjectileName <- victim.projectileName
      let currentBattle = battleId
      // Original projectile metadata and the authoritative entity event may
      // arrive in either order. Keep one visible message and one score award.
      setTimeout(0.2, @() sendDeathMessage(message, deathSnapshot, currentBattle))
      log($"WTOFFLINE native combat death victim={victim.uid} offender={offender?.uid ?? -1} offenderKills={offender?.kills ?? 0} local={(offender?.isLocal ?? false)}")
    }
  }
}, {})

// These are existing original event-class names, conditionally exported by
// dasevents. Capture actual scalar payload fields rather than guessing their
// source/target member names. This bounded observer never awards currency.
let nativeDamageEvents = require("dasevents")
let nativeCriticalEvent = nativeDamageEvents?.EventOnPlayerCriticalHit
if (nativeCriticalEvent != null && ["class", "integer"].contains(typeof nativeCriticalEvent)) {
  ecs.register_es("wtoffline_original_critical_credit", {
    [nativeCriticalEvent] = function(evt, _eid, _comp) {
      if (!isActive())
        return
      collect()
      // Exact build's original tuple, not guessed field names: native emitter
      // eb7901..eb79f0 stores source OffenderData UID in [1] and victim Unit.id
      // in [3], both masked by0x7ff. Slots0/2 are network-player bytes (255 for
      // AI), so those slots must never be mistaken for local roster identities.
      let sourceId = evt[1]
      let targetId = evt[3]
      let sources = rows.filter(@(row) row.nativeId >= 0 && (row.nativeId & 0x7ff) == sourceId)
      let targets = rows.filter(@(row) row.nativeId >= 0 && (row.nativeId & 0x7ff) == targetId)
      if (sources.len() != 1 || targets.len() != 1)
        return
      let offender = sources.values()[0]
      let victim = targets.values()[0]
      if (!["aviation", "helicopters"].contains(unitGroup(victim.aircraftName)))
        return
      // Native plus part-damage notifications share one qualified critical
      // ledger. Full entity generations remain in the deduplication key.
      recordCritical(victim, offender, "native_critical", $"native-critical:{victim.eid}:{offender.eid}")
    }
  }, {})
}
foreach (name in ["EventOnPlayerWeaponDamage", "EventOnZoneDamage"]) {
  let eventType = nativeDamageEvents?[name]
  if (eventType == null || !["class", "integer"].contains(typeof eventType))
    continue
  let eventName = name
  ecs.register_es($"wtoffline_original_{name.tolower()}_audit", {
    [eventType] = function(evt, _eid, _comp) {
      if (!isActive() || nativeWeaponAuditCount >= 16)
        return
      resetIfChanged()
      nativeWeaponAuditCount++
      let fields = {}
      try {
        foreach (key, value in evt) {
          if (fields.len() >= 32)
            break
          let kind = typeof value
          if (["integer", "float", "bool", "string", "null"].contains(kind))
            fields[key.tostring()] <- kind == "string" && value.len() > 120 ? value.slice(0, 120) : value
          else
            fields[key.tostring()] <- $"<{kind}>"
        }
      }
      catch (error) {
        fields.enumerationError <- error.tostring()
      }
      log($"WTOFFLINE original weapon event {eventName} {object_to_json_string(fields)}")
    }
  }, {comps_ro = [["unit__missionName", ecs.TYPE_STRING, ""]]})
}

function getPlayers(team = GET_MPLAYERS_LIST, localOnly = false) {
  collect()
  let nativePlayer = get_local_mplayer()
  if (nativePlayer == null)
    return (team == 1 || team == 2) ? defenseRoster.filter(@(r) r.team == team) : defenseRoster
  let result = []
  let localScore = localTotals()
  let modeRules = profile.getProfile()?.activeBattle.modeRules
  let infantryBattle = modeRules?.infantryUnits != null
  let fleetBattle = modeRules?.group == "fleet"
  let actor = controlledActor()
  foreach (uid, row in rows) {
    if (localOnly && !row.isLocal)
      continue
    if (!killFeedPolicy.isParticipant(row))
      continue
    if (row.isLocal && row.actorName != actor)
      continue
    if ((team == 1 || team == 2) && team != row.team)
      continue
    let item = clone nativePlayer
    if (row.isLocal) {
      item.isLocal <- true
      item.isBot <- false
      item.name = profile.getProfile()?.name ?? nativePlayer.name
      item.userId <- profile.getProfile()?.userId ?? "1"
      item.offlineLineup <- profile.getProfile()?.activeBattle.modeRules.lineup ?? getCrewUnits()
      let squad = profile.getProfile()?.activeBattle.player
      item.clanTag <- profile.getProfile()?.activeBattle.squadronRoster.player.tag ?? ""
      item.squadId <- squad?.squadId ?? -1
      item.autoSquad <- squad?.autoSquad ?? false
      item.squadScore <- squad?.squadScore ?? 0
      item.deaths = localScore.deaths
      if (infantryBattle) {
        item.humanKills <- localScore.humanKills
        item.groundKills = localScore.groundKills
        item.kills = localScore.airKills
        item.navalKills = localScore.navalKills
        item.aiKills <- 0
        item.aiGroundKills <- 0
        item.aiNavalKills <- 0
      }
      else if (isStandardAirMode(profile.getProfile()?.activeBattle)) {
        // Native builder counters can classify an unowned mission plane as a
        // player kill. The generation-aware bridge owns all participant kills.
        item.groundKills = localScore.groundKills
        item.kills = localScore.airKills
        item.navalKills = localScore.navalKills
      }
      else {
        item.groundKills = max(localScore.groundKills, max(item?.groundKills ?? 0, item?.aiGroundKills ?? 0))
        // Native builder counters may include ship victories in item.kills.
        item.kills = fleetBattle ? localScore.airKills : max(item?.kills ?? 0, localScore.airKills)
        item.navalKills = fleetBattle ? localScore.navalKills : max(item?.navalKills ?? 0, localScore.navalKills)
      }
    }
    else {
      foreach (field in ["kills", "groundKills", "navalKills", "aiKills", "aiGroundKills", "aiNavalKills", "assists", "scoutKills", "score", "awardDamage", "captureZone", "damageZone", "missionAliveTime"])
        item[field] <- 0
      item.id <- 1000 + uid
      item.userId <- (100000 + uid).tostring()
      item.name = botName(row)
      let side = ecRosterTeam(row.team) == 1 ? "ally" : "enemy"
      let bot = profile.getProfile()?.activeBattle.botPlan.teams.findvalue(@(value) value.name == side)
        ?.players.findvalue(@(value) value?.actor == row.actorName)
      // Synthetic rows must not inherit the local native player's squad awards.
      item.squadScore <- bot?.squadScore ?? 0
      item.autoSquad <- bot?.autoSquad ?? false
      item.squadId <- bot?.squadId ?? -1
      if (bot != null) {
        if (profile.getProfile()?.activeBattle.modeRules.cooperative ?? false)
          require("%scripts/offline/botidentity.nut").registerTitle(bot, row.eid, battleId, false,
            profile.getUnitGroup(bot.unit) == "army")
        item.title <- bot?.title ?? ""
        if (bot?.taskRoster != null && bot?.level != null) {
          let ranks = require("%scripts/ranks.nut")
          item.exp <- ranks.expPerRank?[bot.level - 1] ?? 0
          item.prestige <- ranks.getPrestigeByRank(bot.level)
        }
        item.offlineBotId <- bot.id
        item.offlineLineup <- bot.lineup
        item.userId = bot.localUserId
        item.squadId <- bot.squadId
        item.state <- (bot?.departed ?? false) && (bot?.exitAt ?? 0) <= get_mission_time()
          ? PLAYER_HAS_LEAVED_GAME : row.isDead ? PLAYER_IN_RESPAWN : PLAYER_IN_FLIGHT
      }
      item.groundKills = row.groundKills
      item.humanKills <- row?.humanKills ?? 0
      item.kills = row.airKills
      item.navalKills = row.navalKills
      item.deaths = row.deaths
      item.isLocal = false
      let lanActor = profile.getProfile()?.activeBattle?.lanActors?.findvalue(@(peer) peer.actor == row.actorName)
      item.isBot <- lanActor == null
      if (lanActor != null)
        item.offlineLanMemberId <- lanActor.id
      item.clanTag <- bot?.clanTag ?? ""
      if (!("squadId" in item))
        item.squadId <- -1
    }
    // Native scoreboard/kill-feed widgets compare rows with
    // get_player_army_for_hud()/get_mp_local_team(), so keep the physical army.
    item.team <- row.team
    item.offlineStatsActorEid <- row.eid.tostring()
    item.offlineStatsActorUid <- row.uid
    item.offlineStatsActorName <- row.actorName
    item.offlineBattleTag <- item?.clanTag ?? ""
    let displayedScore = row.isLocal ? localScore : row
    foreach (field in ["aiKills", "aiGroundKills", "aiNavalKills"])
      item[field] <- displayedScore?[field] ?? 0
    item.offlineGroundAirKills <- displayedScore?.groundAirKills ?? 0
    item.score = max(item?.score ?? 0, displayedScore.score)
    item.scoreForExpEvents <- clone displayedScore.scoreForExpEvents
    if (row.isLocal) {
      let nativeEvents = get_player_score_for_exp_events((nativePlayer?.userId ?? "1").tointeger())
      let participantEvents = [EXP_EVENT_KILL, EXP_EVENT_KILL_GROUND, EXP_EVENT_KILL_HUMAN,
        EXP_EVENT_ASSIST, EXP_EVENT_SEVERE_DAMAGE].map(@(code) $"event{code}")
      foreach (key, value in nativeEvents ?? {}) {
        // These builder events do not distinguish a mission plane from a
        // participant. Keep native landing/objective/other score breakdowns.
        if (isStandardAirMode(profile.getProfile()?.activeBattle) && participantEvents.contains(key))
          continue
        item.scoreForExpEvents[key] <- max(value, item.scoreForExpEvents?[key] ?? 0)
      }
    }
    item.assists = isStandardAirMode(profile.getProfile()?.activeBattle)
      ? displayedScore.assists : max(item?.assists ?? 0, displayedScore.assists)
    item.scoutKills <- max(item?.scoutKills ?? 0, displayedScore?.scoutKills ?? 0)
    item.captureZone = max(item?.captureZone ?? 0, displayedScore.captures)
    item.aircraftName = row.aircraftName
    item.airSevereDamage <- max(0, countersFor(row)?.airSevereDamage ?? 0)
    if (profile.getProfile()?.activeBattle.modeRules.group == "fleet")
      item.shipSevereDamage <- max(row.isLocal ? nativePlayer?.shipSevereDamage ?? 0 : 0,
        displayedScore?.shipSevereDamage ?? 0)
    item.isDead = row.isDead
    if (item?.offlineLanMemberId != null)
      require("%scripts/offline/lanbattle.nut").applyPeerScore(item, item.offlineLanMemberId)
    result.append(item)
  }
  if (localOnly)
    return result
  if (lastRosterCount != rows.len()) {
    lastRosterCount = rows.len()
    log($"WTOFFLINE native combat roster observed units={rows.len()}")
  }
  if (team == GET_MPLAYERS_LIST && result.len() && (profile.getProfile()?.activeBattle.modeRules.cooperative ?? false))
    defenseRoster = result
  require("%scripts/offline/squads.nut").publish(result)
  return result
}

function getTeamCountry(team) {
  let rules = profile.getProfile()?.activeBattle.modeRules
  if (rules?.infantryUnits != null && (team == 1 || team == 2))
    return rules.countries[team.tostring()][0]
  if (rules?.eventId == "great_war" && (team == 1 || team == 2))
    return (team == 1) == (rules.side == "entente") ? "country_triple_entente" : "country_germany_empire"
  collect()
  let row = rows.findvalue(@(value) value.team == team)
  return profile.getUnitCountry(row?.aircraftName ?? "")
}

// Deduplication covers actual vehicle entities only. Projectile destruction
// has no roster-death bridge and must continue through the original HUD path.
// This check never attributes a killer or changes scores.
function bridgesNativeVictim(data) {
  let name = data?.victimUnitName ?? ""
  let team = data?.victimTeam
  if (name == "" || team == null) return false
  if (rows.findvalue(@(row) row.aircraftName == name && row.team == team) != null)
    return true
  local found = false
  units(function(_eid, comp) {
    let full = comp.unit__className
    let slash = full.indexof("/")
    let model = slash == null ? full : full.slice(slash + 1)
    if (model == name && comp.team == team) found = true
  })
  return found
}

function localAircraftIsUndamaged() {
  if (!isActive())
    return false
  collect()
  let actor = controlledActor()
  let row = rows.findvalue(@(value) value.isLocal && !value.isDead && value.actorName == actor)
  return row?.airHealth == 0
}

// The builder's MPlayer death bit can lag behind changeUnit/control handoffs.
// Map/deployment decisions must follow the actual controlled roster entity.
function infantrySquadAlive() {
  let active = profile.getProfile()?.activeBattle
  if (active?.modeRules.infantryUnits == null || !isInFlight() || !active.lives.len()
      || active.modeRules.infantryUnits[active.lives.top().unit].kind != "human")
    return null
  if (eliminatedLocalSquad?.battle == active.id && eliminatedLocalSquad.life == active.lives.len())
    return false
  if (active?.modeRules.squadSorties ?? false) {
    let root = active.lives.top()?.entryEid
    let status = infantrySquadRecords(function(_, rec) {
      if (rec.inf_record__actor != "player" || !rec.inf_record__armed)
        return null
      let members = rec.inf_record__members.getAll()
      if (root != eidNumber(rec.inf_record__root) && members.findindex(@(m) root == eidNumber(m)) == null)
        return null
      if (rec.inf_record__spent)
        return false
      foreach (member in members)
        if (infantryMembers(member, @(_eid, c) c.isAlive && c.inf_squad__root == rec.inf_record__root))
          return true
      return null
    })
    if (status != null)
      return status
  }
  let playerId = get_local_mplayer()?.id
  local alive = null
  infantryOwners(function(owner, player) {
    if (player.base_player_id != playerId)
      return
    let squad = player.squad_members_ui__controlledSquadEid
    if (squad != ecs.INVALID_ENTITY_ID)
      observedSquadLife = {battle = active.id, life = active.lives.len(), squad}
    if (observedSquadLife?.battle != active.id || observedSquadLife.life != active.lives.len())
      return
    infantrySquads(observedSquadLife.squad, function(_eid, info) {
      if (info.squad__ownerPlayer == owner)
        alive = info.squad__isAlive
    })
  })
  return alive
}

function localIsDeadForDeployment() {
  // A dead local player must be allowed to respawn even when AI squadmates
  // are still alive; the native participant record can otherwise keep the
  // whole deployment screen blocked after the first infantry death.
  if ((get_local_mplayer()?.isDead ?? false) && !is_player_unit_alive()) {
    log("WTOFFLINE local dead for deployment via mplayer")
    return true
  }
  let alive = infantrySquadAlive()
  // The native participant record can lag behind the controlled unit after
  // a vehicle replacement or support-aircraft handoff.
  return alive != null ? !alive : (get_local_mplayer()?.isDead ?? false) && !is_player_unit_alive()
}

function localControlledUnitIsAlive() {
  if (!isActive())
    return false
  let alive = infantrySquadAlive()
  if (alive != null)
    return alive
  if ((get_local_mplayer()?.isDead ?? false) && profile.getProfile()?.activeBattle.modeRules.infantryUnits != null)
    return false
  collect()
  let actor = controlledActor()
  return rows.findvalue(@(row) row.isLocal && row.actorName == actor
    && !row.isDead && !row.isDelayed) != null
}

function considerTransitions() {
  if (!isActive())
    return
  collect()
  let active = profile.getProfile()?.activeBattle
  if (active?.modeRules.id == "offline_army_realistic" && (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false)) {
    let armed = rows.findvalue(@(row) !row.isDead && !(row?.isDelayed ?? true)
      && !(row?.readyToDie ?? false)
      && isNuclearUnit(row.aircraftName, row.actorName)) != null
    setNuclearWarning(armed && active?.nuclearDetonation == null)
  }
  if (get_mission_time() >= nextBombingAt) {
    nextBombingAt = get_mission_time() + 0.5
    flushNativeBombing()
  }
  observeNativeScouting()
  updatePlayerScouts()
  aiDirector.updateElimination(rows, getCrewUnits().findvalue(canSpawn) != null)
  aiDirector.considerTransitions(rows, function(team) {
    collect()
    return airSituation(team)
  })
}

function getArmedNuclearFinish() {
  collect()
  let actor = controlledActor()
  let row = rows.findvalue(@(r) r.isLocal && r.actorName == actor && !r.isDead && !r.isDelayed)
  if (row == null || (row?.bombs ?? 0) <= 0 || !isNuclearUnit(row.aircraftName, row.actorName))
    return null
  return {unit = row.aircraftName, eid = eidNumber(row.eid), bombs = row.bombs}
}

return {queryLanUnits = units, allowInfantryKillerCard, bridgesNativeVictim, isNativeVictimParticipant, isNativeOffenderParticipant, nativeMessageWithParticipant, isActive, getCrewUnits, infantryUsesLeft, canSpawn, canPreview, readyMask, markSpawned, getPlayers, getTeamCountry, considerTransitions, localAircraftIsUndamaged, localControlledUnitIsAlive, localIsDeadForDeployment, markBailoutIntent, flushNativeBombing, setNuclearWarning,
  getLocalScore = @() localTotals().score,
  getPassSupport = @() clone passSupport,
  getArmedNuclearFinish,
  getSupportBoundaryResult = supportBoundaryResult,
  setRosterDeathTickets,
  rememberAirBombingLoadout,
  getLocalResult = function() {
    collect()
    return resultFromCounters(localTotals())
  },
  available = @() getCrewUnits().filter(canSpawn)}

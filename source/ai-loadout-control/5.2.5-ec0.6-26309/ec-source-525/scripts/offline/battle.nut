from "%scripts/offline/playersession.nut" import getDirectory
from "%globalScripts/hangarMiscConsts.nut" import BULLETS_SETS_QUANTITY
import "DataBlock" as DataBlock
import "%sqstd/ecs.nut" as ecs
from "dagor.system" import get_arg_value_by_name
from "guiMission" import select_mission_full, get_current_mission_desc
from "mission" import set_game_mode, get_local_mplayer, get_game_type, get_mission_time
from "eventbus" import eventbus_subscribe, eventbus_send
from "%globalScripts/controls/shortcutActions.nut" import setShortcutOn, setShortcutOff
from "dagor.workcycle" import defer, setTimeout, setInterval, clearTimer
from "dagor.time" import get_time_msec
from "math" import sqrt
from "app" import pauseGame
from "gameplayBinding" import isInFlight, closeIngameGui, disableFlightMenu, inFlightMenu
from "guiRespawn" import doRespawnPlayer, selectRespawnBase, highlightRespawnBase
from "unit" import get_player_unit_name, is_player_unit_alive
from "%appGlobals/controlledHeroEid.nut" import controlledHeroEid
from "%sqStdLibs/helpers/subscriptions.nut" import addListenersWithoutEnv
from "hudState" import getHudGuiState, HudGuiState, show_hud
from "guiMission" import get_mission_status, MISSION_STATUS_SUCCESS, MISSION_STATUS_FAIL, get_mp_tbl_teams, leave_mp_session, GO_FAIL
from "guiOptions" import set_cd_preset, get_cd_preset
from "%globalScripts/difficultyConsts.nut" import DIFFICULTY_CUSTOM
from "warpoints" import stat_get_exp
from "%globalScripts/gameModeNativeConsts.nut" import GM_BUILDER
from "%globalScripts/gameTypeConsts.nut" import GT_VERSUS
from "%globalScripts/missionTeamScores.nut" import ticketsTeamA, ticketsTeamB
from "%scripts/dagui_library.nut" import *
from "%scripts/offline/blkgetters.nut" import get_wpcost_blk
from "%scripts/weaponry/modificationInfo.nut" import getModificationByName
from "%scripts/dagui_natives.nut" import get_auto_refill, local_player_has_feature
from "%scripts/options/optionsExtNames.nut" import USEROPT_AUTO_SQUAD, OPTIONS_MODE_GAMEPLAY
from "%scripts/sqDagui/framework/msgBox.nut" import destroyMsgBox

// Offline deployment replaces the native respawn screen's apply path, so the
// native "respawn finished -> show_hud(true)" is not guaranteed.  gui_start_hud
// on an already-active, keep-loaded Hud only re-inits it; while the scene is
// hidden Hud.reinitScreen() defers and returns, so HudAir is never created.
// Restore both the native visibility flag and the active Hud handler.
function restoreDeploymentHud() {
  eventbus_send("gui_start_hud")
  show_hud(true)
  eventbus_send("on_show_hud", {show = true})
  let { handlersManager } = require("%scripts/baseGuiHandlerManagerWT.nut")
  let { is_gui_handler_instance } = require("%scripts/sqDagui/framework/gui_handlers.nut")
  let active = handlersManager.getActiveBaseHandler()
  // show_hud(true) does not emit an event when the flag is already true; force
  // the Hud handler to show its scene and finish the deferred re-init.
  if (is_gui_handler_instance(active, "Hud"))
    active.onShowHud(true, true)
  log("WTOFFLINE deployment HUD visibility restored")
}


// Ordinary Ground RB spawn requests
let useGroundSpawnAdmission = require("%scripts/offline/ground_spawn_scope.nut")
let profileStore = require("%scripts/offline/profile.nut")
let nativeMods = require("%scripts/offline/nativemods.nut")
let combat = require("%scripts/offline/combat.nut")
let savedResult = require("%scripts/offline/battleresults.nut")
let participation = require("%scripts/offline/battleparticipation.nut")
let missionBuilder = require("%scripts/offline/missionbuilder.nut")
let worldBuilder = require("%scripts/offline/worldbuilder.nut")
let greatWar = require("%scripts/offline/greatwarmission.nut")
let infantryMission = require("%scripts/offline/infantrymission.nut")
let aiDirector = require("%scripts/offline/aidirector.nut")
let spawnPoints = require("%scripts/offline/spawnpoints.nut")
let crewReplenish = require("%scripts/offline/crewreplenish.nut")
let nuclearCinematic = require("%scripts/offline/nuclearcinematic.nut")
let nuclearControl = require("%scripts/offline/nuclearcontrol.nut")
let liveStats = require("%scripts/hud/hudLiveStats.nut")
require("%scripts/offline/battleawards.nut")
local smokeExitBattle = null
local combatPoll = null
local combatPollBattle = null
local respawnPending = false
local respawnPendingAt = 0
local startPending = false
local pendingNativeBattle = null
local pendingNativeUnit = null
local pendingNativeTarget = null
local pendingNativeSpawnToken = ""
local groundRespawnSequence = 0
local groundRespawnOutcome = null
local deploymentBattle = null
local deploymentReadyAt = 0
local launchedWeapon = ""
local releasedTeamsBattle = null
local deploymentQueue = null
local processDeploymentQueue = null
// Retain the same ECS request and ledger receipt across a GUI hot reload.
let entryState = mkHardPersist("offline.infantryEntry")("sameMission",
  {battleId = null, token = "", request = ecs.INVALID_ENTITY_ID, deadline = 0, observedEid = 0, retryAt = 0, failure = null})
local entryOutcomeSent = false
local pollInfantryEntry = null
function clearInfantryEntry() {
  entryState.battleId = null
  entryState.token = ""
  entryState.request = ecs.INVALID_ENTITY_ID
  entryState.deadline = 0
  entryState.observedEid = 0
  entryState.retryAt = 0
  entryState.failure = null
  entryOutcomeSent = false
}
local nuclearBattle = null
local nuclearArmy = 0
local nuclearExitRequested = null
local nuclearExitMenuConfirmed = false
local nuclearExitWait = null
local nuclearQuitAcknowledged = null
local nuclearResultTimer = null
local nuclearStatisticsTimer = null
local nuclearDebriefTimer = null
local nuclearStatisticsAt = 0
local nuclearLossExitAt = -10000
local settleBattle = null
local savedGreatWarInfantryFeature = null

let greatWarInfantryFeature = @() require("blkGetters").get_game_settings_blk()?.features.HumanOfllineMissions

function restoreGreatWarInfantry() {
  if (savedGreatWarInfantryFeature == null)
    return
  greatWarInfantryFeature()?.setFrom(savedGreatWarInfantryFeature)
  savedGreatWarInfantryFeature = null
}

function armOfflineInfantryFeature(message) {
  let feature = greatWarInfantryFeature()
  if (feature == null)
    throw "Native offline infantry feature declaration is missing"
  savedGreatWarInfantryFeature = DataBlock()
  savedGreatWarInfantryFeature.setFrom(feature)
  let offline = DataBlock()
  offline.condition = ""
  feature.setFrom(offline)
  if (!local_player_has_feature("HumanOfllineMissions", false))
    throw "Native offline infantry feature did not activate"
  log(message)
}

function enableGreatWarInfantry() {
  armOfflineInfantryFeature("WTOFFLINE Great War native infantry enabled for this sortie")
}

function didWin(active, status) {
  if (nuclearBattle == active.id)
    return nuclearArmy == 1
  if (status != MISSION_STATUS_SUCCESS && status != MISSION_STATUS_FAIL)
    return false
  let teams = get_mp_tbl_teams()
  let localArmy = active?.modeRules.navalECArmy ?? 1
  let allyTickets = teams?[localArmy - 1]?.tickets
  let enemyTickets = teams?[2 - localArmy]?.tickets
  if (allyTickets != null && enemyTickets != null) {
    if (allyTickets <= 0 && enemyTickets > 0)
      return false
    if (enemyTickets <= 0 && allyTickets > 0)
      return true
  }
  return status == MISSION_STATUS_SUCCESS
}

function customBattleTimeLimit(active) {
  if (active?.customRoom == null)
    return 0
  let selected = active?.modeRules.customSettings.timeLimit ?? 0
  if (selected > 0)
    return selected * 60
  let desc = DataBlock()
  get_current_mission_desc(desc)
  return max(0, desc?.timeLimit ?? 0) * 60
}

function showNaturalResult(active, timeLimitSeconds) {
  if (!isInFlight() || active == null || (active?.deploymentPending ?? false))
    return
  let status = get_mission_status()
  if (status == MISSION_STATUS_SUCCESS || status == MISSION_STATUS_FAIL) {
    if (nuclearBattle != active.id || get_time_msec() >= nuclearStatisticsAt)
      settleBattle(active, didWin(active, status), true)
    return
  }
  if (active?.customRoom == null || nuclearBattle == active.id || savedResult.get()?.id == active.id)
    return
  let lan = require("%scripts/offline/lanbattle.nut")
  if (lan.wasInterrupted(active))
    return
  if (!(active?.lanHost ?? false) && (active?.lanActors.len() ?? 0) > 0) {
    let won = lan.hostResult(active)
    if (won != null)
      settleBattle(active, won, true, true)
    return
  }
  // Builder's multiplayer timer can send the client straight to debriefing
  // while the single-mission status remains RUNNING. Capture the final native
  // ticket pools here, with the local actor and HUD still present.
  if (timeLimitSeconds <= 0 || get_mission_time() < timeLimitSeconds)
    return
  let teams = get_mp_tbl_teams()
  let air = active.modeRules.group == "aviation"
  let ours = air ? ticketsTeamA.get() : teams?[0]?.tickets
  let theirs = air ? ticketsTeamB.get() : teams?[1]?.tickets
  if (ours == null || theirs == null)
    return
  log($"WTOFFLINE custom time limit reached seconds={timeLimitSeconds} nativeTickets={ours}/{theirs}")
  settleBattle(active, ours > theirs, true, true, ours == theirs)
}

function getDeploymentQueue() {
  let active = profileStore.getProfile()?.activeBattle
  if (deploymentQueue != null && (deploymentQueue.battleId != active?.id || !(active?.deploymentPending ?? false)))
    deploymentQueue = null
  return deploymentQueue
}

function cancelDeploymentQueue() {
  deploymentQueue = null
  eventbus_send("offlineDeploymentQueueChanged", {})
}

function releaseTeams(active) {
  if (releasedTeamsBattle == active.id)
    return
  releasedTeamsBattle = active.id
  // Do not use the managed ground-first template for the AI roster.  It only
  // queues/reserves each actor, and the initial actors can stay delayed with no
  // native task (Fulda: 31 GROUND_SPAWN first, only 4 late AI objectives).
  // The normal start-teams request wakes every actor immediately; the ground
  // AI controller then supplies its own objective.
  ecs.g_entity_mgr.createEntity("wtoffline_start_teams_request", {
    wtoffline_start_teams__grouped = active.mission == "WTOFFLINE_TankDomination",
    wtoffline_start_teams__airRadarHeight = active?.modeRules.id == "offline_aviation_realistic",
    wtoffline_start_teams__individualCount = active?.modeRules != null ? active.participantCount : 0
  })
  pauseGame(false)
}

function deploymentSeconds() {
  return (profileStore.getProfile()?.activeBattle.deploymentPending ?? false)
    ? max(0, ((deploymentReadyAt - get_time_msec() + 999) / 1000).tointeger()) : 0
}

function armCombat() {
  let active = profileStore.getProfile()?.activeBattle
  if (!combat.isActive() || combatPollBattle == active.id)
    return
  if (combatPoll != null)
    clearTimer(combatPoll)
  combatPollBattle = active.id
  if (active?.customRoom != null)
    require("%scripts/offline/lanbattle.nut").startSync(active)
  let timeLimitSeconds = customBattleTimeLimit(active)
  if (active?.modeRules.id == "offline_army_realistic" && (active?.spawnPoints.botsEnabled ?? active?.spawnPoints.enabled ?? false)) {
    let soundConfig = DataBlock()
    let soundLoaded = soundConfig.tryLoad("config/sound_studio.blk", true)
    log($"WTOFFLINE nuclear sound configuration loaded={soundLoaded}")
    if (soundLoaded) {
      let effects = soundConfig?.misc_effects
      if (effects?.pathAmbient != null && effects?.eventAirDefenceAlarm != null)
        ecs.g_entity_mgr.createEntity("wtoffline_nuclear_warning", {
          wtoffline_siren__path = $"{effects.pathAmbient}/{effects.eventAirDefenceAlarm}"
        })
    }
  }
  let world = active?.modeRules.map
  if (active?.modeRules.id == "offline_army_realistic" && typeof (world?.level) == "string")
    ecs.g_entity_mgr.createEntity("wtoffline_ground_navigation_map", {ground_nav__level = world.level})
  if (typeof world == "table" && world?.captures != null) {
    let captures = world.captures
    let radius = function(index) {
      let axis = captures?[index].tm[0]
      return axis == null ? 0.0 : sqrt(axis[0] * axis[0] + axis[2] * axis[2])
    }
    ecs.g_entity_mgr.createEntity("wtoffline_map_context", {
      wtoffline_map__radius0 = radius(0),
      wtoffline_map__radius1 = radius(1),
      wtoffline_map__radius2 = radius(2),
      wtoffline_map__capture0 = captures?[0].name ?? "",
      wtoffline_map__capture1 = captures?[1].name ?? "",
      wtoffline_map__capture2 = captures?[2].name ?? ""
    })
  }
  log($"WTOFFLINE native combat type={get_game_type()} versus={(get_game_type() & GT_VERSUS) != 0}")
  log("WTOFFLINE native shortcut mappings: statistics then tactical map")
  debugTableData(require("%scripts/controls/controlsCompatibility.nut").getShortcuts(["ID_MPSTATSCREEN", "ID_TACTICAL_MAP"]))
  if (get_arg_value_by_name("offlineSmokeStats") != null) {
    foreach (name, value in require("controls"))
      if (name.tolower().contains("shortcut") || name.tolower().contains("pressed"))
        log($"WTOFFLINE controls API {name} {typeof value}")
    setTimeout(5.0, function() {
      log("WTOFFLINE smoke native ID_MPSTATSCREEN down")
      setShortcutOn("ID_MPSTATSCREEN")
    })
    setTimeout(20.0, function() {
      log("WTOFFLINE smoke native ID_MPSTATSCREEN up")
      setShortcutOff("ID_MPSTATSCREEN")
    })
    setTimeout(25.0, function() {
      log("WTOFFLINE smoke native ID_TACTICAL_MAP down")
      setShortcutOn("ID_TACTICAL_MAP")
    })
    setTimeout(40.0, function() {
      log("WTOFFLINE smoke native ID_TACTICAL_MAP up")
      setShortcutOff("ID_TACTICAL_MAP")
    })
  }
  local deathShown = false
  local deathTimer = null
  local nextDefenseRoster = 0.0
  local nextReplayScore = 0.0
  combatPoll = function() {
    if (!combat.isActive() || profileStore.getProfile()?.activeBattle.id != active.id) {
      combat.setNuclearWarning(false)
      clearTimer(combatPoll)
      if (deathTimer != null)
        clearTimer(deathTimer)
      combatPoll = null
      combatPollBattle = null
      return
    }
    nuclearControl.tick()
    if (respawnPending && respawnPendingAt > 0 && get_time_msec() - respawnPendingAt > 15000) {
      // A backend queue flooded by bot respawn requests can lose the begin_life
      // callback; never leave the player permanently unable to deploy.
      log($"WTOFFLINE respawn pending timeout, clearing pending ({(get_time_msec() - respawnPendingAt)} ms)")
      respawnPending = false
      respawnPendingAt = 0
    }
    if (pollInfantryEntry?(profileStore.getProfile()?.activeBattle))
      return
    let current = profileStore.getProfile().activeBattle
    let replayTime = get_mission_time()
    if (replayTime >= nextReplayScore) {
      require("%scripts/replays/replayMetadata.nut").captureScores(active.id, combat.getPlayers(), replayTime)
      nextReplayScore = replayTime + 5.0
    }
    let player = get_local_mplayer()
    let playing = !respawnPending && !current.deploymentPending && (is_player_unit_alive()
      || (current?.modeRules.infantryUnits != null && combat.localControlledUnitIsAlive()))
    participation.observe(current, get_mission_time(), playing, max(player?.score ?? 0, combat.getLocalScore()))
    showNaturalResult(current, timeLimitSeconds)
    if (savedResult.get()?.id == active.id)
      return
    if (nuclearBattle == active.id)
      return
    require("%scripts/offline/chat.nut").tick()
    if (active?.modeRules.cooperative ?? false) {
      let now = get_mission_time()
      if (now >= nextDefenseRoster) {
        combat.getPlayers()
        nextDefenseRoster = now + 2.0
      }
      crewReplenish.poll()
      require("%scripts/offline/crewphysical.nut").tick()
      return
    }
    processDeploymentQueue?()
    if (nuclearBattle != active.id)
      aiDirector.tick()
    crewReplenish.poll()
    require("%scripts/offline/crewphysical.nut").tick()
    combat.considerTransitions()
    // Native isDead may describe the owned tank during a temporary plane.
    // The dedicated exact-EID death/control watcher owns its return handoff.
    if (nuclearControl.isControlling()) {
      if (deathTimer != null) {
        clearTimer(deathTimer)
        deathTimer = null
      }
      deathShown = false
      return
    }
    // A changeUnit handoff briefly has no live native owner. It is neither a
    // new player death nor a reason to enter spectator/deploy a second time.
    if (respawnPending || (profileStore.getProfile()?.activeBattle.deploymentPending ?? false)) {
      if (deathTimer != null) {
        clearTimer(deathTimer)
        deathTimer = null
      }
      deathShown = false
      return
    }
    let dead = !combat.localControlledUnitIsAlive() && combat.localIsDeadForDeployment()
    if (dead && !deathShown) {
      deathShown = true
      let { handlersManager } = require("%scripts/baseGuiHandlerManagerWT.nut")
      let { is_gui_handler_instance } = require("%scripts/sqDagui/framework/gui_handlers.nut")
      let activeHud = is_gui_handler_instance(handlersManager.getActiveBaseHandler(), "Hud")
      log($"WTOFFLINE death screen hudState={getHudGuiState()} activeHud={activeHud}")
      // Keep the HUD visibility flag untouched. Hiding it here removed the
      // entire HUD when a battle ended before the player respawned (the native
      // result screen only draws the stat overlay, not the HUD).
      if (deathTimer != null)
        clearTimer(deathTimer)
      deathTimer = function() {
        if (!combat.isActive() || nuclearBattle == active.id || nuclearControl.isControlling()
            || profileStore.getProfile()?.activeBattle.id != active.id || combat.localControlledUnitIsAlive()
            || !combat.localIsDeadForDeployment()) {
          deathTimer = null
          return
        }
        // Keep the fallback for deaths without a replay. The native camera owns
        // the screen while its replay is still playing.
        if (getHudGuiState() == HudGuiState.GUI_STATE_KILLER_CAMERA) {
          setTimeout(0.5, deathTimer)
          return
        }
        deathTimer = null
        log($"WTOFFLINE death timer -> gui_start_respawn hudState={getHudGuiState()}")
        eventbus_send("gui_start_respawn")
      }
      setTimeout(6.0, deathTimer)
    }
    else if (!dead && deathShown && !respawnPending) {
      if (deathTimer != null) {
        clearTimer(deathTimer)
        deathTimer = null
      }
      deathShown = false
      disableFlightMenu(false)
      inFlightMenu(false)
      let resumed = (active?.modeRules.squadSorties ?? false) ? combat.localControlledUnitIsAlive() : doRespawnPlayer()
      closeIngameGui()
      restoreDeploymentHud()
      selectRespawnBase(-1)
      highlightRespawnBase(-1)
      log($"WTOFFLINE native crew control resumed={resumed}")
    }
  }
  setInterval(0.5, combatPoll)
}

function getBattleMode(unit) {
  return (unit?.isTank() ?? false) ? "tank" : (unit?.isAir() ?? false) ? "air"
    : (unit?.isShipOrBoat() ?? false) ? "naval" : (unit?.isHelicopter() ?? false) ? "helicopter" : null
}

function getSpawnPoint(unit, missionName, spawnName = "") {
  let active = profileStore.getProfile()?.activeBattle
  let hasWorld = typeof (active?.modeRules.map) == "table"
  if (hasWorld) {
    if (unit.isHelicopter())
      return spawnName.contains("spawn1") ? "player_heli_far" : "player_heli_near"
    if (unit.isAir() && spawnName.contains("airfield")) {
      if (active.modeRules.group == "fleet" && active.modeRules?.navalPlayerAir == true
          && !worldBuilder.hasFleetParking())
        return "player_air_spawn"
      return "player_airfield_spawn"
    }
    if (unit.isTank() && spawnName.contains("spawn_02"))
      return "player_ground_spawn_02"
    if (unit.isTank() && spawnName.contains("spawn_01"))
      return "player_ground_spawn_01"
    // Aviation missions without native air_spawn areas (e.g. the Berlin-based
    // custom air skirmish) still create player_air_spawn in the world builder.
    // Without this branch the generic "player_spawn" target silently resolves
    // to the airfield, so choosing the air spawn appears to do nothing.
    if (active.modeRules.group == "aviation" && unit.isAir())
      return "player_air_spawn"
  }
  if (hasWorld && active.modeRules.group != "aviation")
    return unit.isHelicopter() ? "player_heli_spawn" : unit.isAir() ? "player_air_spawn" : "player_spawn"
  if (!(missionName ?? "").startswith("WTOFFLINE_Tank"))
    return "player_spawn"
  return unit.isHelicopter() ? "player_heli_spawn" : unit.isAir() ? "player_air_spawn" : "player_spawn"
}

function getDefaultWeapon(unitName) {
  let weapons = get_wpcost_blk()?[unitName].weapons
  local fallback = ""
  for (local index = 0; index < (weapons?.blockCount() ?? 0); index++) {
    let weapon = weapons.getBlock(index)
    let name = weapon.getBlockName()
    if (name.tolower().contains("default"))
      return name
    if (fallback == "" && name != "custom_presets")
      fallback = name
  }
  return fallback
}

function selectedWeapon(unitName, ratingSteps = null) {
  let info = require("%scripts/weaponry/weaponryInfo.nut")
  let selected = info.getLastWeapon(unitName)
  let fallback = getDefaultWeapon(unitName)
  let unit = getAircraftByName(unitName)
  let isPlayerAircraft = (unit?.isAir() || unit?.isHelicopter()) && !profileStore.isEventLoaner(unitName)
  if (ratingSteps == null && !isPlayerAircraft)
    return selected != null && selected != "" ? selected : fallback
  let loadouts = require("%scripts/offline/loadouts.nut")
  let mods = require("%scripts/offline/modifications.nut")
  foreach (preset in [selected, fallback]) {
    if (preset == null || preset == "")
      continue
    let custom = loadouts.getCustom(unitName, preset)
    if (preset.startswith("custom") && custom == null)
      continue
    let item = unit.getWeapons().findvalue(@(weapon) weapon.name == preset)
    if (item != null && info.isWeaponVisible(unit, item, false)
        && mods.weaponAvailable(unitName, preset, true, false, custom)
        && (ratingSteps == null || info.getPresetMrankRequirement(unit, preset, custom) <= ratingSteps))
      return preset
  }
  foreach (weapon in unit.getWeapons())
    if (!weapon.name.startswith("custom") && info.isWeaponVisible(unit, weapon)
        && info.isWeaponEnabled(unit, weapon)
        && (ratingSteps == null || info.getPresetMrankRequirement(unit, weapon.name) <= ratingSteps))
      return weapon.name
  throw $"No compatible weapon preset for {unitName}"
}

function compatibleMods(unit, mods, ratingSteps) {
  if (ratingSteps == null)
    return mods
  let ratingsByMod = unit.getModifications().reduce(@(lookup, mod)
    lookup.__update({ [mod.name] = mod.addMrank }), {})
  return mods.filter(@(name) (ratingsByMod?[name] ?? 0) <= ratingSteps)
}

function deploymentWeapon(unitName, armament) {
  let requested = spawnPoints.offerFor(unitName)?.weapon ?? armament?.weapon ?? ""
  return requested != "" ? requested : selectedWeapon(unitName)
}

function getOwnedEnabledMods(unitName) {
  let equipment = profileStore.getProfile()?.modifications?[unitName]
  let owned = equipment?.owned ?? []
  let equipped = (equipment?.enabled ?? []).filter(@(name) owned.contains(name))
  return nativeMods.physicalMods(unitName, equipped)
}

let enabledMods = @(unitName) ";".join(getOwnedEnabledMods(unitName))

function carrierSpawnMode(armament) {
  let name = armament?.spawnName ?? ""
  let constants = require("%scripts/respawn/respawnConsts.nut")
  return name == constants.CATAPULT_CARRIER_SPAWN_NAME ? "catapult"
    : name == constants.TRAMPOLINE_CARRIER_SPAWN_NAME ? "trampoline" : ""
}

function requestNativeUnit(unitName, initial, armament = {}, spawnToken = "", previousInfantry = 0) {
  let active = profileStore.getProfile()?.activeBattle
  let infantry = active?.modeRules.infantryUnits?[unitName]
  let managedInfantry = infantry != null && (initial || previousInfantry > 0)
  let eventLoaner = active?.modeRules.eventId == "great_war" || infantry != null
  pendingNativeBattle = active?.id
  pendingNativeUnit = unitName
  pendingNativeSpawnToken = spawnToken
  let unit = getAircraftByName(unitName)
  let mode = getBattleMode(unit)
  let checkedGround = mode == "tank" && useGroundSpawnAdmission(active)
  let neLabel = armament?.spawnName ?? ""
  let ecSpawn = !eventLoaner && ((active?.modeRules.navalEC ?? false)
    || (active?.modeRules.map.id ?? "").startswith("wop_ec_moresby_"))
  let ecAircraft = ecSpawn && unit.isAir() && !unit.isHelicopter()
  let neRunway = (active?.modeRules.nuclearEscalation ?? false) && !eventLoaner && unit.isAir() && !unit.isHelicopter()
    ? worldBuilder.resolveNeRunway(neLabel) : null
  let selectedAirArea = ecAircraft ? worldBuilder.resolveNavalEcAir(armament?.spawnPosition)
    : neRunway == null && !eventLoaner && unit.isAir() && !unit.isHelicopter()
    && !(armament?.spawnName ?? "").contains("airfield")
      ? worldBuilder.resolveAirSpawn(armament?.spawnPosition, unitName) : null
  let selectedGroundArea = !eventLoaner && unit.isTank() ? worldBuilder.resolveGroundSpawn(armament?.spawnPosition) : null
  let selectedHeliArea = !eventLoaner && unit.isHelicopter() ? worldBuilder.resolveHeliSpawn(armament?.spawnPosition) : null
  let selectedFleetArea = !eventLoaner && unit.isShipOrBoat()
    ? worldBuilder.resolveFleetSpawn(armament?.spawnPosition, profileStore.getUnitGroup(unitName), ecSpawn ? neLabel : "") : null
  let fields = {wtoffline_request__unit = unitName,
    wtoffline_request__weapon = deploymentWeapon(unitName, armament),
    wtoffline_request__mods = enabledMods(unitName),
    wtoffline_request__kind = infantry?.kind == "human" ? "human" : mode == "tank" ? "tank" : mode == "naval" ? "ship" : "plane",
    wtoffline_request__target = infantry != null ? armament.spawnTarget : eventLoaner ? greatWar.playerSpawnTarget(unitName, armament)
      : neRunway?.stand ?? selectedGroundArea ?? selectedAirArea ?? selectedHeliArea ?? selectedFleetArea
        ?? getSpawnPoint(unit, active?.mission, armament?.spawnName ?? ""),
    wtoffline_request__initial = initial || managedInfantry}
  if (spawnPoints.offerFor(unitName)?.airSpawn ?? false)
    fields.wtoffline_request__target = "player_nuclear_air_spawn"
  if (checkedGround || infantry != null)
    fields.wtoffline_request__spawnToken <- spawnToken
  if (checkedGround) {
    fields.ground_spawn__alternatives <- worldBuilder.alternateGroundSpawns(fields.wtoffline_request__target)
  }
  fields.wtoffline_request__airControl <- profileStore.getProfile()?.activeBattle.modeRules.id == "offline_aviation_realistic"
  log($"WTOFFLINE spawn base name={armament?.spawnName ?? ""} id={armament?.spawnId ?? -1} selected={armament?.spawnPosition} target={fields.wtoffline_request__target} unit={unitName} air={unit.isAir()} airArea={selectedAirArea ?? "none"} group={active?.modeRules.group ?? ""}")
  if (unit.isAir() && active?.modeRules.group == "aviation" && fields.wtoffline_request__target == "player_airfield_spawn" && active?.modeRules.customSettings != null)
    log($"WTOFFLINE WARNING aviation player airfield spawn unit={unitName} spawnName={armament?.spawnName ?? ""} spawnId={armament?.spawnId ?? -1} position={armament?.spawnPosition}")
  pendingNativeTarget = fields.wtoffline_request__target
  // The ordinary ground request never consults saved ammunition after
  // approval. Shared slot readers keep the old ECS and full BLK in sync.
  let useLegacyAmmo = mode != "tank" || eventLoaner
  let savedWeaponry = require("%scripts/weaponry/savedWeaponry.nut")
  let ammoName = @(i) armament?[$"bullets{i}"]
    ?? (useLegacyAmmo ? savedWeaponry.getSavedBullets(unitName, i) : "") ?? ""
  let ammoCount = @(i) armament?[$"count{i}"] ?? (useLegacyAmmo ? 1000 : 0)
  for (local i = 0; i < 4; i++) {
    fields[$"wtoffline_request__bullets{i}"] <- ammoName(i)
    fields[$"wtoffline_request__count{i}"] <- ammoCount(i)
  }
  let request = DataBlock()
  request.object = "player"
  request.object_type = initial ? "isAlive" : "isKilled"
  request.target = fields.wtoffline_request__target
  request.unit_class = unitName
  request.model = unitName
  request.weaponPreset = fields.wtoffline_request__weapon
  request.type = fields.wtoffline_request__kind
  if (managedInfantry) {
    if (!initial) {
      request.offlineEntryRedeploy = true
      request.offlineEntryPreviousEid = previousInfantry
    }
    request.offlineEntryTm = infantryMission.entryTransform(active, fields.wtoffline_request__target, getDirectory())
    request.offlineAmmoSlots = BULLETS_SETS_QUANTITY
    if (infantry.kind == "helicopter")
      request.offlineHelipad = armament.spawnGroup
    if ((armament?.skin ?? "") != "")
      request.skin = armament.skin
  }
  if (infantry != null) {
    request.offlineEntryToken = spawnToken
    request.offlineEntryRadiusSq = infantry.kind == "helicopter" ? 400.0
      : active.modeRules.map.spawnFootprints[fields.wtoffline_request__target].radiusSq
  }
  if (infantry?.kind == "human" && armament?.humanSkin != null)
    request.humanSkin = armament.humanSkin
  if (!eventLoaner)
    require("%scripts/customization/skins.nut").applyPlayerBattleSkin(request, unitName,
      active?.modeRules.map.level, armament?.skin, true)
  let carrierMode = (eventLoaner || ecAircraft) ? "" : carrierSpawnMode(armament)
  if (unit.isAir() && carrierMode != "") {
    // A carrier is a moving native runway, not the nearest static air volume.
    // The native initialization bridge resolves its actual actor/deck and
    // acknowledges that placement before closing the deployment page.
    request.offlineCarrierSpawnMode = carrierMode
    request.offlineCarrierSpawnBaseName = armament.spawnName
    request.offlineCarrierActors = ";".join(worldBuilder.getCarrierActors())
    if (armament?.spawnPosition != null)
      request.offlineCarrierSpawnPosition = armament.spawnPosition
  }
  else if (neRunway != null && fields.wtoffline_request__target == neRunway.stand) {
    request.offlineLandRunway = neRunway.runway
    log($"WTOFFLINE NE runway selected label={neLabel} runway={neRunway.runway} stand={neRunway.stand}")
  }
  else if (unit.isAir() && fields.wtoffline_request__airControl
      && fields.wtoffline_request__target == "player_airfield_spawn") {
    let fieldsOnMap = profileStore.getProfile()?.activeBattle.modeRules.map.airfields.t1 ?? []
    local nearest = null
    local bestDistance = null
    foreach (field in fieldsOnMap) {
      let pivot = field?.tm?[3]
      if (pivot == null || field?.name == null)
        continue
      let dx = (armament?.spawnPosition.x ?? pivot[0]) - pivot[0]
      let dz = (armament?.spawnPosition.z ?? pivot[2]) - pivot[2]
      let distance = dx * dx + dz * dz
      if (bestDistance == null || distance < bestDistance) {
        bestDistance = distance
        nearest = field.name
      }
    }
    if (nearest != null)
      request.offlineLandRunway = nearest
  }
  if (unit.isAir() || unit.isHelicopter()) {
    let fuel = armament?.fuelAmount ?? require("%scripts/offline/unitoptions.nut").getAirBattleFuel(unitName)
      ?? require("%scripts/offline/loadouts.nut").get(unitName, "fuelAmount") ?? 1000000
    // The native unitSetProperties fuel field is a percentage. The original
    // per-unit GUI option is stored in millionths of full fuel.
    request.fuel = fuel.tofloat() / 10000.0
    if (armament?.bombDelayExplosion != null) {
      request.bombDelayExplosion = armament.bombDelayExplosion.tofloat()
      request.bombAssaultFuse = armament.bombAssaultFuse
    }
  }
  let support = spawnPoints.offerFor(unitName)
  request.applyAllMods = (eventLoaner && infantry?.kind != "human") || (support != null && request.weaponPreset == support.weapon)
  if (eventLoaner)
    request.crewSkillK = 1.0
  let humanPresetData = infantry?.kind == "human"
    ? infantryMission.firstEntry.humanPreset(unitName, request.weaponPreset) : null
  let humanMods = humanPresetData != null ? clone humanPresetData.mods : []
  if (humanPresetData != null) {
    let humanUnit = getAircraftByName(unitName)
    foreach (mod in getOwnedEnabledMods(unitName))
      if (getModificationByName(humanUnit, mod)?.modClass == "weapon"
          && !humanMods.contains(mod))
        humanMods.append(mod)
  }
  let mods = humanPresetData != null ? humanMods
    : eventLoaner ? missionBuilder.fullMods(unitName)
    : getOwnedEnabledMods(unitName)
  let ratingSteps = active?.modeRules.mrankDeltaByUnit?[unitName]
  foreach (mod in compatibleMods(unit, mods, ratingSteps))
    request.addStr("modification", mod)
  for (local i = 0; i < BULLETS_SETS_QUANTITY; i++) {
    request[$"bullets{i}"] = ammoName(i)
    request[$"bulletsCount{i}"] = ammoCount(i)
    request[$"bulletsWeapon{i}"] = armament?[$"bulletsWeapon{i}"] ?? ""
  }
  let loadouts = require("%scripts/offline/loadouts.nut")
  if (!eventLoaner)
    crewReplenish.appendSpawnModification(request, unitName)
  let custom = armament?.nativeCustomSnapshot ?? loadouts.getCustom(unitName, request.weaponPreset)
  if (armament?.nativeCustomSnapshot != null)
    loadouts.applyNativeCustom(unitName, request.weaponPreset, custom)
  if (custom != null)
    request.addBlock("custom_weapons").setFrom(custom)
  // The checked constructor reads this asynchronously and matches the reservation token.
  let payloadPath = managedInfantry ? $"{getDirectory()}/native-infantry-entry-request.blk"
    : $"{getDirectory()}/native-spawn-request.blk"
  if (!request.saveToTextFile(payloadPath)) {
    require("%scripts/offline/decorations.nut").restoreSpawnAppearance()
    if (spawnToken == "")
      respawnPending = false
    log("WTOFFLINE native spawn payload could not be written")
    return false
  }
  combat.rememberAirBombingLoadout(unitName, request.weaponPreset)
  fields.wtoffline_request__payload <- payloadPath
  log($"WTOFFLINE diag request unit={unitName} initial={initial} token={spawnToken} target={fields.wtoffline_request__target} weapon={request.weaponPreset}")
  let eid = ecs.g_entity_mgr.createEntity(checkedGround ? "wtoffline_respawn_request_ground_rb" : "wtoffline_respawn_request", fields)
  if (eid == ecs.INVALID_ENTITY_ID)
    require("%scripts/offline/decorations.nut").restoreSpawnAppearance()
  if (managedInfantry)
    entryState.request = eid
  return (!checkedGround && infantry == null) || eid != ecs.INVALID_ENTITY_ID
}

local resolveGroundRespawn = null
local pollNativeAircraftEntry = null
local aircraftDiagAt = 0
resolveGroundRespawn = function(outcome, attempt = 0) {
  if (outcome.token != pendingNativeSpawnToken || profileStore.getProfile()?.activeBattle.id != outcome.battleId)
    return
  groundRespawnOutcome = outcome
  respawnPending = true
  respawnPendingAt = get_time_msec()
  let confirmation = outcome.reason == null
  let infantry = outcome.token.startswith("inf-")
  let action = infantry ? (confirmation ? "confirm_infantry_spawn" : "cancel_infantry_spawn")
    : (confirmation ? "confirm_ground_respawn" : "cancel_ground_respawn")
  let message = {battleId = outcome.battleId, spawnToken = outcome.token}
  if (infantry && confirmation) {
    message.unit <- outcome.unit
    if (outcome?.entryEid != null)
      message.entryEid <- outcome.entryEid
  }
  profileStore.applyCommand(action, message, function(success, result) {
      if (outcome.token != pendingNativeSpawnToken || profileStore.getProfile()?.activeBattle.id != outcome.battleId)
        return
      if (!success && attempt < 2) {
        setTimeout(0.4, @() resolveGroundRespawn(outcome, attempt + 1))
        return
      }
      if (!success) {
        if (entryState.token == outcome.token) {
          // Retry the same confirmation/cancellation, never the native spawn.
          entryOutcomeSent = false
          entryState.retryAt = get_time_msec() + 5000
          log($"WTOFFLINE infantry entry receipt pending token={outcome.token}: {result}")
          return
        }
        respawnPending = false
        scene_msg_box("offline_respawn_failed", null, $"无法同步出战结果，请重试：{result}", [["ok", @() null]], "ok")
        return
      }
      groundRespawnOutcome = null
      let missionEntry = infantry && entryState.token == outcome.token
      if (missionEntry) {
        infantryMission.firstEntry.closeRequest(entryState.request, outcome.token, confirmation)
        clearInfantryEntry()
      }
      if (confirmation) {
        if (infantry) {
          if (outcome?.entryEid != null) {
            let lives = result.profile.activeBattle.lives
            let matches = lives.filter(@(life) life?.spawnToken == outcome.token && life?.entryEid == outcome.entryEid).len()
            log($"WTOFFLINE infantry receipt committed token={outcome.token} controlled={outcome.entryEid} matches={matches} lives={lives.len()}")
          }
          releaseTeams(profileStore.getProfile().activeBattle)
        }
        combat.markSpawned(outcome.unit)
        eventbus_send("offlineGroundRespawnCommitted", {unit = outcome.unit, token = outcome.token,
          missionEntry, alreadyControlled = outcome?.entryEid != null})
        return
      }
      require("%scripts/offline/decorations.nut").restoreSpawnAppearance()
      respawnPending = false
      pendingNativeUnit = null
      pendingNativeTarget = null
      pendingNativeSpawnToken = ""
      if (infantry && (profileStore.getProfile()?.activeBattle.deploymentPending ?? false)) {
        pauseGame(true)
        if (missionEntry && isInFlight())
          eventbus_send("gui_start_respawn")
      }
      let reasons = {spawn_occupied = "本方出生点暂时被占用", native_timeout = "等待原生载具载入超时",
        entry_actor = "未确认所选装备、出生点和玩家控制权，未扣出战次数",
        previous_alive = "上一名角色还未退出战斗，未扣出战次数",
        native_unavailable = "原生载具未能完成载入", payload_error = "载具出战资料加载失败"}
      let reason = reasons?[outcome.reason] ?? "原生出生未完成"
      scene_msg_box("offline_respawn_failed", null, $"{reason}。可以重新选择载具或出生点。", [["ok", @() null]], "ok")
    })
}

pollNativeAircraftEntry = function(plan, deadline) {
  let active = profileStore.getProfile()?.activeBattle
  if (!isInFlight() || active?.id != plan.battleId || entryState.token != plan.token
      || entryOutcomeSent || groundRespawnOutcome != null)
    return
  let eid = controlledHeroEid.get()
  if (get_time_msec() >= aircraftDiagAt) {
    aircraftDiagAt = get_time_msec() + 2000
    log($"WTOFFLINE diag adopt unit={plan.unit} token={plan.token} eid={eid} playerUnit={get_player_unit_name()} initial={active?.deploymentPending ?? false}")
  }
  if (eid > 0 && get_player_unit_name() == plan.unit) {
    entryOutcomeSent = true
    entryState.observedEid = eid
    log($"WTOFFLINE native aircraft adopted unit={plan.unit} eid={eid} token={plan.token}")
    resolveGroundRespawn({token = plan.token, battleId = plan.battleId, unit = plan.unit,
      entryEid = eid, reason = null})
    return
  }
  if (get_time_msec() < deadline)
    setTimeout(0.25, @() pollNativeAircraftEntry(plan, deadline))
  else {
    entryOutcomeSent = true
    resolveGroundRespawn({token = plan.token, battleId = plan.battleId, reason = "native_timeout"})
  }
}

pollInfantryEntry = function(active) {
  if (entryState.token == "" || entryState.battleId != active?.id)
    return false
  let plan = infantryMission.firstEntry.selectedPlan(active)
  if (plan == null) {
    // The VM can reload between a backend commit and its callback.
    let last = active?.lastInfantrySpawn
    if (last?.token == entryState.token && last.confirmed && last?.entryEid == entryState.observedEid
        && entryState.observedEid != 0) {
      pendingNativeBattle = active.id
      pendingNativeUnit = last.unit
      groundRespawnOutcome = null
      infantryMission.firstEntry.closeRequest(entryState.request, last.token, true)
      clearInfantryEntry()
      releaseTeams(active)
      combat.markSpawned(last.unit)
      eventbus_send("offlineGroundRespawnCommitted", {unit = last.unit, token = last.token, missionEntry = true})
    }
    else if (last?.token == entryState.token && !last.confirmed) {
      infantryMission.firstEntry.closeRequest(entryState.request, last.token, false)
      clearInfantryEntry()
      respawnPending = false
      pendingNativeUnit = null
      pendingNativeTarget = null
      pendingNativeSpawnToken = ""
      groundRespawnOutcome = null
      if (active?.deploymentPending ?? false)
        pauseGame(true)
      eventbus_send("gui_start_respawn")
    }
    return false
  }
  if (plan.token != entryState.token)
    return false
  if (entryOutcomeSent || get_time_msec() < entryState.retryAt)
    return true
  pendingNativeBattle = plan.battleId
  pendingNativeUnit = plan.unit
  pendingNativeTarget = plan.target
  pendingNativeSpawnToken = plan.token
  respawnPending = true
  respawnPendingAt = get_time_msec()
  if (entryState.failure != null) {
    entryOutcomeSent = true
    resolveGroundRespawn({token = plan.token, battleId = plan.battleId, reason = entryState.failure})
    return true
  }
  let wing = infantryMission.firstEntry.readyWing(entryState.request, plan.token)
  let eid = entryState.observedEid != 0 ? entryState.observedEid
    : wing == null ? null : plan.kind == "human" ? infantryMission.firstEntry.controlledEntry(plan, wing) : wing
  if (eid == null && get_time_msec() < entryState.deadline)
    return true
  entryOutcomeSent = true
  if (eid == null) {
    entryState.failure = "entry_actor"
    log($"WTOFFLINE infantry entry expired token={plan.token} reason={entryState.failure}")
    resolveGroundRespawn({token = plan.token, battleId = plan.battleId, reason = entryState.failure})
  }
  else {
    entryState.observedEid = eid.tointeger() & 0xffffffff
    log($"WTOFFLINE infantry entry possessed unit={plan.unit} preset={plan.weapon} area={plan.target} eid={eid}")
    resolveGroundRespawn({token = plan.token, battleId = plan.battleId, unit = plan.unit,
      entryEid = entryState.observedEid, reason = null})
  }
  return true
}

// Ground deployment must approve the same named ammunition that reaches
// the native actor. Missing slot fields use the ordinary empty slot.
function freezeGroundAmmunition(unitName, armament, active) {
  if (active?.modeRules.eventId != null || !getAircraftByName(unitName)?.isTank())
    return null
  let ammunition = []
  for (local i = 0; i < BULLETS_SETS_QUANTITY; i++) {
    let name = $"bullets{i}"
    let count = $"count{i}"
    let weapon = $"bulletsWeapon{i}"
    armament[name] <- armament?[name] ?? ""
    armament[count] <- armament?[count] ?? 0
    armament[weapon] <- armament?[weapon] ?? ""
    if (armament[name] != "")
      ammunition.append(armament[name])
  }
  return ammunition
}

function respawn(unitName, armament = {}) {
  armament = clone armament
  if (!("autoRefillSupplies" in armament))
    armament.autoRefillSupplies <- crewReplenish.autoRefillEnabled(get_auto_refill(1))
  let active = profileStore.getProfile()?.activeBattle
  let initial = active?.deploymentPending ?? false
  if (!respawnPending && groundRespawnOutcome != null) {
    resolveGroundRespawn(groundRespawnOutcome)
    return
  }
  let canSpawnNow = combat.canSpawn(unitName)
  let deadNow = initial ? deploymentSeconds() <= 0 : combat.localIsDeadForDeployment()
  if (nuclearCinematic.isActive() || nuclearControl.isControlling() || active?.nuclearDetonation != null || respawnPending
      || !canSpawnNow || !deadNow) {
    log($"WTOFFLINE respawn blocked unit={unitName} pending={respawnPending} canSpawn={canSpawnNow} initial={initial} dead={deadNow} deploymentSeconds={deploymentSeconds()}")
    return
  }
  respawnPending = true
  respawnPendingAt = get_time_msec()
  let groundAmmunition = freezeGroundAmmunition(unitName, armament, active)
  let ammunition = []
  for (local i = 0; i < BULLETS_SETS_QUANTITY; i++)
    if ((armament?[$"bullets{i}"] ?? "") != "")
      ammunition.append({module = armament[$"bullets{i}"], count = armament?[$"count{i}"] ?? 0})
  let preset = deploymentWeapon(unitName, armament)
  let loadouts = require("%scripts/offline/loadouts.nut")
  if (preset.startswith("custom") && armament?.nativeCustomSnapshot == null)
    armament.nativeCustomSnapshot <- loadouts.getCustom(unitName, preset)
  let loadout = spawnPoints.loadout(unitName, preset,
    groundAmmunition ?? armament?.loadout.bullets ?? armament?.spawnBullets ?? ammunition.map(@(item) item.module),
    armament?.nativeCustomSnapshot)
  armament.weapon <- loadout.weapon
  if (active?.modeRules.infantryUnits != null) {
    if (initial && active.modeRules?.infantryUnits?[unitName]?.kind == "airplane")
      armament.infantryGroup <- "t1_airfield_spawn"
    let spawn = infantryMission.playerSpawn(active.modeRules, unitName, armament?.infantryGroup)
    if (spawn == null || !active.modeRules.infantryUnits[unitName].presets.contains(loadout.weapon)) {
      respawnPending = false
      let reason = spawn == null ? "所选出生点暂时没有空位，请重新选择。" : "装备预设不适用于所选单位。"
      scene_msg_box("offline_infantry_deploy", null, reason, [["ok", @() null]], "ok")
      return
    }
    groundRespawnSequence++
    let token = $"inf-{get_time_msec()}-{groundRespawnSequence}"
    let counters = combat.getLocalResult()
    let player = get_local_mplayer()
    let kills = max(counters.kills, (player?.kills ?? 0) + (player?.groundKills ?? 0) + (player?.navalKills ?? 0))
    let payload = spawn.__merge({battleId = active.id, spawnToken = token, unit = unitName, requireControlledEid = true,
      lifeIndex = active.lives.len(), weapon = loadout.weapon, kills,
      killCounts = counters.killCounts, actionCounters = counters.actionCounters})
    let previousInfantry = !initial && active.lives.len() > 0 ? (active.lives.top()?.entryEid ?? 0) : 0
    if (!initial && previousInfantry <= 0) {
      respawnPending = false
      scene_msg_box("offline_infantry_deploy", null, "未找到上次出战的角色，未扣出战次数。", [["ok", @() null]], "ok")
      return
    }
    if (initial)
      // Existing backend protocol for life zero; this is not a mission restart.
      payload.entryMode <- "mission_start"
    let onReserved = function(success, result) {
      if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != active.id)
        return
      if (!success) {
        respawnPending = false
        scene_msg_box("offline_infantry_deploy", null, $"无法部署：{result}", [["ok", @() null]], "ok")
        return
      }
      pendingNativeBattle = active.id
      pendingNativeUnit = unitName
      pendingNativeTarget = spawn.spawnTarget
      pendingNativeSpawnToken = token
      try {
        let reserved = result.profile.activeBattle
        let plan = initial ? infantryMission.firstEntry.entryPlan(reserved) : infantryMission.firstEntry.selectedPlan(reserved)
        if (plan == null || plan.token != token)
          throw "Infantry deployment reservation changed"
        entryState.battleId = plan.battleId
        entryState.token = token
        entryState.request = ecs.INVALID_ENTITY_ID
        entryState.deadline = get_time_msec() + 90000
        entryState.observedEid = 0
        entryState.retryAt = 0
        entryState.failure = null
        entryOutcomeSent = false
        if (!requestNativeUnit(unitName, initial, armament.__merge(spawn), token, previousInfantry))
          throw "Could not queue selected player actor in the current scene"
        if (plan.kind == "airplane")
          pollNativeAircraftEntry(plan, get_time_msec() + 90000)
        log($"WTOFFLINE same-mission infantry deployment battle={plan.battleId} token={token} unit={unitName} preset={plan.weapon} area={plan.target} missionTime={get_mission_time()}")
        pauseGame(false)
        return
      }
      catch (error) {
        if (entryState.token == token) {
          entryState.failure = "payload_error"
          entryOutcomeSent = true
        }
        log($"WTOFFLINE infantry spawn setup failed: {error}")
      }
      resolveGroundRespawn({token, battleId = active.id, reason = "payload_error"})
    }
    profileStore.applyCommand("reserve_infantry_spawn", payload, function(success, result) {
      if (success) {
        onReserved(true, result)
        return
      }
      // A local HTTP response can be lost after the reservation is saved.
      // Read back this exact token before letting another click reserve again.
      if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != active.id)
        return
      profileStore.applyCommand("refresh", {}, function(ok, restored) {
        let saved = ok ? restored.profile?.activeBattle.infantrySpawn : null
        if (saved?.token == token && saved.payload.battleId == active.id && saved.payload.unit == unitName
            && saved.selected.weapon == payload.weapon && saved.selected.spawnTarget == payload.spawnTarget)
          onReserved(true, restored)
        else
          onReserved(false, result)
      })
    })
    return
  }
  if (initial) {
      profileStore.applyCommand("deploy_unit", {battleId = active.id, unit = unitName, ammunition, loadout, autoRefillSupplies = armament?.autoRefillSupplies ?? false}, function(success, result) {
      if (!success || !isInFlight()) {
        respawnPending = false
        if (!success) {
          log($"WTOFFLINE initial deployment rejected unit={unitName} reason={result}")
          scene_msg_box("offline_deployment_failed", null, $"无法出战：{result}", [["ok", @() null]], "ok")
        }
        return
      }
      combat.markSpawned(unitName)
      releaseTeams(active)
      requestNativeUnit(unitName, true, armament)
      // Keep the deployment screen until the native replacement is positioned.
      // changeUnit becoming alive is not itself a completed spawn.
      log($"WTOFFLINE initial deployment accepted unit={unitName}")
    })
    return
  }
  let battleId = profileStore.getProfile().activeBattle.id
  let unit = getAircraftByName(unitName)
  let mode = getBattleMode(unit)
  let player = get_local_mplayer()
  let localResult = combat.getLocalResult()
  let standardAir = active?.modeRules.eventId == null
    && ["offline_aviation_arcade", "offline_aviation_realistic"].contains(active?.modeRules.id)
  let kills = standardAir ? localResult.kills : max(localResult.kills,
    (player?.kills ?? 0) + (player?.groundKills ?? 0) + (player?.navalKills ?? 0))
  let groundRequest = !(active?.modeRules.navalEC ?? false) && mode == "tank" && useGroundSpawnAdmission(active)
  groundRespawnSequence++
  let spawnToken = groundRequest ? $"ground-{get_time_msec()}-{groundRespawnSequence}" : ""
  let payload = {battleId, unit = unitName, ammunition, loadout, spareUid = armament?.spareUid ?? "", autoRefillSupplies = armament?.autoRefillSupplies ?? false, kills, killCounts = localResult.killCounts, actionCounters = localResult.actionCounters}
  if (groundRequest)
    payload.spawnToken <- spawnToken
  profileStore.applyCommand(groundRequest ? "reserve_ground_respawn" : "begin_life", payload,
    function(success, result) {
      if (!combat.isActive() || profileStore.getProfile()?.activeBattle.id != battleId) {
        respawnPending = false
        return
      }
      if (!success) {
        respawnPending = false
        scene_msg_box("offline_respawn_failed", null, $"无法重新出战：{result}", [["ok", @() null]], "ok")
        return
      }
      if (groundRequest) {
        local prepared = false
        try {
          prepared = requestNativeUnit(unitName, false, armament, spawnToken)
        }
        catch (error) {
          log($"WTOFFLINE ground respawn setup failed token={spawnToken}: {error}")
        }
        if (!prepared) {
          resolveGroundRespawn({token = spawnToken, battleId, reason = "payload_error"})
          return
        }
      }
      else {
        requestNativeUnit(unitName, false, armament, spawnToken)
        combat.markSpawned(unitName)
      }
      log($"WTOFFLINE native crew respawn requested {unitName}")
  })
}

processDeploymentQueue = function() {
  let queued = getDeploymentQueue()
  if (queued == null || respawnPending || deploymentSeconds() > 0)
    return
  deploymentQueue = null
  respawn(queued.unit, queued.armament)
  eventbus_send("offlineDeploymentQueueChanged", {})
}

function armDeployment(unitName, armament) {
  let active = profileStore.getProfile()?.activeBattle
  if (!(active?.deploymentPending ?? false) || respawnPending || !combat.canSpawn(unitName))
    return false
  let frozen = clone armament
  let groundAmmunition = freezeGroundAmmunition(unitName, frozen, active)
  frozen.autoRefillSupplies <- crewReplenish.autoRefillEnabled(armament?.autoRefillSupplies ?? get_auto_refill(1))
  let preset = deploymentWeapon(unitName, frozen)
  let custom = require("%scripts/offline/loadouts.nut").getCustom(unitName, preset)
  let selected = spawnPoints.loadout(unitName, preset, groundAmmunition ?? frozen?.spawnBullets ?? [], custom)
  frozen.loadout <- selected
  frozen.weapon <- selected.weapon
  if (armament?.spawnBullets != null)
    frozen.spawnBullets <- armament.spawnBullets.map(@(item) typeof item == "table" ? clone item : item)
  let exactCost = spawnPoints.cost(unitName, selected.weapon, frozen.loadout.bullets, null,
    {presetWeapons = frozen.loadout.custom})
  if (spawnPoints.enabled() && (exactCost == null || exactCost > spawnPoints.balance()))
    return false
  if (custom != null)
    frozen.nativeCustomSnapshot <- custom
  deploymentQueue = {battleId = active.id, unit = unitName, armament = frozen}
  log($"WTOFFLINE initial vehicle explicitly queued unit={unitName} seconds={deploymentSeconds()}")
  eventbus_send("offlineDeploymentQueueChanged", {})
  processDeploymentQueue()
  return true
}

eventbus_subscribe("WTOFFLINE.nuclearShortcut", function(data) {
  let active = profileStore.getProfile()?.activeBattle
  log($"WTOFFLINE nuclear shortcut source={data?.source ?? "native"} balance={spawnPoints.balance()} pending={respawnPending} deployment={active?.deploymentPending}")
  if (!isInFlight() || active?.modeRules.id != "offline_army_realistic"
      || !(active?.spawnPoints.enabled ?? false) || (active?.deploymentPending ?? true)
      || respawnPending || nuclearBattle == active.id)
    return
  let offer = spawnPoints.offers().findvalue(@(item) item.kind == "nuclear")
  if (offer == null || spawnPoints.balance() < offer.cost || !combat.canSpawn(offer.unit)) {
    log($"WTOFFLINE nuclear shortcut unavailable offer={offer?.unit} cost={offer?.cost}")
    return
  }
  // The original ground actor can already be alive after a transfer while
  // the native scoreboard still reports the last controlled aircraft dead.
  if (combat.localControlledUnitIsAlive()) {
    nuclearControl.start(offer)
    return
  }
  if (combat.localIsDeadForDeployment())
    respawn(offer.unit, {weapon = offer.weapon, spawnName = "airfield"})
})

function beginNuclearExit() {
  nuclearExitRequested = nuclearBattle
  if (nuclearExitWait != null)
    clearTimer(nuclearExitWait)
  nuclearExitWait = null
  if (nuclearResultTimer != null)
    clearTimer(nuclearResultTimer)
  if (nuclearDebriefTimer != null)
    clearTimer(nuclearDebriefTimer)
  if (nuclearStatisticsTimer != null)
    clearTimer(nuclearStatisticsTimer)
  nuclearResultTimer = null
  nuclearStatisticsTimer = null
  nuclearDebriefTimer = null
  liveStats.clearOfflineFinal()
  nuclearCinematic.beginExit()
}

local exitNuclearBattle = null
exitNuclearBattle = function() {
  if (!nuclearCinematic.isActive())
    return false
  let battleId = nuclearBattle
  let status = get_mission_status()
  if (nuclearArmy == 1 && nuclearExitRequested != battleId && status != MISSION_STATUS_SUCCESS && status != MISSION_STATUS_FAIL) {
    if (nuclearExitWait == null) {
      log($"WTOFFLINE nuclear exit queued battle={battleId} status={status}")
      nuclearExitWait = function() {
        if (nuclearBattle != battleId || !nuclearCinematic.isActive()) {
          clearTimer(nuclearExitWait)
          nuclearExitWait = null
          return
        }
        let current = get_mission_status()
        if (current == MISSION_STATUS_SUCCESS || current == MISSION_STATUS_FAIL)
          exitNuclearBattle()
      }
      setInterval(0.25, nuclearExitWait)
    }
    pauseGame(false)
    return true
  }
  if (nuclearExitRequested != nuclearBattle) {
    beginNuclearExit()
    let active = profileStore.getProfile()?.activeBattle
    if (active?.id == nuclearBattle)
      settleBattle(active, nuclearArmy == 1, false, true)
  }
  if (nuclearArmy == 2) {
    let now = get_time_msec()
    if (nuclearQuitAcknowledged == battleId || now - nuclearLossExitAt < 5000)
      return true
    nuclearLossExitAt = now
    log($"WTOFFLINE leaving confirmed nuclear defeat battle={battleId} status={status}")
    require("%scripts/hud/startHud.nut").quitMission()
    return true
  }
  log($"WTOFFLINE leaving nuclear battle={nuclearBattle} status={status}")
  inFlightMenu(false)
  pauseGame(false)
  ecs.g_entity_mgr.createEntity("wtoffline_nuclear_stop_request", {wtoffline_nuclear_stop__active = false})
  setTimeout(2.5, function() {
    if (nuclearBattle != battleId || !nuclearCinematic.isExiting() || nuclearQuitAcknowledged == battleId
        || nuclearExitMenuConfirmed)
      return
    nuclearExitMenuConfirmed = true
    log($"WTOFFLINE nuclear native session leave fallback battle={battleId}")
    leave_mp_session()
  })
  return true
}

function confirmNuclearFlightMenuExit() {
  if (nuclearArmy == 2 && nuclearCinematic.isExiting())
    return exitNuclearBattle()
  if (!nuclearCinematic.isExiting() || nuclearExitMenuConfirmed || nuclearQuitAcknowledged == nuclearBattle)
    return false
  nuclearExitMenuConfirmed = true
  let battleId = nuclearBattle
  defer(function() {
    if (nuclearBattle != battleId || !nuclearCinematic.isExiting() || nuclearQuitAcknowledged == battleId)
      return
    log($"WTOFFLINE confirmed terminal flight menu battle={battleId}")
    leave_mp_session()
    inFlightMenu(false)
    pauseGame(false)
  })
  return true
}

function onNuclearDetonation(army, data = null) {
  let active = profileStore.getProfile()?.activeBattle
  if (!combat.isActive() || (active?.deploymentPending ?? true) || nuclearBattle == active.id)
    return
  nuclearBattle = active.id
  nuclearExitRequested = null
  nuclearExitMenuConfirmed = false
  nuclearQuitAcknowledged = null
  nuclearLossExitAt = -10000
  combat.setNuclearWarning(false)
  nuclearArmy = army
  let battleId = active.id
  nuclearControl.tick()
  nuclearCinematic.start(battleId)
  let playerActor = nuclearControl.controlledActor()
  ecs.g_entity_mgr.createEntity("wtoffline_nuclear_stop_request", {wtoffline_nuclear_stop__playerActor = playerActor})
  let detonation = {battleId, army, time = get_mission_time()}
  let observedOwner = nuclearControl.consumeOwner()
  if (typeof data?.ownerEid == "integer" && data.ownerEid > 0 && data.ownerEid <= 0xffffffff)
    detonation.ownerEid <- data.ownerEid
  else if (observedOwner != null)
    detonation.ownerEid <- observedOwner
  profileStore.applyCommand("record_nuclear_detonation", detonation)
  let timing = require("%scripts/offline/blkgetters.nut").get_game_params_blk()?.nuclearStreakParams
  let resultDelay = timing?.resultsDelay ?? 20.0
  let statisticsDelay = timing?.statisticsDelay ?? 35.0
  // Keep the completed native statistics panel visible before transitioning.
  let debriefDelay = max(timing?.debriefingDelay ?? 35.0, statisticsDelay + 5.0)
  nuclearStatisticsAt = get_time_msec() + (statisticsDelay * 1000).tointeger()
  log($"WTOFFLINE actual nuclear detonation army={army} resultsDelay={resultDelay}")
  nuclearResultTimer = setTimeout(resultDelay.tofloat(), function() {
    nuclearResultTimer = null
    if (!combat.isActive() || profileStore.getProfile()?.activeBattle.id != battleId
        || nuclearExitRequested == battleId)
      return
    if (army == 2) {
      // GM_BUILDER's native failed state enters its single-player retry screen.
      // Present the recorded enemy win through the stock result widget while
      // keeping the local session available for the ordinary HUD exit.
      nuclearCinematic.showResults()
      require("%scripts/hud/hudEventManager.nut").g_hud_event_manager.onHudEvent("MissionResult", {resultNum = GO_FAIL})
      log($"WTOFFLINE displayed nuclear defeat battle={battleId}")
      return
    }
    ecs.g_entity_mgr.createEntity("wtoffline_end_battle_request", {
      wtoffline_end__won = true,
      wtoffline_end__debriefingDelay = max(0, debriefDelay - resultDelay).tointeger()})
  })
  if (army == 2)
    nuclearStatisticsTimer = setTimeout(statisticsDelay.tofloat(), function() {
      nuclearStatisticsTimer = null
      let current = profileStore.getProfile()?.activeBattle
      if (current?.id == battleId && nuclearExitRequested != battleId && isInFlight())
        settleBattle(current, false, true, true)
    })
  // GM_BUILDER receives missionCompleted above, but has no multiplayer
  // session-result consumer to leave the flight after the nuclear sequence.
  // Use the same original exit API as FlightMenu, only after the full native
  // animation interval and an observed completed mission. The normal
  // onQuitToDebriefing handler records and pays this battle exactly once.
  nuclearDebriefTimer = setTimeout(debriefDelay.tofloat(), function() {
    nuclearDebriefTimer = null
    if (!isInFlight() || nuclearBattle != battleId || nuclearExitRequested == battleId)
      return
    let status = get_mission_status()
    if (army == 1 && status != MISSION_STATUS_SUCCESS && status != MISSION_STATUS_FAIL) {
      log($"WTOFFLINE nuclear debrief blocked: mission not completed status={status}")
      return
    }
    exitNuclearBattle()
  })
}

eventbus_subscribe("WTOFFLINE_NuclearDetonatedArmy1", @(data) onNuclearDetonation(1, data))
eventbus_subscribe("WTOFFLINE_NuclearDetonatedArmy2", @(data) onNuclearDetonation(2, data))

function nuclearEscalationRankGroup(rank) {
  if (rank <= 26) return "0-26"
  if (rank <= 27) return "27-27"
  if (rank <= 30) return "28-30"
  if (rank <= 33) return "31-33"
  if (rank <= 34) return "34-34"
  if (rank <= 36) return "35-36"
  if (rank <= 39) return "37-39"
  return "40-50"
}

function nuclearEscalationSelectRankTdm(full, rank) {
  let imports = full?.imports
  if (imports == null)
    return
  let group = nuclearEscalationRankGroup(rank)
  for (local i = 0; i < imports.blockCount(); i++) {
    let record = imports.getBlock(i)
    let file = record?.file
    if (typeof file == "string"
        && file.startswith("gamedata/missions/cta/planes/nuclear_escalation/")
        && file.endswith("_nuclear_escalation_tdm.blk")) {
      record.file = file.replace("gamedata/missions/cta/planes/nuclear_escalation/",
        $"gamedata/missions/cta/planes/nuclear_escalation/rank_variants/{group}/")
    }
  }
}

function startNativeMission(full, mission) {
  // Enable native model tooltips while retaining map visibility and UI options.
  mission.showUnitTooltipOnMap = true
  require("%scripts/replays/replayMetadata.nut").captureOfflineActors(profileStore.getProfile())
  worldBuilder.queueBriefing(full)
  let states = require("%scripts/missions/missionsStates.nut")
  // Imported custom missions (e.g. Nuclear Escalation TDM wrappers) might not
  // carry the native `name` field; use optional indexing with a locName fallback.
  states.currentCampaignMission.set(mission?["name"] ?? mission?["locName"] ?? "")
  states.set_mission_settings("mission", mission)
  states.set_mission_settings("missionFull", full)
  combat.setRosterDeathTickets(mission)
  states.set_mission_settings("coop", false)
  set_game_mode(GM_BUILDER)
  select_mission_full(mission, full)
  require("%scripts/missions/startMissionsList.nut").guiStartFlight()
}

function launch() {
  restoreGreatWarInfantry()
  let profile = profileStore.getProfile()
  let unitName = profile?.activeBattle.unit ?? profile?.selectedUnit ?? "us_m2a4"
  let unit = getAircraftByName(unitName)
  let mode = profile?.activeBattle.modeRules.kind ?? getBattleMode(unit)
  let projectDir = get_arg_value_by_name("offlineProjectDir")
  if (profile?.activeBattle.modeRules.eventId == "great_war") {
    if (unit == null || !profile.activeBattle.modeRules.lineup.contains(unitName))
      throw "Invalid Great War event loaner"
    launchedWeapon = selectedWeapon(unitName)
    let full = greatWar.prepare(profile.activeBattle, projectDir, launchedWeapon, getDefaultWeapon)
    let mission = full.mission_settings.mission
    let difficulty = require("%scripts/difficulty.nut").g_difficulty.REALISTIC
    mission.setInt("_gameMode", GM_BUILDER)
    mission.difficulty = difficulty.name
    // The native ECS loader reopens the selected mission file to read the
    // original top-level scene path, even when units were supplied in memory.
    let missionFile = $"{getDirectory()}/native-great-war.blk"
    mission.mis_file = missionFile
    if (!full.saveToTextFile(missionFile))
      throw $"Could not write the Great War mission: {missionFile}"
    enableGreatWarInfantry()
    set_cd_preset(difficulty.cdPresetValue)
    startNativeMission(full, mission)
    return
  }
  if (profile?.activeBattle.modeRules.eventId == "infantry") {
    if (!profile.activeBattle.modeRules.lineup.contains(unitName))
      throw "Invalid modern infantry event unit"
    let full = infantryMission.prepare(profile.activeBattle, projectDir)
    let mission = full.mission_settings.mission
    let difficulties = require("%scripts/difficulty.nut").g_difficulty
    let difficulty = profile.activeBattle.difficulty == "realistic" ? difficulties.REALISTIC : difficulties.ARCADE
    mission.setInt("_gameMode", GM_BUILDER)
    mission.difficulty = difficulty.name
    let missionFile = $"{getDirectory()}/native-infantry.blk"
    mission.mis_file = missionFile
    if (!full.saveToTextFile(missionFile))
      throw $"Could not write the infantry mission: {missionFile}"
    armOfflineInfantryFeature("WTOFFLINE native modern infantry enabled for this sortie")
    set_cd_preset(difficulty.cdPresetValue)
    startNativeMission(full, mission)
    return
  }
  if (!profileStore.isOwned(unitName) || mode == null) {
    scene_msg_box("offline_battle_unit", null, "请选择本地库存中的载具", [["ok", @() null]], "ok")
    return
  }
  if (profile?.activeBattle.modeRules.cooperative ?? false) {
    launchedWeapon = selectedWeapon(unitName)
    let full = require("%scripts/offline/defensemission.nut").prepare(profile.activeBattle, launchedWeapon, getDefaultWeapon)
    let mission = full.mission_settings.mission
    let difficulty = require("%scripts/difficulty.nut").g_difficulty.ARCADE
    mission.setInt("_gameMode", GM_BUILDER)
    mission.difficulty = difficulty.name
    set_cd_preset(difficulty.cdPresetValue)
    log($"WTOFFLINE starting original defense mission {mission.name} level={mission.level}")
    startNativeMission(full, mission)
    return
  }
  let domination = mode == "tank" && (profile?.activeBattle.modeRules != null || profile?.options.gameplayMode == "domination")
  // `local` (not `let`): the nuclear wrapper selection below reassigns this.
  local template = profile?.activeBattle.modeRules.template ?? (domination ? "tank_domination" : $"{mode}_skirmish")
  if (profile?.activeBattle.modeRules?.nuclearEscalation ?? false) {
    // Use the offline wrapper that imports the original TDM content
    // (ground units, event triggers, nuclear escalation stage settings).
    let nuclearLevel = profile.activeBattle.modeRules.map?.level ?? ""
    if (nuclearLevel == "levels/air_kamchatka.bin")
      template = "nuclear_escalation_kamchatka"
    else if (nuclearLevel == "levels/air_south_eastern_city.bin")
      template = "nuclear_escalation_south_eastern_city"
    else
      log($"WTOFFLINE nuclear escalation unsupported map level={nuclearLevel}")
  }
  let captureFixture = domination && get_arg_value_by_name("offlineSmokeCapture") != null
  let respawnFixture = domination && get_arg_value_by_name("offlineSmokeRespawn") != null
  let gunFixture = domination && get_arg_value_by_name("offlineSmokeGun") != null
  let attributionFixture = domination && get_arg_value_by_name("offlineSmokeAttribution") != null
  let missionPath = attributionFixture ? $"{projectDir}/work/missions/attribution-fixture.blk"
    : gunFixture ? $"{projectDir}/work/missions/gun-fixture.blk"
    : respawnFixture ? $"{projectDir}/work/missions/respawn-fixture.blk"
    : captureFixture ? $"{projectDir}/work/missions/capture-fixture.blk"
    : $"{projectDir}/data/missions/{template}.blk"
  let full = DataBlock()
  if (projectDir == null || !full.tryLoad(missionPath, true)) {
    log("WTOFFLINE local battle template unavailable")
    if (profile?.activeBattle.customRoom != null)
      throw "无法加载自定义战斗的本地任务模板。"
    return
  }
  let botCount = profile?.activeBattle.botPlan.teams.reduce(@(count, team) count + team.count, 0) ?? 15
  let botSkill = {rookie = 1, normal = 2, veteran = 3, ace = 4}?[profile?.options.botDifficulty ?? "normal"] ?? 2
  let teams = profile?.activeBattle.botPlan.teams ?? []
  for (local index = 0; index < full.units.blockCount(); index++) {
    let actor = full.units.getBlock(index)
    if (actor.name == "player") {
      actor.unit_class = unitName
      let ratingSteps = profile?.activeBattle.modeRules.mrankDeltaByUnit?[unitName]
      actor.weapons = selectedWeapon(unitName, ratingSteps)
      require("%scripts/customization/skins.nut").applyPlayerBattleSkin(actor, unitName, profile?.activeBattle.modeRules.map.level)
      launchedWeapon = actor.weapons
      let custom = require("%scripts/offline/loadouts.nut").getCustom(unitName, actor.weapons)
      if (custom != null) {
        actor.addBlock("custom_weapons").setFrom(custom)
        full.mission_settings.mission.addBlock("customWeaponPresetForTraining").setFrom(custom)
      }
      actor.applyAllMods = false
      let mods = getOwnedEnabledMods(unitName)
      foreach (mod in compatibleMods(unit, mods, ratingSteps))
        actor.addStr("modification", mod)
      crewReplenish.appendSpawnModification(actor, unitName)
    }
    else {
      if (profile?.activeBattle.deploymentPending ?? false)
        actor.props.isDelayed = true
      let teamName = actor.name.startswith("enemy") ? "enemy" : "ally"
      let plan = teams.findvalue(@(team) team.name == teamName)
      let skill = plan?.skill ?? botSkill
      let count = plan?.count ?? (teamName == "enemy" ? (botCount + 1) / 2 : botCount / 2)
      let groupIndex = domination ? actor.name.slice(-1).tointeger() : 0
      actor.props.count = domination ? count / 3 + (groupIndex < count % 3 ? 1 : 0) : count
      actor.props.skill = skill
      actor.crewSkillK = 1.0
      if (plan?.vehicle != null) {
        actor.unit_class = plan.vehicle
        actor.weapons = getDefaultWeapon(plan.vehicle)
      }
    }
  }
  let mission = full.mission_settings.mission
  if (profile?.activeBattle.modeRules != null) {
    let originalWorld = worldBuilder.prepare(full, profile.activeBattle)
    missionBuilder.configure(full, profile.activeBattle)
    worldBuilder.appendEnvironment(full, originalWorld, profile.activeBattle)
    missionBuilder.configureAirStart(full, profile.activeBattle)
    nuclearControl.appendActor(full, profile.activeBattle)
  }
  mission.gt_versus = true
  mission.gt_cooperative = false
  // The native local vehicle constructor uses this mission flag to load the
  // player's selected skin, decal layout and attachables.
  mission.gt_sp_use_skin = true
  if (full.triggers?.player_respawn != null)
    full.triggers.player_respawn.is_enabled = false
  if (full.triggers?.victory != null)
    full.triggers.victory.is_enabled = botCount > 0 && profile?.activeBattle.modeRules == null
  mission.setInt("_gameMode", GM_BUILDER)
  let difficulties = require("%scripts/difficulty.nut").g_difficulty
  let difficulty = profile?.activeBattle.difficulty == "realistic" ? difficulties.REALISTIC
    : profile?.activeBattle.difficulty == "simulator" ? difficulties.SIMULATOR : difficulties.ARCADE
  mission.difficulty = difficulty.name
  set_cd_preset(difficulty.cdPresetValue)
  let matchedMode = profile?.activeBattle.modeRules
  if (["offline_aviation_arcade", "offline_aviation_realistic", "offline_fleet_arcade", "offline_fleet_realistic"].contains(matchedMode?.id)
      && (matchedMode?.map != null || matchedMode.id == "offline_aviation_realistic")) {
    mission.gt_mp_tickets = true
    // Offline AI use native mission actors rather than online player slots.
    mission.allowEmptyTeams = true
    mission.addBlock("ranks").max = matchedMode?.sessionEconomicRank
      ?? ((matchedMode.maxBattleRating - 1.0) * 3.0 + 0.5).tointeger()
    if (matchedMode.group == "fleet") {
      mission.gt_mp_capture = mission.type == "domination"
      let presetName = matchedMode.difficulty == "realistic" ? "ship_realistic" : "ship_arcade"
      let preset = require("%scripts/offline/blkgetters.nut").get_game_params_blk()?.custom_difficulty?[presetName]
      if (preset != null) {
        let rules = mission.addBlock("netDifficultyBlk")
        rules.setFrom(preset)
        rules.setDifficulty = DIFFICULTY_CUSTOM
        mission.difficulty = "custom"
      }
    }
  }
  if (["offline_aviation_arcade", "offline_aviation_realistic"].contains(matchedMode?.id)) {
    // Mission actors participate in the native team's visual detection. Copy
    // the shipped mode preset, including its identification ranges and decay.
    mission.useAIForCollectiveDetection = true
    let rules = mission.addBlock("netDifficultyBlk")
    rules.setFrom(require("%scripts/offline/blkgetters.nut").get_game_params_blk().difficulty_presets[difficulty.name])
    rules.setDifficulty = DIFFICULTY_CUSTOM
    mission.difficulty = "custom"
  }
  if (matchedMode?.id == "offline_aviation_realistic") {
    full.addBlock("variables").ctaPenaltyInactive = 0
    let penalty = full.triggers.battle_start.actions.addNewBlock("varSetInt")
    penalty.var = "ctaPenaltyInactive"
    penalty.value = 0
    mission.isLimitedFuel = true
    mission.isLimitedAmmo = true
  }
  if (profile?.activeBattle.modeRules.id == "offline_army_realistic") {
    if (profile?.activeBattle.spawnPoints.enabled ?? false) {
      // The GUI is a builder session; explicitly supply the shipped RB cost
      // parameters instead of enabling native multiplayer spawn accounting.
      let costs = mission.addBlock("customSpawnScore")
      costs.setFrom(require("%scripts/offline/blkgetters.nut").get_warpoints_blk().respawn_points.TankHistorical)
      costs.useSpawnCostMulForWeapon = true
      costs.useSpawnCostMulForBullet = true
      mission.addBlock("ranks").max = profile.activeBattle.modeRules.sessionEconomicRank
    }
    // Native mission files use a netDifficultyBlk child, with the RB rules as
    // base difficulty. DataBlock does not accept the lobby's custDifficulty table.
    let rules = mission.addBlock("netDifficultyBlk")
    let preset = get_cd_preset(difficulty.diffCode)
    if (typeof preset == "table")
      foreach (key, value in preset)
        if (typeof key == "string" && ["integer", "float", "bool", "string"].contains(typeof value))
          rules[key] = value
    rules.setDifficulty = DIFFICULTY_CUSTOM
    rules.baseDifficulty = difficulty.diffCode
    rules.hudMarkers = 1
    rules.hudMapGroundMarkers = 1
    rules.hudMapAircraftMarkers = 1
    // get_cd_preset exports control/HUD toggles, not the game-parameter
    // preset name. The native scout ability reads this string when a custom
    // difficulty is built; without it the tank's scout preset is -1.
    rules.scoutPreset = "realistic"
    rules.keepDeadTankOnMap = true
    rules.keepDeadShipOnMap = true
    mission.difficulty = "custom"
  }
  if (profile?.activeBattle.modeRules != null)
    foreach (name in ["victory", "defeat", "player_respawn"])
      if (full.triggers?[name] != null)
        full.triggers[name].is_enabled = false
  if (matchedMode?.customSettings != null) {
    let room = matchedMode.customSettings
    foreach (key in ["weather", "environment", "takeoffMode", "keepDead", "optionalTakeOff",
        "allowEmptyTeams", "disableAirfields", "isLimitedAmmo", "isLimitedFuel", "spawnAiTankOnTankMaps",
        "isBotsAllowed", "useTankBots", "useShipBots", "useKillStreaks", "hasTeamDesignation", "maxRespawns",
        "allowWebUi", "allowedTagsPreset"])
      if (room?[key] != null)
        mission[key] = room[key]
    foreach (key in ["timeLimit", "killLimit"])
      if ((room?[key] ?? 0) > 0)
        mission[key] = room[key]
    if (matchedMode.difficulty == "simulator" && room?.custDifficulty == null) {
      // Simulator uses the realistic map geometry but its own native rules.
      if (mission?.netDifficultyBlk != null)
        mission.removeBlock("netDifficultyBlk")
      mission.difficulty = difficulty.name
    }
    if (room?.custDifficulty != null) {
      set_cd_preset(room.custDifficulty)
      mission.difficulty = "custom"
      if (mission?.netDifficultyBlk != null)
        mission.removeBlock("netDifficultyBlk")
      if (typeof room.custDifficulty == "table") {
        let net = mission.addBlock("netDifficultyBlk")
        foreach (key, value in room.custDifficulty)
          if (["integer", "float", "bool", "string"].contains(typeof value))
            net[key] = value
        net.setDifficulty = DIFFICULTY_CUSTOM
      }
    }
  }
  // Fleet AI aircraft icons use native mission-target markers. Disable the
  // mission-target blink only for fleets so aircraft markers stay steady.
  if (profile?.activeBattle?.modeRules?.group == "fleet" && mission?.netDifficultyBlk != null) {
    mission.netDifficultyBlk.hudMarkersBlink = false
    // The shipped AB presets share teammate vision; the fleet ship preset
    // does not. Without collective detection fast enemy aircraft drop in
    // and out of visibility, making their native map icons blink.
    mission.netDifficultyBlk.collectiveDetection = true
    mission.netDifficultyBlk.distDetection = 2
  }
  // Native AI aircraft actors accept changeUnit only while the mission allows
  // unlimited respawns. Custom air rooms and nuclear matches keep the player's
  // own respawn limit in combat.nut/backend, so keep the native actor counter
  // unlimited even when the room's own respawn count is finite.
  if ((matchedMode?.nuclearEscalation ?? false) || (matchedMode?.navalEC ?? false)
    || (matchedMode?.customSettings != null && matchedMode?.group == "aviation"))
    mission.maxRespawns = -2
  if (matchedMode?.nuclearEscalation ?? false) {
    // The 2.63.0.9 mission-loader path does not register the event's ranked
    // wrapper templates from ecs_templates_rank_tables. Resolve the wrapper
    // names to the rank-selected base templates before saving the mission.
    let rank = mission?.ranks?.max ?? 0
    nuclearEscalationSelectRankTdm(full, rank)
    let missionFile = $"{getDirectory()}/native-nuclear-escalation.blk"
    mission.mis_file = missionFile
    if (!full.saveToTextFile(missionFile))
      throw $"Could not write the nuclear mission: {missionFile}"
  }
  if (matchedMode?.navalEC ?? false)
    log($"WTOFFLINE NavalEC player army={matchedMode.navalECArmy} missionArmy={full.mission_settings.player.army}")
  log($"WTOFFLINE starting native AI battle mode={mode} template={template} unit={unitName} bots={botCount}")
  startNativeMission(full, mission)
}

function startBattle(payload, joiningMode = null, onFailure = null) {
  if (isInFlight() || startPending) {
    log($"WTOFFLINE startBattle blocked inFlight={isInFlight()} startPending={startPending} customRoom={payload?.customRoom != null}")
    onFailure?("已有对局正在启动。")
    return
  }
  log($"WTOFFLINE startBattle mission={payload?.mission ?? ""} customRoom={payload?.customRoom != null}")
  clearInfantryEntry()
  respawnPending = false
  pendingNativeBattle = null
  pendingNativeSpawnToken = ""
  groundRespawnOutcome = null
  pendingNativeUnit = null
  savedResult.set(null)
  startPending = true
  let joiningBox = joiningMode == null ? null : scene_msg_box("offline_match_joining", null,
    "".concat(loc("wait/sessionJoin"), "\n\n", colorize("activeTextColor", loc("multiplayer/dominationMode")),
      "\n", colorize("userlogColoredText", joiningMode)), null, null, {waitAnim = true})
  let minJoinDisplayUntil = get_time_msec() + 350
  local refreshRetried = false
  local onBattlePrepared = null
  onBattlePrepared = function(success, result) {
    // The custom-room start can race a profile write (research, sync, hangar).
    // The backend then rejects begin_battle with a stale revision. Refresh and
    // retry once before showing the start-failure dialog.
    if (!success && !refreshRetried && result == "Profile changed; refresh before editing") {
      refreshRetried = true
      log("WTOFFLINE begin_battle revision stale; refreshing profile and retrying")
      profileStore.applyCommand("refresh", {}, function(ok, restored) {
        if (!ok) {
          onBattlePrepared(false, "刷新档案失败")
          return
        }
        profileStore.applyCommand("begin_battle", payload, onBattlePrepared)
      })
      return
    }
    function finish() {
      startPending = false
      destroyMsgBox(joiningBox)
      if (!success) {
        log("WTOFFLINE local sortie could not be saved; launch cancelled")
        if (onFailure != null) {
          onFailure(result)
          return
        }
        scene_msg_box("offline_match_failed", null, $"无法开始匹配：{result}", [["ok", @() null]], "ok")
        return
      }
      require("%scripts/offline/chat.nut").reset()
      require("%scripts/offline/loadouts.nut").clearBotCustom()
      try {
        launch()
      }
      catch (error) {
        let active = profileStore.getProfile()?.activeBattle
        if (payload?.eventId == "great_war" || payload?.eventId == "infantry" || payload?.customRoom != null) {
          restoreGreatWarInfantry()
          if ((active?.deploymentPending ?? false) && !isInFlight())
            profileStore.applyCommand("cancel_deployment", {battleId = active.id}, function(ok, _) {
              if (ok && active?.customRoom != null)
                require("%scripts/offline/lanbattle.nut").finish(active, null)
            })
        }
        log($"WTOFFLINE native launch rejected before mission entry: {error}")
        if (onFailure != null) {
          onFailure(error)
          return
        }
        scene_msg_box("offline_launch_failed", null, "任务未能启动，请保留程序并报告本次错误。", [["ok", @() null]], "ok")
      }
    }
    let visibleFor = minJoinDisplayUntil - get_time_msec()
    if (joiningBox != null && visibleFor > 0)
      setTimeout(visibleFor * 0.001, finish)
    else
      finish()
  }
  profileStore.applyCommand("begin_battle", payload, onBattlePrepared)
}

function startGreatWar(side) {
  if (!["entente", "empire"].contains(side))
    return
  let active = profileStore.getProfile()?.activeBattle
  let payload = {eventId = "great_war", side, actionRewards = true, initialDeployment = true}
  if (active != null)
    payload.interruptedBattleId <- active.id
  startBattle(payload)
}

function startInfantry(side, difficulty = "arcade", era = "modern") {
  if (!["usa", "ussr"].contains(side) || !["modern", "coldwar", "ww2"].contains(era))
    return
  let active = profileStore.getProfile()?.activeBattle
  let payload = {eventId = "infantry", side, difficulty, era, infantryDeploymentVersion = 2,
    actionRewards = true, initialDeployment = true}
  if (active != null)
    payload.interruptedBattleId <- active.id
  startBattle(payload)
}

function prepareStart() {
  if (isInFlight() || startPending) {
    log($"WTOFFLINE prepareStart blocked inFlight={isInFlight()} startPending={startPending}")
    return null
  }
  let profile = profileStore.getProfile()
  let unitName = require("%scripts/slotbar/playerCurUnit.nut").getPlayerCurUnit()?.name
    ?? profile?.selectedUnit ?? "us_m2a4"
  let mode = getBattleMode(getAircraftByName(unitName))
  if (!profileStore.isOwned(unitName) || mode == null) {
    log($"WTOFFLINE prepareStart invalid unit={unitName} owned={profileStore.isOwned(unitName)} mode={mode}")
    scene_msg_box("offline_battle_unit", null, "请选择本地库存中的载具", [["ok", @() null]], "ok")
    return null
  }
  let missionName = mode == "tank" && profile?.options.gameplayMode == "domination"
    ? "WTOFFLINE_TankDomination" : {tank = "WTOFFLINE_TankSkirmish", air = "WTOFFLINE_AirSkirmish", naval = "WTOFFLINE_NavalSkirmish", helicopter = "WTOFFLINE_HelicopterSkirmish"}[mode]
  let selectedMode = require("%scripts/offline/modes.nut").current(profile)
  let payload = {unit = unitName, mission = missionName, actionRewards = true, modeId = selectedMode.id,
    initialDeployment = true, nativeWorlds = true}
  payload.autoSquad <- require("%scripts/options/optionsExt.nut").get_option_in_mode(USEROPT_AUTO_SQUAD, OPTIONS_MODE_GAMEPLAY).value
  if (selectedMode.id == "offline_army_realistic")
    payload.spawnPoints <- true
  if (profile?.activeBattle != null)
    payload.interruptedBattleId <- profile.activeBattle.id
  if (mode == "tank" || get_arg_value_by_name("offlineSmokeDeployment") != null)
    payload.initialDeployment <- true
  if (get_arg_value_by_name("offlineBattleProbe") != null)
    payload.diagnosticBotCount <- profile?.options.botCount ?? 15
  return payload
}

function start(request = null, joiningMode = null, onFailure = null) {
  let payload = request ?? prepareStart()
  if (payload != null)
    startBattle(payload, joiningMode, onFailure)
}

function completeNativeRespawn(data) {
  log($"WTOFFLINE diag completeNativeRespawn unit={data?.unit} token={data?.token ?? ""} pendingBattle={pendingNativeBattle} pendingUnit={pendingNativeUnit} missionEntry={data?.missionEntry ?? false}")
  if (!isInFlight() || nuclearCinematic.isActive()
      || profileStore.getProfile()?.activeBattle.id != pendingNativeBattle || data?.unit != pendingNativeUnit)
    return
  require("%scripts/offline/decorations.nut").restoreSpawnAppearance()
  respawnPending = false
  // Infantry fixed-wing airport spawns use a custom target, but need the same
  // one-shot landing-gear check as the native airfield target.
  let airportSpawn = ((pendingNativeTarget ?? "").startswith("player_ne_runway_") || pendingNativeTarget == "player_airfield_spawn"
      || pendingNativeTarget == "t1_airfield_spawn")
  let spawnBattle = pendingNativeBattle
  pendingNativeUnit = null
  pendingNativeTarget = null
  pendingNativeSpawnToken = ""
  // changeUnit/RespawnAction already gives the player this exact unit. A second
  // native respawn request is rejected ("gui state not ready") and can leave
  // the HUD visibility flag false.
  let nativeControlsSpawn = get_player_unit_name() == data.unit && is_player_unit_alive()
  if (!(data?.missionEntry ?? false) && !(data?.alreadyControlled ?? false) && !nativeControlsSpawn)
    doRespawnPlayer()
  disableFlightMenu(false)
  inFlightMenu(false)
  closeIngameGui()
  // The live M-map can drag its center while visible. Never leave that native
  // input mode armed after deployment or transfer it into the flight camera.
  require("guiTacticalMap").setAllowMoveCenter(false)
  require("guiTacticalMap").setPointSettingMode(false)
  require("%scripts/hud/hudAirWeaponSelector.nut")
  eventbus_send("offlinePlayerDeploymentFinished", {unit = data.unit})
  restoreDeploymentHud()
  selectRespawnBase(-1)
  highlightRespawnBase(-1)
  // Native doRespawnPlayer/HUD activation may select its default base later
  // in the same frame. Clear after that work too, without reopening the map.
  foreach (delay in [0.1, 0.5])
    setTimeout(delay, function() {
      if (isInFlight() && profileStore.getProfile()?.activeBattle.id == spawnBattle
          && !(get_local_mplayer()?.isDead ?? true)) {
        show_hud(true)
        eventbus_send("on_show_hud", {show = true})
        selectRespawnBase(-1)
        highlightRespawnBase(-1)
        eventbus_send("offlinePlayerDeploymentFinished", {unit = data.unit})
        let ecHudBattle = profileStore.getProfile()?.activeBattle
        if ((ecHudBattle?.modeRules.navalEC ?? false) && get_player_unit_name() == data.unit) {
          let mapApi = require("guiTacticalMap")
          mapApi.setForcedHudType(require("%globalScripts/hudNativeConsts.nut").HUD_TYPE_AIRPLANE)
          if (delay == 0.5)
            log($"WTOFFLINE naval EC level map unit={data.unit} hudType={mapApi.getCurHudType()}")
        }
      }
    })
  if (airportSpawn) {
    setTimeout(0.1, function() {
      if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != spawnBattle
          || get_player_unit_name() != data.unit)
        return
      let states = require_optional("hudAircraftStates")
      if (states != null && "get_gears_current_state" in states
          && states.get_gears_current_state() == states.MechState.OFF) {
        setShortcutOn("ID_GEAR")
        setTimeout(0.15, @() setShortcutOff("ID_GEAR"))
        log($"WTOFFLINE airport landing gear lowered unit={data.unit}")
      }
    })
  }
  log($"WTOFFLINE native spawn confirmed unit={data.unit} token={data?.token ?? ""}")
}

local verifyInfantryReplacement = null
verifyInfantryReplacement = function(plan, wingEid, deadline) {
  let active = profileStore.getProfile()?.activeBattle
  if (!isInFlight() || active?.id != plan.battleId || active?.infantrySpawn.token != plan.token
      || pendingNativeSpawnToken != plan.token || groundRespawnOutcome != null)
    return
  let held = infantryMission.firstEntry.controlledEntry(plan, wingEid)
  if (held != null) {
    resolveGroundRespawn({battleId = plan.battleId, token = plan.token, unit = plan.unit,
      entryEid = held.tointeger() & 0xffffffff, reason = null})
    return
  }
  if (get_time_msec() >= deadline) {
    resolveGroundRespawn({battleId = plan.battleId, token = plan.token, reason = "entry_actor"})
    return
  }
  setTimeout(0.25, @() verifyInfantryReplacement(plan, wingEid, deadline))
}

eventbus_subscribe("offlineNativeRespawnReady", function(data) {
  if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != pendingNativeBattle
      || data?.unit != pendingNativeUnit || (data?.token ?? "") != pendingNativeSpawnToken)
    return
  if (pendingNativeSpawnToken.startswith("inf-")) {
    let active = profileStore.getProfile()?.activeBattle
    if (entryState.token == data.token || (active?.deploymentPending ?? true)) {
      if (entryState.token == data.token && (data?.wingEid ?? 0) > 0
          && data.wingEid == infantryMission.firstEntry.readyWing(entryState.request, data.token))
        pollInfantryEntry(active)
      return
    }
    let plan = infantryMission.firstEntry.selectedPlan(active)
    if (plan != null && plan.token == data.token && (data?.wingEid ?? 0) > 0) {
      if (plan.kind == "human")
        verifyInfantryReplacement(plan, data.wingEid, get_time_msec() + 20000)
      else
        resolveGroundRespawn({token = plan.token, battleId = plan.battleId, unit = plan.unit, entryEid = data.wingEid, reason = null})
    }
    else
      resolveGroundRespawn({token = data.token, battleId = pendingNativeBattle, reason = "native_unavailable"})
  }
  else if (pendingNativeSpawnToken == "")
    completeNativeRespawn(data)
  else
    resolveGroundRespawn({token = data.token, battleId = pendingNativeBattle, reason = null, unit = data.unit})
})
eventbus_subscribe("offlineNativeRespawnFailed", function(data) {
  if (data?.token != pendingNativeSpawnToken || pendingNativeSpawnToken == "")
    return
  if (entryState.token == data.token) {
    if (entryOutcomeSent || entryState.observedEid != 0)
      return
    entryState.failure = data.reason
    entryOutcomeSent = true
  }
  resolveGroundRespawn({token = data.token, battleId = pendingNativeBattle, reason = data.reason})
})
eventbus_subscribe("offlineGroundRespawnCommitted", completeNativeRespawn)

settleBattle = function(active, won, showStats, matchEnded = false, draw = false) {
  let previous = savedResult.get()
  if (previous?.id == active.id && (previous.pending || previous.after != null))
    return
  let status = get_mission_status()
  local matchCompleted = matchEnded || status == MISSION_STATUS_SUCCESS || status == MISSION_STATUS_FAIL
  if (active?.customRoom != null && require("%scripts/offline/lanbattle.nut").wasInterrupted(active))
    matchCompleted = false
  if (active?.customRoom != null && (active?.lanActors.len() ?? 0) > 0 && !(active?.lanHost ?? false)) {
    let winner = require("%scripts/offline/lanbattle.nut").hostResult(active)
    if (winner == null) {
      if (matchCompleted && showStats)
        return
      matchCompleted = false
    }
    else {
      won = winner
      matchCompleted = true
    }
  }
  combat.setNuclearWarning(false)
  combat.flushNativeBombing(true)
  let stats = stat_get_exp() ?? {}
  let player = get_local_mplayer()
  let nativeNavalDamage = active?.modeRules.group == "fleet" ? max(0, player?.awardDamage ?? 0).tointeger() : 0
  let nativeKills = (player?.groundKills ?? 0) + (player?.kills ?? 0) + (player?.navalKills ?? 0)
  let rewardKills = (stats?.numGroundKills ?? 0) + (stats?.numAirKills ?? 0) + (stats?.numNavalKills ?? 0)
  let kills = max(0, max(nativeKills, rewardKills))
  let eventResult = combat.getLocalResult()
  let standardAir = active?.modeRules.eventId == null
    && ["offline_aviation_arcade", "offline_aviation_realistic"].contains(active?.modeRules.id)
  let recordedKills = standardAir ? eventResult.kills : max(kills, eventResult.kills)
  let snapshot = {id = active.id, unit = active.unit, mission = active.mission,
    pending = true, startRequested = false, won, duration = get_mission_time(),
    stats = eventResult, players = combat.getPlayers(), before = profileStore.getProfile(), after = null,
    silver = 0, experience = 0}
  require("%scripts/replays/replayMetadata.nut").captureScores(active.id, snapshot.players, snapshot.duration)
  savedResult.set(snapshot)
  let unitsUsed = []
  foreach (life in active.lives ?? [])
    if (!unitsUsed.contains(life.unit))
      unitsUsed.append(life.unit)
  log($"WTOFFLINE native sortie counters kills={nativeKills} rewardKills={rewardKills}")
  snapshot.interim <- !matchCompleted
  snapshot.participation <- participation.finish(active, stats)
  profileStore.applyCommand(matchCompleted ? "record_battle" : "defer_battle", {battleId = active.id, kills = recordedKills, deaths = eventResult.deaths, won,
    matchCompleted, missionTime = snapshot.duration, nativeNuclearFinish = matchCompleted ? combat.getArmedNuclearFinish() : null,
    participation = snapshot.participation,
    killCounts = eventResult.killCounts, aiKillCounts = eventResult.aiKillCounts,
    score = max(eventResult.actionCounters.score, max(0, player?.score ?? 0)).tointeger(),
    actionCounters = eventResult.actionCounters,
    passSupport = combat.getPassSupport(),
    nativeNavalDamage,
    participants = snapshot.players.map(@(row) {
      id = row.isLocal ? "player" : row?.offlineBotId ?? row.userId,
      isLocal = row.isLocal,
      team = (active?.modeRules.navalECArmy == 2 && [1, 2].contains(row.team)) ? 3 - row.team : row.team,
      alive = !(row?.isDead ?? true),
      airKills = row?.kills ?? 0, groundKills = row?.groundKills ?? 0, navalKills = row?.navalKills ?? 0,
      aiAirKills = row?.aiKills ?? 0, aiGroundKills = row?.aiGroundKills ?? 0, aiNavalKills = row?.aiNavalKills ?? 0,
      groundAirKills = row?.offlineGroundAirKills ?? 0,
      assists = row?.assists ?? 0, scoutKills = row?.scoutKills ?? 0, captures = row?.captureZone ?? 0,
      score = row?.score ?? 0, deaths = row?.deaths ?? 0}),
    silver = recordedKills * 250 + (won ? 1000 : 100), experience = recordedKills * 100 + (won ? 300 : 25)},
    function(success, result) {
      snapshot.pending = false
      if (success) {
        if (active?.customRoom != null)
          require("%scripts/offline/lanbattle.nut").finish(active, matchCompleted ? won : null, draw && matchCompleted,
            snapshot.players.findvalue(@(row) row.isLocal))
        snapshot.after = result.profile
        let paid = result.profile.battleHistory.findvalue(@(item) item.id == snapshot.id)
        snapshot.silver = paid?.silver ?? 0
        snapshot.experience = paid?.experience ?? 0
        if (matchCompleted && showStats && isInFlight() && !snapshot.startRequested && savedResult.get() == snapshot
            && nuclearExitRequested != snapshot.id)
          liveStats.showOfflineFinal(snapshot.players, unitsUsed, paid?.battleAwards ?? [], nuclearBattle == snapshot.id)
      }
      log($"WTOFFLINE local sortie result saved={success} kills={recordedKills} won={won}")
      require("%scripts/debriefing/debriefingFull.nut").gatherDebriefingResult()
      if (snapshot.startRequested)
        eventbus_send("gui_start_debriefing")
    })
}

// Capture the roster and mission status before a confirmed menu exit tears
// down the native actors. Death/spectator alone never queues a result.
addListenersWithoutEnv({PlayerQuitMission = function(_) {
  let active = profileStore.getProfile()?.activeBattle
  if (isInFlight() && active != null && !active.deploymentPending && nuclearBattle != active.id)
    settleBattle(active, didWin(active, get_mission_status()), false)
}})

eventbus_subscribe("onQuitToDebriefing", function(_) {
  require("%scripts/offline/decorations.nut").restoreSpawnAppearance()
  if (nuclearCinematic.isActive()) {
    nuclearQuitAcknowledged = nuclearBattle
    beginNuclearExit()
  }
  if (entryState.token != "")
    infantryMission.firstEntry.closeRequest(entryState.request, entryState.token, false)
  clearInfantryEntry()
  restoreGreatWarInfantry()
  liveStats.clearOfflineFinal()
  let active = profileStore.getProfile()?.activeBattle
  if (active == null)
    return
  if (active?.deploymentPending ?? false) {
    pauseGame(false)
    profileStore.applyCommand("cancel_deployment", {battleId = active.id}, function(ok, _) {
      if (ok && active?.customRoom != null)
        require("%scripts/offline/lanbattle.nut").finish(active, null)
    })
    return
  }
  settleBattle(active, didWin(active, get_mission_status()), false)
})

eventbus_subscribe("gui_start_debriefing", @(_) liveStats.clearOfflineFinal())

function armSmokeExit() {
  armCombat()
  let pending = profileStore.getProfile()?.activeBattle
  if (entryState.battleId == pending?.id && entryState.token != "" && pending?.infantrySpawn.token == entryState.token) {
    // A HUD redraw while the current scene is spawning is not a new entry.
    return
  }
  if ((pending?.deploymentPending ?? false) && deploymentBattle != pending.id) {
    deploymentBattle = pending.id
    let infantry = pending?.modeRules.infantryUnits != null
    deploymentReadyAt = get_time_msec() + (infantry ? 0 : 10000)
    if (!infantry)
      setTimeout(10.0, function() {
        if (isInFlight() && profileStore.getProfile()?.activeBattle.id == pending.id)
          releaseTeams(profileStore.getProfile().activeBattle)
      })
    setTimeout(0.1, function() {
      let now = profileStore.getProfile()?.activeBattle
      if (isInFlight() && now?.id == pending.id && (now?.deploymentPending ?? false)
          && !(entryState.token != "" && now?.infantrySpawn.token == entryState.token)) {
        pauseGame(true)
        eventbus_send("gui_start_respawn")
        log("WTOFFLINE initial deployment original respawn screen opened")
      }
    })
  }
  let exitValue = get_arg_value_by_name("offlineSmokeExit")
  let active = profileStore.getProfile()?.activeBattle
  if (exitValue == null || active == null || smokeExitBattle == active.id)
    return
  let seconds = exitValue.tointeger()
  if (seconds <= 0 || seconds > 1200)
    return
  smokeExitBattle = active.id
  let expectedBattle = active.id
  log($"WTOFFLINE smoke exit scheduled in {seconds} seconds")
  setTimeout(5.0, function() {
    if (isInFlight() && profileStore.getProfile()?.activeBattle.id == expectedBattle) {
      let roster = combat.getPlayers()
      log($"WTOFFLINE diagnostic roster actual={roster.len()} expected={active?.participantCount} team1={roster.filter(@(p) p.team == 1).len()} team2={roster.filter(@(p) p.team == 2).len()}")
    }
  })
  if (get_arg_value_by_name("offlineSmokeRespawn") != null)
    foreach (delay in [5.0, 17.0, 25.0, 45.0])
      setTimeout(delay, function() {
        if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != expectedBattle)
          return
        let player = get_local_mplayer()
        log($"WTOFFLINE respawn smoke player dead={player?.isDead} deaths={player?.deaths} aircraft={player?.aircraftName}")
      })
  if (get_arg_value_by_name("offlineSmokeRespawn") != null && get_arg_value_by_name("offlineSmokeManualRespawn") == null)
    setTimeout(20.0, function() {
      if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != expectedBattle || !(get_local_mplayer()?.isDead ?? false))
        return
      let unitName = profileStore.getProfile()?.crewGroups.army?[1]
      if (unitName == null || !profileStore.isOwned(unitName))
        return
      respawn(unitName)
      log($"WTOFFLINE respawn smoke requested owned crew vehicle {unitName}")
    })
  if (get_arg_value_by_name("offlineSmokeCapture") != null)
    foreach (delay in [5.0, 45.0, 90.0, 150.0])
      setTimeout(delay, function() {
        if (!isInFlight() || profileStore.getProfile()?.activeBattle.id != expectedBattle)
          return
        let teams = get_mp_tbl_teams()
        log($"WTOFFLINE capture smoke native tickets A={teams?[0].tickets} B={teams?[1].tickets}")
      })
  setTimeout(seconds.tofloat(), function() {
    if (isInFlight() && profileStore.getProfile()?.activeBattle.id == expectedBattle) {
      log("WTOFFLINE smoke ending sortie through original quit flow")
      require("%scripts/hud/startHud.nut").quitMission()
    }
  })
}

return {start, prepareStart, startGreatWar, startInfantry, armSmokeExit, respawn, deploymentSeconds, armDeployment, cancelDeploymentQueue, getDeploymentQueue, exitNuclearBattle, confirmNuclearFlightMenuExit,
  isRespawnPending = @() respawnPending}

from "blkGetters" import get_settings_blk
from "math" import max
from "dagor.system" import get_arg_value_by_name
from "gameplayBinding" import isInFlight
from "dagor.http" import httpRequest, HTTP_SUCCESS
from "dagor.time" import get_time_msec, get_local_unixtime
from "dagor.workcycle" import setTimeout
import "DataBlock" as DataBlock
from "json" import parse_json, object_to_json_string
from "eventbus" import eventbus_send
from "%sqstd/json.nut" import loadJson
from "%globalScripts/logs.nut" import log
from "%globalScripts/shopItemConsts.nut" import *
from "%globalScripts/unitTypeConsts.nut" import *

let enabled = get_settings_blk()?.debug.disableNetwork ?? false
let session = require("%scripts/offline/playersession.nut")
let dataDir = session.getDirectory()
let loadOptions = { logger = null }
local runtime = enabled && dataDir != null ? loadJson($"{dataDir}/runtime.json", loadOptions) : null
let projectDir = get_arg_value_by_name("offlineProjectDir")
let catalog = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/unit-catalog.json", loadOptions)?.units ?? {} : {}
catalog.__update(require("%scripts/offline/modregistry.nut").units)
let catalogKeysLower = {}
foreach (name, _definition in catalog)
  catalogKeysLower[name.tolower()] <- name
function canonicalUnitName(name) {
  if (name == null || typeof(name) != "string")
    return name
  if (catalog?[name] != null)
    return name
  return catalogKeysLower?[name.tolower()] ?? name
}
let crateExclusiveUnits = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/hidden-vehicle-pool.json", loadOptions)?.crateExclusiveUnits ?? [] : []
let packedUnits = {}
if (enabled && projectDir != null)
  foreach (item in loadJson($"{projectDir}/data/store-catalog.json", loadOptions)?.items ?? {})
    foreach (unit in item?.units ?? [])
      packedUnits[unit] <- true
let cosmetics = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/cosmetic-catalog.json", loadOptions) ?? {} : {}
let crewCosts = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/crew-slot-costs.json", loadOptions)?.slots ?? [] : []
let crewProgression = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/profile-progression.json", loadOptions) ?? {} : {}
let crewQualificationRules = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/crew-qualifications.json", loadOptions) ?? {} : {}
let researchRules = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/research-rules.json", loadOptions) ?? {} : {}
let squadronVehicles = enabled && projectDir != null
  ? loadJson($"{projectDir}/data/squadron-vehicles.json", loadOptions) ?? {} : {}
let typeGroups = {
  [ES_UNIT_TYPE_AIRCRAFT] = "aviation", [ES_UNIT_TYPE_TANK] = "army",
  [ES_UNIT_TYPE_SHIP] = "ships", [ES_UNIT_TYPE_BOAT] = "boats", [ES_UNIT_TYPE_HELICOPTER] = "helicopters"
}
local snapshot = enabled && dataDir != null ? loadJson($"{dataDir}/profile.json", loadOptions) : null
let nativeMods = require("%scripts/offline/nativemods.nut")
if (enabled)
  nativeMods.sync(snapshot?.profile, catalog)

function bindAccount(dir) {
  let nextRuntime = loadJson($"{dir}/runtime.json", loadOptions)
  let nextSnapshot = loadJson($"{dir}/profile.json", loadOptions)
  if (nextRuntime?.token == null || nextSnapshot?.profile == null)
    return false
  runtime = nextRuntime
  snapshot = nextSnapshot
  nativeMods.sync(snapshot.profile)
  session.bind(dir)
  require("%scripts/clientState/localProfile.nut").loadOfflineSettings()
  require("%scripts/offline/loadouts.nut").bind(dir)
  return true
}
let pending = []
local closingAiBattle = null
let transientAiActions = ["advance_bot", "qualify_bot_transition", "cancel_bot_transition"]
let isAiBattleClosing = @(id) id != null && id == closingAiBattle
local busy = false
local sequence = 0
let settlementRetryDelays = [0.35, 1.0, 2.5]

function getProfile() {
  return snapshot?.profile ?? {}
}

function isPassRental(unitName) {
  return (getProfile()?.battlePass.rentals?[unitName] ?? 0) > get_local_unixtime()
}

function isOwned(unitName) {
  let master = catalog?[unitName].masterUnit ?? ""
  return isPassRental(unitName) || (getProfile()?.ownedUnits ?? []).indexof(master != "" ? master : unitName) != null
}

let isCrateExclusiveUnit = @(unitName) crateExclusiveUnits.contains(unitName)

function isMarketUnit(unitName) {
  let definition = catalog?[unitName]
  return !isCrateExclusiveUnit(unitName)
    && ((definition?.event ?? "") != "" || (definition?.marketplaceItemdefId ?? 0) != 0)
}

function isStandardResearchUnit(unitName) {
  let unit = catalog?[unitName]
  return unit?.inShop == true && unit?.normalResearch != false
    && (unit?.masterUnit ?? "") == "" && (unit?.gold ?? 0) == 0 && (unit?.gift ?? "") == ""
    && !isCrateExclusiveUnit(unitName) && !isMarketUnit(unitName) && !(unitName in squadronVehicles)
}

function isRankAvailable(definition) {
  let required = definition?.previousRankRequired ?? 0
  if (required == 0)
    return true
  local count = 0
  foreach (name in getProfile()?.ownedUnits ?? []) {
    let owned = catalog?[name]
    if (owned?.country == definition?.country && owned?.rankType == definition?.rankType
        && owned?.rank == (definition?.rank ?? 1) - 1)
      count++
  }
  return count >= required
}

function getResearchStatus(unitName) {
  let profile = getProfile()
  let definition = catalog?[unitName]
  if ((definition?.masterUnit ?? "") != "" && !isOwned(definition.masterUnit))
    return ES_ITEM_STATUS_LOCKED
  if (isOwned(unitName)) {
    let mounted = (profile?.crewGroups[profile?.group ?? "army"] ?? []).indexof(unitName) != null
    return ES_ITEM_STATUS_OWNED | ES_ITEM_STATUS_RESEARCHED | (mounted ? ES_ITEM_STATUS_MOUNTED : 0)
  }
  let required = definition?.requiredUnlock ?? ""
  if (required != "" && required in (profile?.ownershipUnlocks ?? {}) && !profile.ownershipUnlocks[required])
    return ES_ITEM_STATUS_LOCKED
  if (!(definition?.inShop ?? false))
    return ES_ITEM_STATUS_LOCKED
  if (unitName in squadronVehicles) {
    if (profile.unlockedUnits.contains(unitName))
      return ES_ITEM_STATUS_CAN_BUY | ES_ITEM_STATUS_RESEARCHED
    return profile?.squadron.target == unitName ? ES_ITEM_STATUS_IN_RESEARCH : ES_ITEM_STATUS_CAN_RESEARCH
  }
  if ((definition?.gold ?? 0) > 0 || (definition?.gift ?? "") != "")
    return ES_ITEM_STATUS_CAN_BUY | ES_ITEM_STATUS_RESEARCHED
  if (!isStandardResearchUnit(unitName))
    return ES_ITEM_STATUS_LOCKED
  if ((profile?.unlockedUnits ?? []).contains(unitName))
    return ES_ITEM_STATUS_CAN_BUY | ES_ITEM_STATUS_RESEARCHED
  let previous = definition?.previousUnit ?? ""
  if (!isRankAvailable(definition) || (previous != "" && !isOwned(previous)))
    return ES_ITEM_STATUS_LOCKED
  if ((definition?.research ?? 0) == 0)
    return ES_ITEM_STATUS_CAN_BUY | ES_ITEM_STATUS_RESEARCHED
  let key = $"{definition.country}:{definition.shopGroup}"
  return profile?.researchTargets?[key] == unitName ? ES_ITEM_STATUS_IN_RESEARCH : ES_ITEM_STATUS_CAN_RESEARCH
}

function getStorePrices() {
  let prices = DataBlock()
  if (projectDir != null)
    prices.tryLoad($"{projectDir}/data/store-prices.blk", true)
  return prices
}

function getCrewSnapshot(crewId) {
  if (crewId == null || crewId <= 0)
    return null
  let countryIndex = (crewId - 1) / 100
  let slot = (crewId - 1) % 100
  let country = getProfile()?.availableCountries?[countryIndex]
  return country != null ? getProfile()?.crewSkillSnapshots?[$"{country}:{slot}"] : null
}

function getCrewSkillsBlock(crewId, _unitName = "") {
  let blk = DataBlock()
  foreach (member, skills in getCrewSnapshot(crewId)?.skills ?? {}) {
    let page = blk.addNewBlock(member)
    foreach (skill, value in skills)
      page[skill] = value
  }
  return blk
}

function getCrewQualification(crewId, unitName) {
  let crew = getCrewSnapshot(crewId)
  return crew != null
    ? getProfile()?.crewQualifications?[$"{crew.country}:{crew.slot}"]?[unitName] : null
}

function getQualificationGold(fromCode, unitName, crewId = 0, experience = -1) {
  if (fromCode != 1)
    return 0
  let definition = crewQualificationRules?.units?[unitName]
  let required = definition?.aceExperience ?? 0
  if (definition == null || required <= 0)
    return 0
  let earned = experience >= 0 ? experience : getCrewQualification(crewId, unitName)?.aceExperience ?? 0
  if (earned >= required)
    return 0
  local discount = 0
  foreach (stage in crewQualificationRules?.aceDiscountStages ?? [])
    if (earned * 100 >= required * stage.percent)
      discount = stage.discount
  let price = definition.aceGold
  return price - (price * discount / 100)
}

function getEventRules() {
  let rules = getProfile()?.activeBattle.modeRules
  return isInFlight() && (rules?.eventId == "great_war" || rules?.infantryUnits != null) ? rules : null
}

let isEventLoaner = @(name) getEventRules()?.lineup.contains(name) ?? false

function getLocalPlayerCountry() {
  return getEventRules()?.countries["1"][0] ?? getProfile()?.country ?? "country_usa"
}

function getCrews() {
  let profile = getProfile()
  let eventRules = getEventRules()
  if (eventRules != null) {
    let country = getLocalPlayerCountry()
    let crews = eventRules.lineup.map(@(name, index) {
      id = -11000 - index, idCountry = 0, idInCountry = index,
      country, aircraft = name, isEmpty = 0, trained = [name], trainedSpec = {[name] = 2},
      skillPoints = 0, lockedTillSec = 0, isLocked = 0, crewSkillsPercent = 100,
      isUnitOverrided = true, offlineSupport = true
    })
    return [{country, crews}]
  }
  let countries = profile?.availableCountries ?? [profile?.country ?? "country_usa"]
  return countries.map(function(country, countryIndex) {
    let groups = country == profile?.country ? profile?.crewGroups : profile?.countryCrews?[country]
    let selected = groups?[profile?.group ?? "army"] ?? ["", "", ""]
    let crews = selected.map(function(unitName, index) {
    let progression = profile?.crewSkillSnapshots?[$"{country}:{index}"]
    let trainingKey = $"{country}:{profile?.group ?? "army"}:{index}"
    let trained = clone (profile?.crewTraining?[trainingKey] ?? [])
    let qualifications = profile?.crewQualifications?[$"{country}:{index}"] ?? {}
    foreach (otherGroup in ["army", "aviation", "fleet", "helicopters"])
      foreach (trainedUnit in profile?.crewTraining?[$"{country}:{otherGroup}:{index}"] ?? [])
        if (trained.indexof(trainedUnit) == null)
          trained.append(trainedUnit)
    if (unitName != "" && trained.indexof(unitName) == null)
      trained.append(unitName)
    let trainedSpec = {}
    foreach (trainedUnit in trained)
      trainedSpec[trainedUnit] <- qualifications?[trainedUnit].code ?? 0
    if (unitName != "")
      trainedSpec[unitName] <- qualifications?[unitName].code ?? 0
    return {
      id = countryIndex * 100 + index + 1, idCountry = countryIndex, idInCountry = index,
      country, aircraft = unitName == "" ? null : unitName,
      isEmpty = unitName == "" ? 1 : 0, trainedSpec,
      trained, skillPoints = progression?.skillPoints ?? 0,
      skills = progression?.skills ?? {}, levels = progression?.levels ?? {},
      lockedTillSec = 0, isLocked = 0, crewSkillsPercent = 0
    }
    })
    if (country == profile?.country) {
      let support = require("%scripts/offline/spawnpoints.nut")
      foreach (index, offer in support.slotOffers()) {
        // These event-style rows exist only in this returned UI snapshot.
        // They never enter ownedUnits, crewGroups or crewTraining.
        crews.append({id = -10000 - index, idCountry = countryIndex, idInCountry = crews.len(),
          country, aircraft = offer.unit, isEmpty = 0,
          trainedSpec = {}, trained = [],
          skillPoints = 0, lockedTillSec = 0, isLocked = 0, crewSkillsPercent = 0,
          isUnitOverrided = true, offlineSupport = true})
      }
      // Nuclear Escalation event loaners (nt_*): original event aircraft such
      // as nt_f_4e, nt_b_52h, nt_mig_23mld and nt_tu_95m have native nuclear
      // loadouts but are not owned crew vehicles. Expose every lineup aircraft
      // not already in the crew list as an event-style, non-persistent row so
      // the initial-deploy and respawn screens can select and reuse it. The
      // actual allowed set comes from backend modeRules.lineup; owned crews stay
      // unchanged and these rows never enter ownedUnits/crewGroups/crewTraining.
      let battle = profile?.activeBattle
      let rules = battle?.modeRules
      if (rules?.nuclearEscalation ?? false) {
        foreach (unitName in (rules.lineup ?? [])) {
          if (unitName == "" || crews.findvalue(@(c) c.aircraft == unitName) != null)
            continue
          crews.append({id = -12000 - crews.len(), idCountry = countryIndex, idInCountry = crews.len(),
            country, aircraft = unitName, isEmpty = 0,
            trainedSpec = {}, trained = [],
            skillPoints = 0, lockedTillSec = 0, isLocked = 0, crewSkillsPercent = 0,
            isUnitOverrided = true, offlineSupport = true})
        }
      }
    }
    return {country, crews}
  })
}

function publish(action, previous = null) {
  if (["defer_battle", "settle_pending_battle"].contains(action))
    require("%sqStdLibs/helpers/subscriptions.nut").broadcastEvent("OfflineBattleReportsChanged", {action})
  let acquired = ["pass_exchange", "pass_claim", "open_gold_crate", "open_silver_crates", "activate_vehicle_coupon", "buy_crate_vehicle", "claim_store_item", "purchase_market_item", "refresh"].contains(action)
    ? (snapshot?.profile.ownedUnits ?? []).filter(@(unitName) !(previous?.profile.ownedUnits ?? []).contains(unitName))
    : []
  if (acquired.len() > 0 || ["equip_modifications", "purchase_modification", "purchase_all_modifications",
      "purchase_unit", "buy_squadron_vehicle", "reset_profile", "record_battle", "settle_pending_battle"].contains(action))
    nativeMods.sync(snapshot?.profile)
  eventbus_send("WTOFFLINE.profileChanged", {revision = snapshot?.revision ?? -1, action})
  if (action.startswith("pass_") || ["record_battle","settle_pending_battle","purchase_unit"].contains(action)) {
    let subscriptions = require("%sqStdLibs/helpers/subscriptions.nut")
    subscriptions.broadcastEvent("OfflineBattlePassChanged")
    if (action.startswith("pass_") && action != "pass_refresh") {
      subscriptions.broadcastEvent("InventoryUpdate")
      subscriptions.broadcastEvent("RequestUpdateGamercards")
      nativeMods.sync(snapshot?.profile)
    }
  }
  if (["assign_crews", "select_lineup", "delete_lineup", "select_country", "select_unit", "set_options", "reset_profile"].contains(action))
    require("%sqStdLibs/helpers/subscriptions.nut").broadcastEvent("OfflineLineupChanged")
  if (action == "join_squadron" || action == "leave_squadron")
    require("%sqStdLibs/helpers/subscriptions.nut").broadcastEvent("RequestUpdateGamercards")
  if (acquired.len() > 0) {
    let subscriptions = require("%sqStdLibs/helpers/subscriptions.nut")
    let receivedFromTrophy = ["open_gold_crate", "open_silver_crates", "activate_vehicle_coupon"].contains(action)
    foreach (unitName in acquired)
      subscriptions.broadcastEvent("UnitBought", {unitName, receivedFromTrophy, needSelectCrew = false})
  }
  if (["open_gold_crate", "open_silver_crates", "activate_vehicle_coupon", "recycle_items", "craft_recycled_items",
      "activate_wager", "buy_booster", "activate_booster", "record_battle", "defer_battle", "settle_pending_battle"].contains(action))
    require("%sqStdLibs/helpers/subscriptions.nut").broadcastEvent("InventoryUpdate")
  if (["train_crew_skills", "purchase_crew_points", "purchase_crew_type_max", "purchase_full_crew", "purchase_crew_qualification", "train_crew_unit", "record_battle", "settle_pending_battle", "reset_profile", "refresh"].contains(action)) {
    let crews = require("%scripts/slotbar/crewsList.nut")
    crews.invalidateCrewsList(true)
    let refreshed = crews.getCrewsList()
    // The training handler publishes its success only after its in-flight
    // flag is cleared. Original listeners require an actual crew identity;
    // a global points-only event throws before all crew views can refresh.
    if (action != "train_crew_skills") {
      let subscriptions = require("%sqStdLibs/helpers/subscriptions.nut")
      foreach (countryData in refreshed)
        foreach (crew in countryData.crews) {
          if (crew.id <= 0)
            continue
          let key = $"{crew.country}:{crew.idInCountry}"
          let old = previous?.profile.crewSkillSnapshots?[key]
          let current = getProfile()?.crewSkillSnapshots?[key]
          if (action == "reset_profile" || old == null
              || object_to_json_string(old) != object_to_json_string(current))
            subscriptions.broadcastEvent("CrewSkillsChanged", {crew,
              isOnlyPointsChanged = ["record_battle", "settle_pending_battle", "purchase_crew_points"].contains(action)})
        }
    }
  }
}

local sendNext = null
sendNext = function() {
  if (busy || pending.len() == 0)
    return
  let operation = pending.remove(0)
  if (runtime?.baseUrl == null || runtime?.token == null || snapshot == null) {
    operation.callback?(false, "Local profile service is not ready")
    sendNext()
    return
  }
  busy = true
  sequence++
  let operationId = $"gui-{runtime.token.slice(0, 8)}-{get_time_msec()}-{sequence}"
  let sentAt = get_time_msec()
  let refresh = operation.action == "refresh"
  let settlement = ["record_battle", "defer_battle", "settle_pending_battle"].contains(operation.action)
  local commandRevision = snapshot.revision
  local retries = 0
  local send = null
  let request = {
    url = $"{runtime.baseUrl}{refresh ? "/v1/profile" : "/v1/command"}"
    method = refresh ? "GET" : "POST"
    headers = { ["X-WTOFFLINE-Token"] = runtime.token, ["Content-Type"] = "application/json",
      ["X-WTOFFLINE-Combat-Delta"] = "2", ["X-WTOFFLINE-Profile-Delta"] = "1" }
    callback = function(response) {
      let arrivedAt = get_time_msec()
      let httpCode = response?.http_code ?? 0
      let transportOk = response?.status == HTTP_SUCCESS
      local result = null
      try {
        result = response?.body != null ? parse_json(response.body.as_string()) : null
      } catch (error) {
        log($"WTOFFLINE local response parse failed: {error}")
      }
      let serverMs = result?.serverMs ?? "unknown"
      let appendedReport = result?.battleHistoryAppend
      let unchanged = (result?.profileUnchanged ?? false) && result.revision == snapshot?.revision
      if (unchanged)
        result = snapshot
      else if (result?.profileChanges != null && result.baseRevision == snapshot?.revision) {
        let profile = snapshot.profile.__merge(result.profileChanges)
        foreach (key in result.profileRemoved)
          profile.$rawdelete(key)
        if (appendedReport != null) {
          profile.battleHistory <- clone (snapshot.profile?.battleHistory ?? [])
          profile.battleHistory.append(appendedReport)
        }
        result = {schemaVersion = result.schemaVersion, revision = result.revision, profile}
      }
      // Frequent combat events only modify the active battle. Reuse the
      // unchanged inventory, research, and historical data in this snapshot.
      if (result?.baseRevision == snapshot?.revision && "activeBattle" in result) {
        let activeBattle = result.activeBattle
        if ((result?.retainBattleSetup ?? false) && activeBattle?.id == snapshot.profile?.activeBattle.id) {
          foreach (key in ["modeRules", "hudRewardQuotes"])
            if (key in snapshot.profile.activeBattle)
              activeBattle[key] <- snapshot.profile.activeBattle[key]
        }
        let nextProfile = snapshot.profile.__merge({activeBattle})
        if ("npcDailyBackups" in result)
          nextProfile.npcDailyBackups <- result.npcDailyBackups
        result = {schemaVersion = result.schemaVersion, revision = result.revision, profile = nextProfile}
      }
      local success = transportOk && httpCode == 200 && result?.profile != null
      if (settlement && !success) {
        let current = result?.current
        let paid = httpCode == 409 && ((current?.profile?.battleHistory ?? [])
          .findvalue(@(battle) battle.id == operation.payload.battleId) != null
          || (operation.action == "defer_battle" && current?.profile.pendingBattles?[operation.payload.battleId] != null))
        if (paid) {
          result = current
          success = true
        }
        else {
          let stale = httpCode == 409 && current?.revision != commandRevision
            && (current?.profile?.activeBattle?.id == operation.payload.battleId
            || (operation.action == "settle_pending_battle" && current?.profile.pendingBattles?[operation.payload.battleId] != null))
          let retryable = stale || (!transportOk && httpCode <= 0) || [200, 500, 503].contains(httpCode)
          if (retryable && retries < settlementRetryDelays.len()) {
            if (stale) {
              snapshot = current
              commandRevision = current.revision
            }
            log($"WTOFFLINE settlement retry battle={operation.payload.battleId} attempt={retries + 1} http={httpCode}")
            setTimeout(settlementRetryDelays[retries++], send)
            return
          }
        }
      }
      busy = false
      if (success) {
        let previous = snapshot
        snapshot = result
        if (!unchanged)
          publish(operation.action, previous)
        if (["record_battle", "settle_pending_battle"].contains(operation.action)) {
          let completed = (result.profile?.unlockedUnits ?? []).filter(@(unit)
            (previous?.profile.unlockedUnits ?? []).indexof(unit) == null
              && (result.profile?.ownedUnits ?? []).indexof(unit) == null)
          let history = result.profile.battleHistory.findvalue(@(battle) battle.id == operation.payload.battleId)
          let modules = (history?.moduleProgress ?? []).filter(@(item)
            item.module != "allowPremDecals" && item.before < item.required && item.after >= item.required)
          if (completed.len() > 0 || modules.len() > 0)
            eventbus_send("WTOFFLINE.researchCompleted", {units = completed, modules})
        }
      }
      else if (result?.current?.profile != null) {
        let previous = snapshot
        snapshot = result.current
        publish("refresh", previous)
      }
      operation.callback?(success, success ? result : (result?.error ?? "Local profile request failed"))
      let elapsed = get_time_msec() - sentAt
      let queueMs = sentAt - operation.enqueuedAt
      if (settlement || elapsed + queueMs >= 1000) {
        let responseWait = arrivedAt - sentAt
        let guiWork = get_time_msec() - arrivedAt
        let label = settlement ? "settlement transport" : "slow local command"
        log($"WTOFFLINE {label} action={operation.action} elapsedMs={elapsed} queueMs={queueMs} responseWaitMs={responseWait} guiWorkMs={guiWork} serverMs={serverMs} historyAppend={appendedReport != null} queued={pending.len()}")
      }
      sendNext()
    }
  }
  if (refresh)
    request.headers["X-WTOFFLINE-Profile-Revision"] <- snapshot.revision.tostring()
  if (settlement)
    request.headers["X-WTOFFLINE-Settlement-Delta"] <- "1"
  send = function() {
    if (refresh)
      return httpRequest(request)
    let data = object_to_json_string({operationId, revision = commandRevision,
      action = operation.action, payload = operation.payload})
    return httpRequest(request.__merge({data}))
  }
  send()
}

function applyCommand(action, payload, callback = null) {
  let battleId = payload?.battleId
  if (isAiBattleClosing(battleId) && transientAiActions.contains(action))
    return
  if (battleId != null && ["record_battle", "defer_battle"].contains(action)) {
    let active = getProfile()?.activeBattle
    if (active?.id == battleId && active?.modeRules.id == "offline_army_realistic"
        && active?.modeRules.eventId == null && active?.customRoom == null) {
      closingAiBattle = battleId
      local dropped = 0
      // Only discard unsent AI scheduling for this battle. Keep the in-flight
      // request, revision order, score/award events and other writes intact.
      for (local i = pending.len() - 1; i >= 0; i--) {
        let row = pending[i]
        if (row.payload?.battleId == battleId && transientAiActions.contains(row.action)) {
          pending.remove(i)
          dropped++
        }
      }
      log($"WTOFFLINE settlement AI queue pruned battle={battleId} dropped={dropped} retained={pending.len()}")
    }
  }
  // A hung/closed old process can leave a match snapshot in the save. Only
  // submit its exact identity from a rendered hangar, never a live/loading flight.
  if (["join_squadron", "leave_squadron", "select_squadron_research", "buy_squadron_vehicle",
      "squadron_lobby", "acknowledge_squadron_research", "set_battle_rating"].contains(action)
      && getProfile()?.activeBattle.id != null && !isInFlight()
      && require("hangar").hangar_is_model_loaded())
    payload = payload.__merge({interruptedBattleId = getProfile().activeBattle.id})
  let enqueuedAt = get_time_msec()
  if (action == "record_bot_action" && callback == null) {
    let previous = pending.len() > 0 ? pending.top() : null
    // Merge only adjacent, unsent credits. Never cross an advance_bot boundary:
    // every earned point must be committed before that actor's next-life debit.
    if (previous?.action == "record_bot_actions" && previous.payload.battleId == payload.battleId
        && previous.payload.events.len() < 128)
      previous.payload.events.append(payload)
    else
      pending.append({action = "record_bot_actions", payload = {battleId = payload.battleId, events = [payload]}, callback, enqueuedAt})
  }
  else
    pending.append({action, payload, callback, enqueuedAt})
  sendNext()
}

function getCrewCount(country = null) {
  let rules = getEventRules()
  if (rules?.infantryUnits != null && (country == null || country == rules.countries["1"][0]))
    return rules.lineup.len()
  return getProfile()?.crewSlotCounts?[country ?? getProfile()?.country] ?? 3
}

function getCrewSlotCost(country = null) {
  return crewCosts?[getCrewCount(country)]
}

function makeNativeAdapters(nativeFunctions) {
  let mods = require("%scripts/offline/modifications.nut")
  let getOriginalRank = nativeFunctions.get_cur_rank_info
  let originalHaveSkin = nativeFunctions.player_have_skin
  let originalHaveDecal = nativeFunctions.player_have_decal
  let originalHaveAttachable = nativeFunctions.player_have_attachable
  let originalSpawnScore = nativeFunctions.shop_get_spawn_score
  let originalAutoRefill = nativeFunctions.get_auto_refill
  return {
    // Research completion is driven by the local transactional history.
    // The unhydrated online character's automatic list is unrelated to it.
    shop_get_countries_list_with_autoset_units = @() []
    shop_get_units_list_with_autoset_modules = @() []
    clan_get_researching_unit = @() getProfile()?.squadron.target ?? ""
    clan_get_exp = @() getProfile()?.squadron.reserve ?? 0
    player_have_decal = @(id) (getProfile()?.battlePass.collectibles ?? []).contains($"decal/{id}")
      || require("%scripts/offline/decorations.nut").includes("decal",id) || originalHaveDecal(id)
    player_have_attachable = @(id) (getProfile()?.battlePass.collectibles ?? []).contains($"attachable/{id}")
      || require("%scripts/offline/decorations.nut").includes("attachable",id) || originalHaveAttachable(id)
    get_auto_refill = function(mode) {
      let saved = getProfile()?.options.autoRefillSupplies
      return mode == 1 && typeof saved == "bool" ? saved : originalAutoRefill(mode)
    }
    get_cur_rank_info = function() {
      local rankBase = {}
      try { rankBase = getOriginalRank() } catch (_error) {}
      let profile = getProfile()
      return rankBase.__merge({name = profile?.name ?? "离线玩家", wp = profile?.silver ?? 0,
        gold = profile?.gold ?? 0, country = profile?.country ?? "country_usa",
        aircrafts = (profile?.ownedUnits ?? []).len(), pilotIcon = profile?.pilotIcon ?? "cardicon_default",
        exp = profile?.playerExperience ?? 0, rank = profile?.playerLevel ?? 0})
    }
    get_player_user_id = @() 1
    get_player_user_id_str = @() "1"
    get_local_player_country = getLocalPlayerCountry
    is_crew_slot_was_ready_at_host = @(_slot, name, _check = false) isOwned(name)
      || isEventLoaner(name) || require("%scripts/offline/spawnpoints.nut").offerFor(name) != null
    shop_get_spawn_score = function(...) {
      let localCost = require("%scripts/offline/spawnpoints.nut").cost(
        vargv?[0], vargv?[1], vargv?[2], vargv?[3])
      return localCost ?? originalSpawnScore.acall([null].extend(vargv))
    }
    get_crew_info = getCrews
    get_aircraft_crew_by_id = getCrewSkillsBlock
    get_aircraft_crew_blk = getCrewSkillsBlock
    get_crew_count = getCrewCount
    get_crew_slot_cost = getCrewSlotCost
    wp_get_skill_points_cost_gold = @(name, _country)
      crewProgression?.crewSkillPointPacks?[name].gold ?? 0
    wp_get_specialization_cost = @(fromCode, name, _crewId, _experience)
      fromCode == 0 ? crewQualificationRules?.units?[name].expertSilver ?? 0 : 0
    wp_get_specialization_cost_gold = getQualificationGold
    expert_to_ace_get_unit_exp = @(crewId, name)
      getCrewQualification(crewId, name)?.aceExperience ?? 0
    shop_is_aircraft_purchased = isOwned
    shop_is_player_has_unit = isOwned
    shop_get_module_research_status = mods.status
    is_tier_available = mods.tierAvailable
    shop_get_module_exp = mods.experience
    shop_get_unit_excess_exp = @(unit) getProfile()?.modifications?[unit].excess ?? 0
    shop_get_researchable_module_name = mods.target
    wp_get_modification_cost = mods.cost
    wp_get_modification_cost_gold = mods.goldCost
    wp_get_modification_max_count = mods.maxCount
    wp_get_modification_open_cost_gold = mods.openGoldCost
    shop_get_modification_baseval = mods.purchased
    shop_is_weapon_available = function(unit, weapon, checkMods = true, checkAmmo = false) {
      let offer = require("%scripts/offline/spawnpoints.nut").offerFor(unit)
      return (offer != null && offer.weapon == weapon) || mods.weaponAvailable(unit, weapon, checkMods, checkAmmo)
    }
    shop_is_weapon_purchased = function(unit, weapon) {
      let offer = require("%scripts/offline/spawnpoints.nut").offerFor(unit)
      return ((offer != null && offer.weapon == weapon) || mods.weaponAvailable(unit, weapon)) ? 10000 : 0
    }
    player_have_skin = function(unit, skin) {
      let skinId = $"{unit}/{skin}"
      let skins = require("%scripts/offline/blkgetters.nut").get_skins_blk()
      if (skins?[skinId] != null)
        return true
      let aircraft = require("%scripts/dagui_library.nut").getAircraftByName(unit)
      return aircraft?.getSkinBlockById(skin) != null
        || (getProfile()?.ownedSkins ?? []).contains(skinId) || originalHaveSkin(unit, skin)
    }
    shop_is_unit_rented = isPassRental
    shop_get_free_exp = @() getProfile()?.freeExperience ?? 0
    wp_get_exp_convert_exp_for_gold_rate = @(_country) researchRules?.researchPointsPerGoldenEagle ?? 45
    shop_get_unit_exp = @(name) getProfile()?.researchExperience?[name] ?? 0
    shop_unit_research_status = getResearchStatus
    wp_get_cost = @(name) catalog?[name].silver ?? 0
    wp_get_cost_gold = @(name) catalog?[name].gold ?? 0
    shop_get_researchable_unit_name = @(country, unitType)
      getProfile()?.researchTargets?[$"{country}:{typeGroups?[unitType] ?? ""}"] ?? ""
    shop_get_country_excess_exp = @(country, unitType)
      getProfile()?.researchOverflow?[$"{country}:{typeGroups?[unitType] ?? ""}"] ?? 0
    is_era_available = function(country, rank, unitType) {
      if (rank <= 1)
        return true
      let group = typeGroups?[unitType] ?? ""
      let definition = catalog.findvalue(@(value) value.country == country && value.shopGroup == group && value.rank == rank)
      return definition != null && isRankAvailable(definition)
    }
    get_training_cost = function(crewId, name) {
      let countryIndex = (crewId - 1) / 100
      let slot = (crewId - 1) % 100
      let country = getProfile()?.availableCountries?[countryIndex] ?? ""
      let trained = ["army", "aviation", "fleet", "helicopters"].findindex(@(group)
        (getProfile()?.crewTraining?[$"{country}:{group}:{slot}"] ?? []).indexof(name) != null) != null
      return {cost = trained ? 0 : catalog?[name].trainingSilver ?? 0}
    }
    get_shop_prices = @(output) output.setFrom(getStorePrices())
    get_entitlements_price_blk = getStorePrices
    is_entitlements_price_actual = @() true
    is_price_actual = @() true
    get_entitlement_cost_gold = @(_name) 0
    shop_get_premium_account_ent_name = @() "PremiumAccount"
    entitlement_expires_in = @(name) name == "PremiumAccount"
      ? max(0, ((getProfile()?.premiumUntil ?? 0) - get_local_unixtime()) / 60) : 0
    has_entitlement = @(name) name == "PremiumAccount"
      ? (getProfile()?.premiumUntil ?? 0) > get_local_unixtime()
      : (getProfile()?.claimedProducts ?? []).indexof(name) != null
    is_country_available = @(country) (getProfile()?.availableCountries ?? ["country_usa"]).indexof(country) != null
  }
}

function getBotBattleContext() {
  return getProfile()?.activeBattle ?? getProfile()?.lastBattleBotContext
}

function getBotProfile(botId, callback) {
  if (!enabled || runtime?.baseUrl == null || runtime?.token == null)
    return callback(null)
  let expected = getBotBattleContext()?.id
  let accountRuntime = runtime
  httpRequest({
    url = $"{runtime.baseUrl}/v1/bots/profile/{botId}"
    method = "GET"
    headers = { ["X-WTOFFLINE-Token"] = runtime.token }
    callback = function(response) {
      local record = null
      if (response?.status == HTTP_SUCCESS && response?.http_code == 200) {
        try { record = parse_json(response.body.as_string()) } catch (_error) {}
      }
      if (botId.startswith("roster-"))
        callback(runtime == accountRuntime && record?.rosterKey == botId ? record : null)
      else
        callback(record?.battleId == expected && getBotBattleContext()?.id == expected ? record : null)
    }
  })
}

if (enabled)
  log($"WTOFFLINE profile snapshot loaded revision={snapshot?.revision} owned={(getProfile()?.ownedUnits ?? []).len()}")

function squadronCost(name) {
  let entry = squadronVehicles?[name]
  if (entry == null)
    return 0
  let remaining = max(0,entry.rp - (getProfile()?.researchExperience?[name] ?? 0))
  if (remaining == 0)
    return 0
  local divisor = entry.rp
  local remainder = entry.fullGE
  while (remainder > 0) {
    let next = divisor % remainder
    divisor = remainder
    remainder = next
  }
  let denominator = entry.rp / divisor
  return max(entry.minimumGE, ((entry.fullGE / divisor) * remaining + denominator - 1) / denominator)
}

function modRequest(payload, callback) {
  if (!enabled || runtime?.baseUrl == null || runtime?.token == null)
    return callback(false, {error = "本地服务尚未就绪"})
  let expected = runtime
  let request = {
    url = $"{runtime.baseUrl}/v1/mods{payload == null ? "" : "/config"}"
    method = payload == null ? "GET" : "POST"
    headers = {["X-WTOFFLINE-Token"] = runtime.token, ["Content-Type"] = "application/json"}
    callback = function(response) {
      if (runtime != expected)
        return
      local data = null
      try { data = parse_json(response.body.as_string()) } catch (_error) {}
      callback(response?.status == HTTP_SUCCESS && response?.http_code == 200 && data != null,
        data ?? {error = "无法读取模组管理器"})
    }
  }
  if (payload != null)
    request.data <- object_to_json_string(payload)
  httpRequest(request)
}

function customBattleRequest(op, params, identity, callback) {
  let unavailable = {error = -1, error_message = "无法连接本机的自定义战斗服务"}
  if (!enabled || runtime?.baseUrl == null || runtime?.token == null)
    return callback(unavailable)
  let expected = runtime
  httpRequest({
    url = $"{runtime.baseUrl}/v1/custom-battles"
    method = "POST"
    headers = {["X-WTOFFLINE-Token"] = runtime.token, ["Content-Type"] = "application/json"}
    data = object_to_json_string({op, params, identity})
    callback = function(response) {
      if (expected != runtime)
        return callback(unavailable)
      local result = null
      try { result = parse_json(response.body.as_string()) } catch (_error) {}
      callback(response?.status == HTTP_SUCCESS && type(result?.error) == "integer" ? result : unavailable)
    }
  })
}

function measureLocalServicePing(callback) {
  let prefix = "http://127.0.0.1:"
  let baseUrl = runtime?.baseUrl
  if (!enabled || type(baseUrl) != "string" || !baseUrl.startswith(prefix))
    return callback(null)

  // Reconstruct the address from a validated port. This probe stays on loopback.
  local port = 0
  try { port = baseUrl.slice(prefix.len()).tointeger() } catch (_error) {}
  if (port <= 0 || port > 65535 || baseUrl != $"{prefix}{port}")
    return callback(null)

  let accountRuntime = runtime
  let started = get_time_msec()
  httpRequest({
    url = $"{prefix}{port}/health"
    method = "GET"
    timeout_ms = 2000
    callback = @(response) callback(
      runtime == accountRuntime && response?.status == HTTP_SUCCESS && response?.http_code == 200
        ? max(0, get_time_msec() - started) : null)
  })
}

function getMapPreferences(modeId, callback) {
  if (!enabled || runtime?.baseUrl == null || runtime?.token == null)
    return callback(false, {error = "本地服务尚未就绪"})

  let accountRuntime = runtime
  httpRequest({
    url = $"{runtime.baseUrl}/v1/map-preferences/{modeId}"
    method = "GET"
    headers = { ["X-WTOFFLINE-Token"] = runtime.token }
    callback = function(response) {
      if (runtime != accountRuntime)
        return
      local data = null
      try { data = parse_json(response.body.as_string()) } catch (_error) {}
      let success = response?.status == HTTP_SUCCESS && response?.http_code == 200
        && data?.modeId == modeId && type(data?.maps) == "array"
      callback(success, data ?? {error = "无法读取地图名单"})
    }
  })
}

return {enabled, bindAccount, getProfile, getCrews, getCrewSnapshot, getLocalPlayerCountry, isEventLoaner, isOwned, isMarketUnit, isCrateExclusiveUnit, isStandardResearchUnit, applyCommand, isAiBattleClosing, makeNativeAdapters, getResearchStatus, squadronCost, cosmetics, getBotProfile, getBotBattleContext, modRequest, customBattleRequest, getMapPreferences, measureLocalServicePing,
  isSquadronUnit = @(name) name in squadronVehicles
  fullCrewPrice = crewProgression?.fullCrewTrainingGE ?? 0
  squadronDirectory = runtime?.squadronDirectory
  getMarketUrl = @(unit = "") $"{runtime.baseUrl}/shop/market.html#token={runtime.token}&unit={unit}",
  getShopUrl = @(chapter = null, unit = "") $"{runtime.baseUrl}/shop/#token={runtime.token}&chapter={chapter ?? "bonuses"}&unit={unit}",
  hasVehiclePack = @(unit) unit in packedUnits,
  getUnitCountry = @(name) catalog?[name].country ?? getProfile()?.country ?? "country_usa",
  getUnitGroup = @(name) catalog?[name].shopGroup ?? "",
  canonicalUnitName,
  isOfflinePackResearch = @(name) enabled && catalog?[name]?.offlinePackResearch == true,
  isNavalReserve = @(name) catalog?[name].navalReserve == true,
  getUnitPrerequisite = @(name) enabled ? catalog?[name]?.previousUnit : null,
  getUnitClass = @(name) catalog?[name]?["class"] ?? "",
  getUnitRating = @(name, difficulty, group = null) catalog?[name].battleRatingsByMode?[group ?? ""]?[difficulty]
    ?? catalog?[name].battleRatings?[difficulty] ?? catalog?[name].battleRating ?? 1.0,
  getLinkedUnits = @() catalog.filter(@(unit) (unit?.masterUnit ?? "") != "" || (unit?.slaveUnits ?? []).len() > 0),
  getRevision = @() snapshot?.revision ?? -1}

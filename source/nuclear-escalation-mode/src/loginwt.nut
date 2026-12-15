import "%scripts/mainmenu/onMainMenuReturnActions.nut" as onMainMenuReturnActions
from "%scripts/mainmenu/autoStartBattleHandler.nut" import AutoStartBattleHandler
from "%scripts/login/waitForLoginWnd.nut" import WaitForLoginWnd
from "%scripts/controls/gamepadCursorControlsSplash.nut" import GampadCursorControlsSplash
from "%scripts/baseGuiHandlerManagerWT.nut" import loadHandler
from "%scripts/penitentiary/bannedStatusMsgBox.nut" import showBannedStatusMsgBox
from "%scripts/onlineShop/url.nut" import openUrl
from "%sqstd/platform.nut" import is_android, platformId, is_gdk, is_steam_deck, is_console
from "%appGlobals/clientState/platform.nut" import isPlatformShieldTv
from "%scripts/firstChoice/firstChoice.nut" import isFirstChoiceShown
from "%scripts/bigQuery/bigQueryClient.nut" import bqSendNoAuthStart
from "%scripts/options/consoleMode.nut" import showConsoleButtons
from "%appGlobals/clientState/localProfile.nut" import saveLocalAccountSettings, loadLocalAccountSettings
from "%scripts/langUtils/language.nut" import getCurLangShortName
from "%scripts/myStats.nut" import isMeNewbie, isNewbieInited
from "%scripts/mainmenu/guiStartMainmenu.nut" import gui_start_mainmenu
from "%scripts/controls/startControls.nut" import gui_start_controls_type_choice
from "%scripts/popups/popups.nut" import addPopup
from "%scripts/matchingRooms/sessionLobbyManager.nut" import sessionLobbyHostCb
from "%scripts/login/loginProcess.nut" import startLoginProcess
from "%scripts/login/loginManager.nut" import setLoginState
from "%scripts/gamercard/gamercard.nut" import updateGamercards
from "%scripts/clientState/contentPacks.nut" import updateContentPacks
from "%scripts/controls/controlsTypeUtils.nut" import setControlTypeByID
from "%scripts/clientState/clientStates.nut" import getFromSettingsBlk
from "%sqStdLibs/helpers/subscriptions.nut" import addListenersWithoutEnv, broadcastEvent
from "%appGlobals/curCircuitOverride.nut" import getCurCircuitOverride
from "%appGlobals/login/loginState.nut" import isProfileReceived, isAuthorized, isLoggedIn, hasFullLoginState
from "%globalScripts/clientState/initialState.nut" import disableNetwork
from "%scripts/loadScriptsAfterLogin.nut" import loadScriptsAfterLoginOnce
from "dagor.system" import get_arg_value_by_name
from "dagor.workcycle" import setTimeout
from "guiMission" import get_meta_mission_info_by_name, select_mission, do_start_flight
from "mission" import set_game_mode
from "%globalScripts/gameModeNativeConsts.nut" import GM_TRAINING
from "eventbus" import eventbus_subscribe
from "dagor.workcycle" import deferOnce
from "chard" import get_charserver_time_sec
from "%scripts/dagui_natives.nut" import stat_get_value_respawns, fetch_devices_inited_once, set_host_cb, get_num_real_devices, fetch_profile_inited_once, set_show_attachables
from "app" import pauseGame
from "gameplayBinding" import isInFlight
from "%scripts/dagui_library.nut" import *
from "%appGlobals/login/loginConsts.nut" import LOGIN_STATE
from "%scripts/user/profileStates.nut" import havePlayerTag, haveAnyPlayerTag

let { handlersManager } = require("%scripts/baseGuiHandlerManagerWT.nut")
let { tribunal } = require("%scripts/penitentiary/tribunal.nut")
// Create the infantry spawn query while GUI modules are initialized; the
// deployment screen loads this module lazily after ECS initialization.
let infantryMission = require("%scripts/offline/infantrymission.nut")

const EMAIL_VERIFICATION_SEEN_DATE_SETTING_PATH = "emailVerification/lastSeenDate"
const EMAIL_VERIFICATION_INTERVAL_SEC = 7 * 24 * 60 * 60

// The engine can reload GUI scripts before the initial one-shot timer fires.
// Keep only plain pending state across reloads; timer closures stay VM-local.
let offlineInitialHangar = mkHardPersist("loginwt")("offlineInitialHangar", {pending = false, generation = 0})
local offlineInitialHangarScheduledGeneration = -1
let offlineStartupProbe = get_arg_value_by_name("offlineStartupProbe") != null

function traceOfflineInitialHangar(stage) {
  if (offlineStartupProbe)
    log($"WTOFFLINE hangar startup stage={stage} offline={disableNetwork} pending={offlineInitialHangar.pending} generation={offlineInitialHangar.generation} scheduled={offlineInitialHangarScheduledGeneration} login={hasFullLoginState.get()} flight={isInFlight()}")
}

function scheduleOfflineInitialHangar() {
  traceOfflineInitialHangar("schedule")
  if (!disableNetwork || !offlineInitialHangar.pending
      || offlineInitialHangarScheduledGeneration == offlineInitialHangar.generation)
    return
  let generation = offlineInitialHangar.generation
  offlineInitialHangarScheduledGeneration = generation
  setTimeout(1.0, function() {
    traceOfflineInitialHangar("timer")
    if (offlineInitialHangarScheduledGeneration == generation)
      offlineInitialHangarScheduledGeneration = -1
    if (!offlineInitialHangar.pending || generation != offlineInitialHangar.generation)
      return
    if (!hasFullLoginState.get())
      return
    if (isInFlight()) {
      offlineInitialHangar.pending = false
      return
    }
    // Consume before the native request: its script reload must not request a second scene.
    offlineInitialHangar.pending = false
    log("WTOFFLINE requesting initial local hangar scene")
    broadcastEvent("OfflineInitialHangarReloadRequested")
    require("hangar").reload_hangar_scene()
    setTimeout(8.0, function() {
      if (generation != offlineInitialHangar.generation || !hasFullLoginState.get() || isInFlight())
        return
      let hangar = require("hangar")
      log($"WTOFFLINE hangar model current={hangar.hangar_get_current_unit_name()} loaded={hangar.hangar_get_loaded_unit_name()} ready={hangar.hangar_is_model_loaded()}")
      // Only recover a missing model. Forcing another rebuild of a loaded
      // custom-loadout aircraft races native preview/skin restoration.
      if (!hangar.hangar_is_model_loaded() && hangar.hangar_get_loaded_unit_name() == "")
        hangar.hangar_force_reload_model()
    })
  })
}

hasFullLoginState.subscribe(function(ready) {
  traceOfflineInitialHangar("login-ready")
  if (ready)
    scheduleOfflineInitialHangar()
})

// A soft reload can finish before this module subscribes to its reload event.
// Restore the pending timer on import as well; consumed requests stay dormant.
traceOfflineInitialHangar("module-load")
scheduleOfflineInitialHangar()

function gui_start_startscreen(_) {
  bqSendNoAuthStart()

  log($"platformId is '{platformId }'")
  pauseGame(false);

  if (disableNetwork) {
    let session = require("%scripts/offline/playersession.nut")
    if (session.nativeLogin && session.getDirectory() == null) {
      let handler = require("%scripts/login/localaccountwnd.nut")
      if (handlersManager.findHandlerClassInScene(handler) == null)
        loadHandler(handler)
      return
    }
    offlineInitialHangar.generation++
    offlineInitialHangar.pending = false
    try {
      let sights = require("%scripts/offline/userSights.nut").sync()
      if (!sights.saved || sights.rejected.len() > 0)
        log($"WTOFFLINE user sights imported={sights.imported} saved={sights.saved} rejected={"; ".join(sights.rejected)}")
    }
    catch (error) {
      log($"WTOFFLINE user sights import failed: {error}")
    }
    log("WTOFFLINE starting original GUI against local profile")
    setLoginState(LOGIN_STATE.AUTHORIZED)
    loadScriptsAfterLoginOnce()
    let { initOptionsSteps } = require("%scripts/options/initOptions.nut")
    let { startPseudoThread } = require("%scripts/utils/pseudoThread.nut")
    let actions = clone initOptionsSteps
    actions.append(function() {
      let preferences = require("%scripts/offline/preferences.nut")
      preferences.suspendControlsSave()
      let offlineProfile = require("%scripts/offline/profile.nut")
      let profile = offlineProfile.getProfile()
      let { userName, userIdStr } = require("%scripts/user/profileStates.nut")
      userName.set(profile?.name ?? "离线玩家")
      userIdStr.set(profile?.userId ?? "1")
      require("chard").setProfileCountry(profile?.country ?? "country_usa")
      let countryState = require("%scripts/user/playerCountry.nut").profileCountrySq
      countryState.set(profile?.country ?? "country_usa")
      let crews = require("%scripts/slotbar/crewsList.nut")
      crews.clearCrewsList()
      setLoginState(LOGIN_STATE.AUTHORIZED | LOGIN_STATE.PROFILE_RECEIVED
        | LOGIN_STATE.CONFIGS_RECEIVED | LOGIN_STATE.MATCHING_CONNECTED | LOGIN_STATE.ONLINE_BINARIES_INITED)
      broadcastEvent("AuthorizeComplete")
      broadcastEvent("ProfileReceived")
      require("%scripts/slotbar/slotbarState.nut").initSelectedCrews(true)
      require("%scripts/user/userInfoStats.nut").getProfileInfo()
      require("%scripts/mainmenu/topMenuStates.nut").topMenuShopActive.set(false)
      setLoginState(LOGIN_STATE.LOGGED_IN)
      require("%scripts/slotbar/slotbarPresets.nut").initSlotbarPresets()
      set_show_attachables(true)
      require("%scripts/offline/decorations.nut").restoreDecals(profile?.decalLayouts ?? {})
      log($"WTOFFLINE restored lineup country={countryState.get()} selected={profile?.selectedUnit} slots={crews.getCrewsListByCountry(countryState.get()).len()}")
      try {
        preferences.restoreOptions()
        broadcastEvent("OfflineOptionsRestored")
      }
      catch (error) { log($"WTOFFLINE user option restore failed: {error}") }
      try { preferences.restoreControls() }
      catch (error) { log($"WTOFFLINE user control restore failed: {error}") }
      log($"WTOFFLINE local profile ready name={profile?.name} owned={(profile?.ownedUnits ?? []).len()}")
      if (get_arg_value_by_name("offlineAiAmmoProbe") != null) {
        let chooser = require("%scripts/offline/botammo.nut")
        foreach (name in ["us_t58", "us_m2a4", "us_m1a2_sep3_abrams"]) {
          try { chooser.choose(name, false) }
          catch (error) { log($"WTOFFLINE AI ammunition probe failed unit={name}: {error}") }
        }
      }
      if (require("%scripts/offline/profile.nut").isOwned("us_t58")) {
        let ammo = require("%scripts/weaponry/bulletsInfo.nut").getBulletsList("us_t58", 0, {needTexts = false})
        let unit = getAircraftByName("us_t58")
        let nativeMod = require("%scripts/offline/blkgetters.nut").get_modifications_blk()?.modifications?["155mm_us_hesh"]
        log($"WTOFFLINE ammo diagnostic choices={";".join(ammo.values)} unitModCount={unit.getModifications().len()} nativeGroup={nativeMod?.group}")
      }
      let offlineTestFlight = require("%scripts/offline/testflight.nut")
      require("%scripts/offline/chat.nut")
      require("%scripts/offline/researchnotifications.nut")
      log($"WTOFFLINE native test-flight adapter ready={typeof offlineTestFlight.start}")
      if (get_arg_value_by_name("offlineSettingsProbe") != null)
        setTimeout(15.0, @() require("%scripts/options/handlers/optionsWnd.nut").openOptionsWnd("offline"))
      if (get_arg_value_by_name("offlineBattleProbe") != null)
        setTimeout(15.0, @() require("%scripts/offline/battle.nut").start())
      if (get_arg_value_by_name("offlineInfantryProbe") != null)
        setTimeout(15.0, @() require("%scripts/offline/battle.nut").startInfantry("usa"))
      if (get_arg_value_by_name("offlineWw2InfantryProbe") != null)
        setTimeout(15.0, @() require("%scripts/offline/battle.nut").startInfantry("usa", "arcade", "ww2"))
      if (get_arg_value_by_name("offlineColdWarInfantryProbe") != null)
        setTimeout(15.0, @() require("%scripts/offline/battle.nut").startInfantry("usa", "arcade", "coldwar"))
      if (get_arg_value_by_name("offlineEventsProbe") != null)
        setTimeout(25.0, @() require("%gui/events/eventsHandler.nut").guiStartModalEvents())
      if (get_arg_value_by_name("offlineProfileProbe") != null)
        log($"WTOFFLINE local API read gold={offlineProfile.getProfile()?.gold}")
      let probeMission = get_arg_value_by_name("offlineProbeMission")
      if (probeMission != null)
        setTimeout(3.0, function() {
          let mission = get_meta_mission_info_by_name(probeMission)
          log($"WTOFFLINE mission probe selected={mission?.name} requested={probeMission}")
          if (mission?.name == null)
            return
          set_game_mode(GM_TRAINING)
          select_mission(mission, true)
          require("%scripts/missions/startMissionsList.nut").guiStartFlight()
        })
      else {
        offlineInitialHangar.generation++
        offlineInitialHangar.pending = true
        scheduleOfflineInitialHangar()
      }
    })
    startPseudoThread(actions, @() log("WTOFFLINE local profile startup failed; inspect the preceding script error"))
    return
  }
  startLoginProcess()
}

eventbus_subscribe("gui_start_startscreen", gui_start_startscreen)
eventbus_subscribe("WTOFFLINE.profileChanged", function(change) {
  if (["begin_battle", "begin_life", "record_action", "post_chat", "record_bot_action",
      "record_bot_actions", "record_squad_events", "record_air_crash", "qualify_bot_transition",
      "cancel_bot_transition", "advance_bot", "begin_support_control", "record_support_control",
      "record_nuclear_detonation", "set_bot_squad"].contains(change?.action))
    return
  let profile = require("%scripts/offline/profile.nut").getProfile()
  let { userName } = require("%scripts/user/profileStates.nut")
  userName.set(profile?.name ?? "离线玩家")
  if (["select_country", "select_unit", "reset_profile", "refresh"].indexof(change?.action) != null)
    require("chard").setProfileCountry(profile?.country ?? "country_usa")
  broadcastEvent("ProfileUpdated", {transactionType = -1})
  if (["select_country", "select_unit", "set_options", "grant_unit", "purchase_unit", "purchase_crew_slot", "select_lineup", "delete_lineup", "claim_store_item", "assign_crews", "reset_profile", "refresh"].indexof(change?.action) != null) {
    let crews = require("%scripts/slotbar/crewsList.nut")
    crews.invalidateCrewsList(true)
    crews.getCrewsList()
    require("%scripts/slotbar/slotbarPresets.nut").initSlotbarPresets()
    require("%scripts/slotbar/slotbarState.nut").initSelectedCrews(true)
    broadcastEvent("CountryChanged")
    broadcastEvent("CrewsListChanged")
  }
  updateGamercards()
})
eventbus_subscribe("gui_start_after_scripts_reload", function(_) {
  traceOfflineInitialHangar("reload-event")
  if (disableNetwork)
    scheduleOfflineInitialHangar()
  else if (isAuthorized.get() && !hasFullLoginState.get())
    loadHandler(WaitForLoginWnd)
})

function go_to_account_web_page(bqKey = "") {
  let urlBase = getCurCircuitOverride("accountWebPage",
    $"auto_login https://store.gaijin.net/user.php?skin_lang={getCurLangShortName()}")
  openUrl(urlBase, false, false, bqKey)
}

function needAutoStartBattle() {
  if (!isFirstChoiceShown.get()
      || !hasFeature("BattleAutoStart")
      || disableNetwork
      || stat_get_value_respawns(0, 1) > 0
      || !isProfileReceived.get()
      || !loadLocalAccountSettings("needAutoStartBattle", true))
    return false

  saveLocalAccountSettings("needAutoStartBattle", false)
  return true
}

let setHostCb = @() set_host_cb(null, sessionLobbyHostCb)

function firstMainMenuLoad() {
  let isAutoStart = needAutoStartBattle()
  local handler = isAutoStart
    ? loadHandler(AutoStartBattleHandler)
    : gui_start_mainmenu({ allowMainmenuActions = false })

  if (!handler)
    return

  updateContentPacks()

  handler.doWhenActive(@() broadcastEvent("FirstMainMenuLoaded"))
  handler.doWhenActive(@() tribunal.checkComplaintCounts())

  // Offline login has already loaded the account's controls or the native default.
  if (!disableNetwork) {
    if (!fetch_profile_inited_once()) {
      if (get_num_real_devices() == 0 && !is_android)
        setControlTypeByID("ct_mouse")
      else if (isPlatformShieldTv())
        setControlTypeByID("ct_xinput")
      else if (!is_steam_deck)
        handler.doWhenActive(function() { gui_start_controls_type_choice() })
    }
    else if (!fetch_devices_inited_once() && !is_steam_deck)
      handler.doWhenActive(function() { gui_start_controls_type_choice() })
  }

  if (showConsoleButtons.get()) {
    if (isProfileReceived.get() && GampadCursorControlsSplash.shouldDisplay())
      handler.doWhenActive(@() GampadCursorControlsSplash.open())
  }

  let curTime = get_charserver_time_sec()
  let verificationSeenDate = loadLocalAccountSettings(EMAIL_VERIFICATION_SEEN_DATE_SETTING_PATH, 0)
  let skipPopups = getFromSettingsBlk("debug/skipPopups", false)
  if (
    !haveAnyPlayerTag(["email_verified", "guestlogin", "steam", "xbone", "ps4"])
    && isNewbieInited() && !isMeNewbie()
    && !is_console
    && !is_gdk
    && curTime - verificationSeenDate > EMAIL_VERIFICATION_INTERVAL_SEC
    && !skipPopups
  )
    handler.doWhenActive(function () {
      saveLocalAccountSettings(EMAIL_VERIFICATION_SEEN_DATE_SETTING_PATH, curTime)
      this.msgBox(
      "email_not_verified_msg_box",
      loc("mainmenu/email_not_verified"),
      [
        ["later", function() {} ],
        ["verify", function() { go_to_account_web_page("email_verification_popup") }]
      ],
      "later", { cancel_fn = function() {} }
    ) })

  if (hasFeature("CheckTwoStepAuth") && !havePlayerTag("2step") && !skipPopups)
    handler.doWhenActive(function () {
      addPopup(
        loc("mainmenu/two_step_popup_header"),
        loc("mainmenu/two_step_popup_text"),
        null,
        [{
          id = "acitvate"
          text = loc("msgbox/btn_activate")
          func = function() { go_to_account_web_page("2step_auth_popup") }
        }]
      )
    })

  setHostCb()

  updateGamercards()
  showBannedStatusMsgBox()

  if (isAutoStart)
    handler.doWhenActiveOnce("startBattle")
  else
    onMainMenuReturnActions.get()?.onMainMenuReturn(handler, true)
}


function loadMainMenuDefer() {
  handlersManager.markfullReloadOnSwitchScene()
  handlersManager.animatedSwitchScene(firstMainMenuLoad)
}

addListenersWithoutEnv({
  LoginComplete = @(_) deferOnce(loadMainMenuDefer)
})


if (isLoggedIn.get())
  setHostCb()

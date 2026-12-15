from "%scripts/baseGuiHandlerWT.nut" import BaseGuiHandlerWT
from "%scripts/baseGuiHandlerManagerWT.nut" import loadHandler
from "%scripts/sqDagui/framework/gui_handlers.nut" import register_gui_handler
from "%scripts/sqDagui/framework/handlerType.nut" import handlerType

let settings = require("%scripts/offline/settings.nut")
let modManager = require("%scripts/offline/modmanager.nut")
let shop = require("%scripts/offline/shop.nut")

let OfflineOptionsWindow = class (BaseGuiHandlerWT) {
  wndType = handlerType.MODAL
  sceneTplName = "%gui/offline/optionswindow.tpl"

  page = null
  title = ""
  modList = null
  modBusy = false
  isFillingSettings = false

  getSceneTplView = @() { title = this.title, isSettings = this.page == "settings" }

  function initScreen() {
    if (this.page == "settings")
      settings.fill(this)
    else
      modManager.fill(this)
  }

  onModRefresh = @() modManager.refresh(this)
  onModToggle = @(obj) modManager.toggle(this, obj.modId)
  onModTutorial = @() modManager.tutorial()

  onOfflineOptions = @() settings.saveOptions(this)
  onOfflineMatchmaking = @() settings.saveMatchmaking(this)
  onOfflineDisableAiSpaa = @() settings.saveDisableAiSpaa(this)
  onOfflineRewardMultiplier = @() settings.updateRewardMultiplier(this)
  onOfflineSaveRewardMultiplier = @() settings.saveRewardMultiplier(this)
  onOfflineAirDifficulty = @() settings.updateAirDifficulty(this)
  onOfflineSaveAirDifficulty = @() settings.saveAirDifficulty(this)
  onOfflineGroundDifficulty = @() settings.updateGroundDifficulty(this)
  onOfflineSaveGroundDifficulty = @() settings.saveGroundDifficulty(this)
  onOfflineSave = @() settings.saveProfile(this)
  onOfflineReset = @() settings.resetProfile(this)
  onOfflineGrantUnit = @() settings.grantUnit(this)
  onOfflineSilver = @() shop.open("warpoints", this)
  onOfflineStore = @() shop.open("bonuses", this)
  onOfflineSubmarineTrials = @() require("%scripts/offline/submarineTrials.nut").open()
}

register_gui_handler("OfflineOptionsWindow", OfflineOptionsWindow)

return { open = @(page, title) loadHandler(OfflineOptionsWindow, { page, title }) }

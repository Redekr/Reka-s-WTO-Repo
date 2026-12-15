from "dagor.random" import rnd
from "dagor.time" import get_time_msec
from "dagor.workcycle" import setTimeout, clearTimer
from "math" import clamp
from "string" import format
from "%appGlobals/login/loginState.nut" import isAuthorized
from "%scripts/baseGuiHandlerWT.nut" import BaseGuiHandlerWT
from "%scripts/baseGuiHandlerManagerWT.nut" import loadHandler
from "%scripts/dagui_library.nut" import *
from "%scripts/options/countryFlagsPreset.nut" import getCountryIcon
from "%scripts/offline/matchPreferences.nut" import getRegionLabel
from "%scripts/shop/shopCountriesList.nut" import shopCountriesList
from "%scripts/sqDagui/framework/gui_handlers.nut" import register_gui_handler
from "%scripts/sqDagui/framework/handlerType.nut" import handlerType
from "%sqStdLibs/helpers/subscriptions.nut" import broadcastEvent
from "%globalScripts/unitTypeConsts.nut" import ES_UNIT_TYPE_AIRCRAFT, ES_UNIT_TYPE_TANK, ES_UNIT_TYPE_SHIP
from "%sqStdLibs/helpers/handyman.nut" import handyman

let waitRanges = {auto = [0, 10], SA = [30, 120], EU = [10, 90], US = [10, 90], RU = [10, 90]}
let queueRanges = {SA = [28, 84], EU = [40, 120], US = [32, 108], RU = [36, 116]}
let unitTypes = require("%scripts/unit/unitTypesList.nut")
let queueUnitTypes = {army = ES_UNIT_TYPE_TANK, aviation = ES_UNIT_TYPE_AIRCRAFT, fleet = ES_UNIT_TYPE_SHIP}
let randomIn = @(range) range[0] + rnd() % (range[1] - range[0] + 1)

function queueSummary(mode, region, unitRank) {
  let sampled = randomIn(queueRanges[region])
  let total = mode.group == "fleet" ? max(20, sampled * 2 / 3) : sampled
  let rank = clamp(unitRank, 1, 8)
  let nations = shopCountriesList
  let counts = array(8).map(@(_) array(nations.len(), 0))
  for (local i = 0; i < total; i++) {
    let tier = i % 4 == 0 ? randomIn([1, 8]) : clamp(rank + randomIn([-1, 1]), 1, 8)
    counts[tier - 1][rnd() % nations.len()]++
  }
  let rows = [{rowParam = "queueTableIconRow", columns = [{text = "#sm_era"}].extend(
    nations.map(@(country) {image = getCountryIcon(country)}))}]
  foreach (i, row in counts)
    rows.append({rowParam = "queueTableRow", isEven = (i + 1) % 2 == 0,
      columns = [{text = get_roman_numeral(i + 1)}].extend(row.map(@(count) {text = count.tostring()}))})
  return {total, rows}
}

let OfflineMatchQueue = class (BaseGuiHandlerWT) {
  wndType = handlerType.CUSTOM
  sceneBlkName = "%gui/queue/queueTable.blk"

  request = null
  onMatchFound = null
  serverStats = null
  startedAt = 0
  finishTimer = null

  isWaiting = @() this.request != null

  function initScreen() {
    this.scene.findObject("queue_table_timer").setUserData(this)
  }

  function replaceMarkup(objId, tpl, view) {
    let obj = this.scene.findObject(objId)
    let markup = handyman.renderCached(tpl, view)
    this.guiScene.replaceContentFromText(obj, markup, markup.len(), this)
  }

  function enqueue(request, mode, rank, br, eligibleServers, onMatchFound) {
    let {matchRegion, matchServer} = request
    let wait = randomIn(waitRanges[matchRegion])
    let stats = eligibleServers.map(@(server) queueSummary(mode, server, rank))
    let total = stats[eligibleServers.indexof(matchServer)].total
    this.request = request
    this.onMatchFound = onMatchFound
    this.serverStats = stats
    this.startedAt = get_time_msec()
    this.scene.findObject("available_countries").show(false)
    this.scene.findObject("queue_players_total").setValue(
      $"{loc("multiplayer/playersInQueue")}{loc("ui/colon")}{total}")
    this.scene.findObject("battle_rating_label").setValue(br > 0 ? loc("shop/battle_rating") : "")
    this.scene.findObject("battle_rating").setValue(br > 0 ? format("%.1f", br) : "")
    this.replaceMarkup("queue_wait_icon_block", "%gui/queue/queueWaitingIcon.tpl", {
      icons = [{unittag = unitTypes.getByEsUnitType(queueUnitTypes[mode.group]).tag, rotation = rnd() % 360}]
    })
    this.scene.findObject("queue_tip").setValue(1 << queueUnitTypes[mode.group])
    let tabs = [{tabName = "#multiplayer/currentWaitTime"}].extend(
      eligibleServers.map(@(server) {tabName = getRegionLabel(server)}))
    this.replaceMarkup("ia_table_clusters_list", "%gui/frameHeaderTabs.tpl", {tabs})
    this.scene.findObject("ia_table_clusters_list").setValue(0)
    this.onClustersTabChange()
    this.onUpdate(null, 0)
    this.finishTimer = this.complete.bindenv(this)
    setTimeout(max(0.01, wait.tofloat()), this.finishTimer)
    broadcastEvent("RequestToggleVisibility", {target = this.scene, visible = true})
    let serverList = ",".join(eligibleServers)
    log($"WTOFFLINE queue entered region={matchRegion} server={matchServer} eligible={serverList} delay={wait}s waiting={total}")
  }

  function onClustersTabChange() {
    if (!this.isWaiting())
      return
    let index = (this.scene.findObject("ia_table_clusters_list").getValue() ?? 0) - 1
    let stats = index >= 0 ? this.serverStats?[index] : null
    if (stats != null)
      this.replaceMarkup("ia_tooltip_table", "%gui/queue/queueTableByCountries.tpl", {rows = stats.rows})
    this.scene.findObject("waiting_time").show(stats == null)
    this.scene.findObject("ia_tooltip_table").show(stats != null)
  }

  function onUpdate(_obj, _dt) {
    if (!this.isValid() || !this.isWaiting())
      return
    let elapsed = max(0, (get_time_msec() - this.startedAt) / 1000)
    this.scene.findObject("msgText").setValue(format("%d:%02d", elapsed / 60, elapsed % 60))
  }

  function complete() {
    if (!this.isValid() || !this.isWaiting())
      return
    this.finishTimer = null
    this.stop(isAuthorized.get())
  }

  function clearQueue() {
    this.request = null
    this.onMatchFound = null
    this.serverStats = null
    if (this.finishTimer == null)
      return
    clearTimer(this.finishTimer)
    this.finishTimer = null
  }

  function stop(matched = false) {
    if (!this.isWaiting())
      return false
    let request = this.request
    let callback = this.onMatchFound
    this.clearQueue()
    if (this.isValid())
      broadcastEvent("RequestToggleVisibility", {target = this.scene, visible = false})
    if (!matched)
      log("WTOFFLINE queue cancelled")
    callback(matched ? request : null)
    return true
  }

  function onSceneDetach() {
    this.clearQueue()
    base.onSceneDetach()
  }

  onDestroy = @() this.clearQueue()
}
register_gui_handler("OfflineMatchQueue", OfflineMatchQueue)

return { create = @(scene) loadHandler(OfflineMatchQueue, {scene}) }

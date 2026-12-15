import "DataBlock" as DataBlock
from "%globalScripts/logs.nut" import log
from "%scripts/offline/titles.nut" import appendOfflineTitleUnlocks
from "%scripts/offline/medals.nut" import restoreNativeMedals

let nativeGetters = require("blkGetters")
let enabled = nativeGetters.get_settings_blk()?.debug.disableNetwork ?? false
let getters = {}.__update(nativeGetters)
let cache = {}
let modRegistry = require("%scripts/offline/modregistry.nut")
let paths = {
  get_wpcost_blk = "config/wpcost.blk"
  get_shop_blk = "config/shop.blk"
  get_warpoints_blk = "config/warpoints.blk"
  get_unittags_blk = "config/unittags.blk"
  get_modifications_blk = "config/modifications.blk"
  get_ranks_blk = "config/rank.blk"
  get_skills_blk = "config/crew_skills.blk"
  get_unlocks_blk = "config/unlocks.blk"
  get_skins_blk = "config/skins.blk"
  get_bots_blk = "config/bots.blk"
  get_game_settings_blk = "config/game_settings.blk"
  get_clan_rewards_blk = "config/clan_rewards.blk"
  get_attachable_blk = "config/attachable.blk"
}

function moveIs2EventVehicle(shop) {
  let army = shop?.country_ussr?.army
  if (army == null)
    return
  local originalGroup = null
  local eventRange = null
  for (local i = 0; i < army.blockCount(); i++) {
    let range = army.getBlock(i)
    if (range?.ussr_is_2_1944_group?.ussr_is_2_1944_321 != null)
      originalGroup = range.ussr_is_2_1944_group
    if (range?.ussr_rbt_5 != null)
      eventRange = range
  }
  if (originalGroup == null || eventRange == null)
    return
  if (eventRange?.ussr_is_2_1944_321 == null)
    eventRange.addBlock("ussr_is_2_1944_321").setFrom(originalGroup.ussr_is_2_1944_321)
  originalGroup.removeBlock("ussr_is_2_1944_321")
}

function finalizeShopResearchLinks(block) {
  let predecessor = block?.futureReqAir
  if (typeof predecessor == "string" && predecessor != "")
    block.reqAir = predecessor
  if (predecessor != null)
    block.removeParam("futureReqAir")
  if (block?.futureReqAirDesc != null)
    block.removeParam("futureReqAirDesc")
  for (local i = 0; i < block.blockCount(); i++)
    finalizeShopResearchLinks(block.getBlock(i))
}

// F-16A B61 offline overlay helpers.
// Keep these functions at top level.  The original 1.0.0 patch accidentally
// replaced the tail of finalizeShopResearchLinks and nested them, which broke
// this script at parse time and produced a black screen on startup.
function addF16aCloneWeapon(weapons, name, source, removeReq) {
  // DataBlock string indexing throws when the key is absent; the row is normally
  // absent (that is what this helper adds), so use optional indexing.
  if (weapons == null || source == null || weapons?[name] != null)
    return null
  let row = weapons.addBlock(name)
  row.setFrom(source)
  if (removeReq && row?["reqModification"] != null)
    row.removeParam("reqModification")
  return row
}

// WOP's custom-loadout editor filters native WeaponPreset rows through
// offlineMods.customSlotAvailable(unit, slot, preset).  That helper reads
// wpcost weapons.custom_presets; the native slot 5 B61 presets added by the
// ACES patch have no matching wpcost entry, so the custom editor hides them.
// Add a slot 5 entry with the three B61 components (the UI then exposes them
// alongside the existing slot 1 custom presets).
function addF16aB61CustomPresets(weapons) {
  if (weapons == null)
    return
  local customPresets = weapons?["custom_presets"]
  if (customPresets == null)
    customPresets = weapons.addBlock("custom_presets")
  // Find an existing custom slot with index 5, if any.
  local slot = null
  for (local i = 0; i < customPresets.blockCount(); i++) {
    let candidate = customPresets.getBlock(i)
    if ((candidate?["index"] ?? -1) == 5) {
      slot = candidate
      break
    }
  }
  if (slot == null) {
    slot = customPresets.addBlock("slot")
    slot["index"] = 5
  }
  let components = [
    ["b61_5kt", "bombguns_us_b61_5kt"],
    ["b61_30kt", "bombguns_us_b61_30kt"],
    ["b61_400kt", "bombguns_us_b61_400kt"]
  ]
  foreach (entry in components) {
    if (slot?[entry[0]] != null)
      continue
    let preset = slot.addBlock(entry[0])
    preset[entry[1]] = 1
  }
}

function addF16aB61Loadouts(blk) {
  let donor = blk?["f_16a_block_15_adf_killstreak"]
  let donorWeapons = donor?.weapons
  if (donorWeapons == null)
    return
  let row5 = donorWeapons?["f_16a_block_15_adf_killstreak_b61_5kt_nt"]
  let row30 = donorWeapons?["f_16a_block_15_adf_killstreak_b61_30kt_nt"]
  if (row5 == null || row30 == null)
    return
  let visibleAdf = blk?["f_16a_block_15_adf"]
  // Squirrel `let` bindings are immutable; aim9Source is reassigned below, so
  // it must be declared with `local` (1.0.1 used let and failed to compile).
  local aim9Source = visibleAdf?.weapons?["rocketguns_us_aim9l_sidewinder_default"]
  if (aim9Source == null)
    aim9Source = donorWeapons?["rocketguns_us_aim9l_sidewinder_default"]
  let targetNames = ["f_16a_block_15_adf", "f_16a_block_15_adf_italy", "f_16a_block_20_mlu"]
  foreach (unitName in targetNames) {
    let unit = blk?[unitName]
    let weapons = unit?.weapons
    if (weapons == null)
      continue
    addF16aCloneWeapon(weapons, "bombguns_us_b61_5kt", donorWeapons?["bombguns_us_b61_5kt"], true)
    addF16aCloneWeapon(weapons, "bombguns_us_b61_30kt", donorWeapons?["bombguns_us_b61_30kt"], true)
    let component400 = addF16aCloneWeapon(weapons, "bombguns_us_b61_400kt", donorWeapons?["bombguns_us_b61_30kt"], true)
    if (component400 != null) {
      component400.totalNuclearYield = 400.0
      component400.weaponDamage = 16000000
    }
    addF16aCloneWeapon(weapons, "rocketguns_us_aim9l_sidewinder_default", aim9Source, true)
    addF16aCloneWeapon(weapons, "f_16a_b61_5kt_nt", row5, true)
    addF16aCloneWeapon(weapons, "f_16a_b61_30kt_nt", row30, true)
    let row400 = addF16aCloneWeapon(weapons, "f_16a_b61_400kt_nt", row30, true)
    if (row400 != null) {
      row400.totalNuclearYield = 400.0
      row400.weaponDamage = 16000000
      let sum = row400?.sum_weapons
      if (sum != null) {
        if (sum?["bombguns_us_b61_30kt"] != null)
          sum.removeParam("bombguns_us_b61_30kt")
        sum["bombguns_us_b61_400kt"] = 1
      }
    }
    addF16aB61CustomPresets(weapons)
  }
}

// ---------- Nuclear loadouts: F-16CM / F-16CM PoBIT (B61) and F-105D / F-111F (B28) ----------
function addNukeCustomPresetSlot(weapons, slotIndex, key, component) {
  if (weapons == null)
    return
  local customPresets = weapons?["custom_presets"]
  if (customPresets == null)
    customPresets = weapons.addBlock("custom_presets")
  local slot = null
  for (local i = 0; i < customPresets.blockCount(); i++) {
    let candidate = customPresets.getBlock(i)
    if ((candidate?["index"] ?? -1) == slotIndex) {
      slot = candidate
      break
    }
  }
  if (slot == null) {
    slot = customPresets.addBlock("slot")
    slot["index"] = slotIndex
  }
  if (slot?[key] == null) {
    let preset = slot.addBlock(key)
    preset[component] = 1
  }
}

function addNukeB61Row(weapons, name, source, nukeYield, damage, componentName, is400) {
  let row = addF16aCloneWeapon(weapons, name, source, true)
  if (row == null)
    return
  row.totalNuclearYield = nukeYield
  row.weaponDamage = damage
  let sum = row?.sum_weapons
  if (sum != null && is400) {
    if (sum?["bombguns_us_b61_30kt"] != null)
        sum.removeParam("bombguns_us_b61_30kt")
    sum[componentName] = 1
  }
}

function addNukeB28Row(weapons, name, source) {
  let row = addF16aCloneWeapon(weapons, name, source, true)
  if (row == null)
    return
  row.image = "!#ui/gameuiskin#bomb_big_01.avif"
  row.weaponDamage = 58000000
  row.totalNuclearYield = 1450.0
  row.totalBombRocketMass = 1053
  row.totalBombCount = 1
  row.weaponmask = 10
  let sum = row?.sum_weapons
  if (sum != null) {
    if (sum?["bombguns_us_b61_5kt"] != null)
      sum.removeParam("bombguns_us_b61_5kt")
    sum["bombguns_us_b28"] = 1
  }
}

function addNuclearLoadouts4(blk) {
  let donor = blk?["f_105d_killstreak"]?.weapons
  if (donor == null)
    return
  let donorC5 = donor?["bombguns_us_b61_5kt"]
  let donorC30 = donor?["bombguns_us_b61_30kt"]
  let donorR5 = donor?["f_105d_killstreak_b61_5kt_nt"]
  let donorR30 = donor?["f_105d_killstreak_b61_30kt_nt"]
  if (donorC5 == null || donorC30 == null || donorR5 == null || donorR30 == null)
    return
  foreach (unitName in ["f_16c_block_50", "f_16c_block_52_aesa"]) {
    let weapons = blk?[unitName]?.weapons
    if (weapons == null)
      continue
    addF16aCloneWeapon(weapons, "bombguns_us_b61_5kt", donorC5, true)
    addF16aCloneWeapon(weapons, "bombguns_us_b61_30kt", donorC30, true)
    let c400 = addF16aCloneWeapon(weapons, "bombguns_us_b61_400kt", donorC30, true)
    if (c400 != null) {
      c400.totalNuclearYield = 400.0
      c400.weaponDamage = 16000000
    }
    addNukeB61Row(weapons, unitName + "_b61_5kt_nt", donorR5, 5.0, 200000, "bombguns_us_b61_5kt", false)
    addNukeB61Row(weapons, unitName + "_b61_30kt_nt", donorR30, 30.0, 1200000, "bombguns_us_b61_30kt", false)
    addNukeB61Row(weapons, unitName + "_b61_400kt_nt", donorR30, 400.0, 16000000, "bombguns_us_b61_400kt", true)
    addF16aB61CustomPresets(weapons)
  }
  let f105Weapons = blk?["f-105d"]?.weapons
  if (f105Weapons == null)
    return
  let cB28 = addF16aCloneWeapon(f105Weapons, "bombguns_us_b28", donorC5, true)
  if (cB28 != null) {
    cB28.totalBombRocketMass = 1053
    cB28.totalBombCount = 1
    cB28.totalNuclearYield = 1450.0
    cB28.weaponDamage = 58000000
    cB28.weaponmask = 8
  }
  foreach (unitName in ["f-105d", "f_111f"]) {
    let weapons = blk?[unitName]?.weapons
    if (weapons == null)
      continue
    if (unitName == "f_111f" && cB28 != null)
      addF16aCloneWeapon(weapons, "bombguns_us_b28", f105Weapons?["bombguns_us_b28"], true)
    addNukeB28Row(weapons, unitName.replace("-", "_") + "_b28_nt", donorR5)
    addNukeCustomPresetSlot(weapons, 3, "b28", "bombguns_us_b28")
  }
}

function loadLocal(name, path) {
  if (path in cache)
    return cache[path]
  local blk = nativeGetters[name]()
  if (blk == null)
    blk = DataBlock()
  let loaded = blk.tryLoad(path, true)
  log($"WTOFFLINE configuration {path} loaded={loaded} blocks={blk.blockCount()}")
  if (name == "get_shop_blk") {
    moveIs2EventVehicle(blk)
    finalizeShopResearchLinks(blk)
  }
  modRegistry.overlay(name, blk)
  if (name == "get_wpcost_blk")
    addF16aB61Loadouts(blk)
    addNuclearLoadouts4(blk)
  if (name == "get_unlocks_blk") {
    appendOfflineTitleUnlocks(blk)
    restoreNativeMedals(blk)
  }
  if (name == "get_game_settings_blk") {
    let localTankSight = DataBlock()
    localTankSight.condition = ""
    blk.addBlock("features").addBlock("enableCustomTankSights").setFrom(localTankSight)
  }
  cache[path] <- blk
  return blk
}

if (enabled)
  foreach (name, path in paths)
    if (name in getters)
      getters[name] = @() loadLocal(name, path)

if (enabled) {
  let communityDecals = require("%scripts/offline/communityDecals.nut")
  getters.get_decals_blk = function(out) {
    if (!("config/decals.blk" in cache)) {
      let source = DataBlock()
      if (!source.tryLoad("config/decals.blk", true))
        nativeGetters.get_decals_blk(source)
      let textures = DataBlock()
      if (textures.tryLoad("dldata/downloadable_decals.blk", true))
        for (local i = 0; i < source.blockCount(); i++) {
          let definition = source.getBlock(i)
          let entry = textures?[definition.getBlockName()]
          if (entry == null)
            continue
          foreach (key in ["hdr0", "lod0", "hdr1", "lod1", "aspect_ratio"])
            if (definition?[key] == null && entry?[key] != null)
              definition[key] = entry[key]
        }
      communityDecals.registerCommunityDecalNames()
      cache["config/decals.blk"] <- source
    }
    out.setFrom(cache["config/decals.blk"])
  }
}

return freeze(getters)

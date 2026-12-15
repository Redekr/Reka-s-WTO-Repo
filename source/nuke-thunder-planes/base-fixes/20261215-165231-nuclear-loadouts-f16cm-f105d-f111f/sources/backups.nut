let profile = require("%scripts/offline/profile.nut")
let remaining = @() profile.getProfile()?.dailyFreeBackups.balance ?? 0
let navalModes = ["offline_fleet_arcade", "offline_fleet_realistic"]
let isFreeNavalReserve = @(unit, mode) navalModes.contains(mode?.id) && profile.isNavalReserve(unit)

function navalAircraftAllowed(unit, mode) {
  if (!navalModes.contains(mode?.id) || profile.getUnitGroup(unit) != "aviation")
    return true
  let ratingStep = @(name) ((profile.getUnitRating(name, mode.difficulty, "fleet") - 1.0) * 3.0 + 0.5).tointeger()
  local highestShip = -2
  foreach (name in mode.lineup)
    if (["boats", "ships"].contains(profile.getUnitGroup(name))) {
      let step = ratingStep(name)
      if (step > highestShip)
        highestShip = step
    }
  return ratingStep(unit) <= highestShip + 1
}

function useCount(unit) {
  local count = 0
  foreach (life in profile.getProfile()?.activeBattle.lives ?? [])
    if (life.unit == unit && !(life?.resumedSupport ?? false))
      count++
  return count
}
function requiresSpare(unit) {
  let active = profile.getProfile()?.activeBattle
  return unit != null && unit != "" && active != null && !(active?.deploymentPending ?? true)
    && active?.modeRules.infantryUnits == null && active?.customRoom == null
    && !(active?.modeRules.nuclearEscalation ?? false)
    && !isFreeNavalReserve(unit, active.modeRules) && useCount(unit) == 1
}
function eligible(unit) {
  let saved = profile.getProfile()
  let active = saved?.activeBattle
  let mode = active?.modeRules
  if (active == null || mode == null || (active?.deploymentPending ?? true)
      || mode?.infantryUnits != null || active?.customRoom != null
      || active?.nuclearDetonation != null || !profile.isOwned(unit)
      || !(mode?.lineup ?? []).contains(unit) || useCount(unit) != 1
      || mode.id == "offline_aviation_realistic" || isFreeNavalReserve(unit, mode)
      || !navalAircraftAllowed(unit, mode))
    return false
  let physical = active.lives.filter(@(life) !(life?.resumedSupport ?? false))
  if (!navalModes.contains(mode.id) && mode.maxLives > 0 && physical.len() >= mode.maxLives)
    return false
  if (mode.group == "fleet") {
    let air = profile.getUnitGroup(unit) == "aviation"
    if (physical.filter(@(life) (profile.getUnitGroup(life.unit) == "aviation") == air).len() >= (air ? 2 : 3))
      return false
  }
  if (remaining() > 0)
    return true
  let nativeUnit = require("%scripts/dagui_library.nut").getAircraftByName(unit)
  return nativeUnit != null && require("%scripts/offline/inventoryItems.nut").hasSpareForUnit(nativeUnit)
}
return {remaining, useCount, requiresSpare, eligible, isFreeNavalReserve, navalAircraftAllowed}

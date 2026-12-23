// Naval EC: track native port ownership and choose a reinforcement port.
// The game-side EventZoneCaptured bridge publishes ownership changes. Initial
// owners mirror the original port_moresby mission (native army 1: 02/05/06,
// native army 2: 01/03/04). If the mission never emits an ownership event,
// those initial values remain the documented fallback.
from "%globalScripts/logs.nut" import log

local battleId = null
let control = {}
// X/Z of the native `port_0N` mission areas (level coordinates).
let portPosition = {
  port_01 = [2885.21, -8255.83]
  port_02 = [-20078.7, -3370.37]
  port_03 = [8503.23, -13051.6]
  port_04 = [12739.7, -18631.2]
  port_05 = [-11633.2, -1622.88]
  port_06 = [-7292.62, -7883.74]
}
let initialOwner = {
  port_01 = 2, port_02 = 1, port_03 = 2,
  port_04 = 2, port_05 = 1, port_06 = 1
}

function reset(active) {
  let id = active?.id
  if (id == battleId)
    return
  battleId = id
  control.clear()
}

function note(area, army) {
  if (!(area in portPosition))
    return
  let active = require("%scripts/offline/profile.nut").getProfile()?.activeBattle
  reset(active)
  control[area] <- army
  log($"WTOFFLINE NavalEC port owner area={area} army={army}")
}

function nearestPort(origin, accept) {
  local best = ""
  local bestDistance = 1.0e30
  foreach (name, position in portPosition) {
    if (!accept(name))
      continue
    let dx = position[0] - origin[0]
    let dz = position[1] - origin[1]
    let distance = dx * dx + dz * dz
    if (distance < bestDistance) {
      bestDistance = distance
      best = name
    }
  }
  return best
}

function homePort(bot) {
  let tm = bot?.spawnTm
  let origin = tm != null && tm.len() > 3 ? tm[3] : null
  if (origin == null || origin.len() < 3)
    return ""
  return nearestPort([origin[0], origin[2]], @(area) true)
}

// Native EC has water routes for every ordered pair of ports. Using them keeps
// ships on navigable water better than ordering them to a land/sea grid cell.
function routeName(bot, target) {
  if (target == null || !target.startswith("port_"))
    return ""
  let home = homePort(bot)
  if (home == "" || home == target)
    return ""
  return $"port_way_{home.slice(-2)}_{target.slice(-2)}"
}

function owner(area) {
  return control?[area] ?? initialOwner?[area] ?? 0
}

// The backend keeps bot.army local-first and stores the reserved berth in
// spawnTm. Target the nearest enemy-held native port, then a neutral port, then
// any non-own port; `battle_center` is the final compatibility fallback.
function reinforcementTarget(active, bot) {
  reset(active)
  if (!(active?.modeRules.navalEC ?? false))
    return "battle_center"
  let physical = bot.army == 1 ? (active?.modeRules.navalECArmy ?? 1) : 3 - (active?.modeRules.navalECArmy ?? 1)
  let enemy = 3 - physical
  let tm = bot?.spawnTm
  let origin = tm != null && tm.len() > 3 ? tm[3] : null
  if (origin == null || origin.len() < 3)
    return "battle_center"
  let position = [origin[0], origin[2]]
  local target = nearestPort(position, @(area) owner(area) == enemy)
  if (target == "")
    target = nearestPort(position, @(area) owner(area) == 0)
  if (target == "")
    target = nearestPort(position, @(area) owner(area) != physical)
  if (target == "")
    target = nearestPort(position, @(area) initialOwner?[area] == enemy)
  return target == "" ? "battle_center" : target
}

return {note, reinforcementTarget, owner, initialOwner, portPosition, homePort, routeName}

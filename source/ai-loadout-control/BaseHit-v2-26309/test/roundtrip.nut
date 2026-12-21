let actions=[]
let handlers = {}
let eventbus_subscribe = @(name, cb) handlers[name] <- cb
let fire = @(name) handlers[name](null)
let format = require("string").format
let fabs = require("math").fabs
let bombingWatches = {}, pendingBombing = {}, airBombingLoadouts = {}, airBombingLives = {}, bombingScoreRemainders = {}
let unitGroup = @(_) "aviation"
let battleId = "session"
let profile = {getProfile=@() {activeBattle={id=battleId,useActionRewards=true}}, applyCommand=function(_, action, cb){ actions.append(action) }}
let eidNumber = @(x) x
let isActive = @() true
let isStandardAirMode = @(_) true
let airBombingEconomy = @(...) null
let airTickets = {baseRule=@(...) 1}
local tickets = 0
function debitAirObjective(...) {tickets++}
let log = @(_) null
let rowTest = {isLocal=true,eid=0x12345,actorName="player",team=1,aircraftName="j_16"}
let entityRow = @(_) rowTest
let sourceLife = @(...) 0
let clamp = @(x,low,high) x < low ? low : x > high ? high : x
let EXP_EVENT_DAMAGE_ZONE=1, EXP_EVENT_DESTROY_ZONE=2
let countersFor = @(_) {scoreForExpEvents={}}
let addCounter = @(...) null
let get_mission_time = @() 1.0
let eventbus_send = @(...) null
let max = @(x,y) x>y ? x : y
local objectiveSerial=0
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

watchNativeBombing(rowTest)
watchNativeBombing(rowTest)
function begin() {actions.clear(); tickets=0}
function verify(v) {
  fire("WTOFFLINE_BH2_commit_00012345")
  flushNativeBombing(true)
  flushNativeBombing(true)
  assert(actions.len()==1)
  assert(fabs(actions[0].nativeZoneDamageFraction-fabs(v))<0.000001)
  assert(actions[0].kind==(v<0 ? "destroy_zone":"damage_zone"))
  assert(tickets==(v<0 ? 1:0))
  assert(fabs(actions[0].score-(fabs(v)*450+tickets*100))<=1.0)
}
begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
verify(0.21812500000000001)
begin()
fire("WTOFFLINE_BH2_0_3")
fire("WTOFFLINE_BH2_1_15")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_12")
fire("WTOFFLINE_BH2_4_4")
fire("WTOFFLINE_BH2_5_1")
fire("WTOFFLINE_BH2_6_2")
fire("WTOFFLINE_BH2_7_3")
fire("WTOFFLINE_BH2_commit_00012345")
verify(0.34915827099420849)
begin()
fire("WTOFFLINE_BH2_0_0")
fire("WTOFFLINE_BH2_1_12")
fire("WTOFFLINE_BH2_2_14")
fire("WTOFFLINE_BH2_3_6")
fire("WTOFFLINE_BH2_4_15")
fire("WTOFFLINE_BH2_5_8")
fire("WTOFFLINE_BH2_6_0")
fire("WTOFFLINE_BH2_7_2")
fire("WTOFFLINE_BH2_commit_00012345")
verify(0.094)
begin()
fire("WTOFFLINE_BH2_0_0")
fire("WTOFFLINE_BH2_1_0")
fire("WTOFFLINE_BH2_2_1")
fire("WTOFFLINE_BH2_3_14")
fire("WTOFFLINE_BH2_4_5")
fire("WTOFFLINE_BH2_5_15")
fire("WTOFFLINE_BH2_6_5")
fire("WTOFFLINE_BH2_7_1")
fire("WTOFFLINE_BH2_commit_00012345")
verify(1)
begin()
fire("WTOFFLINE_BH2_0_0")
fire("WTOFFLINE_BH2_1_8")
fire("WTOFFLINE_BH2_2_3")
fire("WTOFFLINE_BH2_3_12")
fire("WTOFFLINE_BH2_4_9")
fire("WTOFFLINE_BH2_5_12")
fire("WTOFFLINE_BH2_6_9")
fire("WTOFFLINE_BH2_7_10")
fire("WTOFFLINE_BH2_commit_00012345")
verify(-0.29999999999999999)
begin()
fire("WTOFFLINE_BH2_0_0")
fire("WTOFFLINE_BH2_1_0")
fire("WTOFFLINE_BH2_2_1")
fire("WTOFFLINE_BH2_3_14")
fire("WTOFFLINE_BH2_4_5")
fire("WTOFFLINE_BH2_5_15")
fire("WTOFFLINE_BH2_6_13")
fire("WTOFFLINE_BH2_7_9")
fire("WTOFFLINE_BH2_commit_00012345")
verify(-1)

begin()
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_7_5")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

begin()
fire("WTOFFLINE_BH2_0_4")
fire("WTOFFLINE_BH2_1_1")
fire("WTOFFLINE_BH2_2_5")
fire("WTOFFLINE_BH2_3_13")
fire("WTOFFLINE_BH2_4_12")
fire("WTOFFLINE_BH2_5_4")
fire("WTOFFLINE_BH2_6_1")
fire("WTOFFLINE_BH2_commit_00012345")
flushNativeBombing(true)
assert(actions.len()==0 && tickets==0)

print("PASS: six hits, repeated commit, eight dropped fragments, credit and ticket assertions\n")
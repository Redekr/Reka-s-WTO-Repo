from "%globalScripts/logs.nut" import log

local battleRules = null

function scoreRule(trigger, team) {
  let actions = trigger?.actions
  if (actions == null)
    return null
  let scores = actions % "gameMPChangeScore"
  if (scores.len() != 1)
    return null
  let score = scores[0]
  if (score?.team != (team == 1 ? "A" : "B") || typeof score?.value != "integer"
      || score.value >= 0 || !["amount", "percentage"].contains(score?.valueSystem))
    return null
  return {amount = -score.value, percent = score.valueSystem == "percentage", valueVar = score?.var ?? ""}
}

function mapActors(units) {
  let actors = {}
  for (local i = 0; i < units.blockCount(); i++) {
    let actor = units.getBlock(i)
    if ((actor?.name ?? "") != "")
      actors[actor.name] <- actor
  }
  return actors
}

function squadActors(name, actors, variables, output, visited) {
  if (name.startswith("@"))
    name = variables?[name.slice(1)] ?? ""
  if (name == "" || name in visited)
    return
  visited[name] <- true
  let actor = actors?[name]
  if (actor == null)
    return
  if (actor.getBlockName() == "squad") {
    foreach (member in actor.props % "squad_members")
      squadActors(member, actors, variables, output, visited)
  }
  else if (["tankModels", "tracked_vehicles", "wheeled_vehicles", "air_defence", "structures", "ships"].contains(actor.getBlockName())
      && (actor?.unit_class ?? "") != "" && !actor.unit_class.contains("dummy") && !name.contains("_bomb_target"))
    output[name] <- true
}

function targetRule(trigger, team, playersOnly) {
  let rule = scoreRule(trigger, team)
  let condition = trigger?.conditions.unitWhenCountMatches
  if (rule == null || condition == null || (condition?.object_marking ?? 0) != 0
      || !["isKilled", "killedBy"].contains(condition?.object_type)
      || (condition?.object ?? "") == "")
    return null
  return rule.__merge({target = condition.object, playersOnly})
}

// Builder-mode teammates are mission actors; the stock killedBy player squad
// condition is unreliable after local deployment and vehicle replacement.
// Keep each map's objective groups, values, variables and side. Replace just
// the score action with one debit from the authoritative death event.
function prepareGround(full, team, actors, rules) {
  let generic = full.triggers?[$"t{team}_land_damaged"]
  let player = full.triggers?[$"t{team}_land_damaged_by_player"]
  let playersOnly = full?.variables.only_players_affect_tickets ?? false
  let candidates = [{trigger = playersOnly && player != null ? player : generic,
    sibling = playersOnly && player != null ? generic : player, playersOnly}]
  foreach (size in [100, 40, 20])
    candidates.append({trigger = full.triggers?[$"t{team}_{size}_points_damaged"], sibling = null, playersOnly = false})
  foreach (candidate in candidates) {
    let rule = targetRule(candidate.trigger, team, candidate.playersOnly)
    if (rule == null)
      continue
    let members = {}
    squadActors(rule.target, actors, full?.variables, members, {})
    if (members.len() == 0)
      continue
    foreach (name in members.keys())
      if (!(name in rules))
        rules[name] <- rule
    candidate.trigger.actions.removeBlock("gameMPChangeScore")
    if (targetRule(candidate.sibling, team, candidate.playersOnly)?.target == rule.target)
      candidate.sibling.actions.removeBlock("gameMPChangeScore")
  }
}

// The older bombing-area scripts and the respawning BDT scripts award a
// different percentage. These two reward blocks are dedicated to destruction.
// The native bombing observer sends a negative HP fraction only on a genuine
// destruction transition, after checking enemy team and actual damage.
function prepareBase(full, team) {
  let legacy = full.triggers?[$"t{team}_bomb_area_destroy_reward"]
  let repeating = full.triggers?[$"t{3 - team}_minor_task_completed"]
  let legacyRule = scoreRule(legacy, team)
  let repeatingRule = scoreRule(repeating, team)
  if (legacyRule != null)
    legacy.actions.removeBlock("gameMPChangeScore")
  if (repeatingRule != null)
    repeating.actions.removeBlock("gameMPChangeScore")
  return legacyRule ?? repeatingRule
}

function navalModerateTickets(full, attacker) {
  let trigger = full.triggers?[$"t{attacker}_moderate_task_completed"]
  if (trigger?.actions == null)
    return 450
  let modifications = trigger.actions % "varModify"
  if (modifications == null)
    return 450
  local amount = 0
  foreach (action in modifications)
    if (action?.var == $"team{attacker}_quest_score") {
      let value = action?.value
      if (value != null && value > 0.0)
        amount += (value / 10.0 + 0.5).tointeger()
    }
  return amount > 0 ? amount : 450
}

function disableNavalModerateReward(trigger, attacker) {
  let alternate = trigger?.else_actions
  if (alternate == null)
    return
  let keep = []
  foreach (action in alternate % "triggerEnable") {
    let target = action?.target ?? ""
    if (target != $"t{attacker}_moderate_task_completed")
      keep.append(target)
  }
  alternate.removeBlock("triggerEnable")
  foreach (target in keep) {
    if (target == "")
      continue
    let enable = alternate.addNewBlock("triggerEnable")
    enable.target = target
  }
}

// Naval EC airfields use their own quest-score triggers instead of the
// ordinary aviation t{team}_bomb_area_destroy_reward path. Replace only the
// ticket reward of a destroyed airfield; the authoritative BaseHit destroy
// callback in combat.nut debits the victim team directly.
function prepareNavalBase(full, team) {
  let attacker = 3 - team
  let reward = full.triggers?[$"ft_destroy_t{team}_reward"]
  if (reward != null) {
    if (reward.actions != null)
      reward.actions.removeBlock("gameMPChangeScore")
    disableNavalModerateReward(reward, attacker)
  }
  return {amount = navalModerateTickets(full, attacker), percent = false, valueVar = ""}
}

function prepare(full, active) {
  battleRules = null
  let navalEC = active?.modeRules.navalEC ?? false
  if (active?.modeRules.eventId != null
      || (!["offline_aviation_arcade", "offline_aviation_realistic"].contains(active?.modeRules.id) && !navalEC))
    return
  let actors = mapActors(full.units)
  let rules = {battle = active.id, ground = {}, bases = {}}
  foreach (team in [1, 2]) {
    rules.ground[team] <- {}
    if (!navalEC)
      prepareGround(full, team, actors, rules.ground[team])
    rules.bases[team] <- navalEC ? prepareNavalBase(full, team) : prepareBase(full, team)
  }
  battleRules = rules
  let team1 = rules.ground[1].len()
  let team2 = rules.ground[2].len()
  log($"WTOFFLINE air objective ticket rules groundA={team1} groundB={team2} baseA={rules.bases[1]?.amount} baseB={rules.bases[2]?.amount}")
}

let forActive = @(active) active?.id != null && battleRules?.battle == active.id
  && !(active?.deploymentPending ?? true) ? battleRules : null

function groundRule(active, victim, offender) {
  let rules = forActive(active)?.ground?[victim.team]
  if (rules == null || !(victim?.isWorldAI ?? false))
    return null
  let name = victim.actorName
  let rule = rules?[name] ?? (name.endswith("_0") ? rules?[name.slice(0, -2)] : null)
  if (rule == null || (rule.playersOnly && (offender == null || (offender?.isWorldAI ?? false)))
      || (offender != null && offender.team == victim.team))
    return null
  return rule
}

let baseRule = @(active, team) forActive(active)?.bases?[team]

return {prepare, groundRule, baseRule}

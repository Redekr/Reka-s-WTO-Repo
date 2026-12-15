import "%sqstd/ecs.nut" as ecs
from "dagor.math" import Point3
from "dagor.workcycle" import setInterval, clearTimer, setTimeout
from "dagor.time" import get_time_msec
from "gameplayBinding" import isInFlight
from "guiMission" import get_mp_tbl_teams
from "%globalScripts/logs.nut" import log
from "string" import split_by_chars

let profile = require("%scripts/offline/profile.nut")
local sync = null
local lastOutcome = null
local poll = null

let scoreFields = ["score", "kills", "groundKills", "navalKills", "assists", "deaths",
  "aiKills", "aiGroundKills", "aiNavalKills", "humanKills", "captureZone", "scoutKills",
  "awardDamage", "damageZone", "missionAliveTime", "airSevereDamage", "shipSevereDamage", "offlineGroundAirKills"]

function packPlayerScore(player) {
  let stats = {}
  foreach (key in scoreFields) {
    let value = (player?[key] ?? 0).tointeger()
    if (value > 0)
      stats[key] <- value
  }
  return stats
}

function applyPeerScore(item, peerId) {
  let stats = sync?.peerScores?[peerId]
  if (stats == null)
    return
  foreach (key in scoreFields)
    item[key] <- stats?[key] ?? 0
}

function start(room, matchId, onFailure) {
  let battle = require("%scripts/offline/battle.nut")
  let active = profile.getProfile()?.activeBattle
  log($"WTOFFLINE lanbattle.start room={room.roomId} match={matchId} activeRoom={active?.customRoom.roomId ?? -1} activeMatch={active?.customRoom.matchId ?? "none"} inFlight={isInFlight()}")
  if (active?.customRoom.matchId == matchId && active?.customRoom.roomId == room.roomId) {
    log($"WTOFFLINE lanbattle.start skipped: active customRoom already {matchId}")
    return
  }
  let payload = battle.prepareStart()
  log($"WTOFFLINE lanbattle.prepare payload={payload != null}")
  if (payload == null)
    return onFailure?("无法使用当前编组加入这个房间")
  payload.customRoom <- {roomId=room.roomId, matchId}
  battle.start(payload, null, onFailure)
}

function request(op, room, data, cb) {
  profile.customBattleRequest(op, data.__merge({roomId=room.roomId, matchId=room.matchId}), {}, cb)
}

local finish = null
finish = function(active, won, draw = false, playerScore = null, attempt = 0) {
  let terminal = {}
  if (playerScore != null && (active?.lanActors.len() ?? 0) > 0)
    terminal.stats <- packPlayerScore(playerScore)
  if (active.lanHost && won != null)
    terminal.winnerTeam <- draw ? 0 : (won ? active.lanTeam : 3 - active.lanTeam)
  request("finish_match", active.customRoom, terminal, function(response) {
    if (response.error != 0 && attempt < 4)
      setTimeout(0.5 + attempt.tofloat(), @() finish(active, won, draw, playerScore, attempt+1))
  })
}

let wasInterrupted = @(active) lastOutcome?.battleId == active.id && lastOutcome.interrupted

function hostResult(active) {
  return lastOutcome?.battleId == active.id && lastOutcome?.winnerTeam != null
    ? lastOutcome.winnerTeam == active.lanTeam : null
}

let read = @(eid, name, defVal) ecs.obsolete_dbg_get_comp_val(eid, name, defVal)
let write = @(eid, name, value) ecs.obsolete_dbg_set_comp_val(eid, name, value)
let vector = @(p) [p.x, p.y, p.z]
let point = @(a) Point3(a[0], a[1], a[2])

function command(row, action, remote, model="", data="", nextPose=null) {
  let weapon = model == "" ? "" : require("%scripts/offline/missionbuilder.nut").botWeapon(model)
  let group = model == "" ? "" : profile.getUnitGroup(model)
  let spawn = action != "change" ? "" : require("%scripts/offline/worldbuilder.nut").botSpawnTarget(
    {actor=row.actor, army=row.actor.startswith("ally_") ? 1 : 2, unit=model}, group)
  ecs.g_entity_mgr.createEntity("offline_lan_command", {
    lan_cmd__action = action, lan_cmd__remote = remote, lan_cmd__actor = row.actor,
    lan_cmd__unit = row.eid.tointeger(), lan_cmd__model = model, lan_cmd__weapon = weapon,
    lan_cmd__kind = group == "army" ? "tank" : "plane",
    lan_cmd__position = nextPose == null ? Point3(0,0,0) : point(nextPose.p),
    lan_cmd__forward = nextPose == null ? Point3(1,0,0) : point(nextPose.f),
    lan_cmd__up = nextPose == null ? Point3(0,1,0) : point(nextPose.u),
    lan_cmd__spawn = spawn ?? $"bot_spawn_{row.actor}", lan_cmd__data = data
  })
}

function attached(row, state, remote) {
  if (read(row.eid, "lan_actor__remote", null) != null)
    return true
  let key = row.eid.tostring()
  let now = get_time_msec()
  if (now >= (state.attachAt?[key] ?? 0)) {
    state.attachAt[key] <- now + 1000
    command(row, "attach", remote)
  }
  return false
}

function readPose(row) {
  let tm = read(row.eid, "transform", null)
  if (tm == null)
    return null
  return {p=vector(tm.getcol(3)), f=vector(tm.getcol(0)), u=vector(tm.getcol(1)), unit=row.unit,
    yaw=read(row.eid,"lan_actor__yaw",0.0), pitch=read(row.eid,"lan_actor__pitch",0.0),
    shots=read(row.eid,"lan_actor__shots",0)}
}

function sample(state) {
  local player = null
  let remotes = {}
  require("%scripts/offline/combat.nut").queryLanUnits(function(eid, c) {
    let actor = c.unit__missionName
    let self = actor == "player" || actor == "player_0"
    let peer = state.actorIds?[actor]
    if (!self && peer == null)
      return
    let nameParts = split_by_chars(c.unit__className, "/")
    let row = {eid, actor = self ? "player" : state.peerActors[peer],
      unit = nameParts?[nameParts.len()-1] ?? "", alive = c.wtoffline_life__alive,
      delayed = c.wtoffline_life__delayed}
    if (self) {
      if (player == null || (row.alive && !player.alive) || row.alive == player.alive && actor == "player")
        player = row
    } else if (remotes?[peer] == null || (row.alive && !remotes[peer].alive)
        || row.alive == remotes[peer].alive && actor == state.peerActors[peer]) {
      remotes[peer] <- row
    }
  })
  return {player, remotes}
}

function readBots(active, state, rows) {
  let bots = []
  foreach (team in active.botPlan.teams)
    foreach (bot in team.players) {
      let id = state.actorIds?[bot.actor]
      let row = id == null ? null : rows?[id]
      if (id == null || id < 1000 || row == null)
        continue
      let alive = row.alive && !row.delayed
      state.peerLives[id] <- bot.lifeIndex
      let pose = alive && attached(row,state,false) ? readPose(row) : null
      bots.append({id,life=bot.lifeIndex,dead=!alive,pose})
    }
  return bots
}

function recordHit(victim, raw) {
  if (sync == null || sync.hits.len() >= 96)
    return
  let peer = sync.targetIds?[victim.tostring()]
  if (peer == null)
    return
  let part = split_by_chars(raw, ",")
  if (part.len() == 6)
    sync.hits.append({target=peer, life=sync.peerLives?[peer] ?? 0, part=part.map(@(v) v.tointeger())})
}

function showPeer(state, peer, row) {
  let was = state.peerLives?[peer.id]
  let pose = peer.pose
  if (pose == null && !peer.dead)
    return
  let now = get_time_msec()
  if (peer.dead) {
    if (was != null && row?.alive && !row.delayed && now >= (state.replaceAt?[peer.id] ?? 0)) {
      command(row, "dead", true)
      state.replaceAt[peer.id] <- now + 1200
    }
    return
  }
  if (!["army", "aviation", "helicopters"].contains(profile.getUnitGroup(pose.unit)))
    return
  if (row == null || !row.alive || row.unit != pose.unit || (was != null && was != peer.life)) {
    if (now < (state.replaceAt?[peer.id] ?? 0))
      return
    command(row ?? {actor=state.peerActors[peer.id], eid=ecs.INVALID_ENTITY_ID}, "change", true, pose.unit, "", pose)
    state.replaceAt[peer.id] <- now + 1200
    state.peerLives[peer.id] <- peer.life
    return
  }
  if (!attached(row, state, true))
    return
  state.peerLives[peer.id] <- peer.life
  state.targetIds[row.eid.tostring()] <- peer.id
  write(row.eid, "lan_actor__position", point(pose.p))
  write(row.eid, "lan_actor__forward", point(pose.f))
  write(row.eid, "lan_actor__up", point(pose.u))
  write(row.eid, "lan_actor__yaw", pose.yaw.tofloat())
  write(row.eid, "lan_actor__pitch", pose.pitch.tofloat())
  write(row.eid, "lan_actor__shots", pose.shots.tointeger())
  write(row.eid, "lan_actor__received", state.sequence)
}

function stop() {
  if (poll != null)
    clearTimer(poll)
  sync = null
}

poll = function() {
  let state = sync
  let active = profile.getProfile()?.activeBattle
  if (state == null || active?.id != state.battleId || !isInFlight())
    return stop()
  if (state.busy || state.winnerTeam != null || state.interrupted)
    return
  let actors = sample(state)
  let self = actors.player
  let life = active.lives.len()
  let deployed = life == 0 ? null : active.lives[life-1].unit
  let dead = active.deploymentPending || self == null || !self.alive || self.delayed
  local pose = null
  // changeUnit is asynchronous. Publish the new model only after the matching
  // life has committed, so its old tank cannot be interpreted as a new spawn.
  if (!dead && self.unit == deployed && attached(self, state, false))
    pose = readPose(self)
  if (state.retry == null) {
    let hits = state.hits.slice(0,48)
    state.hits = state.hits.slice(hits.len())
    state.retry = {seq=++state.sequence, cursor=state.cursor, life, pose, dead, hits,botsRevision=state.botsRevision}
    if (get_time_msec() >= state.nextScoreAt) {
      state.nextScoreAt = get_time_msec() + 500
      let localPlayer = require("%scripts/offline/combat.nut").getPlayers(null, true)
        .findvalue(@(row) row.isLocal)
      if (localPlayer != null)
        state.retry.stats <- packPlayerScore(localPlayer)
    }
    if (active.lanHost && state.sequence % 3 == 1 && active.lanBots.len() > 0)
      state.retry.bots <- readBots(active,state,actors.remotes)
    if (active.lanHost && !active.deploymentPending && state.sequence % 5 == 1) {
      let teams = get_mp_tbl_teams()
      if (teams?[0]?.tickets != null && teams?[1]?.tickets != null)
        state.retry.tickets <- active.lanTeam == 1 ? [teams[0].tickets,teams[1].tickets]
          : [teams[1].tickets,teams[0].tickets]
    }
  }
  state.busy = true
  request("frame", active.customRoom, state.retry, function(r) {
    if (sync != state)
      return
    state.busy = false
    if (r.error != 0 && !state.reportedError) {
      state.reportedError = true
      log($"WTOFFLINE custom battle frame failed seq={state.sequence}: {r?.error_message ?? r.error}")
    }
    if (r.error != 0 && get_time_msec() - state.lastSuccess < 15000)
      return
    if (r.error != 0 || (r?.aborted ?? false)) {
      state.interrupted = true
      lastOutcome = {battleId=active.id,interrupted=true,winnerTeam=null}
      ecs.g_entity_mgr.createEntity("wtoffline_end_battle_request", {
        wtoffline_end__won=false, wtoffline_end__debriefingDelay=2
      })
      return
    }
    state.lastSuccess = get_time_msec()
    state.reportedError = false
    state.retry = null
    let present = sample(state)
    state.targetIds.clear()
    foreach (id,row in present.remotes)
      state.targetIds[row.eid.tostring()] <- id
    foreach (peer in r.peers) {
      if (peer?.stats != null)
        state.peerScores[peer.id] <- peer.stats
      showPeer(state, peer, present.remotes?[peer.id])
    }
    foreach (bot in r.bots)
      showPeer(state,bot,present.remotes?[bot.id])
    state.botsRevision = r.botsRevision
    if (!active.lanHost && !active.deploymentPending && r.tickets != null && get_time_msec() >= state.ticketAt) {
      state.ticketAt = get_time_msec()+500
      let localTeams = get_mp_tbl_teams()
      if (localTeams?[0]?.tickets != null && localTeams?[1]?.tickets != null) {
        let ours = r.tickets[active.lanTeam-1] - localTeams[0].tickets
        let theirs = r.tickets[2-active.lanTeam] - localTeams[1].tickets
        if (ours != 0 || theirs != 0)
          ecs.g_entity_mgr.createEntity("offline_lan_scores",{lan_scores__ours=ours,lan_scores__theirs=theirs})
      }
    }
    foreach (hit in r.hits) {
      let target = hit.target >= 1000 ? present.remotes?[hit.target] : present.player
      let targetLife = hit.target >= 1000 ? state.peerLives?[hit.target] : active.lives.len()
      if (hit.id > state.cursor && target?.alive && hit.life == targetLife)
        command(target,"hit",false,"",",".join(hit.part.map(@(v) v.tostring())))
    }
    state.cursor = r.cursor
    if (r?.winnerTeam != null) {
      state.winnerTeam = r.winnerTeam
      lastOutcome = {battleId=active.id,interrupted=false,winnerTeam=r.winnerTeam}
      if (!active.lanHost)
        ecs.g_entity_mgr.createEntity("wtoffline_end_battle_request", {
          wtoffline_end__won=r.winnerTeam == active.lanTeam, wtoffline_end__debriefingDelay=2
        })
    }
  })
}

function startSync(active) {
  if ((active?.lanActors ?? []).len() == 0 || sync?.battleId == active.id)
    return
  stop()
  lastOutcome = null
  sync = {battleId=active.id, actorIds={}, peerActors={}, attachAt={}, replaceAt={}, targetIds={},
    peerLives={}, cursor=0, sequence=0, hits=[], retry=null, busy=false, winnerTeam=null,
    lastSuccess=get_time_msec(), interrupted=false, reportedError=false, botsRevision=0, ticketAt=0,
    nextScoreAt=0, peerScores={}}
  foreach (peer in [].extend(active.lanActors, active.lanBots)) {
    sync.peerActors[peer.id] <- peer.actor
    sync.actorIds[peer.actor] <- peer.id
    sync.actorIds[$"{peer.actor}_0"] <- peer.id
  }
  setInterval(0.05, poll)
  log($"WTOFFLINE custom battle vehicle synchronization started match={active.customRoom.matchId}")
}

return {start,startSync,finish,hostResult,wasInterrupted,recordHit,applyPeerScore}

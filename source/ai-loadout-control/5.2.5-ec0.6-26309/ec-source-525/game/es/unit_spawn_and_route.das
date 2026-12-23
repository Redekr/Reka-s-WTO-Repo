options no_global_variables = false
options stack = 65536

require ecs
require ecs.ecs_template
require %appGame.es.ground_spawn_clearance_common
require %appGame.es.aimod_config_common
require %appGame.es.offline_air_native_ammo_common
require %appGame.es.offline_native_bridge_common
require DagorMath
require DagorSystem
require DagorConsole
require math
require math.base
require strings
require daslib/strings_boost
require net
require app
require Mission
require Unit
require MPlayer
require WTCamera
require %appGame.es.offline_tactical_contact_common
require %appGame.es.offline_ground_party_common
require %appGame.es.offline_ground_clearance_common
require %appGame.es.offline_ground_laser_common
require %appGame.es.offline_ground_graph_common
require %appGame.es.offline_ground_v23_grid_common
require %appGame.es.offline_ground_r3_adapter_common
require %appGame.es.offline_ground_v23_phys_common
require Plane
require FlightModelWrap
require WTDamageModel
require IGroundModel
require vehicle
require HeavyVehicleModel
require WarShipModel
require Weapon
require DaWeaponProps
require CollisionTraces
require SmokeOccluder
require Dacoll
require RendInst
require pathfinder
require dm
require DagorDataBlock
require level
require %appGame.wt_events
require %game.unit.unit_events
require %game.unit.ammo_stowage_events
require %game.dm.fire_system_events
require %game.events
require %game.utils.utils_common
require %game.unit.repair_system_common
require %game.unit.repair_system_events
require %game.unit.extinguish_system_events
require %appGame.es.offline_spawn_placement_common
require %appGame.es.offline_infantry_entry_common
require %appGame.es.offline_carrier_spawn_common
// Air ES files are discovered independently by the native script loader.
// Player deployment depends only on the read-only inventory utility.
require %appGame.es.offline_air_inventory_common
require %appGame.es.offline_projectile_lookup
require %appGame.es.offline_air_severe_common

[ecs_template]
struct wtoffline_ground_navigation_map
  ground_nav__level : string

[es(tag=server, on_appear)]
def ground_nav_warm_map_es(evt : Event; ground_nav__level : string)
  if !AIMOD_ENABLED || !AIMOD_ENABLE_NAV_OVERRIDE
    v23_grid_select_map(ground_nav__level)

[ecs_template]
struct wtoffline_pass_observer
  pass__localSpeed : float = 0.0
  pass__localUnit : EntityId = INVALID_ENTITY_ID
  pass__fireTarget : EntityId = INVALID_ENTITY_ID
  pass__repairTarget : EntityId = INVALID_ENTITY_ID
  pass__repairHold : float = 0.0

[es(tag=server, after=wtoffline_ai_service_es)]
def wtoffline_pass_motion_es(act : UpdateStageInfoAct; var pass__localSpeed : float&; var pass__localUnit : EntityId&;
                             var pass__repairTarget : EntityId&; var pass__repairHold : float&)
  let me = player_get_local()
  let own = me != null ? getOwnedUnit(*me) : null
  pass__localUnit = own != null ? own.eid : INVALID_ENTITY_ID
  pass__localSpeed = own != null ? length(ground_ai_flat(own.vel))*3.6 : 0.0
  pass__repairHold = max(0.0f, pass__repairHold-act.dt)
  static_if typeinfo has_field<repairAssisteeEid>(type<Unit>)
    if own != null && own.repairAssisteeEid != INVALID_ENTITY_ID
      pass__repairTarget = own.repairAssisteeEid
      pass__repairHold = 0.35

[es(tag=server)]
def wtoffline_pass_repair_complete_es(evt : EventRepairSystemOnStopRepair; eid : EntityId; unit__ref : UnitRef)
  query() <| $ [es] (pass__localUnit : EntityId; var pass__repairTarget : EntityId&; var pass__repairHold : float&)
    if pass__localUnit == INVALID_ENTITY_ID || pass__localUnit == eid
      return
    var localHelper = pass__repairTarget == eid && pass__repairHold > 0.0f
    static_if typeinfo has_field<repairAssistantEid>(type<Unit>)
      localHelper = localHelper || (unit__ref.unit != null && unit__ref.unit.repairAssistantEid == pass__localUnit)
    if localHelper
      pass__repairTarget = INVALID_ENTITY_ID
      pass__repairHold = 0.0
      if !evt.notFinished
        createEntity("wtoffline_combat_record") <| $(init)
          init |> set("wtoffline_event__kind", "pass_repair_assist")
          init |> set("wtoffline_event__victim", eid)
          init |> set("wtoffline_event__offender", pass__localUnit)

[es(tag=server)]
def wtoffline_pass_extinguish_es(evt : EventExtinguishSystemStopBurnWithExtinguisher; eid : EntityId)
  if eid != evt.targetEid
    query() <| $ [es] (pass__localUnit : EntityId; var pass__fireTarget : EntityId&)
      if pass__localUnit == eid
        pass__fireTarget = evt.targetEid

[es(tag=server)]
def wtoffline_pass_fire_complete_es(evt : EventExtinguishSystemNotifyExtinghuished; eid : EntityId)
  query() <| $ [es] (pass__localUnit : EntityId; var pass__fireTarget : EntityId&)
    if pass__fireTarget == eid && pass__localUnit != INVALID_ENTITY_ID
      pass__fireTarget = INVALID_ENTITY_ID
      createEntity("wtoffline_combat_record") <| $(init)
        init |> set("wtoffline_event__kind", "pass_fire_assist")
        init |> set("wtoffline_event__victim", eid)
        init |> set("wtoffline_event__offender", pass__localUnit)

[ecs_template]
struct wtoffline_ground_clearance
  ground_clear__point : float3
  ground_clear__direction : float3
  ground_clear__until : float = 0.0
  ground_clear__retry : float = 0.0
  ground_clear__nextShot : float = 0.0
  ground_clear__rounds : int = 0

[es(tag=server, after=(ground_ai_observe_es, wtoffline_ai_perception_es))]
def wtoffline_ground_clear_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&;
    unit__missionName : string; wtoffline_ai__target : EntityId;
    ground_ai__candidate : EntityId = INVALID_ENTITY_ID;
    wtoffline_ai__airTarget : EntityId = INVALID_ENTITY_ID;
    wtoffline_ai__alertTime : float = 0.0; wtoffline_ai__servicing : bool = false;
    ground_clear__point, ground_clear__direction : float3;
    var ground_clear__until, ground_clear__nextShot : float&; var ground_clear__rounds : int&)
  var unit = unit__ref.unit
  ground_clear_tick(unit,unit__missionName,wtoffline_ai__target,ground_ai__candidate,wtoffline_ai__airTarget,
    wtoffline_ai__alertTime,wtoffline_ai__servicing,ground_clear__point,ground_clear__direction,
    act.dt,act.curTime,ground_clear__until,ground_clear__nextShot,ground_clear__rounds)

// Mission unitSetProperties converts km/h to m/s. The direct MoveSys API does
// not: native ac9040 -> 13a9cb0 stores the argument as m/s. Keep both paths at
// the same requested 70 km/h rather than making direct routes run at 252 km/h.
[es(tag=server, REQUIRE=unit_tag__gm)]
def ordinary_task_speed_model_es(evt : CmdInitComponent; var task_speed__gearing : float2&)
  task_speed__gearing = float2(0.0)
  if evt.modelBlk == null
    return
  let physics = datablock_get_block_by_name(*evt.modelBlk,"VehiclePhys")
  let mechanics = physics != null ? datablock_get_block_by_name(*physics,"mechanics") : null
  let engine = physics != null ? datablock_get_block_by_name(*physics,"engine") : null
  if mechanics == null || engine == null
    return
  let ratios = datablock_get_block_by_name(*mechanics,"gearRatios")
  let reduction = abs(datablock_getReal(*mechanics,"mainGearRatio",0.0)*datablock_getReal(*mechanics,"sideGearRatio",0.0))
  let radius = datablock_getReal(*mechanics,"driveGearRadius",0.0)
  let rpm = datablock_getReal(*engine,"maxRPM",0.0)
  if ratios == null || reduction <= 0.0 || radius <= 0.0 || rpm <= 0.0
    return
  task_speed__gearing = float2(0.0)
  let shaft = rpm*6.2831853/60.0*radius/reduction
  for index in range(ratios.paramCount)
    if datablock_get_param_name(*ratios,uint(index)) != "ratio"
      continue
    let ratio = datablock_getReal(*ratios,index)
    if ratio>0.0
      task_speed__gearing.x = max(task_speed__gearing.x,shaft/ratio)
    elif ratio<0.0
      task_speed__gearing.y = max(task_speed__gearing.y,-shaft/ratio)

def mission_drive_steering_radius(phys : VehiclePhysActor) : float
  let count = int(phys.phys.currentState.wheelCount)
  if count < 2 || count > 64
    return 0.0
  var first = 1.0e8
  var last = -1.0e8
  var steer = 0.0
  for i in range(count)
    let wheel = vehicle_phys_get_wheel(phys.phys,i)
    if wheel == null
      continue
    first = min(first,float(wheel.pos.x))
    last = max(last,float(wheel.pos.x))
    steer = max(steer,abs(wheel.maxSteeringDeflection))
  return steer > 0.01 && steer < 1.56 && last-first > 0.1 ? (last-first)/tan(steer) : 0.0

def mission_drive_cruise(unit : Unit const?; gearing : float; fraction : float) : float
  let model = as_hv(unit)
  let nativeLimit = model != null ? model.getMaxSpeed : 0.0
  let maximum = gearing > 0.0 ? (nativeLimit > 0.0 ? min(gearing,nativeLimit) : gearing) : nativeLimit
  return maximum*fraction

def ordinary_task_corner_speed(unit : Unit const?; destination : float3; cruise : float) : float
  let road = destination-unit.pos
  let actualTurn = dot(normalize(float2(road.x,road.z)), normalize(float2(unit.unitTm[0].x,unit.unitTm[0].z)))
  var radius = 0.0
  if actualTurn < 0.9
    query(unit.eid) <| $ [es] (vehicle_net_phys : VehiclePhysActor)
      radius = mission_drive_steering_radius(vehicle_net_phys)
  let corner = actualTurn < 0.9 ? sqrt(2.4*max(2.0,radius)) : cruise
  return min(cruise,min(corner,sqrt(2.0*2.4*length(road))))

let WTOFFLINE_AI_CRUISE_SPEED_KMH = 70.0 * 1.15
let WTOFFLINE_AI_CRUISE_SPEED_MPS = WTOFFLINE_AI_CRUISE_SPEED_KMH / 3.6
let WTOFFLINE_VERBOSE_DAMAGE = false
let GROUND_AI_TRACE = false
let GROUND_CONTACT_TRACE = false
let GROUND_AI_SCENERY_FLAGS = ETF_RI | ETF_RI_PHYS | ETF_STRUCTURES
let GROUND_AI_CRUSH_SCENERY_FLAGS = GROUND_AI_SCENERY_FLAGS | ETF_RI_TREES
let GROUND_AI_CRUSH_SPEED = 3.3
let GROUND_AI_HARDCORE_PERIPHERAL_SCAN = 800.0
let GROUND_AI_CLOSE_SCAN = 800.0
let GROUND_AI_ALERT_SCAN = 1000.0
let GROUND_AI_CLOSE_PRIORITY = 56.0
let GROUND_AI_CLOSE_DUEL = 85.0

def ground_ai_flat(v : float3) : float3
  return float3(v.x, 0.0, v.z)

def ground_ai_distance(a, b : float3) : float
  return length(ground_ai_flat(a-b))

def ground_ai_sensor_axis(unit : Unit const?) : float3
  var axis = normalize(ground_ai_flat(unit.unitTm[0]))
  if unit.weap == null
    return axis
  var found = false
  foreach_primary_gun(unit.weap.Weapons) <| $(weapon)
    if found || weapon == null
      return
    var muzzle = IDENT_TM
    weapon_calcShootTm(weapon, unit.unitTm, muzzle)
    let flat = ground_ai_flat(muzzle[0])
    if length_sq(flat) > 0.05 && length_sq(muzzle[3]-unit.pos) < 10000.0
      axis = normalize(flat)
      found = true
  return axis

def ground_ai_visible(eye, point : float3) : bool
  let delta = point-eye
  let dist = length(delta)
  if dist <= 0.1 || rayhit_smoke_occluders(eye,point)
    return false
  let direction = delta/dist
  return !rayhit_normalized(eye,direction,max(0.0,dist-0.15),ETF_LMESH | ETF_HEIGHTMAP | ETF_RI | ETF_RI_PHYS | ETF_STRUCTURES,-1)

def ground_ai_surface(point : float3; var ground : float3&; rise : float = 8.0; span : float = 20.0) : bool
  let origin = point + float3(0.0, rise, 0.0)
  var drop = span
  if !tracedown_normalized(origin, drop, ETF_LMESH | ETF_HEIGHTMAP)
    return false
  ground = origin-float3(0.0, drop, 0.0)
  return true

def ground_ai_under_structure(ground : float3; rise, clearance : float) : bool
  var drop = rise
  if !tracedown_normalized(ground+float3(0.0,rise,0.0),drop,ETF_RI | ETF_RI_PHYS | ETF_STRUCTURES)
    return false
  let height = rise-drop
  return height > 0.30 && height < clearance

def ground_ai_site(unit : Unit const?; point, heading : float3; hull : float3; var ground : float3&) : bool
  if !ground_ai_surface(point,ground,120.0,300.0) || !das_is_in_battle_area(ground,true,unit.army,0.0,false,false)
    return false
  let flank = float3(-heading.z,0.0,heading.x)
  for index in range(0, 5)
    let end = heading*(index <= 2 ? hull.x : -hull.x)
    let offset = index == 0 ? float3(0.0) : end+flank*(index%2 == 0 ? hull.y : -hull.y)
    var support = ground
    if !ground_ai_surface(ground+offset,support,3.0,7.0) || abs(support.y-ground.y) > 1.15
      return false
    if ground_ai_under_structure(support,18.0,18.0)
      return false
    var depth = 2.0
    let waterProbe = support+float3(0.0,2.0,0.0)
    if traceray_water_at_time(waterProbe,support,float(get_app().usefulTotalTime),depth) && depth < 1.65
      return false
  return true

struct GroundAiCrushable
  distance : float = FLT_MAX
  handle : uint64 = RIEX_HANDLE_NULL
  point : float3
  name : string

def ground_ai_crushable(desc : RendInstDesc; mass : float; observe : bool) : bool
  if !desc.isValid || desc.isDynamicRiExtra
    return false
  var allowed = false
  using() <| $(var info : CollisionInfo#)
    getRiGenDestrInfo(desc,info)
    let extent = info.localBBox.width*float3(length(info.tm[0]),length(info.tm[1]),length(info.tm[2]))
    let broad = max(extent.x,extent.z)
    let narrow = min(extent.x,extent.z)
    let panel = extent.y <= 1.85 && narrow <= 0.65 && broad <= 4.5
    let post = extent.y <= 11.0 && narrow <= 0.65 && broad <= 2.0
    let smallProp = extent.y <= 1.6 && broad <= 1.2
    let name = getRIGenResName(desc)
    let powerPole = (starts_with(name,"power_pole_") || starts_with(name,"korean_power_pole_") ||
                     starts_with(name,"berlin_power_pole_"))
    let fence = ((starts_with(name,"wood_fence_") || starts_with(name,"fence_chain_")) &&
      extent.y <= 3.25 && narrow <= 1.0 && broad <= 6.0)
    let lightFencePost = (fence && find(name,"_post_") >= 0 && broad <= 2.2 &&
      info.initialHp > 0.0 && info.initialHp <= 3.0 && info.destrImpulse <= 4000.0)
    // Ordinary tree resources can use position instances without the
    // special tree-behaviour flag. Both forms still need a crushable impulse.
    let tree = info.treeBehaviour || (!desc.isRiExtra && rendinst_isRIGenPosInst(desc) && starts_with(name,"tree_"))
    let softFoliage = (info.bushBehaviour && (starts_with(name,"bush_") || starts_with(name,"tree_")) &&
      extent.y <= 3.0 && broad <= 2.5 && info.destrImpulse <= 3000.0)
    let scenery = panel || post || smallProp || powerPole || fence || tree || softFoliage
    // Trees and light foliage have their own impact handling. A light fence
    // post can also break even when it carries linked panels as its children.
    let breakable = (info.isDestr || tree || softFoliage) && !info.isImmortal && (!info.isParent || lightFencePost)
    allowed = breakable && scenery && narrow > 0.0 && extent.y > 0.0 && info.destrImpulse > 0.0 && info.destrImpulse <= mass*1.5
    if GROUND_CONTACT_TRACE && observe
      print("WTOFFLINE GROUND_PROP inspect name={name} extent={extent} impulse={info.destrImpulse} hp={info.initialHp} destructible={info.isDestr} immortal={info.isImmortal} parent={info.isParent} linked={info.destructibleByParent} tree={tree} foliage={softFoliage} mass={mass} allowed={allowed}\n")
  return allowed

def ground_ai_scenery_ray(origin, direction : float3; span : float; unitPos : float3; mass : float;
                          var crush : GroundAiCrushable&; var hit : float3&; observe : bool;
                          minHeight : float = -FLT_MAX; maxHeight : float = FLT_MAX) : bool
  var distance = 0.0
  // Keep looking behind a breakable object so it cannot conceal a solid wall.
  for attempt in range(0,16)
    let eye = origin+direction*distance
    var remaining = span-distance
    var normal : float3
    var material = -1
    var desc = RendInstDesc()
    if remaining <= 0.0 || !traceray_normalized(eye,direction,remaining,material,normal,GROUND_AI_CRUSH_SCENERY_FLAGS,desc,-1)
      return false
    hit = eye+direction*remaining
    if hit.y <= minHeight || hit.y >= maxHeight
      return false
    if !ground_ai_crushable(desc,mass,observe)
      return true
    let approach = ground_ai_distance(unitPos,hit)
    if approach < crush.distance
      crush.distance = approach
      crush.point = hit
      crush.handle = desc.isRiExtra ? desc.riExtraHandle : RIEX_HANDLE_NULL
      if GROUND_CONTACT_TRACE
        crush.name = getRIGenResName(desc)
    distance += remaining+0.04
  return true

def ground_ai_crush_mass(unit : Unit const?; tactic : string) : float
  var mass = 0.0
  if ground_ai_can_crush(tactic)
    query(unit.eid) <| $ [es] (vehicle_net_phys : VehiclePhysActor)
      mass = vehicle_net_phys.phys.getMass
  return mass

def ground_ai_route_in_bounds(unit : Unit const?; point : float3) : bool
  if has(unit.eid,"inf_patrol__slot")
    let boundary = get_area_id("infantry_play_boundary")
    let projected = point.xz
    return boundary >= 0 && is_in_area(boundary,projected)
  return das_is_in_battle_area(point,true,unit.army,0.0,false,false)

def ground_ai_corridor_from(unit : Unit const?; start, direction : float3; span : float; hull : float3;
                            var finish, hit : float3&; crushMass : float; var crush : GroundAiCrushable&;
                            observe : bool = false) : bool
  let flank = float3(-direction.z,0.0,direction.x)
  var previous = start
  hit = start
  if !ground_ai_surface(start,previous) || abs(previous.y-start.y) > 2.0
    return false
  let segments = max(1,int(ceil(span/4.0)))
  let step = span/float(segments)
  for index in range(1, segments+1)
    let sample = start+direction*(step*float(index))
    var next = previous
    hit = sample
    if !ground_ai_surface(float3(sample.x,previous.y,sample.z),next,3.0,7.0)
      return false
    if abs(next.y-previous.y) > 0.28+0.48*step || !ground_ai_route_in_bounds(unit,next)
      return false
    var water = 2.0
    let waterProbe = next+float3(0.0,2.0,0.0)
    if traceray_water_at_time(waterProbe,next,float(get_app().usefulTotalTime),water) && water < 1.55
      return false
    let delta = next-previous
    let len = length(delta)
    if len < 0.05
      return false
    let ray = delta/len
    for edge in range(-1,2)
      let strip = previous + flank*(hull.y*float(edge))
      for height in fixed_array(0.30,max(0.65,hull.z*0.49),max(0.95,hull.z*0.85))
        let eye = strip+float3(0.0,height,0.0)
        if crushMass > 0.0
          if ground_ai_scenery_ray(eye,ray,len,start,crushMass,crush,hit,observe)
            return false
        else
          var impact = len
          var normal : float3
          if traceray_normalized(eye,ray,impact,normal,GROUND_AI_SCENERY_FLAGS)
            hit = eye+ray*impact
            return false
    if crushMass > 0.0
      let above = next+float3(0.0,5.0,0.0)
      let down = float3(0.0,-1.0,0.0)
      if ground_ai_scenery_ray(above,down,5.0,start,crushMass,crush,hit,observe,next.y+0.30,next.y+hull.z+0.2)
        return false
    elif ground_ai_under_structure(next,5.0,hull.z+0.2)
      return false
    previous = next
  finish = previous
  return true

def ground_ai_corridor(unit : Unit const?; direction : float3; span : float; hull : float3;
                       var finish, hit : float3&; crushMass : float; var crush : GroundAiCrushable&;
                       observe : bool = false) : bool
  return ground_ai_corridor_from(unit,unit.pos,direction,span,hull,finish,hit,crushMass,crush,observe)

def ground_ai_corridor(unit : Unit const?; direction : float3; span : float; hull : float3;
                       var finish, hit : float3&) : bool
  var crush = GroundAiCrushable()
  return ground_ai_corridor(unit,direction,span,hull,finish,hit,0.0,crush)

struct GroundAiVehicleFootprint
  center, forward, side : float3
  extents : float3

def ground_ai_footprint(unit : Unit const?) : GroundAiVehicleFootprint
  let bounds = as_gm(unit).bodyBoundingBox
  let forward = normalize(ground_ai_flat(unit.unitTm[0]))
  return GroundAiVehicleFootprint(center=unit.unitTm*bounds.center, forward=forward,
    side=float3(-forward.z,0.0,forward.x), extents=bounds.width*0.5)

def ground_ai_projected_width(box : GroundAiVehicleFootprint; axis : float3) : float
  return box.extents.x*abs(dot(axis,box.forward))+box.extents.z*abs(dot(axis,box.side))

// Intersect the intervals during which both moving hulls overlap on each axis.
def ground_ai_vehicle_sweep(own, other : GroundAiVehicleFootprint; motion : float3; span, buffer : float;
                            exiting : bool = false) : bool
  let offset = other.center-own.center
  if abs(offset.y) > own.extents.y+other.extents.y+0.7
    return false
  var enter = 0.0
  var leave = span
  var overlapping = true
  for axis in fixed_array(own.forward,own.side,other.forward,other.side)
    let start = dot(offset,axis)
    let rate = dot(motion,axis)
    let radius = ground_ai_projected_width(own,axis)+ground_ai_projected_width(other,axis)+buffer
    overlapping = overlapping && abs(start) <= radius
    if abs(rate) < 0.001
      if abs(start) > radius
        return false
      continue
    let near = (start-radius)/rate
    let far = (start+radius)/rate
    enter = max(enter,min(near,far))
    leave = min(leave,max(near,far))
    if enter > leave
      return false
  // A vehicle that is already pressed against a neighbour may move away.
  // Other vehicles and scenery are still checked on the entire escape path.
  return !(exiting && overlapping && dot(ground_ai_flat(offset),motion) < -0.1)

def ground_ai_follow_speed(gap, speed, lead : float) : float
  let reactionDistance = speed*0.45
  let reserve = 2.0+reactionDistance
  // Account for a leading vehicle braking before the follower can react.
  let safe = sqrt(lead*lead*0.8+4.0*max(0.0,gap-reserve))
  if gap <= reserve
    return 0.0
  return max(0.0,min(safe,lead+(gap-reserve-lead*0.35)*0.25))

def ground_ai_traffic(unit : Unit const?; direction : float3; reach, speed : float; backingOut, follow : bool;
                       var followLimit : float&) : bool
  let own = ground_ai_footprint(unit)
  let velocity = direction*(speed > 0.0 ? speed : 1.0)
  let limit = speed > 0.0 ? speed*reach+32.0 : reach+15.0
  let margin = 0.32+min(0.55,own.extents.x*abs(dot(direction,own.side))*0.23)
  return find_query() <| $ [es] (unit__ref aka neighbour : UnitRef)
    let other = neighbour.unit
    if other == null || other.eid == unit.eid || !other.isAlive || other.isDelayed || other.isLoading || as_gm(other) == null
      return false
    let separation = ground_ai_flat(other.pos-unit.pos)
    if length_sq(separation) > limit*limit
      return false
    // The following vehicle brakes for a rear-end threat. Braking the leader
    // for the same threat closes the gap faster.
    if speed > 0.0 && dot(separation,direction) < -own.extents.x-0.5
      return false
    let otherVelocity = ground_ai_flat(other.vel)
    let relative = speed > 0.0 ? velocity-otherVelocity : velocity
    let otherHull = ground_ai_footprint(other)
    let conflict = ground_ai_vehicle_sweep(own,otherHull,relative,reach,margin,true)
    if follow && !other.isHumanPlayer && unit.army == other.army
      let lead = dot(otherVelocity,direction)
      let offset = ground_ai_flat(otherHull.center-own.center)
      let along = dot(offset,direction)
      let lateral = float3(-direction.z,0.0,direction.x)
      let laneWidth = ground_ai_projected_width(own,lateral)+ground_ai_projected_width(otherHull,lateral)
      let sameLane = abs(dot(offset,lateral)) < laneWidth*0.70
      let aligned = lead >= -0.15 && lead+0.15 >= length(otherVelocity)*0.985 && dot(otherHull.forward,direction) > 0.93
      if sameLane && aligned && along > 0.0 && abs(otherHull.center.y-own.center.y) < own.extents.y+otherHull.extents.y
        let gap = along-ground_ai_projected_width(own,direction)-ground_ai_projected_width(otherHull,direction)-margin
        let rolling = ground_ai_follow_speed(gap,speed,lead)
        if rolling >= 1.0
          followLimit = min(followLimit,rolling)
          return false
    // At a crossing, give one moving AI priority. Keep the immediate sweep
    // for both vehicles, and always yield to a stopped vehicle or the player.
    if (conflict && speed > 0.0 && !backingOut && unit.army == other.army && !other.isHumanPlayer &&
        length_sq(otherVelocity) > 1.0 && dot(otherHull.forward,direction) < 0.82 &&
        uint(unit.eid) < uint(other.eid))
      return ground_ai_vehicle_sweep(own,otherHull,relative,min(0.55,reach),0.10,true)
    return conflict

def ground_ai_traffic(unit : Unit const?; direction : float3; span : float) : bool
  var unusedLimit = FLT_MAX
  return ground_ai_traffic(unit,direction,span,0.0,false,false,unusedLimit)

def ground_ai_wreck(unit : Unit const?; direction : float3; span : float; var hit : float3&) : bool
  let own = ground_ai_footprint(unit)
  let reach = span+own.extents.x+8.0
  return find_query() <| $ [es] (unit__ref aka neighbour : UnitRef)
    let other = neighbour.unit
    if other == null || other.eid == unit.eid || other.isAlive || other.isDelayed || other.isLoading || as_gm(other) == null
      return false
    let delta = ground_ai_flat(other.pos-unit.pos)
    if length_sq(delta) > reach*reach
      return false
    let wreck = ground_ai_footprint(other)
    if !ground_ai_vehicle_sweep(own,wreck,direction,span,0.38,true)
      return false
    hit = wreck.center
    return true

def ground_ai_reverse_site(unit : Unit const?; facing : float3; back : float; hull : float3; var finish : float3&) : bool
  if ground_ai_traffic(unit,-facing,back+0.65)
    return false
  var hit = unit.pos
  if ground_ai_wreck(unit,-facing,back+0.65,hit)
    return false
  if !ground_ai_corridor(unit,-facing,back+hull.x,hull,finish,hit)
    return false
  return ground_ai_corridor(unit,-facing,back,hull,finish,hit)

def ground_ai_hull(unit : Unit const?) : float3
  let box = as_gm(unit).bodyBoundingBox
  let halfLength = max(1.0,max(abs(box.boxMin.x),abs(box.boxMax.x)))
  let halfWidth = max(0.9,max(abs(box.boxMin.z),abs(box.boxMax.z))+0.15)
  return float3(halfLength,halfWidth,max(1.2,box.boxMax.y-box.boxMin.y))

def ground_ai_issue_move(unit : Unit?; point, forward : float3; speed : float; reverse : bool)
  var tm = unit.unitTm
  tm[3] = point
  if !reverse
    tm[0] = forward
    tm[1] = float3(0.0,1.0,0.0)
    tm[2] = float3(-forward.z,0.0,forward.x)
  set_destination_way_point(unit, "MOVE_TO_STRAIGHT", tm, speed)

// Local player's HUD request. Only consider live, visible mission actors under
// the centre of the current game camera. Do not consult AI contact lists.
def wtoffline_player_scout(duration : float)
  if duration != 30.0 && duration != 45.0
    return
  let localPlayer = player_get_local()
  let hero = localPlayer != null ? getControlledUnit(*localPlayer) : null
  if hero == null || !hero.isAlive || hero.isLoading || hero.isDelayed || hero.army != 1
    return
  let cameraPos = get_camera_orig_pos()
  let view = get_camera_orig_dir()
  if length_sq(view) < 0.01
    return
  let cameraDir = normalize(view)
  var best = 1.0e20
  var selectedName = ""
  var selected = INVALID_ENTITY_ID
  query() <| $ [es] (var unit__ref : UnitRef&; unit__missionName : string; team : int)
    let actor = unit__ref.unit
    if team != 2 || actor == null || !actor.isAlive || actor.isDelayed || actor.isLoading || as_gm(actor) == null || unit__missionName == ""
      return
    let center = actor.unitTm * actor.boundingBox.center
    let delta = center - cameraPos
    let depth = dot(cameraDir,delta)
    if depth <= 0.1
      return
    let offset = delta - cameraDir * depth
    let radius = max(1.0, actor.boundingBox.width.y*0.65) + depth*0.006
    let metric = length_sq(offset)/(radius*radius)
    if metric > 1.0 || metric >= best
      return
    let upper = center+float3(0.0,max(0.35,actor.boundingBox.width.y*0.36),0.0)
    if !ground_ai_visible(cameraPos,center) && !ground_ai_visible(cameraPos,upper)
      return
    best = metric
    selectedName = unit__missionName
    selected = actor.eid
  // Only a confirmed offline scouting record may create a HUD contact.
  createEntity("wtoffline_combat_record") <| $(init)
    init |> set("wtoffline_event__kind", "player_scout_response")
    init |> set("wtoffline_event__victim", selected)
    init |> set("wtoffline_event__part", selectedName)
    init |> set("wtoffline_event__ttl", 2.0)
  print("WTOFFLINE player scout result actor={selectedName} duration={duration}\n")


[es(tag=server, on_event=EventEntityCreated)]
def wtoffline_scout_marker_es(evt : Event; eid : EntityId;
                             wtoffline_scout_marker__targetRaw : int;
                             wtoffline_scout_marker__duration : float)
  if wtoffline_scout_marker__targetRaw == 0
    wtoffline_player_scout(wtoffline_scout_marker__duration)
    destroyEntity(eid)
    return
  query(EntityId(uint(wtoffline_scout_marker__targetRaw))) <| $ [es] (var unit__ref : UnitRef&; unit__missionName : string; team : int)
    let target = unit__ref.unit
    if team != 2 || target == null || !target.isAlive || target.isDelayed || target.isLoading || as_gm(target) == null
      return
    if wtoffline_scout_marker__duration != 30.0 && wtoffline_scout_marker__duration != 45.0
      return
    let center = target.unitTm * target.boundingBox.center
    let upper = center+float3(0.0,max(0.35,target.boundingBox.width.y*0.36),0.0)
    var verified = false
    query() <| $ [es] (var unit__ref : UnitRef&; ground_ai__candidate : EntityId)
      if verified || ground_ai__candidate != target.eid
        return
      let observer = unit__ref.unit
      if observer == null || observer.army != 1 || observer.isHumanPlayer || !observer.isAlive || observer.isDelayed || observer.isLoading || as_gm(observer) == null
        return
      let eye = observer.pos+float3(0.0,max(1.3,ground_ai_hull(observer).z*0.82),0.0)
      verified = ground_ai_visible(eye,center) || ground_ai_visible(eye,upper)
    if !verified
      return
    using() <| $(var blk : DataBlock)
      add(blk, "target", unit__missionName)
      add(blk, "set", true)
      add(blk, "ignoreLineOfSight", true)
      add(blk, "indicatorNotVisibleOpacity", 1.0)
      add(blk, "expireDuration", wtoffline_scout_marker__duration)
      add(blk, "blinksCount", 0)
      call_mission_action("unitSetIndication", blk)
      print("WTOFFLINE AI scout indication target={unit__missionName} eid={target.eid} duration={wtoffline_scout_marker__duration}\n")
  destroyEntity(eid)

def wtoffline_player_actor(name : string) : bool
  // A single plane in an armada is materialized as the native child player_0.
  return name == "player" || name == "player_0"

def wtoffline_bomb_count(unit : Unit const?) : int
  if unit == null || unit.isDelayed
    return 0
  let fmw = as_fmw(unit)
  if fmw == null
    return 0
  return wtoffline_air_group_ammo(unit, WeaponTriggerGroups.TRIGGER_GROUP_BOMBS)

def wtoffline_combat_unit(className : string; name : string; unit : Unit const?; team : int) : bool
  if wtoffline_player_actor(name) || starts_with(name, "ally") || starts_with(name, "enemy")
    return true
  // Native Air RB map ground/airfield targets have their original mission
  // names, not roster aliases. They can take real damage without becoming
  // players on TAB. Strategic base aiming proxies have a separate event path.
  return unit != null && !unit.isDelayed && (team == 1 || team == 2) && (!name.empty() || (!className.empty() && as_gm(unit) != null)) && find(className, "dummy") == -1 && find(name, "_bomb_target") == -1

[es(tag=server, on_event=EventFlightStart, REQUIRE=unit_spawn_and_route)]
def unit_spawn_and_route_wake_es(evt : Event;
                                 var unit__ref : UnitRef&;
                                 unit__missionName : string)
  var spawnPointTm = IDENT_TM
  if !get_waypoints_point_tm("{unit__missionName}_waypoints", 0, spawnPointTm)
    return
  *unit__ref.unit |> setDelayed(false)

[es(tag=server, on_event=EventUnitDelayedStatusChanged, REQUIRE=unit_spawn_and_route, after=unit_init_completed_es)]
def unit_spawn_and_route_assign_es(evt : Event;
                                   var unit__ref : UnitRef&;
                                   unit__missionName : string;
                                   active : bool)
  if !active
    return
  let routeName = "{unit__missionName}_waypoints"
  var spawnPointTm = IDENT_TM
  if !get_waypoints_point_tm(routeName, 0, spawnPointTm)
    logerr("unit_spawn_and_route: route '{routeName}' not found for '{unit__missionName}'")
    return
  var spawnHeading = spawnPointTm[0]
  var nextPointTm = IDENT_TM
  if get_waypoints_point_tm(routeName, 1, nextPointTm)
    var directionToNextPoint = nextPointTm[3] - spawnPointTm[3]
    directionToNextPoint.y = 0.
    if length(directionToNextPoint) > 0.01
      spawnHeading = normalize(directionToNextPoint)
  if unit__ref.unit.isShip
    if !unit__ref.unit.isSubmarine
      spawnPointTm[3].y = get_water_level()
  elif unit__ref.unit.isGroundModel
    drop_object_on_ground_normal(spawnPointTm, true, 3000.)
  let up = float3(0., 1., 0.)
  *unit__ref.unit |> teleportToPos(false, spawnPointTm[3])
  unit__ref.unit |> setOrientation(spawnHeading, up)
  using() <| $(var blk : DataBlock)
    add(blk, "object", unit__missionName)
    add(blk, "route", routeName)
    call_mission_action("unitSetRoute", blk)

// Local GUI requests carry a selected, owned crew vehicle only.
// Keep the bridge restricted to the native change-unit/respawn pair.
def ground_spawn_previous_local() : EntityId
  let human = player_get_local()
  let own = human != null ? getOwnedUnit(*human) : null
  if own != null
    return own.eid
  var previous = INVALID_ENTITY_ID
  query() <| $ [es] (eid : EntityId; unit__missionName : string; unit__ref : UnitRef)
    if wtoffline_player_actor(unit__missionName) && unit__ref.unit != null
      previous = eid
  return previous

// Ground mission actors may have been constructed while the deployment screen
// was open. Defer each individual first wake until its actual model fits.
def ground_spawn_queue_first(actor : string) : bool
  if !starts_with(actor,"ally_") && !starts_with(actor,"enemy_")
    return false
  var matched = false
  query() <| $ [es] (eid : EntityId; unit__ref : UnitRef; unit__missionName : string)
    let unit = unit__ref.unit
    if (unit__missionName != actor && unit__missionName != "{actor}_0") || unit == null || !unit.isGroundModel
      return
    matched = true
    if unit.isAlive && unit.isDelayed
      createEntity("wtoffline_ground_first_request") <| $(init)
        init |> set("ground_first__unit",eid)
        init |> set("ground_first__actor",actor)
  return matched

[es(tag=server,no_order)]
def ground_spawn_first_es(act : UpdateStageInfoAct; eid : EntityId; ground_first__unit : EntityId;
    ground_first__actor : string; var ground_spawn__holding : bool&; var ground_spawn__radius : float&;
    var ground_spawn__position : float3&; var ground_spawn__next : float&)
  if act.curTime < ground_spawn__next
    return
  ground_spawn__next = act.curTime+0.25
  let unit = get_unit_by_eid(ground_first__unit)
  if unit == null || !unit.isAlive || !unit.isDelayed
    // Once active, its world hull takes over from the reservation.
    destroyEntity(eid)
    return
  if ground_spawn__holding || unit.isLoading
    return
  ground_spawn__radius = ground_spawn_unit_radius(unit)
  let preferred = "bot_spawn_{ground_first__actor}"
  let side = starts_with(ground_first__actor,"ally_") ? "ally" : "enemy"
  let target = ground_spawn_choose(preferred,side,ground_spawn__radius,eid,ground_first__unit)
  if target.empty()
    return
  ground_spawn__position = get_area_center_by_name(target)
  ground_spawn__holding = true
  // Only the unpublished and still-delayed first life can take this branch.
  let delta = unit.pos-ground_spawn__position
  if target != preferred || delta.x*delta.x+delta.z*delta.z > 1.0
    wtoffline_place_replacement(ground_first__actor,target)
  using() <| $(var action : DataBlock)
    add(action,"target",ground_first__actor)
    call_mission_action("unitWakeUp",action)
  print("WTOFFLINE GROUND_SPAWN first actor={ground_first__actor} preferred={preferred} target={target} radius={ground_spawn__radius}\n")

[es(tag=server, on_appear)]
def wtoffline_start_teams_es(evt : Event; ground_spawn__managed : bool = false;
                            wtoffline_start_teams__grouped : bool;
                            wtoffline_start_teams__airRadarHeight : bool;
                            wtoffline_start_teams__individualCount : int;
                            var wtoffline_start_teams__done : bool&)
  if wtoffline_start_teams__done
    return
  wtoffline_start_teams__done = true
  if wtoffline_start_teams__airRadarHeight
    // Original renderer-owned detection flash, not a repeated mission marker.
    // The existing native collective-detection transition owns when it starts.
    console_command("render.blink_time 1")
  static_if typeinfo has_field<dmgInitiatorType>(type<OffenderData>)
    print("WTOFFLINE native projectile category metadata available\n")
  else
    print("WTOFFLINE native projectile category metadata unavailable\n")
  for index in range(0, wtoffline_start_teams__individualCount > 0 ? wtoffline_start_teams__individualCount : wtoffline_start_teams__grouped ? 3 : 1)
    let ally = wtoffline_start_teams__individualCount > 0 || wtoffline_start_teams__grouped ? "ally_{index}" : "ally"
    let enemy = wtoffline_start_teams__individualCount > 0 || wtoffline_start_teams__grouped ? "enemy_{index}" : "enemy"
    if wtoffline_start_teams__individualCount > 0 && index >= wtoffline_start_teams__individualCount / 2
      continue
    if wtoffline_start_teams__airRadarHeight
      // Only still-delayed first-life armadas. Ground mode spawns and living
      // aircraft are never moved by this AGL initialization.
      query() <| $ [es] (unit__missionName : string; unit__ref : UnitRef)
        // Dynamic air actors do not honour props.isDelayed (logs show
        // delayed:0 at (0,0,0)).  Placement must also cover live-but-unplaced
        // actors, otherwise native RespawnAction leaves them at the origin.
        if unit__ref.unit == null || !unit__ref.unit.isAlive
          return
        if unit__missionName == ally || unit__missionName == "{ally}_0"
          wtoffline_place_replacement(unit__missionName, "bot_spawn_{ally}", true)
        elif unit__missionName == enemy || unit__missionName == "{enemy}_0"
          wtoffline_place_replacement(unit__missionName, "bot_spawn_{enemy}", true)
    if wtoffline_start_teams__individualCount == 0 || index < wtoffline_start_teams__individualCount / 2 - 1
      if !ground_spawn__managed || !ground_spawn_queue_first(ally)
        using() <| $(var blk : DataBlock)
          add(blk, "target", ally)
          call_mission_action("unitWakeUp", blk)
    if !ground_spawn__managed || !ground_spawn_queue_first(enemy)
      using() <| $(var blk : DataBlock)
        add(blk, "target", enemy)
        call_mission_action("unitWakeUp", blk)
  if wtoffline_start_teams__airRadarHeight
    using() <| $(var ready : DataBlock)
      add(ready, "var", "offline_teams_released")
      add(ready, "value", true)
      call_mission_action("varSetBool", ready)
  print("WTOFFLINE native teams released after initial deployment\n")

def ground_spawn_report_failure(token, reason : string)
  if token.empty()
    return
  createEntity("wtoffline_combat_record") <| $(init)
    init |> set("wtoffline_event__kind", "spawn_failed")
    init |> set("wtoffline_event__part", reason)
    init |> set("wtoffline_event__spawnToken", token)
  print("WTOFFLINE GROUND_SPAWN failed token={token} reason={reason}\n")

[es(tag=server, on_appear, REQUIRE_NOT=ground_spawn__managed)]
def wtoffline_respawn_request_es(evt : Event;
                               eid aka requestEid : EntityId;
                               wtoffline_request__unit : string;
                               wtoffline_request__spawnToken : string;
                               wtoffline_request__weapon : string;
                               wtoffline_request__kind : string;
                               wtoffline_request__target : string;
                               wtoffline_request__mods : string;
                               wtoffline_request__payload : string;
                               wtoffline_request__bullets0 : string;
                               wtoffline_request__bullets1 : string;
                               wtoffline_request__bullets2 : string;
                               wtoffline_request__bullets3 : string;
                               wtoffline_request__count0 : int;
                               wtoffline_request__count1 : int;
                               wtoffline_request__count2 : int;
                               wtoffline_request__count3 : int;
                               wtoffline_request__initial : bool;
                               var wtoffline_request__previousEid : EntityId&;
                               var wtoffline_request__readyEid : EntityId&;
                               var wtoffline_request__pending : float&;
                               var wtoffline_request__done : bool&)
  if wtoffline_request__done || wtoffline_request__unit.empty()
    return
  wtoffline_request__done = true
  let fixedWing = wtoffline_request__kind == "plane" && !starts_with(wtoffline_request__target, "player_heli_t1_helipad")
  let airfieldTakeoff = fixedWing && wtoffline_request__target == "t1_airfield_spawn"
  let fixedWingNative = fixedWing && !airfieldTakeoff
  let infantry = starts_with(wtoffline_request__spawnToken, "inf-") && !fixedWingNative
  if airfieldTakeoff
    print("WTOFFLINE fixed-wing airfield takeoff unit={wtoffline_request__unit} target={wtoffline_request__target}\n")
  if fixedWingNative
    print("WTOFFLINE fixed-wing native changeUnit unit={wtoffline_request__unit} target={wtoffline_request__target}\n")
  if infantry
    // An infantry life must use a fresh actor. Reject old requests before
    // they can call changeUnit on a native corpse.
    if !wtoffline_request__initial
      print("WTOFFLINE infantry non-initial rejected token={wtoffline_request__spawnToken} unit={wtoffline_request__unit} target={wtoffline_request__target} initial={wtoffline_request__initial}\n")
      ground_spawn_report_failure(wtoffline_request__spawnToken, "native_unavailable")
      destroyEntity(requestEid)
      return
    using() <| $(var payload : DataBlock)
      if datablock_load(payload, wtoffline_request__payload)
        wtoffline_request__readyEid = infantry_create_entry(payload, wtoffline_request__spawnToken,
          wtoffline_request__unit, wtoffline_request__kind, wtoffline_request__weapon, wtoffline_request__target,
          wtoffline_request__previousEid)
    if wtoffline_request__readyEid == INVALID_ENTITY_ID
      print("WTOFFLINE infantry entry invalid token={wtoffline_request__spawnToken} unit={wtoffline_request__unit} target={wtoffline_request__target} initial={wtoffline_request__initial} previous={wtoffline_request__previousEid}\n")
      ground_spawn_report_failure(wtoffline_request__spawnToken, "native_unavailable")
      destroyEntity(requestEid)
    else
      wtoffline_request__pending = INF_ENTRY_LOADING
    return
  query() <| $ [es] (eid : EntityId; unit__missionName : string; unit__ref : UnitRef)
    if wtoffline_player_actor(unit__missionName) && unit__ref.unit != null
      wtoffline_request__previousEid = eid
  wtoffline_request__pending = -1.0
  using() <| $(var blk : DataBlock)
    add(blk, "object", "player")
    var objectType = "isKilled"
    if !fixedWing && wtoffline_request__initial
      objectType = "isAlive"
    add(blk, "object_type", objectType)
    if fixedWingNative
      print("WTOFFLINE fixed-wing object_type={objectType} initial={wtoffline_request__initial}\n")
    add(blk, "target", wtoffline_request__target)
    add(blk, "unit_class", wtoffline_request__unit)
    add(blk, "model", wtoffline_request__unit)
    add(blk, "weaponPreset", wtoffline_request__weapon)
    for modification in split(wtoffline_request__mods, ";")
      if !modification.empty()
        add(blk, "modification", modification)
    add(blk, "applyAllMods", false)
    add(blk, "type", wtoffline_request__kind)
    // The native changeUnit parser defaults every omitted ammo count to zero.
    // As in the original tutorial actions, request a full, capacity-clamped load.
    add(blk, "bullets0", wtoffline_request__bullets0)
    add(blk, "bullets1", wtoffline_request__bullets1)
    add(blk, "bullets2", wtoffline_request__bullets2)
    add(blk, "bullets3", wtoffline_request__bullets3)
    add(blk, "bulletsCount0", wtoffline_request__count0)
    add(blk, "bulletsCount1", wtoffline_request__count1)
    add(blk, "bulletsCount2", wtoffline_request__count2)
    add(blk, "bulletsCount3", wtoffline_request__count3)
    if !wtoffline_request__payload.empty()
      if !datablock_load(blk, wtoffline_request__payload)
        print("WTOFFLINE native spawn payload load failed\n")
        return
    call_mission_action("changeUnit", blk)
  print("WTOFFLINE native replacement loading unit={wtoffline_request__unit} target={wtoffline_request__target}\n")

// The generic mission action is asynchronous. Retire an unfulfilled event
// request on the server, so a late entity cannot acknowledge a later choice.
[es(tag=server, after=wtoffline_finish_respawn_es, REQUIRE_NOT=ground_spawn__managed)]
def infantry_spawn_timeout_es(act : UpdateStageInfoAct; eid : EntityId;
                              wtoffline_request__spawnToken : string;
                              wtoffline_request__initial : bool;
                              var wtoffline_request__pending : float&;
                              var ground_spawn__next : float&)
  if wtoffline_request__initial || wtoffline_request__pending >= 0.0 || !starts_with(wtoffline_request__spawnToken, "inf-")
    return
  if ground_spawn__next == 0.0
    ground_spawn__next = act.curTime + 30.0
  elif act.curTime >= ground_spawn__next
    wtoffline_request__pending = 0.0
    ground_spawn_report_failure(wtoffline_request__spawnToken, "native_timeout")
    destroyEntity(eid)

// The exact same request survives until the GUI commits or cancels its
// reservation, even if it reloads. Nothing here starts or resets a mission.
[es(tag=server, no_order, REQUIRE_NOT=ground_spawn__managed)]
def infantry_first_entry_es(act : UpdateStageInfoAct; wtoffline_request__initial : bool;
                            wtoffline_request__spawnToken, wtoffline_request__unit, wtoffline_request__target,
                            wtoffline_request__payload : string;
                            wtoffline_request__previousEid, wtoffline_request__readyEid : EntityId;
                            var wtoffline_request__pending : float&)
  if !wtoffline_request__initial || !starts_with(wtoffline_request__spawnToken, "inf-")
    return
  if (wtoffline_request__pending == INF_ENTRY_LOADING || wtoffline_request__pending == INF_ENTRY_WAKE ||
      wtoffline_request__pending == INF_ENTRY_BIND || wtoffline_request__pending == INF_ENTRY_SWAP ||
      wtoffline_request__pending == INF_ENTRY_GROUND)
    // Control handoff may create the flight model, so let the shared entry
    // function take control/ownership first.  Detect the PlaneActor component
    // (whose FlightModel reference is non-null) and block only the native
    // spawnOnAirfield action until it exists.  The HUD gate keeps the GUI from
    // confirming the request early while control is handed over.
    var fmReady = true
    if (wtoffline_request__pending == INF_ENTRY_BIND || wtoffline_request__pending == INF_ENTRY_SWAP)
      if wtoffline_request__target == "t1_airfield_spawn" || starts_with(wtoffline_request__target, "player_heli_t1_helipad")
        fmReady = false
        query(wtoffline_request__readyEid) <| $ [es] (var plane_net_phys : PlaneActor&)
          fmReady = true
    if infantry_bind_entry(wtoffline_request__readyEid, wtoffline_request__previousEid, wtoffline_request__unit,
      wtoffline_request__target, wtoffline_request__payload, wtoffline_request__spawnToken, fmReady, wtoffline_request__pending)
      createEntity("wtoffline_combat_record") <| $(var init)
        init |> set("wtoffline_event__kind","spawn_ready")
        init |> set("wtoffline_event__offender",wtoffline_request__readyEid)
        init |> set("wtoffline_event__part",wtoffline_request__unit)
        init |> set("wtoffline_event__spawnToken",wtoffline_request__spawnToken)

[es(tag=server, on_disappear, REQUIRE_NOT=ground_spawn__managed)]
def infantry_first_close_es(evt : Event; wtoffline_request__initial : bool; wtoffline_request__spawnToken : string;
                            wtoffline_request__pending : float;
                            wtoffline_request__previousEid, wtoffline_request__readyEid : EntityId)
  if !wtoffline_request__initial || !starts_with(wtoffline_request__spawnToken, "inf-") || wtoffline_request__readyEid == INVALID_ENTITY_ID
    return
  let owner = get_local_player_eid()
  var player = player_get_local()
  let preview = wtoffline_request__previousEid
  let previewOwner = get_Eid(preview, "ownedByPlr") ?? INVALID_ENTITY_ID
  let ourCamera = preview != INVALID_ENTITY_ID && infantry_camera_model(preview) && (previewOwner == owner || previewOwner == INVALID_ENTITY_ID)
  if wtoffline_request__pending == 0.0
    // Receipt committed: retire only the unused camera carrier, not the player.
    if ourCamera
      destroyEntity(preview)
    return
  // Only the uncommitted EID created by this request can be rolled back.
  if player != null && player.isLocal && player.isInFlight
    let owned = getOwnedUnit(*player)
    if ourCamera && owned != null && owned.eid == wtoffline_request__readyEid
      using() <| $(var swap : DataBlock)
        add(swap, "from", "player")
        add(swap, "to", "offline_infantry_preview")
        add(swap, "animViscosity", 1.0)
        call_mission_action("playerSwapWithUnit", swap)
    let held = getControlledUnit(*player)
    if held != null && (held.eid == wtoffline_request__readyEid || infantry_holds_squadmate(wtoffline_request__readyEid, held))
      setControlledUnit(*player, ourCamera ? preview : INVALID_ENTITY_ID)
  infantry_cancel_created_squad(wtoffline_request__readyEid)
  destroyEntity(wtoffline_request__readyEid)

[es(tag=server, no_order, REQUIRE=ground_spawn__managed)]
def ground_spawn_wtoffline_respawn_request_es(act : UpdateStageInfoAct; eid : EntityId; var ground_spawn__holding : bool&; var ground_spawn__radius : float&;
                               var ground_spawn__position : float3&; var ground_spawn__next : float&;
                               ground_spawn__alternatives, wtoffline_request__spawnToken : string;
                               var ground_spawn__deadline : float&;
                               wtoffline_request__unit : string;
                               wtoffline_request__weapon : string;
                               wtoffline_request__kind : string;
                               var wtoffline_request__target : das_string&;
                               wtoffline_request__mods : string;
                               wtoffline_request__payload : string;
                               wtoffline_request__bullets0 : string;
                               wtoffline_request__bullets1 : string;
                               wtoffline_request__bullets2 : string;
                               wtoffline_request__bullets3 : string;
                               wtoffline_request__count0 : int;
                               wtoffline_request__count1 : int;
                               wtoffline_request__count2 : int;
                               wtoffline_request__count3 : int;
                               wtoffline_request__initial : bool;
                               var wtoffline_request__previousEid : EntityId&;
                               var wtoffline_request__pending : float&;
                               var wtoffline_request__done : bool&)
  if wtoffline_request__unit.empty()
    return
  if wtoffline_request__done
    if wtoffline_request__pending < 0.0 && !wtoffline_request__spawnToken.empty() && act.curTime >= ground_spawn__deadline
      ground_spawn__holding = false
      wtoffline_request__pending = 0.0
      ground_spawn_report_failure(wtoffline_request__spawnToken,"native_timeout")
      destroyEntity(eid)
    return
  if act.curTime < ground_spawn__next
    return
  if ground_spawn__deadline == 0.0
    ground_spawn__deadline = act.curTime+8.0
  wtoffline_request__previousEid = ground_spawn_previous_local()
  if wtoffline_request__kind == "tank"
    var preferred = "{wtoffline_request__target}"
    ground_spawn__radius = ground_spawn_model_radius(wtoffline_request__unit)
    let human = player_get_local()
    let own = human != null ? getOwnedUnit(*human) : null
    let skip = wtoffline_request__initial && own != null && own.eid == wtoffline_request__previousEid ? own.eid : INVALID_ENTITY_ID
    let target = ground_spawn_choose_player(preferred,ground_spawn__alternatives,ground_spawn__radius,eid,skip,ground_spawn__next == 0.0)
    if target.empty()
      if !wtoffline_request__spawnToken.empty() && act.curTime >= ground_spawn__deadline
        ground_spawn_report_failure(wtoffline_request__spawnToken,"spawn_occupied")
        destroyEntity(eid)
        return
      if ground_spawn__next == 0.0
        print("WTOFFLINE GROUND_SPAWN wait human preferred={preferred}\n")
      ground_spawn__next = act.curTime+0.25
      return
    ground_spawn__position = get_area_center_by_name(target)
    ground_spawn__holding = true
    wtoffline_request__target := target
    print("WTOFFLINE GROUND_SPAWN reserved human request={uint(eid)} preferred={preferred} target={target} pos={ground_spawn__position} radius={ground_spawn__radius}\n")
  wtoffline_request__done = true
  wtoffline_request__pending = -1.0
  ground_spawn__deadline = act.curTime+20.0
  using() <| $(var blk : DataBlock)
    add(blk, "object", "player")
    add(blk, "object_type", wtoffline_request__initial ? "isAlive" : "isKilled")
    add(blk, "target", "{wtoffline_request__target}")
    add(blk, "unit_class", wtoffline_request__unit)
    add(blk, "model", wtoffline_request__unit)
    add(blk, "weaponPreset", wtoffline_request__weapon)
    for modification in split(wtoffline_request__mods, ";")
      if !modification.empty()
        add(blk, "modification", modification)
    add(blk, "applyAllMods", false)
    add(blk, "type", wtoffline_request__kind)
    // The native changeUnit parser defaults every omitted ammo count to zero.
    // As in the original tutorial actions, request a full, capacity-clamped load.
    add(blk, "bullets0", wtoffline_request__bullets0)
    add(blk, "bullets1", wtoffline_request__bullets1)
    add(blk, "bullets2", wtoffline_request__bullets2)
    add(blk, "bullets3", wtoffline_request__bullets3)
    add(blk, "bulletsCount0", wtoffline_request__count0)
    add(blk, "bulletsCount1", wtoffline_request__count1)
    add(blk, "bulletsCount2", wtoffline_request__count2)
    add(blk, "bulletsCount3", wtoffline_request__count3)
    if !wtoffline_request__payload.empty()
      if !datablock_load(blk, wtoffline_request__payload)
        ground_spawn__holding = false
        print("WTOFFLINE native spawn payload load failed\n")
        ground_spawn_report_failure(wtoffline_request__spawnToken,"payload_error")
        wtoffline_request__pending = 0.0
        destroyEntity(eid)
        return
    if ground_spawn__holding
      DagorDataBlock::set(blk,"target","{wtoffline_request__target}")
    call_mission_action("changeUnit", blk)
  print("WTOFFLINE native replacement loading unit={wtoffline_request__unit} target={wtoffline_request__target}\n")

// changeUnit queues a resource/creation job. Positioning immediately after that
// call still addresses the old actor. The native init event is the handover.
[es(tag=server, on_appear, on_event=EventUnitDelayedStatusChanged, after=unit_init_completed_es)]
def wtoffline_place_initialized_replacement_es(evt : Event;
                                                eid : EntityId;
                                                unit__missionName : string;
                                                unit__className : string;
                                                unit__ref : UnitRef;
                                                active : bool const?)
  if (active != null && !*active) || unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed
    return
  // Ground and naval initial deployment uses a mission actor named "player".
  // A fixed-wing initial deployment at an airfield can be materialized as an
  // aircraft child actor with a different/empty mission name; it still has the
  // matching class and the airfield target.  Let that case through, then apply
  // the same native placement/ready handshake as the normal player actor.
  if wtoffline_player_actor(unit__missionName) || unit__missionName.empty()
    query() <| $ [es] (wtoffline_request__unit : string; ground_spawn__managed : bool = false; wtoffline_request__target : string;
                        wtoffline_request__airControl : bool;
                        wtoffline_request__payload : string;
                        var wtoffline_request__carrierRequired : bool&;
                        var wtoffline_request__carrierActor : das_string&;
                        wtoffline_request__previousEid : EntityId; var wtoffline_request__readyEid : EntityId&;
                        var wtoffline_request__pending : float&)
      if wtoffline_request__pending != -1.0 || eid == wtoffline_request__previousEid || !ends_with(unit__className, wtoffline_request__unit)
        return
      if !wtoffline_player_actor(unit__missionName)
        if !((wtoffline_request__target == "player_airfield_spawn" || starts_with(wtoffline_request__target, "player_ne_runway_")) && unit__missionName.empty())
          return
      // Set before the action, which can itself dispatch another active event.
      wtoffline_request__readyEid = eid
      if ground_spawn__managed && unit__ref.unit.isGroundModel
        wtoffline_request__pending = -3.0
        return
      wtoffline_request__pending = -2.0
      if !wtoffline_place_requested_carrier(unit__missionName, wtoffline_request__payload, wtoffline_request__carrierRequired, wtoffline_request__carrierActor)
        wtoffline_place_replacement(unit__missionName, wtoffline_request__target, wtoffline_request__airControl)
      print("WTOFFLINE player native init placement target={wtoffline_request__target} pos={unit__ref.unit.pos}\n")
  elif starts_with(unit__missionName, "ally_") || starts_with(unit__missionName, "enemy_")
    query() <| $ [es] (wtoffline_bot__actor : string; ground_spawn__managed : bool = false; wtoffline_bot__target : string;
                        wtoffline_bot__unit : string;
                        var wtoffline_bot__readyEid : EntityId&;
                        wtoffline_bot__done : bool; var wtoffline_bot__pending : float&)
      if !wtoffline_bot__done || wtoffline_bot__pending <= 0.0 || (wtoffline_bot__actor != unit__missionName && "{wtoffline_bot__actor}_0" != unit__missionName)
        return
      if !wtoffline_bot__unit.empty() && !ends_with(unit__className, wtoffline_bot__unit)
        return
      wtoffline_bot__readyEid = eid
      if ground_spawn__managed && unit__ref.unit.isGroundModel
        wtoffline_bot__pending = -2000.0
        return
      wtoffline_bot__pending = -1.0
      wtoffline_place_replacement(unit__missionName, wtoffline_bot__target)
      print("WTOFFLINE AI native init placement actor={unit__missionName} target={wtoffline_bot__target} pos={unit__ref.unit.pos}\n")

def wtoffline_apply_bomb_fuse_type(unit : Unit const?; assault : bool)
  let image = wtoffline_ammo_image_base(unit)
  if image == 0ul
    return
  let weapons = unit.weap
  if weapons == null
    return
  // Version-agnostic bomb fuse mode bridge backed by `offline_native_bridge_common`.
  // Auto-derives WeaponController vtable, WeaponController::bombFuseMode (+0xe0 in 2.61, +0xe1 in 2.62),
  // and Unit::bombFlightTimeMode (+0xb48 in 2.61, +0xae8 in 2.62). Fails closed on mismatch.
  let wcVtbl = wto_das_vtable_rva("weaponController")
  let fuseModeOff = wto_das_global_offset("wcBombFuseModeOffset")
  let flightTimeOff = wto_das_unit_offset("bombFlightTimeMode")
  if wcVtbl == 0ul || fuseModeOff < 0 || flightTimeOff < 0
    return
  unsafe
    let controller = reinterpret<uint64>(weapons)
    if *reinterpret<uint64 const?>(controller) != image + wcVtbl
      return
    let unitBytes = reinterpret<uint64>(unit)
    var controllerMode = reinterpret<uint8?>(controller + uint64(fuseModeOff))
    var flightTimeMode = reinterpret<uint8?>(unitBytes + uint64(flightTimeOff))
    *controllerMode = uint8(assault ? 1 : 0)
    *flightTimeMode = *controllerMode

[es(tag=server)]
def wtoffline_finish_respawn_es(act : UpdateStageInfoAct; var ground_spawn__holding : bool&;
                               wtoffline_request__unit : string;
                               wtoffline_request__spawnToken : string;
                               wtoffline_request__target : string;
                               wtoffline_request__payload : string;
                               wtoffline_request__readyEid : EntityId;
                               wtoffline_request__airControl : bool;
                               wtoffline_request__carrierRequired : bool;
                               wtoffline_request__carrierActor : string;
                               wtoffline_request__initial : bool;
                               var wtoffline_request__pending : float&;
                               var wtoffline_request__controlWindow : float&)
  // Keep the gear down until the request is committed; after that the native
  // ground state owns the gear so normal retraction is not blocked.
  if wtoffline_request__target == "t1_airfield_spawn" && wtoffline_request__pending < 0.0
    query(wtoffline_request__readyEid) <| $ [es] (var plane_net_phys : PlaneActor&)
      plane_net_phys.phys |> flight_model_forceGear(1.0)
  if wtoffline_request__airControl && wtoffline_request__pending == 0.0 && wtoffline_request__controlWindow > 0.0
    wtoffline_request__controlWindow -= act.dt
    var player = player_get_local()
    if player != null
      query(wtoffline_request__readyEid) <| $ [es] (eid : EntityId; unit__ref : UnitRef; unit__className : string)
        if unit__ref.unit != null && unit__ref.unit.isAlive && ends_with(unit__className, wtoffline_request__unit)
          let controlled = getControlledUnit(*player)
          if controlled == null || controlled.eid != eid
            setControlledUnit(*player, eid)
            print("WTOFFLINE native deployment control restored eid={eid}\n")
  if wtoffline_request__pending == -2.0
    query(wtoffline_request__readyEid) <| $ [es] (eid : EntityId; var unit__ref : UnitRef&;
                        unit__missionName : string; unit__className : string)
      if wtoffline_player_actor(unit__missionName) && unit__ref.unit != null && unit__ref.unit.isAlive && ends_with(unit__className, wtoffline_request__unit)
        // A matching live model can exist before placement has finished.
        // Only acknowledge it at the requested native spawn, never at its wreck.
        var displacement = unit__ref.unit.pos - get_area_center_by_name(wtoffline_request__target)
        if wtoffline_request__carrierRequired
          if !wtoffline_at_requested_carrier(unit__ref.unit, wtoffline_request__carrierActor)
            return
          displacement = float3(0.0)
        // Ground and naval spawns snap to their native terrain/water surface.
        let navalStand = starts_with(wtoffline_request__target, "player_native_spawn_boats_") || starts_with(wtoffline_request__target, "player_native_spawn_ships_")
        if wtoffline_request__airControl || navalStand || as_gm(unit__ref.unit) != null || starts_with(wtoffline_request__target, "player_heli_") || (wtoffline_request__target == "player_airfield_spawn" || starts_with(wtoffline_request__target, "player_ne_runway_"))
          displacement.y = 0.0
        if length_sq(displacement) > 400.0
          return
        let infantryReplacement = starts_with(wtoffline_request__spawnToken, "inf-")
        if infantryReplacement && !unit__ref.unit.isHuman
          var inSelectedStand = false
          using() <| $(var selected : DataBlock)
            if (datablock_load(selected, wtoffline_request__payload) && datablock_getStr(selected,"target","") == wtoffline_request__target &&
                datablock_getStr(selected,"offlineEntryToken","") == wtoffline_request__spawnToken &&
                datablock_getStr(selected,"unit_class","") == wtoffline_request__unit)
              let radiusSq = datablock_getReal(selected,"offlineEntryRadiusSq",0.0)
              inSelectedStand = radiusSq > 0.0 && length_sq(displacement.xz) <= radiusSq
          if !inSelectedStand
            return
        if wtoffline_request__airControl || infantryReplacement
          var player = player_get_local()
          if player == null
            return
          if infantryReplacement
            let owned = getOwnedUnit(*player)
            if owned == null || owned.eid != eid
              return
          let controlled = getControlledUnit(*player)
          let sameSquad = infantryReplacement && infantry_holds_squadmate(eid, controlled)
          if !sameSquad && (controlled == null || controlled.eid != eid)
            setControlledUnit(*player, eid)
          let confirmed = getControlledUnit(*player)
          if confirmed == null || (confirmed.eid != eid && !(infantryReplacement && infantry_holds_squadmate(eid, confirmed)))
            return
          // Keep the exact handoff through the queued GUI/HUD activation, not
          // indefinitely; subsequent genuine death/spectating stays native.
          if wtoffline_request__airControl
            wtoffline_request__controlWindow = 0.75
        // WOP: native respawn/changeUnit can inherit the previous vehicle's
        // night-vision render mode. Clear it on every completed respawn, not
        // only the first deployment, before the HUD/view is activated.
        let nvUnit = unit__ref.unit
        let nvBefore = nvUnit.curNightVisionRenderMode
        // Always emit the spawn-time value: when the client shows night vision
        // while this stays 0, the state is restored by the view/camera layer,
        // not by the unit component the server can reset.
        print("WTOFFLINE respawn nv state unit={wtoffline_request__unit} mode={nvBefore} target={wtoffline_request__target}\n")
        if nvBefore != 0
          for attempt in range(0, 8)
            if nvUnit.curNightVisionRenderMode == 0
              break
            nvUnit |> changeNightVisionType()
          print("WTOFFLINE respawn night vision unit={wtoffline_request__unit} before={nvBefore} after={nvUnit.curNightVisionRenderMode}\n")
        if as_gm(unit__ref.unit) == null
          using() <| $(var payload : DataBlock)
            if datablock_load(payload, wtoffline_request__payload)
              let runway = datablock_getStr(payload, "offlineLandRunway", "")
              if !runway.empty() && (wtoffline_request__target == "player_airfield_spawn" || starts_with(wtoffline_request__target, "player_ne_runway_"))
                // Same group-target action as the original fighter missions.
                // It grounds the wheels, sets the parking attitude and clears
                // flight motion for this airframe, including taildraggers.
                using() <| $(var park : DataBlock)
                  add(park, "runwayName", runway)
                  add(park, "objects", "player")
                  add(park, "takeoffInterval", 0.0)
                  call_mission_action("spawnOnAirfield", park)
                print("WTOFFLINE native land runway unit={wtoffline_request__unit} runway={runway}\n")
              let fuel = datablock_getReal(payload, "fuel", -1.0)
              let bombDelay = datablock_getReal(payload, "bombDelayExplosion", -2.0)
              if fuel >= 0.0 || bombDelay >= -1.0
                using() <| $(var settings : DataBlock)
                  add(settings, "object", unit__missionName)
                  if fuel >= 0.0
                    add(settings, "fuel", clamp(fuel, 30.0, 100.0))
                    add(settings, "resetInitialFuel", true)
                  if bombDelay >= -1.0
                    add(settings, "bombDelayExplosion", bombDelay)
                  call_mission_action("unitSetProperties", settings)
              if bombDelay >= -1.0
                wtoffline_apply_bomb_fuse_type(unit__ref.unit, datablock_getBool(payload, "bombAssaultFuse", false))
              if fuel >= 0.0
                print("WTOFFLINE selected spawn fuel unit={wtoffline_request__unit} percent={fuel}\n")
        if starts_with(wtoffline_request__target, "player_heli_") || (wtoffline_request__target == "player_airfield_spawn" || starts_with(wtoffline_request__target, "player_ne_runway_"))
          // The target already contains the prefab's actual parking offset.
          // Do not teleport a live aircraft after it becomes visible.
          print("WTOFFLINE airport stand ready unit={wtoffline_request__unit} target={wtoffline_request__target} pos={unit__ref.unit.pos}\n")
          if (wtoffline_request__target == "player_airfield_spawn" || starts_with(wtoffline_request__target, "player_ne_runway_"))
            query(eid) <| $ [es] (var plane_net_phys : PlaneActor&)
              plane_net_phys.phys |> flight_model_forceGear(1.0)
          if starts_with(wtoffline_request__target, "player_heli_") && !starts_with(wtoffline_request__spawnToken, "inf-")
            var heading = get_area_center_by_name("battle_center") - unit__ref.unit.pos
            heading.y = 0.0
            if length_sq(heading) > 1.0
              let forward = normalize(heading)
              let up = float3(0.0, 1.0, 0.0)
              unit__ref.unit |> setOrientation(forward, up)
        if wtoffline_request__initial
          // Clear an active device before the first deployment hands the unit to the HUD.
          let unit = unit__ref.unit
          let entryNightVision = unit.curNightVisionRenderMode
          if entryNightVision != 0
            for attempt in range(0, 8)
              if unit.curNightVisionRenderMode == 0
                break
              unit |> changeNightVisionType()
            print("WTOFFLINE entry night vision unit={wtoffline_request__unit} before={entryNightVision} after={unit.curNightVisionRenderMode}\n")
        createEntity("wtoffline_combat_record") <| $(init)
          init |> set("wtoffline_event__kind", "spawn_ready")
          init |> set("wtoffline_event__offender", eid)
          init |> set("wtoffline_event__part", wtoffline_request__unit)
          init |> set("wtoffline_event__spawnToken", wtoffline_request__spawnToken)
        if ground_spawn__holding
          ground_spawn__holding = false
          let arrival = unit__ref.unit.pos
          let clear = ground_spawn_clear_at(arrival,ground_spawn_unit_radius(unit__ref.unit),INVALID_ENTITY_ID,eid)
          print("WTOFFLINE GROUND_SPAWN published human eid={uint(eid)} target={wtoffline_request__target} x={arrival.x} y={arrival.y} z={arrival.z} clear={clear}\n")
        wtoffline_request__pending = 0.0
    return

// Original mission actions only: normal helicopter movement to an overhead
// objective. No velocity, orientation, position or collision override is used.
def wtoffline_begin_heli_departure(actor : string; target : string) : bool
  let overhead = "{target}_takeoff"
  using() <| $(var properties : DataBlock)
    add(properties, "object", actor)
    add(properties, "aiEnabled", true)
    add(properties, "enginesEnabled", true)
    add(properties, "takeoffPermission", true)
    add(properties, "stayOnGround", false)
    add(properties, "cannotMove", false)
    add(properties, "lockSpeed", false)
    add(properties, "throttle", 110.0)
    add(properties, "targetAir", false)
    add(properties, "targetGnd", false)
    add(properties, "attack_type", "hold_fire")
    call_mission_action("unitSetProperties", properties)
  if get_area_center_by_name(overhead) == float3(0.0)
    return false
  using() <| $(var move : DataBlock)
    add(move, "object", actor)
    add(move, "target", overhead)
    add(move, "move_type", "move")
    add(move, "follow_target", false)
    add(move, "shouldKeepFormation", false)
    add(move, "shouldKeepAirFormation", false)
    add(move, "fastClimb", false)
    add(move, "destTimeMode", false)
    add(move, "afterburner", starts_with(target, "bot_airfield_"))
    add(move, "waypointReachedDist", 10.0)
    call_mission_action("unitMoveTo", move)
  return true

def wtoffline_heli_departure_clear(position : float3; clearance : float = 30.0) : bool
  let traceStart = float3(position.x, position.y + 1000.0, position.z)
  var traceDistance = 3000.0
  if !tracedown_normalized(traceStart, traceDistance, ETF_LMESH | ETF_HEIGHTMAP | ETF_RI | ETF_RI_PHYS | ETF_STRUCTURES)
    return false
  // Local policy: actual unit center must clear terrain/prefab collision by
  // 30m before horizontal transit or attack. This is not an official AI limit.
  return position.y - (traceStart.y - traceDistance) >= clearance

[es(tag=server, no_order)]
def wtoffline_finish_bot_respawn_es(act : UpdateStageInfoAct; var ground_spawn__holding : bool&;
                                   wtoffline_bot__actor : string;
                                   wtoffline_bot__unit : string;
                                   wtoffline_bot__target : string;
                                   wtoffline_bot__flightPayload : string;
                                   wtoffline_bot__combatSafety : bool;
                                   wtoffline_bot__groundAttack : bool;
                                   var wtoffline_bot__readyEid : EntityId&;
                                   var wtoffline_bot__pending : float&)
  // -1 waits for placement; -2..-47 measures a real departure; -1000 is a
  // failed departure with combat withheld. The existing positive init state
  // remains untouched, so neither waiting nor timeout creates another life.
  let helicopter = starts_with(wtoffline_bot__target, "bot_heli_") && !wtoffline_bot__flightPayload.empty()
  let staged = helicopter || (starts_with(wtoffline_bot__target, "bot_airfield_") && !wtoffline_bot__flightPayload.empty())
  let departing = staged && wtoffline_bot__pending <= -2.0 && wtoffline_bot__pending > -1000.0
  if wtoffline_bot__pending != -1.0 && !departing
    return
  if departing
    wtoffline_bot__pending -= act.dt
    if wtoffline_bot__pending <= -122.0
      wtoffline_bot__pending = -1000.0
      print("WTOFFLINE AI helicopter departure timed out actor={wtoffline_bot__actor} eid={wtoffline_bot__readyEid}; combat withheld\n")
      return
  query() <| $ [es] (eid : EntityId; unit__missionName : string; unit__className : string; unit__ref : UnitRef)
    if (unit__missionName != wtoffline_bot__actor && unit__missionName != "{wtoffline_bot__actor}_0") || unit__ref.unit == null
      return
    if unit__className != wtoffline_bot__unit && !ends_with(unit__className, "/{wtoffline_bot__unit}")
      return
    if !!wtoffline_bot__readyEid && eid != wtoffline_bot__readyEid
      return
    if !unit__ref.unit.isAlive
      if !!wtoffline_bot__readyEid
        ground_spawn__holding = false
        wtoffline_bot__pending = 0.0
        print("WTOFFLINE AI departure stopped by actual death actor={wtoffline_bot__actor} eid={eid}\n")
      return
    if unit__ref.unit.isDelayed
      return
    if !departing
      var displacement = unit__ref.unit.pos - get_area_center_by_name(wtoffline_bot__target)
      if as_gm(unit__ref.unit) != null || as_ship(unit__ref.unit) != null || helicopter || starts_with(wtoffline_bot__target, "bot_airfield_")
        displacement.y = 0.0
      // Placement already acknowledged this exact EID at native init. A fast
      // airborne replacement can travel >20m before this first server update.
      // Retain stand checks for ground departures, not for an airborne jet.
      if (staged || as_gm(unit__ref.unit) != null || wtoffline_bot__flightPayload.empty()) && length_sq(displacement) > 400.0
        return
      wtoffline_bot__readyEid = eid
      if ground_spawn__holding
        ground_spawn__holding = false
        let arrival = unit__ref.unit.pos
        let clear = ground_spawn_clear_at(arrival,ground_spawn_unit_radius(unit__ref.unit),INVALID_ENTITY_ID,eid)
        print("WTOFFLINE GROUND_SPAWN published actor={unit__missionName} eid={uint(eid)} target={wtoffline_bot__target} x={arrival.x} y={arrival.y} z={arrival.z} clear={clear}\n")
      if staged
        if wtoffline_begin_heli_departure(wtoffline_bot__actor, wtoffline_bot__target)
          wtoffline_bot__pending = -2.0
          print("WTOFFLINE AI helicopter departure started actor={wtoffline_bot__actor} eid={eid} pos={unit__ref.unit.pos}\n")
        else
          wtoffline_bot__pending = -1000.0
          print("WTOFFLINE AI helicopter departure unavailable actor={wtoffline_bot__actor} eid={eid}; combat withheld\n")
        return
    elif !wtoffline_heli_departure_clear(unit__ref.unit.pos, helicopter ? 40.0 : 100.0)
      return
    var flightApplied = wtoffline_bot__flightPayload.empty()
    var casBomber = false
    var casRunway = ""
    var casEra = -1
    var flightTarget = ""
    if !wtoffline_bot__flightPayload.empty()
      using() <| $(var actions : DataBlock)
        if datablock_load(actions, wtoffline_bot__flightPayload)
          casBomber = datablock_getBool(actions, "offlineCasBomber", false)
          casRunway = clone_string(datablock_getStr(actions, "offlineCasRunway", ""))
          casEra = datablock_getInt(actions, "offlineCasEra", -1)
          actions |> datablock_for_each_block() <| $(action)
            let name = action.getBlockName
            if name == "unitMoveTo"
              flightTarget = clone_string(datablock_getStr(action, "target", ""))
            if name == "unitSetRoute"
              flightTarget = clone_string(datablock_getStr(action, "route", ""))
            if name == "unitSetProperties" || name == "unitMoveTo" || name == "unitSetRoute" || name == "unitAttackTarget" || name == "unitSetIndication"
              call_mission_action(name, action)
          flightApplied = true
    if staged && !flightApplied
      wtoffline_bot__pending = -1000.0
      print("WTOFFLINE AI helicopter flight payload unavailable actor={wtoffline_bot__actor} eid={eid}; combat withheld\n")
      return
    wtoffline_bot__pending = 0.0
    if starts_with(flightTarget, "bot_nuclear_objective_")
      createEntity("wtoffline_nuclear_sortie") <| $(init)
        init |> set("nuclear_sortie__plane", eid)
        init |> set("nuclear_sortie__poll", act.curTime + 1.0)
      print("WTOFFLINE AI nuclear approach registered actor={wtoffline_bot__actor} eid={eid} objective={flightTarget}\n")
    // A fleet payload is a surface movement order. Do not attach the
    // aircraft-only safety/objective state to a ship replacement.
    if !wtoffline_bot__flightPayload.empty() && as_ship(unit__ref.unit) == null
      query(eid) <| $ [es] (var wtoffline_ai__airSafetyEnabled : bool&;
                              var wtoffline_ai__groundAir : bool&;
                              var wtoffline_ai__airHelicopter : bool&;
                              var wtoffline_ai__groundAttack : bool&;
                              var wtoffline_ai__airZoneBomber : bool&;
                              var wtoffline_ai__era : int&;
                              var wtoffline_ai__casResume : bool&;
                              var wtoffline_ai__airFlightTarget : das_string&;
                              var wtoffline_ai__airAttackTarget : das_string&)
        wtoffline_ai__airSafetyEnabled = wtoffline_bot__combatSafety
        // Only a Ground RB CAS payload carries offlineCasEra. Air Arcade
        // respawns keep their own task and use the same air start as life one.
        wtoffline_ai__groundAir = wtoffline_bot__combatSafety && casEra >= 0
        wtoffline_ai__airHelicopter = helicopter
        wtoffline_ai__groundAttack = wtoffline_bot__groundAttack
        wtoffline_ai__airZoneBomber = casBomber
        if casEra >= 0
          wtoffline_ai__era = casEra
        wtoffline_ai__casResume = wtoffline_ai__groundAir
        wtoffline_ai__airFlightTarget := flightTarget
        wtoffline_ai__airAttackTarget := casRunway
    if helicopter
      print("WTOFFLINE AI helicopter departure cleared actor={wtoffline_bot__actor} eid={eid} pos={unit__ref.unit.pos}\n")
    print("WTOFFLINE AI replacement ready actor={wtoffline_bot__actor} target={wtoffline_bot__target} pos={unit__ref.unit.pos}\n")

[ecs_template]
struct wtoffline_nuclear_sortie
  nuclear_sortie__plane : EntityId = INVALID_ENTITY_ID
  nuclear_sortie__poll : float = 0.0
  nuclear_sortie__report : float = 0.0
  nuclear_sortie__initialAmmo : int = -1
  nuclear_sortie__orders : int = 0
  nuclear_sortie__routeStarted : bool = false

[es(tag=server, no_order)]
def wtoffline_nuclear_objective_es(act : UpdateStageInfoAct; eid : EntityId; nuclear_sortie__plane : EntityId;
                                  var nuclear_sortie__poll, nuclear_sortie__report : float&;
                                  var nuclear_sortie__initialAmmo, nuclear_sortie__orders : int&;
                                  var nuclear_sortie__routeStarted : bool&)
  if act.curTime < nuclear_sortie__poll
    return
  nuclear_sortie__poll = act.curTime + 0.25
  var finished = true
  query(nuclear_sortie__plane) <| $ [es] (var unit__ref : UnitRef; unit__missionName : string)
    let unit = unit__ref.unit
    if unit == null || !unit.isAlive || unit.isDelayed
      return
    if !nuclear_sortie__routeStarted
      nuclear_sortie__routeStarted = true
      let waypoint = unit.army == 1 ? "bot_nuclear_objective_ally" : "bot_nuclear_objective_enemy"
      let altitude = get_area_center_by_name(waypoint).y
      // Reissue the authored course once after the replacement's native
      // respawn. Enduring Confrontation assault routes use this altitude band.
      using() <| $(var route : DataBlock)
        add(route, "object", unit__missionName)
        add(route, "target", waypoint)
        add(route, "follow_target", false)
        add(route, "shouldKeepFormation", false)
        add(route, "fastClimb", false)
        add(route, "altRange", float2(altitude, altitude + 150.0))
        call_mission_action("unitMoveTo", route)
      var navigation = unit.unitTm
      navigation[3] = get_area_center_by_name(waypoint)
      set_destination_way_point(unit__ref.unit, "MOVE_TO", navigation, -1.0)
      // The installed flight tree runs the game's groundAhead/collisionAhead
      // reactions and then resumes flyToPos on this same authored waypoint.
      using() <| $(var behavior : DataBlock)
        add(behavior, "objects", unit__missionName)
        add(behavior, "name", "offlineAirBoundaryTrack")
        call_mission_action("unitLoadBehTree", behavior)
      print("WTOFFLINE AI nuclear flight waypoint actor={unit__missionName} altitude={altitude}\n")
    let ammo = wtoffline_bomb_count(unit)
    if nuclear_sortie__orders > 0 && ammo < nuclear_sortie__initialAmmo
      print("WTOFFLINE AI nuclear payload released actor={unit__missionName} eid={nuclear_sortie__plane} bombs={nuclear_sortie__initialAmmo}->{ammo}\n")
      return
    finished = false
    let zone = get_area_id("bot_nuclear_battle_zone")
    let projected = unit.pos.xz
    let center = get_area_center_by_name("battle_center")
    let onMap = float3(unit.pos.x, center.y, unit.pos.z)
    let inZone = zone >= 0 ? is_in_area(zone, projected) : das_is_in_battle_area(onMap, true, unit.army, 0.0, false, false)
    if act.curTime >= nuclear_sortie__report
      nuclear_sortie__report = act.curTime + 30.0
      print("WTOFFLINE AI nuclear approach actor={unit__missionName} pos={unit.pos} zone={zone} inZone={inZone} bombs={ammo}\n")
    if !inZone || ammo <= 0
      return
    if nuclear_sortie__orders == 0
      nuclear_sortie__initialAmmo = ammo
      using() <| $(var drop : DataBlock)
        add(drop, "object", unit__missionName)
        call_mission_action("unitDropAmmo", drop)
      var floorDistance = 20000.0
      let height = tracedown_normalized(unit.pos, floorDistance, ETF_LMESH | ETF_HEIGHTMAP) ? floorDistance : -1.0
      print("WTOFFLINE AI nuclear objective entered actor={unit__missionName} eid={nuclear_sortie__plane} radarHeight={height}; native drop requested\n")
    elif nuclear_sortie__orders == 1
      // A single mounted-bomb trigger also works for presets handled directly
      // by the aircraft rather than by the mission's group drop command.
      unit_single_shot(unit__ref.unit, int(WeaponTriggerGroups.TRIGGER_GROUP_BOMBS))
    else
      return
    nuclear_sortie__orders++
    nuclear_sortie__poll = act.curTime + 1.0
  if finished
    destroyEntity(eid)

[es(tag=server, on_appear, REQUIRE_NOT=(ground_spawn__managed, inf_sortie__life))]
def wtoffline_bot_change_unit_es(evt : Event;
                                wtoffline_bot__actor : string;
                                wtoffline_bot__target : string;
                                wtoffline_bot__payload : string;
                                wtoffline_bot__unit : string;
                                var wtoffline_bot__pending : float&;
                                var wtoffline_bot__done : bool&)
  if wtoffline_bot__done
    return
  wtoffline_bot__done = true
  using() <| $(var blk : DataBlock)
    if !datablock_load(blk, wtoffline_bot__payload)
      print("WTOFFLINE AI replacement payload unavailable actor={wtoffline_bot__actor}\n")
      return
    if datablock_getBool(blk, "offlineReuseDeadAircraft", false)
      let member = clone_string(datablock_getStr(blk, "object", ""))
      if member != wtoffline_bot__actor && member != "{wtoffline_bot__actor}_0"
        return
      var deadAircraft = false
      var liveAircraft = false
      query() <| $ [es] (unit__missionName : string; unit__className : string; unit__ref : UnitRef)
        if unit__missionName != member || unit__ref.unit == null
          return
        if unit__ref.unit.isAlive
          liveAircraft = true
        elif unit__className == wtoffline_bot__unit || ends_with(unit__className, "/{wtoffline_bot__unit}")
          deadAircraft = true
      if deadAircraft && !liveAircraft
        wtoffline_bot__pending = -1.0
        wtoffline_place_replacement(member, wtoffline_bot__target, true)
        print("WTOFFLINE AI native air rearm requested actor={wtoffline_bot__actor} member={member} target={wtoffline_bot__target}\n")
      return
    call_mission_action("changeUnit", blk)
  print("WTOFFLINE native AI replacement loading actor={wtoffline_bot__actor} target={wtoffline_bot__target}\n")

[es(tag=server, no_order, REQUIRE=ground_spawn__managed)]
def ground_spawn_wtoffline_bot_change_unit_es(act : UpdateStageInfoAct; eid : EntityId; var ground_spawn__holding : bool&; var ground_spawn__radius : float&;
                               var ground_spawn__position : float3&; var ground_spawn__next : float&;
                                wtoffline_bot__unit : string;
                                wtoffline_bot__actor : string;
                                var wtoffline_bot__target : das_string&;
                                wtoffline_bot__payload : string;
                                var wtoffline_bot__done : bool&)
  if wtoffline_bot__done || act.curTime < ground_spawn__next
    return
  using() <| $(var blk : DataBlock)
    if !datablock_load(blk, wtoffline_bot__payload)
      wtoffline_bot__done = true
      print("WTOFFLINE AI replacement payload unavailable actor={wtoffline_bot__actor}\n")
      return
    if datablock_getStr(blk,"type","") == "tank"
      let preferred = "{wtoffline_bot__target}"
      let side = starts_with(wtoffline_bot__actor,"ally_") ? "ally" : starts_with(wtoffline_bot__actor,"enemy_") ? "enemy" : ""
      ground_spawn__radius = ground_spawn_model_radius(wtoffline_bot__unit)
      let target = ground_spawn_choose(preferred,side,ground_spawn__radius,eid,INVALID_ENTITY_ID,ground_spawn__next == 0.0)
      if target.empty()
        if ground_spawn__next == 0.0
          print("WTOFFLINE GROUND_SPAWN wait actor={wtoffline_bot__actor} preferred={preferred}\n")
        ground_spawn__next = act.curTime+0.25
        return
      ground_spawn__holding = true
      ground_spawn__position = get_area_center_by_name(target)
      wtoffline_bot__target := target
      DagorDataBlock::set(blk,"target",target)
      print("WTOFFLINE GROUND_SPAWN reserved actor={wtoffline_bot__actor} preferred={preferred} target={target} pos={ground_spawn__position} radius={ground_spawn__radius}\n")
    wtoffline_bot__done = true
    call_mission_action("changeUnit", blk)
    print("WTOFFLINE native AI replacement loading actor={wtoffline_bot__actor} target={wtoffline_bot__target}\n")

[es(tag=server, on_appear)]
def wtoffline_bleed_team_tickets_es(evt : Event; eid : EntityId;
                                   wtoffline_tickets__team : int;
                                   wtoffline_tickets__amount : int;
                                   wtoffline_tickets__percent : bool;
                                   wtoffline_tickets__valueVar : string;
                                   wtoffline_tickets__allowBuilder : bool)
  if (wtoffline_tickets__team == 1 || wtoffline_tickets__team == 2) && wtoffline_tickets__amount > 0
    if wtoffline_tickets__allowBuilder
      using() <| $(var blk : DataBlock)
        add(blk, "team", wtoffline_tickets__team == 1 ? "A" : "B")
        add(blk, "valueSystem", wtoffline_tickets__percent ? "percentage" : "amount")
        add(blk, "value", -wtoffline_tickets__amount)
        if !wtoffline_tickets__valueVar.empty()
          add(blk, "var", wtoffline_tickets__valueVar)
        add(blk, "ignoreSingleMissions", false)
        call_mission_action("gameMPChangeScore", blk)
    else
      change_mp_tickets_for_team(wtoffline_tickets__team, -wtoffline_tickets__amount)
  destroyEntity(eid)

[es(tag=server, on_appear)]
def wtoffline_end_matched_battle_es(evt : Event; wtoffline_end__won : bool; wtoffline_end__debriefingDelay : int)
  print("WTOFFLINE native mission completion won={wtoffline_end__won} debriefDelay={wtoffline_end__debriefingDelay}\n")
  using() <| $(var blk : DataBlock)
    add(blk, "timer", false)
    add(blk, "debriefingTimer", wtoffline_end__debriefingDelay)
    call_mission_action(wtoffline_end__won ? "missionCompleted" : "missionFailed", blk)

[es(tag=server)]
def wtoffline_ai_retaliation_es(evt : EventUnitDamage;
                               eid : EntityId;
                               wtoffline_ai__enabled : bool;
                               var wtoffline_ai__attacker : EntityId&;
                               var wtoffline_ai__alertTime : float&;
                               var wtoffline_ai__think : float&)
  if wtoffline_ai__enabled && evt.damage > 0.0 && !!evt.offender.eid && evt.offender.eid != eid
    wtoffline_ai__attacker = evt.offender.eid
    wtoffline_ai__alertTime = 8.0
    // Reconsider an actual damaging attacker on the next simulation update.
    // Native visibility, weapon traverse, reload and accuracy remain in charge.
    wtoffline_ai__think = 0.0

// The user's updated ground policy removes report/hearing-driven pre-aim.
// Close-range turret acquisition below replaces it, still using the original
// visibility-aware aimer and never rotating a vehicle or manufacturing a hit.

// Ask the original repair/extinguisher systems to perform the action. Their
// module, consumable, cooldown and damaged-part checks remain authoritative.
[es(tag=server, no_order)]
def wtoffline_ai_service_es(act : UpdateStageInfoAct; eid : EntityId;
                            unit__missionName : string; task_speed__ordinary : bool; task_speed__gearing : float2;
                            var unit__ref : UnitRef&; wtoffline_ai__enabled : bool;
                            var wtoffline_ai__serviceThink : float&;
                            var wtoffline_ai__servicing : bool&;
                            var wtoffline_ai__repairAssisted : bool&;
                            var wtoffline_ai__routeGoal : int&;
                            var ground_ai__repairUntil : float&; var ground_ai__repairMoved : bool&;
                            ground_ai__lastSeen : float; ground_ai__seenPosition : float3;
                            wtoffline_ai__persona : int; wtoffline_ai__antiAir : bool;
                            wtoffline_ai__leftTrackBroken : bool;
                            wtoffline_ai__rightTrackBroken : bool;
                            fire_damage__isBurn : bool;
                            repair_system_remaining_repair_time : float;
                            repair_system_delay_time_to_repair : float;
                            repair_system_state : uint;
                            repair_system_speed_multiplier : float;
                            repair_system_repair_hp_multiplier : float;
                            repair_system_parts_id : PartIdList;
                            repair_system_parts_state : UInt32List;
                            repair_system_parts_hp : Point4List)
  if !wtoffline_ai__enabled || unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed || as_gm(unit__ref.unit) == null
    return
  if repair_system_remaining_repair_time > 0.0 && get_flag(repair_system_state, RepairState.HAS_REPAIR_ASSISTANT)
    wtoffline_ai__repairAssisted = true
  wtoffline_ai__serviceThink -= act.dt
  if wtoffline_ai__serviceThink > 0.0
    return
  let adaptive = task_speed__ordinary && !wtoffline_ai__antiAir && !unit__ref.unit.isHumanPlayer
  wtoffline_ai__serviceThink = adaptive ? 0.5 : 2.0
  let needsRepair = is_repair_needed(unit__ref.unit, repair_system_state,
    repair_system_speed_multiplier, repair_system_repair_hp_multiplier,
    repair_system_parts_id, repair_system_parts_state, repair_system_parts_hp,
    true, true, false, false) // Native can_start_repair uses full_repair=false.
  let busy = repair_system_remaining_repair_time > 0.0 || repair_system_delay_time_to_repair > 0.0
  let broken = wtoffline_ai__leftTrackBroken || wtoffline_ai__rightTrackBroken
  let immobilized = adaptive ? broken : wtoffline_ai__leftTrackBroken && wtoffline_ai__rightTrackBroken
  var movingToCover = false
  if adaptive
    let unit = unit__ref.unit
    if !needsRepair || busy || fire_damage__isBurn || immobilized
      ground_ai__repairUntil = -1.0
      ground_ai__repairMoved = false
    elif act.curTime-ground_ai__lastSeen < 6.0 && !wtoffline_ai__servicing
      var mobile = false
      query(unit.eid) <| $ [es] (vehicle_net_phys : VehiclePhysActor)
        assume damage = vehicle_net_phys.phys.currentState.damageState
        let intact = !damage.trackLBroken && !damage.trackRBroken
        mobile = damage.allowMoveControl && intact && damage.driverReadyness > 0.0 && damage.engineReadyness > 0.0
      let observer = unit.pos+float3(0.0,ground_ai_hull(unit).z,0.0)
      if mobile && ground_ai_visible(observer,ground_ai__seenPosition)
        if ground_ai__repairUntil < 0.0
          ground_ai__repairUntil = act.curTime+(wtoffline_ai__persona >= 3 ? 6.0 : 4.0)
        movingToCover = act.curTime < ground_ai__repairUntil
  let servicing = fire_damage__isBurn || immobilized || busy || (needsRepair && !movingToCover)
  if servicing != wtoffline_ai__servicing
    using() <| $(var blk : DataBlock)
      add(blk, "object", unit__missionName)
      add(blk, "lockSpeed", servicing)
      let ordinary = task_speed__ordinary && !unit__ref.unit.isHumanPlayer
      let speed = servicing ? 0.0 : ordinary ? mission_drive_cruise(unit__ref.unit,task_speed__gearing.x,adaptive ? 0.93 : 0.85)*3.6 : 70.0
      if servicing || speed > 0.0
        add(blk, "speed", speed)
      call_mission_action("unitSetProperties", blk)
  if servicing
    set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)
    if fire_damage__isBurn
      sendEvent(eid, EventExtinguishSystemSetActive(active = true))
    elif needsRepair && repair_system_remaining_repair_time <= 0.0 && repair_system_delay_time_to_repair <= 0.0
      sendEvent(eid, EventRepairSystemRequestRepair(repair = true))
  elif wtoffline_ai__servicing
    // Re-plan once after service instead of leaving a halted vehicle forever.
    wtoffline_ai__routeGoal = -1
  wtoffline_ai__servicing = servicing

[es(tag=server)]
def wtoffline_ai_repair_complete_es(evt : EventRepairSystemOnStopRepair; eid : EntityId;
                                   wtoffline_ai__enabled : bool;
                                   var wtoffline_ai__leftTrackBroken : bool&;
                                   var wtoffline_ai__rightTrackBroken : bool&;
                                   var wtoffline_ai__repairAssisted : bool&)
  if !wtoffline_ai__enabled
    return
  if !evt.notFinished
    wtoffline_ai__leftTrackBroken = false
    wtoffline_ai__rightTrackBroken = false
  if !evt.notFinished && wtoffline_ai__repairAssisted
    createEntity("wtoffline_combat_record") <| $(init)
      init |> set("wtoffline_event__kind", "repair_assisted")
      init |> set("wtoffline_event__victim", eid)
      init |> set("wtoffline_event__offender", eid)
  wtoffline_ai__repairAssisted = false

// Apply configuration in the server world, including after a native changeUnit.
[es(tag=server, no_order)]
def wtoffline_configure_ai_es(act : UpdateStageInfoAct;
                              wtoffline_config__actor : string;
                              wtoffline_config__persona : int;
                              wtoffline_config__era : int;
                              wtoffline_config__antiAir : bool;
                              wtoffline_config__formationSlot : int;
                              wtoffline_config__hideIndication : bool;
                              var wtoffline_config__done : bool&)
  if wtoffline_config__done
    return
  query() <| $ [es] (eid : EntityId; unit__missionName : string; unit__ref : UnitRef;
                      task_speed__ordinary : bool = false;
                      var wtoffline_ai__enabled : bool&;
                      var wtoffline_ai__persona : int&;
                      var wtoffline_ai__era : int&;
                      var wtoffline_ai__formationSlot : int&;
                      var wtoffline_ai__antiAir : bool&)
    if unit__missionName != wtoffline_config__actor || unit__ref.unit == null || !unit__ref.unit.isAlive
      return
    wtoffline_ai__enabled = true
    wtoffline_ai__persona = wtoffline_config__persona
    wtoffline_ai__era = wtoffline_config__era
    wtoffline_ai__antiAir = wtoffline_config__antiAir
    wtoffline_ai__formationSlot = wtoffline_config__formationSlot
    wtoffline_config__done = true
    using() <| $(var blk : DataBlock)
      add(blk, "object", unit__missionName)
      // These are the native unitSetProperties names. Actor import instead
      // calls its RI switch props.moveSysTraceRI; that name is ignored here.
      add(blk, "movementTraceRI", true)
      add(blk, "avoidObstacles", true)
      // Preserve native building tracing/obstacle routing and full physics.
      // The extra predictive avoidance repeatedly brakes tanks near static RI.
      add(blk, "advancedCollisionAvoidance", as_gm(unit__ref.unit) == null)
      add(blk, "ignoreCollisions", false)
      if as_gm(unit__ref.unit) != null && (!task_speed__ordinary || !wtoffline_ai__antiAir)
        add(blk, "destroyRIByCollision", true)
      add(blk, "aiOrBotCanUseRepair", true)
      call_mission_action("unitSetProperties", blk)
    var configuredGround = as_gm(unit__ref.unit)
    if configuredGround != null
      // Bind the native setting to this spawned roster unit. Applying the
      // full unit_init_params template here would reset unrelated parameters.
      addSubTemplate(eid, "wtoffline_ground_bot_physics+wtoffline_ground_clearance") <| $(var init : ComponentsInitializer)
        set(init, "setting__forcePlayerPhysics", true)
        set(init, "ground_clear__until", 0.0)
      // As in the shipped nuclear-escalation convoy controller, make a living
      // ground vehicle an obstacle for other native AI movement systems.
      static_if typeinfo has_field<isObstacle>(type<GroundMoveSystem>)
        if configuredGround.moveSys != null
          configuredGround.moveSys.isObstacle = true
    if wtoffline_config__hideIndication
      using() <| $(var blk : DataBlock)
        add(blk, "target", unit__missionName)
        add(blk, "set", false)
        call_mission_action("unitSetIndication", blk)
    if wtoffline_config__antiAir
      using() <| $(var blk : DataBlock)
        add(blk, "object", unit__missionName)
        add(blk, "accuracy", 0.45)
        add(blk, "effShootingRate", 0.45)
        call_mission_action("unitSetProperties", blk)
    let ground = as_gm(unit__ref.unit) != null
    print("WTOFFLINE native AI configured actor={unit__missionName} aa={wtoffline_ai__antiAir} ground={ground} delayed={unit__ref.unit.isDelayed} pos={unit__ref.unit.pos}\n")

[es(tag=server, on_appear, after=gm_force_player_physics_es, REQUIRE=wtoffline_ground_bot_physics)]
def wtoffline_ground_physics_applied_es(evt : Event; unit__missionName : string; setting__forcePlayerPhysics : bool)
  print("WTOFFLINE ground physics setting actor={unit__missionName} requestedPlayerPhysics={setting__forcePlayerPhysics}\n")

[es(tag=server, no_order)]
def ground_contact_observe_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string;
                              wtoffline_ai__enabled : bool; wtoffline_ai__formationSlot : int;
                              setting__forcePlayerPhysics : bool = false;
                              wtoffline_ai__servicing : bool; wtoffline_ai__routeDistance : float;
                              wtoffline_ai__routeGoal : int; ground_ai__driveState : int;
                              var ground_contact__nextSample : float&)
  if !GROUND_CONTACT_TRACE || !wtoffline_ai__enabled || act.curTime < ground_contact__nextSample
    return
  let unit = unit__ref.unit
  if unit == null || unit.isHumanPlayer || !unit.isAlive || as_gm(unit) == null
    return
  ground_contact__nextSample = act.curTime+0.48+float(wtoffline_ai__formationSlot%5)*0.014
  let gm = as_gm(unit)
  let hull = unit.unitTm * gm.bodyBoundingBox
  let speed = length(ground_ai_flat(unit.vel))
  var terrain = unit.pos
  let supported = ground_ai_surface(unit.pos,terrain,12.0,90.0)
  let height = supported ? unit.pos.y-terrain.y : -999.0
  let sampleStructure = !unit.isDelayed && (speed <= 1.0 || height > 1.4)
  var bodies = -1
  var shape = false
  var structureContact = false
  var maxDepth = 0.0
  var canMove = false
  var driver = -1.0
  var engine = -1.0
  var throttle = 0.0
  query(unit.eid) <| $ [es] (vehicle_net_phys : VehiclePhysActor)
    assume state = vehicle_net_phys.phys.currentState
    bodies = vehicle_phys_getCollisionObjectsCount(vehicle_net_phys.phys)
    canMove = state.damageState.allowMoveControl
    engine = state.damageState.engineReadyness
    driver = state.damageState.driverReadyness
    throttle = state.throttle
    if bodies > 0
      let collider = vehicle_phys_getCollisionObject(vehicle_net_phys.phys,0)
      shape = collider != null
      if shape && sampleStructure
        structureContact = test_collision_ri(*collider,hull) <| $(contacts)
          for contact in contacts
            maxDepth = max(maxDepth,abs(contact.depth))
  var underBuilding = false
  if supported && sampleStructure
    underBuilding = ground_ai_under_structure(terrain,18.0,18.0)
  var playerOverlap = false
  var playerMps = -1.0
  let local = player_get_local()
  if local != null
    let player = getControlledUnit(*local)
    if player != null && player.isAlive && as_gm(player) != null
      if length_sq(player.pos-unit.pos) < 225.0
        playerMps = length(ground_ai_flat(player.vel))
        playerOverlap = (player.unitTm * as_gm(player).bodyBoundingBox) & hull
  print("WTOFFLINE GROUND_CONTACT t={act.curTime} actor={unit__missionName} eid={uint(unit.eid)} delayed={unit.isDelayed} loading={unit.isLoading} requestedPhys={setting__forcePlayerPhysics} bodies={bodies} shape={shape} move={canMove} engine={engine} driver={driver} throttle={throttle} speed={speed} pos={unit.pos} terrainGap={height} roof={underBuilding} sampledRI={sampleStructure} riContact={structureContact} depth={maxDepth} servicing={wtoffline_ai__servicing} route={wtoffline_ai__routeGoal} distance={wtoffline_ai__routeDistance} state={ground_ai__driveState} playerOverlap={playerOverlap} playerMps={playerMps}\n")

[es(tag=server)]
def ground_ai_scenery_destroyed_es(evt : EventRendInstDestroyed)
  if GROUND_CONTACT_TRACE
    print("WTOFFLINE GROUND_PROP destroyed handle={evt.riexHandle} pos={evt.pos}\n")
  query() <| $ [es] (unit__ref : UnitRef; unit__missionName : string; wtoffline_ai__enabled : bool;
      ground_ai__avoid : float3; var ground_ai__avoidUntil : float&; var wtoffline_ai__routeThink : float&)
    let unit = unit__ref.unit
    if (!wtoffline_ai__enabled || ground_ai__avoidUntil <= 0.0 || unit == null || !unit.isAlive ||
        ground_ai_distance(unit.pos,evt.pos) > 30.0 || length_sq(evt.pos-ground_ai__avoid) > square(1.8))
      return
    // Invalidate the old obstruction. The normal route planner still traces
    // the full hull and checks traffic before issuing any new movement.
    ground_ai__avoidUntil = 0.0
    wtoffline_ai__routeThink = 0.0
    if GROUND_CONTACT_TRACE
      print("WTOFFLINE GROUND_PROP avoidance_recheck actor={unit__missionName} handle={evt.riexHandle} pos={evt.pos}\n")

[es(tag=server)]
def ground_ai_scenery_offender_es(evt : EventRiExtraDestroyed; ri_extra : RiExtraComponent)
  if GROUND_CONTACT_TRACE
    print("WTOFFLINE GROUND_PROP offender handle={ri_extra.handle} eid={uint(evt.offenderEid)}\n")

[es(tag=server)]
def wtoffline_capture_owner_es(evt : EventZoneCaptured;
                               wtoffline_map__capture0 : string;
                               wtoffline_map__capture1 : string;
                               wtoffline_map__capture2 : string;
                               var wtoffline_map__owner0 : int&;
                               var wtoffline_map__owner1 : int&;
                               var wtoffline_map__owner2 : int&)
  if !wtoffline_map__capture0.empty() && evt.areaId == get_area_id(wtoffline_map__capture0)
    wtoffline_map__owner0 = int(evt.army)
  if !wtoffline_map__capture1.empty() && evt.areaId == get_area_id(wtoffline_map__capture1)
    wtoffline_map__owner1 = int(evt.army)
  if !wtoffline_map__capture2.empty() && evt.areaId == get_area_id(wtoffline_map__capture2)
    wtoffline_map__owner2 = int(evt.army)

let GROUND_CONTEST_REDEPLOY = 12.0

[es(tag=server, no_order)]
def ground_ai_capture_contest_es(act : UpdateStageInfoAct;
    wtoffline_map__capture0, wtoffline_map__capture1, wtoffline_map__capture2 : string;
    var wtoffline_map__contest0, wtoffline_map__contest1, wtoffline_map__contest2 : float&;
    var wtoffline_map__contestUpdated : float&)
  let elapsed = act.curTime-wtoffline_map__contestUpdated
  if elapsed < 0.75
    return
  wtoffline_map__contestUpdated = act.curTime
  let captures = fixed_array(wtoffline_map__capture0,wtoffline_map__capture1,wtoffline_map__capture2)
  var times = fixed_array(wtoffline_map__contest0,wtoffline_map__contest1,wtoffline_map__contest2)
  var occupants = fixed_array(0,0,0)
  var heights = fixed_array(0.0,0.0,0.0)
  for index in range(0,3)
    if !captures[index].empty()
      heights[index] = get_area_center_by_name(captures[index]).y
  query() <| $ [es] (unit__ref : UnitRef; unit__missionName : string)
    let actor = unit__ref.unit
    if actor == null || !actor.isAlive || actor.isDelayed || actor.isLoading || !actor.isGroundModel
      return
    if actor.army < 1 || actor.army > 2 || (!wtoffline_player_actor(unit__missionName) && !starts_with(unit__missionName,"ally_") && !starts_with(unit__missionName,"enemy_"))
      return
    let side = actor.army == 1 ? 1 : 2
    for index in range(0,3)
      let footprint = float3(actor.pos.x,heights[index],actor.pos.z)
      if !captures[index].empty() && occupants[index] != 3 && is_in_mission_area(footprint,captures[index])
        occupants[index] |= side
  for index in range(0,3)
    let previous = times[index]
    times[index] = occupants[index] == 3 ? previous+min(elapsed,1.0) : 0.0
    if GROUND_AI_TRACE && ((previous == 0.0) != (times[index] == 0.0) || (previous < GROUND_CONTEST_REDEPLOY && times[index] >= GROUND_CONTEST_REDEPLOY))
      print("WTOFFLINE GROUND_AI contest goal={index} t={act.curTime} duration={times[index]} sides={occupants[index]}\n")
  wtoffline_map__contest0 = times[0]
  wtoffline_map__contest1 = times[1]
  wtoffline_map__contest2 = times[2]

def wtoffline_ground_wall(low, high, direction : float3; distance, crushMass : float;
                          clearing : Unit const? = null; now : float = 0.0) : bool
  let flags = crushMass > 0.0 ? GROUND_AI_CRUSH_SCENERY_FLAGS : GROUND_AI_SCENERY_FLAGS
  if (!rayhit_normalized(low,direction,distance,flags,-1) ||
      !rayhit_normalized(high,direction,distance,flags,-1))
    return false
  if crushMass <= 0.0
    if clearing != null
      ground_clear_offer_ray(clearing,low,direction,distance,now)
    return true
  var crush = GroundAiCrushable()
  var lowHit, highHit : float3
  let blocked = (ground_ai_scenery_ray(low,direction,distance,low,crushMass,crush,lowHit,false) &&
      ground_ai_scenery_ray(high,direction,distance,high,crushMass,crush,highHit,false))
  if blocked && clearing != null
    ground_clear_offer(clearing,lowHit,direction,now)
  return blocked

// Test a tank-width corridor in short terrain-following segments. A clear
// line between two elevated endpoints alone would miss a low wall or a dip.
def wtoffline_ground_corridor(start : float3; heading : float3; distance, halfWidth, crushMass : float;
                              var finish : float3&; clearing : Unit const? = null; now : float = 0.0) : bool
  let flank = float3(-heading.z * halfWidth, 0.0, heading.x * halfWidth)
  var previous = start
  for segment in range(1, 5)
    let sample = start + heading * (distance * float(segment) * 0.25)
    let origin = float3(sample.x, previous.y + 40.0, sample.z)
    var drop = 90.0
    if !tracedown_normalized(origin, drop, ETF_LMESH | ETF_HEIGHTMAP)
      return false
    let next = float3(sample.x, origin.y - drop + 0.5, sample.z)
    if abs(next.y - previous.y) > distance * 0.25 * 0.55 + 0.4
      return false
    let delta = next - previous
    let len = length(delta)
    if len < 0.1
      return false
    let direction = delta / len
    for edge in range(-1, 2)
      let low = previous + flank * float(edge)
      let high = low + float3(0.0, 1.2, 0.0)
      // Two body-height samples distinguish a solid wall/container from a
      // crushable low fence. A single turret-height ray misses lower floors.
      if wtoffline_ground_wall(low,high,direction,len,crushMass,clearing,now)
        return false
    previous = next
  finish = previous
  return true

def ground_ai_parking(unit : Unit const?; name : string; center : float3; radius : float;
                      hull : float3; slot : int; var parking : float3&) : bool
  let facing = normalize(ground_ai_flat(unit.unitTm[0]))
  for step in range(0, 10)
    let angle = float((slot*3+step) % 12)*0.5235988
    let spread = min(max(0.0,radius-hull.x-1.0),max(3.0,radius*0.53))
    let offset = step == 9 ? float3(0.0) : float3(cos(angle),0.0,sin(angle))*spread
    let point = float3(center.x,unit.pos.y,center.z)+offset
    let footprint = float3(point.x,center.y,point.z)
    if !name.empty() && !is_in_mission_area(footprint,name)
      continue
    if ground_ai_site(unit,point,facing,hull,parking)
      return true
  return false

let GROUND_ROLE_CAPTURE = 0
let GROUND_ROLE_SUPPORT = 1
let GROUND_ROLE_FLANK = 2
let GROUND_ROLE_GUARD = 3

def ground_ai_approach_length(unit : Unit const?; destination, hull : float3) : float
  let delta = ground_ai_flat(destination-unit.pos)
  let direct = length(delta)
  if direct < 1.0
    return direct
  let heading = delta/direct
  // The ETA only estimates the route. The movement controller separately
  // checks the complete hull, terrain and destructible scenery.
  let eye = unit.pos+float3(0.0,max(0.65,hull.z*0.55),0.0)
  if !rayhit_normalized(eye,heading,min(direct,38.0),GROUND_AI_SCENERY_FLAGS,-1)
    return direct
  if pathfinder_is_loaded()
    var measured = FLT_MAX
    let extent = float3(hull.y+0.55,hull.z+7.0,hull.y+0.55)
    let result = find_path(unit.pos,destination,extent,5.0,0.25) <| $(points)
      if length(points) < 2 || length(points) > 1024 || ground_ai_distance(points[length(points)-1],destination) > 8.0
        return
      var previous = unit.pos
      var metres = 0.0
      for point in points
        metres += ground_ai_distance(previous,point)
        previous = point
      measured = max(direct,metres)
    if result == FindPathResult.FPR_FULL
      return measured
  return FLT_MAX

def ground_ai_stage_position(unit : Unit const?; center : float3; radius : float; hull : float3;
                              slot, role : int; var parking : float3&) : bool
  let toward = ground_ai_flat(center-unit.pos)
  let forward = length_sq(toward) > 1.0 ? normalize(toward) : normalize(ground_ai_flat(unit.unitTm[0]))
  let lateral = float3(-forward.z,0.0,forward.x)
  let side = slot%2 == 0 ? 1.0 : -1.0
  let backup = min(38.0,max(12.0,radius*0.45))
  for attempt in range(0,3)
    let cross = attempt == 0 ? side : attempt == 1 ? -side : 0.0
    if role == GROUND_ROLE_FLANK && cross == 0.0
      break
    let sidePosition = lateral*cross*(radius+backup)-forward*(radius*0.35)
    let rearPosition = -forward*(radius+backup)+lateral*cross*(8.0+float(slot%4)*4.0)
    let offset = role == GROUND_ROLE_FLANK ? sidePosition : rearPosition
    let point = center+offset
    var destination = point
    if !ground_ai_site(unit,point,forward,hull,destination)
      continue
    let direct = ground_ai_distance(unit.pos,destination)
    let span = ground_ai_approach_length(unit,destination,hull)
    if role == GROUND_ROLE_FLANK && span > direct*1.6+25.0
      continue
    if role == GROUND_ROLE_SUPPORT && span == FLT_MAX
      continue
    parking = destination
    return true
  return false

def ground_ai_route_candidate(unit : Unit const?; goal : float3; hull : float3; radius, horizon : float;
                              avoid : float3; avoidActive : bool; mass : float;
                              var waypoint : float3&; var crush : GroundAiCrushable&; clearAt : float = -1.0;
                              tankRoute : bool = false) : bool
  let delta = ground_ai_flat(goal-unit.pos)
  let span = min(horizon,length(delta))
  if span < 1.0
    return false
  let dir = normalize(delta)
  let facing = normalize(ground_ai_flat(unit.unitTm[0]))
  let turn = dot(facing,dir)
  if tankRoute && !avoidActive && turn < -0.10
    return false
  let lateral = abs(facing.x*dir.z-facing.z*dir.x)
  if radius > 0.0 && ((turn < 0.0 && span < 2.0*radius) || span < 2.0*radius*lateral)
    return false
  // Accumulate the additional width swept by the hull corner during a turn.
  var clearance = hull
  clearance.y += min(hull.x*0.45,hull.x*lateral*0.40)
  if avoidActive
    let relative = ground_ai_flat(avoid-unit.pos)
    let along = dot(relative,dir)
    let inLane = length_sq(relative-dir*along) < (clearance.y+0.8)*(clearance.y+0.8)
    if along > 0.4 && along < span+hull.x && inLane
      return false
  var hit = unit.pos
  if (tankRoute ? ground_ai_wreck(unit,dir,span,hit) : ground_ai_traffic(unit,dir,min(span,5.0)))
    return false
  var found = GroundAiCrushable()
  var finish = unit.pos
  // A waypoint is the hull centre. Reserve space for the nose and swept
  // outer corner before approving it, including at a short corner handoff.
  let nose = tankRoute ? hull.x+0.45 : 0.0
  if tankRoute
    clearance.y += 0.22
  if !ground_ai_corridor(unit,dir,span+nose,clearance,finish,hit,mass,found)
    if clearAt >= 0.0
      ground_clear_offer(unit,hit,dir,clearAt)
    return false
  if tankRoute && !ground_ai_surface(finish-dir*nose,finish,3.0,7.0)
    return false
  waypoint = finish
  crush = found
  return true

def ground_ai_lane_occupancy(unit : Unit const?; goal, hull : float3) : float
  let delta = ground_ai_flat(goal-unit.pos)
  let span = min(length(delta),34.0)
  if span < 6.0
    return 0.0
  let heading = normalize(delta)
  var cost = 0.0
  query() <| $ [es] (unit__ref aka neighbour : UnitRef)
    let other = neighbour.unit
    if (other == null || other.eid == unit.eid || !other.isAlive || other.isDelayed || other.isLoading ||
        as_gm(other) == null || abs(other.pos.y-unit.pos.y) > 4.0)
      return
    let offset = ground_ai_flat(other.pos-unit.pos)
    let along = dot(offset,heading)
    if along < hull.x || along > span || length_sq(offset) > (span+5.0)*(span+5.0)
      return
    let side = float3(-heading.z,0.0,heading.x)
    let width = hull.y+ground_ai_projected_width(ground_ai_footprint(other),side)+0.55
    if abs(dot(offset,side)) < width
      cost += 2.0-along/span
  return cost

def ground_ai_open_lane(unit : Unit const?; routePoint, hull : float3; radius, mass : float; slot : int;
                        var waypoint : float3&; var crush : GroundAiCrushable&) : bool
  let offset = ground_ai_flat(routePoint-unit.pos)
  let span = length(offset)
  if span < 15.0
    return false
  var cost = ground_ai_lane_occupancy(unit,routePoint,hull)
  if cost <= 0.0
    return false
  let heading = offset/span
  let side = float3(-heading.z,0.0,heading.x)*(slot%2 == 0 ? 1.0 : -1.0)
  let advance = min(span*0.70,24.0)
  let separation = clamp(hull.y*2.8+2.0,5.5,9.0)
  var found = false
  for sign in fixed_array(1.0,-1.0)
    let aim = unit.pos+heading*advance+side*(sign*separation)
    var candidate = aim
    var candidateCrush = GroundAiCrushable()
    if !ground_ai_route_candidate(unit,aim,hull,radius,34.0,unit.pos,false,mass,candidate,candidateCrush,-1.0,true)
      continue
    let candidateCost = ground_ai_lane_occupancy(unit,candidate,hull)
    if candidateCost+0.5 >= cost
      continue
    let merge = ground_ai_flat(routePoint-candidate)
    let mergeSpan = length(merge)
    var finish = candidate
    var hit = candidate
    var mergeCrush = GroundAiCrushable()
    if mergeSpan < 3.0 || !ground_ai_corridor_from(unit,candidate,merge/mergeSpan,mergeSpan,hull,finish,hit,mass,mergeCrush)
      continue
    waypoint = candidate
    crush = candidateCrush
    cost = candidateCost
    found = true
    if cost <= 0.0
      break
  return found

def ground_ai_detour(unit : Unit const?; goal : float3; hull : float3; radius : float; avoid : float3;
                     avoidActive : bool; mass : float; var waypoint : float3&; var crush : GroundAiCrushable&) : bool
  if !pathfinder_is_loaded()
    return false
  var usable = false
  let extent = float3(hull.y+0.55,hull.z+7.0,hull.y+0.55)
  let result = find_path(unit.pos,goal,extent,5.0,0.25) <| $(points)
    if length(points) < 2 || length(points) > 1024
      return
    if ground_ai_distance(points[length(points)-1],goal) > 7.0
      return
    for point in points
      let dist = ground_ai_distance(unit.pos,point)
      if usable && dist > 22.0
        break
      if dist >= 4.0 && ground_ai_route_candidate(unit,point,hull,radius,45.0,avoid,avoidActive,mass,waypoint,crush)
        usable = true
  return usable && result == FindPathResult.FPR_FULL

let GROUND_NAV_POINTS = 24
let GROUND_NAV_SLOTS_PER_TEAM = 64

struct GroundDriveRoute
  actor : EntityId = INVALID_ENTITY_ID
  goal : float3
  points : float3[GROUND_NAV_POINTS]
  count, next, source : int
  plannedAt, retryAt : float
  laneCheckAt : float
  stalledAt, stalledDirection : float3
  stalledUntil : float
  steering : GroundR3State
  physical, steeringReported, yielding : bool

// Ground movement runs on the server update thread. The full entity ID also
// distinguishes a replacement vehicle reusing the same formation slot.
var @safe_when_uninitialized ground_drive_routes : GroundDriveRoute[128]

def ground_nav_reset(var route : GroundDriveRoute&; actor : EntityId; goal : float3; now : float)
  route.actor = actor
  route.goal = goal
  route.count = 0
  route.next = 0
  route.source = 0
  route.plannedAt = now
  route.retryAt = now

def ground_nav_repeats_stall(route : GroundDriveRoute const&; origin, target : float3; now : float) : bool
  let direction = ground_ai_flat(target-origin)
  return (now < route.stalledUntil && length_sq(direction) > 1.0 &&
    ground_ai_distance(origin,route.stalledAt) < 5.0 && dot(normalize(direction),route.stalledDirection) > 0.94)

def ground_nav_append(var route : GroundDriveRoute&; p, origin : float3)
  let previous = route.count == 0 ? origin : route.points[route.count-1]
  let distance = ground_ai_distance(p,previous)
  if distance >= 2.2 && distance < 1.0e6 && abs(p.y-previous.y) < 30.0 && route.count < GROUND_NAV_POINTS
    route.points[route.count++] = p

def ground_nav_mesh(var route : GroundDriveRoute&; origin, goal, hull : float3) : bool
  if !pathfinder_is_loaded()
    return false
  var walked = 0.0
  var last = origin
  let extent = float3(hull.y+0.55,hull.z+7.0,hull.y+0.55)
  let result = find_path(origin,goal,extent,5.0,0.25) <| $(points)
    if length(points) < 2 || length(points) > 1024
      return
    for p in points
      walked += ground_ai_distance(last,p)
      last = p
      ground_nav_append(route,p,origin)
  let remaining = ground_ai_distance(last,goal)
  let initial = ground_ai_distance(origin,goal)
  let full = result == FindPathResult.FPR_FULL && remaining <= 8.0
  // Like the reference planner, only accept a partial path with real progress.
  let partial = (result == FindPathResult.FPR_PARTIAL && walked >= 6.0 &&
    (walked >= 60.0 || (remaining <= initial-12.0 && (walked >= 25.0 || remaining <= max(22.0,initial*0.55)))))
  if route.count > 0 && (full || partial)
    route.source = 2
    return true
  route.count = 0
  return false

def ground_nav_baked_mesh(var route : GroundDriveRoute&; origin, goal : float3) : bool
  var selected = false
  query() <| $ [es] (ground_nav__level : string)
    if !selected
      selected = v23_grid_select_map(ground_nav__level)
  if !selected
    return false
  var mesh = V23GridPath()
  if !v23_grid_find(origin,goal,mesh)
    return false
  for i in range(mesh.count)
    ground_nav_append(route,mesh.points[i],origin)
  if route.count > 0 && ground_ai_distance(origin,route.points[route.count-1]) >= 6.0
    route.source = 3
    return true
  route.count = 0
  return false

def ground_nav_roads(var route : GroundDriveRoute&; origin, goal, facing, hull : float3;
                     speed, cruise : float) : bool
  var graph = GroundGraphPath()
  let yaw = speed >= 0.9 ? atan2(facing.z,facing.x) : 10.0
  if offline_ground_graph_build(origin,goal,yaw,hull.y,cruise,graph)
    for i in range(graph.count)
      ground_nav_append(route,graph.points[i],origin)
    if route.count > 0 && ground_ai_distance(origin,route.points[route.count-1]) >= 6.0
      route.source = 1
      return true
    route.count = 0
  return false

def ground_nav_track(var route : GroundDriveRoute&; unit : Unit const?; hull : float3; radius, horizon, speed : float;
                     avoid : float3; avoidActive : bool; mass : float;
                     var waypoint : float3&; var crush : GroundAiCrushable&) : bool
  let origin = unit.pos
  let reach = clamp(8.5+2.2*speed,8.5,38.0)
  let arrival = clamp(2.5+0.26*speed,2.5,5.0)
  while route.next < route.count
    let p = route.points[route.next]
    let distance = ground_ai_distance(origin,p)
    var passed = false
    if distance <= 12.0 && route.next+1 < route.count
      let exit = normalize(ground_ai_flat(route.points[route.next+1]-p))
      let offset = ground_ai_flat(origin-p)
      let along = dot(offset,exit)
      let width = max(2.0,hull.y)
      passed = along >= 0.3 && length_sq(offset-exit*along) <= width*width
    if distance > arrival && !passed
      break
    route.next++
  if route.next >= route.count
    return false

  let firstPoint = route.points[route.next]
  let cornerDistance = ground_ai_distance(origin,firstPoint)
  let facing = normalize(ground_ai_flat(unit.unitTm[0]))
  // Road connectors may start behind the vehicle when a short mesh path
  // ends. Rejoin a forward point if its full approach is clear.
  if !avoidActive && dot(facing,ground_ai_flat(firstPoint-origin)) < -0.5
    for i in range(route.next+1,min(route.count,route.next+5))
      let point = route.points[i]
      let delta = ground_ai_flat(point-origin)
      if length_sq(delta) > reach*reach || dot(facing,delta) < 3.0
        continue
      if ground_ai_route_candidate(unit,point,hull,radius,min(horizon,reach),avoid,false,mass,waypoint,crush,-1.0,true)
        route.next = i
        return true
    return false
  if route.next+1 < route.count && cornerDistance <= clamp(4.0+0.65*speed,4.0,8.0)
    let nextPoint = route.points[route.next+1]
    let aim = normalize(ground_ai_flat(nextPoint-origin))
    // Blend into an accessible exit before arriving at the corner.
    if (dot(facing,aim) >= 0.70 && dot(normalize(ground_ai_flat(firstPoint-origin)),aim) >= 0.55 &&
        ground_ai_route_candidate(unit,nextPoint,hull,radius,min(horizon,reach),avoid,avoidActive,mass,waypoint,crush,-1.0,true))
      route.next++
      return true

  var walked = 0.0
  var previous = origin
  var previousDir = float3(0.0)
  var target = firstPoint
  for i in range(route.next,route.count)
    let point = route.points[i]
    let delta = ground_ai_flat(point-previous)
    let leg = length(delta)
    if leg < 0.05
      continue
    let direction = delta/leg
    if walked > 0.0 && dot(previousDir,direction) < 0.883
      break
    target = previous+(point-previous)*min(1.0,(reach-walked)/leg)
    walked += leg
    if walked >= reach
      break
    previous = point
    previousDir = direction
  if ground_ai_route_candidate(unit,target,hull,radius,min(horizon,reach),avoid,avoidActive,mass,waypoint,crush,-1.0,true)
    return true
  let first = route.points[route.next]
  return (ground_ai_distance(target,first) > 1.0 &&
    ground_ai_route_candidate(unit,first,hull,radius,min(horizon,reach),avoid,avoidActive,mass,waypoint,crush,-1.0,true))

def ground_nav_pick(var route : GroundDriveRoute&; unit : Unit const?; goal, facing, hull : float3;
                     radius, horizon, speed, cruise, now : float; avoid : float3; avoidActive : bool; mass : float;
                     var waypoint : float3&; var crush : GroundAiCrushable&) : bool
  if (route.actor != unit.eid || now < route.plannedAt || ground_ai_distance(route.goal,goal) > 4.0 ||
      abs(route.goal.y-goal.y) > 3.0)
    ground_nav_reset(route,unit.eid,goal,now)
  if (route.next < route.count && ground_nav_track(route,unit,hull,radius,horizon,speed,avoid,avoidActive,mass,waypoint,crush) &&
      !ground_nav_repeats_stall(route,unit.pos,waypoint,now))
    return true
  let rejectedSource = route.next < route.count ? route.source : 0
  if rejectedSource != 0 || now >= route.retryAt
    route.retryAt = now+2.4
    route.plannedAt = now
    for source in fixed_array(3,1,2)
      if source == rejectedSource
        continue
      route.count = 0
      route.next = 0
      route.source = 0
      let built = (source == 3 ? ground_nav_baked_mesh(route,unit.pos,goal)
        : source == 1 ? ground_nav_roads(route,unit.pos,goal,facing,hull,speed,cruise)
        : ground_nav_mesh(route,unit.pos,goal,hull))
      if (built && ground_nav_track(route,unit,hull,radius,horizon,speed,avoid,avoidActive,mass,waypoint,crush) &&
          !ground_nav_repeats_stall(route,unit.pos,waypoint,now))
        return true
  route.count = 0
  route.next = 0
  route.source = 0
  return false

def ground_nav_corner_limit(route : GroundDriveRoute const&; origin : float3; halfLength, speed, cruise : float) : float
  var previous = origin
  var direction = float3(0.0)
  var distance = 0.0
  for i in range(route.next,min(route.count,route.next+5))
    let delta = ground_ai_flat(route.points[i]-previous)
    let leg = length(delta)
    if leg < 0.1
      continue
    let forward = delta/leg
    let turn = dot(direction,forward)
    if distance > 0.0 && turn < 0.883
      let apex = turn < -0.26 ? 2.2 : turn < 0.707 ? 3.5 : cruise*0.65
      let braking = max(0.0,distance-halfLength-2.5-speed*0.55)
      return min(cruise,sqrt(apex*apex+3.3*braking))
    previous = route.points[i]
    direction = forward
    distance += leg
  return cruise

def ground_ai_speed(heading, facing : float3; span, remaining, turnRadius, cruise : float) : float
  let turn = dot(heading,facing)
  let tight = min(cruise,sqrt(2.6*max(2.2,turnRadius))*max(0.55,(turn+1.0)*0.55))
  // Keep the transition local to slight steering corrections. Larger turns
  // still need the vehicle's minimum-radius speed on narrow approaches.
  let alignment = clamp((turn-0.912)/0.04,0.0,1.0)
  let corner = tight+(cruise-tight)*alignment*alignment*(3.0-2.0*alignment)
  let brakingDistance = span+5.0 >= remaining ? remaining : span+8.0
  return min(cruise,min(corner,sqrt(5.8*brakingDistance)))

def ground_v23_halt(unit : Unit?; var route : GroundDriveRoute&)
  ground_v23_phys_release(unit,true)
  route.physical = false
  set_destination_way_point(unit,"HALT",unit.unitTm,0.0)

def ground_v23_brake(unit : Unit?; var route : GroundDriveRoute&; facing : float3; now : float; engage : bool)
  let wasPhysical = route.physical
  route.physical = ground_v23_phys_offer(unit,unit.pos,facing,0.0,false,false,now,true)
  if !route.physical && (engage || wasPhysical)
    ground_v23_halt(unit,route)

def ground_v23_order(var route : GroundDriveRoute&; unit : Unit?; destination, facing : float3;
                     speed, now : float; reverse, start : bool)
  let wasPhysical = route.physical
  route.physical = ground_v23_phys_offer(unit,destination,facing,speed,reverse,false,now)
  if !route.physical && (start || wasPhysical)
    ground_v23_phys_release(unit)
    ground_ai_issue_move(unit,destination,facing,speed,reverse)

[never_inline]
def ground_v23_drive(var route : GroundDriveRoute&; unit : Unit?; actor : string; waypoint, facing, hull : float3;
                     radius, speed, requested, reverseSpeed, now : float; avoid : float3;
                     avoidActive : bool; mass : float; issueNative : bool)
  let delta = ground_ai_flat(waypoint-unit.pos)
  if length_sq(delta) < 1.0 || requested <= 0.05
    ground_v23_halt(unit,route)
    return
  let direct = normalize(delta)
  var command = GroundR3Command()
  var target = waypoint
  var heading = direct
  var desired = requested
  var speedLimit = requested
  var pivot = false
  var reverse = false
  // Let the physical driver follow the validated route. Use local steering for
  // tight low-speed turns and as a recovery aid when a wreck blocks the lane.
  if ((avoidActive || (speed < 2.0 && dot(facing,direct) < 0.76)) &&
      ground_r3_steer(route.steering,unit,waypoint,hull,radius,speed,requested,reverseSpeed,now,true,command))
    var accepted = false
    if command.pivot
      if radius <= 0.1 && speed < 0.65
        accepted = true // The R3 planner has verified the swept poses before offering a pivot.
        target = command.target
    elif command.reverse
      let back = ground_ai_flat(command.target-unit.pos)
      let reach = min(length(back),8.0)
      var hit = unit.pos
      var crush = GroundAiCrushable()
      if (avoidActive && speed < 0.65 && reach >= 1.0 &&
          dot(normalize(back),-facing) > 0.70 && !ground_ai_traffic(unit,normalize(back),reach) &&
          !ground_ai_wreck(unit,normalize(back),reach,hit))
        accepted = ground_ai_corridor(unit,normalize(back),reach,hull,target,hit,0.0,crush)
    else
      var crush = GroundAiCrushable()
      accepted = ground_ai_route_candidate(unit,command.target,hull,radius,38.0,avoid,avoidActive,mass,target,crush,-1.0,true)
      speedLimit = min(speedLimit,ground_ai_crush_approach(hull.x,crush))
    if accepted
      heading = command.forward
      desired = clamp(command.speed,0.0,command.reverse ? reverseSpeed : speedLimit)
      pivot = command.pivot
      reverse = command.reverse
      if GROUND_AI_TRACE && !route.steeringReported
        route.steeringReported = true
        print("WTOFFLINE GROUND_V23 steering actor={actor}\n")

  let wasPhysical = route.physical
  route.physical = ground_v23_phys_offer(unit,target,heading,desired,reverse,pivot,now)
  if !route.physical && (issueNative || wasPhysical)
    ground_v23_phys_release(unit)
    // The R3 target is a short control sample. A native waypoint must retain the
    // full clear leg so its arrival braking does not stop the tank mid-route.
    ground_ai_issue_move(unit,waypoint,direct,requested,false)

def ground_ai_crush_approach(halfLength : float; crush : GroundAiCrushable) : float
  if crush.distance == FLT_MAX
    return FLT_MAX
  let clearance = max(0.0,crush.distance-halfLength-3.0)
  return sqrt(GROUND_AI_CRUSH_SPEED*GROUND_AI_CRUSH_SPEED+4.0*clearance)

def ground_ai_obstacle_look(speed, halfLength : float) : float
  // Use the observed braking rate of the native task driver. HALT still
  // leaves several seconds of coast at full road speed.
  let braking = speed*speed/4.0
  return halfLength+clamp(2.0+speed*0.65+braking,3.0,85.0)

def infantry_npc_can_drive(unit : Unit const?) : bool
  if unit == null || !unit.isAuthority || !unit.isAlive || unit.isDelayed || unit.isLoading || as_gm(unit) == null
    return false
  let owner = unit.myPlayer
  if owner != null && (!owner.isBot || owner.isLocal)
    return false
  let me = player_get_local()
  if me == null
    return true
  let controlled = getControlledUnit(*me)
  let owned = getOwnedUnit(*me)
  return (controlled == null || controlled.eid != unit.eid) && (owned == null || owned.eid != unit.eid)

// A human-sized navigation path can lead a vehicle directly into a corner.
// Evaluate the space to leave each turn as well as the first approach.
def infantry_drive_corner(unit : Unit const?; goal, direction, avoid : float3; hull : float3;
                          avoidActive : bool; bias : float; var waypoint : float3&) : bool
  var best = FLT_MAX
  var crush = GroundAiCrushable()
  let radius = hull.x
  for lengthFactor in fixed_array(1.0,1.8)
    let leg = max(14.0,4.0*radius)*lengthFactor
    for offset in fixed_array(0.65,-0.65,1.1,-1.1,1.55,-1.55,2.1,-2.1)
      let angle = offset*bias
      let heading = float3(direction.x*cos(angle)-direction.z*sin(angle),0.0,direction.x*sin(angle)+direction.z*cos(angle))
      let candidate = unit.pos+heading*leg
      let delta = ground_ai_flat(goal-candidate)
      let remaining = length(delta)
      var cost = leg+remaining+abs(angle)*radius
      if remaining < 1.0 || cost >= best
        continue
      var point = unit.pos
      if !ground_ai_route_candidate(unit,candidate,hull,radius,leg+0.1,avoid,avoidActive,0.0,point,crush)
        continue
      let toward = delta/remaining
      var turnHull = hull
      turnHull.y += min(hull.x*0.45,hull.x*abs(heading.x*toward.z-heading.z*toward.x)*0.4)
      var finish = point
      var hit = point
      if !ground_ai_corridor_from(unit,point,heading,radius+1.0,hull,finish,hit,0.0,crush)
        continue
      if !ground_ai_corridor_from(unit,point,toward,min(remaining,36.0),turnHull,finish,hit,0.0,crush)
        if !ground_ai_corridor_from(unit,point,toward,min(remaining,max(8.0,2.0*radius+2.0)),turnHull,finish,hit,0.0,crush)
          continue
        cost += 10.0
      if cost < best
        waypoint = point
        best = cost
  return best < FLT_MAX

def infantry_drive_retreat(unit : Unit const?; facing, towards, hull : float3; var waypoint : float3&) : bool
  // Back towards the other side of the turn so the nose swings into the
  // outgoing lane. Measure the extra half-hull beyond the stopping point.
  let side = float3(-facing.z,0.0,facing.x)
  let sign = dot(towards,side) >= 0.0 ? 1.0 : -1.0
  for scale in fixed_array(2.5,1.45)
    let distance = max(4.0,scale*hull.x)
    for offset in fixed_array(0.45,0.0,-0.45)
      let angle = offset*sign
      let heading = -facing*cos(angle)-side*sin(angle)
      var hit = unit.pos
      var clear = hull
      clear.y += abs(sin(angle))*hull.x*0.4
      if (!ground_ai_traffic(unit,heading,distance+0.65) &&
          ground_ai_corridor(unit,heading,distance+hull.x,clear,waypoint,hit) &&
          ground_ai_corridor(unit,heading,distance,clear,waypoint,hit))
        return true
  return false

// Infantry-event reinforcements do not join the ordinary tank task driver.
// Use its hull corridor and measured detours on their native patrol orders.
[es(tag=server,after=offline_infantry_patrol_es)]
def offline_infantry_hull_guard_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&;
  inf_patrol__air : bool; inf_patrol__slot : int; inf_patrol__goal : float3;
  var inf_patrol__checkHullAt, inf_patrol__chooseDetourAt : float&;
  var inf_patrol__driveActive : bool&; var inf_patrol__driveTo : float3&; var inf_patrol__driveSpeed : float&;
  var inf_patrol__progressFrom : float3&; var inf_patrol__progressAt : float&;
  var inf_patrol__reverse : bool&; var inf_patrol__blockedPoint : float3&; var inf_patrol__avoidUntil : float&;
  inf_patrol__orderedStep : int; ground_ai__driverReady : bool = false)
  if inf_patrol__air || ground_ai__driverReady || act.curTime < inf_patrol__checkHullAt
    return
  inf_patrol__checkHullAt = act.curTime + 0.3 + float(inf_patrol__slot % 4)*0.03
  var unit = unit__ref.unit
  if !infantry_npc_can_drive(unit)
    inf_patrol__driveActive = false
    return
  let velocity = ground_ai_flat(unit.vel)
  let speed = length(velocity)
  let moving = speed >= 0.4
  let stalled = inf_patrol__driveActive && act.curTime >= inf_patrol__progressAt && ground_ai_distance(unit.pos,inf_patrol__progressFrom) < 0.85
  if inf_patrol__driveActive && ground_ai_distance(unit.pos,inf_patrol__progressFrom) >= 0.85
    inf_patrol__progressFrom = unit.pos
    inf_patrol__progressAt = act.curTime+3.5
  if stalled
    inf_patrol__blockedPoint = unit.pos+normalize(ground_ai_flat(unit.unitTm[0]))*(ground_ai_hull(unit).x+1.0)
    inf_patrol__avoidUntil = act.curTime+18.0
    inf_patrol__driveActive = false
  if !moving && !stalled && (inf_patrol__orderedStep < 0 || act.curTime < inf_patrol__chooseDetourAt || inf_patrol__driveActive)
    return
  let direction = moving ? velocity/speed : normalize(ground_ai_flat(unit.unitTm[0]))
  let hull = ground_ai_hull(unit)
  var endPoint = unit.pos
  var obstacle = unit.pos
  if moving
    let look = ground_ai_obstacle_look(speed,hull.x)
    if ground_ai_corridor(unit,direction,look,hull,endPoint,obstacle) && !ground_ai_traffic(unit,direction,max(hull.x+0.5,speed*0.6))
      return
    if !inf_patrol__reverse
      inf_patrol__blockedPoint = obstacle
      inf_patrol__avoidUntil = act.curTime + 18.0
    inf_patrol__driveActive = false
    set_destination_way_point(unit,"HALT",unit.unitTm,0.0)
    if speed > 1.0 || act.curTime < inf_patrol__chooseDetourAt
      return
  inf_patrol__chooseDetourAt = act.curTime + 2.0
  var crush = GroundAiCrushable()
  let radius = hull.x
  let avoid = act.curTime < inf_patrol__avoidUntil
  if avoid
    obstacle = inf_patrol__blockedPoint
  // Resume a stopped patrol by supplying a measured local waypoint. A raw
  // mission destination alone can leave a newly spawned ground model idle.
  let direct = !moving && ground_ai_route_candidate(unit,inf_patrol__goal,hull,radius,30.0,obstacle,avoid,0.0,endPoint,crush)
  let delta = ground_ai_flat(inf_patrol__goal-unit.pos)
  let towards = length_sq(delta) > 1.0 ? normalize(delta) : direction
  let side = inf_patrol__slot % 2 == 0 ? 1.0 : -1.0
  var found = (direct || infantry_drive_corner(unit,inf_patrol__goal,towards,obstacle,hull,avoid,side,endPoint) ||
               ground_ai_detour(unit,inf_patrol__goal,hull,radius,obstacle,avoid,0.0,endPoint,crush))
  if !found
    for angle in fixed_array(0.65,-0.65,1.25,-1.25,2.2,-2.2)
      let turn = angle*side
      let bearing = float3(direction.x*cos(turn)-direction.z*sin(turn),0.0,direction.z*cos(turn)+direction.x*sin(turn))
      let candidate = unit.pos + bearing*max(12.0,3.0*hull.x)
      if ground_ai_route_candidate(unit,candidate,hull,radius,18.0,obstacle,avoid,0.0,endPoint,crush)
        found = true
        break
  inf_patrol__reverse = false
  let facing = normalize(ground_ai_flat(unit.unitTm[0]))
  let departure = found ? normalize(ground_ai_flat(endPoint-unit.pos)) : towards
  let alignment = dot(departure,facing)
  var frontEnd = unit.pos
  var frontHit = unit.pos
  let tightTurn = found && alignment < 0.60 && !ground_ai_corridor(unit,facing,hull.x*2.0+4.0,hull,frontEnd,frontHit)
  if found && alignment < -0.55
    // A measured leg behind the hull cannot be entered with forward throttle.
    let distance = min(ground_ai_distance(unit.pos,endPoint),max(7.0,2.5*hull.x))
    var backEnd = unit.pos
    var hit = unit.pos
    var clearance = hull
    clearance.y += hull.x*abs(facing.x*departure.z-facing.z*departure.x)*0.4
    if (!ground_ai_traffic(unit,departure,distance+0.65) &&
        ground_ai_corridor(unit,departure,distance+hull.x,clearance,backEnd,hit) &&
        ground_ai_corridor(unit,departure,distance,clearance,backEnd,hit))
      endPoint = backEnd
      inf_patrol__reverse = true
  if !inf_patrol__reverse && (!found || stalled || tightTurn)
    var retreat = unit.pos
    if infantry_drive_retreat(unit,facing,departure,hull,retreat)
      endPoint = retreat
      found = true
      inf_patrol__reverse = true
      if !avoid
        inf_patrol__blockedPoint = tightTurn ? frontHit : unit.pos + facing*(hull.x+1.0)
      inf_patrol__avoidUntil = act.curTime + 18.0
    elif tightTurn
      // Starting a forward turn without enough room would drive into the wall.
      found = false
  if found
    let heading = normalize(ground_ai_flat(endPoint-unit.pos))
    let desiredSpeed = inf_patrol__reverse ? 2.0 : direct ? 8.0 : 3.0
    var waypoint = unit.unitTm
    if !inf_patrol__reverse
      waypoint[0] = heading
      waypoint[1] = float3(0.0,1.0,0.0)
      waypoint[2] = float3(-heading.z,0.0,heading.x)
    waypoint[3] = endPoint
    set_destination_way_point(unit,"USE_SPLINE",waypoint,desiredSpeed)
    inf_patrol__driveTo = endPoint
    inf_patrol__driveSpeed = desiredSpeed
    inf_patrol__driveActive = true
    inf_patrol__progressFrom = unit.pos
    inf_patrol__progressAt = act.curTime+3.5
  else
    inf_patrol__driveActive = false
    set_destination_way_point(unit,"HALT",unit.unitTm,0.0)

// These full-physics mission NPCs can accept a waypoint while their native
// driver leaves the throttle at zero. Feed only desired driving controls.
[es(tag=server,after=offline_infantry_hull_guard_es)]
def offline_infantry_driver_input_es(act : UpdateStageInfoAct; unit__ref : UnitRef;
  var vehicle_net_phys : VehiclePhysActor&; inf_patrol__air : bool; inf_patrol__driveTo : float3;
  inf_patrol__driveSpeed : float; inf_patrol__reverse : bool; var inf_patrol__driveActive : bool&;
  var inf_patrol__chooseDetourAt : float&; ground_ai__driverReady : bool = false)
  let unit = unit__ref.unit
  if inf_patrol__air || ground_ai__driverReady || !infantry_npc_can_drive(unit)
    return
  assume state = vehicle_net_phys.phys.currentState
  if !state.damageState.allowMoveControl || state.damageState.driverReadyness <= 0.0
    inf_patrol__driveActive = false
    return
  var throttle = 0.0
  var steering = 0.0
  var brake = 1.0
  if inf_patrol__driveActive
    let delta = ground_ai_flat(inf_patrol__driveTo-unit.pos)
    let distance = length(delta)
    if distance < 2.2
      inf_patrol__driveActive = false
      inf_patrol__chooseDetourAt = act.curTime
    else
      let sign = inf_patrol__reverse ? -1.0 : 1.0
      let bearing = (delta/distance)*sign
      let front = normalize(ground_ai_flat(unit.unitTm[0]))
      let side = normalize(ground_ai_flat(unit.unitTm[2]))
      let alignment = dot(front,bearing)
      steering = sign*clamp(atan2(dot(side,bearing),alignment)*1.6,-1.0,1.0)
      let speed = length(ground_ai_flat(unit.vel))
      let turnLimit = alignment < 0.65 ? 2.4 : inf_patrol__driveSpeed
      let limit = min(turnLimit,sqrt(4.0*distance))
      throttle = sign*clamp((limit-speed)*0.35,0.0,0.85)
      brake = clamp((speed-limit)*0.4,0.0,1.0)
  assume control = vehicle_net_phys.phys.producedCT
  control |> ground_control_state_setAutomaticTransmission(true)
  control |> ground_control_state_setAxisValue(EGroundControlAxis.GCA_THROTTLE,throttle)
  control |> ground_control_state_setAxisValue(EGroundControlAxis.GCA_STEERING,steering)
  control |> ground_control_state_setAxisValue(EGroundControlAxis.GCA_BRAKE_LEFT,brake)
  control |> ground_control_state_setAxisValue(EGroundControlAxis.GCA_BRAKE_RIGHT,brake)
  control |> ground_control_state_setAxisValue(EGroundControlAxis.GCA_HAND_BRAKE,0.0)
  control |> ground_control_state_setAxisValue(EGroundControlAxis.GCA_CLUTCH,0.0)

struct GroundAiDutyPlan
  goal, role : int
  parking : float3

def ground_ai_choose_goal(unit : Unit const?; team, slot : int; hull, facing : float3;
                          now, cruise : float; march, known, ground_ai__adaptive : bool;
                          wtoffline_ai__tactic : string;
                          wtoffline_ai__routeGoal, ground_ai__failures, ground_ai__retryGoal, ground_ai__assignedRole : int;
                          ground_ai__retryUntil, ground_ai__dutyUntil, ground_ai__capturePriority, ground_ai__flankInclination : float;
                          ground_ai__seenPosition, ground_ai__park : float3) : GroundAiDutyPlan
  var captures = fixed_array("","","")
  var ownership = fixed_array(0,0,0)
  var radii = fixed_array(0.0,0.0,0.0)
  var contests = fixed_array(0.0,0.0,0.0)
  query() <| $ [es] (wtoffline_map__capture0 : string; wtoffline_map__capture1 : string; wtoffline_map__capture2 : string;
                      wtoffline_map__owner0 : int; wtoffline_map__owner1 : int; wtoffline_map__owner2 : int;
                      wtoffline_map__radius0, wtoffline_map__radius1, wtoffline_map__radius2 : float;
                      wtoffline_map__contest0, wtoffline_map__contest1, wtoffline_map__contest2 : float)
    captures[0] = wtoffline_map__capture0
    captures[1] = wtoffline_map__capture1
    captures[2] = wtoffline_map__capture2
    ownership[0] = wtoffline_map__owner0
    ownership[1] = wtoffline_map__owner1
    ownership[2] = wtoffline_map__owner2
    radii[0] = wtoffline_map__radius0
    radii[1] = wtoffline_map__radius1
    radii[2] = wtoffline_map__radius2
    contests[0] = wtoffline_map__contest0
    contests[1] = wtoffline_map__contest1
    contests[2] = wtoffline_map__contest2
  let guerrilla = ground_ai_base_tactic(wtoffline_ai__tactic) == "flank" || ground_ai_base_tactic(wtoffline_ai__tactic) == "overwatch"
  var goal = -1
  var parking = unit.pos
  var best = FLT_MAX
  var activeCapturers = 0
  var assigned = fixed_array(0,0,0)
  var captureAssigned = fixed_array(0,0,0)
  var betterGuard = fixed_array(0,0,0)
  var nearerSupport = fixed_array(false,false,false)
  var sameApproach = fixed_array(0,0,0)
  var centers = fixed_array(float3(0.0),float3(0.0),float3(0.0))
  var hasUnowned = false
  if ground_ai__adaptive
    for index in range(0,3)
      if captures[index].empty()
        continue
      centers[index] = get_area_center_by_name(captures[index])
      hasUnowned = hasUnowned || ownership[index] != team
  query() <| $ [es] (team aka friendTeam : int; unit__ref aka ally : UnitRef;
                      wtoffline_ai__routeGoal aka allyGoal : int; wtoffline_ai__tactic aka tactic : string;
                      wtoffline_ai__antiAir aka allyAA : bool;
                      ground_ai__assignedRole aka allyRole : int = -1;
                      ground_ai__failures aka allyFailures : int = 0;
                      ground_ai__retryGoal aka allyRetryGoal : int = -1;
                      ground_ai__retryUntil aka allyRetryUntil : float = 0.0;
                      wtoffline_ai__servicing aka allyServicing : bool = false;
                      wtoffline_ai__leftTrackBroken aka allyLeftTrack : bool = false;
                      wtoffline_ai__rightTrackBroken aka allyRightTrack : bool = false)
    if friendTeam != team || allyAA || ally.unit == null || ally.unit.eid == unit.eid || ally.unit.isHumanPlayer
      return
    if !ally.unit.isAlive || ally.unit.isDelayed || as_gm(ally.unit) == null
      return
    let role = ground_ai_base_tactic(tactic)
    if role == "capture" || role.empty()
      activeCapturers++
    if allyGoal >= 0 && allyGoal < 3
      assigned[allyGoal]++
    if !ground_ai__adaptive || allyServicing || allyLeftTrack || allyRightTrack || ally.unit.isLoading
      return
    let available = allyFailures < 2 && (allyRetryGoal != allyGoal || now >= allyRetryUntil)
    if allyGoal >= 0 && allyGoal < 3 && available
      if allyRole == GROUND_ROLE_CAPTURE
        captureAssigned[allyGoal]++
      let fromCenter = ground_ai_flat(unit.pos-centers[allyGoal])
      let fromAlly = ground_ai_flat(ally.unit.pos-centers[allyGoal])
      if dot(fromCenter,fromAlly) > 0.85*length(fromCenter)*length(fromAlly)
        sameApproach[allyGoal]++
    for index in range(0,3)
      if captures[index].empty()
        continue
      let center = centers[index]
      let otherDist = ground_ai_distance(ally.unit.pos,center)
      let myDist = ground_ai_distance(unit.pos,center)
      let closer = otherDist < myDist-0.5 || (abs(otherDist-myDist) <= 0.5 && uint(ally.unit.eid) < uint(unit.eid))
      if !closer
        continue
      let allyPosition = float3(ally.unit.pos.x,center.y,ally.unit.pos.z)
      if (ownership[index] == team || contests[index] >= GROUND_CONTEST_REDEPLOY) && is_in_mission_area(allyPosition,captures[index])
        betterGuard[index]++
      if allyGoal == index && available && (allyRole == GROUND_ROLE_SUPPORT || allyRole == GROUND_ROLE_FLANK)
        nearerSupport[index] = true
  var assignedRole = -1
  if ground_ai__adaptive
    let currentGoal = wtoffline_ai__routeGoal
    let onStableRoute = march && currentGoal >= 0 && currentGoal < 3 && ground_ai__failures < 2
    let keepObjective = onStableRoute && ownership[currentGoal] != team && contests[currentGoal] < GROUND_CONTEST_REDEPLOY
    for index in range(0,3)
      let name = captures[index]
      if name.empty() || (index == ground_ai__retryGoal && now < ground_ai__retryUntil)
        continue
      if keepObjective && index != currentGoal
        continue
      let center = centers[index]
      let owned = ownership[index] == team
      let distance = ground_ai_distance(unit.pos,center)
      let footprint = float3(unit.pos.x,center.y,unit.pos.z)
      let inCap = is_in_mission_area(footprint,name)
      let threatened = known && ground_ai_distance(ground_ai__seenPosition,center) < max(95.0,radii[index]*2.2)
      let longContest = contests[index] >= GROUND_CONTEST_REDEPLOY
      let contestHolder = longContest && inCap && betterGuard[index] < 2
      let contestSupport = longContest && !contestHolder
      if (contestHolder || (owned && !longContest && inCap && betterGuard[index] < (threatened ? 2 : 1)))
        var guard = unit.pos
        if ground_ai_site(unit,unit.pos,facing,hull,guard)
          goal = index
          parking = unit.pos
          assignedRole = GROUND_ROLE_GUARD
          break
      if owned && hasUnowned && !longContest
        continue
      let held = index == wtoffline_ai__routeGoal && ground_ai__failures < 2
      let nearObjective = distance < max(95.0,radii[index]*2.2)
      let replaceCapture = !owned && captureAssigned[index] == 0 && !nearerSupport[index] && (nearObjective || activeCapturers == 0)
      let retainCapture = held && !owned && ground_ai__assignedRole == GROUND_ROLE_CAPTURE
      var role = GROUND_ROLE_CAPTURE
      if ground_ai_base_tactic(wtoffline_ai__tactic) == "support"
        role = GROUND_ROLE_SUPPORT
      elif ground_ai_base_tactic(wtoffline_ai__tactic) == "flank"
        role = GROUND_ROLE_FLANK
      if !owned && ground_ai__assignedRole >= 0 && ground_ai__assignedRole < GROUND_ROLE_GUARD && now < ground_ai__dutyUntil
        role = ground_ai__assignedRole
      if owned
        role = GROUND_ROLE_SUPPORT
      elif replaceCapture || retainCapture
        role = GROUND_ROLE_CAPTURE
      elif role == GROUND_ROLE_FLANK && (ground_ai__flankInclination <= 0.0 || (held && ground_ai__assignedRole == GROUND_ROLE_SUPPORT))
        role = GROUND_ROLE_SUPPORT
      if contestSupport
        role = ground_ai__flankInclination > 0.0 && slot%2 == 0 ? GROUND_ROLE_FLANK : GROUND_ROLE_SUPPORT
      let arrival = distance/max(5.0,cruise)
      let pressure = float(assigned[index])*5.0+float(sameApproach[index])*3.0
      let commitment = held && march && role == ground_ai__assignedRole ? 22.0 : 0.0
      let takingPoint = !owned && inCap && !contestSupport ? 55.0 : 0.0
      var desired : float = arrival+pressure-commitment-takingPoint
      if contestSupport && contests[index] >= 25.0 && slot%3 == 0
        desired += 36.0
      if !owned && threatened
        desired -= 8.0*ground_ai__capturePriority
      // Commitments only break when the other point is meaningfully nearer.
      if desired > best+20.0
        continue
      var candidate = ground_ai__park
      if !(held && ground_ai__assignedRole == role)
        if role == GROUND_ROLE_FLANK && !ground_ai_stage_position(unit,center,radii[index],hull,slot,role,candidate)
          role = GROUND_ROLE_SUPPORT
        if role == GROUND_ROLE_SUPPORT && !ground_ai_stage_position(unit,center,radii[index],hull,slot,role,candidate)
          if contestSupport
            continue
          role = GROUND_ROLE_CAPTURE
        if role == GROUND_ROLE_CAPTURE
          if inCap && ground_ai_site(unit,unit.pos,facing,hull,candidate)
            candidate = unit.pos
          elif !ground_ai_parking(unit,name,center,radii[index],hull,slot+ground_ai__failures,candidate)
            continue
        if !march
          let pathLength = ground_ai_approach_length(unit,candidate,hull)
          let detourDelay = max(0.0,pathLength-distance)/max(5.0,cruise)
          let estimate = pathLength == FLT_MAX ? arrival*0.45+9.0 : detourDelay
          desired += estimate
      if desired >= best
        continue
      best = desired
      goal = index
      parking = candidate
      assignedRole = role
  if !ground_ai__adaptive && (!guerrilla || activeCapturers == 0 || !known)
    for index in range(0,3)
      let name = captures[index]
      if name.empty() || (index == ground_ai__retryGoal && now < ground_ai__retryUntil)
        continue
      let center = get_area_center_by_name(name)
      let dist = ground_ai_distance(unit.pos,center)
      let own = ownership[index] == team
      let enemyNear = known && ground_ai_distance(ground_ai__seenPosition,center) < max(90.0,radii[index]*2.2)
      let threatened = own && enemyNear && dist < 260.0
      let footprint = float3(unit.pos.x,center.y,unit.pos.z)
      let inCap = is_in_mission_area(footprint,name)
      let held = index == wtoffline_ai__routeGoal
      let arrival = inCap && !own ? -60.0 : dist/max(5.0,cruise)
      let committed = held && !own
      let crowd = committed ? 0.0 : float(assigned[index])*(threatened ? 17.0 : 12.0)
      let desired = arrival+crowd-(committed ? 16.0 : 0.0)+(own && !threatened ? 70.0 : 0.0)
      if desired >= best
        continue
      var candidate = ground_ai__park
      let retry = held && !march && ground_ai__failures > 0
      if inCap && ground_ai_site(unit,unit.pos,facing,hull,candidate)
        candidate = unit.pos
      elif (!held || retry) && !ground_ai_parking(unit,name,center,radii[index],hull,slot+ground_ai__failures,candidate)
        continue
      best = desired
      goal = index
      parking = candidate
  if goal < 0 && (!ground_ai__adaptive && guerrilla && known || captures[0].empty())
    let enemy = get_area_center_by_name(team == 1 ? "bot_spawn_enemy_0" : "bot_spawn_ally_0")
    let objective = known ? ground_ai__seenPosition : enemy
    let forward = normalize(ground_ai_flat(objective-unit.pos))
    let flank = float3(-forward.z,0.0,forward.x)
    let side = slot%2 == 0 ? 1.0 : -1.0
    let offset = known ? -forward*70.0+flank*(side*(32.0+float(slot%5)*12.0)) : flank*(side*float(slot%6)*21.0)
    if ground_ai_site(unit,objective+offset,facing,hull,parking)
      goal = 3
  return GroundAiDutyPlan(goal=goal,role=assignedRole,parking=parking)

struct GroundAiCloseMove
  action : int = 1  // settle the hull
  destination : float3
  direction : float3

def ground_ai_primary_reloading(unit : Unit const?) : bool
  if unit.weap == null
    return false
  var loaded = false
  var waiting = false
  foreach_primary_gun(unit.weap.Weapons) <| $(weapon)
    let gun = as_gun(weapon)
    if gun == null || gun.isInoperable || weapon.countBullets <= 0
      return
    loaded = loaded || gun.currentLoadedAmmoCount > 0
    waiting = waiting || gun.currentLoadedAmmoCount <= 0
  return waiting && !loaded

def ground_ai_close_move(unit : Unit const?; foe : Unit const?; hull, facing : float3;
                         allowReverse, turretStalled : bool) : GroundAiCloseMove
  let delta = ground_ai_flat(foe.pos-unit.pos)
  let distance = length(delta)
  let bearing = delta/max(distance,0.1)
  let front = dot(facing,bearing)
  var finish = unit.pos
  if allowReverse && front > 0.45 && distance > 20.0 && ground_ai_primary_reloading(unit)
    let back = max(6.0,hull.x+3.0)
    let targetEye = foe.pos+float3(0.0,1.6,0.0)
    if ground_ai_reverse_site(unit,facing,back,hull,finish)
      if !ground_ai_visible(finish+float3(0.0,hull.z,0.0),targetEye)
        return GroundAiCloseMove(action=2,destination=finish,direction=facing)
  if turretStalled && front < 0.45 && distance > hull.x+9.0
    let side = float3(-facing.z,0.0,facing.x)
    let turn = normalize(facing*0.68+side*(dot(side,bearing) >= 0.0 ? 0.74 : -0.74))
    let span = max(9.0,hull.x+5.5)
    var obstacle = unit.pos
    if ground_ai_corridor(unit,turn,span,hull,finish,obstacle) && !ground_ai_traffic(unit,turn,span)
      if ground_ai_distance(finish,foe.pos) > hull.x+7.0
        return GroundAiCloseMove(action=3,destination=finish,direction=turn)
  return GroundAiCloseMove(action=1)

def ground_ai_peek(var route : GroundDriveRoute&; unit : Unit?; origin, facing, hull : float3; now : float) : bool
  let delta = ground_ai_flat(origin-unit.pos)
  let span = min(10.0,length(delta))
  if span < 1.0
    return false
  let bearing = normalize(delta)
  if dot(bearing,facing) < 0.55
    return false
  var finish = unit.pos
  var obstacle = unit.pos
  if !ground_ai_corridor(unit,bearing,span,hull,finish,obstacle) || ground_ai_traffic(unit,bearing,span)
    return false
  ground_v23_order(route,unit,finish,bearing,2.4,now,false,true)
  return true

let GROUND_SQUAD_HOLD = 1
let GROUND_SQUAD_MOVE = 2
let GROUND_SQUAD_IN_POSITION = 3
let GROUND_SQUAD_CONTACT_MEMORY = 5.0

def ground_ai_squad_available(unit : Unit const?) : bool
  return unit != null && unit.isAlive && !unit.isDelayed && !unit.isLoading

def ground_ai_squad_member(eid : EntityId; goal, role : int; now : float) : bool
  if !eid
    return false
  var available = false
  query(eid) <| $ [es] (unit__ref : UnitRef;
      ground_ai__squadCoordination : bool; ground_ai__assignedRole : int;
      wtoffline_ai__routeGoal : int; ground_ai__failures : int; ground_ai__retryUntil : float;
      wtoffline_ai__servicing, wtoffline_ai__leftTrackBroken, wtoffline_ai__rightTrackBroken : bool)
    available = (ground_ai__squadCoordination && ground_ai_squad_available(unit__ref.unit) && wtoffline_ai__routeGoal == goal &&
      ground_ai__assignedRole == role && ground_ai__failures < 2 && !wtoffline_ai__servicing &&
      !wtoffline_ai__leftTrackBroken && !wtoffline_ai__rightTrackBroken && ground_ai__retryUntil <= now)
  return available

def ground_ai_squad_observation(observer, target : Unit const?; var contact : float3&) : bool
  if !ground_ai_squad_available(observer) || !ground_ai_squad_available(target)
    return false
  let hull = ground_ai_hull(observer)
  let eye = observer.pos+float3(0.0,max(1.3,hull.z*0.82),0.0)
  let center = target.unitTm * target.boundingBox.center
  let top = center+float3(0.0,max(0.35,target.boundingBox.width.y*0.36),0.0)
  if ground_ai_visible(eye,center)
    contact = center
    return true
  if !ground_ai_visible(eye,top)
    return false
  contact = top
  return true

def ground_ai_squad_capturer(goal : int; center : float3) : bool
  return find_query() <| $ [es] (unit__ref : UnitRef;
      ground_ai__squadCoordination : bool; ground_ai__assignedRole : int; wtoffline_ai__routeGoal : int; ground_ai__failures : int;
      wtoffline_ai__servicing, wtoffline_ai__leftTrackBroken, wtoffline_ai__rightTrackBroken : bool)
    let unit = unit__ref.unit
    return (ground_ai__squadCoordination && wtoffline_ai__routeGoal == goal && ground_ai__failures < 2 &&
      (ground_ai__assignedRole == GROUND_ROLE_CAPTURE || ground_ai__assignedRole == GROUND_ROLE_GUARD) &&
      !wtoffline_ai__servicing && !wtoffline_ai__leftTrackBroken && !wtoffline_ai__rightTrackBroken &&
      ground_ai_squad_available(unit) && ground_ai_distance(unit.pos,center) <= 220.0)

def ground_ai_squad_flank_site(mover, support : Unit const?; contact : float3; objective : string;
                               var destination : float3&) : bool
  let hull = ground_ai_hull(mover)
  let forward = normalize(ground_ai_flat(contact-support.pos))
  let lateral = float3(-forward.z,0.0,forward.x)
  let eyeHeight = max(1.3,hull.z*0.82)
  let capCenter = get_area_center_by_name(objective)
  let side = dot(ground_ai_flat(mover.pos-support.pos),lateral) >= 0.0 ? 1.0 : -1.0
  for offset in fixed_array(40.0,-40.0,60.0,-60.0)
    let candidate = support.pos+lateral*(offset*side)+forward*10.0
    var site = candidate
    let approach = ground_ai_flat(candidate-mover.pos)
    let distance = length(approach)
    if distance < 12.0 || distance > 100.0 || !ground_ai_site(mover,candidate,approach/distance,hull,site)
      continue
    let footprint = float3(site.x,capCenter.y,site.z)
    if is_in_mission_area(footprint,objective)
      continue
    let firingAxis = normalize(ground_ai_flat(contact-site))
    if dot(forward,firingAxis) > 0.978 || !ground_ai_visible(site+float3(0.0,eyeHeight,0.0),contact)
      continue
    if !ground_spawn_clear_at(site,ground_spawn_unit_radius(mover),INVALID_ENTITY_ID,mover.eid)
      continue
    var waypoint = mover.pos
    var crush = GroundAiCrushable()
    if (!ground_ai_route_candidate(mover,site,hull,0.0,105.0,mover.pos,false,0.0,waypoint,crush) &&
       !ground_ai_detour(mover,site,hull,0.0,mover.pos,false,0.0,waypoint,crush))
      continue
    destination = site
    return true
  return false

// Commit one nearby pair at a time. Capture vehicles keep their objective orders.
[es(tag=server, before=ground_ai_drive_es)]
def ground_ai_squad_es(act : UpdateStageInfoAct;
    wtoffline_map__capture0, wtoffline_map__capture1, wtoffline_map__capture2 : string;
    var wtoffline_map__squadThink, wtoffline_map__squadUntil, wtoffline_map__squadSeen : float&;
    var wtoffline_map__squadGoal : int&;
    var wtoffline_map__squadSupport, wtoffline_map__squadFlank, wtoffline_map__squadContact : EntityId&;
    var wtoffline_map__squadDestination : float3&)
  let now = act.curTime
  if now < wtoffline_map__squadThink
    return
  wtoffline_map__squadThink = now+1.25
  let objectives = fixed_array(wtoffline_map__capture0,wtoffline_map__capture1,wtoffline_map__capture2)
  if !!wtoffline_map__squadSupport
    let objectiveIndex = wtoffline_map__squadGoal
    let spotter = get_unit_by_eid(wtoffline_map__squadSupport)
    let target = get_unit_by_eid(wtoffline_map__squadContact)
    var observed = float3(0.0)
    if ground_ai_squad_observation(spotter,target,observed)
      wtoffline_map__squadSeen = now
    if (now < wtoffline_map__squadUntil && now-wtoffline_map__squadSeen <= GROUND_SQUAD_CONTACT_MEMORY &&
       ground_ai_squad_available(target) &&
       ground_ai_squad_member(wtoffline_map__squadSupport,objectiveIndex,GROUND_ROLE_SUPPORT,now) &&
       ground_ai_squad_member(wtoffline_map__squadFlank,objectiveIndex,GROUND_ROLE_FLANK,now) &&
       ground_ai_squad_capturer(objectiveIndex,get_area_center_by_name(objectives[objectiveIndex])))
      return
    if GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI squad_end support={uint(wtoffline_map__squadSupport)} flank={uint(wtoffline_map__squadFlank)} t={now}\n")
    wtoffline_map__squadSupport = INVALID_ENTITY_ID
    wtoffline_map__squadFlank = INVALID_ENTITY_ID
    wtoffline_map__squadContact = INVALID_ENTITY_ID
    wtoffline_map__squadGoal = -1
    wtoffline_map__squadThink = now+6.0
    return

  var anchor : Unit const?
  var sight = float3(0.0)
  var contact = INVALID_ENTITY_ID
  var goal = -1
  var closest = 280.0
  query() <| $ [es] (unit__ref : UnitRef; ground_ai__squadCoordination : bool;
      ground_ai__assignedRole : int; wtoffline_ai__routeGoal : int; wtoffline_ai__target : EntityId;
      ground_ai__lastSeen : float)
    let unit = unit__ref.unit
    let index = wtoffline_ai__routeGoal
    if (!ground_ai__squadCoordination || ground_ai__assignedRole != GROUND_ROLE_SUPPORT || index < 0 || index >= 3 ||
       objectives[index].empty() || now-ground_ai__lastSeen > 0.7 || !wtoffline_ai__target || !ground_ai_squad_available(unit))
      return
    if length_sq(ground_ai_flat(unit.vel)) > 9.0
      return
    let target = get_unit_by_eid(wtoffline_ai__target)
    var observed = float3(0.0)
    if !ground_ai_squad_observation(unit,target,observed)
      return
    let span = ground_ai_distance(unit.pos,observed)
    if span < 90.0 || span >= closest || ground_ai_distance(get_area_center_by_name(objectives[index]),observed) > 185.0
      return
    if !ground_ai_squad_member(unit.eid,index,GROUND_ROLE_SUPPORT,now)
      return
    let capCenter = get_area_center_by_name(objectives[index])
    let footprint = float3(unit.pos.x,capCenter.y,unit.pos.z)
    if is_in_mission_area(footprint,objectives[index]) || !ground_ai_squad_capturer(index,capCenter)
      return
    closest = span
    anchor = unit
    sight = observed
    contact = wtoffline_ai__target
    goal = index
  if anchor == null
    return

  var mover : Unit const?
  var nearest = 85.0
  query() <| $ [es] (unit__ref : UnitRef; ground_ai__squadCoordination : bool;
      ground_ai__assignedRole : int; wtoffline_ai__routeGoal : int; wtoffline_ai__target : EntityId;
      ground_ai__flankInclination : float)
    let unit = unit__ref.unit
    if (!ground_ai__squadCoordination || ground_ai__assignedRole != GROUND_ROLE_FLANK || wtoffline_ai__routeGoal != goal ||
       ground_ai__flankInclination <= 0.0 || !ground_ai_squad_available(unit))
      return
    let distance = ground_ai_distance(unit.pos,anchor.pos)
    if distance >= nearest || ground_ai_distance(unit.pos,sight) < 90.0
      return
    if !ground_ai_squad_member(unit.eid,goal,GROUND_ROLE_FLANK,now)
      return
    if !!wtoffline_ai__target && wtoffline_ai__target != contact
      return
    nearest = distance
    mover = unit
  if mover == null
    return
  var site = mover.pos
  if !ground_ai_squad_flank_site(mover,anchor,sight,objectives[goal],site)
    return
  wtoffline_map__squadSupport = anchor.eid
  wtoffline_map__squadFlank = mover.eid
  wtoffline_map__squadContact = contact
  wtoffline_map__squadGoal = goal
  wtoffline_map__squadUntil = now+18.0
  wtoffline_map__squadSeen = now
  wtoffline_map__squadDestination = site
  if GROUND_AI_TRACE
    print("WTOFFLINE GROUND_AI squad_start support={uint(anchor.eid)} flank={uint(mover.eid)} contact={uint(contact)} goal={goal} t={now} from={mover.pos} to={site}\n")

// This controller owns movement for the ordinary Ground RB roster.
// State 0 plans/drives, 1 brakes, 2 backs out, 3 yields briefly to a vehicle.
[es(tag=server, after=wtoffline_ai_service_es)]
def ground_ai_drive_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string;
                      task_speed__ordinary : bool; task_speed__gearing : float2;
                      wtoffline_ai__enabled : bool; wtoffline_ai__antiAir : bool; wtoffline_ai__servicing : bool;
                      wtoffline_ai__tactic : string; wtoffline_ai__formationSlot : int;
                      wtoffline_ai__persona : int; team : int;
                      wtoffline_ai__leftTrackBroken : bool; wtoffline_ai__rightTrackBroken : bool;
                      var wtoffline_ai__routeGoal : int&; var wtoffline_ai__routeThink : float&;
                      var wtoffline_ai__obstacleThink : float&; var wtoffline_ai__routeDistance : float&;
                      var wtoffline_ai__routeWaypoint : float3&; var wtoffline_ai__progressTime : float&;
                      var wtoffline_ai__progressOrigin : float3&;
                      var ground_ai__driverReady : bool&;
                      var ground_ai__driveState : int&; var ground_ai__stateUntil : float&; var ground_ai__failures : int&;
                      var ground_ai__requestedSpeed : float&;
                      var ground_ai__reverseRetryAt : float&;
                      var ground_ai__avoid : float3&; var ground_ai__avoidUntil : float&;
                      var ground_ai__loopAt : float&; var ground_ai__loopOrigin : float3&;
                      var ground_ai__retryGoal : int&; var ground_ai__retryUntil : float&; var ground_ai__park : float3&;
                      var ground_ai__repairUntil : float&; var ground_ai__repairMoved : bool&;
                      ground_ai__lastSeen : float; ground_ai__seenPosition : float3;
                      ground_ai__adaptive, ground_ai__closeCombat : bool; ground_ai__capturePriority, ground_ai__flankInclination : float;
                      wtoffline_ai__target : EntityId; ground_ai__aimProgress : float2;
                      var ground_ai__engageUntil : float&; var ground_ai__engageAction : int&;
                      var ground_ai__coverUntil : float&; var ground_ai__peekOrigin : float3&;
                      var ground_ai__assignedRole : int&; var ground_ai__dutyUntil : float&;
                      ground_ai__squadCoordination : bool; var ground_ai__squadOrder : int&)
  let unit = unit__ref.unit
  if AIMOD_ENABLED && AIMOD_ENABLE_NAV_OVERRIDE && task_speed__ordinary && !wtoffline_ai__antiAir
    return
  if !task_speed__ordinary || !wtoffline_ai__enabled || wtoffline_ai__antiAir
    return
  if unit == null || unit.isHumanPlayer || !unit.isAlive || unit.isDelayed || unit.isLoading || as_gm(unit) == null
    return
  let slot = wtoffline_ai__formationSlot
  let routeSlot = (clamp(team,1,2)-1)*GROUND_NAV_SLOTS_PER_TEAM+max(0,slot)%GROUND_NAV_SLOTS_PER_TEAM
  assume driveRoute = ground_drive_routes[routeSlot]
  if !ground_ai__driverReady
    ground_ai__driverReady = true
    ground_nav_reset(driveRoute,unit.eid,unit.pos,act.curTime)
    ground_r3_reset(driveRoute.steering)
    driveRoute.steeringReported = false
    driveRoute.yielding = false
    driveRoute.laneCheckAt = 0.0
    driveRoute.stalledUntil = 0.0
    wtoffline_ai__routeDistance = 0.0
    // Nearby engines do not all start accelerating in the same physics tick.
    wtoffline_ai__routeThink = act.curTime+0.14*float(wtoffline_ai__formationSlot%16)
    ground_v23_halt(unit,driveRoute)
    if GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI drive_ready actor={unit__missionName} tactic={wtoffline_ai__tactic}\n")
  let now = act.curTime
  if now < wtoffline_ai__obstacleThink
    return
  wtoffline_ai__obstacleThink = now+0.32+float(slot%5)*0.031
  var immobilized = wtoffline_ai__leftTrackBroken || wtoffline_ai__rightTrackBroken
  let canCrush = ground_ai_can_crush(wtoffline_ai__tactic)
  var turnRadius = 0.0
  var mass = 0.0
  query(unit.eid) <| $ [es] (vehicle_net_phys : VehiclePhysActor)
    assume damage = vehicle_net_phys.phys.currentState.damageState
    let broken = damage.trackLBroken || damage.trackRBroken
    immobilized = broken || !damage.allowMoveControl || damage.driverReadyness <= 0.0 || damage.engineReadyness <= 0.0
    if canCrush
      mass = vehicle_net_phys.phys.getMass
    turnRadius = mission_drive_steering_radius(vehicle_net_phys)
  if wtoffline_ai__servicing || immobilized
    ground_v23_phys_release(unit)
    driveRoute.physical = false
    if driveRoute.count > 0
      ground_nav_reset(driveRoute,unit.eid,unit.pos,now)
    ground_ai__squadOrder = 0
    ground_ai__driveState = 0
    wtoffline_ai__routeGoal = -1
    wtoffline_ai__routeDistance = 0.0
    ground_ai__loopAt = 0.0
    return
  let hull = ground_ai_hull(unit)
  let facing = normalize(ground_ai_flat(unit.unitTm[0]))
  let velocity = ground_ai_flat(unit.vel)
  let speed = length(velocity)
  var march = wtoffline_ai__routeDistance > 0.0
  let reverseSpeed = min(2.6,task_speed__gearing.y*0.70)
  let repairMove = now < ground_ai__repairUntil
  let preferOpenLane = (ground_ai_party_key(wtoffline_ai__tactic).empty() && !repairMove &&
    now-ground_ai__lastSeen >= 5.0 && !as_gm(unit).isShooting && now >= ground_ai__avoidUntil && ground_ai__squadOrder == 0)
  let direction = speed >= 0.6 ? velocity/speed : ground_ai__driveState == 2 ? -facing : facing
  let look = ground_ai_obstacle_look(speed,hull.x)
  let trafficTime = min(1.7,0.90+speed*0.06)
  var finish = unit.pos
  var hit = unit.pos
  var crush = GroundAiCrushable()
  let forwardDrive = march && ground_ai__driveState == 0 && !repairMove && dot(direction,facing) > 0.7
  let check = speed >= 0.6 || ground_ai__driveState == 2
  let waypointOffset = ground_ai_flat(wtoffline_ai__routeWaypoint-unit.pos)
  let waypointSpan = length(waypointOffset)
  let track = waypointOffset/max(waypointSpan,0.01)
  let onLeg = forwardDrive && waypointSpan > 1.0 && dot(track,direction) > 0.78
  // Check braking distance along the approved leg, ending at the last
  // verified pose. A wall past the next bend should not trigger a stop.
  let legLook = min(look,waypointSpan+hull.x+0.45)
  var wall = (check && (onLeg || !forwardDrive) && !ground_ai_corridor(unit,onLeg ? track : direction,
    onLeg ? legLook : look,hull,finish,hit,forwardDrive ? mass : 0.0,crush,true))
  if !wall && check && forwardDrive && dot(track,direction) < 0.985
    // The actual momentum can cut across the planned centreline while
    // turning. Test the swept outer corner over the distance to steer back.
    let alignment = clamp(dot(facing,direction),0.0,1.0)
    var sweptHull = hull
    sweptHull.y = max(hull.y,hull.y*alignment+hull.x*sqrt(1.0-alignment*alignment))+0.22
    let driftLook = min(look,hull.x+1.0+speed*0.65)
    wall = !ground_ai_corridor(unit,direction,driftLook,sweptHull,finish,hit,mass,crush)
  var wreckHit = unit.pos
  let wreck = ((onLeg || ground_ai__driveState == 2 || (forwardDrive && speed >= 0.6)) &&
    ground_ai_wreck(unit,onLeg ? track : direction,onLeg ? min(waypointSpan,look-hull.x) : min(look-hull.x,6.0),wreckHit))
  let allowFollow = onLeg && dot(direction,facing) > 0.92 && dot(track,direction) > 0.92
  var followLimit = FLT_MAX
  let trafficDirection = onLeg && speed < 1.2 ? track : direction
  let traffic = ((check || onLeg) && !wall && ground_ai_traffic(unit,trafficDirection,trafficTime,
    onLeg ? max(speed,1.5) : speed,ground_ai__driveState == 2,allowFollow,followLimit))

  if ground_ai__driveState == 2
    let reached = waypointSpan < 0.9 || dot(track,facing) >= -0.10
    if reached || now >= ground_ai__stateUntil || wall || wreck || traffic
      let backed = dot(ground_ai_flat(unit.pos-wtoffline_ai__progressOrigin),-facing)
      if backed < 0.3
        ground_ai__reverseRetryAt = now+18.0
      if GROUND_AI_TRACE
        print("WTOFFLINE GROUND_AI reverse_finished actor={unit__missionName} metres={backed}\n")
      ground_v23_halt(unit,driveRoute)
      ground_ai__driveState = 0
      wtoffline_ai__routeDistance = 0.0
      wtoffline_ai__routeThink = now+0.4
    else
      ground_v23_order(driveRoute,unit,wtoffline_ai__routeWaypoint,facing,reverseSpeed,now,true,false)
    return
  if ground_ai__driveState == 3
    if speed > 0.65 || now < ground_ai__stateUntil
      ground_v23_brake(unit,driveRoute,facing,now,false)
      return
    ground_ai__driveState = 0
    wtoffline_ai__routeThink = now
  if ground_ai__driveState == 1
    if speed > 0.75
      if now >= ground_ai__stateUntil
        ground_v23_halt(unit,driveRoute)
        ground_ai__stateUntil = now+0.85
      return
    let back = max(3.5,hull.x+1.5)
    // An early stop leaves room to route around the obstruction in forward gear.
    let boxedIn = now < ground_ai__avoidUntil && ground_ai_distance(unit.pos,ground_ai__avoid) <= hull.x+4.0
    let canReverse = boxedIn && now >= ground_ai__reverseRetryAt && speed <= 0.75 && reverseSpeed > 0.15
    let rearClear = canReverse && ground_ai_reverse_site(unit,facing,back,hull,finish)
    if rearClear
      wtoffline_ai__routeWaypoint = finish
      ground_v23_order(driveRoute,unit,finish,facing,reverseSpeed,now,true,true)
      ground_ai__driveState = 2
      ground_ai__stateUntil = now+min(5.5,1.3+back/max(0.5,reverseSpeed))
      wtoffline_ai__routeDistance = back
      wtoffline_ai__progressOrigin = unit.pos
      if GROUND_AI_TRACE
        print("WTOFFLINE GROUND_AI reverse actor={unit__missionName} from={unit.pos} to={finish}\n")
      return
    ground_ai__driveState = 0
    wtoffline_ai__routeThink = now
  elif wreck
    ground_v23_halt(unit,driveRoute)
    ground_ai__avoid = wreckHit
    ground_ai__avoidUntil = now+7.0
    ground_ai__driveState = 1
    ground_ai__stateUntil = now+0.6
    wtoffline_ai__routeDistance = 0.0
    wtoffline_ai__progressTime = 0.0
    if GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI wreck_yield actor={unit__missionName} speed={speed} at={wreckHit}\n")
    return
  elif wall
    ground_v23_brake(unit,driveRoute,facing,now,true)
    ground_ai__driveState = 3
    ground_ai__stateUntil = now+0.25+float(slot%5)*0.10
    wtoffline_ai__routeDistance = 0.0
    wtoffline_ai__progressTime = 0.0
    ground_ai__loopAt = 0.0
    if forwardDrive
      ground_clear_offer(unit,hit,direction,now)
    if GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI blocked actor={unit__missionName} speed={speed} at={hit}\n")
    return
  elif traffic && march
    if preferOpenLane && now >= driveRoute.laneCheckAt
      driveRoute.laneCheckAt = now+2.5+float(slot%5)*0.17
      var lane = wtoffline_ai__routeWaypoint
      var laneCrush = GroundAiCrushable()
      if ground_ai_open_lane(unit,wtoffline_ai__routeWaypoint,hull,turnRadius,mass,slot,lane,laneCrush)
        let bearing = normalize(ground_ai_flat(lane-unit.pos))
        if !ground_ai_traffic(unit,bearing,min(5.0,hull.x+1.5))
          let pace = min(5.0,min(ground_ai__requestedSpeed,ground_ai_crush_approach(hull.x,laneCrush)))
          wtoffline_ai__routeWaypoint = lane
          wtoffline_ai__routeThink = now+0.9
          driveRoute.yielding = false
          ground_v23_order(driveRoute,unit,lane,bearing,pace,now,false,true)
          if GROUND_AI_TRACE
            print("WTOFFLINE GROUND_AI open_lane actor={unit__missionName} t={now} waypoint={lane}\n")
          return
    // Brake without releasing the physical controls or discarding the route.
    ground_v23_brake(unit,driveRoute,facing,now,!driveRoute.yielding)
    if GROUND_AI_TRACE && !driveRoute.yielding
      print("WTOFFLINE GROUND_AI traffic_yield actor={unit__missionName} speed={speed} pos={unit.pos}\n")
    driveRoute.yielding = true
    wtoffline_ai__progressTime = now
    wtoffline_ai__progressOrigin = unit.pos
    ground_ai__loopAt = 0.0
    return
  if driveRoute.yielding
    driveRoute.yielding = false
    wtoffline_ai__routeThink = now
    if march && !driveRoute.physical
      ground_ai_issue_move(unit,wtoffline_ai__routeWaypoint,track,ground_ai__requestedSpeed,false)

  if repairMove
    ground_v23_phys_release(unit)
    driveRoute.physical = false
    if ground_ai__repairMoved
      return
    if march
      ground_v23_halt(unit,driveRoute)
      wtoffline_ai__routeDistance = 0.0
    if speed > 0.8
      return
    let back = max(4.0,hull.x+2.0)
    let rearClear = now >= ground_ai__reverseRetryAt && reverseSpeed > 0.15 && ground_ai_reverse_site(unit,facing,back,hull,finish)
    if rearClear && !ground_ai_visible(finish+float3(0.0,hull.z,0.0),ground_ai__seenPosition)
      wtoffline_ai__routeWaypoint = finish
      ground_v23_order(driveRoute,unit,finish,facing,reverseSpeed,now,true,true)
      ground_ai__repairMoved = true
      ground_ai__driveState = 2
      ground_ai__stateUntil = min(ground_ai__repairUntil,now+1.5+back/max(0.5,reverseSpeed))
      wtoffline_ai__routeDistance = back
      wtoffline_ai__progressOrigin = unit.pos
      return
    ground_ai__repairUntil = now
    return

  if ground_ai__closeCombat
    let foe = get_unit_by_eid(wtoffline_ai__target)
    let recent = now-ground_ai__lastSeen < 0.48
    let engaged = foe != null && foe.isAlive && recent && ground_ai_distance(unit.pos,foe.pos) <= GROUND_AI_CLOSE_DUEL
    if (engaged || now < ground_ai__engageUntil) && ground_ai__engageAction != 3 && ground_ai__engageAction != 4
      ground_v23_phys_release(unit)
      driveRoute.physical = false
    if ground_ai__engageAction == 2 && now >= ground_ai__engageUntil && now < ground_ai__coverUntil && !engaged
      if ground_ai_primary_reloading(unit)
        return
      if ground_ai_peek(driveRoute,unit,ground_ai__peekOrigin,facing,hull,now)
        ground_ai__engageAction = 4
        ground_ai__engageUntil = now+2.0
        if GROUND_AI_TRACE
          print("WTOFFLINE GROUND_AI close_maneuver actor={unit__missionName} t={now} action=4 speed={speed}\n")
        return
    if engaged && ground_ai__engageAction == 4
      ground_ai__engageUntil = now
    if engaged || now < ground_ai__engageUntil
      if engaged && now >= ground_ai__engageUntil
        let allowReverse = speed <= 0.65 && reverseSpeed > 0.2 && now >= ground_ai__reverseRetryAt
        let turretStalled = speed <= 0.65 && ground_ai__aimProgress.x < 0.9 && now-ground_ai__aimProgress.y > 0.9
        let closeMove = ground_ai_close_move(unit,foe,hull,facing,allowReverse,turretStalled)
        ground_ai__engageUntil = now+(closeMove.action == 3 ? 1.35 : 0.72)
        wtoffline_ai__routeDistance = 0.0
        wtoffline_ai__progressTime = 0.0
        ground_ai__loopAt = 0.0
        if GROUND_AI_TRACE && closeMove.action != ground_ai__engageAction
          print("WTOFFLINE GROUND_AI close_maneuver actor={unit__missionName} t={now} action={closeMove.action} speed={speed}\n")
        if closeMove.action == 2
          let back = ground_ai_distance(unit.pos,closeMove.destination)
          ground_ai__peekOrigin = unit.pos
          wtoffline_ai__routeWaypoint = closeMove.destination
          ground_v23_order(driveRoute,unit,closeMove.destination,facing,reverseSpeed,now,true,true)
          ground_ai__driveState = 2
          ground_ai__stateUntil = now+min(5.5,1.0+back/max(0.5,reverseSpeed))
          ground_ai__engageUntil = ground_ai__stateUntil+0.4
          ground_ai__coverUntil = now+12.0
          ground_ai__reverseRetryAt = now+7.0
          wtoffline_ai__progressOrigin = unit.pos
          wtoffline_ai__routeDistance = back
        elif closeMove.action == 3
          ground_v23_order(driveRoute,unit,closeMove.destination,closeMove.direction,2.8,now,false,true)
        elif ground_ai__engageAction != 1 || speed > 0.75
          ground_v23_halt(unit,driveRoute)
        ground_ai__engageAction = closeMove.action
      return
    if ground_ai__engageAction != 0
      if ground_ai__engageAction == 3 || ground_ai__engageAction == 4
        ground_v23_halt(unit,driveRoute)
      ground_ai__engageAction = 0
      wtoffline_ai__routeThink = now

  let movementLimit = min(ground_ai_crush_approach(hull.x,crush),followLimit)
  if forwardDrive && !wall && !traffic
    if GROUND_CONTACT_TRACE && crush.distance <= hull.x+3.0
      print("WTOFFLINE GROUND_PROP approach actor={unit__missionName} eid={uint(unit.eid)} handle={crush.handle} name={crush.name} t={now} speed={speed} distance={crush.distance} shooting={as_gm(unit).isShooting} pos={crush.point}\n")
    if movementLimit+0.4 < ground_ai__requestedSpeed && dot(track,facing) > 0.7
      ground_v23_drive(driveRoute,unit,unit__missionName,wtoffline_ai__routeWaypoint,facing,hull,turnRadius,speed,
        movementLimit,reverseSpeed,now,ground_ai__avoid,now < ground_ai__avoidUntil,mass,true)
      ground_ai__requestedSpeed = movementLimit
      if GROUND_AI_TRACE && followLimit == movementLimit
        print("WTOFFLINE GROUND_AI rolling_follow actor={unit__missionName} requested={movementLimit} actual={speed}\n")

  if march && !as_gm(unit).isShooting
    var loop = false
    if ground_ai__loopAt <= 0.0 || now >= ground_ai__loopAt+12.0
      loop = ground_ai__loopAt > 0.0 && ground_ai_distance(unit.pos,ground_ai__loopOrigin) < 8.0
      ground_ai__loopAt = now
      ground_ai__loopOrigin = unit.pos
    var stalled = false
    if wtoffline_ai__progressTime <= 0.0 || ground_ai_distance(unit.pos,wtoffline_ai__progressOrigin) > 7.0
      wtoffline_ai__progressTime = now
      wtoffline_ai__progressOrigin = unit.pos
    elif now-wtoffline_ai__progressTime >= (speed < 0.5 ? 6.0 : 10.0)
      stalled = true
    if stalled || loop
      // Rejoin the planned route from the current pose. No obstacle was found.
      if stalled && speed < 0.75 && waypointSpan > 1.0
        driveRoute.stalledAt = unit.pos
        driveRoute.stalledDirection = track
        driveRoute.stalledUntil = now+4.0
      ground_nav_reset(driveRoute,unit.eid,unit.pos,now)
      ground_ai__failures++
      march = false
      wtoffline_ai__routeDistance = 0.0
      wtoffline_ai__routeThink = now
      wtoffline_ai__progressTime = 0.0
      ground_ai__loopAt = 0.0
      if GROUND_AI_TRACE
        print("WTOFFLINE GROUND_AI stalled actor={unit__missionName} loop={loop} speed={speed} pos={unit.pos}\n")
  else
    wtoffline_ai__progressTime = 0.0
    ground_ai__loopAt = 0.0
  let passedWaypoint = march && now >= ground_ai__avoidUntil && dot(track,facing) < -0.10
  let handoffReady = march && (passedWaypoint || waypointSpan <= max(3.5,speed*0.8))
  if now < wtoffline_ai__routeThink && !handoffReady
    if march && ground_ai__requestedSpeed > 0.0
      ground_v23_drive(driveRoute,unit,unit__missionName,wtoffline_ai__routeWaypoint,facing,hull,turnRadius,speed,
        ground_ai__requestedSpeed,reverseSpeed,now,ground_ai__avoid,now < ground_ai__avoidUntil,mass,false)
    return
  wtoffline_ai__routeThink = now+0.9+float(slot%5)*0.06

  // Capture state belongs to the mission entity, not to each unit.
  let known = now-ground_ai__lastSeen < (wtoffline_ai__persona >= 3 ? 8.0 : 5.0)
  let cruise = mission_drive_cruise(unit,task_speed__gearing.x,0.93)
  var squadOrder = 0
  var squadParking = unit.pos
  if ground_ai__squadCoordination && ground_ai__failures < 2 && now >= ground_ai__retryUntil
    query() <| $ [es] (wtoffline_map__squadSupport, wtoffline_map__squadFlank : EntityId;
        wtoffline_map__squadGoal : int; wtoffline_map__squadUntil : float; wtoffline_map__squadDestination : float3)
      if now >= wtoffline_map__squadUntil || wtoffline_ai__routeGoal != wtoffline_map__squadGoal
        return
      if unit.eid == wtoffline_map__squadSupport && ground_ai__assignedRole == GROUND_ROLE_SUPPORT
        squadOrder = GROUND_SQUAD_HOLD
      elif unit.eid == wtoffline_map__squadFlank && ground_ai__assignedRole == GROUND_ROLE_FLANK
        let destination = wtoffline_map__squadDestination
        squadOrder = GROUND_SQUAD_IN_POSITION
        if ground_ai_distance(unit.pos,destination) > 5.0
          squadOrder = GROUND_SQUAD_MOVE
          squadParking = destination
  let orderChanged = squadOrder != ground_ai__squadOrder
  ground_ai__squadOrder = squadOrder
  if GROUND_AI_TRACE && orderChanged
    print("WTOFFLINE GROUND_AI squad_order actor={unit__missionName} order={squadOrder} t={now} goal={wtoffline_ai__routeGoal} pos={unit.pos}\n")
  var duty = GroundAiDutyPlan(goal=wtoffline_ai__routeGoal,role=ground_ai__assignedRole,parking=squadParking)
  if squadOrder == 0
    duty = ground_ai_choose_goal(unit,team,slot,hull,facing,now,cruise,march && !orderChanged,known,ground_ai__adaptive,
      wtoffline_ai__tactic,wtoffline_ai__routeGoal,ground_ai__failures,ground_ai__retryGoal,ground_ai__assignedRole,
      ground_ai__retryUntil,ground_ai__dutyUntil,ground_ai__capturePriority,ground_ai__flankInclination,
      ground_ai__seenPosition,ground_ai__park)
  let goal = duty.goal
  let parking = duty.parking
  let assignedRole = duty.role
  let roleChanged = goal >= 0 && ground_ai__adaptive && ground_ai__assignedRole != assignedRole
  if goal < 0 || ground_ai_distance(unit.pos,parking) < 3.0
    if driveRoute.count > 0
      ground_nav_reset(driveRoute,unit.eid,unit.pos,now)
    if march || (squadOrder != 0 && speed > 0.75)
      ground_v23_halt(unit,driveRoute)
    wtoffline_ai__routeDistance = 0.0
    if GROUND_AI_TRACE && goal >= 0 && (march || goal != wtoffline_ai__routeGoal)
      print("WTOFFLINE GROUND_AI arrived actor={unit__missionName} goal={goal} pos={unit.pos}\n")
    if goal >= 0 && squadOrder == 0
      wtoffline_ai__routeGoal = goal
      ground_ai__park = parking
      if roleChanged
        ground_ai__assignedRole = assignedRole
        ground_ai__dutyUntil = now+15.0
        if GROUND_AI_TRACE
          print("WTOFFLINE GROUND_AI duty actor={unit__missionName} t={now} goal={goal} role={assignedRole} pos={unit.pos}\n")
    return
  let remaining = ground_ai_distance(parking,unit.pos)
  let avoidActive = now < ground_ai__avoidUntil
  let horizon = min(75.0,max(24.0,cruise*4.0))
  if (roleChanged || orderChanged || goal != wtoffline_ai__routeGoal) && driveRoute.count > 0
    ground_nav_reset(driveRoute,unit.eid,parking,now)
  let hasDriveRoute = driveRoute.actor == unit.eid && driveRoute.next < driveRoute.count
  let handoff = hasDriveRoute ? max(4.0,speed*1.25) : max(3.0,speed*0.68)
  if !roleChanged && !orderChanged && goal == wtoffline_ai__routeGoal && march && !passedWaypoint && waypointSpan > handoff
    var directionToPoint = track
    var distance = waypointSpan
    var limit = movementLimit
    var extended = false
    // Extend a clear straight segment before the native driver reaches its stop marker.
    if !hasDriveRoute && waypointSpan < max(9.0,speed*1.25) && remaining > waypointSpan+12.0 && !avoidActive
      let towardsGoal = normalize(ground_ai_flat(parking-unit.pos))
      if dot(towardsGoal,track) > 0.975 && dot(facing,towardsGoal) > 0.94
        var next = wtoffline_ai__routeWaypoint
        var nextCrush = GroundAiCrushable()
        if ground_ai_route_candidate(unit,parking,hull,turnRadius,horizon,ground_ai__avoid,false,mass,next,nextCrush,-1.0,true)
          let nextDistance = ground_ai_distance(unit.pos,next)
          if nextDistance > waypointSpan+10.0
            wtoffline_ai__routeWaypoint = next
            directionToPoint = towardsGoal
            distance = nextDistance
            limit = min(limit,ground_ai_crush_approach(hull.x,nextCrush))
            extended = true
    let bendLimit = hasDriveRoute ? ground_nav_corner_limit(driveRoute,unit.pos,hull.x,speed,cruise) : cruise
    let updatedSpeed = min(ground_ai_speed(directionToPoint,facing,distance,remaining,turnRadius,cruise),min(limit,bendLimit))
    let recoveringSpeed = updatedSpeed > ground_ai__requestedSpeed+1.2
    let finalOrTightTurn = bendLimit < cruise || remaining <= distance+5.0 || dot(directionToPoint,facing) < 0.76
    let slowing = finalOrTightTurn && updatedSpeed+1.4 < ground_ai__requestedSpeed && speed > updatedSpeed+0.4
    let reissue = extended || recoveringSpeed || slowing
    let requestedSpeed = reissue ? updatedSpeed : ground_ai__requestedSpeed
    ground_v23_drive(driveRoute,unit,unit__missionName,wtoffline_ai__routeWaypoint,facing,hull,turnRadius,speed,
      requestedSpeed,reverseSpeed,now,ground_ai__avoid,avoidActive,mass,reissue)
    if reissue
      ground_ai__requestedSpeed = updatedSpeed
      if GROUND_AI_TRACE
        if extended
          print("WTOFFLINE GROUND_AI extend actor={unit__missionName} goal={goal} requested={updatedSpeed} actual={speed}\n")
        else
          print("WTOFFLINE GROUND_AI speed_adjust actor={unit__missionName} goal={goal} requested={updatedSpeed} actual={speed}\n")
    return
  if !ground_ai__adaptive
    ground_ai__park = parking
    wtoffline_ai__routeGoal = goal
  let forward = normalize(ground_ai_flat(parking-unit.pos))
  var waypoint = unit.pos
  var routeCrush = GroundAiCrushable()
  // Prefer a checked forward formation slot only when choosing a fresh
  // waypoint. The native controller retains its own speed and recovery.
  var followsParty = false
  if squadOrder == 0 && !known && !as_gm(unit).isShooting && !avoidActive
    let party = ground_ai_party_march(unit,wtoffline_ai__tactic,slot)
    if party.following && ground_ai_route_in_bounds(unit,party.destination)
      let span = ground_ai_party_forward_span(unit.pos,facing,party.destination)
      if span > 0.0
        followsParty = ground_ai_route_candidate(unit,party.destination,hull,turnRadius,min(horizon,38.0),
          ground_ai__avoid,false,mass,waypoint,routeCrush,-1.0,true)
  var clear = followsParty
  var usingDriveRoute = false
  let planFirst = remaining > 30.0 || avoidActive
  if !clear && planFirst
    usingDriveRoute = ground_nav_pick(driveRoute,unit,parking,facing,hull,turnRadius,horizon,speed,cruise,now,
      ground_ai__avoid,avoidActive,mass,waypoint,routeCrush)
    clear = usingDriveRoute
  if !clear
    clear = ground_ai_route_candidate(unit,parking,hull,turnRadius,horizon,ground_ai__avoid,avoidActive,mass,waypoint,routeCrush,now,true)
    clear = clear && !ground_nav_repeats_stall(driveRoute,unit.pos,waypoint,now)
  if !clear && !planFirst
    usingDriveRoute = ground_nav_pick(driveRoute,unit,parking,facing,hull,turnRadius,horizon,speed,cruise,now,
      ground_ai__avoid,avoidActive,mass,waypoint,routeCrush)
    clear = usingDriveRoute
  if !clear
    let steeringSide = forward.x*facing.z-forward.z*facing.x
    let scheduledSide = slot%2 == 0 ? 1.0 : -1.0
    let preferred = ground_ai__adaptive && abs(steeringSide) > 0.18 ? sign(steeringSide) : scheduledSide
    for angle in fixed_array(0.44,-0.44,0.91,-0.91,1.45,-1.45,2.0,-2.0)
      let turn = angle*preferred
      let rotated = float3(forward.x*cos(turn)-forward.z*sin(turn),0.0,forward.z*cos(turn)+forward.x*sin(turn))
      let candidate = unit.pos+rotated*min(30.0,max(13.0,remaining))
      if (ground_ai_route_candidate(unit,candidate,hull,turnRadius,38.0,ground_ai__avoid,avoidActive,mass,waypoint,routeCrush,-1.0,true) &&
          !ground_nav_repeats_stall(driveRoute,unit.pos,waypoint,now))
        clear = true
        break
  if !clear && !avoidActive
    // Try a short forward exit from the current pose before abandoning the
    // goal. Never reset the hull to chase the connector it just passed.
    let side = slot%2 == 0 ? 1.0 : -1.0
    for angle in fixed_array(0.0,0.52,-0.52,0.95,-0.95)
      let turn = angle*side
      let exit = float3(facing.x*cos(turn)-facing.z*sin(turn),0.0,facing.z*cos(turn)+facing.x*sin(turn))
      let advance = max(9.0,2.0*turnRadius+1.0)
      let candidate = unit.pos+exit*advance
      if (ground_ai_route_candidate(unit,candidate,hull,turnRadius,advance,unit.pos,false,mass,waypoint,routeCrush,-1.0,true) &&
          !ground_nav_repeats_stall(driveRoute,unit.pos,waypoint,now))
        clear = true
        break
  if !clear
    ground_v23_halt(unit,driveRoute)
    wtoffline_ai__routeDistance = 0.0
    ground_ai__failures++
    if ground_ai__failures >= 3
      ground_ai__retryGoal = goal
      ground_ai__retryUntil = now+(ground_ai__adaptive ? 6.0 : 10.0)+float(slot%5)
      ground_ai__failures = 0
    return
  if ground_ai_distance(unit.pos,wtoffline_ai__progressOrigin) > 10.0
    ground_ai__failures = 0
  if preferOpenLane && squadOrder == 0 && now >= driveRoute.laneCheckAt
    var lane = waypoint
    var laneCrush = GroundAiCrushable()
    driveRoute.laneCheckAt = now+2.5+float(slot%5)*0.17
    if ground_ai_open_lane(unit,waypoint,hull,turnRadius,mass,slot,lane,laneCrush)
      waypoint = lane
      routeCrush = laneCrush
      if GROUND_AI_TRACE
        print("WTOFFLINE GROUND_AI open_lane actor={unit__missionName} t={now} waypoint={lane}\n")
  let dir = normalize(ground_ai_flat(waypoint-unit.pos))
  let span = ground_ai_distance(waypoint,unit.pos)
  let bendLimit = usingDriveRoute ? ground_nav_corner_limit(driveRoute,unit.pos,hull.x,speed,cruise) : cruise
  let requested = min(ground_ai_speed(dir,facing,span,remaining,turnRadius,cruise),
    min(bendLimit,min(followLimit,ground_ai_crush_approach(hull.x,routeCrush))))
  if requested > 0.0
    if ground_ai__adaptive && squadOrder == 0
      ground_ai__park = parking
      wtoffline_ai__routeGoal = goal
      if roleChanged
        ground_ai__assignedRole = assignedRole
        ground_ai__dutyUntil = now+15.0
        if GROUND_AI_TRACE
          print("WTOFFLINE GROUND_AI duty actor={unit__missionName} t={now} goal={goal} role={assignedRole} pos={unit.pos}\n")
    ground_v23_drive(driveRoute,unit,unit__missionName,waypoint,facing,hull,turnRadius,speed,requested,
      reverseSpeed,now,ground_ai__avoid,avoidActive,mass,true)
    ground_ai__requestedSpeed = requested
    wtoffline_ai__routeWaypoint = waypoint
    wtoffline_ai__routeDistance = remaining
    if GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI drive actor={unit__missionName} goal={goal} requested={requested} actual={speed} from={unit.pos} to={waypoint}\n")
      if usingDriveRoute
        print("WTOFFLINE GROUND_AI route_follow actor={unit__missionName} source={driveRoute.source} cursor={driveRoute.next} count={driveRoute.count} remaining={remaining}\n")
      if followsParty
        print("WTOFFLINE GROUND_AI party_follow actor={unit__missionName} goal={goal} slot={slot} waypoint={waypoint}\n")

[es(tag=server, after=ground_ai_drive_es, REQUIRE=wtoffline_ground_bot_physics)]
def ground_v23_physics_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string;
                          var vehicle_net_phys : VehiclePhysActor&;
                          wtoffline_ai__formationSlot, team : int; task_speed__ordinary, wtoffline_ai__enabled,
                          wtoffline_ai__antiAir, wtoffline_ai__servicing, setting__forcePlayerPhysics : bool;
                          var wtoffline_ai__routeThink : float&)
  if AIMOD_ENABLED && AIMOD_ENABLE_NAV_OVERRIDE && task_speed__ordinary && !wtoffline_ai__antiAir
    return
  ground_v23_phys_tick(unit__ref.unit,unit__missionName,wtoffline_ai__formationSlot,team,vehicle_net_phys,
    task_speed__ordinary,wtoffline_ai__enabled,wtoffline_ai__antiAir,wtoffline_ai__servicing,
    setting__forcePlayerPhysics,act.dt,act.curTime,wtoffline_ai__routeThink)

[es(tag=server, no_order)]
def wtoffline_ai_objective_es(act : UpdateStageInfoAct;
                              var unit__ref : UnitRef&; team : int;
                              unit__missionName : string; task_speed__ordinary : bool; task_speed__gearing : float2; transform : float3x4;
                              wtoffline_ai__enabled : bool; wtoffline_ai__antiAir : bool;
                              wtoffline_ai__servicing : bool;
                              wtoffline_ai__formationSlot : int;
                              wtoffline_ai__tactic : string;
                              ground_ai__driverReady : bool = false;
                              ground_ai__lastSeen : float = -100.0;
                              var wtoffline_ai__routeThink : float&;
                              var wtoffline_ai__routeDistance : float&;
                              var wtoffline_ai__stalled : float&;
                              var wtoffline_ai__progressOrigin : float3&;
                              var wtoffline_ai__progressTime : float&;
                              var wtoffline_ai__routeGoal : int&;
                              var wtoffline_ai__routeWaypoint : float3&)
  if AIMOD_ENABLED && AIMOD_ENABLE_NAV_OVERRIDE && task_speed__ordinary && !wtoffline_ai__antiAir
    return
  if ground_ai__driverReady || !wtoffline_ai__enabled || wtoffline_ai__antiAir || unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed || as_gm(unit__ref.unit) == null
    return
  if wtoffline_ai__servicing
    return
  wtoffline_ai__routeThink -= act.dt
  if wtoffline_ai__routeThink > 0.0
    return
  wtoffline_ai__routeThink = 5.0
  query() <| $ [es] (wtoffline_map__capture0 : string; wtoffline_map__capture1 : string;
                      wtoffline_map__capture2 : string; wtoffline_map__owner0 : int;
                      wtoffline_map__owner1 : int; wtoffline_map__owner2 : int;
                      wtoffline_map__radius0 : float; wtoffline_map__radius1 : float;
                      wtoffline_map__radius2 : float)
    var goal = 3
    var distance = FLT_MAX
    var goalArea = team == 1 ? "bot_spawn_enemy_0" : "bot_spawn_ally_0"
    var destination = get_area_center_by_name(goalArea)
    // Count non-AA ground bots of this team by role, then let the two groups
    // fill each other's position when one side is depleted: a guerrilla bot
    // switches to capture when no capture bot is alive, and a capture bot
    // switches to guerrilla only when the doctrine actually has a guerrilla
    // group whose members all died and spares remain.
    var captureAlive = 0
    var guerrillaAlive = 0
    var guerrillaTotal = 0
    query() <| $ [es] (team aka friendlyTeam : int; unit__ref aka friendly : UnitRef;
                        wtoffline_ai__tactic aka friendlyTactic : string;
                        wtoffline_ai__antiAir aka friendlyAA : bool)
      if friendlyTeam != team || friendly.unit == null || as_gm(friendly.unit) == null || friendlyAA
        return
      if ground_ai_base_tactic(friendlyTactic) == "capture"
        if friendly.unit.isAlive && !friendly.unit.isDelayed
          captureAlive++
      elif ground_ai_base_tactic(friendlyTactic) == "flank" || ground_ai_base_tactic(friendlyTactic) == "overwatch" || ground_ai_base_tactic(friendlyTactic) == "mixed"
        guerrillaTotal++
        if friendly.unit.isAlive && !friendly.unit.isDelayed
          guerrillaAlive++
    var guerrilla = false
    if ground_ai_base_tactic(wtoffline_ai__tactic) == "capture"
      guerrilla = guerrillaTotal > 0 && guerrillaAlive == 0 && captureAlive > 1
    else
      guerrilla = captureAlive > 0
    if guerrilla
      // Guerrilla group: never enter a capture circle. Actively hunt the
      // nearest living enemy ground vehicle; when none is visible, advance with
      // the frontline toward the enemy spawn. Either way spread laterally by
      // formation slot so the group does not stack on one lane.
      let side = wtoffline_ai__formationSlot % 2 == 0 ? 1.0 : -1.0
      var hunt = destination
      var huntDist = FLT_MAX
      query() <| $ [es] (unit__ref aka foe : UnitRef; team aka foeTeam : int; unit__missionName aka foeName : string)
        if foeTeam == team || foeTeam <= 0 || foe.unit == null || !foe.unit.isAlive || foe.unit.isDelayed || as_gm(foe.unit) == null
          return
        if foeName != "player" && !starts_with(foeName, "ally_") && !starts_with(foeName, "enemy_")
          return
        var delta = foe.unit.pos - unit__ref.unit.pos
        delta.y = 0.0
        let d = length_sq(delta)
        if d < huntDist
          huntDist = d
          hunt = foe.unit.pos
      if huntDist < FLT_MAX
        var toHunt = hunt - unit__ref.unit.pos
        toHunt.y = 0.0
        if length(toHunt) > 1.0
          let forward = normalize(toHunt)
          let left = float3(-forward.z, 0.0, forward.x)
          let lane = 100.0 + float(wtoffline_ai__formationSlot % 6) * 70.0
          if ground_ai_base_tactic(wtoffline_ai__tactic) == "overwatch"
            destination = unit__ref.unit.pos + forward * (length(toHunt) * 0.6) + left * (side * lane)
          else
            destination = hunt + left * (side * lane)
      else
        var toEnemy = destination - unit__ref.unit.pos
        toEnemy.y = 0.0
        if length(toEnemy) > 1.0
          let forward = normalize(toEnemy)
          let left = float3(-forward.z, 0.0, forward.x)
          let lane = 60.0 + float(wtoffline_ai__formationSlot % 6) * 50.0
          if ground_ai_base_tactic(wtoffline_ai__tactic) == "overwatch"
            destination = unit__ref.unit.pos + forward * (length(toEnemy) * 0.5) + left * (side * lane)
          else
            destination = destination + left * (side * lane)
    elif !wtoffline_map__capture0.empty()
      for index in range(0, 3)
        let owner = index == 0 ? wtoffline_map__owner0 : index == 1 ? wtoffline_map__owner1 : wtoffline_map__owner2
        if owner == team
          continue
        let name = index == 0 ? wtoffline_map__capture0 : index == 1 ? wtoffline_map__capture1 : wtoffline_map__capture2
        if name.empty()
          continue
        let pos = get_area_center_by_name(name)
        var separation = pos - unit__ref.unit.pos
        separation.y = 0.0
        var assigned = 0
        query() <| $ [es] (team aka friendlyTeam : int; unit__ref aka friendly : UnitRef;
                            wtoffline_ai__routeGoal aka friendlyGoal : int)
          if friendlyTeam == team && friendly.unit != null && friendly.unit.isAlive && !friendly.unit.isDelayed && friendlyGoal == index
            assigned++
        // Commit to the chosen uncaptured point. Penalize crowded objectives only
        // when choosing a new one, so another tank moving cannot reverse our path.
        let dist = index == wtoffline_ai__routeGoal ? -1.0 : length(separation) + float(assigned) * 350.0
        if dist < distance
          goal = index
          goalArea = name
          destination = pos
          distance = dist
    let radius = goal == 0 ? wtoffline_map__radius0 : goal == 1 ? wtoffline_map__radius1 : goal == 2 ? wtoffline_map__radius2 : 120.0
    let nativeCenter = destination
    // Spread the stopping positions inside the original cap footprint. After
    // all caps are held, approach the enemy spawn on separate lanes instead.
    let angle = float(wtoffline_ai__formationSlot) * 2.399963
    let spread = max(0.0, radius - 10.0) * 0.7 * sqrt(float(wtoffline_ai__formationSlot + 1) / 12.0)
    destination.x += cos(angle) * spread
    destination.z += sin(angle) * spread
    let laneName = "bot_goal_{unit__missionName}_{goal}"
    let lanePosition = get_area_center_by_name(laneName)
    var useLane = lanePosition != float3(0.0)
    if useLane
      destination = lanePosition
    // Capture cylinders may be centred hundreds of metres above the playable
    // ground. Their volume centre is not a ground-vehicle navigation endpoint.
    let traceStart = float3(destination.x, max(destination.y, unit__ref.unit.pos.y) + 1000.0, destination.z)
    var groundDistance = 5000.0
    if tracedown_normalized(traceStart, groundDistance, ETF_LMESH | ETF_HEIGHTMAP)
      destination.y = traceStart.y - groundDistance
    else
      destination.y = unit__ref.unit.pos.y
    var structureDistance = 5000.0
    if tracedown_normalized(traceStart, structureDistance, ETF_RI | ETF_RI_PHYS | ETF_STRUCTURES) && traceStart.y - structureDistance > destination.y + 2.5
      // A spread point on a building roof is not a navigable tank destination.
      // Keep the original objective center instead of driving into that wall.
      destination = nativeCenter
      useLane = false
      let centerTrace = float3(destination.x, traceStart.y, destination.z)
      groundDistance = 5000.0
      if tracedown_normalized(centerTrace, groundDistance, ETF_LMESH | ETF_HEIGHTMAP)
        destination.y = centerTrace.y - groundDistance
    var horizontal = destination - unit__ref.unit.pos
    horizontal.y = 0.0
    let remaining = length(horizontal)
    if remaining < 6.0
      if wtoffline_ai__routeDistance >= 6.0
        set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)
      wtoffline_ai__routeDistance = remaining
      wtoffline_ai__stalled = 0.0
      wtoffline_ai__progressTime = 0.0
      return
    let ordinary = task_speed__ordinary && !unit__ref.unit.isHumanPlayer
    let cruise = ordinary ? mission_drive_cruise(unit__ref.unit,task_speed__gearing.x,0.85) : WTOFFLINE_AI_CRUISE_SPEED_MPS
    let gm = as_gm(unit__ref.unit)
    if goal != wtoffline_ai__routeGoal || gm.isShooting
      wtoffline_ai__progressOrigin = unit__ref.unit.pos
      wtoffline_ai__progressTime = 0.0
      wtoffline_ai__stalled = 0.0
    else
      // A valid detour can increase distance to the cap. Measure net movement
      // over a whole avoidance window instead of cancelling every such detour.
      wtoffline_ai__progressTime += 5.0
      if wtoffline_ai__progressTime >= 30.0
        var progress = unit__ref.unit.pos - wtoffline_ai__progressOrigin
        progress.y = 0.0
        wtoffline_ai__stalled = length_sq(progress) < 64.0 ? 30.0 : 0.0
        wtoffline_ai__progressOrigin = unit__ref.unit.pos
        wtoffline_ai__progressTime = 0.0
    wtoffline_ai__routeDistance = remaining
    // Ground AI drives cross-country toward the goal with the corridor checks
    // below; the road-only navmesh is not used so open terrain is passable.
    var toWaypoint = unit__ref.unit.pos - wtoffline_ai__routeWaypoint
    toWaypoint.y = 0.0
    // Preserve a progressing native obstacle path. Rebuild only after sustained
    // lack of progress; do not replace it with a straight route through houses.
    if goal == wtoffline_ai__routeGoal
      if wtoffline_ai__stalled < 30.0 && length_sq(toWaypoint) > 225.0
        return
      wtoffline_ai__stalled = 0.0
    var forward = destination - unit__ref.unit.pos
    forward.y = 0.0
    // After an imminent wall, first get clear locally; do not immediately
    // recreate the same long route against that facade.
    let horizon = min(wtoffline_ai__routeGoal == -3 ? 18.0 : 75.0, length(forward))
    if horizon < 1.0
      return
    forward = normalize(forward)
    let side = wtoffline_ai__formationSlot % 2 == 0 ? 1.0 : -1.0
    let box = gm.bodyBoundingBox
    let halfWidth = max(1.0, max(abs(box.boxMin.z), abs(box.boxMax.z)) + 0.2)
    let crushMass = ground_ai_crush_mass(unit__ref.unit,wtoffline_ai__tactic)
    var clear = false
    if wtoffline_ai__routeGoal >= -1 && !gm.isShooting && act.curTime-ground_ai__lastSeen >= 5.0
      let unit = unit__ref.unit
      let party = ground_ai_party_march(unit,wtoffline_ai__tactic,wtoffline_ai__formationSlot)
      if party.following && ground_ai_route_in_bounds(unit,party.destination)
        let facing = normalize(ground_ai_flat(unit.unitTm[0]))
        let span = ground_ai_party_forward_span(unit.pos,facing,party.destination)
        if span > 0.0
          let direction = ground_ai_flat(party.destination-unit.pos)/span
          clear = wtoffline_ground_corridor(unit.pos,direction,min(horizon,min(38.0,span)),halfWidth,crushMass,destination)
    for span in range(0, 2)
      if clear
        break
      let reach = span == 0 ? horizon : min(horizon, 18.0)
      for attempt in range(0, 10)
        // Include rear-quarter/reverse exits for a city dead end.
        let turn = attempt < 7 ? float((attempt + 1) / 2) * 0.48 * (attempt % 2 == 0 ? side : -side) : attempt == 7 ? 2.35 * side : attempt == 8 ? -2.35 * side : 3.141593
        let dir = float3(forward.x * cos(turn) - forward.z * sin(turn), 0.0, forward.z * cos(turn) + forward.x * sin(turn))
        let clearing = span == 0 && attempt == 0 ? unit__ref.unit : null
        if wtoffline_ground_corridor(unit__ref.unit.pos,dir,reach,halfWidth,crushMass,destination,clearing,act.curTime)
          clear = true
          break
      if clear || horizon <= 18.0
        break
    if !clear
      if wtoffline_ai__routeGoal != -2
        set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)
      wtoffline_ai__routeGoal = -2
      // A blocked short corridor may open as other vehicles move. Give the
      // navmesh another chance after a staggered pause instead of staying put.
      wtoffline_ai__routeThink = 15.0 + float(wtoffline_ai__formationSlot % 5)
      return
    wtoffline_ai__routeGoal = goal
    wtoffline_ai__routeWaypoint = destination
    var targetTm = transform
    targetTm[3] = destination
    var direction = destination - unit__ref.unit.pos
    direction.y = 0.0
    if length_sq(direction) > 1.0
      targetTm[0] = normalize(direction)
      targetTm[1] = float3(0.0, 1.0, 0.0)
      targetTm[2] = float3(-targetTm[0].z, 0.0, targetTm[0].x)
    let requested = ordinary ? ordinary_task_corner_speed(unit__ref.unit,destination,cruise) : WTOFFLINE_AI_CRUISE_SPEED_MPS
    if requested > 0.0
      set_destination_way_point(unit__ref.unit, "USE_SPLINE", targetTm, requested)
    print("WTOFFLINE AI objective actor={unit__missionName} goal={goal} destination={destination}\n")

// A bounded near-hull check watches the actual velocity, including native
// navmesh travel between five-second route decisions. It does not slow a tank
// merely because buildings are beside it, or teleport a tank out of geometry.
[es(tag=server, after=wtoffline_ai_objective_es)]
def wtoffline_ai_wall_guard_es(act : UpdateStageInfoAct;
                               var unit__ref : UnitRef&;
                               ground_ai__driverReady : bool = false;
                               wtoffline_ai__enabled : bool;
                               task_speed__ordinary : bool = false;
                               wtoffline_ai__antiAir : bool = false;
                               wtoffline_ai__servicing : bool;
                               wtoffline_ai__formationSlot : int;
                               wtoffline_ai__tactic : string;
                               var wtoffline_ai__obstacleThink : float&;
                               var wtoffline_ai__routeThink : float&;
                               var wtoffline_ai__routeGoal : int&;
                               var wtoffline_ai__fleeing : bool&)
  if AIMOD_ENABLED && AIMOD_ENABLE_WALL_GUARD_OVERRIDE && task_speed__ordinary && !wtoffline_ai__antiAir
    return
  if ground_ai__driverReady || !wtoffline_ai__enabled || wtoffline_ai__servicing || unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed || as_gm(unit__ref.unit) == null
    return
  wtoffline_ai__obstacleThink -= act.dt
  if wtoffline_ai__obstacleThink > 0.0
    return
  wtoffline_ai__obstacleThink = 0.35 + float(wtoffline_ai__formationSlot % 5) * 0.03
  var velocity = unit__ref.unit.vel
  velocity.y = 0.0
  let speed = length(velocity)
  if speed < 0.6
    return
  let direction = velocity / speed
  let ground = as_gm(unit__ref.unit)
  let box = ground.bodyBoundingBox
  let halfWidth = max(1.0, max(abs(box.boxMin.z), abs(box.boxMax.z)) + 0.15)
  let halfLength = max(abs(box.boxMin.x), abs(box.boxMax.x))
  // Look ahead far enough to brake before a wall at cruise speed, but only
  // along the tank-width corridor ahead. A longer reach caused constant
  // stop-and-go in built-up maps, so keep it just above the original 10 m.
  let distance = halfLength + min(16.0, 2.0 + speed * 0.7)
  let flank = float3(-direction.z * halfWidth, 0.0, direction.x * halfWidth)
  let low = unit__ref.unit.pos + float3(0.0, box.boxMin.y + 0.5, 0.0)
  let crushMass = ground_ai_crush_mass(unit__ref.unit,wtoffline_ai__tactic)
  for edge in range(-1, 2)
    let origin = low + flank * float(edge)
    let upper = origin + float3(0.0, 1.2, 0.0)
    if wtoffline_ground_wall(origin,upper,direction,distance,crushMass,unit__ref.unit,act.curTime)
      set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)
      wtoffline_ai__routeGoal = -3
      wtoffline_ai__routeThink = 0.0
      wtoffline_ai__fleeing = false
      return
  // Terrain rise check: a steep mountain/cliff ahead produces no structure hit.
  // Trace the ground at the look-ahead point and reject a rise steeper than the
  // corridor gradient gate so the hull cannot be trapped on the slope.
  var probeDrop = 90.0
  let probe = unit__ref.unit.pos + direction * distance
  if tracedown_normalized(float3(probe.x, unit__ref.unit.pos.y + 40.0, probe.z), probeDrop, ETF_LMESH | ETF_HEIGHTMAP)
    if 40.0 - probeDrop > distance * 0.55 + 0.4
      set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)
      wtoffline_ai__routeGoal = -3
      wtoffline_ai__routeThink = 0.0
      wtoffline_ai__fleeing = false
      return

// Use the mounted gun's actual shoot node. The native aimer still decides where
// to aim and when to fire inside the verified target and elevation envelope.
def wtoffline_ground_primary_barrel_aligned(unit : Unit?; target : Unit?) : bool
  if unit == null || target == null || unit.weap == null || !target.isAlive || target.isDelayed || target.isLoading || target.army == unit.army
    return false
  let aimPoint = target.unitTm * target.boundingBox.center
  let width = target.boundingBox.width
  let halfWidth = clamp(min(width.x,width.z)*0.5,0.45,2.4)
  let halfHeight = max(0.5,width.y*0.5)
  var hasCannon = false
  var aligned = false
  foreach_primary_gun(unit.weap.Weapons) <| $(var weapon)
    if aligned || weapon == null
      return
    let gun = as_gun(weapon)
    if gun == null
      return
    hasCannon = true
    if gun.isInoperable
      return
    var muzzle = IDENT_TM
    muzzle[3] = float3(1.0e8)
    weapon_calcShootTm(weapon,unit.unitTm,muzzle)
    let barrel = muzzle[0]
    let forward = ground_ai_flat(barrel)
    let forwardLength = length(forward)
    let toTarget = aimPoint-muzzle[3]
    let bearing = ground_ai_flat(toTarget)
    let horizontalDistance = length(bearing)
    if !(length_sq(muzzle[3]-unit.pos) < 10000.0) || !(forwardLength > 0.05) || !(horizontalDistance > 0.5)
      return
    let dotBearing = dot(forward/forwardLength,bearing/horizontalDistance)
    if dotBearing < 0.9961947 // cos(5 degrees), before reading shell properties
      return
    var speed = 0.0
    let shell = weapon.prop.shellProps
    if shell != null
      shell_start_get_props(shell.shellPropsId) <| $(shellStart : ShellStartProps)
        speed = shellStart.speed
    let lead = speed > 0.0 ? length(ground_ai_flat(target.vel-unit.vel))/speed : 0.0
    let spread = clamp(halfWidth/horizontalDistance+lead,0.0087265,0.0871557)
    if dotBearing < sqrt(1.0-spread*spread)
      return
    let aimPitch = toTarget.y/horizontalDistance
    let barrelPitch = barrel.y/forwardLength
    let lift = speed > 0.0 ? min(0.35,4.905*horizontalDistance/(speed*speed)) : 0.0
    let margin = halfHeight/horizontalDistance+0.0087269
    // A cannon can reach a target with its barrel above the direct sightline.
    // Keep a range-dependent envelope for the native solver's gravity/drag lift.
    let high = speed > 0.0 ? lift*2.6 : 0.10
    aligned = barrelPitch >= aimPitch-margin+lift*0.35 && barrelPitch <= aimPitch+margin+high
  // Guns with a damaged/missing transform must wait. A launcher with no gun
  // keeps its original seeker and launch checks.
  return aligned || !hasCannon

def wtoffline_ground_trace_rounds(unit : Unit?; actor : string; target : EntityId; now, delta : float; fire : bool)
  if !GROUND_AI_TRACE || !target || unit.weap == null || floor(now*10.0) == floor((now-delta)*10.0)
    return
  let foe = get_unit_by_eid(target)
  if foe == null
    return
  let center = foe.unitTm * foe.boundingBox.center
  foreach_primary_gun(unit.weap.Weapons) <| $(weapon)
    if weapon != null && as_gun(weapon) != null
      var muzzle = IDENT_TM
      weapon_calcShootTm(weapon,unit.unitTm,muzzle)
      let barrel = muzzle[0]
      let toTarget = center-muzzle[3]
      let flatBarrel = ground_ai_flat(barrel)
      let flatTarget = ground_ai_flat(toTarget)
      let barrelPlanar = max(0.01,length(flatBarrel))
      let targetPlanar = max(0.01,length(flatTarget))
      let yawDot = dot(flatBarrel/barrelPlanar,flatTarget/targetPlanar)
      let pitchDelta = barrel.y/barrelPlanar-toTarget.y/targetPlanar
      print("WTOFFLINE GROUND_AI native_ammo actor={actor} t={now} target={uint(target)} trigger={weapon.trigger_no} rounds={weapon.countBullets} permitted={fire} yawDot={yawDot} pitchDelta={pitchDelta}\n")

def wtoffline_ground_weapon_can_fire(unit, foe : Unit?) : bool
  if !wtoffline_ground_primary_barrel_aligned(unit,foe)
    return false
  let hull = ground_ai_hull(unit)
  let eye = unit.pos+float3(0.0,max(1.3,hull.z*0.82),0.0)
  return ground_ai_laser_ready(unit,foe,eye)

def wtoffline_ground_observed_fire(unit : Unit?; actor : string; target : EntityId; detectionTime, candidateTime, now, delay, delta : float;
                                    closeCombat : bool; var command : int&)
  var gm = as_gm(unit)
  if gm == null
    return
  let foe = !!target ? get_unit_by_eid(target) : null
  let fire = foe != null && now-detectionTime >= delay && wtoffline_ground_weapon_can_fire(unit,foe)
  wtoffline_ground_trace_rounds(unit,actor,target,now,delta,fire)
  let next = foe == null ? 1 : fire ? 3 : 2
  if command == next
    return
  if closeCombat
    (*gm) |> set_fire_type(next == 1 ? GroundModelFireType.FT_DONT_AIM : fire ? GroundModelFireType.FT_FIRE_ANY : GroundModelFireType.FT_DONT_FIRE,true)
    if foe != null
      add_unit_for_target(*gm,foe)
  else
    set_unit_attack_type(unit,next == 1 ? "dont_aim" : fire ? "attack_target" : "hold_fire")
  command = next
  if GROUND_AI_TRACE && fire
    print("WTOFFLINE GROUND_AI fire_permission actor={actor} t={now} sinceSeen={now-candidateTime}\n")

def wtoffline_ground_legacy_fire(unit : Unit?; actor : string; target : EntityId; now, delta : float; var command : int&)
  if as_gm(unit) == null
    return
  let foe = !!target ? get_unit_by_eid(target) : null
  let fire = foe != null && foe.isAlive && !foe.isDelayed && !foe.isLoading && foe.army != unit.army && (as_gm(foe) == null || wtoffline_ground_weapon_can_fire(unit,foe))
  wtoffline_ground_trace_rounds(unit,actor,target,now,delta,fire)
  let next = fire ? 3 : 2
  if command == next || (foe == null && command == 1)
    return
  set_unit_attack_type(unit,fire ? "attack_target" : "hold_fire")
  command = next
  if GROUND_AI_TRACE && fire && as_gm(foe) != null
    print("WTOFFLINE GROUND_AI fire_permission actor={actor} t={now} legacy=true\n")


def wtoffline_report_ground_contact(observer, target : EntityId; army : int; point : float3;
                                    eye : float3 = float3(0.0); verifyVisibility : bool = false)
  if !wtoffline_can_report_contact(observer,target,army)
    return

  var observed = point
  if verifyVisibility
    // The legacy aimer queues priorities before testing terrain. A queued
    // target alone cannot report. Require the same optics/terrain/smoke gate
    // as the modern observer, independent of the native firing decision.
    let foe = get_unit_by_eid(target)
    if foe == null || !foe.isAlive || foe.isDelayed || foe.isLoading || foe.army <= 0 || int(foe.army) == army
      return
    let center = foe.unitTm * foe.boundingBox.center
    let upper = center+float3(0.0,max(0.35,foe.boundingBox.width.y*0.36),0.0)
    if ground_ai_visible(eye,center)
      observed = center
    elif ground_ai_visible(eye,upper)
      observed = upper
    else
      return

  wtoffline_report_visible_contact(observer,target,army,observed)

// Admission requires a fresh observed surface. The remembered position is
// read by movement and repair only, never by the firing controller.
[es(tag=server, no_order)]
def ground_ai_observe_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string;
                        task_speed__ordinary : bool; wtoffline_ai__enabled : bool; wtoffline_ai__antiAir : bool;
                        wtoffline_ai__persona : int; wtoffline_ai__era : int; wtoffline_ai__formationSlot : int;
                        ground_ai__adaptive, ground_ai__closeCombat : bool; ground_ai__reaction, ground_ai__shooting : float;
                        ground_ai__squadOrder : int;
                        wtoffline_ai__attacker : EntityId;
                        var wtoffline_ai__alertTime : float&;
                        var wtoffline_ai__think : float&;
                        var ground_ai__observerReady : bool&;
                        var wtoffline_ai__target : EntityId&;
                        var ground_ai__candidate : EntityId&; var ground_ai__candidateSince : float&;
                        var ground_ai__targetSince : float&;
                        var ground_ai__lastSeen : float&; var ground_ai__seenPosition : float3&;
                        var ground_ai__aimProgress : float2&; var ground_ai__nativeFireReady : bool&;
                        var ground_ai__aimCommand : int&)
  let unit = unit__ref.unit
  if AIMOD_ENABLED && AIMOD_ENABLE_PERCEPTION_OVERRIDE && task_speed__ordinary && !wtoffline_ai__antiAir
    return
  if !task_speed__ordinary || !wtoffline_ai__enabled || wtoffline_ai__antiAir
    return
  if unit == null || unit.isHumanPlayer || !unit.isAlive || unit.isDelayed || unit.isLoading
    return
  var gm = as_gm(unit)
  if gm == null
    return
  if !ground_ai__nativeFireReady
    ground_ai__nativeFireReady = true
    (*gm) |> set_check_visibility_target(true)
    (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_FIRE,true)
  if ground_ai__closeCombat && !ground_ai__observerReady
    // Use the shipped primary-gun distance setting; preserve the other
    // weapon parameters and leave projectile creation to the native gun.
    (*gm) |> set_gun_properties_from_mission(int(WeaponTriggerGroups.TRIGGER_GROUP_PRIMARY),false,2200.0,-1.0,-1.0,-1.0,-1.0)
  if !ground_ai__observerReady
    ground_ai__observerReady = true
    if GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI observe_ready actor={unit__missionName} skill={wtoffline_ai__persona}\n")
  wtoffline_ai__alertTime = max(0.0,wtoffline_ai__alertTime-act.dt)
  wtoffline_ai__think -= act.dt
  let now = act.curTime
  let shootingSetting = ground_ai__adaptive ? ground_ai__shooting : 0.5
  let fireDelay = max(0.0,0.5-shootingSetting)*0.9
  if wtoffline_ai__think > 0.0
    wtoffline_ground_observed_fire(unit,unit__missionName,wtoffline_ai__target,ground_ai__targetSince,ground_ai__candidateSince,now,fireDelay,act.dt,ground_ai__closeCombat,ground_ai__aimCommand)
    return
  let skill = clamp(wtoffline_ai__persona,1,3)
  let reactionSetting = ground_ai__adaptive ? ground_ai__reaction : 0.5
  let cadence = 0.34-float(skill)*0.045+float(wtoffline_ai__formationSlot%6)*0.016
  // Faster fire decisions still recheck the same visibility and muzzle gates.
  let checkingAim = !!wtoffline_ai__target
  wtoffline_ai__think = cadence*(checkingAim ? 1.40-0.80*shootingSetting : 1.30-0.60*reactionSetting)
  if ground_ai__closeCombat
    wtoffline_ai__think = checkingAim ? 0.11+0.06*(1.0-shootingSetting) : 0.14+float(wtoffline_ai__formationSlot%4)*0.014
  let body = ground_ai_hull(unit)
  let eye = unit.pos+float3(0.0,max(1.3,body.z*0.82),0.0)
  let optics = ground_ai_sensor_axis(unit)
  let facing = normalize(ground_ai_flat(unit.unitTm[0]))
  let current = wtoffline_ai__target
  var currentSeen = false
  var currentRank = FLT_MAX
  var selectedRank = FLT_MAX
  var selectedDistance = FLT_MAX
  var selected = INVALID_ENTITY_ID
  var selectedName = ""
  var contactRank = FLT_MAX
  var contactPosition = unit.pos
  let searchRange = wtoffline_ai__era >= 2 ? 2900.0 : wtoffline_ai__era == 1 ? 2450.0 : 2000.0
  query() <| $ [es] (unit__ref aka other : UnitRef; unit__missionName aka name : string)
    let foe = other.unit
    if foe == null || foe.army <= 0 || foe.army == unit.army || !foe.isAlive || foe.isDelayed || foe.isLoading
      return
    if !wtoffline_player_actor(name) && !starts_with(name,"ally_") && !starts_with(name,"enemy_")
      return
    let otherGround = as_gm(foe)
    if otherGround == null
      return
    let eid = foe.eid
    let direction = ground_ai_flat(foe.pos-unit.pos)
    let distance = length(direction)
    if distance < 0.5 || distance > searchRange
      return
    let bearing = direction/distance
    let alerted = wtoffline_ai__alertTime > 0.0 && eid == wtoffline_ai__attacker
    let opticalBearing = dot(bearing,optics)
    let inPeripheralRange = ground_ai__closeCombat ? distance <= GROUND_AI_HARDCORE_PERIPHERAL_SCAN : distance < 630.0
    let peripheral = dot(bearing,facing) > -0.16 && inPeripheralRange
    let alertedNear = distance <= GROUND_AI_ALERT_SCAN && (otherGround.isShooting || eid == current)
    let closeSweep = ground_ai__closeCombat && (distance <= GROUND_AI_CLOSE_SCAN || alertedNear)
    if opticalBearing < (eid == current ? -0.10 : 0.25) && !peripheral && !alerted && !closeSweep
      return
    let box = otherGround.bodyBoundingBox
    let width = max(0.8,min(box.boxMax.z-box.boxMin.z,box.boxMax.x-box.boxMin.x))
    let rangeLimit = clamp(width*720.0,760.0,searchRange)
    if (distance > rangeLimit && !closeSweep) || (distance > 1150.0 && opticalBearing < 0.62)
      return
    let center = foe.unitTm * foe.boundingBox.center
    let upper = center+float3(0.0,max(0.35,(box.boxMax.y-box.boxMin.y)*0.36),0.0)
    let exposed = ground_ai_visible(eye,center)
    if !exposed && !ground_ai_visible(eye,upper)
      return
    let aiming = dot(normalize(ground_ai_flat(foe.unitTm[0])),-bearing) > 0.65
    let attackWeight = alerted ? 0.74 : 1.0
    let threat = otherGround.isShooting || aiming
    let threatWeight = (skill >= 3 ? 0.69 : 0.88)+(0.5-reactionSetting)*0.16
    let proximityWeight = ground_ai__closeCombat && distance <= GROUND_AI_CLOSE_PRIORITY ? 0.62 : 1.0
    let rank = distance*attackWeight*proximityWeight*(threat ? threatWeight : 1.0)*(exposed ? 1.0 : 1.25)
    if rank < contactRank
      contactRank = rank
      contactPosition = exposed ? center : upper
    if eid == current
      currentSeen = true
      currentRank = rank
    if rank < selectedRank
      selectedRank = rank
      selected = eid
      selectedName = name
      selectedDistance = distance
  if contactRank < FLT_MAX
    ground_ai__lastSeen = now
    ground_ai__seenPosition = contactPosition
  // The native aiming order can hold the hull still. A flanker resumes normal
  // target selection at its firing position or when a close threat interrupts.
  if ground_ai__squadOrder == GROUND_SQUAD_MOVE && selectedDistance > GROUND_AI_CLOSE_DUEL
    if ground_ai__aimCommand != 1 || !!wtoffline_ai__target
      set_unit_attack_type(unit,"dont_aim")
      (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_AIM,true)
      ground_ai__aimCommand = 1
      wtoffline_ai__target = INVALID_ENTITY_ID
    ground_ai__candidate = INVALID_ENTITY_ID
    return
  if currentSeen && (now-ground_ai__targetSince < (skill >= 3 ? 1.5 : 2.5) || selectedRank >= currentRank*(skill >= 3 ? 0.78 : 0.64))
    selected = current
  if selected != ground_ai__candidate
    ground_ai__candidate = selected
    ground_ai__candidateSince = now
    if GROUND_AI_TRACE && !!selected
      print("WTOFFLINE GROUND_AI seen actor={unit__missionName} t={now} target={uint(selected)}\n")
  let baseReaction = 1.16-float(skill)*0.28+float(wtoffline_ai__formationSlot%7)*0.043
  let standardReaction = max(0.23,baseReaction*(1.36-0.72*reactionSetting))
  let reaction = ground_ai__closeCombat && selectedDistance <= GROUND_AI_CLOSE_DUEL ? 0.11+float(wtoffline_ai__formationSlot%4)*0.035 : standardReaction
  var target = currentSeen ? current : INVALID_ENTITY_ID
  if !!selected && selected != current && now-ground_ai__candidateSince >= reaction
    target = selected
  if target != current
    wtoffline_ai__target = target
    if !!target
      ground_ai__targetSince = now
      // Any changed, nonzero target was confirmed by the current LOS pass.
      if starts_with(unit__missionName,"ally_")
        wtoffline_report_ground_contact(unit.eid,target,int(unit.army),contactPosition)
      (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_FIRE,true)
      using() <| $(var blk : DataBlock)
        add(blk,"object",unit__missionName)
        add(blk,"target",selectedName)
        add(blk,"playerAttracted",false)
        call_mission_action("unitAttackTarget",blk)
      let foe = get_unit_by_eid(target)
      if foe != null
        add_unit_for_target(*gm,foe)
      if ground_ai__closeCombat
        (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_FIRE,true)
      else
        set_unit_attack_type(unit,"hold_fire")
      ground_ai__aimCommand = 2
      ground_ai__aimProgress = float2(-2.0,now)
      if GROUND_AI_TRACE
        print("WTOFFLINE GROUND_AI acquired actor={unit__missionName} target={selectedName} t={now} reaction={now-ground_ai__candidateSince}\n")
    elif GROUND_AI_TRACE
      print("WTOFFLINE GROUND_AI lost actor={unit__missionName} target={uint(current)}\n")
  if !target
    if ground_ai__aimCommand != 1
      if ground_ai__closeCombat
        (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_AIM,true)
      else
        set_unit_attack_type(unit,"dont_aim")
      ground_ai__aimCommand = 1
    return
  let foe = get_unit_by_eid(target)
  if ground_ai__closeCombat && foe != null
    let direction = ground_ai_flat(foe.pos-unit.pos)
    let alignment = dot(optics,direction/max(length(direction),0.1))
    if alignment > ground_ai__aimProgress.x+0.025
      if GROUND_AI_TRACE && ground_ai__aimProgress.x > -1.1
        print("WTOFFLINE GROUND_AI turret_slew actor={unit__missionName} t={now} alignment={alignment}\n")
      ground_ai__aimProgress = float2(alignment,now)
  wtoffline_ground_observed_fire(unit,unit__missionName,target,ground_ai__targetSince,ground_ai__candidateSince,now,fireDelay,act.dt,ground_ai__closeCombat,ground_ai__aimCommand)


[es(tag=server)]
def ground_ai_shot_observe_es(evt : EventOnShotImpulse)
  if !GROUND_AI_TRACE || !evt.offender_eid
    return
  query(evt.offender_eid) <| $ [es] (unit__missionName : string; task_speed__ordinary : bool;
                                    ground_ai__observerReady : bool)
    if task_speed__ordinary && ground_ai__observerReady
      print("WTOFFLINE GROUND_AI native_shot actor={unit__missionName} t={get_app().usefulTotalTime}\n")

// The legacy combat target is only a priority for the native aimer.
// Use the observed-contact slot to expose a verified scouting target.
def ground_ai_update_legacy_scout_candidate(observer : Unit const?; target : EntityId; eye : float3)
  query(observer.eid) <| $ [es] (var ground_ai__candidate : EntityId&)
    ground_ai__candidate = INVALID_ENTITY_ID
    if !target || observer.isHumanPlayer || observer.isLoading
      return
    let foe = get_unit_by_eid(target)
    if foe == null || !foe.isAlive || foe.isDelayed || foe.isLoading || foe.army <= 0 || foe.army == observer.army || as_gm(foe) == null
      return
    let center = foe.unitTm * foe.boundingBox.center
    let upper = center+float3(0.0,max(0.35,foe.boundingBox.width.y*0.36),0.0)
    if ground_ai_visible(eye,center) || ground_ai_visible(eye,upper)
      ground_ai__candidate = target

// Use the actual native LOS query and aimer; never manufacture hits or kills.
[es(tag=server, no_order)]
def wtoffline_ai_perception_es(act : UpdateStageInfoAct;
                               var unit__ref : UnitRef&;
                               unit__missionName : string; task_speed__ordinary : bool; task_speed__gearing : float2;
                               transform : float3x4;
                               team : int;
                               wtoffline_ai__enabled : bool;
                               wtoffline_ai__antiAir : bool;
                               ground_ai__observerReady : bool = false;
                               wtoffline_ai__persona : int;
                               wtoffline_ai__era : int;
                               wtoffline_ai__attacker : EntityId;
                               wtoffline_ai__servicing : bool;
                               var wtoffline_ai__fleeing : bool&;
                               var wtoffline_ai__alertTime : float&;
                               var wtoffline_ai__think : float&;
                               var wtoffline_ai__diagnosed : bool&;
                               var wtoffline_ai__airTarget : EntityId&;
                               var wtoffline_ai__target : EntityId&;
                               var ground_ai__aimCommand : int&)
  if ground_ai__observerReady || !wtoffline_ai__enabled || unit__ref.unit == null || unit__ref.unit.isHumanPlayer || !unit__ref.unit.isAlive || unit__ref.unit.isLoading || unit__ref.unit.isDelayed
    return
  if AIMOD_ENABLED && AIMOD_ENABLE_PERCEPTION_OVERRIDE && task_speed__ordinary && !wtoffline_ai__antiAir
    return
  if !wtoffline_ai__diagnosed
    wtoffline_ai__diagnosed = true
    print("WTOFFLINE AI perception active actor={unit__missionName} nativePos={unit__ref.unit.pos} ecsPos={transform[3]} team={team}\n")
  wtoffline_ai__alertTime = max(0.0, wtoffline_ai__alertTime - act.dt)
  wtoffline_ai__think -= act.dt
  if wtoffline_ai__think > 0.0
    if !wtoffline_ai__antiAir
      wtoffline_ground_legacy_fire(unit__ref.unit,unit__missionName,wtoffline_ai__target,act.curTime,act.dt,ground_ai__aimCommand)
    return
  // Faster decisions do not accelerate the native aimer or improve its shot.
  wtoffline_ai__think = wtoffline_ai__persona == 3 ? 0.15 : wtoffline_ai__persona == 1 ? 0.4 : 0.25
  var gm = as_gm(unit__ref.unit)
  if gm == null
    return
  (*gm) |> set_check_visibility_target(true)
  (*gm) |> set_gun_properties_from_mission(int(WeaponTriggerGroups.TRIGGER_GROUP_MACHINE_GUN), false, 1500.0, 0.0, 1500.0, 0.0, 2000.0)
  if wtoffline_ai__antiAir
    gm.useSearchRadar = true
    using() <| $(var blk : DataBlock)
      add(blk, "object", unit__missionName)
      add(blk, "targetAir", true)
      add(blk, "targetGnd", wtoffline_ai__alertTime > 0.0)
      call_mission_action("unitSetProperties", blk)
    (*gm) |> set_gun_properties_from_mission(int(WeaponTriggerGroups.TRIGGER_GROUP_PRIMARY), false, 20000.0, 0.0, 20000.0, 0.0, 12000.0)
    (*gm) |> set_gun_properties_from_mission(int(WeaponTriggerGroups.TRIGGER_GROUP_SECONDARY), false, 20000.0, 0.0, 20000.0, 0.0, 12000.0)
    if wtoffline_ai__alertTime <= 0.0
      if !wtoffline_ai__servicing
        set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)
      wtoffline_ai__fleeing = false
    elif !wtoffline_ai__fleeing && !wtoffline_ai__servicing
      let attacker = get_unit_by_eid(wtoffline_ai__attacker)
      if attacker != null
        let away = unit__ref.unit.pos - attacker.pos
        if length(away) > 1.0
          var fleeTm = transform
          fleeTm[3] = unit__ref.unit.pos + normalize(away) * 300.0
          let ordinary = task_speed__ordinary && !unit__ref.unit.isHumanPlayer
          let speed = ordinary ? mission_drive_cruise(unit__ref.unit,task_speed__gearing.x,0.85) : WTOFFLINE_AI_CRUISE_SPEED_MPS
          if speed > 0.0
            set_destination_way_point(unit__ref.unit, "USE_SPLINE", fleeTm, speed)
            wtoffline_ai__fleeing = true
  // Non-AA ground vehicles keep a short acquisition range so they advance to
  // capture points first and only engage once enemies are close; AA keeps its
  // long range to cover aircraft.
  let modernFireControl = wtoffline_ai__era >= 2
  let vision = wtoffline_ai__antiAir ? (modernFireControl ? 20000.0 : 4500.0) : (modernFireControl ? 1400.0 : 1000.0)
  var nearest = vision
  var retaliationSelected = false
  var targetName = ""
  var targetEid = INVALID_ENTITY_ID
  var airName = ""
  var airEid = INVALID_ENTITY_ID
  var airDistance = wtoffline_ai__antiAir ? nearest : 1500.0
  var smokeBlocked = false
  // Legacy vehicle physics owns the current position. ECS transform can lag or
  // remain the creation matrix for mission-created vehicles.
  let eye = unit__ref.unit.pos + float3(0.0, 2.0, 0.0)
  query() <| $ [es] (eid : EntityId; unit__ref aka other : UnitRef;
                      unit__missionName aka otherName : string;
                      transform aka otherTm : float3x4; team aka otherTeam : int)
    if otherTeam == team || otherTeam <= 0 || other.unit == null || !other.unit.isAlive || other.unit.isDelayed
      return
    if otherName != "player" && !starts_with(otherName, "ally_") && !starts_with(otherName, "enemy_")
      return
    let isAir = as_gm(other.unit) == null
    let alerted = eid == wtoffline_ai__attacker && wtoffline_ai__alertTime > 0.0
    if wtoffline_ai__antiAir && !isAir && !alerted
      return
    let delta = other.unit.pos + float3(0.0, 1.4, 0.0) - eye
    let dist = length(delta)
    if dist < 0.1 || dist >= (isAir ? airDistance : vision)
      return
    let direction = delta / dist
    // Within300m the original turret aimer may acquire a ground target behind
    // the hull. This grants no visibility or shot through cover: smoke below
    // and the actual native weapon-mount LOS check remain required to fire.
    let closeTurretTarget = !isAir && dist <= 300.0
    if !alerted && !wtoffline_ai__antiAir && !closeTurretTarget && dot(direction, normalize(unit__ref.unit.unitTm[0])) < 0.0
      return
    // This is the engine's WT smoke-occluder query. Hearing and taking damage
    // can reveal a direction, but cannot make an obscured vehicle visible.
    let targetEye = other.unit.pos + float3(0.0, 1.4, 0.0)
    if rayhit_smoke_occluders(eye, targetEye)
      smokeBlocked = true
      return
    // The native ground-model aimer tests visibility from each weapon's actual
    // mount. A vehicle-origin ray can start below the terrain or inside armour
    // and discard every target before the aimer receives it.
    if isAir
      airDistance = dist
      airName = otherName
      airEid = eid
      if alerted
        retaliationSelected = true
        targetName = otherName
        targetEid = eid
        nearest = dist
      return
    if !alerted && (retaliationSelected || dist >= nearest)
      return
    retaliationSelected = alerted
    nearest = dist
    targetName = otherName
    targetEid = eid
  if targetName.empty() && !airName.empty()
    targetName = airName
    targetEid = airEid
    nearest = airDistance
  ground_ai_update_legacy_scout_candidate(unit__ref.unit,targetEid,eye)
  if targetName.empty()
    // Keep the original native acquisition active between priority targets.
    // Disabling the aimer here also suppresses native player/AI target discovery.
    if smokeBlocked
      set_unit_attack_type(unit__ref.unit, "dont_aim")
      ground_ai__aimCommand = 1
    elif wtoffline_ai__antiAir && !!wtoffline_ai__target
      set_unit_attack_type(unit__ref.unit, "fire_at_will")
    elif !wtoffline_ai__antiAir && ground_ai__aimCommand != 2
      set_unit_attack_type(unit__ref.unit, "hold_fire")
      ground_ai__aimCommand = 2
    wtoffline_ai__target = INVALID_ENTITY_ID
    wtoffline_ai__airTarget = INVALID_ENTITY_ID
    return
  if !!targetEid && !unit__ref.unit.isHumanPlayer && !unit__ref.unit.isLoading && starts_with(unit__missionName,"ally_")
    wtoffline_report_ground_contact(unit__ref.unit.eid,targetEid,int(unit__ref.unit.army),float3(0.0),eye,true)
  if targetEid != wtoffline_ai__target || airEid != wtoffline_ai__airTarget
    if !wtoffline_ai__antiAir
      (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_FIRE,true)
    using() <| $(var blk : DataBlock)
      add(blk, "object", unit__missionName)
      add(blk, "target", targetName)
      if !airName.empty() && airName != targetName
        add(blk, "target", airName)
      add(blk, "playerAttracted", false)
      call_mission_action("unitAttackTarget", blk)
    // Use the same native aimer target API as the original target-hunter ES.
    // Mission strings alone do not configure separate ground-model aimers.
    let primaryUnit = get_unit_by_eid(targetEid)
    if primaryUnit != null
      add_unit_for_target(*gm, primaryUnit)
    if !!airEid && airEid != targetEid
      let airUnit = get_unit_by_eid(airEid)
      if airUnit != null
        add_unit_for_target(*gm, airUnit)
    wtoffline_ai__target = targetEid
    wtoffline_ai__airTarget = airEid
    if wtoffline_ai__antiAir
      set_unit_attack_type(unit__ref.unit, "attack_target")
    else
      (*gm) |> set_fire_type(GroundModelFireType.FT_DONT_FIRE,true)
      ground_ai__aimCommand = 0
    print("WTOFFLINE AI target actor={unit__missionName} primary={targetName} air={airName} aa={wtoffline_ai__antiAir}\n")
  var accuracy = nearest <= 400.0 ? 0.95 : nearest <= 600.0 ? 0.8 : nearest <= 1200.0 ? 0.6 : nearest <= 1400.0 ? 0.4 : nearest <= 2000.0 ? 0.1 : 0.0
  if wtoffline_ai__era == 1
    accuracy = nearest <= 400.0 ? 0.95 : nearest <= 600.0 ? 0.9 : nearest <= 1200.0 ? 0.8 : nearest <= 1400.0 ? 0.6 : nearest <= 2000.0 ? 0.35 : 0.0
  elif modernFireControl
    accuracy = nearest <= 400.0 ? 0.98 : nearest <= 600.0 ? 0.95 : nearest <= 1200.0 ? 0.85 : nearest <= 1400.0 ? 0.65 : nearest <= 2000.0 ? 0.4 : 0.15
  if wtoffline_ai__persona == 1
    accuracy *= 0.65
  elif wtoffline_ai__persona == 2
    accuracy *= 0.9
  if wtoffline_ai__antiAir
    accuracy = wtoffline_ai__persona == 3 ? 0.6 : wtoffline_ai__persona == 1 ? 0.3 : 0.45
  using() <| $(var blk : DataBlock)
    add(blk, "object", unit__missionName)
    add(blk, "accuracy", accuracy)
    if wtoffline_ai__antiAir
      add(blk, "effShootingRate", 0.45)
    add(blk, "checkVisibilityTarget", true)
    call_mission_action("unitSetProperties", blk)
  if !wtoffline_ai__antiAir
    wtoffline_ground_legacy_fire(unit__ref.unit,unit__missionName,targetEid,act.curTime,act.dt,ground_ai__aimCommand)


[es(tag=server)]
def wtoffline_observe_damage_source_es(evt : EventOnMetaPartDamage;
                                     eid : EntityId;
                                     unit__missionName : string;
                                     unit__ref : UnitRef;
                                     var wtoffline_life__airImpactOffender : EntityId&;
                                     var wtoffline_life__airImpactTime : float&;
                                     var wtoffline_life__airFatalOffender : EntityId&;
                                     var wtoffline_life__airReadyTime : float&;
                                     wtoffline_life__airReadyWindow : float)
  if evt.damage == 0
    return
  if GROUND_AI_TRACE && unit__ref.unit != null && as_gm(unit__ref.unit) != null
    let offender = EntityId(uint(evt.offender))
    if !!offender && offender != eid
      query(offender) <| $ [es] (unit__missionName aka shooter : string; ground_ai__observerReady : bool)
        if ground_ai__observerReady
          print("WTOFFLINE GROUND_AI native_damage actor={shooter} t={get_app().usefulTotalTime} victim={unit__missionName}\n")
  if unit__ref.unit != null && as_gm(unit__ref.unit) == null
    let attacker = EntityId(uint(evt.offender))
    if !!attacker && attacker != eid && get_unit_by_eid(attacker) != null
      let now = float(get_app().usefulTotalTime)
      let freshHit = attacker != wtoffline_life__airImpactOffender || now - wtoffline_life__airImpactTime > 0.05
      if freshHit
        createEntity("wtoffline_combat_record") <| $(init)
          init |> set("wtoffline_event__ttl", 2.0)
          init |> set("wtoffline_event__kind", "damage_received")
          init |> set("wtoffline_event__victim", eid)
          init |> set("wtoffline_event__offender", attacker)
      wtoffline_life__airImpactOffender = attacker
      wtoffline_life__airImpactTime = now
      // Unit.isAlive includes native state 1. The original DAS getter
      // isReadyToDie (annotation B618E0/B61AA4 -> B82480) identifies that
      // destruction phase explicitly. Retain only the first exact damage
      // callback in its initial simulation update, never an old ordinary hit.
      if unit__ref.unit.isReadyToDie
        if wtoffline_life__airReadyTime < 0.0
          wtoffline_life__airReadyTime = now
        if !wtoffline_life__airFatalOffender && now >= wtoffline_life__airReadyTime && now - wtoffline_life__airReadyTime <= wtoffline_life__airReadyWindow
          wtoffline_life__airFatalOffender = attacker
          createEntity("wtoffline_combat_record") <| $(init)
            init |> set("wtoffline_event__kind", "fatal_air")
            init |> set("wtoffline_event__victim", eid)
            init |> set("wtoffline_event__offender", attacker)
          print("WTOFFLINE native air destruction owner victim={unit__missionName} eid={eid} offender={attacker} readyToDie=true\n")
  if wtoffline_player_actor(unit__missionName) || starts_with(unit__missionName, "enemy") || starts_with(unit__missionName, "ally")
    let alive = unit__ref.unit != null && unit__ref.unit.isAlive
    let ready = unit__ref.unit != null && unit__ref.unit.isReadyToDie
    if WTOFFLINE_VERBOSE_DAMAGE
      print("WTOFFLINE native meta damage victim={unit__missionName} eid={eid} offender={evt.offender} damage={evt.damage} alive={alive} readyToDie={ready}\n")

// Store one native event's owner, category and name together. The name
// resolver never guesses from an aircraft's current loadout or weapon count.
def wtoffline_store_projectile_metadata(offender : OffenderData const?;
                                       contextUnit : Unit const?;
                                       var owner : EntityId&;
                                       var action : das_string&;
                                       var name : das_string&)
  if offender == null
    return
  static_if typeinfo has_field<dmgInitiatorType>(type<OffenderData>)
    let initiator = int(offender.dmgInitiatorType)
    owner = offender.eid
    name := wtoffline_actual_projectile_name(offender, contextUnit)
    action := initiator == 2 ? "bomb" : initiator == 3 ? "rocket" : initiator == 4 ? "torpedo" : (initiator == 0 || initiator == 1) ? "pass_gun" : ""

// Plane meta-part notifications contain an EID but no OffenderData. At an
// actual native death, read the native final death record first: instant
// missile kills can bypass severe damage entirely. Every record must match
// the exact confirmed killer EID; none of these lookups assign kill credit.
def wtoffline_capture_native_death_projectile(unit : Unit const?;
                                            expectedOwner : EntityId;
                                            var owner : EntityId&;
                                            var action : das_string&;
                                            var name : das_string&;
                                            var fatal : bool&)
  let finalOffender = wtoffline_native_death_data(unit, expectedOwner)
  if finalOffender != null && !wtoffline_actual_projectile_name(finalOffender, unit).empty()
    wtoffline_store_projectile_metadata(finalOffender, unit, owner, action, name)
    fatal = true
    return
  if fatal && owner == expectedOwner && !string(name).empty()
    return
  let offender = wtoffline_native_severe_data(unit, expectedOwner)
  if offender == null || wtoffline_actual_projectile_name(offender, unit).empty()
    return
  wtoffline_store_projectile_metadata(offender, unit, owner, action, name)
  fatal = true

// Native vehicles do not emit the infantry script's entity-death event.
// Vehicle damage uses OffenderData; infantry's meta-part event is not sufficient.
[es(tag=server)]
def wtoffline_observe_unit_damage_es(evt : EventUnitDamage;
                                   eid : EntityId;
                                   unit__ref : UnitRef;
                                   unit__missionName : string;
                                   unit__className : string;
                                   team : int;
                                   wtoffline_life__burnOffender : EntityId;
                                   wtoffline_life__burning : bool;
                                   wtoffline_life__fatalOffender : EntityId;
                                   var wtoffline_life__pilotFatalOffender : EntityId&;
                                   var wtoffline_life__projectileOwner : EntityId&;
                                   var wtoffline_life__projectileAction : das_string&;
                                   var wtoffline_life__projectileName : das_string&;
                                   var wtoffline_life__projectileFatal : bool&;
                                   var wtoffline_life__alive : bool&;
                                   var wtoffline_life__bombs : int&;
                                   var wtoffline_life__pos : float3&;
                                   wtoffline_life__observed : bool)
  // The fixed-HP transition is authoritative independently of float damage.
  // Original tank_engine_on_damage_es also handles hpFixed == 0 without a
  // positive-float gate. Small projectiles must not lose a real part-HP change.
  let hpDecreased = int(evt.prevHpFixed) > int(evt.hpFixed)
  if wtoffline_combat_unit(unit__className, unit__missionName, unit__ref.unit, team)
    let alive = unit__ref.unit != null && unit__ref.unit.isAlive
    // Qualified native facts only: this is not retained as a last-hit owner.
    // It distinguishes the fixed-HP path and pre-death callback ordering in a
    // user test without assigning a later unrelated death to this projectile.
    if wtoffline_life__alive && ((hpDecreased && (evt.damage <= 0.0 || int(evt.hpFixed) == 0)) || (!alive && wtoffline_life__observed))
      let part = unit__ref.unit != null && evt.partId.valid ? get_part_name(unit__ref.unit.dmData, int(evt.partId.id)) : ""
      let offenderUid = get_int(evt.offender.eid, "uid") ?? -1
      if WTOFFLINE_VERBOSE_DAMAGE
        print("WTOFFLINE native damage transition victim={unit__missionName} eid={eid} offender={evt.offender.eid} offenderUid={offenderUid} damage={evt.damage} damageType={evt.damageTypeId} hpBefore={int(evt.prevHpFixed)} hpAfter={int(evt.hpFixed)} alive={alive} part={part}\n")
    if evt.damage <= 0.0 && !hpDecreased
      return
    if hpDecreased && int(evt.prevHpFixed) > 0 && int(evt.hpFixed) == 0 && !!evt.offender.eid && evt.offender.eid != eid && unit__ref.unit != null && as_gm(unit__ref.unit) == null && evt.partId.valid
      let fatalPart = get_part_name(unit__ref.unit.dmData, int(evt.partId.id))
      if find(fatalPart, "pilot") != -1
        // Pilot death can bypass the native ready-to-die phase entirely.
        // Retain this exact fatal part's owner only for this entity's life.
        wtoffline_life__pilotFatalOffender = evt.offender.eid
    // The native initiator category supplies a weapon icon, never kill credit.
    // Unknown categories stay neutral instead of guessing from the loadout.
    if !!evt.offender.eid && evt.offender.eid != eid && wtoffline_life__alive
      // Only an actual dead-state damage callback is a fatal snapshot here.
      // A critical part/ready-to-die state alone must not choose the kill weapon.
      // Later ordinary hits cannot overwrite an exact fatal-ammunition event.
      if !wtoffline_life__projectileFatal || !alive
        wtoffline_store_projectile_metadata(unsafe(addr(evt.offender)), unit__ref.unit,
          wtoffline_life__projectileOwner, wtoffline_life__projectileAction, wtoffline_life__projectileName)
        wtoffline_life__projectileFatal = !alive
    if unit__ref.unit != null
      // Capture the real world position before publishing this life's death.
      // Later corpse motion/damage must not rewrite the credited snapshot.
      if alive || wtoffline_life__alive
        wtoffline_life__pos = unit__ref.unit.pos
      wtoffline_life__bombs = wtoffline_bomb_count(unit__ref.unit)
    if !!evt.offender.eid && evt.offender.eid != eid
      createEntity("wtoffline_combat_record") <| $(init)
        init |> set("wtoffline_event__kind", "damage_received")
        init |> set("wtoffline_event__victim", eid)
        init |> set("wtoffline_event__offender", evt.offender.eid)
    if alive && int(evt.prevHpFixed) > 0 && int(evt.hpFixed) == 0 && !!evt.offender.eid
      let part = get_part_name(unit__ref.unit.dmData, int(evt.partId.id))
      // Only a real module/crew disabling transition qualifies here. A hit on
      // armour or already-disabled parts is not a new critical contribution.
      if find(part, "gunner") != -1 || find(part, "driver") != -1 || find(part, "commander") != -1 || find(part, "loader") != -1 || find(part, "engine") != -1 || find(part, "transmission") != -1 || find(part, "breech") != -1 || find(part, "barrel") != -1 || find(part, "wing") != -1 || find(part, "rudder") != -1 || find(part, "elevator") != -1
        createEntity("wtoffline_combat_record") <| $(init)
          init |> set("wtoffline_event__kind", "critical")
          init |> set("wtoffline_event__victim", eid)
          init |> set("wtoffline_event__offender", evt.offender.eid)
          init |> set("wtoffline_event__part", part)
    if !alive && wtoffline_life__observed && wtoffline_life__alive
      let owner = !!evt.offender.eid && evt.offender.eid != eid ? evt.offender.eid : wtoffline_life__fatalOffender
      let offender = (!owner || owner == eid) && wtoffline_life__burning && !!wtoffline_life__burnOffender ? wtoffline_life__burnOffender : owner
      // Unknown/self-owned secondary explosions must not consume this life's
      // death bridge before the native fatal-ammunition owner is available.
      if !!offender && offender != eid
        wtoffline_life__alive = false
        broadcast_net_event(EventAnyEntityDied(victim=eid, offender=offender,
          victimTeam=team, offenderTeam=get_int(offender, "team") ?? -1))
        print("WTOFFLINE native fatal damage victim={unit__missionName} eid={eid} offender={offender} offenderUid={get_int(offender, "uid") ?? -1}\n")

// This native command is distinct from EventUnitDamage. Observe its own exact
// fixed-HP/OffenderData facts to diagnose projectiles whose effects arrive before
// Unit.isAlive changes; a disabled part alone does not establish a vehicle kill.
[es(tag=server)]
def wtoffline_observe_part_effect_es(evt : CmdApplyPartDamageEffect;
                                     eid : EntityId;
                                     unit__ref : UnitRef;
                                     unit__missionName : string;
                                     wtoffline_life__alive : bool)
  if !wtoffline_life__alive || int(evt.prevHpFixed) <= int(evt.hpFixed) || int(evt.hpFixed) != 0
    return
  if wtoffline_player_actor(unit__missionName) || starts_with(unit__missionName, "enemy") || starts_with(unit__missionName, "ally")
    let alive = unit__ref.unit != null && unit__ref.unit.isAlive
    let part = unit__ref.unit != null && evt.partId.valid ? get_part_name(unit__ref.unit.dmData, int(evt.partId.id)) : ""
    let offenderUid = get_int(evt.offender.eid, "uid") ?? -1
    if WTOFFLINE_VERBOSE_DAMAGE
      print("WTOFFLINE native part effect victim={unit__missionName} eid={eid} offender={evt.offender.eid} offenderUid={offenderUid} hpBefore={int(evt.prevHpFixed)} hpAfter={int(evt.hpFixed)} alive={alive} part={part} effects={evt.dmEffects}\n")

[es(tag=server)]
def wtoffline_begin_burn_credit_es(evt : EventFireSystemStartBurning;
                                   unit__missionName : string;
                                   var wtoffline_life__burnOffender : EntityId&;
                                   var wtoffline_life__burning : bool&)
  if !!evt.offender.eid
    wtoffline_life__burnOffender = evt.offender.eid
    wtoffline_life__burning = true
    print("WTOFFLINE native burning owner victim={unit__missionName} offender={evt.offender.eid}\n")

[es(tag=server)]
def wtoffline_end_burn_credit_es(evt : EventOnStopBurn;
                                 unit__ref : UnitRef;
                                 var wtoffline_life__burnOffender : EntityId&;
                                 var wtoffline_life__burning : bool&)
  if unit__ref.unit != null && unit__ref.unit.isAlive
    wtoffline_life__burnOffender = INVALID_ENTITY_ID
    wtoffline_life__burning = false

[es(tag=server)]
def wtoffline_ai_track_damage_es(evt : EventUnitDamage;
                                  eid : EntityId;
                                  var unit__ref : UnitRef&;
                                  wtoffline_ai__enabled : bool;
                                  var wtoffline_ai__leftTrackBroken : bool&;
                                  var wtoffline_ai__rightTrackBroken : bool&)
  if !wtoffline_ai__enabled || unit__ref.unit == null || as_gm(unit__ref.unit) == null || !evt.partId.valid
    return
  let part = get_part_name(unit__ref.unit.dmData, int(evt.partId.id))
  if starts_with(part, "track_l")
    wtoffline_ai__leftTrackBroken = int(evt.hpFixed) == 0
  elif starts_with(part, "track_r")
    wtoffline_ai__rightTrackBroken = int(evt.hpFixed) == 0
  if wtoffline_ai__leftTrackBroken && wtoffline_ai__rightTrackBroken
    set_destination_way_point(unit__ref.unit, "HALT", unit__ref.unit.unitTm, 0.0)

// Retain only a native FATAL ammunition event's explicit owner. Ordinary hits
// are not sufficient evidence for delayed death credit.
[es(tag=server)]
def wtoffline_fatal_ammo_fire_es(evt : EventAmmoStowageDoFatalFire;
                                 eid : EntityId;
                                 unit__missionName : string;
                                 var wtoffline_life__fatalOffender : EntityId&;
                                 unit__ref : UnitRef;
                                 wtoffline_life__alive : bool;
                                 var wtoffline_life__projectileOwner : EntityId&;
                                 var wtoffline_life__projectileAction : das_string&;
                                 var wtoffline_life__projectileName : das_string&;
                                 var wtoffline_life__projectileFatal : bool&)
  if !!evt.offender.eid && evt.offender.eid != eid
    wtoffline_life__fatalOffender = evt.offender.eid
    if wtoffline_life__alive
      // This event carries the native fatal-ammunition OffenderData itself.
      // Keep its metadata until death; ordinary later damage is not its cause.
      wtoffline_store_projectile_metadata(unsafe(addr(evt.offender)), unit__ref.unit,
        wtoffline_life__projectileOwner, wtoffline_life__projectileAction, wtoffline_life__projectileName)
      wtoffline_life__projectileFatal = true
  print("WTOFFLINE native fatal ammo fire victim={unit__missionName} offender={evt.offender.eid}\n")

[es(tag=server)]
def wtoffline_fatal_ammo_explosion_es(evt : EventAmmoStowageDoFatalExplosion;
                                      eid : EntityId;
                                      unit__missionName : string;
                                      var wtoffline_life__fatalOffender : EntityId&;
                                      unit__ref : UnitRef;
                                      wtoffline_life__alive : bool;
                                      var wtoffline_life__projectileOwner : EntityId&;
                                      var wtoffline_life__projectileAction : das_string&;
                                      var wtoffline_life__projectileName : das_string&;
                                      var wtoffline_life__projectileFatal : bool&)
  if !!evt.offender.eid && evt.offender.eid != eid
    wtoffline_life__fatalOffender = evt.offender.eid
    if wtoffline_life__alive
      // This event carries the native fatal-ammunition OffenderData itself.
      // Keep its metadata until death; ordinary later damage is not its cause.
      wtoffline_store_projectile_metadata(unsafe(addr(evt.offender)), unit__ref.unit,
        wtoffline_life__projectileOwner, wtoffline_life__projectileAction, wtoffline_life__projectileName)
      wtoffline_life__projectileFatal = true
  print("WTOFFLINE native fatal ammo explosion victim={unit__missionName} offender={evt.offender.eid}\n")

// The original death notification carries a native, generation-checked killer
// even when the generic damage callback arrived before the dead state became
// visible. Only latch that exact death's owner into the existing life record.
[es(tag=server)]
def wtoffline_observe_native_death_owner_es(evt : EventOnUnitDead;
                                           eid : EntityId;
                                           unit__ref : UnitRef;
                                           unit__className : string;
                                           unit__missionName : string;
                                           team : int;
                                           wtoffline_life__alive : bool;
                                           wtoffline_life__observed : bool;
                                           var wtoffline_life__fatalOffender : EntityId&;
                                           var wtoffline_life__projectileOwner : EntityId&;
                                           var wtoffline_life__projectileAction : das_string&;
                                           var wtoffline_life__projectileName : das_string&;
                                           var wtoffline_life__projectileFatal : bool&)
  if unit__missionName == "player" || unit__missionName == "player_0"
    if unit__ref.unit != null
      let diagPos = unit__ref.unit.pos
      var diagNative = false
      diagNative = das_is_in_battle_area(diagPos, true, unit__ref.unit.army, 0.0, false, false)
      var diagGround = get_area_id("battle_area_ground")
      var diagBattle = get_area_id("battle_area ")
      var diagAir = get_area_id("air_battle_area")
      var diagMap = get_area_id("map_area")
      print("WTOFFLINE death diag eid={uint(eid)} class={unit__className} pos={diagPos} nativeArea={diagNative} ground={diagGround} battle={diagBattle} air={diagAir} mapArea={diagMap}\n")
  if !wtoffline_life__observed || !wtoffline_life__alive || !evt.killer_eid || evt.killer_eid == eid
    return
  if !wtoffline_combat_unit(unit__className, unit__missionName, unit__ref.unit, team)
    return
  if !wtoffline_life__fatalOffender || wtoffline_life__fatalOffender == eid
    wtoffline_life__fatalOffender = evt.killer_eid
    print("WTOFFLINE native death notification victim={unit__missionName} eid={eid} offender={evt.killer_eid}\n")
  wtoffline_capture_native_death_projectile(unit__ref.unit, evt.killer_eid,
    wtoffline_life__projectileOwner, wtoffline_life__projectileAction,
    wtoffline_life__projectileName, wtoffline_life__projectileFatal)

// Bomb-base proxies start delayed at authoring pivots. Export only actual
// awake target positions so sortie plans cannot attack an inactive placeholder.
[es(tag=server, no_order)]
def wtoffline_air_bomb_objective_es(act : UpdateStageInfoAct;
                                   unit__ref : UnitRef;
                                   unit__missionName : string;
                                   var wtoffline_objective__active : bool&;
                                   var wtoffline_objective__pos : float3&;
                                   var wtoffline_objective__poll : float&)
  if !ends_with(unit__missionName, "_bomb_target") && !ends_with(unit__missionName, "_bomb_target_0")
    return
  wtoffline_objective__poll -= act.dt
  if wtoffline_objective__poll > 0.0
    return
  wtoffline_objective__poll = 0.5
  wtoffline_objective__active = unit__ref.unit != null && unit__ref.unit.isAlive && !unit__ref.unit.isDelayed
  if wtoffline_objective__active
    wtoffline_objective__pos = unit__ref.unit.pos

// Observe actual UnitRef life and native fatal event/killerEid ownership.
[es(tag=server, after=wtoffline_ai_air_response_es)]
def wtoffline_air_terrain_safety_es(act : UpdateStageInfoAct;
                                  unit__ref : UnitRef;
                                  unit__missionName : string;
                                  team : int;
                                  wtoffline_ai__airSafetyEnabled : bool;
                                  wtoffline_ai__groundAir : bool;
                                  var wtoffline_ai__casResume : bool&;
                                  wtoffline_ai__casWeapon : string;
                                  wtoffline_ai__airHelicopter : bool;
                                  wtoffline_ai__airAttackTarget : string;
                                  wtoffline_ai__airZoneBomber : bool;
                                  wtoffline_ai__airBombRunReady : bool;
                                  wtoffline_ai__airBombAltitude : float;
                                  wtoffline_ai__airBvr : bool;
                                  wtoffline_ai__airBvrAltitude : float;
                                  var wtoffline_ai__airBvrGround : float&;
                                  wtoffline_ai__airFlightTarget : string;
                                  var wtoffline_ai__airSafetyPoll : float&;
                                  var wtoffline_ai__airSafetyHeight : float&;
                                  var wtoffline_ai__airSafetyClearTime : float&;
                                  var wtoffline_ai__airAvoiding : bool&)
  if (!wtoffline_ai__airSafetyEnabled || unit__ref.unit == null || !unit__ref.unit.isAlive ||
     unit__ref.unit.isDelayed || as_gm(unit__ref.unit) != null ||
     (wtoffline_ai__groundAir && (wtoffline_ai__casWeapon == "return" || wtoffline_ai__casWeapon == "departure")))
    wtoffline_ai__airAvoiding = false
    return
  wtoffline_ai__airSafetyPoll -= act.dt
  if wtoffline_ai__airSafetyPoll > 0.0
    return
  wtoffline_ai__airSafetyPoll = 0.5
  let pos = unit__ref.unit.pos
  let velocity = unit__ref.unit.vel
  let warningClearance = wtoffline_ai__groundAir ? (wtoffline_ai__airHelicopter ? 30.0 : 120.0) : wtoffline_ai__airHelicopter ? 65.0 : 300.0
  let safeClearance = wtoffline_ai__groundAir ? (wtoffline_ai__airHelicopter ? 70.0 : 350.0) : wtoffline_ai__airHelicopter ? 150.0 : 650.0
  var floorHeight = -100000.0
  var minimumClearance = 1000000.0
  var groundHeight = -100000.0
  // Look along the actual flight path, including descent, rather than the
  // nose axis. Fast jets can cross the old 1500m horizon in only seconds.
  for sample in fixed_array(0.0, 4.0, 8.0, 12.0, 20.0)
    // A twenty-second straight extrapolation treats every deliberate attack
    // dive as a crash, continually interrupting the pilot far above the target.
    // GroundRB retains a real five-second collision corridor; AirRB is unchanged.
    let seconds = wtoffline_ai__groundAir ? sample * 0.25 : sample
    let predicted = pos + velocity * seconds
    // Start above the highest terrain, not inside a mountain rising more than
    // 2km above a low-flying jet. Terrain-only long traces stay inexpensive.
    let origin = predicted + float3(0.0, 20000.0, 0.0)
    var traceDistance = 60000.0
    if tracedown_normalized(origin, traceDistance, ETF_LMESH | ETF_HEIGHTMAP)
      var terrain = origin.y - traceDistance
      // Long-range high-altitude samples need the terrain surface, not every
      // city building/RI. Only query structures where the actual projected
      // clearance can intersect them, in a bounded local vertical segment.
      if predicted.y - terrain < 1000.0
        let structureOrigin = float3(predicted.x, terrain + 1500.0, predicted.z)
        var structureDistance = 1500.0
        if tracedown_normalized(structureOrigin, structureDistance, ETF_RI | ETF_RI_PHYS | ETF_STRUCTURES)
          terrain = max(terrain, structureOrigin.y - structureDistance)
      if seconds == 0.0
        groundHeight = terrain
      minimumClearance = min(minimumClearance, predicted.y - terrain)
      floorHeight = max(floorHeight, terrain + safeClearance - min(0.0, velocity.y * seconds))
  // Only intervene for a real projected collision risk. A 650m warning band
  // used as a hard threshold continuously replaced combat/lock tasks.
  if wtoffline_ai__airAvoiding && minimumClearance >= safeClearance
    wtoffline_ai__airSafetyClearTime += 0.5
  else
    wtoffline_ai__airSafetyClearTime = 0.0
  // Do not alternate attack/climb orders every other poll at a ridge edge.
  // Keep a real avoidance manoeuvre until the complete flight corridor has
  // remained clear for three seconds, not merely one350m sample.
  let avoid = wtoffline_ai__airAvoiding ? wtoffline_ai__airSafetyClearTime < 3.0 : minimumClearance < warningClearance
  // Radar height is actual height above local terrain. Convert the requested
  // BVR AGL band to world Y only at the native movement API boundary.
  let bvrHeightChanged = wtoffline_ai__airBvr && groundHeight > -99999.0 && abs(groundHeight - wtoffline_ai__airBvrGround) > 300.0
  if !avoid && !wtoffline_ai__airAvoiding && !bvrHeightChanged
    return
  if avoid && wtoffline_ai__airAvoiding && floorHeight <= wtoffline_ai__airSafetyHeight + (wtoffline_ai__airHelicopter ? 30.0 : 250.0)
    return
  wtoffline_ai__airSafetyHeight = floorHeight
  using() <| $(var properties : DataBlock)
    add(properties, "object", unit__missionName)
    // A terrain manoeuvre must not disable radar acquisition or leave the
    // pilot in hold-fire after a later mission order replaces its climb.
    add(properties, "targetAir", !wtoffline_ai__airZoneBomber)
    add(properties, "checkVisibilityTarget", !wtoffline_ai__airZoneBomber)
    add(properties, "useAuxWeapon", true)
    add(properties, "attack_type", avoid && wtoffline_ai__groundAir ? "hold_fire" : "fire_at_will")
    call_mission_action("unitSetProperties", properties)
  using() <| $(var move : DataBlock)
    add(move, "object", unit__missionName)
    add(move, "target", !wtoffline_ai__airFlightTarget.empty() ? wtoffline_ai__airFlightTarget : "battle_center")
    add(move, "follow_target", false)
    add(move, "shouldKeepFormation", false)
    add(move, "afterburner", !wtoffline_ai__airHelicopter)
    if avoid
      add(move, "fastClimb", true)
      add(move, "altRange", wtoffline_ai__airHelicopter ? float2(floorHeight + 30.0, floorHeight + 100.0) : float2(floorHeight + 200.0, floorHeight + 600.0))
    elif wtoffline_ai__groundAir
      add(move, "altRange", wtoffline_ai__airHelicopter ? float2(groundHeight + 33.0, groundHeight + 50.0) : float2(groundHeight + 300.0, groundHeight + 450.0))
    elif wtoffline_ai__airBvr
      let radarAltitude = clamp(wtoffline_ai__airBvrAltitude, 8500.0, 9500.0)
      add(move, "fastClimb", true)
      add(move, "altRange", float2(groundHeight + radarAltitude - 500.0, groundHeight + radarAltitude + 500.0))
      wtoffline_ai__airBvrGround = groundHeight
    elif wtoffline_ai__airZoneBomber
      add(move, "fastClimb", true)
      add(move, "altRange", float2(wtoffline_ai__airBombAltitude - 100.0, wtoffline_ai__airBombAltitude + 100.0))
    call_mission_action("unitMoveTo", move)
  if !wtoffline_ai__groundAir && (!wtoffline_ai__airZoneBomber || wtoffline_ai__airBombRunReady)
    using() <| $(var attack : DataBlock)
      add(attack, "object", unit__missionName)
      add(attack, "target", !wtoffline_ai__airAttackTarget.empty() ? wtoffline_ai__airAttackTarget : team == 1 ? "bot_air_targets_enemy" : "bot_air_targets_ally")
      add(attack, "playerAttracted", false)
      add(attack, "resetObjectToFollow", !avoid && !wtoffline_ai__airBvr && !wtoffline_ai__airZoneBomber)
      if wtoffline_ai__airZoneBomber
        add(attack, "weaponType", "bombs")
        add(attack, "attackNumMax", 2)
        add(attack, "fireRandom", true)
      add(attack, "targetDistMax", wtoffline_ai__airZoneBomber ? 10000.0 : 40000.0)
      call_mission_action("unitAttackTarget", attack)
  using() <| $(var permissions : DataBlock)
    add(permissions, "object", unit__missionName)
    add(permissions, "useAuxWeapon", true)
    add(permissions, "attack_type", avoid && wtoffline_ai__groundAir ? "hold_fire" : "fire_at_will")
    call_mission_action("unitSetProperties", permissions)
  if avoid != wtoffline_ai__airAvoiding
    print("WTOFFLINE AI terrain safety actor={unit__missionName} climbing={avoid} radarHeight={pos.y - groundHeight} clearanceRequired={floorHeight - groundHeight}\n")
  wtoffline_ai__airAvoiding = avoid
  if wtoffline_ai__groundAir
    // The climb/move task can displace an unchanged target's attack task.
    wtoffline_ai__casResume = true

[es(tag=server, no_order)]
def wtoffline_player_air_health_es(act : UpdateStageInfoAct;
                                  unit__ref : UnitRef;
                                  unit__missionName : string;
                                  var wtoffline_life__airHealth : int&;
                                  var wtoffline_life__airHealthPoll : float&)
  if !wtoffline_player_actor(unit__missionName) || unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed || as_gm(unit__ref.unit) != null
    wtoffline_life__airHealth = -1
    return
  wtoffline_life__airHealthPoll -= act.dt
  if wtoffline_life__airHealthPoll > 0.0
    return
  wtoffline_life__airHealthPoll = 0.25
  var checked = 0
  var damaged = false
  let count = get_damage_part_props_count(unit__ref.unit.dmData)
  for part in range(count)
    assume props = get_damage_part_props(unit__ref.unit.dmData, part)
    if !props.enabled
      continue
    checked++
    if int(props.relHpFixed) < 65535
      damaged = true
  // Only a completely healthy, sampled actual player unit rejects a warning.
  // Unknown state or any genuine damage keeps the original native message.
  wtoffline_life__airHealth = checked > 0 ? (damaged ? 1 : 0) : -1

[es(tag=server, no_order)]
def wtoffline_air_ammunition_es(act : UpdateStageInfoAct;
                               unit__ref : UnitRef;
                               unit__missionName : string;
                               var wtoffline_life__nativeId : int&;
                               var wtoffline_life__ammoPoll : float&;
                               var wtoffline_life__ammoDiagnosed : bool&;
                               var wtoffline_life__combatAmmo : int&;
                               var wtoffline_life__airRocketAmmo : int&)
  if unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed || as_gm(unit__ref.unit) != null
    return
  wtoffline_life__nativeId = int(unit__ref.unit.id)
  if !starts_with(unit__missionName, "enemy_") && !starts_with(unit__missionName, "ally_")
    return
  wtoffline_life__ammoPoll -= act.dt
  if wtoffline_life__ammoPoll > 0.0
    return
  wtoffline_life__ammoPoll = 1.0
  // Use actual aircraft triggers. The old ground/ship trigger-group lookup
  // counted unrelated stores and could keep BVR sorties alive after AAMs ran out.
  let count = wtoffline_air_combat_ammo(unit__ref.unit)
  let rockets = wtoffline_air_group_ammo(unit__ref.unit, WeaponTriggerGroups.TRIGGER_GROUP_ROCKETS_SECONDARY)
  wtoffline_life__combatAmmo = count
  wtoffline_life__airRocketAmmo = rockets
  if !wtoffline_life__ammoDiagnosed
    wtoffline_life__ammoDiagnosed = true
    print("WTOFFLINE native air inventory actor={unit__missionName} allCombat={count} rocketGroups={rockets}\n")

[es(tag=server)]
def wtoffline_vehicle_life_es(act : UpdateStageInfoAct;
                             eid : EntityId;
                             unit__ref : UnitRef;
                             unit__missionName : string;
                             unit__className : string;
                             var killerEid : EntityId&;
                             var wtoffline_life__airImpactOffender : EntityId&;
                             var wtoffline_life__airImpactTime : float&;
                             var wtoffline_life__airDeathTime : float&;
                             var wtoffline_life__airFatalOffender : EntityId&;
                             var wtoffline_life__pilotFatalOffender : EntityId&;
                             var wtoffline_life__airReadyTime : float&;
                             var wtoffline_life__airReadyWindow : float&;
                             var wtoffline_life__fatalOffender : EntityId&;
                             var wtoffline_life__burnOffender : EntityId&;
                             var wtoffline_life__burning : bool&;
                             var wtoffline_life__projectileOwner : EntityId&;
                             var wtoffline_life__projectileAction : das_string&;
                             var wtoffline_life__projectileName : das_string&;
                             var wtoffline_life__projectileFatal : bool&;
                             var wtoffline_life__bombs : int&;
                             var wtoffline_life__pos : float3&;
                             team : int;
                             var wtoffline_life__delayed : bool&;
                             var wtoffline_life__readyToDie : bool&;
                             var wtoffline_life__alive : bool&;
                             var wtoffline_life__observed : bool&)
  if unit__ref.unit == null
    return
  wtoffline_life__delayed = unit__ref.unit.isDelayed
  wtoffline_life__readyToDie = unit__ref.unit.isReadyToDie
  if !wtoffline_combat_unit(unit__className, unit__missionName, unit__ref.unit, team)
    return
  let alive = unit__ref.unit.isAlive
  if alive || wtoffline_life__alive
    wtoffline_life__pos = unit__ref.unit.pos
  wtoffline_life__bombs = wtoffline_bomb_count(unit__ref.unit)
  if alive
    wtoffline_life__airDeathTime = -1.0
    if !wtoffline_life__alive || !wtoffline_life__observed
      // changeUnit can retain the prior life's killerEid. A new living sortie
      // must not inherit that death's attacker or override its next fatal hit.
      killerEid = INVALID_ENTITY_ID
      wtoffline_life__airImpactOffender = INVALID_ENTITY_ID
      wtoffline_life__airImpactTime = -100.0
      wtoffline_life__airFatalOffender = INVALID_ENTITY_ID
      wtoffline_life__pilotFatalOffender = INVALID_ENTITY_ID
      wtoffline_life__airReadyTime = -1.0
      wtoffline_life__airReadyWindow = max(0.05, act.dt * 2.0)
      wtoffline_life__fatalOffender = INVALID_ENTITY_ID
      wtoffline_life__burnOffender = INVALID_ENTITY_ID
      wtoffline_life__burning = false
      // changeUnit may reuse this ECS entity; no projectile can cross lives.
      wtoffline_life__projectileOwner = INVALID_ENTITY_ID
      wtoffline_life__projectileAction := ""
      wtoffline_life__projectileName := ""
      wtoffline_life__projectileFatal = false
    if as_gm(unit__ref.unit) == null && unit__ref.unit.isReadyToDie
      if wtoffline_life__airReadyTime < 0.0
        wtoffline_life__airReadyTime = float(get_app().usefulTotalTime)
        wtoffline_life__airReadyWindow = max(0.05, act.dt * 2.0)
    else
      // Actual recovery to living state 0 invalidates the destruction phase.
      // It must not lend its attacker to a later independent death.
      if !!wtoffline_life__airFatalOffender
        print("WTOFFLINE native air destruction owner cleared victim={unit__missionName} eid={eid} recovered=true\n")
      wtoffline_life__airFatalOffender = INVALID_ENTITY_ID
      wtoffline_life__airReadyTime = -1.0
      wtoffline_life__airReadyWindow = max(0.05, act.dt * 2.0)
    wtoffline_life__alive = true
    wtoffline_life__observed = true
  elif wtoffline_life__observed && wtoffline_life__alive
    var fatalOwner = !!killerEid && killerEid != eid ? killerEid : wtoffline_life__fatalOffender
    let aircraft = as_gm(unit__ref.unit) == null
    let now = float(get_app().usefulTotalTime)
    if wtoffline_life__airDeathTime < 0.0
      wtoffline_life__airDeathTime = now
    // An ownerless ground death also needs time for the native unicast death
    // notification. Known ground kills still publish on their existing path.
    if (aircraft || !fatalOwner || fatalOwner == eid) && now - wtoffline_life__airDeathTime < 0.2
      return
    if aircraft
      // A native ready-to-die aircraft can remain isAlive for several seconds.
      // Its qualified destruction-phase owner survives until this exact ECS
      // entity actually dies, while native killer/ammunition ownership wins.
      if (!fatalOwner || fatalOwner == eid) && !!wtoffline_life__airFatalOffender
        fatalOwner = wtoffline_life__airFatalOffender
      if (!fatalOwner || fatalOwner == eid) && !!wtoffline_life__pilotFatalOffender
        fatalOwner = wtoffline_life__pilotFatalOffender
    // Aircraft expose the fatal impact offender through the meta-part callback.
    // Only bridge an impact in the same simulation update, never an old hit.
    if (!fatalOwner || fatalOwner == eid) && !!wtoffline_life__airImpactOffender && wtoffline_life__airImpactOffender != eid && as_gm(unit__ref.unit) == null && abs(wtoffline_life__airDeathTime - wtoffline_life__airImpactTime) <= max(0.05, act.dt * 2.0)
      fatalOwner = wtoffline_life__airImpactOffender
    if !fatalOwner || fatalOwner == eid
      let severe = wtoffline_native_severe_owner(unit__ref.unit)
      if !!severe && severe != eid
        fatalOwner = severe
    wtoffline_life__alive = false
    let offender = (!fatalOwner || fatalOwner == eid) && wtoffline_life__burning && !!wtoffline_life__burnOffender ? wtoffline_life__burnOffender : fatalOwner
    wtoffline_capture_native_death_projectile(unit__ref.unit, offender,
      wtoffline_life__projectileOwner, wtoffline_life__projectileAction,
      wtoffline_life__projectileName, wtoffline_life__projectileFatal)
    broadcast_net_event(EventAnyEntityDied(victim=eid, offender=offender,
      victimTeam=team, offenderTeam=get_int(offender, "team") ?? -1))
    print("WTOFFLINE native vehicle died {unit__missionName} offender={offender} eid={eid} killerEid={killerEid} fatalOwner={wtoffline_life__fatalOffender} airFatalOwner={wtoffline_life__airFatalOffender} burning={wtoffline_life__burning} burnOwner={wtoffline_life__burnOffender}\n")

[es(tag=server)]
def wtoffline_capture_credit_es(evt : EventZoneCaptured)
  if evt.army == 0u || evt.army == evt.wasArmy
    return
  // These are the actual native areas in the current shipped domination map.
  // Membership is tested by the engine, not by distance from the point marker.
  for index in range(0, 3)
    let area = "capture_{index}"
    if evt.areaId != get_area_id(area)
      continue
    var participants : array<EntityId>
    query() <| $ [es] (eid : EntityId; unit__missionName : string;
                        unit__ref : UnitRef; transform : float3x4; team : int)
      var footprint = transform[3]
      footprint.y = get_area_center_by_name(area).y
      if team == int(evt.army) && unit__ref.unit != null && unit__ref.unit.isAlive && is_in_mission_area(footprint, area)
        if wtoffline_player_actor(unit__missionName) || starts_with(unit__missionName, "ally") || starts_with(unit__missionName, "enemy")
          participants |> push(eid)
    for participant in participants
      createEntity("wtoffline_combat_record") <| $(init)
        init |> set("wtoffline_event__kind", "capture")
        init |> set("wtoffline_event__victim", participant)
        init |> set("wtoffline_event__offender", participant)
        init |> set("wtoffline_event__part", area)
        init |> set("wtoffline_event__participants", length(participants))
    print("WTOFFLINE native capture completed area={area} army={evt.army} participants={length(participants)}\n")

[es(tag=server, no_order)]
def wtoffline_expire_combat_record_es(act : UpdateStageInfoAct;
                                      eid : EntityId;
                                      wtoffline_event__kind : string;
                                      wtoffline_event__offender, wtoffline_event__victim : EntityId;
                                      var wtoffline_event__ttl : float&)
  wtoffline_event__ttl -= act.dt
  if wtoffline_event__ttl > 0.0
    return
  if wtoffline_is_tactical_contact(wtoffline_event__kind)
    // Hold the deduplication record only while both exact unit generations
    // still live. All records are dropped with the mission's ECS world.
    let observer = get_unit_by_eid(wtoffline_event__offender)
    let target = get_unit_by_eid(wtoffline_event__victim)
    if observer != null && target != null && observer.isAlive && target.isAlive
      wtoffline_event__ttl = 5.0
      return
  destroyEntity(eid)

// Original maps use their own capture-area names. Keep the same physical native
// membership test and credit bridge instead of duplicating visible capture zones.
[es(tag=server, no_order)]
def wtoffline_capture_occupants_audit_es(act : UpdateStageInfoAct;
                                        wtoffline_map__capture0 : string;
                                        wtoffline_map__capture1 : string;
                                        wtoffline_map__capture2 : string;
                                        var wtoffline_map__auditPoll : float&)
  wtoffline_map__auditPoll -= act.dt
  if wtoffline_map__auditPoll > 0.0
    return
  wtoffline_map__auditPoll = 5.0
  for index in range(0, 3)
    let area = index == 0 ? wtoffline_map__capture0 : index == 1 ? wtoffline_map__capture1 : wtoffline_map__capture2
    if area.empty()
      continue
    var playerInside = false
    query() <| $ [es] (unit__missionName : string; unit__ref : UnitRef)
      if !wtoffline_player_actor(unit__missionName) || unit__ref.unit == null || !unit__ref.unit.isAlive || unit__ref.unit.isDelayed
        return
      var p = unit__ref.unit.pos
      p.y = get_area_center_by_name(area).y
      if is_in_mission_area(p, area)
        playerInside = true
    if !playerInside
      continue
    query() <| $ [es] (unit__missionName : string; unit__ref : UnitRef; team : int)
      if unit__ref.unit == null || unit__ref.unit.isDelayed
        return
      var p = unit__ref.unit.pos
      p.y = get_area_center_by_name(area).y
      if is_in_mission_area(p, area)
        let alive = unit__ref.unit.isAlive
        let ground = as_gm(unit__ref.unit) != null
        print("WTOFFLINE capture occupants area={area} actor={unit__missionName} team={team} alive={alive} ground={ground} pos={unit__ref.unit.pos}\n")

[es(tag=server)]
def wtoffline_original_map_capture_es(evt : EventZoneCaptured;
                                      wtoffline_map__capture0 : string;
                                      wtoffline_map__capture1 : string;
                                      wtoffline_map__capture2 : string)
  if evt.army == 0u || evt.army == evt.wasArmy
    return
  for index in range(0, 3)
    let area = index == 0 ? wtoffline_map__capture0 : index == 1 ? wtoffline_map__capture1 : wtoffline_map__capture2
    if area.empty() || evt.areaId != get_area_id(area)
      continue
    var participants : array<EntityId>
    query() <| $ [es] (eid : EntityId; unit__missionName : string;
                        unit__ref : UnitRef; transform : float3x4; team : int)
      var footprint = transform[3]
      footprint.y = get_area_center_by_name(area).y
      if team == int(evt.army) && unit__ref.unit != null && unit__ref.unit.isAlive && is_in_mission_area(footprint, area)
        if wtoffline_player_actor(unit__missionName) || starts_with(unit__missionName, "ally") || starts_with(unit__missionName, "enemy")
          participants |> push(eid)
    for participant in participants
      createEntity("wtoffline_combat_record") <| $(init)
        init |> set("wtoffline_event__kind", "capture")
        init |> set("wtoffline_event__victim", participant)
        init |> set("wtoffline_event__offender", participant)
        init |> set("wtoffline_event__part", area)
        init |> set("wtoffline_event__participants", length(participants))

// Naval EC 0.3: native capture ownership and physically present local player.
// EventZoneCaptured is authoritative. The native EC mission exposes its sea,
// land-battle and port areas; this list maps the area id back to a name so the
// local player is credited only when their controlled unit is physically
// inside the area at the ownership change. The event is also published to the
// GUI reinforcement router, which uses port ownership for second-life routes.
let WTOFFLINE_EC_CAPTURE_AREAS = fixed_array<string>(
  "flt_area_01",
  "flt_area_02",
  "flt_area_03",
  "flt_area_04",
  "flt_area_05",
  "flt_area_06",
  "flt_area_07",
  "flt_area_08",
  "flt_area_09",
  "flt_area_10",
  "flt_area_11",
  "flt_area_12",
  "flt_area_13",
  "flt_area_14",
  "flt_area_15",
  "flt_area_16",
  "flt_area_17",
  "flt_area_18",
  "flt_area_19",
  "flt_area_20",
  "flt_area_21",
  "flt_area_22",
  "flt_area_23",
  "flt_area_24",
  "flt_area_25",
  "flt_area_26",
  "flt_area_27",
  "flt_area_28",
  "flt_area_29",
  "flt_area_30",
  "flt_area_31",
  "flt_area_32",
  "flt_area_33",
  "flt_area_34",
  "flt_area_35",
  "flt_area_36",
  "flt_area_37",
  "flt_area_38",
  "flt_area_39",
  "flt_area_40",
  "flt_area_41",
  "flt_area_42",
  "flt_area_43",
  "flt_area_44",
  "flt_area_45",
  "flt_area_46",
  "flt_area_47",
  "flt_area_48",
  "flt_area_49",
  "lbt_battle_area_07",
  "lbt_battle_area_13",
  "lbt_battle_area_14",
  "lbt_battle_area_16",
  "lbt_battle_area_17",
  "lbt_battle_area_18",
  "lbt_battle_area_19",
  "lbt_battle_area_20",
  "lbt_battle_area_21",
  "lbt_battle_area_23",
  "lbt_battle_area_24",
  "lbt_battle_area_25",
  "lbt_battle_area_26",
  "lbt_battle_area_27",
  "lbt_battle_area_28",
  "lbt_battle_area_29",
  "lbt_battle_area_30",
  "lbt_battle_area_31",
  "lbt_battle_area_32",
  "lbt_battle_area_33",
  "lbt_battle_area_34",
  "lbt_battle_area_35",
  "lbt_battle_area_36",
  "lbt_battle_area_37",
  "lbt_battle_area_38",
  "lbt_battle_area_39",
  "lbt_battle_area_40",
  "lbt_battle_area_41",
  "lbt_battle_area_42",
  "lbt_battle_area_43",
  "lbt_battle_area_44",
  "lbt_battle_area_45",
  "lbt_battle_area_46",
  "lbt_battle_area_47",
  "lbt_t1_battle_area_07",
  "lbt_t1_battle_area_13",
  "lbt_t1_battle_area_14",
  "lbt_t1_battle_area_16",
  "lbt_t1_battle_area_17",
  "lbt_t1_battle_area_18",
  "lbt_t1_battle_area_19",
  "lbt_t1_battle_area_20",
  "lbt_t1_battle_area_21",
  "lbt_t1_battle_area_23",
  "lbt_t1_battle_area_24",
  "lbt_t1_battle_area_25",
  "lbt_t1_battle_area_26",
  "lbt_t1_battle_area_27",
  "lbt_t1_battle_area_28",
  "lbt_t1_battle_area_29",
  "lbt_t1_battle_area_30",
  "lbt_t1_battle_area_31",
  "lbt_t1_battle_area_32",
  "lbt_t1_battle_area_33",
  "lbt_t1_battle_area_34",
  "lbt_t1_battle_area_35",
  "lbt_t1_battle_area_36",
  "lbt_t1_battle_area_37",
  "lbt_t1_battle_area_38",
  "lbt_t1_battle_area_39",
  "lbt_t1_battle_area_40",
  "lbt_t1_battle_area_41",
  "lbt_t1_battle_area_42",
  "lbt_t1_battle_area_43",
  "lbt_t1_battle_area_44",
  "lbt_t1_battle_area_45",
  "lbt_t1_battle_area_46",
  "lbt_t1_battle_area_47",
  "lbt_t2_battle_area_07",
  "lbt_t2_battle_area_13",
  "lbt_t2_battle_area_14",
  "lbt_t2_battle_area_16",
  "lbt_t2_battle_area_17",
  "lbt_t2_battle_area_18",
  "lbt_t2_battle_area_19",
  "lbt_t2_battle_area_20",
  "lbt_t2_battle_area_21",
  "lbt_t2_battle_area_23",
  "lbt_t2_battle_area_24",
  "lbt_t2_battle_area_25",
  "lbt_t2_battle_area_26",
  "lbt_t2_battle_area_27",
  "lbt_t2_battle_area_28",
  "lbt_t2_battle_area_29",
  "lbt_t2_battle_area_30",
  "lbt_t2_battle_area_31",
  "lbt_t2_battle_area_32",
  "lbt_t2_battle_area_33",
  "lbt_t2_battle_area_34",
  "lbt_t2_battle_area_35",
  "lbt_t2_battle_area_36",
  "lbt_t2_battle_area_37",
  "lbt_t2_battle_area_38",
  "lbt_t2_battle_area_39",
  "lbt_t2_battle_area_40",
  "lbt_t2_battle_area_41",
  "lbt_t2_battle_area_42",
  "lbt_t2_battle_area_43",
  "lbt_t2_battle_area_44",
  "lbt_t2_battle_area_45",
  "lbt_t2_battle_area_46",
  "lbt_t2_battle_area_47",
  "port_01",
  "port_02",
  "port_03",
  "port_04",
  "port_05",
  "port_06"
)

[es(tag=server)]
def wtoffline_ec_capture_control_es(evt : EventZoneCaptured)
  if evt.army == evt.wasArmy || get_area_id("flt_area_01") < 0
    return
  var area = ""
  for name in WTOFFLINE_EC_CAPTURE_AREAS
    if get_area_id(name) == evt.areaId
      area = name
      break
  if area.empty()
    print("WTOFFLINE EC capture unlisted areaId={evt.areaId} wasArmy={evt.wasArmy} army={evt.army}\n")
    return
  print("WTOFFLINE EC capture matched area={area} wasArmy={evt.wasArmy} army={evt.army}\n")
  let army = int(evt.army)
  // Track even neutralization (army 0) so the GUI never keeps a stale owner.
  createEntity("wtoffline_combat_record") <| $(init)
    init |> set("wtoffline_event__kind", "ec_control")
    init |> set("wtoffline_event__part", area)
    init |> set("wtoffline_event__participants", army)
    init |> set("wtoffline_event__ttl", 2.0)
  if army == 0
    return
  let local = player_get_local()
  if local == null
    return
  let player = getControlledUnit(*local)
  if player == null || !player.isAlive || player.eid == INVALID_ENTITY_ID || player.army != army
    return
  let footprint = player.pos.xz
  if !is_in_area(evt.areaId, footprint)
    return
  createEntity("wtoffline_combat_record") <| $(init)
    init |> set("wtoffline_event__kind", "capture")
    init |> set("wtoffline_event__victim", player.eid)
    init |> set("wtoffline_event__offender", player.eid)
    init |> set("wtoffline_event__part", area)
    init |> set("wtoffline_event__participants", 1)
    init |> set("wtoffline_event__ttl", 2.0)
  print("WTOFFLINE EC capture participation area={area} army={army} eid={uint(player.eid)}\n")

// Only a just-created generation named by the stock init event enters this
// state. Its HUD/AI spawn-ready acknowledgement is still pending.
def ground_spawn_recheck(unit : Unit const?; preferred : string; side : string;
    source : EntityId; var radius : float&; var position : float3&) : string
  if unit == null || !unit.isAlive || unit.isLoading || unit.isDelayed || !unit.isGroundModel
    return ""
  radius = ground_spawn_unit_radius(unit)
  let target = ground_spawn_choose(preferred,side,radius,source,unit.eid)
  if !target.empty()
    position = get_area_center_by_name(target)
  return target

[es(tag=server,no_order)]
def ground_spawn_finish_human_es(act : UpdateStageInfoAct; eid : EntityId; wtoffline_request__readyEid : EntityId;
    ground_spawn__alternatives, wtoffline_request__spawnToken : string;
    var wtoffline_request__target : das_string&; var wtoffline_request__pending : float&;
    var ground_spawn__holding : bool&; var ground_spawn__radius : float&; var ground_spawn__position : float3&;
    var ground_spawn__next : float&)
  if wtoffline_request__pending != -3.0 || act.curTime < ground_spawn__next
    return
  ground_spawn__next = act.curTime+0.25
  query(wtoffline_request__readyEid) <| $ [es] (unit__ref : UnitRef; unit__missionName : string)
    let unit = unit__ref.unit
    if unit == null || !unit.isAlive
      ground_spawn__holding = false
      wtoffline_request__pending = 0.0
      ground_spawn_report_failure(wtoffline_request__spawnToken,"native_unavailable")
      destroyEntity(eid)
      return
    if unit.isLoading || unit.isDelayed || !unit.isGroundModel
      return
    ground_spawn__radius = ground_spawn_unit_radius(unit)
    let target = ground_spawn_choose_player("{wtoffline_request__target}",ground_spawn__alternatives,ground_spawn__radius,eid,unit.eid)
    if target.empty()
      return
    ground_spawn__position = get_area_center_by_name(target)
    wtoffline_request__target := target
    wtoffline_request__pending = -2.0
    wtoffline_place_replacement(unit__missionName,target)
    print("WTOFFLINE player native init placement target={target} pos={unit.pos}\n")

[es(tag=server,no_order)]
def ground_spawn_finish_legacy_bot_es(act : UpdateStageInfoAct; eid : EntityId; wtoffline_bot__readyEid : EntityId;
    wtoffline_bot__actor : string; var wtoffline_bot__target : das_string&; var wtoffline_bot__pending : float&;
    var ground_spawn__holding : bool&; var ground_spawn__radius : float&; var ground_spawn__position : float3&;
    var ground_spawn__next : float&)
  if wtoffline_bot__pending != -2000.0 || act.curTime < ground_spawn__next
    return
  ground_spawn__next = act.curTime+0.25
  query(wtoffline_bot__readyEid) <| $ [es] (unit__ref : UnitRef; unit__missionName : string)
    let unit = unit__ref.unit
    if unit == null || !unit.isAlive
      ground_spawn__holding = false
      wtoffline_bot__pending = 0.0
      return
    let side = starts_with(wtoffline_bot__actor,"ally_") ? "ally" : starts_with(wtoffline_bot__actor,"enemy_") ? "enemy" : ""
    let target = ground_spawn_recheck(unit,"{wtoffline_bot__target}",side,eid,ground_spawn__radius,ground_spawn__position)
    if target.empty()
      return
    wtoffline_bot__target := target
    wtoffline_bot__pending = -1.0
    wtoffline_place_replacement(unit__missionName,target)
    print("WTOFFLINE AI native init placement actor={unit__missionName} target={target} pos={unit.pos}\n")

// Ordinary Ground RB spawn requests
// Ground spawn clearance v1

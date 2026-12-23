# WOP game functions (`wtoffline_*`)

这些是从当前 WOP `game.vromfs.bin` 中提取的 `wtoffline_*` 定义。
这里只保存签名和来源位置，不保存游戏源码。源码行号可能随存档版本变化。

## `client/game.vromfs.bin::game/client/shell_demonstration.das`

### `wtoffline_main_mod_recipe_es`

```das
def wtoffline_main_mod_recipe_es(evt : CmdInitComponent; unit__ref : UnitRef; unit__className : string; unit__missionName : string = ""; unit__canChangeUnitInHangar : bool = false)
```

- visibility: `internal`
- line: `521`

## `client/game.vromfs.bin::game/es/offline_ai_transition.das`

### `wtoffline_ai_transition_es`

```das
def wtoffline_ai_transition_es(evt : Event; wtoffline_transition__actor : string; wtoffline_transition__unit : string; wtoffline_transition__eid : EntityId; wtoffline_transition__token : string; var wtoffline_transition__done : bool&)
```

- visibility: `internal`
- line: `16`

### `wtoffline_ai_air_response_es`

```das
def wtoffline_ai_air_response_es(act : UpdateStageInfoAct; wtoffline_air_response__actor : string; wtoffline_air_response__unit : string; wtoffline_air_response__eid : EntityId; wtoffline_air_response__payload : string; wtoffline_air_response__configureGround : bool; wtoffline_air_response__helicopter : bool; wtoffline_air_response__strike : bool; wtoffline_air_response__era : int; var wtoffline_air_response__wait : float&; var wtoffline_air_response__poll : float&; var wtoffline_air_response__done : bool&)
```

- visibility: `internal`
- line: `55`

## `client/game.vromfs.bin::game/es/offline_air_countermeasure_native_common.das`

### `wtoffline_air_cm_layout`

```das
def public wtoffline_air_cm_layout(unit : Unit const?) : bool
```

- visibility: `public`
- line: `15`

### `wtoffline_air_set_cm`

```das
def public wtoffline_air_set_cm(unit : Unit const?; flares : bool; chaff : bool) : bool
```

- visibility: `public`
- line: `28`

## `client/game.vromfs.bin::game/es/offline_air_inventory_common.das`

### `wtoffline_air_trigger_matches`

```das
def wtoffline_air_trigger_matches(group : WeaponTriggerGroups; trigger : int) : bool
```

- visibility: `internal`
- line: `15`

### `wtoffline_air_utility_trigger`

```das
def wtoffline_air_utility_trigger(trigger : int) : bool
```

- visibility: `internal`
- line: `32`

### `wtoffline_air_group_ammo`

```das
def wtoffline_air_group_ammo(unit : Unit const?; group : WeaponTriggerGroups) : int
```

- visibility: `internal`
- line: `34`

### `wtoffline_air_combat_ammo`

```das
def wtoffline_air_combat_ammo(unit : Unit const?) : int
```

- visibility: `internal`
- line: `43`

## `client/game.vromfs.bin::game/es/offline_air_missile_warning_common.das`

### `wtoffline_air_incoming`

```das
def public wtoffline_air_incoming(unit : Unit const?; irRange : float) : AirIncomingThreats
```

- visibility: `public`
- line: `25`

## `client/game.vromfs.bin::game/es/offline_air_native_ammo_common.das`

### `wtoffline_ammo_image_base`

```das
def public wtoffline_ammo_image_base(unit : Unit const?) : uint64
```

- visibility: `public`
- line: `16`

### `wtoffline_native_ammo_name`

```das
def public wtoffline_native_ammo_name(offender : OffenderData const?; contextUnit : Unit const?) : string
```

- visibility: `public`
- line: `19`

## `client/game.vromfs.bin::game/es/offline_air_participants.das`

### `wtoffline_air_native_layout`

```das
def wtoffline_air_native_layout(unit : Unit const?) : bool
```

- visibility: `internal`
- line: `35`

### `wtoffline_air_pilot_contact`

```das
def wtoffline_air_pilot_contact(unit : Unit const?) : EntityId
```

- visibility: `internal`
- line: `40`

### `wtoffline_air_control`

```das
def wtoffline_air_control(actor : string; control : string; value : float; force : bool)
```

- visibility: `internal`
- line: `67`

### `wtoffline_air_ground_y`

```das
def wtoffline_air_ground_y(point : float3; checkObjects : bool) : float
```

- visibility: `internal`
- line: `75`

### `wtoffline_air_boundary_route`

```das
def wtoffline_air_boundary_route(var unit : Unit?; unit__missionName : string; position : float3; ground : float; wtoffline_air_ai__boundaryPoint : float3; wtoffline_air_ai__boundarySpeed : float; wtoffline_air_ai__clearance : float; wtoffline_air_ai__lookAhead : float)
```

- visibility: `internal`
- line: `89`

### `wtoffline_air_path_clearance`

```das
def wtoffline_air_path_clearance(position : float3; velocity : float3; heading : float3; alternate : float3; speed : float; clearance : float; radarHeight : float; lookAhead : float; ground : float) : float
```

- visibility: `internal`
- line: `143`

### `wtoffline_b52_route`

```das
def wtoffline_b52_route(phase : int; isB52, hasObjective, hasReturnPoint, blocked, committed : bool; speed : float) : int
```

- visibility: `internal`
- line: `170`

### `wtoffline_b52_waypoint_y`

```das
def wtoffline_b52_waypoint_y(phase : int; positionY, altitude, distance : float; blocked : bool) : float
```

- visibility: `internal`
- line: `179`

### `wtoffline_b52_select_tree`

```das
def wtoffline_b52_select_tree(actor : string; tree : string)
```

- visibility: `internal`
- line: `186`

### `wtoffline_air_participant_es`

```das
def wtoffline_air_participant_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string; unit__className : string; wtoffline_air_ai__observe : bool; wtoffline_air_ai__phase : int; wtoffline_air_ai__target : string; wtoffline_air_ai__clearance : float; wtoffline_air_ai__patrolMin : float; wtoffline_air_ai__patrolMax : float; wtoffline_air_ai__lookAhead : float; wtoffline_air_ai__accuracy : float; wtoffline_air_ai__longRange : float; wtoffline_air_ai__keepCruise : bool; wtoffline_air_ai__bombSpeed : float; wtoffline_air_ai__hasAfterburner : bool; wtoffline_air_ai__hasAirbrake : bool; wtoffline_air_ai__dogfight : bool; wtoffline_air_ai__speedLimit : float; wtoffline_air_ai__flapSpeedLimit : float; wtoffline_air_ai__oilLimit : float; wtoffline_air_ai__combatFlaps : float; wtoffline_air_ai__takeoffFlaps : float; wtoffline_air_ai__landingFlaps : float; wtoffline_air_resource__oilTemperature : float; wtoffline_air_ai__hasEnemyField : bool; wtoffline_air_ai__enemyField : float3; var wtoffline_air_ai__airportAvoid : bool&; var wtoffline_air_ai__lockAge : float&; var wtoffline_air_ai__lockSource : int&; wtoffline_air_ai__hasReturnPoint : bool; wtoffline_air_ai__returnPoint : float3; wtoffline_air_ai__boundaryReturn : bool; wtoffline_air_ai__boundaryPoint : float3; var wtoffline_air_ai__boundaryOwned : bool&; var wtoffline_air_ai__altitudeRecovery : bool&; var wtoffline_air_ai__boundaryTree : int&; var wtoffline_air_ai__boundarySpeed : float&; var wtoffline_air_ai__notchActive : bool&; var wtoffline_air_ai__notchQuiet : float&; var wtoffline_air_ai__notchAge : float&; var wtoffline_air_ai__notchSource : int&; var wtoffline_air_ai__notchSide : float&; var wtoffline_air_ai__notchDirection : float3&; var wtoffline_air_ai__notchAnchor : float&; var wtoffline_air_ai__fast : bool&; var wtoffline_air_ai__braking : bool&; var wtoffline_air_ai__lastFlaps : float&; var wtoffline_air_ai__bombCommitted : bool&; var wtoffline_air_ai__bombStable : float&; var wtoffline_air_ai__bombAltitude : float&; var wtoffline_air_ai__hot : bool&; var wtoffline_air_ai__lastAfterburner : bool&; var wtoffline_air_ai__forcedPower : bool&; var wtoffline_air_ai__serviceGroundReady : bool&; var wtoffline_air_ai__approachBraking : bool&; var wtoffline_air_ai__groundReady : bool&; var wtoffline_air_ai__speed : float&; var wtoffline_air_ai__resetStand : bool&; var wtoffline_air_ai__serviceReady : bool&; var wtoffline_air_ai__contact : EntityId&; var wtoffline_air_ai__gunRounds : int&; var wtoffline_air_ai__radarHeight : float&; var wtoffline_air_ai__sample : float&; var wtoffline_air_ai__lastPhase : int&; var wtoffline_air_ai__lastTarget : das_string&; var wtoffline_air_ai__lastAltitude : float&; var wtoffline_air_ai__lastAccuracy : float&; var wtoffline_air_ai__safeFor : float&; var wtoffline_air_ai__avoiding : bool&; var wtoffline_air_ai__orderAge : float&; var wtoffline_air_ai__diagnosticAge : float&)
```

- visibility: `internal`
- line: `193`

### `wtoffline_air_countermeasures_es`

```das
def wtoffline_air_countermeasures_es(act : UpdateStageInfoAct; unit__ref : UnitRef; unit__missionName : string; wtoffline_air_ai__observe : bool; wtoffline_air_ai__phase : int; wtoffline_air_ai__cmChance : float; wtoffline_air_ai__cmRange : float; wtoffline_air_ai__radarHeight : float; wtoffline_air_ai__clearance : float; wtoffline_air_ai__avoiding : bool; wtoffline_air_ai__airportAvoid : bool; wtoffline_air_ai__notchActive : bool; var wtoffline_air_ai__cmClock : float&; var wtoffline_air_ai__cmHeld : bool&; var wtoffline_air_ai__cmPulseUntil : float&; var wtoffline_air_ai__cmRollForced : bool&; var wtoffline_air_ai__cmRolled : bool&; var wtoffline_air_ai__cmIRActive : bool&; var wtoffline_air_ai__cmIRAccepted : bool&; var wtoffline_air_ai__cmIRQuiet : float&; var wtoffline_air_ai__cmIRAge : float&; var wtoffline_air_ai__cmIRCooldown : float&; var wtoffline_air_ai__cmIREpoch : int&; var wtoffline_air_ai__cmRadarActive : bool&; var wtoffline_air_ai__cmRadarAccepted : bool&; var wtoffline_air_ai__cmRadarQuiet : float&; var wtoffline_air_ai__cmRadarAge : float&; var wtoffline_air_ai__cmRadarCooldown : float&; var wtoffline_air_ai__cmRadarEpoch : int&)
```

- visibility: `internal`
- line: `761`

### `wtoffline_boundary_tree_kind`

```das
def wtoffline_boundary_tree_kind(unit : Unit const?) : int
```

- visibility: `internal`
- line: `844`

## `client/game.vromfs.bin::game/es/offline_air_radar_common.das`

### `wtoffline_air_maximize_radar`

```das
def wtoffline_air_maximize_radar(unit : Unit const?; actor : string)
```

- visibility: `internal`
- line: `11`

## `client/game.vromfs.bin::game/es/offline_air_resources.das`

### `wtoffline_air_fuel_ratio`

```das
def wtoffline_air_fuel_ratio(unit : Unit const?; asMass : bool = false) : float
```

- visibility: `internal`
- line: `18`

### `wtoffline_air_oil_temperature`

```das
def wtoffline_air_oil_temperature(unit : Unit const?) : float
```

- visibility: `internal`
- line: `31`

### `wtoffline_air_resources_es`

```das
def wtoffline_air_resources_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string; wtoffline_air_resource__enabled : bool; var wtoffline_air_resource__poll : float&; var wtoffline_air_resource__fuelRatio : float&; var wtoffline_air_resource__fuelMass : float&; var wtoffline_air_resource__oilTemperature : float&; var wtoffline_air_resource__combatAmmo : int&; var wtoffline_air_resource__ammoObserved : bool&)
```

- visibility: `internal`
- line: `46`

## `client/game.vromfs.bin::game/es/offline_air_seeker_names_common.das`

### `wtoffline_air_seeker_kind`

```das
def public wtoffline_air_seeker_kind(name : string) : int
```

- visibility: `public`
- line: `4`

## `client/game.vromfs.bin::game/es/offline_air_severe.das`

### `wtoffline_native_severe_es`

```das
def wtoffline_native_severe_es(act : UpdateStageInfoAct; eid : EntityId; unit__ref : UnitRef; wtoffline_severe__enabled : bool; var wtoffline_severe__seen : bool&; var wtoffline_severe__poll : float&)
```

- visibility: `internal`
- line: `9`

## `client/game.vromfs.bin::game/es/offline_air_severe_common.das`

### `wtoffline_native_severe_owner`

```das
def public wtoffline_native_severe_owner(unit : Unit const?; naval : bool = false) : EntityId
```

- visibility: `public`
- line: `13`

### `wtoffline_native_severe_data`

```das
def public wtoffline_native_severe_data(unit : Unit const?; expectedOwner : EntityId; naval : bool = false) : OffenderData const?
```

- visibility: `public`
- line: `26`

### `wtoffline_native_death_data`

```das
def public wtoffline_native_death_data(unit : Unit const?; expectedOwner : EntityId) : OffenderData const?
```

- visibility: `public`
- line: `36`

## `client/game.vromfs.bin::game/es/offline_air_spotting.das`

### `wtoffline_air_spot_collect_es`

```das
def wtoffline_air_spot_collect_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; team : int; wtoffline_ai__airSpotting : bool; var wtoffline_ai__airSpotPoll : float&)
```

- visibility: `internal`
- line: `9`

## `client/game.vromfs.bin::game/es/offline_air_warning_common.das`

### `wtoffline_air_radar_warning`

```das
def wtoffline_air_radar_warning(unit : Unit const?; now : float) : AirRadarWarning
```

- visibility: `internal`
- line: `11`

## `client/game.vromfs.bin::game/es/offline_carrier_spawn_common.das`

### `wtoffline_place_requested_carrier`

```das
def wtoffline_place_requested_carrier(actor : string; payloadPath : string; var required : bool&; var selected : das_string&) : bool
```

- visibility: `internal`
- line: `15`

### `wtoffline_at_requested_carrier`

```das
def wtoffline_at_requested_carrier(unit : Unit?; selected : string) : bool
```

- visibility: `internal`
- line: `54`

## `client/game.vromfs.bin::game/es/offline_great_war_infantry.das`

### `wtoffline_great_war_infantry_died`

```das
def wtoffline_great_war_infantry_died(evt : EventEntityDied; eid : EntityId)
```

- visibility: `internal`
- line: `7`

## `client/game.vromfs.bin::game/es/offline_ground_cas.das`

### `wtoffline_cas_departure_clear`

```das
def wtoffline_cas_departure_clear(position : float3; clearance : float) : bool
```

- visibility: `internal`
- line: `21`

### `wtoffline_cas_visible`

```das
def wtoffline_cas_visible(observerPosition, targetPosition : float3; maximum : float) : bool
```

- visibility: `internal`
- line: `30`

### `wtoffline_cas_gun_solution`

```das
def private wtoffline_cas_gun_solution(unit, target : Unit const?; barrel : Weapon const?) : bool
```

- visibility: `private`
- line: `42`

### `wtoffline_cas_gun_trigger_es`

```das
def wtoffline_cas_gun_trigger_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; wtoffline_ai__groundAir : bool; wtoffline_ai__airAvoiding : bool; wtoffline_ai__casTarget : EntityId; wtoffline_ai__casWeapon : string)
```

- visibility: `internal`
- line: `70`

### `wtoffline_cas_patrol`

```das
def wtoffline_cas_patrol(var unit : Unit?; actor, objective : string; helicopter : bool; era : int)
```

- visibility: `internal`
- line: `100`

### `wtoffline_cas_return`

```das
def wtoffline_cas_return(actor, runway : string)
```

- visibility: `internal`
- line: `140`

### `wtoffline_ground_cas_es`

```das
def wtoffline_ground_cas_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string; wtoffline_ai__groundAir : bool; wtoffline_ai__airZoneBomber : bool; wtoffline_ai__airHelicopter : bool; wtoffline_ai__airAvoiding : bool; wtoffline_ai__era : int; wtoffline_ai__airFlightTarget : string; wtoffline_ai__airAttackTarget : string; var wtoffline_ai__airBombRunReady : bool&; var wtoffline_ai__casPoll : float&; var wtoffline_ai__casTarget : EntityId&; var wtoffline_ai__casWeapon : das_string&; var wtoffline_ai__casResume : bool&; var wtoffline_ai__casTaskAge : float&; var wtoffline_ai__casTargetIsAir : bool&)
```

- visibility: `internal`
- line: `160`

## `client/game.vromfs.bin::game/es/offline_infantry_squads.das`

### `wtoffline_bot_ground_attack_es`

```das
def wtoffline_bot_ground_attack_es(act : UpdateStageInfoAct; eid : EntityId; var squad_member__canAttackGroundVehicle : bool&)
```

- visibility: `internal`
- line: `32`

## `client/game.vromfs.bin::game/es/offline_nuclear_control.das`

### `wtoffline_support_control_ending`

```das
def wtoffline_support_control_ending() : bool
```

- visibility: `internal`
- line: `14`

### `wtoffline_support_ground_alive`

```das
def wtoffline_support_ground_alive(target : EntityId) : bool
```

- visibility: `internal`
- line: `20`

### `wtoffline_support_control_start_es`

```das
def wtoffline_support_control_start_es(evt : Event; wtoffline_control__id : string; wtoffline_control__unit : string; wtoffline_control__actor : string; wtoffline_control__groundRaw : int; var wtoffline_control__groundEid : EntityId&; var wtoffline_control__phase : int&)
```

- visibility: `internal`
- line: `30`

### `wtoffline_support_control_wait_es`

```das
def wtoffline_support_control_wait_es(act : UpdateStageInfoAct; wtoffline_control__spawn : string; wtoffline_control__unit : string; wtoffline_control__actor : string; wtoffline_control__groundEid : EntityId; var wtoffline_control__planeEid : EntityId&; var wtoffline_control__phase : int&; var wtoffline_control__wait : float&)
```

- visibility: `internal`
- line: `76`

### `wtoffline_support_control_return_es`

```das
def wtoffline_support_control_return_es(evt : EventOnUnitDead; eid : EntityId)
```

- visibility: `internal`
- line: `120`

## `client/game.vromfs.bin::game/es/offline_nuclear_stop.das`

### `wtoffline_stop_nuclear_ai`

```das
def wtoffline_stop_nuclear_ai(playerActor : string)
```

- visibility: `internal`
- line: `13`

### `wtoffline_nuclear_stop_start_es`

```das
def wtoffline_nuclear_stop_start_es(evt : Event; wtoffline_nuclear_stop__active : bool; wtoffline_nuclear_stop__playerActor : string)
```

- visibility: `internal`
- line: `47`

### `wtoffline_nuclear_stop_hold_es`

```das
def wtoffline_nuclear_stop_hold_es(act : UpdateStageInfoAct; wtoffline_nuclear_stop__active : bool; wtoffline_nuclear_stop__playerActor : string; var wtoffline_nuclear_stop__think : float&)
```

- visibility: `internal`
- line: `58`

## `client/game.vromfs.bin::game/es/offline_player_ownership.das`

### `wtoffline_associate_actual_air_player_es`

```das
def wtoffline_associate_actual_air_player_es(act : UpdateStageInfoAct; unit__ref : UnitRef; unit__missionName : string; unit__playerId : int; var ownedByPlr : EntityId&)
```

- visibility: `internal`
- line: `14`

## `client/game.vromfs.bin::game/es/offline_projectile_lookup.das`

### `wtoffline_actual_projectile_name`

```das
def public wtoffline_actual_projectile_name(offender : OffenderData const?; contextUnit : Unit const? = null) : string
```

- visibility: `public`
- line: `12`

## `client/game.vromfs.bin::game/es/offline_projectile_names.das`

### `wtoffline_offender_weapon_index`

```das
def public wtoffline_offender_weapon_index(offender : OffenderData const?) : int
```

- visibility: `public`
- line: `15`

### `wtoffline_add_projectile_name`

```das
def wtoffline_add_projectile_name(var names : StringList&; var indexes : IntList&; name : string)
```

- visibility: `internal`
- line: `25`

### `wtoffline_seed_projectile_names`

```das
def public wtoffline_seed_projectile_names(var names : StringList&; var indexes : IntList&)
```

- visibility: `public`
- line: `33`

## `client/game.vromfs.bin::game/es/offline_projectile_observer.das`

### `wtoffline_try_confirm_live_image`

```das
def private wtoffline_try_confirm_live_image() : bool
```

- visibility: `private`
- line: `19`

### `wtoffline_shell_offender`

```das
def wtoffline_shell_offender(shell : Shell const?) : OffenderData const?
```

- visibility: `internal`
- line: `25`

### `wtoffline_projectile_names_init_es`

```das
def wtoffline_projectile_names_init_es(evt : Event; var wtoffline_projectile_index__names : StringList&; var wtoffline_projectile_index__indexes : IntList&; var wtoffline_projectile_index__ready : bool&)
```

- visibility: `internal`
- line: `36`

### `wtoffline_projectile_observe_es`

```das
def wtoffline_projectile_observe_es(act : UpdateStageInfoAct; eid : EntityId)
```

- visibility: `internal`
- line: `50`

### `wtoffline_projectile_record_lifecycle_es`

```das
def wtoffline_projectile_record_lifecycle_es(act : UpdateStageInfoAct; eid : EntityId; wtoffline_projectile__shell : EntityId; var wtoffline_projectile__active : bool&; wtoffline_projectile__time : float)
```

- visibility: `internal`
- line: `111`

## `client/game.vromfs.bin::game/es/offline_spawn_placement_common.das`

### `wtoffline_place_replacement`

```das
def wtoffline_place_replacement(actor : string; target : string; radarHeight : bool = false)
```

- visibility: `internal`
- line: `17`

## `client/game.vromfs.bin::game/es/offline_spectator.das`

### `wtoffline_replay_observe_es`

```das
def wtoffline_replay_observe_es(act : UpdateStageInfoAct; eid : EntityId; unit__ref : UnitRef; wtoffline_replay__observe : bool; var wtoffline_replay__poll : float&; var wtoffline_replay__ready : bool&; var wtoffline_replay__alive : bool&)
```

- visibility: `internal`
- line: `12`

### `wtoffline_spectator_request_es`

```das
def wtoffline_spectator_request_es(act : UpdateStageInfoAct; wtoffline_spectator__targetRaw : int; wtoffline_spectator__actor : string; wtoffline_spectator__unit : string; var wtoffline_spectator__pending : float&; var wtoffline_spectator__done : bool&)
```

- visibility: `internal`
- line: `36`

## `client/game.vromfs.bin::game/es/offline_tactical_contact_common.das`

### `wtoffline_is_tactical_contact`

```das
def public wtoffline_is_tactical_contact(kind : string) : bool
```

- visibility: `public`
- line: `8`

### `wtoffline_can_report_contact`

```das
def public wtoffline_can_report_contact(observer, target : EntityId; army : int) : bool
```

- visibility: `public`
- line: `11`

### `wtoffline_report_visible_contact`

```das
def public wtoffline_report_visible_contact(observer, target : EntityId; army : int; observed : float3)
```

- visibility: `public`
- line: `24`

## `client/game.vromfs.bin::game/es/offline_tactical_ping_look.das`

### `wtoffline_tactical_look_start_es`

```das
def wtoffline_tactical_look_start_es(evt : Event; eid : EntityId; wtoffline_event__kind : string; wtoffline_event__part : string; var wtoffline_event__participants : int&; var wtoffline_event__offender : EntityId&; var wtoffline_event__victim : EntityId&; var wtoffline_event__ttl : float&)
```

- visibility: `internal`
- line: `112`

### `wtoffline_tactical_look_update_es`

```das
def wtoffline_tactical_look_update_es(act : UpdateStageInfoAct; eid aka requestEid : EntityId; wtoffline_event__kind : string; wtoffline_event__part : string; var wtoffline_event__participants : int&; wtoffline_event__offender : EntityId; wtoffline_event__victim : EntityId; var wtoffline_event__ttl : float&)
```

- visibility: `internal`
- line: `164`

### `wtoffline_tactical_route_look_es`

```das
def wtoffline_tactical_route_look_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName, unit__className : string; wtoffline_ai__enabled, wtoffline_ai__antiAir, wtoffline_ai__servicing : bool; wtoffline_ai__routeGoal : int; wtoffline_ai__routeDistance : float; wtoffline_ai__routeWaypoint : float3; ground_ai__driveState : int; ground_ai__repairUntil : float; wtoffline_ai__leftTrackBroken, wtoffline_ai__rightTrackBroken : bool; wtoffline_ai__target : EntityId; wtoffline_ai__alertTime : float; wtoffline_ai__airTarget, ground_ai__candidate : EntityId; ground_ai__lastSeen : float; ground_ai__aimCommand : int; ground_clear__until : float = 0.0)
```

- visibility: `internal`
- line: `269`

## `client/game.vromfs.bin::game/es/offline_tactical_squad_input.das`

### `wtoffline_tactical_squad_input_es`

```das
def wtoffline_tactical_squad_input_es(evt : EventOnKeyDown)
```

- visibility: `internal`
- line: `13`

## `client/game.vromfs.bin::game/es/offline_wreck_retention.das`

### `wtoffline_keep_native_wreck_es`

```das
def wtoffline_keep_native_wreck_es(evt : Event; unit__missionName : string; var unit__shouldKeepDeadUnit : bool&; var unit__reCreateOnRespawn : bool&)
```

- visibility: `internal`
- line: `17`

## `client/game.vromfs.bin::game/es/offline_zbd100_wreck.das`

### `wtoffline_zbd100_wreck_es`

```das
def wtoffline_zbd100_wreck_es(evt : EventUnitBecameDead; var unit__ref : UnitRef&; unit__className : string)
```

- visibility: `internal`
- line: `10`

## `client/game.vromfs.bin::game/es/unit_spawn_and_route.das`

### `wtoffline_pass_motion_es`

```das
def wtoffline_pass_motion_es(act : UpdateStageInfoAct; var pass__localSpeed : float&; var pass__localUnit : EntityId&; var pass__repairTarget : EntityId&; var pass__repairHold : float&)
```

- visibility: `internal`
- line: `84`

### `wtoffline_pass_repair_complete_es`

```das
def wtoffline_pass_repair_complete_es(evt : EventRepairSystemOnStopRepair; eid : EntityId; unit__ref : UnitRef)
```

- visibility: `internal`
- line: `97`

### `wtoffline_pass_extinguish_es`

```das
def wtoffline_pass_extinguish_es(evt : EventExtinguishSystemStopBurnWithExtinguisher; eid : EntityId)
```

- visibility: `internal`
- line: `114`

### `wtoffline_pass_fire_complete_es`

```das
def wtoffline_pass_fire_complete_es(evt : EventExtinguishSystemNotifyExtinghuished; eid : EntityId)
```

- visibility: `internal`
- line: `121`

### `wtoffline_ground_clear_es`

```das
def wtoffline_ground_clear_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string; wtoffline_ai__target : EntityId; ground_ai__candidate : EntityId = INVALID_ENTITY_ID; wtoffline_ai__airTarget : EntityId = INVALID_ENTITY_ID; wtoffline_ai__alertTime : float = 0.0; wtoffline_ai__servicing : bool = false; ground_clear__point, ground_clear__direction : float3; var ground_clear__until, ground_clear__nextShot : float&; var ground_clear__rounds : int&)
```

- visibility: `internal`
- line: `140`

### `wtoffline_player_scout`

```das
def wtoffline_player_scout(duration : float)
```

- visibility: `internal`
- line: `573`

### `wtoffline_scout_marker_es`

```das
def wtoffline_scout_marker_es(evt : Event; eid : EntityId; wtoffline_scout_marker__targetRaw : int; wtoffline_scout_marker__duration : float)
```

- visibility: `internal`
- line: `618`

### `wtoffline_player_actor`

```das
def wtoffline_player_actor(name : string) : bool
```

- visibility: `internal`
- line: `655`

### `wtoffline_bomb_count`

```das
def wtoffline_bomb_count(unit : Unit const?) : int
```

- visibility: `internal`
- line: `659`

### `wtoffline_combat_unit`

```das
def wtoffline_combat_unit(className : string; name : string; unit : Unit const?; team : int) : bool
```

- visibility: `internal`
- line: `667`

### `wtoffline_start_teams_es`

```das
def wtoffline_start_teams_es(evt : Event; ground_spawn__managed : bool = false; wtoffline_start_teams__grouped : bool; wtoffline_start_teams__airRadarHeight : bool; wtoffline_start_teams__individualCount : int; var wtoffline_start_teams__done : bool&)
```

- visibility: `internal`
- line: `778`

### `wtoffline_respawn_request_es`

```das
def wtoffline_respawn_request_es(evt : Event; eid aka requestEid : EntityId; wtoffline_request__unit : string; wtoffline_request__spawnToken : string; wtoffline_request__weapon : string; wtoffline_request__kind : string; wtoffline_request__target : string; wtoffline_request__mods : string; wtoffline_request__payload : string; wtoffline_request__bullets0 : string; wtoffline_request__bullets1 : string; wtoffline_request__bullets2 : string; wtoffline_request__bullets3 : string; wtoffline_request__count0 : int; wtoffline_request__count1 : int; wtoffline_request__count2 : int; wtoffline_request__count3 : int; wtoffline_request__initial : bool; var wtoffline_request__previousEid : EntityId&; var wtoffline_request__readyEid : EntityId&; var wtoffline_request__pending : float&; var wtoffline_request__done : bool&)
```

- visibility: `internal`
- line: `838`

### `wtoffline_place_initialized_replacement_es`

```das
def wtoffline_place_initialized_replacement_es(evt : Event; eid : EntityId; unit__missionName : string; unit__className : string; unit__ref : UnitRef; active : bool const?)
```

- visibility: `internal`
- line: `1107`

### `wtoffline_apply_bomb_fuse_type`

```das
def wtoffline_apply_bomb_fuse_type(unit : Unit const?; assault : bool)
```

- visibility: `internal`
- line: `1159`

### `wtoffline_finish_respawn_es`

```das
def wtoffline_finish_respawn_es(act : UpdateStageInfoAct; var ground_spawn__holding : bool&; wtoffline_request__unit : string; wtoffline_request__spawnToken : string; wtoffline_request__target : string; wtoffline_request__payload : string; wtoffline_request__readyEid : EntityId; wtoffline_request__airControl : bool; wtoffline_request__carrierRequired : bool; wtoffline_request__carrierActor : string; wtoffline_request__initial : bool; var wtoffline_request__pending : float&; var wtoffline_request__controlWindow : float&)
```

- visibility: `internal`
- line: `1185`

### `wtoffline_begin_heli_departure`

```das
def wtoffline_begin_heli_departure(actor : string; target : string) : bool
```

- visibility: `internal`
- line: `1342`

### `wtoffline_heli_departure_clear`

```das
def wtoffline_heli_departure_clear(position : float3; clearance : float = 30.0) : bool
```

- visibility: `internal`
- line: `1373`

### `wtoffline_finish_bot_respawn_es`

```das
def wtoffline_finish_bot_respawn_es(act : UpdateStageInfoAct; var ground_spawn__holding : bool&; wtoffline_bot__actor : string; wtoffline_bot__unit : string; wtoffline_bot__target : string; wtoffline_bot__flightPayload : string; wtoffline_bot__combatSafety : bool; wtoffline_bot__groundAttack : bool; var wtoffline_bot__readyEid : EntityId&; var wtoffline_bot__pending : float&)
```

- visibility: `internal`
- line: `1383`

### `wtoffline_nuclear_objective_es`

```das
def wtoffline_nuclear_objective_es(act : UpdateStageInfoAct; eid : EntityId; nuclear_sortie__plane : EntityId; var nuclear_sortie__poll, nuclear_sortie__report : float&; var nuclear_sortie__initialAmmo, nuclear_sortie__orders : int&; var nuclear_sortie__routeStarted : bool&)
```

- visibility: `internal`
- line: `1512`

### `wtoffline_bot_change_unit_es`

```das
def wtoffline_bot_change_unit_es(evt : Event; wtoffline_bot__actor : string; wtoffline_bot__target : string; wtoffline_bot__payload : string; wtoffline_bot__unit : string; var wtoffline_bot__pending : float&; var wtoffline_bot__done : bool&)
```

- visibility: `internal`
- line: `1583`

### `wtoffline_bleed_team_tickets_es`

```das
def wtoffline_bleed_team_tickets_es(evt : Event; eid : EntityId; wtoffline_tickets__team : int; wtoffline_tickets__amount : int; wtoffline_tickets__percent : bool; wtoffline_tickets__valueVar : string; wtoffline_tickets__allowBuilder : bool)
```

- visibility: `internal`
- line: `1653`

### `wtoffline_end_matched_battle_es`

```das
def wtoffline_end_matched_battle_es(evt : Event; wtoffline_end__won : bool; wtoffline_end__debriefingDelay : int)
```

- visibility: `internal`
- line: `1674`

### `wtoffline_ai_retaliation_es`

```das
def wtoffline_ai_retaliation_es(evt : EventUnitDamage; eid : EntityId; wtoffline_ai__enabled : bool; var wtoffline_ai__attacker : EntityId&; var wtoffline_ai__alertTime : float&; var wtoffline_ai__think : float&)
```

- visibility: `internal`
- line: `1682`

### `wtoffline_ai_service_es`

```das
def wtoffline_ai_service_es(act : UpdateStageInfoAct; eid : EntityId; unit__missionName : string; task_speed__ordinary : bool; task_speed__gearing : float2; var unit__ref : UnitRef&; wtoffline_ai__enabled : bool; var wtoffline_ai__serviceThink : float&; var wtoffline_ai__servicing : bool&; var wtoffline_ai__repairAssisted : bool&; var wtoffline_ai__routeGoal : int&; var ground_ai__repairUntil : float&; var ground_ai__repairMoved : bool&; ground_ai__lastSeen : float; ground_ai__seenPosition : float3; wtoffline_ai__persona : int; wtoffline_ai__antiAir : bool; wtoffline_ai__leftTrackBroken : bool; wtoffline_ai__rightTrackBroken : bool; fire_damage__isBurn : bool; repair_system_remaining_repair_time : float; repair_system_delay_time_to_repair : float; repair_system_state : uint; repair_system_speed_multiplier : float; repair_system_repair_hp_multiplier : float; repair_system_parts_id : PartIdList; repair_system_parts_state : UInt32List; repair_system_parts_hp : Point4List)
```

- visibility: `internal`
- line: `1702`

### `wtoffline_ai_repair_complete_es`

```das
def wtoffline_ai_repair_complete_es(evt : EventRepairSystemOnStopRepair; eid : EntityId; wtoffline_ai__enabled : bool; var wtoffline_ai__leftTrackBroken : bool&; var wtoffline_ai__rightTrackBroken : bool&; var wtoffline_ai__repairAssisted : bool&)
```

- visibility: `internal`
- line: `1778`

### `wtoffline_configure_ai_es`

```das
def wtoffline_configure_ai_es(act : UpdateStageInfoAct; wtoffline_config__actor : string; wtoffline_config__persona : int; wtoffline_config__era : int; wtoffline_config__antiAir : bool; wtoffline_config__formationSlot : int; wtoffline_config__hideIndication : bool; var wtoffline_config__done : bool&)
```

- visibility: `internal`
- line: `1797`

### `wtoffline_ground_physics_applied_es`

```das
def wtoffline_ground_physics_applied_es(evt : Event; unit__missionName : string; setting__forcePlayerPhysics : bool)
```

- visibility: `internal`
- line: `1863`

### `wtoffline_capture_owner_es`

```das
def wtoffline_capture_owner_es(evt : EventZoneCaptured; wtoffline_map__capture0 : string; wtoffline_map__capture1 : string; wtoffline_map__capture2 : string; var wtoffline_map__owner0 : int&; var wtoffline_map__owner1 : int&; var wtoffline_map__owner2 : int&)
```

- visibility: `internal`
- line: `1945`

### `wtoffline_ground_wall`

```das
def wtoffline_ground_wall(low, high, direction : float3; distance, crushMass : float; clearing : Unit const? = null; now : float = 0.0) : bool
```

- visibility: `internal`
- line: `1997`

### `wtoffline_ground_corridor`

```das
def wtoffline_ground_corridor(start : float3; heading : float3; distance, halfWidth, crushMass : float; var finish : float3&; clearing : Unit const? = null; now : float = 0.0) : bool
```

- visibility: `internal`
- line: `2017`

### `wtoffline_ai_objective_es`

```das
def wtoffline_ai_objective_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; team : int; unit__missionName : string; task_speed__ordinary : bool; task_speed__gearing : float2; transform : float3x4; wtoffline_ai__enabled : bool; wtoffline_ai__antiAir : bool; wtoffline_ai__servicing : bool; wtoffline_ai__formationSlot : int; wtoffline_ai__tactic : string; ground_ai__driverReady : bool = false; ground_ai__lastSeen : float = -100.0; var wtoffline_ai__routeThink : float&; var wtoffline_ai__routeDistance : float&; var wtoffline_ai__stalled : float&; var wtoffline_ai__progressOrigin : float3&; var wtoffline_ai__progressTime : float&; var wtoffline_ai__routeGoal : int&; var wtoffline_ai__routeWaypoint : float3&)
```

- visibility: `internal`
- line: `3791`

### `wtoffline_ai_wall_guard_es`

```das
def wtoffline_ai_wall_guard_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; ground_ai__driverReady : bool = false; wtoffline_ai__enabled : bool; task_speed__ordinary : bool = false; wtoffline_ai__antiAir : bool = false; wtoffline_ai__servicing : bool; wtoffline_ai__formationSlot : int; wtoffline_ai__tactic : string; var wtoffline_ai__obstacleThink : float&; var wtoffline_ai__routeThink : float&; var wtoffline_ai__routeGoal : int&; var wtoffline_ai__fleeing : bool&)
```

- visibility: `internal`
- line: `4048`

### `wtoffline_ground_primary_barrel_aligned`

```das
def wtoffline_ground_primary_barrel_aligned(unit : Unit?; target : Unit?) : bool
```

- visibility: `internal`
- line: `4110`

### `wtoffline_ground_trace_rounds`

```das
def wtoffline_ground_trace_rounds(unit : Unit?; actor : string; target : EntityId; now, delta : float; fire : bool)
```

- visibility: `internal`
- line: `4163`

### `wtoffline_ground_weapon_can_fire`

```das
def wtoffline_ground_weapon_can_fire(unit, foe : Unit?) : bool
```

- visibility: `internal`
- line: `4184`

### `wtoffline_ground_observed_fire`

```das
def wtoffline_ground_observed_fire(unit : Unit?; actor : string; target : EntityId; detectionTime, candidateTime, now, delay, delta : float; closeCombat : bool; var command : int&)
```

- visibility: `internal`
- line: `4191`

### `wtoffline_ground_legacy_fire`

```das
def wtoffline_ground_legacy_fire(unit : Unit?; actor : string; target : EntityId; now, delta : float; var command : int&)
```

- visibility: `internal`
- line: `4212`

### `wtoffline_report_ground_contact`

```das
def wtoffline_report_ground_contact(observer, target : EntityId; army : int; point : float3; eye : float3 = float3(0.0); verifyVisibility : bool = false)
```

- visibility: `internal`
- line: `4227`

### `wtoffline_ai_perception_es`

```das
def wtoffline_ai_perception_es(act : UpdateStageInfoAct; var unit__ref : UnitRef&; unit__missionName : string; task_speed__ordinary : bool; task_speed__gearing : float2; transform : float3x4; team : int; wtoffline_ai__enabled : bool; wtoffline_ai__antiAir : bool; ground_ai__observerReady : bool = false; wtoffline_ai__persona : int; wtoffline_ai__era : int; wtoffline_ai__attacker : EntityId; wtoffline_ai__servicing : bool; var wtoffline_ai__fleeing : bool&; var wtoffline_ai__alertTime : float&; var wtoffline_ai__think : float&; var wtoffline_ai__diagnosed : bool&; var wtoffline_ai__airTarget : EntityId&; var wtoffline_ai__target : EntityId&; var ground_ai__aimCommand : int&)
```

- visibility: `internal`
- line: `4468`

### `wtoffline_observe_damage_source_es`

```das
def wtoffline_observe_damage_source_es(evt : EventOnMetaPartDamage; eid : EntityId; unit__missionName : string; unit__ref : UnitRef; var wtoffline_life__airImpactOffender : EntityId&; var wtoffline_life__airImpactTime : float&; var wtoffline_life__airFatalOffender : EntityId&; var wtoffline_life__airReadyTime : float&; wtoffline_life__airReadyWindow : float)
```

- visibility: `internal`
- line: `4666`

### `wtoffline_store_projectile_metadata`

```das
def wtoffline_store_projectile_metadata(offender : OffenderData const?; contextUnit : Unit const?; var owner : EntityId&; var action : das_string&; var name : das_string&)
```

- visibility: `internal`
- line: `4718`

### `wtoffline_capture_native_death_projectile`

```das
def wtoffline_capture_native_death_projectile(unit : Unit const?; expectedOwner : EntityId; var owner : EntityId&; var action : das_string&; var name : das_string&; var fatal : bool&)
```

- visibility: `internal`
- line: `4735`

### `wtoffline_observe_unit_damage_es`

```das
def wtoffline_observe_unit_damage_es(evt : EventUnitDamage; eid : EntityId; unit__ref : UnitRef; unit__missionName : string; unit__className : string; team : int; wtoffline_life__burnOffender : EntityId; wtoffline_life__burning : bool; wtoffline_life__fatalOffender : EntityId; var wtoffline_life__pilotFatalOffender : EntityId&; var wtoffline_life__projectileOwner : EntityId&; var wtoffline_life__projectileAction : das_string&; var wtoffline_life__projectileName : das_string&; var wtoffline_life__projectileFatal : bool&; var wtoffline_life__alive : bool&; var wtoffline_life__bombs : int&; var wtoffline_life__pos : float3&; wtoffline_life__observed : bool)
```

- visibility: `internal`
- line: `4757`

### `wtoffline_observe_part_effect_es`

```das
def wtoffline_observe_part_effect_es(evt : CmdApplyPartDamageEffect; eid : EntityId; unit__ref : UnitRef; unit__missionName : string; wtoffline_life__alive : bool)
```

- visibility: `internal`
- line: `4843`

### `wtoffline_begin_burn_credit_es`

```das
def wtoffline_begin_burn_credit_es(evt : EventFireSystemStartBurning; unit__missionName : string; var wtoffline_life__burnOffender : EntityId&; var wtoffline_life__burning : bool&)
```

- visibility: `internal`
- line: `4858`

### `wtoffline_end_burn_credit_es`

```das
def wtoffline_end_burn_credit_es(evt : EventOnStopBurn; unit__ref : UnitRef; var wtoffline_life__burnOffender : EntityId&; var wtoffline_life__burning : bool&)
```

- visibility: `internal`
- line: `4868`

### `wtoffline_ai_track_damage_es`

```das
def wtoffline_ai_track_damage_es(evt : EventUnitDamage; eid : EntityId; var unit__ref : UnitRef&; wtoffline_ai__enabled : bool; var wtoffline_ai__leftTrackBroken : bool&; var wtoffline_ai__rightTrackBroken : bool&)
```

- visibility: `internal`
- line: `4877`

### `wtoffline_fatal_ammo_fire_es`

```das
def wtoffline_fatal_ammo_fire_es(evt : EventAmmoStowageDoFatalFire; eid : EntityId; unit__missionName : string; var wtoffline_life__fatalOffender : EntityId&; unit__ref : UnitRef; wtoffline_life__alive : bool; var wtoffline_life__projectileOwner : EntityId&; var wtoffline_life__projectileAction : das_string&; var wtoffline_life__projectileName : das_string&; var wtoffline_life__projectileFatal : bool&)
```

- visibility: `internal`
- line: `4896`

### `wtoffline_fatal_ammo_explosion_es`

```das
def wtoffline_fatal_ammo_explosion_es(evt : EventAmmoStowageDoFatalExplosion; eid : EntityId; unit__missionName : string; var wtoffline_life__fatalOffender : EntityId&; unit__ref : UnitRef; wtoffline_life__alive : bool; var wtoffline_life__projectileOwner : EntityId&; var wtoffline_life__projectileAction : das_string&; var wtoffline_life__projectileName : das_string&; var wtoffline_life__projectileFatal : bool&)
```

- visibility: `internal`
- line: `4917`

### `wtoffline_observe_native_death_owner_es`

```das
def wtoffline_observe_native_death_owner_es(evt : EventOnUnitDead; eid : EntityId; unit__ref : UnitRef; unit__className : string; unit__missionName : string; team : int; wtoffline_life__alive : bool; wtoffline_life__observed : bool; var wtoffline_life__fatalOffender : EntityId&; var wtoffline_life__projectileOwner : EntityId&; var wtoffline_life__projectileAction : das_string&; var wtoffline_life__projectileName : das_string&; var wtoffline_life__projectileFatal : bool&)
```

- visibility: `internal`
- line: `4941`

### `wtoffline_air_bomb_objective_es`

```das
def wtoffline_air_bomb_objective_es(act : UpdateStageInfoAct; unit__ref : UnitRef; unit__missionName : string; var wtoffline_objective__active : bool&; var wtoffline_objective__pos : float3&; var wtoffline_objective__poll : float&)
```

- visibility: `internal`
- line: `4978`

### `wtoffline_air_terrain_safety_es`

```das
def wtoffline_air_terrain_safety_es(act : UpdateStageInfoAct; unit__ref : UnitRef; unit__missionName : string; team : int; wtoffline_ai__airSafetyEnabled : bool; wtoffline_ai__groundAir : bool; var wtoffline_ai__casResume : bool&; wtoffline_ai__casWeapon : string; wtoffline_ai__airHelicopter : bool; wtoffline_ai__airAttackTarget : string; wtoffline_ai__airZoneBomber : bool; wtoffline_ai__airBombRunReady : bool; wtoffline_ai__airBombAltitude : float; wtoffline_ai__airBvr : bool; wtoffline_ai__airBvrAltitude : float; var wtoffline_ai__airBvrGround : float&; wtoffline_ai__airFlightTarget : string; var wtoffline_ai__airSafetyPoll : float&; var wtoffline_ai__airSafetyHeight : float&; var wtoffline_ai__airSafetyClearTime : float&; var wtoffline_ai__airAvoiding : bool&)
```

- visibility: `internal`
- line: `4996`

### `wtoffline_player_air_health_es`

```das
def wtoffline_player_air_health_es(act : UpdateStageInfoAct; unit__ref : UnitRef; unit__missionName : string; var wtoffline_life__airHealth : int&; var wtoffline_life__airHealthPoll : float&)
```

- visibility: `internal`
- line: `5131`

### `wtoffline_air_ammunition_es`

```das
def wtoffline_air_ammunition_es(act : UpdateStageInfoAct; unit__ref : UnitRef; unit__missionName : string; var wtoffline_life__nativeId : int&; var wtoffline_life__ammoPoll : float&; var wtoffline_life__ammoDiagnosed : bool&; var wtoffline_life__combatAmmo : int&; var wtoffline_life__airRocketAmmo : int&)
```

- visibility: `internal`
- line: `5158`

### `wtoffline_vehicle_life_es`

```das
def wtoffline_vehicle_life_es(act : UpdateStageInfoAct; eid : EntityId; unit__ref : UnitRef; unit__missionName : string; unit__className : string; var killerEid : EntityId&; var wtoffline_life__airImpactOffender : EntityId&; var wtoffline_life__airImpactTime : float&; var wtoffline_life__airDeathTime : float&; var wtoffline_life__airFatalOffender : EntityId&; var wtoffline_life__pilotFatalOffender : EntityId&; var wtoffline_life__airReadyTime : float&; var wtoffline_life__airReadyWindow : float&; var wtoffline_life__fatalOffender : EntityId&; var wtoffline_life__burnOffender : EntityId&; var wtoffline_life__burning : bool&; var wtoffline_life__projectileOwner : EntityId&; var wtoffline_life__projectileAction : das_string&; var wtoffline_life__projectileName : das_string&; var wtoffline_life__projectileFatal : bool&; var wtoffline_life__bombs : int&; var wtoffline_life__pos : float3&; team : int; var wtoffline_life__delayed : bool&; var wtoffline_life__readyToDie : bool&; var wtoffline_life__alive : bool&; var wtoffline_life__observed : bool&)
```

- visibility: `internal`
- line: `5186`

### `wtoffline_capture_credit_es`

```das
def wtoffline_capture_credit_es(evt : EventZoneCaptured)
```

- visibility: `internal`
- line: `5293`

### `wtoffline_expire_combat_record_es`

```das
def wtoffline_expire_combat_record_es(act : UpdateStageInfoAct; eid : EntityId; wtoffline_event__kind : string; wtoffline_event__offender, wtoffline_event__victim : EntityId; var wtoffline_event__ttl : float&)
```

- visibility: `internal`
- line: `5320`

### `wtoffline_capture_occupants_audit_es`

```das
def wtoffline_capture_occupants_audit_es(act : UpdateStageInfoAct; wtoffline_map__capture0 : string; wtoffline_map__capture1 : string; wtoffline_map__capture2 : string; var wtoffline_map__auditPoll : float&)
```

- visibility: `internal`
- line: `5341`

### `wtoffline_original_map_capture_es`

```das
def wtoffline_original_map_capture_es(evt : EventZoneCaptured; wtoffline_map__capture0 : string; wtoffline_map__capture1 : string; wtoffline_map__capture2 : string)
```

- visibility: `internal`
- line: `5375`

### `wtoffline_ec_capture_control_es`

```das
def wtoffline_ec_capture_control_es(evt : EventZoneCaptured)
```

- visibility: `internal`
- line: `5568`

## `client/game.vromfs.bin::game/infantry/ai/ai_combat_nodes.das`

### `wtoffline_soft_vehicle_class`

```das
def wtoffline_soft_vehicle_class(className : string) : bool
```

- visibility: `internal`
- line: `2787`

## `client/game.vromfs.bin::game/infantry/es/ammo_box_es.das`

### `wtoffline_first_ammo_holder_name`

```das
def private wtoffline_first_ammo_holder_name(gun__ammoHolders : Array) : string
```

- visibility: `private`
- line: `16`

### `wtoffline_ammo_box_resupply_medkit`

```das
def wtoffline_ammo_box_resupply_medkit(evt : CmdUseUsefulBox; eid : EntityId; var useful_box__successUse : bool&; var useful_box__requiredUseCount : int&)
```

- visibility: `internal`
- line: `24`

### `wtoffline_apply_reserve_cap`

```das
def private wtoffline_apply_reserve_cap(gunEid : EntityId)
```

- visibility: `private`
- line: `466`

## `client/game.vromfs.bin::game/infantry/es/item_box_es.das`

### `wtoffline_log_box_give_item`

```das
def wtoffline_log_box_give_item(evt : CmdUseUsefulBox; useful_box__giveItem : string)
```

- visibility: `internal`
- line: `9`

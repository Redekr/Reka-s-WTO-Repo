"""Persisted six-mode matchmaking; native missions remain responsible for combat."""
import math
import random
import dynamic_battle_ratings

COUNTRIES = ('country_usa', 'country_germany', 'country_ussr', 'country_britain',
             'country_japan', 'country_china', 'country_italy', 'country_france',
             'country_sweden', 'country_israel')
NAVAL_RANDOM_MODES = ('offline_fleet_arcade', 'offline_fleet_realistic')
MODES = {}
for group, kind, template, mission in (
    ('army', 'tank', 'tank_domination', 'WTOFFLINE_TankDomination'),
    ('aviation', 'air', 'air_skirmish', 'WTOFFLINE_AirSkirmish'),
    ('fleet', 'naval', 'naval_skirmish', 'WTOFFLINE_NavalSkirmish')):
    for difficulty in ('arcade', 'realistic'):
        key = f'offline_{group}_{difficulty}'
        MODES[key] = dict(id=key, group=group, kind=kind, difficulty=difficulty,
                         template=template, mission=mission, timeLimit=25,
                         maxLives=1 if group == 'aviation' and difficulty == 'realistic'
                         else 3 if group in ('army', 'fleet') and difficulty == 'arcade'
                         else 0)

for group, kind, source, mission, wing in (
    ('aviation', 'air', 'air_pve/ruhr_survive_arcade_pve', 'WTOFFLINE_AirDefense', 't1_player'),
    ('army', 'tank', 'tank_pve/battle_for_survival_8_players_pve', 'WTOFFLINE_GroundDefense', 'player_tank'),
):
    key = f'offline_{group}_defense'
    MODES[key] = dict(id=key, group=group, kind=kind, difficulty='arcade', cooperative=True,
                      template=f'gamedata/missions/pve_missions/{source}.blk', mission=mission,
                      playerWing=wing, timeLimit=45, maxLives=0)


def rating(unit, difficulty, group=None):
    # The original economicRankTankHistorical/ShipHistorical fields override
    # the difficulty-only rank; aircraft retain their Air BR in Air modes.
    specific = unit.get('battleRatingsByMode', {}).get(group, {})
    if difficulty in specific:
        return float(specific[difficulty])
    return float(unit.get('battleRatings', {}).get(difficulty, unit.get('battleRating', 1)))


def allowed_groups(mode):
    group = mode['group']
    if group == 'army':
        return {'army', 'aviation', 'helicopters'} if mode['difficulty'] == 'realistic' else {'army'}
    return {'aviation'} if group == 'aviation' else {'boats', 'ships', 'aviation'}


def primary_groups(mode):
    return {'army'} if mode['group'] == 'army' else {'aviation'} if mode['group'] == 'aviation' else {'boats', 'ships'}


def bot_vehicle_allowed(rules, unit):
    return rules.get('disableAiSpaa') is not True or unit.get('class') != 'exp_SPAA'


def rating_step(br):
    """Native ratings advance in thirds (10.0,10.3,10.7), not .3 arithmetic."""
    return max(0, int(round((br - 1.0) * 3)))


def step_rating(step):
    return round(1.0 + step / 3.0, 1)


def vehicle_rating(name, unit, difficulty, group=None, steps=0):
    """Use the current native base ranks for vehicles with selectable BR."""
    native = dynamic_battle_ratings.DATA.get(name)
    if native is None:
        return rating(unit, difficulty, group)
    base = native['baseSteps']
    mode_steps = base.get(group, {}).get(difficulty, base[difficulty])
    return step_rating(mode_steps + steps)


def is_free_naval_reserve(mode, unit, catalog):
    return (mode.get('id') in NAVAL_RANDOM_MODES
            and catalog.get(unit, {}).get('navalReserve') is True)


def naval_aircraft_allowed(mode, unit, catalog):
    if mode.get('id') not in NAVAL_RANDOM_MODES or catalog[unit].get('shopGroup') != 'aviation':
        return True
    difficulty = mode['difficulty']
    highest_ship_step = max((rating_step(vehicle_rating(name, catalog[name], difficulty, 'fleet'))
                             for name in mode['lineup'] if name in catalog
                             and catalog[name].get('shopGroup') in ('boats', 'ships')), default=-2)
    delta = mode.get(dynamic_battle_ratings.MATCH_KEY, {}).get(unit, 0)
    return rating_step(vehicle_rating(unit, catalog[unit], difficulty, 'fleet', delta)) <= highest_ship_step + 1


def make_match(profile, catalog, mode_id, selected, rng=None, *, room_groups=None):
    rng = rng or random.SystemRandom()
    if mode_id not in MODES:
        raise ValueError('请选择陆战、空战或海战的街机／历史模式')
    mode = dict(MODES[mode_id])
    # A startup-only immutable policy; each active battle stores its own copy.
    import mod_loader
    if 'battleMinutes' in mod_loader.ACTIVE_POLICY:
        mode['timeLimit'] = mod_loader.ACTIVE_POLICY['battleMinutes']
    country = catalog[selected]['country']
    allowed = allowed_groups(mode) if room_groups is None else room_groups
    lineup = [n for n in profile['crewGroups'].get(profile['group'], [])
              if n in profile['ownedUnits'] and n in catalog and catalog[n]['country'] == country
              and catalog[n].get('shopGroup') in allowed]
    if room_groups is not None and selected not in lineup:
        raise ValueError('当前载具未编入乘员组或房间没有开放该载具类型')
    if room_groups is None and (catalog[selected].get('shopGroup') not in primary_groups(mode) or selected not in lineup):
        # Ground RB can queue with a selected aircraft, but requires a ground crew vehicle.
        selected = next((n for n in lineup if catalog[n].get('shopGroup') in primary_groups(mode)), None)
    if selected is None:
        raise ValueError('当前国家的编组没有可用于所选模式的载具，请先编入对应载具')
    nuclear_escalation = (mode_id == 'offline_aviation_realistic'
                          and bool(profile.get('options', {}).get('nuclearEscalation', False)))
    if mode_id == 'offline_aviation_realistic' and not nuclear_escalation:
        # Normal air RB is one-life/one-aircraft. The offline Nuclear Escalation
        # event is lineup-based with unlimited respawns, so keep every owned air
        # crew in the lineup and let the player switch aircraft on respawn.
        lineup = [selected]
    nuclear_loaners = []
    if nuclear_escalation:
        # Original Nuclear Thunder event loaners: nt_a_6e_tram, nt_a_7e,
        # nt_f_4e, nt_b_52h, nt_a_10a_early (USA) and nt_mig_23mld, nt_su_24m,
        # nt_su_25t, nt_tu_95m (USSR). They are country-specific event vehicles
        # with native nuclear loadouts; make them available as borrowed lineup
        # aircraft without permanently owning them.
        nuclear_loaners = sorted(n for n, v in catalog.items()
                                 if n.startswith('nt_')
                                 and v.get('country') == country
                                 and v.get('shopGroup') in allowed)
        for n in nuclear_loaners:
            if n not in lineup:
                lineup.append(n)
    deltas = {name: dynamic_battle_ratings.selected_steps(profile, name) for name in lineup
              if name in dynamic_battle_ratings.DATA}
    if mode_id in NAVAL_RANDOM_MODES:
        naval_lineup = {**mode, 'lineup': lineup, dynamic_battle_ratings.MATCH_KEY: deltas}
        lineup = [name for name in lineup if naval_aircraft_allowed(naval_lineup, name, catalog)]
    mode[dynamic_battle_ratings.MATCH_KEY] = {name: deltas[name] for name in lineup if name in deltas}
    difficulty, group = mode['difficulty'], mode['group']
    brs = sorted((vehicle_rating(n, catalog[n], difficulty, group, deltas.get(n, 0))
                  for n in lineup), reverse=True)
    br = brs[0]
    # AB aircraft uses the top three aircraft, at most one BR step below the top aircraft.
    if mode_id == 'offline_aviation_arcade' and len(brs) >= 3 and brs[0] - brs[1] <= .6:
        average = brs[0] / 2 + (brs[1] + brs[2]) / 4
        br = max(brs[0] - .3, round(average * 3) / 3)
    br = round(br, 1)
    if mode.get('cooperative'):
        lower = step_rating(max(0, rating_step(br) - 3))
        mode.update(unit=selected, lineup=lineup, crewGroup=profile['group'], battleRating=br,
                    minBattleRating=lower, maxBattleRating=br, sessionEconomicRank=rating_step(br),
                    era='ww2' if br <= 7.7 else 'coldwar' if br <= 9.7 else 'modern',
                    countries={'1': list(COUNTRIES), '2': []}, civilWar=False)
        return mode
    options = profile.get('options', {})
    bot_ratings = [(v, vehicle_rating(n, v, difficulty, group)) for n, v in catalog.items()
                   if v.get('inShop') and not v.get('masterUnit') and v.get('shopGroup') in primary_groups(mode)
                   and bot_vehicle_allowed(options, v)]
    maximum = max(br, max((value for _, value in bot_ratings), default=br))
    step = rating_step(br)
    ceiling_steps = list(range(step, min(step + 3, rating_step(maximum)) + 1))
    # A reserve-only zero-width room cannot fill either team under the native
    # four-top-player cap. Pick a feasible real window instead of failing after
    # the fifth bot or silently waiving the top-rating limit.
    lower_countries = lambda top: {v['country'] for v, bot_br in bot_ratings
        if not v.get('slaveUnits')
        and step_rating(max(0, top - 3)) - .01 <= bot_br
        < step_rating(top) - .01}
    feasible = [top for top in ceiling_steps if len(lower_countries(top)) >= 2]
    if feasible:
        ceiling_steps = feasible
    ceiling_step = rng.choice(ceiling_steps or [step])
    ceiling = step_rating(ceiling_step)
    lower = step_rating(max(0, ceiling_step - 3))
    era = 'ww2' if br <= 7.7 else 'coldwar' if br <= 9.7 else 'modern'
    # The original nuclear escalation event is a modern-era air event.  Keeping
    # the WOP era modern also prevents the air-RB debut/runway-squad extras from
    # duplicating the imported event player squads.
    if nuclear_escalation:
        era = 'modern'
    civil = bool(options.get('allowCivilWar', False)) and rng.randrange(100) < options.get('civilWarChance', 15)
    available = {v['country'] for v, bot_br in bot_ratings if lower - .01 <= bot_br <= ceiling + .01}
    available.add(country)
    if options.get('randomFactions') or options.get('allowCivilWar'):
        shuffled = sorted(available - {country}); rng.shuffle(shuffled)
        ally = {country, *shuffled[:len(shuffled)//2]}
        enemy = available - ally
    else:
        left, right = ({'country_usa','country_britain','country_ussr','country_france'},
                       {'country_germany','country_japan','country_italy'}) if era == 'ww2' else (
                      ({'country_usa','country_britain','country_germany','country_france','country_italy'},
                       {'country_ussr','country_china'}) if era == 'coldwar' else
                      ({'country_usa'}, {'country_ussr','country_china'}))
        left, right = set(left) & available, set(right) & available
        for neutral in sorted(available - left - right):
            (left if rng.randrange(2) == 0 else right).add(neutral)
        ally, enemy = (left, right) if country in left else (right, left)
    if not enemy:
        # No nation may silently fight itself when the legal BR pool is sparse.
        raise ValueError('当前模式与权重范围内没有合法的对方阵营载具')
    teams = {'1': sorted(available if civil else ally), '2': sorted(available if civil else enemy)}
    mode.update(unit=selected, lineup=lineup, crewGroup=profile['group'], battleRating=br, minBattleRating=lower,
                maxBattleRating=ceiling, sessionEconomicRank=max(0,int(round((ceiling-1)*3))),
                era=era, civilWar=civil, countries=teams)
    offset = ceiling_step - step
    mode['matchmaking'] = {'playerRating': br, 'lower': lower, 'upper': ceiling,
        'relativeSteps': offset, 'position': ('full_downtier', 'partial_downtier', 'partial_uptier', 'full_uptier')[offset],
        'label': ('大班长', '班长', '壮丁', '大壮丁')[offset],
        'topRatingLimitPerTeam': 4, 'officialWindowProbabilitiesAvailable': False,
        'reference': 'https://wiki.warthunder.com/mechanics/matchmaking'}
    mode['nuclearEscalation'] = nuclear_escalation
    mode['nuclearLoaners'] = nuclear_loaners
    if nuclear_escalation:
        # The original Nuclear Escalation / Nuclear Thunder event is lineup-based
        # with unlimited respawns. Use 0 (unlimited) for AI/backup bookkeeping;
        # the air-RB one-life rule for the player is relaxed in can_spawn below.
        mode['maxLives'] = 0
    return mode


def is_nuclear_escalation(mode):
    return bool(mode and mode.get('nuclearEscalation'))


def is_nuclear_loaner(mode, unit):
    return bool(mode and mode.get('nuclearEscalation')
                and unit in mode.get('nuclearLoaners', ()))


def can_spawn(active, unit, catalog):
    mode = active.get('modeRules')
    if not mode:
        return True
    lives = [] if active.get('deploymentPending') else active.get('lives', [])
    if unit not in mode['lineup'] or unit not in catalog:
        return False
    if 'customSettings' in mode:
        limit = mode['customSettings']['maxRespawns']
        if limit == -1:
            return all(life['unit'] != unit for life in lives)
        return limit == -2 or len(lives) < limit
    if mode['id'] == 'offline_aviation_realistic':
        if mode.get('nuclearEscalation'):
            # Offline Nuclear Escalation imports the original TDM event, where
            # players and AI may respawn without a per-sortie life limit (the
            # online event is unlimited-respawn / lineup based). Unit membership
            # in the full air crew lineup was checked above, so every lineup
            # aircraft may be used again and again.
            return True
        return not lives and unit == mode['unit']
    if not naval_aircraft_allowed(mode, unit, catalog):
        return False
    if not is_free_naval_reserve(mode, unit, catalog) and any(life['unit'] == unit for life in lives):
        return False
    if mode['group'] == 'fleet':
        group = catalog[unit].get('shopGroup')
        same = sum((catalog[life['unit']].get('shopGroup') == 'aviation') == (group == 'aviation') for life in lives)
        return same < (2 if group == 'aviation' else 3)
    return not mode['maxLives'] or len(lives) < mode['maxLives']

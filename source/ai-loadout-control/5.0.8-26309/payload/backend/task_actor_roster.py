"""Ground RB lineup policy for ordinary single-human missions and their native AI actors."""
from functools import lru_cache
import random
import secrets
from pathlib import Path

import ground_player_ai as roster
from modes import bot_vehicle_allowed
from spawn_layouts import ground_stands, place_ground_bot
from squadrons import nickname_key


POLICY = "ground-roster-v1"


def applies(match):
    return bool(match and match.get("id") == "offline_army_realistic"
                and not match.get("eventId") and not match.get("cooperative"))


@lru_cache(maxsize=1)
def config():
    return roster.load_config()


def assign_stand(bot, index, match):
    world = match.get("map")
    if not world:
        return
    available = list(ground_stands(world, bot["army"]))
    if index >= len(available):
        raise ValueError("Map has insufficient same-team bot stands")
    place_ground_bot(bot, available[index])


def opening_radio_time(battle_seed, bot_id):
    rng = random.Random(roster.event_seed(battle_seed, bot_id, "opening-radio"))
    return rng.randint(3, 18) if rng.randrange(100) < 5 else None


def plan(profile, catalog, count, match, name_pool, make_identity):
    count = profile.get("options", {}).get("botCount", 15) if count is None else count
    if type(count) is not int or not 0 <= count <= 63:
        raise ValueError("Invalid bot count")
    if match.get('disableAiSpaa'):
        catalog = {name: unit for name, unit in catalog.items() if bot_vehicle_allowed(match, unit)}
    planner = roster.Planner(catalog=catalog, config=config())
    seed = match.setdefault("groundPlayerAISeed", secrets.randbits(63))
    rng = random.Random(seed)
    names = rng.sample([n for n in name_pool if nickname_key(n) != nickname_key(profile.get("name", ""))], count)
    enemy = (count + 1) // 2
    teams = []
    for side, army, members in (("enemy", 2, names[:enemy]), ("ally", 1, names[enemy:])):
        lower, upper = match["minBattleRating"], match["maxBattleRating"]
        countries = match["countries"][str(army)]
        candidates = sorted({(unit["country"], roster.mode_rating(unit)) for name, unit in catalog.items()
                             if unit.get("country") in countries and unit.get("shopGroup") == "army"
                             and planner.source(name) and lower - .01 <= roster.mode_rating(unit) <= upper + .01})
        rng.shuffle(candidates)
        players = []
        top_count = int(army == 1 and abs(match.get("battleRating", 0) - upper) < .01)
        # A custom room can expose a wider BR interval (host BR +/- 3) than
        # the planner's matchmaking spread.  Candidate vehicles are chosen from
        # the whole interval, so clamp the lower bound to the target's legal
        # spread before asking the planner; otherwise it raises
        # "Invalid room BR interval" and the whole custom battle fails.
        spread = float(planner.config.get("matchmakingMaxSpread", 1.0))
        for index, name in enumerate(members):
            bot = make_identity(name)
            bot_seed = roster.event_seed(seed, side, bot["id"])
            for country, target in candidates:
                if 'customSettings' not in match and top_count >= 4 and abs(target - upper) < .01:
                    continue
                try:
                    minimum = max(lower, target - spread)
                    selected = planner.plan(country=country, target_br=target, seed=bot_seed,
                                            minimum_br=minimum)
                    break
                except (roster.Unavailable, ValueError):
                    continue
            else:
                raise ValueError(f"No feasible same-team Ground RB lineup for {side} at {lower}–{upper}")
            first = selected["firstUnit"]
            role = selected["roles"][first]
            if catalog[first].get("shopGroup") != "army":
                raise ValueError("The initial mission actor requires a ground vehicle")
            selected.pop("controllerStatus", None)
            bot.update(name=name, actor=f"{side}_{index}", army=army, squadId=-1, unit=first,
                       usedUnits=[first], lifeIndex=0, country=selected["country"],
                       lineup=selected["lineup"], persona=selected["persona"], era=selected["era"],
                       level=selected["level"], title=selected["title"], operationLevel=selected["operationLevel"],
                       skill={"basic": 1, "standard": 2, "skilled": 3}[selected["operationLevel"]],
                       antiAir=role == "antiair", trait="none", tactic="capture", routeIndex=index % 3,
                       openingRadioAt=opening_radio_time(seed, bot["id"]), taskRoster=selected)
            assign_stand(bot, index, match)
            players.append(bot)
            top_count += int(abs(selected["targetBR"] - upper) < .01)
            candidates = candidates[1:] + candidates[:1]
        teams.append(dict(name=side, army=army, count=len(players), vehicle=profile["selectedUnit"],
                          skill=2, players=players))
    return dict(interfaceVersion=1, provider="native-ai-v1", rosterPolicy=POLICY, seed=seed, teams=teams)


def _controller_sortie_document():
    from ai_loadout_compat import weights_document
    return weights_document()


def controller_air_settings(match, bot):
    """Return the controller air-sortie settings for this bot/side."""
    settings = match.get("customSettings")
    mode = "custom" if isinstance(settings, dict) else (
        "arcade" if match.get("difficulty") == "arcade" else "realistic")
    section = (_controller_sortie_document().get(mode) or {}).get("army") or {}
    side = {1: "ally", 2: "enemy"}.get(bot.get("army"))
    entry = ((section.get("airSortie") or {}).get(side) or {})
    def percent(name):
        value = entry.get(name)
        if value is None:
            return None
        try:
            return max(0.0, min(100.0, float(value)))
        except (TypeError, ValueError):
            return None
    return {"chance": percent("chance"), "transition": percent("transition"),
            "ignoreReserve": bool(entry.get("ignoreReserve")),
            "strict": bool(entry.get("strict"))}


def controller_air_chance(match, bot, key="chance"):
    """Return the controller air-sortie percent, or None for native behavior."""
    settings = controller_air_settings(match, bot)
    return settings.get(key)


def roll(bot, life_index, kind):
    seed = roster.event_seed(bot["taskRoster"]["seed"], bot["id"], life_index, kind)
    return random.Random(seed).random() * 100.0


def choose_sortie(bot, ground, air, next_life, proposal, pending, *, match=None):
    life = next_life - 1
    categories = bot["taskRoster"]["aviationCategories"]
    weights = config()["airCategoryWeights"][bot["era"]]
    eligible = [item for item in air if weights.get(categories.get(item["unit"]), 0) > 0]
    reason = "living_proposal" if proposal else "planned_leave" if pending else "natural_death"
    decision = {"fromLife": life, "source": reason}
    if pending and not proposal:
        selected = next((item for item in eligible if item["unit"] == pending["unit"]
                         and item["weapon"] == pending["weapon"]), None)
        if selected:
            return {**selected, "taskSortieDecision": decision}
        decision["fallback"] = "planned_sortie_unavailable"
    settings = controller_air_settings(match or bot.get("_match") or {}, bot)
    prefer_air = bool(eligible)
    if eligible and not proposal and not pending:
        configured = settings.get("chance")
        chance = (configured if configured is not None
                  else config()["lifecycle"]["deathAirProbability"][bot["era"]] * 100)
        if settings.get("strict") and chance <= 0.0 and not pending:
            prefer_air = False
            decision["strictBlocked"] = True
        else:
            draw = roll(bot, life, "death_air")
            try:
                log = Path(__file__).resolve().parents[1] / "data" / "custom-battle-debug.log"
                with log.open("a", encoding="utf-8") as handle:
                    handle.write(f"{__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')} AI sortie "
                                 f"bot={bot.get('id')} era={bot.get('era')} chance={chance} draw={round(draw, 1)}"
                                 f" source={reason} ignoreReserve={settings.get('ignoreReserve')} strict={settings.get('strict')}\n")
            except OSError:
                pass
            decision.update(deathAirChancePercent=chance, deathAirRoll=draw)
            prefer_air = draw < chance
    elif not proposal and not pending:
        decision["fallback"] = "only_ground_available" if ground else "no_sortie"
    if prefer_air:
        present = {categories[item["unit"]] for item in eligible}
        rng = random.Random(roster.event_seed(bot["taskRoster"]["seed"], bot["id"], life, reason, "air_category"))
        category = roster.weighted(rng, [(key, weight) for key, weight in weights.items() if key in present])
        decision["airCategory"] = category
        selected = next(item for item in eligible if categories[item["unit"]] == category)
        return {**selected, "taskSortieDecision": decision}
    if ground and not proposal:
        return {**ground[0], "taskSortieDecision": decision}
    return None

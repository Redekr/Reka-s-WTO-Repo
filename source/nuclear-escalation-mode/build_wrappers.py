"""Build offline mission wrappers that reuse the original Nuclear Escalation TDM missions.

The wrapper keeps its own WOP-style player/enemy/ally actor templates and imports
the original TDM content (units/triggers/objectives/areas).  The WOP air battle
launcher supplies the standard player/AI/deployment flow.
"""
from __future__ import annotations

import re
import os
from pathlib import Path

GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuclear-escalation-mode"
MIS_SRC = ROOT / "src" / "mis"
OUT = Path(os.environ.get("WOP_WRAPPER_OUT", str(GAME / "data" / "missions")))
AIR_SKIRMISH = GAME / "data" / "missions" / "air_skirmish.blk"

TDM_MAPS = {
    # Kamchatka (localized 焚风山谷): WOP's t1/player air spawn is on the side
    # where the non-mirror TDM mission places t2 enemy airfields/SAM/SPAA
    # (t2_airfield_main, t2_long_sam_site_01, t2_spaa_*).  The mirror TDM task
    # swaps t1/t2 placements, putting friendly airfields/AA on the WOP t1 side.
    "kamchatka": "air_kamchatka_mirror_nuclear_escalation_tdm.blk",
    # South Eastern City: WOP t1 spawn already matches the non-mirror t1 side
    # (WOP -48989,-14098 vs TDM t1_airfield_main -46987,-14205); keep non-mirror.
    "south_eastern_city": "air_south_eastern_city_nuclear_escalation_tdm.blk",
    # Archipelago is not in the current offline air map pool; no WOP mode-world
    # exists yet, so leave its orientation unchanged until it is wired up.
    "archipelago": "air_archipelago_nuclear_escalation_tdm.blk",
}


def find_block(text: str, name: str, *, top_level: bool = False):
    """Find a BLK block by name, supporting quoted or bare top-level names."""
    pos = 0
    while True:
        if top_level:
            pat = re.compile(r'(?m)^\s*"?' + re.escape(name) + r'"?\s*\{')
        else:
            pat = re.compile(r'(?m)^\s*"?' + re.escape(name) + r'"?\s*\{')
        m = pat.search(text, pos)
        if not m:
            return None
        start = m.start()
        brace = text.find("{", m.start())
        depth = 0
        j = brace
        while j < len(text):
            ch = text[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        return start, j + 1, text[start:j + 1]


def block_text(text: str, name: str):
    if name == "mission_settings":
        found = find_block(text, name, top_level=True)
    elif name == "objLayers":
        found = find_block(text, name, top_level=True)
    else:
        found = find_block(text, name)
    if not found:
        raise ValueError("block not found: " + name)
    return found[2]


def top_level_body(text: str, name: str):
    raw = block_text(text, name)
    brace = raw.find("{")
    return raw[brace + 1:raw.rfind("}")]


def replace_subblock(text: str, name: str, replacement: str) -> str:
    found = find_block(text, name)
    if not found:
        raise ValueError("subblock not found: " + name)
    start, end, _ = found
    return text[:start] + replacement + text[end:]


def main():
    tdm_texts = {key: (MIS_SRC / fn).read_text("utf-8") for key, fn in TDM_MAPS.items()}
    air = AIR_SKIRMISH.read_text("utf-8-sig")
    actors = block_text(air, "units")
    triggers_raw = block_text(air, "triggers")
    battle_start = block_text(triggers_raw, "battle_start")

    OUT.mkdir(parents=True, exist_ok=True)
    for key, fn in TDM_MAPS.items():
        tdm = tdm_texts[key]
        ms = block_text(tdm, "mission_settings")
        # Keep the original TDM aircraft slots in the imported content, but use
        # the WOP player actor wing for the launch flow.  The original imported
        # player squads remain available to the event triggers.
        new_player = (
            '  "player" {\n'
            '    "army":i = 1\n'
            '    "wing":t = "player"\n'
            '  }\n'
        )
        new_team_b = (
            '  "player_teamB" {\n'
            '    "army":i = 2\n'
            '  }\n'
        )
        ms2 = replace_subblock(ms, "player", new_player)
        ms2 = replace_subblock(ms2, "player_teamB", new_team_b)
        # WOP's startNativeMission() reads mission.name and fails if the key is
        # absent; the original TDM mission doesn't carry one. Add a stable name
        # for the offline wrapper (battle.nut also has a defensive fallback).
        mission_match = re.search(r'"mission"\s*\{', ms2)
        if mission_match is None:
            raise ValueError("mission block not found for wrapper name")
        ms2 = ms2[:mission_match.end()] + f'\n    "name":t = "nuclear_escalation_{key}"' + ms2[mission_match.end():]
        # Native mission-level respawn setting. Custom rooms use -2 (unlimited), which
        # lets the native AI actor accept changeUnit past its second sortie; the
        # original TDM mission omits this key and defaults to a limited count.
        if '"maxRespawns"' not in ms2:
            ms2 = ms2[:mission_match.end()] + '\n    "maxRespawns":i = -2' + ms2[mission_match.end():]
        obj_layers = block_text(tdm, "objLayers")
        import_file = f"gamedata/missions/cta/planes/nuclear_escalation/{fn}"
        wrapper = f'''"mission_settings" {{
{ms2[ms2.find('{') + 1:ms2.rfind('}')].strip()}
}}
"imports" {{
  "import_record" {{
    "file":t = "{import_file}"
    "importAreas":b = true
    "importUnits":b = true
    "importTriggers":b = true
    "importMissionObjectives":b = true
    "importWayPoints":b = true
    "importDialogs":b = true
  }}
}}
"triggers" {{
  "isCategory":b = true
  "is_enabled":b = true
{battle_start.strip()}
}}
"mission_objectives" {{
}}
"variables" {{
}}
"dialogs" {{
}}
"airfields" {{
}}
"effects" {{
}}
{actors.strip()}
"areas" {{
}}
{obj_layers.strip()}
"wayPoints" {{
}}
'''
        out = OUT / f"nuclear_escalation_{key}.blk"
        out.write_text(wrapper, encoding="utf-8", newline="\n")
        print("WROTE", out, len(wrapper), "import", import_file)


if __name__ == "__main__":
    main()

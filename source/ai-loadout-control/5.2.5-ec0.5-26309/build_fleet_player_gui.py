"""Build the 5.0.11 player aircraft GUI delta using runtime Python -B.
Use --game-root PATH --loader PATH --base <5.0.10 gui.vromfs.bin> --out <new dir>.
Existing output files and game/loader assets are never overwritten.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = 'a80ae42533c6cf2831dcef73585b4950e382b092e3270785ec85ac7db33703e2'
ID = 'wop-fleet-player-gui'
VERSION = '1.0.0-26309'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected source anchor: ' + old)
    return text.replace(old, new)


def backups(text):
    return replace(text, '  return ratingStep(unit) <= highestShip + 1', '''  // Aircraft-only fleet lineups have no surface BR anchor. The backend
  // already restricted this lineup to the chosen country and owned crews.
  if (highestShip == -2 && mode?.navalPlayerAir == true)
    return mode.lineup.contains(unit)
  return ratingStep(unit) <= highestShip + 1''')


def queue(text):
    return replace(text, '    return lineup.reduce(@(br, n) max(br, localProfile.getUnitRating(n, mode.difficulty, mode.group)), 0.0)', '''    if (mode.group == "fleet" && lineup.len() == 0)
      return (profile?.crewGroups?[profile?.group ?? "army"] ?? [])
        .filter(@(n) n != "" && groupOf(n) == "aviation" && localProfile.isOwned(n))
        .reduce(@(br, n) max(br, localProfile.getUnitRating(n, mode.difficulty, "fleet")), 0.0)
    return lineup.reduce(@(br, n) max(br, localProfile.getUnitRating(n, mode.difficulty, mode.group)), 0.0)''')


def world(text):
    text = replace(text, 'local airSpawnAreas = {}', '''local airSpawnAreas = {}
local fleetParkingReady = false''')
    text = replace(text, 'function prepare(full, active) {', '''// Separate from surface berths, bot flight paths and Air RB AGL correction.
function navalPlayerTm(full, selected) {
  let blue = location(selected.blueSpawn)
  let center = full.areas.battle_center.tm[3]
  let direction = place(full.areas.battle_center.tm, blue, center)[0]
  let start = Point3(blue.x - direction.x * 1500.0, 1300.0, blue.z - direction.z * 1500.0)
  return place(full.areas.battle_center.tm, start, center)
}

function prepare(full, active) {
  fleetParkingReady = false''')
    text = replace(text, '  foreach (kind, nativePoints in selected?.playerNativeSpawnPoints ?? {}) {', '''  let fleetAir = active.modeRules.group == "fleet" && active.modeRules?.navalPlayerAir == true
  foreach (kind, nativePoints in selected?.playerNativeSpawnPoints ?? {}) {
    // These are reference surface coordinates, not aircraft spawn areas.
    if (fleetAir && kind == "aviation")
      continue''')
    text = replace(text, '''  if (!addParkingAlias(full, original, "player_airfield_spawn", field))
    addSpawnAlias(full, "player_airfield_spawn", field?.tm ?? airTm, 2.0)''', '''  let hasParking = addParkingAlias(full, original, "player_airfield_spawn", field)
  fleetParkingReady = fleetAir && hasParking
  if (!hasParking && !fleetAir)
    addSpawnAlias(full, "player_airfield_spawn", field?.tm ?? airTm, 2.0)''')
    text = replace(text, '''    tm[3] = airTm != null ? location(airTm) : Point3(blue.x, blue.y + 1500.0, blue.z - 1500.0)
    alias.tm = tm''', '''    tm[3] = airTm != null ? location(airTm) : Point3(blue.x, blue.y + 1500.0, blue.z - 1500.0)
    alias.tm = fleetAir ? navalPlayerTm(full, selected) : tm
    if (fleetAir) {
      airSpawnAreas.player_air_spawn <- {target = "player_air_spawn", position = alias.tm[3]}
      log($"WTOFFLINE fleet player air spawn team={nativeTeam} position={alias.tm[3]} parking={hasParking}")
    }''')
    text = replace(text, '''      if (active.modeRules.group == "aviation") {
        // Native multiplayer''', '''      if (fleetAir && position.y < 100.0)
        continue
      if (active.modeRules.group == "aviation" || fleetAir) {
        // Native multiplayer''')
    return replace(text, 'return {prepareNavalFlight, resolveNeRunway,', 'return {hasFleetParking = @() fleetParkingReady, navalPlayerTm, prepareNavalFlight, resolveNeRunway,')


def mission(text):
    return replace(text, '  full.units.addBlock(player.kind).setFrom(player.data)', '''  let fleetPilot = mode.group == "fleet" && mode?.navalPlayerAir == true && mode?.map != null
    && require("%scripts/offline/profile.nut").getUnitGroup(player.data.unit_class) == "aviation"
  let localActor = full.units.addBlock(fleetPilot ? "armada" : player.kind)
  localActor.setFrom(player.data)
  if (fleetPilot) {
    // Keep player.data.tm on the water: player_spawn below is a ship fallback.
    localActor.tm = require("%scripts/offline/worldbuilder.nut").navalPlayerTm(full, mode.map)
    localActor.dontOverrideHeight = true
    let pilot = localActor.props.addBlock("plane")
    pilot.wing_formation = "Diamond"
    pilot.row_distances = 3.0
    pilot.col_distances = 3.0
    pilot.super_formation = "Diamond"
    pilot.super_row_distances = 1.5
    pilot.super_col_distances = 1.5
    pilot.ai_skill = "NORMAL"
    pilot.task = "FLY_WAYPOINT"
    log($"WTOFFLINE naval player armada unit={localActor.unit_class} position={localActor.tm[3]}")
  }''')


def battle(text):
    return replace(text, '''    if (unit.isAir() && spawnName.contains("airfield"))
      return "player_airfield_spawn"''', '''    if (unit.isAir() && spawnName.contains("airfield")) {
      if (active.modeRules.group == "fleet" && active.modeRules?.navalPlayerAir == true
          && !worldBuilder.hasFleetParking())
        return "player_air_spawn"
      return "player_airfield_spawn"
    }''')


TRANSFORMS = {'scripts/offline/backups.nut': backups,
              'scripts/mainmenu/instantactionhandler.nut': queue,
              'scripts/offline/worldbuilder.nut': world,
              'scripts/offline/missionbuilder.nut': mission,
              'scripts/offline/battle.nut': battle}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-root', type=Path, required=True)
    parser.add_argument('--loader', type=Path, required=True)
    parser.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    parser.add_argument('--out', type=Path, default=ROOT)
    args = parser.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected paired 5.0.10 GUI ' + BASE)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    target = args.out / 'gui-fleet-player.vromfs.bin'
    patch = args.out / 'release-assets' / f'{ID}-{VERSION}.woppatch'
    patch.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or patch.exists():
        raise FileExistsError('Use a new --out directory')
    base = w.read_archive(args.base)
    members = dict(base.members)
    for key, transform in TRANSFORMS.items():
        members[key] = transform(members[key].decode('utf-8')).encode('utf-8')
    with tempfile.TemporaryDirectory() as td:
        archive = Path(td) / 'gui.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, archive, archive_name='gui')
        if w.read_archive(archive).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, archive, raw, patch_id=ID, name='Fleet player aircraft', version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != set(TRANSFORMS):
                raise ValueError('Unexpected member changes')
            manifest['createdUTC'] = '2026-12-22T00:00:00+00:00'
            with zipfile.ZipFile(patch, 'x') as out:
                for name in sorted(z.namelist()):
                    buf = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode() if name == 'manifest.json' else z.read(name)
                    out.writestr(zipfile.ZipInfo(name), buf, compress_type=zipfile.ZIP_DEFLATED)
        with target.open('xb') as f:
            f.write(archive.read_bytes())
    for p in (patch, target):
        print(p, hashlib.sha256(p.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

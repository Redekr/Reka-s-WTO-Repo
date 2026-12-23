"""Build the 5.0.9 naval bot GUI overlay from an unmodified 5.0.8 paired GUI.
Run with the WOP runtime Python, -B, and --game-root PATH --loader PATH.
No side effects in the game or PatchLoader tree. Existing outputs are refused.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ASSETS = Path(__file__).resolve().parent / 'release-assets'
BASE = '40e657546cbc09a3b79e9ad20c488cb03938ffed9526ca83ee49f8bda7a88e1a'
ID = 'wop-fleet-ai-air-gui'
VERSION = '1.0.0-26309'
WORLD = 'scripts/offline/worldbuilder.nut'
MISSION = 'scripts/offline/missionbuilder.nut'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected GUI preimage: ' + old)
    return text.replace(old, new)


def world(text):
    text = replace(text, 'function botSpawnTarget(bot, group) {', '''function botSpawnTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false))
    return $"bot_naval_air_{bot.actor}"''')
    text = replace(text, 'function botFlightTarget(bot, group) {', '''function botFlightTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false))
    return $"bot_naval_goal_{bot.actor}"''')
    return replace(text, 'function prepare(full, active) {', '''// Separate actor-specific airborne aliases. Never move the original berth:
// the same participant can return to a surface vessel on a later life.
function prepareNavalFlight(full, bot, index, berth) {
  let center = full.areas.battle_center.tm[3]
  let height = 1500.0 + (index % 8) * 90.0
  let origin = Point3(berth.x, height, berth.z)
  let objective = Point3(center.x, 1000.0, center.z)
  let spawn = full.areas.addNewBlock($"bot_naval_air_{bot.actor}")
  spawn.type = "Sphere"
  spawn.tm = place(full.areas.battle_center.tm, origin, objective)
  spawn.addBlock("props")
  let goal = full.areas.addNewBlock($"bot_naval_goal_{bot.actor}")
  goal.type = "Sphere"
  goal.tm = place(full.areas.battle_center.tm, objective, origin)
  goal.addBlock("props")
}

function prepare(full, active) {''').replace('return {resolveNeRunway, prepare,', 'return {prepareNavalFlight, resolveNeRunway, prepare,')


def mission(text):
    text = replace(text, '      spawnArea.addBlock("props")', '''      spawnArea.addBlock("props")
      if (mode.group == "fleet" && (bot?.navalAir ?? false))
        require("%scripts/offline/worldbuilder.nut").prepareNavalFlight(full, bot, index, tm[3])''')
    text = replace(text, '  let nuclear = role == "nuclear"', '''  let nuclear = role == "nuclear"
  let naval = group == "aviation" && (bot?.navalAir ?? false)''')
    text = replace(text, '  properties.targetAir = !nuclear && !(actions?.offlineCasBomber ?? false)', '  properties.targetAir = naval ? defense : (!nuclear && !(actions?.offlineCasBomber ?? false))')
    text = replace(text, '    if (group == "aviation" && bot?.airAi.fuelDifficulty == "arcade")', '    if (naval || (group == "aviation" && bot?.airAi.fuelDifficulty == "arcade"))')
    return replace(text, '  move.afterburner = group == "aviation"', '''  move.afterburner = group == "aviation"
  if (naval) {
    // Native visibility/target selection only. This squad is already built
    // by configure() for both armies, including the human on the allied side.
    let attack = actions.addNewBlock("unitAttackTarget")
    attack.object = bot.actor
    attack.target = bot.army == 1 ? "bot_air_targets_enemy" : "bot_air_targets_ally"
    attack.playerAttracted = false
    attack.resetObjectToFollow = true
    attack.targetDistMax = 40000.0
    log($"WTOFFLINE naval AI flight actor={bot.actor} unit={bot.unit} life={bot.lifeIndex} role={role} objective={flightTarget} targets={attack.target}")
  }''')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game-root', type=Path, required=True)
    ap.add_argument('--loader', type=Path, required=True)
    ap.add_argument('--base', type=Path, default=ASSETS / 'gui.vromfs.bin')
    ap.add_argument('--out', type=Path, default=ASSETS.parent)
    args = ap.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected paired 5.0.8 GUI ' + BASE)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    args.out.mkdir(exist_ok=True, parents=True)
    target = args.out / 'gui-fleet-ai.vromfs.bin'
    patch = args.out / 'release-assets' / f'{ID}-{VERSION}.woppatch'
    patch.parent.mkdir(exist_ok=True)
    if target.exists() or patch.exists():
        raise FileExistsError('Use a new --out directory')
    base = w.read_archive(args.base)
    members = dict(base.members)
    for key, transform in ((WORLD, world), (MISSION, mission)):
        members[key] = transform(members[key].decode('utf-8')).encode('utf-8')
    assert b'return {prepareNavalFlight,' in members[WORLD]
    with tempfile.TemporaryDirectory() as td:
        archive = Path(td) / 'gui.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, archive, archive_name='gui')
        if w.read_archive(archive).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, archive, raw, patch_id=ID, name='Fleet AI airborne sorties', version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            assert set(manifest['result']['changed']) == {WORLD, MISSION}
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

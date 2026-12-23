"""Reproduce 5.0.10 GUI overlay with WOP runtime Python -B, --game-root and --loader.
Use --base <5.0.9 gui.vromfs.bin> --out <new directory> after integration.
No installation or PatchLoader state changes. Never overwrite output files.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = '420cac10273b1dfa74c881f99cc399fbc7a77685915719af4d9fa8546edaf89d'
ID = 'wop-fleet-ai-start-gui'
VERSION = '1.0.0-26309'
WORLD = 'scripts/offline/worldbuilder.nut'
MISSION = 'scripts/offline/missionbuilder.nut'
DIRECTOR = 'scripts/offline/aidirector.nut'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected source anchor: ' + old)
    return text.replace(old, new)


def world(text):
    # The surface map can have fewer usable berths than a full air-only team.
    return replace(text, 'let height = 1500.0 + (index % 8) * 90.0',
                   'let height = 1500.0 + index * 90.0 + (bot.army == 1 ? 0.0 : 45.0)')


def mission(text):
    # NavalSkirmish and AirSkirmish share the same basic object and props
    # layout except that aircraft use armada with an additional plane block.
    text = replace(text, 'function configure(full, active) {', '''function configureNavalAirStart(full, actions, actor, bot) {
  let world = require("%scripts/offline/worldbuilder.nut")
  let spawn = world.botSpawnTarget(bot, "aviation")
  let goal = world.botFlightTarget(bot, "aviation")
  actor.tm = full.areas[spawn].tm
  actor.dontOverrideHeight = true
  let plane = actor.props.addBlock("plane")
  plane.wing_formation = "Diamond"
  plane.row_distances = 3.0
  plane.col_distances = 3.0
  plane.super_formation = "Diamond"
  plane.super_row_distances = 1.5
  plane.super_col_distances = 1.5
  plane.ai_skill = "NORMAL"
  plane.task = "FLY_WAYPOINT"
  // Fleet releaseTeams wakes actors without the Air-RB radar-height pass.
  // Place this first wing once at mission start, before ordering it to fly.
  // Leave bot_spawn_<actor> at sea level for later ship changeUnit requests.
  let placeWing = actions.addNewBlock("unitRespawn")
  placeWing.object = bot.actor
  placeWing.target = spawn
  placeWing.delay = 0.0
  placeWing.needStopOnRespawn = false
  let flight = botFlightActions(bot, goal, "aviation")
  for (local i = 0; i < flight.blockCount(); i++) {
    let action = flight.getBlock(i)
    actions.addNewBlock(action.getBlockName()).setFrom(action)
  }
  log($"WTOFFLINE naval AI start actor={bot.actor} unit={bot.unit} spawn={spawn} position={actor.tm[3]} goal={goal}")
}

function configure(full, active) {''')
    text = replace(text, '      let actor = full.units.addNewBlock(source.kind)', '''      let navalFirst = mode.group == "fleet" && (bot?.navalAir ?? false)
        && (bot?.navalAirStart ?? false) && (bot?.lifeIndex ?? 0) == 0 && bot?.lanMemberId == null
      let actor = full.units.addNewBlock(navalFirst ? "armada" : source.kind)''')
    text = replace(text, '      if (mode.id == "offline_aviation_realistic") {\n        actor.props.altLimit',
                   '      if (navalFirst || mode.id == "offline_aviation_realistic") {\n        actor.props.altLimit')
    text = replace(text, '      if (bot?.airAi != null)\n        require("%scripts/offline/botcountermeasures.nut")',
                   '      if (navalFirst || bot?.airAi != null)\n        require("%scripts/offline/botcountermeasures.nut")')
    text = replace(text, '        require("%scripts/offline/worldbuilder.nut").prepareNavalFlight(full, bot, index, tm[3])', '''        require("%scripts/offline/worldbuilder.nut").prepareNavalFlight(full, bot, index, tm[3])
      if (navalFirst) {
        configureNavalAirStart(full, actions, actor, bot)
        // Do not append the ship speed or a sea-level battle_center order.
        continue
      }''')
    # Keep a strike airframe able to engage hostile planes when surface targets
    # have disappeared, even if its only configured preset was for ground attack.
    return replace(text, '  properties.targetAir = naval ? defense : (!nuclear && !(actions?.offlineCasBomber ?? false))',
                   '  properties.targetAir = naval || (!nuclear && !(actions?.offlineCasBomber ?? false))')


def director(text):
    # The existing recovery checks same battle, life, exact dead EID, and lack
    # of any live replacement. Only aircraft can enter its rearm branch.
    return replace(text, '''      if (group == "aviation" && current.modeRules.group == "aviation"
          && (current.modeRules?.customSettings.maxRespawns == -2 || (current.modeRules?.nuclearEscalation ?? false))
          && deadRow.eid != ecs.INVALID_ENTITY_ID) {''', '''      let navalFlight = current.modeRules.group == "fleet" && (next?.navalAir ?? false)
      if (group == "aviation" && (navalFlight || (current.modeRules.group == "aviation"
          && (current.modeRules?.customSettings.maxRespawns == -2 || (current.modeRules?.nuclearEscalation ?? false))))
          && deadRow.eid != ecs.INVALID_ENTITY_ID) {''')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game-root', type=Path, required=True)
    ap.add_argument('--loader', type=Path, required=True)
    ap.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    ap.add_argument('--out', type=Path, default=ROOT)
    args = ap.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected 5.0.9 GUI ' + BASE)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    target = args.out / 'gui-fleet-start.vromfs.bin'
    patch = args.out / 'release-assets' / f'{ID}-{VERSION}.woppatch'
    patch.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or patch.exists():
        raise FileExistsError('Use a new --out directory')
    base = w.read_archive(args.base)
    members = dict(base.members)
    transforms = {WORLD: world, MISSION: mission, DIRECTOR: director}
    for key, transform in transforms.items():
        members[key] = transform(members[key].decode('utf-8')).encode('utf-8')
    with tempfile.TemporaryDirectory() as td:
        archive = Path(td) / 'gui.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, archive, archive_name='gui')
        if w.read_archive(archive).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, archive, raw, patch_id=ID, name='Fleet AI first-life aircraft', version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != set(transforms):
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

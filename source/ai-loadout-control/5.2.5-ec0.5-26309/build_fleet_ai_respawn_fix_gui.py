"""Build the 5.2.2 naval AI respawn-area fix from the final 5.2.1 GUI base.

The base is the correct final GUI archive with the 2.63 decal fix included
(GUI 19 patches). The patch changes scripts/offline/worldbuilder.nut and
scripts/offline/missionbuilder.nut: every fleet slot gets its own high-altitude
naval air/goal area, including a ship-first slot that later changes to an
aircraft, so it never falls back to sea level.

The patch and resulting GUI archive are written to a fresh --out directory;
the base in release-assets is never overwritten.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = 'b367127f08eb7ee63ae0283d8af3d5a23ab429a898450b19bb2ff1e5b36a26da'
ID = 'wop-fleet-ai-respawn-fix-gui'
VERSION = '1.0.0-26309'
WORLD = 'scripts/offline/worldbuilder.nut'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected source anchor: ' + old)
    return text.replace(old, new)


def world(text):
    text = replace(text, 'local botSpawnTargets = {}',
                   'local botSpawnTargets = {}\nlocal navalAirAreas = {}')
    text = replace(text, '''function botSpawnTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false))
    return $"bot_naval_air_{bot.actor}"''', '''function botSpawnTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false)) {
    // A ship-first slot may become an aircraft only after its first death.
    // It still needs its own high-altitude formation area; use the shared
    // airborne volume only if the per-actor area was not built.
    if (navalAirAreas?[bot.actor] != null)
      return $"bot_naval_air_{bot.actor}"
    let side = bot.army == 1 ? "ally" : "enemy"
    let targets = botSpawnTargets?[side]
    let shared = targets?.air
    if (shared != null)
      return shared
    return $"bot_naval_air_{bot.actor}"
  }''')
    text = replace(text, '''function botFlightTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false))
    return $"bot_naval_goal_{bot.actor}"''', '''function botFlightTarget(bot, group) {
  if (group == "aviation" && (bot?.navalAir ?? false)) {
    if (navalAirAreas?[bot.actor] != null)
      return $"bot_naval_goal_{bot.actor}"
    let side = bot.army == 1 ? "ally" : "enemy"
    let targets = botSpawnTargets?[side]
    let shared = targets?.airObjective
    if (shared != null)
      return shared
    return $"bot_naval_goal_{bot.actor}"
  }''')
    text = replace(text, '''  let spawn = full.areas.addNewBlock($"bot_naval_air_{bot.actor}")''',
                   '''  navalAirAreas[bot.actor] <- true
  let spawn = full.areas.addNewBlock($"bot_naval_air_{bot.actor}")''')
    text = replace(text, '  botSpawnTargets.clear()',
                   '  botSpawnTargets.clear()\n  navalAirAreas.clear()')
    return text


def mission(text):
    return replace(text, '''      if (mode.group == "fleet" && (bot?.navalAir ?? false))
        require("%scripts/offline/worldbuilder.nut").prepareNavalFlight(full, bot, index, tm[3])''',
                   '''      // Every fleet slot may become an aircraft on a later life, including
      // a ship-first slot. Keep its per-actor formation area available.
      if (mode.group == "fleet")
        require("%scripts/offline/worldbuilder.nut").prepareNavalFlight(full, bot, index, tm[3])''')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game-root', type=Path, required=True)
    ap.add_argument('--loader', type=Path, required=True)
    ap.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected final 5.2.1 GUI (with decal fix) ' + BASE)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    base = w.read_archive(args.base)
    members = dict(base.members)
    members[WORLD] = world(members[WORLD].decode('utf-8')).encode('utf-8')
    members['scripts/offline/missionbuilder.nut'] = mission(
        members['scripts/offline/missionbuilder.nut'].decode('utf-8')).encode('utf-8')
    patch = out / f'{ID}-{VERSION}.woppatch'
    if patch.exists():
        raise FileExistsError(patch)
    final_gui = out / 'gui.vromfs.bin'
    if final_gui.exists():
        raise FileExistsError(final_gui)
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / 'gui.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, target, archive_name='gui')
        if w.read_archive(target).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, target, raw, patch_id=ID,
                      name='Naval AI ship-first respawn areas',
                      version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != {'scripts/offline/worldbuilder.nut',
                                                       'scripts/offline/missionbuilder.nut'}:
                raise ValueError('Unexpected member changes')
            manifest['createdUTC'] = '2026-12-23T03:00:00+00:00'
            with zipfile.ZipFile(patch, 'x') as out:
                for name in sorted(z.namelist()):
                    buf = ((json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
                           if name == 'manifest.json' else z.read(name))
                    out.writestr(zipfile.ZipInfo(name), buf, compress_type=zipfile.ZIP_DEFLATED)
        final_gui.write_bytes(target.read_bytes())
        print(patch, hashlib.sha256(patch.read_bytes()).hexdigest())
        print(final_gui, hashlib.sha256(final_gui.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

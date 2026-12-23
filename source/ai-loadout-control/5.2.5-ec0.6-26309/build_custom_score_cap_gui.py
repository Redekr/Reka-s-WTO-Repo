"""Build the custom-room score/ticket cap GUI patch from the 5.2.2 GUI base.

The 5.2.2 controller stores the custom-page score cap in the realistic shell
of each group. Custom rooms using arcade mission brushes therefore ignored
it. The backend forwards that multiplier through ``customSettings``; this
patch applies it in ``worldbuilder.nut`` after the native scoreLimit has been
selected. Realistic maps already load a ``_match_params/`` variant and are
skipped to avoid multiplying twice.

The patch and resulting GUI archive are written to a fresh ``--out``
directory; the base in ``release-assets`` is never overwritten.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = '72096b9228b95191c982d523fef2e0ae5ac8fca9b1a51721b3e9336e7ad595d8'
ID = 'wop-custom-score-cap-gui'
VERSION = '1.0.0-26309'
WORLD = 'scripts/offline/worldbuilder.nut'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected source anchor: ' + old)
    return text.replace(old, new)


def world(text):
    anchor = '''  // User-requested longer ground matches: scale both initial ticket pools
  // together after the native per-difficulty scoreLimit has been selected.
  if (active?.customRoom == null && active.modeRules.group == "army" && (mission?.scoreLimit ?? 0) > 0)
    mission.scoreLimit = (mission.scoreLimit * 1.5).tointeger()'''
    addition = '''
  // Custom-room score/ticket cap from the controller. Native mode variants
  // (_match_params/*) already carry their multiplier; don't apply it twice.
  if (active?.customRoom != null && !(selected?.file ?? "").startswith("_match_params/")) {
    let customScoreMultiplier = active?.modeRules?.customSettings?.scoreMultiplier ?? 1.0
    if (customScoreMultiplier > 0 && (mission?.scoreLimit ?? 0) > 0)
      mission.scoreLimit = max(1, (mission.scoreLimit * customScoreMultiplier).tointeger())
  }'''
    return replace(text, anchor, anchor + addition)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game-root', type=Path, required=True)
    ap.add_argument('--loader', type=Path, required=True)
    ap.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected final 5.2.2 GUI ' + BASE)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    base = w.read_archive(args.base)
    members = dict(base.members)
    members[WORLD] = world(members[WORLD].decode('utf-8')).encode('utf-8')
    patch = out / f'{ID}-{VERSION}.woppatch'
    final_gui = out / 'gui.vromfs.bin'
    for path in (patch, final_gui):
        if path.exists():
            raise FileExistsError(path)
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / 'gui.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, target, archive_name='gui')
        if w.read_archive(target).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, target, raw, patch_id=ID,
                      name='Custom room score/ticket cap',
                      version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != {WORLD}:
                raise ValueError('Unexpected member changes')
            manifest['createdUTC'] = '2026-12-23T07:00:00+00:00'
            with zipfile.ZipFile(patch, 'x') as out_zip:
                for name in sorted(z.namelist()):
                    buf = ((json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
                           if name == 'manifest.json' else z.read(name))
                    out_zip.writestr(zipfile.ZipInfo(name), buf, compress_type=zipfile.ZIP_DEFLATED)
        final_gui.write_bytes(target.read_bytes())
        print(patch, hashlib.sha256(patch.read_bytes()).hexdigest())
        print(final_gui, hashlib.sha256(final_gui.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

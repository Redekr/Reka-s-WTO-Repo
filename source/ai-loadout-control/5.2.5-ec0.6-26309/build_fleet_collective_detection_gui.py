"""Build clean fleet collective-detection patch on the pre-diagnostic GUI base."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = 'c2a3248e4ad2250da4af47d895a713247728f0d3651c86f09707c2b0945910bc'
ID = 'wop-fleet-collective-detection-gui'
VERSION = '1.0.0-26309'


def battle(text):
    old = (
        '  if (profile?.activeBattle?.modeRules?.group == "fleet" && mission?.netDifficultyBlk != null)\n'
        '    mission.netDifficultyBlk.hudMarkersBlink = false\n')
    new = (
        '  if (profile?.activeBattle?.modeRules?.group == "fleet" && mission?.netDifficultyBlk != null) {\n'
        '    mission.netDifficultyBlk.hudMarkersBlink = false\n'
        '    // The shipped AB presets share teammate vision; the fleet ship preset\n'
        '    // does not. Without collective detection fast enemy aircraft drop in\n'
        '    // and out of visibility, making their native map icons blink.\n'
        '    mission.netDifficultyBlk.collectiveDetection = true\n'
        '    mission.netDifficultyBlk.distDetection = 2\n'
        '  }\n')
    if text.count(old) != 1:
        raise ValueError('Unexpected fleet marker anchor')
    return text.replace(old, new)


TRANSFORMS = {'scripts/offline/battle.nut': battle}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-root', type=Path, required=True)
    parser.add_argument('--loader', type=Path, required=True)
    parser.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    parser.add_argument('--out', type=Path, default=ROOT)
    args = parser.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected clean GUI base ' + BASE)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    target = args.out / 'gui-fleet-collective-detection-clean.vromfs.bin'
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
        w.build_patch(args.base, archive, raw, patch_id=ID, name='Fleet collective detection',
                      version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != set(TRANSFORMS):
                raise ValueError('Unexpected member changes')
            manifest['createdUTC'] = '2026-12-23T02:00:00+00:00'
            with zipfile.ZipFile(patch, 'x') as out:
                for name in sorted(z.namelist()):
                    buf = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode() \
                        if name == 'manifest.json' else z.read(name)
                    out.writestr(zipfile.ZipInfo(name), buf, compress_type=zipfile.ZIP_DEFLATED)
        with target.open('xb') as f:
            f.write(archive.read_bytes())
    for p in (patch, target):
        print(p, hashlib.sha256(p.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

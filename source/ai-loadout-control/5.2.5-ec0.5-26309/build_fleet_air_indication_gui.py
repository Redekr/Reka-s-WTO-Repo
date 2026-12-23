"""Build the fleet enemy-aircraft indication fix GUI patch (runtime Python -B)."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = '3cb21365cbcd717df11304ed88e421037c9bdc9e8b5560511aa9149fb4e88435'
ID = 'wop-fleet-air-indication-gui'
VERSION = '1.0.0-26309'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected source anchor: ' + old)
    return text.replace(old, new)


def missionbuilder(text):
    text = replace(
        text,
        '      if (mode.id == "offline_army_realistic" && team.army == 2) {\n'
        '        actor.props.shouldDrawSmallIndForMissTarget = false\n',
        '      let hideEnemyIndication = (mode.id == "offline_army_realistic" && team.army == 2)\n'
        '        || (mode.group == "fleet" && team.army == 2\n'
        '            && require("%scripts/offline/profile.nut").getUnitGroup(bot.unit) == "aviation")\n'
        '      if (hideEnemyIndication) {\n'
        '        actor.props.shouldDrawSmallIndForMissTarget = false\n')
    text = replace(
        text,
        '      if (mode.id == "offline_army_realistic" && team.army == 2)\n'
        '        properties.shouldDrawSmallIndForMissTarget = false\n',
        '      if (hideEnemyIndication)\n'
        '        properties.shouldDrawSmallIndForMissTarget = false\n')
    return text


TRANSFORMS = {'scripts/offline/missionbuilder.nut': missionbuilder}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-root', type=Path, required=True)
    parser.add_argument('--loader', type=Path, required=True)
    parser.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    parser.add_argument('--out', type=Path, default=ROOT)
    args = parser.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE:
        raise ValueError('Expected current GUI ' + BASE)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    target = args.out / 'gui-fleet-air-indication.vromfs.bin'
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
        w.build_patch(args.base, archive, raw, patch_id=ID, name='Fleet enemy aircraft indication',
                      version=VERSION, archive_name_override='gui')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != set(TRANSFORMS):
                raise ValueError('Unexpected member changes')
            manifest['createdUTC'] = '2026-12-22T00:00:00+00:00'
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

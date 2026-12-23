"""Build the 5.2.5 Naval EC fixes as a GUI patch on the 5.2.4 final archive.

Changes:
- native ship water routes (port_way_XX_YY) for EC surface AI;
- native physical team ids in the displayed roster so scoreboard/kill-feed
  colors match get_player_army_for_hud()/get_mp_local_team();
- EC airfield ticket rules driven by the authoritative BaseHit destroyed event.

The 5.2.4 base in release-assets is not modified. Output goes to --out.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE_HASH = '4a3a0c9d29046bbe7ba61e8e693085fdf500217bbe32f1787c0c8e60f628ef5d'
PATCH_ID = 'wop-naval-ec-ship-route-fix-gui'
VERSION = '1.0.0-26309'
CHANGED = [
    'scripts/offline/aidirector.nut',
    'scripts/offline/airtickets.nut',
    'scripts/offline/battle.nut',
    'scripts/offline/combat.nut',
    'scripts/offline/ecnaval.nut',
    'scripts/offline/killfeedpolicy.nut',
    'scripts/offline/missionbuilder.nut',
    'scripts/offline/profile.nut',
    'scripts/offline/worldtargets.nut',
    'scripts/offline/worldbuilder.nut',
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game-root', type=Path, required=True)
    ap.add_argument('--loader', type=Path, required=True)
    ap.add_argument('--base', type=Path, default=ROOT / 'release-assets/gui.vromfs.bin')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE_HASH:
        raise ValueError('Expected final 5.2.4 GUI (22 patches) ' + BASE_HASH)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    base = w.read_archive(args.base)
    members = dict(base.members)
    source = ROOT / 'ec-source-525'
    for name in CHANGED:
        src = source / name
        if not src.is_file():
            raise FileNotFoundError(src)
        members[name] = src.read_bytes()
    patch = out / f'{PATCH_ID}-{VERSION}.woppatch'
    final_gui = out / 'gui.vromfs.bin'
    if patch.exists() or final_gui.exists():
        raise FileExistsError('output already exists in ' + str(out))
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / 'gui.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, target, archive_name='gui')
        if w.read_archive(target).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, target, raw, patch_id=PATCH_ID,
                      name='海战无间断 EC · 舰船航线与显示/机场扣票修复',
                      version=VERSION, archive_name_override='gui',
                      description='Use native port-to-port ship routes for EC AI, restore HUD team colors on either spawn side, and debit enemy tickets on EC airfield destruction.')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != set(CHANGED):
                raise ValueError('Unexpected member changes: ' + repr(manifest['result']['changed']))
            with zipfile.ZipFile(patch, 'x') as dest:
                for name in sorted(z.namelist()):
                    buf = ((json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
                           if name == 'manifest.json' else z.read(name))
                    dest.writestr(zipfile.ZipInfo(name), buf, compress_type=zipfile.ZIP_DEFLATED)
        final_gui.write_bytes(target.read_bytes())
    print(patch, hashlib.sha256(patch.read_bytes()).hexdigest())
    print(final_gui, hashlib.sha256(final_gui.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

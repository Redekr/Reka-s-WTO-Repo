"""Build the 5.2.5 Naval EC ship-route game patch on the 5.2.4 game archive.

Only game/es/unit_spawn_and_route.das changes: the restricted respawn action
replay now accepts unitSetRoute so a replacement ship receives its native
port-to-port water route after placement.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE_HASH = '494879b18b2ca4470fb3546edaf7f66a38fae7593647ca9d953f87fcea019f9d'
PATCH_ID = 'wop-naval-ec-ship-route-fix-game'
VERSION = '0.3.3-26309'
MEMBER = 'game/es/unit_spawn_and_route.das'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game-root', type=Path, required=True)
    ap.add_argument('--loader', type=Path, required=True)
    ap.add_argument('--base', type=Path, default=ROOT / 'release-assets/game.vromfs.bin')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    if hashlib.sha256(args.base.read_bytes()).hexdigest() != BASE_HASH:
        raise ValueError('Expected final 5.2.4 game archive ' + BASE_HASH)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.loader.resolve()))
    import wop_patch as w
    w.setup_vromfs(args.game_root.resolve())
    base = w.read_archive(args.base)
    members = dict(base.members)
    src = ROOT / 'ec-source-525' / MEMBER
    if not src.is_file():
        raise FileNotFoundError(src)
    members[MEMBER] = src.read_bytes()
    patch = out / f'{PATCH_ID}-{VERSION}.woppatch'
    final_game = out / 'game.vromfs.bin'
    if patch.exists() or final_game.exists():
        raise FileExistsError('output already exists in ' + str(out))
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / 'game.vromfs.bin'
        raw = Path(td) / 'delta.woppatch'
        w.pack_archive(base, members, target, archive_name='game')
        if w.read_archive(target).members != members:
            raise ValueError('Archive round trip mismatch')
        w.build_patch(args.base, target, raw, patch_id=PATCH_ID,
                      name='海战无间断 EC · 舰船重生航线 game',
                      version=VERSION, archive_name_override='game',
                      description='Allow unitSetRoute in the restricted AI respawn payload so EC surface ships follow native port routes.')
        with zipfile.ZipFile(raw) as z:
            manifest = json.loads(z.read('manifest.json'))
            if set(manifest['result']['changed']) != {MEMBER}:
                raise ValueError('Unexpected member changes: ' + repr(manifest['result']['changed']))
            with zipfile.ZipFile(patch, 'x') as dest:
                for name in sorted(z.namelist()):
                    buf = ((json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
                           if name == 'manifest.json' else z.read(name))
                    dest.writestr(zipfile.ZipInfo(name), buf, compress_type=zipfile.ZIP_DEFLATED)
        final_game.write_bytes(target.read_bytes())
    print(patch, hashlib.sha256(patch.read_bytes()).hexdigest())
    print(final_game, hashlib.sha256(final_game.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

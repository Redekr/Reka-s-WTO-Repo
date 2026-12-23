"""Build the custom-room stale-session GUI patch using runtime Python -B.
The patch makes session-lobby cleanup explicit and retries finish_match when a
restarted/left local client has no active battle but the room still says running.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = '9ce45ca5e16455a0921143be22092dc61763de17c507a07e803593781ea09a72'
ID = 'wop-custom-room-session-gui'
VERSION = '1.0.0-26309'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected source anchor: ' + old)
    return text.replace(old, new)


def customrooms(text):
    text = replace(text,
        'from "dagor.workcycle" import setInterval, clearTimer\n',
        'from "dagor.workcycle" import setInterval, clearTimer, setTimeout\n')
    text = replace(text,
        'from "%globalScripts/logs.nut" import log\n',
        'from "%globalScripts/logs.nut" import log\n'
        'from "gameplayBinding" import isInFlight\n')
    text = replace(text,
        'local discoveredRoomIds = []\n',
        'local discoveredRoomIds = []\nlocal staleRunningPolls = 0\n')
    text = replace(text,
        '''function clearRoom() {
  readingState = false
  saved.current = null
  saved.launchedMatch = null
  saved.finishRequested = false
}
''',
        '''function clearRoomSession() {
  try { require("%scripts/matchingRooms/sessionLobbyManager.nut").setRoomInSession(false) } catch (error) {}
}

function clearRoom() {
  readingState = false
  saved.current = null
  saved.launchedMatch = null
  saved.finishRequested = false
  staleRunningPolls = 0
  clearRoomSession()
}
''')
    text = replace(text,
        '    require("%scripts/matchingRooms/sessionLobbyManager.nut").setRoomInSession(next?.phase == "running")\n'
        '    if (saved.finishRequested) {\n',
        '    require("%scripts/matchingRooms/sessionLobbyManager.nut").setRoomInSession(next?.phase == "running")\n'
        '    let active = getProfile()?.activeBattle\n'
        '    let staleRunning = resp?.phase == "running" && resp?.matchId != null\n'
        '      && resp.matchId == saved.launchedMatch && (next?.participant ?? false)\n'
        '      && !(next?.localFinished ?? false) && !isInFlight() && active == null\n'
        '    if (staleRunning)\n'
        '      staleRunningPolls++\n'
        '    else\n'
        '      staleRunningPolls = 0\n'
        '    if (staleRunningPolls >= 10)\n'
        '      saved.finishRequested = true\n'
        '    if (saved.finishRequested) {\n')
    text = replace(text,
        'if (saved.current != null && disableNetwork)\n'
        '  setInterval(1.0, pollRoom)\n',
        'if (saved.current != null && disableNetwork)\n'
        '  setInterval(1.0, pollRoom)\n'
        'else if (disableNetwork)\n'
        '  setTimeout(0, clearRoomSession)\n')
    return text


def battle(text):
    return replace(
        text,
        '            profileStore.applyCommand("cancel_deployment", {battleId = active.id})\n',
        '''            profileStore.applyCommand("cancel_deployment", {battleId = active.id}, function(ok, _) {
              if (ok && active?.customRoom != null)
                require("%scripts/offline/lanbattle.nut").finish(active, null)
            })
''')


TRANSFORMS = {'scripts/offline/customrooms.nut': customrooms,
              'scripts/offline/battle.nut': battle}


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
    target = args.out / 'gui-custom-room-session.vromfs.bin'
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
        w.build_patch(args.base, archive, raw, patch_id=ID, name='Custom room stale session cleanup',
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

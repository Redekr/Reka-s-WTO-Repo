"""Read-only status regression checks against an isolated game tree."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'gui'))
import backend_patches as backend
import release_install as install


def check(root):
    assert backend.backend_version() == '5.0.8-26309'
    (root / 'backend').mkdir()
    for name, data in backend._bundle_files(BASE / 'payload/backend').items():
        (root / 'backend' / name).write_bytes(data)
    assert backend.sync_state(root)['installedVersion'] is None
    manifest = root / install.STATUS
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"backendVersion":"4.14.5"}', encoding='utf8')
    state = backend.sync_state(root)
    assert state['filesMatch'] and not state['matches'] and state['installedVersion'] == '4.14.5'
    manifest.write_text('{"toolVersion":"5.0.8-26309"}', encoding='utf8')
    assert backend.sync_state(root)['matches']
    assert backend.wop_state(root)['status'] == '未安装'
    assets = BASE / 'release-assets'
    chains = json.loads((assets / 'patch-chain.json').read_text(encoding='utf-8-sig'))
    loader = root / install.LOADER
    loader.mkdir(parents=True)
    (root / 'client').mkdir()
    for kind, chain in chains.items():
        shutil.copyfile(assets / f'{kind}.vromfs.bin', root / 'client' / f'{kind}.vromfs.bin')
        for row in chain['enabled']:
            target = loader / row['path']
            shutil.copyfile(assets / row['path'], target)
            row['path'] = str(target.relative_to(loader.parent) if kind == 'gui' else target)
        chain['lastAppliedEnabled'] = [{k: r[k] for k in ('id', 'sha256')} for r in chain['enabled']]

    (root/'bin').mkdir()
    (root/'data').mkdir()
    dll = root/'bin/wto_native.dll'
    shutil.copyfile(assets/'basehit-runtime/wto_native.dll',dll)
    def expect(status):
        (root/install.CLIENT_MANIFEST).write_text(json.dumps({'modeARuntimeBinaries':{'wto_native.dll':install.BASEHIT_SHA},'guiSHA256':chains['gui']['lastOutputSHA256']}))
        data = json.dumps({'schema': 'wop-state/1', 'archives': chains}).encode()
        config = loader / 'patches.json'
        config.write_bytes(data)
        result = backend.wop_state(root)
        assert result['status'] == status, result
        assert config.read_bytes() == data

    expect('已同步')
    dll.write_bytes(b'wrong')
    expect('待同步')
    shutil.copyfile(assets/'basehit-runtime/wto_native.dll',dll)
    gui = chains['gui']
    rows = gui['enabled']
    rows.append({'id':'nuclear-loadout-tool-active-gui','sha256':'a'*64})
    gui['lastAppliedEnabled'].append(rows[-1].copy())
    expect('已同步')
    rows.pop(); gui['lastAppliedEnabled'].pop()
    for key in ('id', 'version', 'sha256'):
        original = rows[0][key]
        rows[0][key] = 'wrong'
        expect('待同步')
        rows[0][key] = original
    rows.reverse()
    expect('待同步')
    rows.reverse()
    gui['lastAppliedEnabled'].reverse()
    expect('待同步')
    gui['lastAppliedEnabled'].reverse()
    archive = root / 'client/gui.vromfs.bin'
    archive.write_bytes(b'overlay')
    expect('待同步')
    gui['lastOutputSHA256'] = hashlib.sha256(b'overlay').hexdigest()
    expect('待同步')
    overlay = {'id': 'nuclear-loadout-tool-active-gui', 'sha256': 'a' * 64}
    rows.append(overlay)
    expect('待同步')
    gui['lastAppliedEnabled'].append(overlay.copy())
    expect('已同步')
    (loader.parent / rows[0]['path']).write_bytes(b'damaged')
    expect('待同步')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
    print('PASS backend manifest and WOP chain status')

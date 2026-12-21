"""Exercise the published installer against a disposable WOP fixture."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project/'gui'))
import release_install as module

assets = project/'release-assets'

def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}

with TemporaryDirectory() as tmp, patch.object(module, '_stopped'):
    temporary = Path(tmp)
    root = temporary/'game'; backups = temporary/'backup'
    for d in ('backend','client','data','Save'):
        (root/d).mkdir(parents=True)
    for k in ('game','gui','mis'):
        (root/'client'/f'{k}.vromfs.bin').write_bytes((assets/f'{k}-baseline.vromfs.bin').read_bytes())
    for k in ('aces', 'lang', 'char'):
        (root/'client'/f'{k}.vromfs.bin').write_bytes(k.encode())
    (root/'bin').mkdir()
    source = Path(sys.argv[2]) if len(sys.argv)>2 else Path(sys.argv[1])/'bin/wto_native.dll'
    (root/'bin/wto_native.dll').write_bytes(source.read_bytes())
    base_aces = root/'data/base-aces.vromfs.bin'
    base_aces.write_bytes(b'base aces sentinel')
    pin_file = root/module.CLIENT_MANIFEST
    pins = {'clientVersion': '2.63.0.9', 'archiveVersions': {k:'2.63.0.9' for k in module.ARCHIVE_PINS}, 'modsFingerprint': 'do-not-modify', 'resourceBuild': {
        'baseAcesArchive': 'data/base-aces.vromfs.bin', 'baseAcesSHA256': module._hash(base_aces.read_bytes())}}
    pins['modeARuntimeBinaries'] = {'wto_native.dll':module._hash(source.read_bytes()), 'other':'unchanged'}
    for kind, key in module.ARCHIVE_PINS.items():
        pins[key] = module._hash((root/'client'/f'{kind}.vromfs.bin').read_bytes())
    pin_file.write_bytes(json.dumps(pins).encode('utf-8'))
    for name in module.backend_patches.RUNTIME_PREDECESSORS:
        (root/'backend'/name).write_bytes((Path(sys.argv[1])/'backend'/name).read_bytes())
    (root/'Save/protected.txt').write_bytes(b'save sentinel')
    before = snapshot(root)
    directories_before = {p.relative_to(root) for p in root.rglob('*') if p.is_dir()}
    def cancel(message):
        if message.startswith('处理') and 'client' in message:
            raise module.Cancelled('test')
    try:
        module.install(root, backups, cancel)
    except module.Cancelled:
        pass
    else:
        raise AssertionError('expected cancellation')
    assert snapshot(root) == before
    assert {p.relative_to(root) for p in root.rglob('*') if p.is_dir()} == directories_before
    # At commit the files and their launcher pins are both new. Cancellation
    # must restore both, including the previous manifest's exact bytes.
    def cancel_after_register(message):
        if message == '校验完成，提交事务':
            registered = module._read(pin_file)
            for kind in ('gui', 'game'):
                output = (assets/f'{kind}.vromfs.bin').read_bytes()
                assert (root/'client'/f'{kind}.vromfs.bin').read_bytes() == output
                assert registered[module.ARCHIVE_PINS[kind]] == module._hash(output)
            raise module.Cancelled('test')
    try:
        module.install(root, backups, cancel_after_register)
    except module.Cancelled:
        pass
    else:
        raise AssertionError('expected cancellation after registration')
    assert snapshot(root) == before
    assert {p.relative_to(root) for p in root.rglob('*') if p.is_dir()} == directories_before
    archive = root/'client/aces.vromfs.bin'
    archive.write_bytes(b'unregistered archive')
    unregistered = snapshot(root)
    try:
        module.install(root, backups, lambda _: None)
    except ValueError as exc:
        assert 'aces.vromfs.bin' in str(exc)
    else:
        raise AssertionError('installer accepted an unknown archive')
    assert snapshot(root) == unregistered
    archive.write_bytes(before['client/aces.vromfs.bin'])
    original_save = module._save
    def fail(path, data):
        if path == root/'backend/ai_loadout_compat.py':
            raise OSError('injected write failure')
        return original_save(path, data)
    with patch.object(module, '_save', side_effect=fail):
        try:
            module.install(root, backups, lambda _: None)
        except OSError:
            pass
        else:
            raise AssertionError('expected write failure')
    assert snapshot(root) == before
    manifest = module.install(root, backups, lambda _: None)
    installed = snapshot(root)
    assert module._read(manifest)['state'] == 'installed'
    assert installed['bin/wto_native.dll'] == (assets/'basehit-runtime/wto_native.dll').read_bytes()
    for k in ('game','gui','mis'):
        assert installed[f'client/{k}.vromfs.bin'] == (assets/f'{k}.vromfs.bin').read_bytes()
    for name in ('fx.grp', 'aces.grp', 'riDesc.bin'):
        assert installed[f'client/patch/content/base/res/{name}'] == (assets/f'content-patch/content/base/res/{name}').read_bytes()
    state = module._read(root/module.LOADER/'patches.json')
    registered = module._read(pin_file)
    assert registered == dict(pins, modeARuntimeBinaries={'wto_native.dll':module.BASEHIT_SHA, 'other':'unchanged'}, **{module.ARCHIVE_PINS[k]: state['archives'][k]['lastOutputSHA256']
                                       for k in ('game', 'gui', 'mis')})
    assert any(row['path'] == 'data/client-build.json' for row in module._read(manifest)['entries'])
    assert len(state['archives']['gui']['enabled']) == 10
    assert state['archives']['gui']['enabled'][-1]['id']=='wop-basehit-v2-paired-gui'
    assert [(row['id'],row['version']) for row in state['archives']['gui']['enabled']][1] == ('nuclear-escalation-loadouts-gui','1.0.2-26309')
    assert [row['id'] for row in state['archives']['game']['enabled']] == [
        'wop-infantry-fix-game', 'wop-custom-air-ai-native-respawn-game', 'wop-custom-air-b52-cruise', 'wop-nuclear-air-repair', 'wop-nuclear-player-airfields-game']
    assert [row['id'] for row in state['archives']['mis']['enabled']] == ['wop-nuclear-rank-tdm-variants-mis']
    assert all(not Path(item['path']).is_absolute() and (root/module.LOADER.parent/item['path']).is_file() for archive in state['archives'].values() for item in archive['enabled'])
    try:
        module.restore(root, manifest, cancel)
    except module.Cancelled:
        pass
    else:
        raise AssertionError('expected restore cancellation')
    assert snapshot(root) == installed
    assert module.backend_patches.wop_state(root)['matches']
    assert not Path(module._read(manifest)['root']).is_absolute()
    assert not Path(module._read(root/module.PIN)['manifest']).is_absolute()
    upgrade = module.install(root, backups, lambda _: None)
    module.restore(root, upgrade, lambda _: None)
    assert snapshot(root) == installed
    module.restore(root, manifest, lambda _: None)
    assert snapshot(root) == before
    assert {p.relative_to(root) for p in root.rglob('*') if p.is_dir()} == directories_before
print('Install, archive registration, mismatch refusal, upgrade, cancellation and byte-exact restore passed')

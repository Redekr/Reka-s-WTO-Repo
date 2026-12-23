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
    # Optionally seed the fixture from the previous controller bundle. This
    # exercises the exact hooked bots.py, previous GUI chain and saved settings.
    if len(sys.argv) > 3:
        previous = Path(sys.argv[3]).resolve()
        version = previous.name.removesuffix('-integrated')
        expected, count = {
            '5.0.9-26309': ('88aebd568291caa00fc760c094d7a0bb56544a2874922073c02dc14cf58857ba', 11),
            '5.0.10-26309': ('c7b980502f1920800584cabf5f98de5f1aeaf85198f9a7f3ada58cc466bd46e5', 12),
            '5.0.11-26309': ('3114c9d5a6ec2840dc21668e2471e6298ebb62813f3d1aa73cf079de7ff77c3c', 13),
            '5.0.12-26309': ('fa10279efb29e3bd96a95d2601c2456a6dc90802b3aced725817a041ca392f8b', 13),
            '5.0.13-26309': ('a6c6c50b0aef2f70027e4890162a08bc8459c84458afe0cfed9510ad27b7630b', 13),
            '5.0.15-26309': ('8d078ad82f3729e9eaf2d8a1db6e4c3a684cb84e879d18623baf3310c01cdf9a', 13),
            '5.0.16-26309': ('8d078ad82f3729e9eaf2d8a1db6e4c3a684cb84e879d18623baf3310c01cdf9a', 14),
            '5.0.17-26309': ('8d078ad82f3729e9eaf2d8a1db6e4c3a684cb84e879d18623baf3310c01cdf9a', 15),
            '5.2.3-ec0.3-26309': ('9e8a2196b5b9d58b9eb3dbc88877e6ec4ce8cf05be0bbe5e144948cb373782f8', 21),
            '5.2.4-ec0.3-26309': ('9e8a2196b5b9d58b9eb3dbc88877e6ec4ce8cf05be0bbe5e144948cb373782f8', 22),
            '5.2.5-ec0.3-26309': ('9e8a2196b5b9d58b9eb3dbc88877e6ec4ce8cf05be0bbe5e144948cb373782f8', 23),
            '5.2.5-ec0.4-26309': ('9e8a2196b5b9d58b9eb3dbc88877e6ec4ce8cf05be0bbe5e144948cb373782f8', 23),
            '5.2.5-ec0.5-26309': ('9e8a2196b5b9d58b9eb3dbc88877e6ec4ce8cf05be0bbe5e144948cb373782f8', 23),
        }[version]
        with patch.object(module, 'BASE', previous), patch.object(module, 'TOOL_VERSION', version):
            module.install(root, backups, lambda _: None)
        assert module._hash((root/'backend/bots.py').read_bytes()) == expected
        pins = module._read(pin_file)
        assert len(module._read(root/module.LOADER/'patches.json')['archives']['gui']['enabled']) == count
    elif all(module._hash((root/'backend'/n).read_bytes())==sha for n,sha in module.EC_FILES.items()):
        loader = root/module.LOADER
        loader.mkdir(parents=True,exist_ok=True)
        (loader/'patches.json').write_bytes((Path(sys.argv[1])/module.LOADER/'patches.json').read_bytes())
        assert any(e['id']==module.EC_GUI for e in module._read(loader/'patches.json')['archives']['gui']['enabled'])
    before = snapshot(root)
    directories_before = {p.relative_to(root) for p in root.rglob('*') if p.is_dir()}
    def cancel(message):
        if message.startswith('处理') and (
                'client' in message or 'bots.py' in message or 'service.py' in message):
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
        # Each release changes the installed GUI archive through its patch chain.
        if path == root/'client/gui.vromfs.bin' and data != before['client/gui.vromfs.bin']:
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
    assert (before['data/client-build.json']==installed['data/client-build.json'] or
            any(row['path'] == 'data/client-build.json' for row in module._read(manifest)['entries']))
    assert len(state['archives']['gui']['enabled']) == 23
    assert [row['id'] for row in state['archives']['gui']['enabled'][-11:]] == [
        'wop-fleet-player-gui', 'wop-fleet-marker-blink-gui',
        'wop-custom-room-session-gui', 'wop-fleet-air-indication-gui',
        'wop-fleet-collective-detection-gui', 'wop-naval-ec-moresby-gui',
        'wop-decal-fix-gui', 'wop-fleet-ai-respawn-fix-gui',
        'wop-custom-score-cap-gui', 'wop-naval-ec-ai-route-gui',
        'wop-naval-ec-ship-route-fix-gui']
    assert b'open_game_session' in installed['backend/service.py']
    assert b'navalPlayerAir' in installed['backend/modes.py']
    assert installed['backend/modifications.py'] == (project/'payload/backend/modifications.py').read_bytes()
    assert b'configure_naval_air' in installed['backend/bots.py']
    for name in ('naval_ec_moresby.blk','naval_ec_moresby_b.blk'):
        assert installed[f'data/missions/{name}'] == (project/'payload/data/missions'/name).read_bytes()
    for name in ('wop_ec_moresby.blk','wop_ec_moresby_b.blk','wop_ec_berths.json'):
        assert installed[f'data/mode-worlds/{name}'] == (project/'payload/data/mode-worlds'/name).read_bytes()
    assert [(row['id'],row['version']) for row in state['archives']['gui']['enabled']][1] == ('nuclear-escalation-loadouts-gui','1.0.2-26309')
    assert [row['id'] for row in state['archives']['game']['enabled']] == [
        'wop-infantry-fix-game', 'wop-custom-air-ai-native-respawn-game', 'wop-custom-air-b52-cruise',
        'wop-nuclear-air-repair', 'wop-nuclear-player-airfields-game', 'wop-naval-ec-moresby-game',
        'wop-decal-fix-game', 'wop-naval-ec-ship-route-fix-game']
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

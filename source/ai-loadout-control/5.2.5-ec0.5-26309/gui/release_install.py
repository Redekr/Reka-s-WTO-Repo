"""Explicit, journaled installation of the pinned WOP 0.9.6 release bundle."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import uuid

import backend_patches
from config_model import TOOL_VERSION


class Cancelled(Exception):
    """The operation was cancelled and live changes were reverted."""


BASE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
LOADER = Path("redekr's fix/WOP-PatchLoader/3.0.0-26309")
PLUGIN = Path("redekr's fix/infantry-plugin")
STATUS = Path('work/infantry-plugin/backend-patches/manifest.json')
PIN = Path('work/controller-release-install.json')
CLIENT_MANIFEST = Path('data/client-build.json')
BASEHIT_OLD = 'd906d8b14d810a40027707f74941e4cf03cf99c22044e48189dde801db381516'
BASEHIT_SHA = '257b80cc1fdf9778b691b5d7a1f729a7dafe9bb40f03268ab1a9bdf3031b61ab'
ARCHIVE_PINS = {kind: f'{kind}SHA256' for kind in ('game', 'gui', 'aces', 'lang', 'char', 'mis')}
VERSION_ARCHIVES = ('game', 'gui', 'aces', 'lang', 'char')
SCHEMA = 'wop-controller-install/1'


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _hash(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _verify_pin(root, relative, expected):
    path = _path(root, relative)
    if not isinstance(expected, str) or len(expected) != 64 or not path.is_file():
        raise ValueError(f'归档或登记记录缺失：{relative}')
    with path.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != expected.lower():
        raise ValueError(f'归档与启动登记不一致：{relative}。请先恢复该归档。')


def _verify_archive_pins(root, manifest, kinds):
    for kind in kinds:
        key = ARCHIVE_PINS[kind]
        if kind in ('lang', 'char') and key not in manifest:
            continue
        _verify_pin(root, Path('client') / f'{kind}.vromfs.bin', manifest.get(key))
    resource = manifest.get('resourceBuild')
    if resource is not None:
        if not isinstance(resource, dict) or not isinstance(resource.get('baseAcesArchive'), str):
            raise ValueError('基础 ACES 归档登记无效。')
        _verify_pin(root, resource['baseAcesArchive'], resource.get('baseAcesSHA256'))


def _bytes(path):
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f'目标不是普通文件：{path}')
    return path.read_bytes()


def _path(root, relative):
    relative = Path(relative)
    if relative.is_absolute() or relative.drive or '..' in relative.parts or not relative.parts:
        raise ValueError(f'无效路径：{relative}')
    result = root / relative
    for parent in (result, *result.parents):
        if parent == root:
            break
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        if parent.is_symlink() or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'不允许链接或联接作为安装目标：{parent}')
    return result


def _save(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.wop-controller-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _stopped():
    if backend_patches.game_running():
        raise RuntimeError('游戏仍在运行；请完全退出游戏和离线启动器后重试。')


@contextmanager
def _lock(root):
    # OS lock releases on process exit. Keep the lock outside the game tree.
    import msvcrt
    locks = Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'WTOfflineControl' / 'locks'
    locks.mkdir(parents=True, exist_ok=True)
    lockfile = locks / (_hash(os.path.normcase(str(root)).encode()) + '.lock')
    with lockfile.open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('这个游戏目录正在执行另一项安装/恢复。') from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _relative(target, base):
    # Different volumes have no common relative path; external backup only.
    try:
        return Path(os.path.relpath(target,base)).as_posix()
    except ValueError:
        return str(target)


EC_GUI = 'wop-naval-ec-moresby-gui'
EC_GUI_SHA = 'ae895ea136efab5cda9aec54cfc7a9268e261fc1da440524c08bd4bf6cd31fb4'
EC_FILES = {
    'bots.py':'ed794e291c0c368153da301b24b3b39c204915f5fa3760ece1cf4a9c9a0bfd46',
    'service.py':'b3852915738d479ce27ec81155b5b53a33eca4be77ab0e6f63b3e577f92a984f',
    'spawn_points.py':'12dee429934245be3b0f2417e4a39840ec8eba233169cd60726c842f2075c36b',
    'maps.py':'92c92d6fc864652707655ce252de1af91ab29e28393051034a63f83f17875308',
    'modes.py':'64d7847910b28a51bcc66bda686e2a3ec472bd01e2db234dfa7a561143bea157',
}

# Diagnostic patches shipped only in 5.0.21-5.0.24. When upgrading a user
# who installed one of those test builds, allow these exact patch records to
# be removed while the clean GUI archive replaces the live one. Other unknown
# patches are still refused.
REMOVED_GUI_PATCHES = {
    'wop-fleet-tactical-ping-gui':
        'e1cd2b7a6cd5d8f9f7f27620c2c13b1c3697d633539692130bcfaa9b4d7fcb7c',
    'wop-fleet-ai-hud-marker-gui':
        '91b62d3cb6c6e6c3784bd75845f4a504282ed6b9fa97bcf433f70c0044a31743',
    'wop-fleet-ai-hud-skip-gui':
        '3136d75a8047edde0b683c475a82b5feb17a49438308faac5993ed257e5f1db4',
}


def _check_bundle(root, work, observed=None):
    assets = BASE / 'release-assets'
    chains = _read(assets / 'patch-chain.json')
    state_path = _path(root, LOADER / 'patches.json')
    state = _read(state_path) if state_path.exists() else {'schema': 'wop-state/1', 'archives': {}}
    if state.get('schema') != 'wop-state/1':
        raise ValueError('不支持当前 PatchLoader 配置格式。')
    if set(chains) != {'game', 'gui', 'mis'}:
        raise ValueError('发布包的归档清单不完整。')
    manifest_bytes = _path(root, CLIENT_MANIFEST).read_bytes()
    client_manifest = json.loads(manifest_bytes.decode('utf-8-sig'))
    _verify_archive_pins(root, client_manifest, ('aces', 'lang', 'char'))
    if observed is not None:
        observed[CLIENT_MANIFEST] = manifest_bytes
    next_manifest = dict(client_manifest)
    changes = backend_patches._bundle_files(BASE / 'payload/backend')
    changes.update({name: (assets / name).read_bytes() for name in ('modes.py', 'maps.py')})
    ec = all(_hash(_bytes(_path(root, Path('backend')/n))) == sha for n,sha in EC_FILES.items())
    for name, hashes in backend_patches.RUNTIME_PREDECESSORS.items():
        data = _bytes(_path(root, Path('backend') / name))
        if data is None or data == changes[name] or (ec and name in EC_FILES and _hash(data)==EC_FILES[name]):
            continue
        base = data.replace(b'\r\n', b'\n').split(b'\n# AI-LOADOUT-COMPAT-HOOK:', 1)[0]
        if not any(_hash(x) in hashes for x in (data, base, base.rstrip(b'\n')+b'\n')):
            raise ValueError(f'检测到未知的 {name}，为保留现有后端，未应用。')
    changes = {Path('backend') / name: data for name, data in changes.items()}
    for name in ('nuclear_escalation_kamchatka.blk', 'nuclear_escalation_south_eastern_city.blk',
                 'nuclear_escalation_archipelago.blk'):
        changes[Path('data/missions') / name] = (assets / name).read_bytes()
    # Naval EC 0.3 native mission/template data.
    for name in ('naval_ec_moresby.blk', 'naval_ec_moresby_b.blk'):
        changes[Path('data/missions') / name] = (
            BASE / 'payload/data/missions' / name).read_bytes()
    for name in ('wop_ec_moresby.blk', 'wop_ec_moresby_b.blk', 'wop_ec_berths.json'):
        changes[Path('data/mode-worlds') / name] = (
            BASE / 'payload/data/mode-worlds' / name).read_bytes()
    for name in ('fx.grp', 'aces.grp', 'riDesc.bin'):
        changes[Path('client/patch/content/base/res') / name] = (assets / 'content-patch/content/base/res' / name).read_bytes()
    store = LOADER / f'controller-pack-{TOOL_VERSION}'
    stamp = datetime.now(timezone.utc).isoformat()
    registry = _path(root, LOADER / 'baselines.json')
    bases = _read(registry) if registry.exists() else {'schema':'wop-baseline/1', 'archives':{}}
    if bases.get('schema') != 'wop-baseline/1' or not isinstance(bases.get('archives'),dict):
        raise ValueError('无法识别 PatchLoader 基线清单，未覆盖。')
    records = _read(assets/'baseline-records.json')
    for kind, chain in chains.items():
        previous = bases['archives'].get(kind)
        if previous and previous.get('sha256') != chain['baselineSHA256']:
            raise ValueError(f'{kind} 已有不同的 PatchLoader 基线，未覆盖。')
        if records[kind]['sha256'] != chain['baselineSHA256']:
            raise ValueError('内置基线记录不匹配。')
        bases['archives'][kind] = {**records[kind], 'capturedUTC': stamp}
        old = state['archives'].get(kind, {})
        known = {e['id'] for e in chain['enabled']} | {'wop-patch-info'}
        unknown = {e['id'] for key in ('enabled', 'lastAppliedEnabled') for e in old.get(key, [])} - known
        if kind == 'gui':
            unknown.discard('wop-diagnostic-basehit-off-gui')
            removable = {
                e.get('id') for key in ('enabled', 'lastAppliedEnabled')
                for e in old.get(key, [])
                if e.get('sha256') == REMOVED_GUI_PATCHES.get(e.get('id'))
            }
            unknown -= removable
            if ec and all(e.get('sha256') == EC_GUI_SHA for key in ('enabled','lastAppliedEnabled')
                          for e in old.get(key,[]) if e.get('id') == EC_GUI):
                unknown.discard(EC_GUI)
        if unknown:
            raise ValueError(f'{kind} 有额外补丁，未覆盖：{", ".join(sorted(unknown))}。请先在 PatchLoader 中停用并应用。')
        rel = Path('client') / f'{kind}.vromfs.bin'
        live_hash = _hash(_bytes(_path(root, rel)))
        if not live_hash:
            raise ValueError(f'{kind} 归档缺失或不完整；未覆盖。')
        original = (assets / f'{kind}-baseline.vromfs.bin').read_bytes()
        final = (assets / f'{kind}.vromfs.bin').read_bytes()
        if (_hash(original), _hash(final)) != (chain['baselineSHA256'], chain['lastOutputSHA256']):
            raise ValueError(f'{kind} 发布资源校验失败。')
        changes[LOADER / f'baselines/{kind}/{chain["baselineSHA256"]}.vromfs.bin'] = original
        changes[rel] = final
        for row in chain['enabled']:
            name = row['path']
            patch = (assets / name).read_bytes()
            if _hash(patch) != row['sha256']:
                raise ValueError(f'补丁校验失败：{name}')
            dest = store / name
            changes[dest] = patch
            row['path'] = dest.relative_to(LOADER.parent).as_posix()
        state['archives'][kind] = {**old, **chain, 'updatedUTC': stamp, 'lastSyncedUTC': stamp,
            'lastAppliedEnabled': [{k: row[k] for k in ('id', 'sha256')} for row in chain['enabled']]}
        key = ARCHIVE_PINS[kind]
        if key not in client_manifest:
            raise ValueError(f'启动登记缺少 {key}。')
        next_manifest[key] = chain['lastOutputSHA256']
    basehit = (BASE / 'release-assets/basehit-runtime/wto_native.dll').read_bytes()
    basehit_sha = _hash(basehit)
    if basehit_sha != BASEHIT_SHA:
        raise ValueError('BaseHit v2 运行库校验失败。')
    runtime_path = Path('bin/wto_native.dll')
    live_runtime = _bytes(_path(root, runtime_path))
    runtime_pins = client_manifest.get('modeARuntimeBinaries') or {}
    if not live_runtime or _hash(live_runtime) not in (BASEHIT_OLD, BASEHIT_SHA):
        raise ValueError('原生运行库缺失或版本未知，已停止且未覆盖。')
    if runtime_pins.get('wto_native.dll') != _hash(live_runtime):
        raise ValueError('原生运行库与清单登记不一致，未覆盖。')
    if observed is not None:
        observed[runtime_path] = live_runtime
        observed[LOADER / 'patches.json'] = _bytes(state_path)
    next_manifest['modeARuntimeBinaries'] = {**runtime_pins, 'wto_native.dll': basehit_sha}
    changes[runtime_path] = basehit
    plugin = BASE / 'bundled-plugin'
    for path in (plugin/'wop_infantry_plugin').rglob('*.py'):
        if '__pycache__' not in path.parts:
            changes[PLUGIN / path.relative_to(plugin)] = path.read_bytes()
    for name in ('vehicle-presets.json', 'aircraft-presets.json', 'fixedWingUses.txt'):
        if (plugin / name).is_file() and (name != 'fixedWingUses.txt' or not (root / PLUGIN / name).exists()):
            changes[PLUGIN / name] = (plugin / name).read_bytes()
    changes[STATUS] = _json({'toolVersion': TOOL_VERSION, 'backendVersion': TOOL_VERSION, 'updated': stamp,
                             'source': 'controller-release-transaction'})
    changes[LOADER / 'baselines.json'] = _json(bases)
    changes[LOADER / 'patches.json'] = _json(state)
    # Register only the verified output of our patch chain, once, after all
    # archive writes. Preserve the old bytes when the pins already agree.
    changes[CLIENT_MANIFEST] = manifest_bytes if next_manifest == client_manifest else _json(next_manifest)
    # Keep the recovery pointer available before the first game-file write.
    return {PIN: _json({'manifest': _relative(work/'install-manifest.json',root)}), **changes}


def _remove_dirs(root, dirs):
    for rel in sorted(dirs, key=lambda x: len(Path(x).parts), reverse=True):
        path = _path(root, rel)
        try:
            path.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            if not path.is_dir() or not any(path.iterdir()):
                raise


def _apply(root, plan, checkpoint, manifest, rollback_dirs=(), commit=lambda: None):
    applied = []
    try:
        for path, before, after in plan:
            checkpoint(f'处理 {path.relative_to(root)}')
            _stopped()
            if _bytes(path) != before:
                raise RuntimeError(f'操作期间文件被外部更改：{path}')
            applied.append((path, before, after))
            _save(path, after)
        checkpoint('校验完成，提交事务')
        _stopped()
        if any(_bytes(path) != after for path, _before, after in plan):
            raise RuntimeError('提交校验失败：安装目标与预期不一致。')
        commit()
    except BaseException:
        errors = []
        for path, before, after in reversed(applied):
            try:
                now = _bytes(path)
                if now != before:
                    if now != after:
                        raise RuntimeError('文件已被外部修改')
                    _save(path, before)
            except Exception as exc:
                errors.append(f'{path}: {exc}')
        try:
            _remove_dirs(root, rollback_dirs)
        except OSError as exc:
            errors.append(str(exc))
        if errors:
            raise RuntimeError(f'自动恢复未完成，保留备份清单 {manifest}\n' + '\n'.join(errors))
        raise


def install(root, backup_parent, checkpoint):
    root = Path(root).resolve(strict=True)
    parent = Path(backup_parent).resolve()
    if parent == root or root in parent.parents:
        raise ValueError('请选择游戏目录之外的备份位置。')
    with _lock(root):
        _stopped()
        checkpoint('检查游戏版本和备份位置')
        existing = _read(_path(root, CLIENT_MANIFEST))
        if existing.get('clientVersion') != '2.63.0.9' or any(existing.get('archiveVersions', {}).get(k) != '2.63.0.9' for k in VERSION_ARCHIVES):
            raise ValueError('仅支持 WOP 0.9.6 / 客户端 2.63.0.9。')
        if (root/PIN).exists():
            previous = (root / _read(root/PIN)['manifest']).resolve()
            if previous.is_file() and _read(previous).get('state') in ('prepared', 'rolling_back'):
                raise RuntimeError(f'检测到上次中断，请先恢复：{previous}')
        work = parent / (f'WOP-{TOOL_VERSION}-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8])
        observed = {}
        changes = _check_bundle(root, work, observed)
        manifest = work / 'install-manifest.json'
        rows, plan, dirs = [], [], set()
        for i, (rel, after) in enumerate(changes.items()):
            checkpoint(f'备份 {rel}')
            path = _path(root, rel)
            before = _bytes(path)
            if rel in observed and before != observed[rel]:
                raise RuntimeError(f'预检后文件被外部更改：{path}')
            if before == after:
                continue
            for folder in path.parents:
                if folder == root or folder.exists():
                    break
                dirs.add(folder.relative_to(root).as_posix())
            old = f'original/{i:03}' if before is not None else None
            if old:
                _save(work / old, before)
                if _hash(_bytes(work/old)) != _hash(before):
                    raise OSError(f'备份校验失败：{rel}')
            rows.append({'path': rel.as_posix(), 'backup': old, 'before': _hash(before), 'after': _hash(after)})
            plan.append((path, before, after))
        journal = dict(schema=SCHEMA, root=_relative(root,work), state='prepared', entries=rows, directories=sorted(dirs))
        _save(manifest, _json(journal))
        def commit():
            if _bytes(_path(root, CLIENT_MANIFEST)) != changes[CLIENT_MANIFEST]:
                raise RuntimeError('提交前启动登记被外部更改。')
            if _hash(_bytes(_path(root, Path('bin/wto_native.dll')))) != BASEHIT_SHA:
                raise RuntimeError('提交前原生运行库校验失败。')
            _verify_archive_pins(root, _read(_path(root, CLIENT_MANIFEST)), ARCHIVE_PINS)
            _save(manifest, _json({**journal, 'state': 'installed'}))
        try:
            _apply(root, plan, checkpoint, manifest, dirs, commit)
        except BaseException:
            if all(_hash(_bytes(path)) == _hash(before) for path, before, _ in plan):
                journal['state'] = 'reverted'
                _save(manifest, _json(journal))
            raise
        return manifest


def restore(root, manifest, checkpoint):
    root = Path(root).resolve(strict=True)
    manifest = Path(manifest).resolve(strict=True)
    with _lock(root):
        _stopped()
        doc = _read(manifest)
        if doc.get('schema') != SCHEMA or (manifest.parent / doc['root']).resolve() != root:
            raise ValueError('恢复清单不属于这个游戏目录。')
        plan = []
        for row in reversed(doc['entries']):
            checkpoint(f'核验 {row["path"]}')
            target = _path(root, row['path'])
            before = _bytes(_path(manifest.parent, row['backup'])) if row['backup'] else None
            now = _bytes(target)
            if _hash(before) != row['before']:
                raise RuntimeError(f'备份损坏：{target}')
            if now == before:
                continue
            if _hash(now) != row['after']:
                raise RuntimeError(f'文件安装后已修改，请先备份或恢复为安装版本：{target}')
            plan.append((target, now, before))
        def commit():
            _remove_dirs(root, doc.get('directories', []))
            _save(manifest, _json({**doc, 'state': 'restored'}))
        _apply(root, plan, checkpoint, manifest, commit=commit)

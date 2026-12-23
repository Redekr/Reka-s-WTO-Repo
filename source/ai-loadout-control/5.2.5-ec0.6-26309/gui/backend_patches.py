"""Keep the WOP backend fixes in sync with the controller.

The gameplay backend is not a .woppatch archive, so a controller update or a
normal-start-hook restore can leave an older ``backend/*.py`` behind.  The
controller therefore ships exact copies of the fixed backend modules and
writes them back with a byte-exact backup whenever it loads a game directory.

Why full files instead of text patches:
  * service.py already contains several independent fixes (custom-room
    interruption, hangar cleanup and command diagnostics);
  * task_actor_roster.py needs the custom-room BR clamp;
  * custom_battles.py / custom_battle_rules.py must stay on the clean
    (non-normalising) team logic.

A missing or mismatched file is copied wholesale.  This is idempotent: files
with identical bytes are skipped.  The game must not be running while files
are replaced.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# Game process names used by the WOP client.
GAME_PROCESS_NAMES = ("aces.exe", "WarThunderOffline.exe")

# Modules owned by this controller. Runtime modules live in payload/ and
# are installed with the same hooks as the manual compatibility installer.
BACKEND_FILES = (
    "service.py",
    "task_actor_roster.py",
    "custom_battles.py",
    "custom_battle_rules.py",
    "modifications.py",
)
RUNTIME_FILES = ("ai_loadout_compat.py", "spawn_points.py", "bots.py")
# 2.63.0.9 clean runtime inputs
RUNTIME_PREDECESSORS = {
    'bots.py': {'4392a55511fd0a96a63d8ec47d41ef5e5f627bea13b0870ff44a7de9cf8abeee',
                '763a119386be4f43d8853dd845f24b6c994deb127f371d878a9a95a1c8612020',  # 5.0.8 installed
                '88aebd568291caa00fc760c094d7a0bb56544a2874922073c02dc14cf58857ba',  # 5.0.9 installed
                'c7b980502f1920800584cabf5f98de5f1aeaf85198f9a7f3ada58cc466bd46e5',
                '3114c9d5a6ec2840dc21668e2471e6298ebb62813f3d1aa73cf079de7ff77c3c',  # 5.0.11
                'fa10279efb29e3bd96a95d2601c2456a6dc90802b3aced725817a041ca392f8b',  # 5.0.12
                'ed794e291c0c368153da301b24b3b39c204915f5fa3760ece1cf4a9c9a0bfd46',  # 5.0.11 + EC
                'a6c6c50b0aef2f70027e4890162a08bc8459c84458afe0cfed9510ad27b7630b',  # 5.0.13 / 5.0.14
                '8d078ad82f3729e9eaf2d8a1db6e4c3a684cb84e879d18623baf3310c01cdf9a',  # 5.0.15-5.0.17
                'e2e562b91421ee9a6ef0fd77a6097457f8a8ad45f3ef205a328823f20160428b',  # 5.0.18 installed
                'b00d35a8fdb00a5fcdbe3a3599ecc73f35f42e23a2c7a719606254c3f7e544e1',  # 5.0.19 installed
                '07bcbaf609e0ec3ffda9547c4af50583302caecf6c8cb10e63c0b2fac9c22b39',  # 5.2.0 clean source
                '76d1d34d4606d10350f8b36b7df35f7140b104544f9752beb72dabe549ac4233',  # 5.2.0
                '366d523c5b71c311eb297dc393914e1c70befb44a09e3cbcbb6af7e44c9e096a',  # 5.2.2 installed (with hook)
                'e929bbc961d01b11eb99e3a07b91e8094e3f1a214358eea51d527bc174d0519b'},  # 5.2.2 installed (base)
    'spawn_points.py': {'4348aae0325953f7d5252d7f0a4ff1174e54bd59db1868d6878ccc8222559449',
                        '12dee429934245be3b0f2417e4a39840ec8eba233169cd60726c842f2075c36b',
                        '1be32fc042d271a29c913dd20da8507fc1568312feb47c154ec7381fedd8b386'},
    'service.py': {'14eb200591d2639fc3643452b487cabaac10639d0246d3af30deea473c4ba5ed',
                   '84ed73e1704de56820626b53fc2bb0c13ec3f6c946f385fd9459a0654e4eff18',
                   'b3852915738d479ce27ec81155b5b53a33eca4be77ab0e6f63b3e577f92a984f',
                   '4154a7aeada48a1f79959e5f6649bbfaf2f6466dd76a302dac5ad3fd701656a5',
                   '8b54c68c03ea9f33ff824d94c248e332291b0372552f2091d4e420ec2886c18b',
                   '45665b67e3104dffa5059c43d2dc7d25e105730831251b13b1d5e4042f58bec3',
                   '061947fa06b50932b66b9fe2e1c9c3cae7436a01168d0011b77625b3f5254d0e',
                   '5184c7cf9badaa60276e761f2fd29e06e0d62a5c216b785ab7abd92ec801a73d'},  # 5.0.17 / 5.0.18 + EC 0.3
    'task_actor_roster.py': {'203f918ddd3456fd3616dcb1841a6eb3fccbd4401edc8dd128aa94973421bd4c',
                             '1626fddf22ae6d8d1c51b9fc03fc19da54b51e7bb1ea9f600a7f6006008bab56'},  # 5.2.2
    'custom_battles.py': {'67ab016643e85fb383d92eedd60a467ba2339b40a7f85bab5f3ab964a8af76c5',
                         '7ca0e1463c21170d7b98c4ede15002813595162899d885981233427718576257',
                         '9bd414360670b5e89b310f2309e5a8b394ed63afea6465490dbf6f953913ab6e'},
    'custom_battle_rules.py': {'c8be18313e9989ba811dc859256ec47a1d085a7de51455d874245bde42d9ec83',
                               '4fd584dfc31907a109c6a0409046b2c190662f7130baad5d3880d0c2df30546b',
                               '88198b4d4eb42c38f66461ff256623a27332fc41c0c297dab012f113abd17490',
                               'a273931c8f3c5ac6e394a32a2c7820facb88b2c0c2f6b0051773b97eb2d22f4e',
                               '517f91c570437b0d182f5907c3b6d13712d3f6683391c7c31c5dc7a7d61c5af7'},  # 5.2.2
    'modifications.py': {'c19d31f535723e0d065a08581f7fed2a1f03c87aa9b6700e5fb88e2cc108ef4b',
                         '4d7e314bfdb6b7283069c3e7d9a012bc84081251c5436d77a00164d154f8d074'},  # 5.2.2
    'maps.py': {'9972c3be78da080df00eab7c3ef49d64806db44317eda64d64e9b593d8804325',
                '08883be453ce4df79775d284e2b4ec238814ac2bb912d61a6792cb4caf80a4f1',
                '500809ec0846811f279f00681bb2d2b66ef3bbe0191703aaadea894c56b10069',
                '0e00dff9bf4fd8a2fd710c9eb801e82c67ec350ad6f14772feee346c5639fe2a',
                '92c92d6fc864652707655ce252de1af91ab29e28393051034a63f83f17875308',
                '6e5788980124bcd0422507316ce6ae07e15d8b9010c62c92800ae6ce242aaedd',
                '40e942d8ec7c38f77cf82d87542eee242c5effb34261357076044817a7921583'},  # 5.2.2
    'modes.py': {'cb05eb36afda8a9d055ebbbbda992bacd14ad984f0ed4fd779e77f1b4f47d1a5',
                 '7e2876f8d640e2b3e62902d532b3187f11fc2aadde381a01cafab7fe604ae790',
                 'b326323f2e2762ff266e484ba8a74217aa632a3aef03f4e32f988b626aea662f',
                 '64d7847910b28a51bcc66bda686e2a3ec472bd01e2db234dfa7a561143bea157',
                 '5d6273d946af552b356712181111f87be08835f061d0396ad34cdbcf6e3faeee'},  # 5.2.2
}

MANIFEST_NAME = "manifest.json"
BACKUP_DIR_NAME = "backup"


def _game_running() -> bool:
    """Return True while the client has the backend modules mapped."""
    for name in GAME_PROCESS_NAMES:
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            if name.lower() in (result.stdout or "").lower():
                return True
        except (OSError, subprocess.SubprocessError):
            # tasklist is unavailable: do not risk touching files that might
            # be open, but let the caller see a clear error instead of a crash.
            return True
    return False


def game_running() -> bool:
    """Public game-process check for controller UI actions."""
    return _game_running()


def _payload_backend_dir() -> Path:
    """Locate payload/backend both in source tree and in a PyInstaller EXE."""
    candidates = []
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        candidates.append(Path(frozen_root) / "payload" / "backend")
    candidates.extend((
        Path(__file__).resolve().parents[1] / "payload" / "backend",
        Path(sys.executable).resolve().parent / "payload" / "backend",
    ))
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("控制器缺少 payload/backend 后端文件")


def _sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _write_atomic(target: Path, data: bytes) -> None:
    temporary = target.with_name(target.name + ".tmp-controller")
    temporary.write_bytes(data)
    temporary.replace(target)


def _bundle_files(source_dir: Path) -> dict[str, bytes]:
    from compat import BOTS_HOOK, SPAWN_HOOK

    files = {name: (source_dir / name).read_bytes() for name in BACKEND_FILES}
    hooks = {"bots.py": BOTS_HOOK, "spawn_points.py": SPAWN_HOOK}
    for name in RUNTIME_FILES:
        data = (source_dir.parent / name).read_bytes()
        if name in hooks:
            if not data.endswith(b"\n"):
                data += b"\n"
            data += hooks[name].encode("utf-8")
        files[name] = data
    return files


def backend_version() -> str:
    """Version of the standard-backend bundle shipped with this controller."""
    try:
        from config_model import TOOL_VERSION

        return TOOL_VERSION
    except Exception:  # noqa: BLE001
        return "unknown"


def _backup(root: Path, target: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = root / "work" / "infantry-plugin" / "backend-patches" / BACKUP_DIR_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{target.name}.bak-{stamp}"
    shutil.copy2(target, backup)
    return backup


def ensure(root) -> dict:
    """Synchronise the controller's backend modules into a WOP game directory.

    Returns a result dict.  ``skipped`` is set (and no file is changed) when
    the game is running; callers are expected to surface that value instead of
    silently ignoring it.
    """
    root = Path(root)
    if _game_running():
        return {"skipped": "游戏正在运行"}

    source_dir = _payload_backend_dir()
    target_dir = root / "backend"
    if not target_dir.is_dir():
        raise FileNotFoundError(f"游戏目录缺少 backend: {target_dir}")

    # Resolve the whole bundle before overwriting anything or stamping a version.
    files = _bundle_files(source_dir)
    for name, known in RUNTIME_PREDECESSORS.items():
        target = target_dir / name
        if target.is_file():
            previous = target.read_bytes()
            base = previous.split(b"\n# AI-LOADOUT-COMPAT-HOOK:", 1)[0]
            normalized = base.replace(b"\r\n", b"\n")
            candidates = (previous, base, normalized, normalized.rstrip(b"\n") + b"\n")
            if (previous != files[name] and base != (source_dir.parent / name).read_bytes()
                    and not any(hashlib.sha256(candidate).hexdigest() in known for candidate in candidates)):
                raise ValueError(f"{name} 不是已知的 WOP 0.9.6 后端版本，已停止自动同步以保留现有文件")
    results = []
    for name, source_bytes in files.items():
        target = target_dir / name
        if target.is_file() and target.read_bytes() == source_bytes:
            results.append({"name": name, "status": "already"})
            continue
        if target.is_file():
            backup = _backup(root, target)
        else:
            backup = None
        _write_atomic(target, source_bytes)
        results.append({
            "name": name,
            "status": "synced",
            "backup": str(backup) if backup else None,
            "sha256": hashlib.sha256(source_bytes).hexdigest(),
        })

    manifest_path = root / "work" / "infantry-plugin" / "backend-patches" / MANIFEST_NAME
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    version = backend_version()
    manifest = {
        "updated": datetime.now().isoformat(timespec="seconds"),
        "source": str(source_dir),
        "backendVersion": version,
        "toolVersion": version,
        "result": results,
    }
    _write_atomic(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return {"files": results, "version": version}


def sync_state(root) -> dict:
    """Describe the installed standard backend and the bundled one.

    Only the manifest identifies the release; several can ship identical files.
    """
    root = Path(root)
    version = backend_version()
    state = {
        "bundleVersion": version,
        "installedVersion": None,
        "matches": False,
        "mismatches": [],
        "manifestVersion": None,
    }
    manifest_path = root / "work" / "infantry-plugin" / "backend-patches" / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        manifest = {}
    if isinstance(manifest, dict):
        manifest_version = manifest.get("backendVersion") or manifest.get("toolVersion")
        if isinstance(manifest_version, str) and manifest_version.strip():
            state["installedVersion"] = state["manifestVersion"] = manifest_version.strip()
    try:
        files = _bundle_files(_payload_backend_dir())
        for name, data in files.items():
            target = root / "backend" / name
            if not target.is_file() or target.read_bytes() != data:
                state["mismatches"].append(name)
    except OSError:
        state["mismatches"].append("读取失败")
    state["filesMatch"] = not state["mismatches"]
    state["matches"] = state["filesMatch"] and state["installedVersion"] == version
    return state


def _chain_status(root, loader, kind, bundle, archive):
    required = bundle['enabled']
    enabled = archive.get('enabled', [])
    applied = archive.get('lastAppliedEnabled', [])
    if not isinstance(enabled, list) or not isinstance(applied, list) or not required:
        raise ValueError('补丁清单无效')
    if not enabled and not applied:
        return '未安装'
    fields = ('id', 'version', 'sha256')
    if (len(enabled) < len(required) or any(
            row.get(key) != expected[key] for row, expected in zip(enabled, required) for key in fields)):
        return '内置链不符'
    extra = enabled[len(required):]
    if extra and (kind != 'gui' or [row['id'] for row in extra] != ['nuclear-loadout-tool-active-gui']):
        return '额外补丁'
    if ([(row['id'], row['sha256']) for row in enabled] !=
            [(row['id'], row['sha256']) for row in applied]):
        return '尚未应用'
    for row in enabled[:len(required)]:
        # PatchLoader stores relative paths from the parent of its version directory.
        path = loader.parent / row['path']
        if not path.is_file() or _sha256(path) != row['sha256']:
            return '补丁文件不符'
    output = archive.get('lastOutputSHA256')
    if (not output or (not extra and output != bundle['lastOutputSHA256']) or
            _sha256(root / 'client' / f'{kind}.vromfs.bin') != output):
        return '归档不符'
    return '已同步（含核挂载）' if extra else '已同步'


def wop_state(root) -> dict:
    """Read enabled, applied and on-disk WOP chains without invoking PatchLoader."""
    from release_install import BASE, LOADER, BASEHIT_SHA, CLIENT_MANIFEST

    root = Path(root)
    loader = root / LOADER
    try:
        config = json.loads((loader / 'patches.json').read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {'matches': False, 'status': '未安装', 'details': ''}
    except (OSError, ValueError):
        return {'matches': False, 'status': '待同步', 'details': 'PatchLoader 配置读取失败'}
    try:
        if config['schema'] != 'wop-state/1':
            raise ValueError('配置格式不支持')
        chains = json.loads((BASE / 'release-assets/patch-chain.json').read_text(encoding='utf-8-sig'))
        results = {kind: _chain_status(root, loader, kind, chains[kind], config['archives'].get(kind, {}))
                   for kind in ('game', 'gui', 'mis')}
        pins = json.loads((root / CLIENT_MANIFEST).read_text(encoding='utf-8-sig'))
        paired = (pins['modeARuntimeBinaries']['wto_native.dll'] == BASEHIT_SHA
                  and _sha256(root / 'bin/wto_native.dll') == BASEHIT_SHA
                  and pins['guiSHA256'] == config['archives']['gui']['lastOutputSHA256'])
        results['BaseHit v2'] = '已同步' if paired else '运行库或登记不匹配'
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {'matches': False, 'status': '待同步', 'details': '补丁清单或归档读取失败'}
    matches = all(value.startswith('已同步') for value in results.values())
    missing = all(value == '未安装' for value in results.values())
    return {'matches': matches, 'status': '已同步' if matches else '未安装' if missing else '待同步',
            'details': ' · '.join(f'{key} {value}' for key, value in results.items())}

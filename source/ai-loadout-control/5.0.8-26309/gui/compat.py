"""Reversible compatibility layer for the WTO air-AI v1.1 package.

The package replaces backend/bots.py and backend/spawn_points.py.  This module
backs those two files up, installs ``ai_loadout_compat.py`` and appends small
hook blocks to the package files.  Uninstalling restores the byte-identical
backups, removes the module and the manifest, so the game returns to the
package state with no leftovers.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

MANIFEST_NAME = "ai-loadout-compat.json"
MODULE_NAME = "ai_loadout_compat.py"
HOOK_MARKER = "# AI-LOADOUT-COMPAT-HOOK:"
BACKUP_SUFFIX = ".bak-ai-loadout-compat-"
COMPAT_VERSION = "1.9"

# 已适配的整合包版本。只认精确 SHA-256，避免把原版/其它 mod 误判。
MOD_PROFILES = (
    {
        "id": "wop-096-stock",
        "label": "WOP 0.9.6 原版后端（bots.py / spawn_points.py）",
        "files": {
            "backend/bots.py": "5d2fe1b666d829d65cb9785140cdb080f6e299d185fd01877e4d7170f6b3c3a1",
            "backend/spawn_points.py": "3c13577b6726201e765a13974c6f6dae9e9082510a3f922f4dc3a3972824044c",
        },
    },
    {
        "id": "wto-ai-v1.1",
        "label": "空战AI增强 + 陆战AI增强 整合包 v1.1",
        "files": {
            "backend/air_bots.py": "b260741f6c9af993d2eb3eb2bc070ec1afadacacdb60370c6a76d8bcc311a19a",
            "backend/bots.py": "bf422aa48a6a1b0dbb67f23c0ac566d1f0534756755f2cf749e53d0cd7a04397",
            "backend/ground_player_ai.py": "bb0a79e3ebe7fc315230beea6bc3f1304fd13ee5716fca358f4b54800dc51f71",
            "backend/spawn_points.py": "bf864d03ec474c5ae6fb73e9c405b69c120a35cf5028d0305221ecd456d48ec9",
            "backend/modes.py": "cc7142a52807c351d5f39f2a9d94ec85a750d31182511a63d1b0edfaa47da689",
            "backend/service.py": "6f52f5184c90e819d2899b8932f70ea5443e9069e78edaaa67e48f4758a4712c",
        },
    },
    {
        "id": "wop-mergepack-v1.2",
        "label": "WOP MergePack v1.2（空战AI v1.3 + 陆战AI v2.2）",
        "files": {
            "backend/air_bots.py": "cc4e2ef99efa12ab9d3e7592b6b4498c00d5682edd75070fcee92eb02272d8d5",
            "backend/bots.py": "bf422aa48a6a1b0dbb67f23c0ac566d1f0534756755f2cf749e53d0cd7a04397",
            "backend/ground_player_ai.py": "c6e87cf2294cd279ce749770183c919674a9dc971394a732a9f9cdfb4cf15ac9",
            "backend/spawn_points.py": "5ac16cbee64a0e2c6cd69d49cdc9d7895d2037cbd5de219dbea1ccfeb9032246",
            "backend/modes.py": "cc7142a52807c351d5f39f2a9d94ec85a750d31182511a63d1b0edfaa47da689",
            "backend/service.py": "f9eaeae9e957248cd8cd34e4d050b04a4f8cadec7334f8b316d637398bfa71de",
        },
    },
    {
        "id": "wop-mergepack-v1.6c17",
        "label": "WOP MergePack v1.6c17（空战AI v1.3 + 陆战AI v2.2）",
        "files": {
            "backend/air_bots.py": "cc4e2ef99efa12ab9d3e7592b6b4498c00d5682edd75070fcee92eb02272d8d5",
            "backend/bots.py": "bf422aa48a6a1b0dbb67f23c0ac566d1f0534756755f2cf749e53d0cd7a04397",
            "backend/ground_player_ai.py": "c6e87cf2294cd279ce749770183c919674a9dc971394a732a9f9cdfb4cf15ac9",
            "backend/maps.py": "497b6fa96e07c613ec2e5bb38a87adb151d47c39ac445b4cc8f8616cca40befe",
            "backend/modes.py": "cc7142a52807c351d5f39f2a9d94ec85a750d31182511a63d1b0edfaa47da689",
            "backend/service.py": "b8133d19606bcbfeea5f4c931a8e863ce4c285e362a03b41d5e54d3473bb7e7b",
            "backend/spawn_points.py": "5ac16cbee64a0e2c6cd69d49cdc9d7895d2037cbd5de219dbea1ccfeb9032246",
            "backend/support_control.py": "11ce816a467b2d3907f39fa73d410fb6e82bba63aa3cab82e8a7ec3e82eed0cf",
            "backend/task_actor_roster.py": "5394cd5c787cf23b51388d6eeb54f52c18690aad9a27bf13a61722569a184462",
        },
    },
)
MOD_FILES = MOD_PROFILES[0]["files"]
MOD_LABEL = "WOP 0.9.6 原版后端（兼容层安装目标）"

BOTS_HOOK = """
# AI-LOADOUT-COMPAT-HOOK: v1 bots
# Installed by 离线战局控制台 4.1.0; uninstall with the tool to restore this file.
try:
    import ai_loadout_compat
    ai_loadout_compat.install(globals())
except Exception:
    pass
"""
SPAWN_HOOK = """
# AI-LOADOUT-COMPAT-HOOK: v1 spawn_points
# Installed by 离线战局控制台 4.1.0; uninstall with the tool to restore this file.
try:
    import ai_loadout_compat
    ai_loadout_compat.install_spawn(globals())
except Exception:
    pass
"""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def mod_state(root) -> dict:
    """Detect a supported package by exact hashes; tolerate unknown/new versions."""
    root = Path(root)
    all_found = {}
    matching_all = []
    supported_profile = None
    for profile in MOD_PROFILES:
        found = {}
        matching = []
        for rel, expected in profile["files"].items():
            path = root / rel
            if not path.is_file():
                continue
            actual = _sha256(path)
            found[rel] = {"sha256": actual, "expected": expected, "match": actual == expected}
            if actual == expected:
                matching.append(rel)
        for rel, item in found.items():
            all_found.setdefault(rel, item)
        matching_all.extend(rel for rel in matching if rel not in matching_all)
        if supported_profile is None and set(matching) == set(profile["files"]):
            supported_profile = profile
    # An installed compatibility layer modifies bots.py/spawn_points.py, so
    # their original hashes no longer match.  Detect the hooks as an installed
    # stock profile instead of falling back to the ordinary payload installer.
    try:
        hooks_installed = (
            (root / "backend" / "bots.py").is_file()
            and (root / "backend" / "spawn_points.py").is_file()
            and HOOK_MARKER in (root / "backend" / "bots.py").read_text(encoding="utf-8", errors="replace")
            and HOOK_MARKER in (root / "backend" / "spawn_points.py").read_text(encoding="utf-8", errors="replace")
        )
    except OSError:
        hooks_installed = False
    if hooks_installed and supported_profile is None:
        return {
            "present": True,
            "supported": True,
            "label": "WOP 0.9.6 兼容层（已安装）",
            "profile": "wop-096-stock",
            "files": all_found,
            "matching": matching_all,
        }
    # Stock WOP also ships backend/air_bots.py and backend/ground_player_ai.py,
    # so only exact package hashes count; some files may be shared between packs.
    present = bool(matching_all) or bool(supported_profile)
    return {
        "present": present,
        "supported": supported_profile is not None,
        "label": supported_profile["label"] if supported_profile else "",
        "profile": supported_profile["id"] if supported_profile else "",
        "files": all_found,
        "matching": matching_all,
    }


def manifest_path(root) -> Path:
    return Path(root) / "data" / MANIFEST_NAME


def read_manifest(root) -> dict | None:
    path = manifest_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def compat_state(root) -> dict:
    root = Path(root)
    state = mod_state(root)
    manifest = read_manifest(root)
    installed = False
    if manifest and (root / "backend" / "bots.py").is_file() and (root / "backend" / "spawn_points.py").is_file():
        bots_text = (root / "backend" / "bots.py").read_text(encoding="utf-8", errors="replace")
        spawn_text = (root / "backend" / "spawn_points.py").read_text(encoding="utf-8", errors="replace")
        installed = (HOOK_MARKER in bots_text and HOOK_MARKER in spawn_text
                     and (root / "backend" / MODULE_NAME).is_file())
    return {**state, "installed": installed, "manifest": manifest,
            "stale": bool(manifest and not installed),
            "version": manifest.get("compatVersion") if manifest else None}


def module_hash(root) -> str | None:
    path = Path(root) / "backend" / MODULE_NAME
    return _sha256(path) if path.is_file() else None


def payload_module_hash(payload_dir) -> str | None:
    path = Path(payload_dir) / MODULE_NAME
    return _sha256(path) if path.is_file() else None


def needs_upgrade(root, payload_dir) -> bool:
    state = compat_state(root)
    if not state["installed"]:
        return False
    installed = module_hash(root)
    payload = payload_module_hash(payload_dir)
    return bool(installed and payload and installed != payload)


def _check_game_running() -> None:
    """Best-effort guard: package files must not be rewritten while in use."""
    if os.environ.get("AI_LOADOUT_COMPAT_SKIP_RUNNING_CHECK") == "1":
        return
    try:
        import subprocess

        output = subprocess.run(["tasklist", "/FI", "IMAGENAME eq aces.exe"],
                                capture_output=True, text=True, timeout=10)
    except (FileNotFoundError, OSError, ValueError):
        return
    if "aces.exe" in (output.stdout or "").lower():
        raise ValueError("检测到游戏正在运行（aces.exe），请先关闭游戏再安装/卸载兼容补丁。")


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp-ai-loadout")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def install_compat(root, payload_dir) -> dict:
    """Install the compatibility module + hooks, with byte-exact backups."""
    root = Path(root)
    payload_dir = Path(payload_dir)
    module_source = payload_dir / MODULE_NAME
    if not module_source.is_file():
        raise ValueError(f"程序目录缺少兼容模块：{module_source}")
    current = compat_state(root)
    if current["installed"]:
        raise ValueError("兼容补丁已经安装；如需重装，请先卸载。")
    mod = mod_state(root)
    if not mod["present"]:
        raise ValueError("没有检测到空战AI增强/合并包，普通安装请点「安装补丁」。")
    if not mod["supported"]:
        raise ValueError("检测到整合包，但版本不在已适配列表（v1.1 / WOP MergePack v1.2）；"
                         "为避免弄坏，已停止安装。")
    _check_game_running()
    for rel in ("backend/bots.py", "backend/spawn_points.py"):
        path = root / rel
        text = path.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER in text:
            raise ValueError(f"{rel} 已存在兼容钩子但没有有效安装记录，请先手动检查。")
    module_target = root / "backend" / MODULE_NAME
    if module_target.exists() and not read_manifest(root):
        raise ValueError(f"backend\\{MODULE_NAME} 已存在但没有任何安装记录，请先手动检查。")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backups = {}
    originals = {}
    target_bots = root / "backend" / "bots.py"
    target_spawn = root / "backend" / "spawn_points.py"
    for rel, target, hook in (("backend/bots.py", target_bots, BOTS_HOOK),
                              ("backend/spawn_points.py", target_spawn, SPAWN_HOOK)):
        original = target.read_bytes()
        originals[rel] = original
        backup = target.with_name(target.name + BACKUP_SUFFIX + stamp)
        if backup.exists():
            backup = target.with_name(target.name + BACKUP_SUFFIX + stamp + "-reinstall")
        backup.write_bytes(original)
        backups[rel] = backup
    try:
        shutil.copy2(module_source, module_target)
        for rel, target, hook in (("backend/bots.py", target_bots, BOTS_HOOK),
                                  ("backend/spawn_points.py", target_spawn, SPAWN_HOOK)):
            text = originals[rel].decode("utf-8")
            if not text.endswith("\n"):
                text += "\n"
            text += hook
            _write_atomic(target, text.encode("utf-8"))
        manifest = {
            "schemaVersion": 1,
            "compatVersion": COMPAT_VERSION,
            "toolVersion": _tool_version(),
            "mod": mod["label"] or MOD_LABEL,
            "modProfile": mod.get("profile", ""),
            "installedAt": datetime.now().isoformat(timespec="seconds"),
            "stamp": stamp,
            "module": f"backend/{MODULE_NAME}",
            "moduleSHA256": _sha256(module_target),
            "files": {
                rel: {"backup": str(backups[rel].relative_to(root)).replace("\\", "/"),
                      "originalSHA256": hashlib.sha256(originals[rel]).hexdigest()}
                for rel in backups
            },
        }
        _write_atomic(manifest_path(root), json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        return {"module": module_target, "backups": list(backups.values()), "manifest": manifest_path(root)}
    except Exception:
        for rel, target in (("backend/bots.py", target_bots),
                            ("backend/spawn_points.py", target_spawn)):
            if rel in originals:
                _write_atomic(target, originals[rel])
        for backup in backups.values():
            try:
                backup.unlink()
            except OSError:
                pass
        try:
            module_target.unlink()
        except OSError:
            pass
        raise


def upgrade_compat(root, payload_dir) -> dict:
    """Replace only the runtime module; keep backups/hooks/manifest for uninstall."""
    root = Path(root)
    payload_dir = Path(payload_dir)
    state = compat_state(root)
    if not state["installed"]:
        raise ValueError("兼容补丁尚未安装；请先安装。")
    source = payload_dir / MODULE_NAME
    if not source.is_file():
        raise ValueError(f"程序目录缺少兼容模块：{source}")
    _check_game_running()
    manifest = read_manifest(root) or {}
    target = root / "backend" / MODULE_NAME
    shutil.copy2(source, target)
    mod = mod_state(root)
    manifest.update({
        "compatVersion": COMPAT_VERSION,
        "toolVersion": _tool_version(),
        "moduleSHA256": _sha256(target),
        "upgradedAt": datetime.now().isoformat(timespec="seconds"),
    })
    if mod["supported"]:
        manifest["mod"] = mod["label"]
        manifest["modProfile"] = mod.get("profile", "")
    _write_atomic(manifest_path(root), json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"module": target, "manifest": manifest_path(root), "version": COMPAT_VERSION}


def uninstall_compat(root) -> dict:
    """Restore the package files byte-for-byte and delete all compatibility files."""
    root = Path(root)
    manifest = read_manifest(root)
    if not manifest:
        raise ValueError("没有找到兼容补丁的安装记录；为避免破坏游戏文件，已停止卸载。")
    _check_game_running()
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != {"backend/bots.py", "backend/spawn_points.py"}:
        raise ValueError("兼容补丁安装记录损坏，已停止卸载。")
    # 如果整合包/其它 mod 覆盖了带钩子的文件，旧备份已经不能代表当前状态。
    # 此时恢复旧备份会把新 mod 写回旧版，必须拒绝并让用户重新安装兼容补丁。
    for rel in ("backend/bots.py", "backend/spawn_points.py"):
        target = root / rel
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ValueError(f"无法读取 {rel}，已停止卸载：{exc}") from exc
        if HOOK_MARKER not in text:
            raise ValueError(
                f"{rel} 没有本工具的兼容钩子（可能已被新整合包覆盖）。"
                "为避免破坏当前 mod，已停止卸载；请先重新安装兼容补丁，或直接用整合包覆盖。")
    prepared = []
    for rel, entry in files.items():
        target = root / rel
        backup = root / str(entry.get("backup", ""))
        if not backup.is_file():
            raise ValueError(f"备份文件缺失，无法无痕恢复：{backup}")
        original = backup.read_bytes()
        expected = str(entry.get("originalSHA256", ""))
        if expected and hashlib.sha256(original).hexdigest() != expected:
            raise ValueError(f"备份校验失败：{backup}")
        prepared.append((target, backup, original))
    restored = []
    for target, backup, original in prepared:
        _write_atomic(target, original)
        restored.append(target)
    for _target, backup, _original in prepared:
        backup.unlink()
    modules = root / "backend" / MODULE_NAME
    if modules.is_file():
        modules.unlink()
    manifest_path(root).unlink()
    return {"restored": restored, "moduleRemoved": not modules.exists()}


def _tool_version() -> str:
    try:
        from config_model import TOOL_VERSION

        return TOOL_VERSION
    except Exception:
        return "4.5.0"

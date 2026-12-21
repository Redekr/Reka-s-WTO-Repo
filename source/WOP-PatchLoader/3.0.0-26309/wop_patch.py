#!/usr/bin/env python3
"""WOP patch loader.

A small, auditable member-level patch framework for War Thunder Offline
VROMFS archives. It builds a complete archive by starting from the current
archive and applying only the members declared by one or more patch packages.

The framework deliberately does not binary-patch the container: it verifies
member preimages, overlays replacement files, and repacks the full VROMFS with
the original version/compression/trailer. This lets independent patches coexist
as long as they touch different members, and lets a patch apply on top of an
already modified archive when its preimages still match.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wop_profile

SCHEMA = "wop-patch/1"
TOOL_VERSION = "3.0.0-26309"
DEFAULT_ARCHIVE = "gui"
MANIFEST_NAME = "manifest.json"
PAYLOAD_PREFIX = "files/"
README_ENTRY = "README.md"
MAX_README_BYTES = 256 * 1024
TOOL_DIR = Path(__file__).resolve().parent
BASELINE_DIR = TOOL_DIR / "baselines"
BASELINE_STATE = TOOL_DIR / "baselines.json"
STATE_SCHEMA = "wop-state/1"
STATE_FILE = TOOL_DIR / "patches.json"
STATUS_SCHEMA = "wop-patchloader-status/1"
STATUS_FILE_NAME = "patchloader-status.json"
BUILTIN_DIR = TOOL_DIR / "builtin"
METADATA_MEMBER = "scripts/offline/installed_patches.nut"

# Populated by setup_vromfs().
_BinFile = None
_PlatformType = None
_VromfsFile = None
_verify_archive = None


class PatchError(RuntimeError):
    pass


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


ROOT_SETTING = TOOL_DIR / 'wop-root.txt'
_configured_root = None


def configure_root(root: Path, persist=False) -> Path:
    """Bind this process to one WOP tree, independently of cwd or installation depth."""
    global _configured_root
    root = Path(root).resolve()
    for rel in ('tools/extract_resources.py', 'client/gui.vromfs.bin', 'data/client-build.json'):
        if not (root / rel).is_file():
            raise PatchError(f'请选择 WOP 2.63.0.9 根目录（不是 War Thunder 子目录），缺少 {root / rel}')
    game_profile(root)
    if persist:
        try:
            relative = Path(os.path.relpath(root, TOOL_DIR)).as_posix()
        except ValueError as exc:
            raise PatchError('跨盘符不能保存相对路径，请将加载器放在 WOP 同一盘，或使用 --project-root。') from exc
        temp = ROOT_SETTING.with_suffix('.tmp')
        temp.write_text(relative + '\n', encoding='utf-8')
        os.replace(temp, ROOT_SETTING)
    _configured_root = root
    return root


def find_project_root(explicit: str | None = None) -> Path:
    if explicit is not None:
        return configure_root(explicit)
    if _configured_root is not None:
        return _configured_root
    if ROOT_SETTING.is_file():
        relative = ROOT_SETTING.read_text(encoding='utf-8-sig').strip()
        if not relative or Path(relative).anchor:
            raise PatchError('wop-root.txt 必须是相对于加载器目录的路径')
        return configure_root(TOOL_DIR / relative)
    for candidate in (TOOL_DIR, *TOOL_DIR.parents):
        if (candidate / 'data/client-build.json').is_file():
            return configure_root(candidate)
    raise PatchError('无法定位 WOP 2.63.0.9，请使用 --project-root 或在 GUI 选择根目录。')


def game_profile(game_root: Path | None = None) -> dict:
    """Detect WOP 0.9.5 vs WOP 0.9.5+ and expose archive path policy."""
    root = Path(game_root) if game_root is not None else find_project_root(None)
    try:
        return wop_profile.detect_profile(root)
    except wop_profile.ProfileError as exc:
        raise PatchError(str(exc)) from exc


def target_archive_path(game_root: Path, archive: str, profile: dict | None = None) -> Path:
    """Path a patch should be built/applied against (ACES base on 0.9.5+)."""
    try:
        return wop_profile.archive_path(Path(game_root), archive, profile)
    except wop_profile.ProfileError as exc:
        raise PatchError(str(exc)) from exc


def setup_vromfs(root: Path):
    global _BinFile, _PlatformType, _VromfsFile, _verify_archive
    if _VromfsFile is not None:
        return
    for relative in ("tools", "work/python-libs", "work/vromfs-tool/src", "work/blk-tool/src"):
        path = str(root / relative)
        if path not in sys.path:
            sys.path.insert(0, path)
    import extract_resources  # noqa: F401  construct stream compatibility

    from vromfs.bin import BinFile, PlatformType
    from vromfs.vromfs import VromfsFile

    _BinFile = BinFile
    _PlatformType = PlatformType
    _VromfsFile = VromfsFile
    try:
        from free_notice_policy import verify_archive

        _verify_archive = verify_archive
    except Exception as exc:
        raise PatchError('无法加载 WOP 免费声明校验器') from exc


class ArchiveImage:
    def __init__(self, path: Path, version, compressed: bool, checked: bool,
                 trailer: bytes, members: dict[str, bytes]):
        self.path = Path(path)
        self.version = version
        self.compressed = compressed
        self.checked = checked
        self.trailer = trailer
        self.members = members

    @property
    def sha256(self) -> str:
        return sha256_file(self.path)

    @property
    def client_version(self) -> str:
        return ".".join(str(x) for x in self.version)

    def hashes(self) -> dict[str, str]:
        return {name: sha1_bytes(data) for name, data in self.members.items()}

    def hash_of(self, name: str):
        data = self.members.get(name)
        return None if data is None else sha1_bytes(data)


def read_archive(path: Path) -> ArchiveImage:
    if _VromfsFile is None:
        setup_vromfs(find_project_root(None))
    path = Path(path)
    if not path.is_file():
        raise PatchError(f"归档不存在: {path}")
    raw = path.read_bytes()
    if len(raw) < 256:
        raise PatchError(f"归档过短: {path}")
    trailer = raw[-256:]
    with _BinFile(path) as packed:
        version = packed.version
        compressed = packed.compressed
        checked = packed.checked
        if not packed.check():
            raise PatchError(f"归档容器校验失败: {path}")
        packed.seek(0)
        with _VromfsFile(packed) as archive:
            members = {}
            for entry in archive.name_list:
                name = Path(entry).as_posix()
                if name in members:
                    raise PatchError(f"归档存在重复成员: {name}")
                members[name] = archive.unpack_into(Path(name)).getvalue()
    return ArchiveImage(path, version, compressed, checked, trailer, members)


BASELINE_SCHEMA = "wop-baseline/1"


def _empty_baseline_state() -> dict:
    return {"schema": BASELINE_SCHEMA, "archives": {}}


def load_baseline_state() -> dict:
    if not BASELINE_STATE.is_file():
        return _empty_baseline_state()
    try:
        state = json.loads(BASELINE_STATE.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise PatchError(f"基线状态文件损坏: {BASELINE_STATE}") from exc
    if not isinstance(state, dict) or state.get("schema") != BASELINE_SCHEMA:
        raise PatchError(f"不支持的基线状态格式: {BASELINE_STATE}")
    if not isinstance(state.get("archives"), dict):
        state["archives"] = {}
    return state


def save_baseline_state(state: dict):
    state["schema"] = BASELINE_SCHEMA
    text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    BASELINE_STATE.parent.mkdir(parents=True, exist_ok=True)
    temp = BASELINE_STATE.with_name(BASELINE_STATE.name + ".tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, BASELINE_STATE)
    finally:
        if temp.exists():
            temp.unlink()


def _baseline_record_path(record: dict) -> Path:
    relative = record.get("file", "")
    if not relative or "\\" in relative or relative.startswith("/"):
        raise PatchError("基线记录中的文件路径非法")
    path = (TOOL_DIR / relative).resolve()
    try:
        path.relative_to(BASELINE_DIR.resolve())
    except ValueError as exc:
        raise PatchError("基线记录路径越界") from exc
    return path


def get_baseline(archive: str, state: dict | None = None) -> dict | None:
    archive = str(archive)
    if not re.fullmatch(r"[a-z0-9_-]+", archive):
        raise PatchError(f"非法归档名: {archive}")
    state = state or load_baseline_state()
    record = state.get("archives", {}).get(archive)
    if not record:
        return None
    if record.get('clientVersion') != wop_profile.CLIENT_VERSION or archive not in wop_profile.ARCHIVE_MANIFEST_KEYS:
        raise PatchError(f'不兼容的基线：{archive}，请在独立新版本目录重新捕获。')
    path = _baseline_record_path(record)
    if not path.is_file():
        raise PatchError(f"基线文件缺失: {path}")
    actual = sha256_file(path)
    if actual.lower() != str(record.get("sha256", "")).lower():
        raise PatchError(
            f"基线文件哈希已变化: {path}\n"
            f"  记录 {record.get('sha256')}\n  实际 {actual}"
        )
    result = dict(record)
    result["archive"] = archive
    result["path"] = path
    return result


def capture_baseline(source: Path, archive: str | None = None,
                     force: bool = False, project_root: Path | None = None) -> dict:
    root = Path(project_root) if project_root is not None else find_project_root(None)
    setup_vromfs(root)
    profile = game_profile(root)
    source = Path(source)
    archive = archive or archive_name_from_path(source)
    if not re.fullmatch(r"[a-z0-9_-]+", archive):
        raise PatchError(f"非法归档名: {archive}")
    if archive == "aces" and profile["is095Plus"]:
        base_path = Path(profile["baseAcesPath"]).resolve()
        client_path = (root / "client" / "aces.vromfs.bin").resolve()
        if source.resolve() == client_path:
            source = base_path
        elif source.resolve() != base_path:
            raise PatchError(
                "0.9.5+ 的 ACES 基线必须来自 "
                f"{base_path}（data/client-base 下的基础归档），"
                "不能使用已经被 Mod 重建洗过的 client/aces.vromfs.bin。"
            )
    image = read_archive(source)
    if image.client_version != profile['clientVersion']:
        raise PatchError(f'基线版本不匹配：{image.client_version}')
    state = load_baseline_state()
    existing_record = state.get("archives", {}).get(archive)
    if existing_record:
        existing = get_baseline(archive, state)
        if existing["sha256"].lower() == image.sha256.lower():
            existing["already"] = True
            return existing
        if not force:
            raise PatchError(
                f"{archive} 已有基线 {existing['sha256']}，拒绝静默覆盖。\n"
                f"如果确实要换基线，请加 --force；旧基线文件会保留。"
            )

    destination_dir = BASELINE_DIR / archive
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / (image.sha256 + ".vromfs.bin")
    if not destination.is_file() or sha256_file(destination).lower() != image.sha256.lower():
        shutil.copy2(source, destination)
    if sha256_file(destination).lower() != image.sha256.lower():
        raise PatchError(f"基线复制后哈希校验失败: {destination}")

    record = {
        "sha256": image.sha256,
        "file": destination.relative_to(TOOL_DIR).as_posix(),
        "clientVersion": image.client_version,
        "capturedUTC": now_utc(),
        "source": _portable_patch_path(source) if source.resolve().drive == TOOL_DIR.drive else source.name,
        "members": len(image.members),
        "compressed": image.compressed,
        "profileKind": profile["kind"],
        "targetKind": "base-aces" if archive == "aces" and profile["is095Plus"] else "client",
    }
    state.setdefault("archives", {})[archive] = record
    save_baseline_state(state)
    result = dict(record)
    result["archive"] = archive
    result["path"] = destination
    result["already"] = False
    return result


def baseline_status(archive: str | None = None) -> dict:
    state = load_baseline_state()
    if archive:
        entry = get_baseline(archive, state)
        if not entry:
            return {"ok": True, "archive": archive, "exists": False}
        return {
            "ok": True,
            "archive": archive,
            "exists": True,
            "sha256": entry["sha256"],
            "path": str(entry["path"]),
            "clientVersion": entry.get("clientVersion"),
            "capturedUTC": entry.get("capturedUTC"),
            "source": entry.get("source"),
            "members": entry.get("members"),
            "compressed": entry.get("compressed"),
            "profileKind": entry.get("profileKind"),
            "targetKind": entry.get("targetKind"),
        }
    entries = []
    for name in sorted(state.get("archives", {})):
        try:
            entry = get_baseline(name, state)
        except PatchError as exc:
            entries.append({"archive": name, "exists": False, "error": str(exc)})
            continue
        entries.append({
            "archive": name,
            "exists": True,
            "sha256": entry["sha256"],
            "path": str(entry["path"]),
            "clientVersion": entry.get("clientVersion"),
            "capturedUTC": entry.get("capturedUTC"),
            "source": entry.get("source"),
            "members": entry.get("members"),
            "profileKind": entry.get("profileKind"),
            "targetKind": entry.get("targetKind"),
        })
    return {"ok": True, "archives": entries}


def _empty_patch_state() -> dict:
    return {"schema": STATE_SCHEMA, "archives": {}}


def load_patch_state() -> dict:
    if not STATE_FILE.is_file():
        return _empty_patch_state()
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise PatchError(f"补丁状态文件损坏: {STATE_FILE}") from exc
    if not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA:
        raise PatchError(f"不支持的补丁状态格式: {STATE_FILE}")
    if not isinstance(state.get("archives"), dict):
        state["archives"] = {}
    return state


def save_patch_state(state: dict):
    state["schema"] = STATE_SCHEMA
    text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, STATE_FILE)
    finally:
        if temp.exists():
            temp.unlink()


def _archive_state(state: dict, archive: str, create: bool = False) -> dict:
    archive = str(archive)
    if not re.fullmatch(r"[a-z0-9_-]+", archive):
        raise PatchError(f"非法归档名: {archive}")
    entry = state.setdefault("archives", {}).get(archive)
    if entry is None:
        if not create:
            return {"baselineSHA256": None, "enabled": []}
        entry = {"baselineSHA256": None, "enabled": []}
        state["archives"][archive] = entry
    if not isinstance(entry.get("enabled"), list):
        entry["enabled"] = []
    return entry


def _portable_patch_path(path: Path) -> str:
    """The version directory's parent is the shared patch path anchor."""
    resolved = Path(path).resolve()
    try:
        return Path(os.path.relpath(resolved, TOOL_DIR.parent)).as_posix()
    except ValueError as exc:
        raise PatchError('跨盘补丁请先复制到加载器同一盘再添加。') from exc


def _resolve_patch_path(value) -> Path:
    path = Path(str(value))
    if not path.is_absolute():
        path = TOOL_DIR.resolve().parent / path
    return path.resolve()


def _patch_record(path: Path, manifest: dict) -> dict:
    builtin = bool(manifest.get("builtin", False))
    return {
        "id": manifest["id"],
        "name": manifest["name"],
        "description": manifest.get("description", ""),
        "version": manifest["version"],
        "path": _portable_patch_path(path),
        "sha256": sha256_file(Path(path)),
        "archive": manifest["archive"],
        "builtin": builtin,
        "removable": bool(manifest.get("removable", not builtin)),
        "defaultEnabled": bool(manifest.get("defaultEnabled", builtin)),
    }


def discover_builtins(archive: str | None = None) -> list[dict]:
    records = []
    if not BUILTIN_DIR.is_dir():
        return records
    for path in sorted(BUILTIN_DIR.glob("*.woppatch")):
        manifest = verify_package(path)
        if not manifest.get("builtin", False):
            continue
        record = _patch_record(path, manifest)
        if archive is not None and record["archive"] != archive:
            continue
        records.append(record)
    return records


def _builtin_map(archive: str) -> dict[str, dict]:
    return {record["id"]: record for record in discover_builtins(archive)}


def _builtin_disabled(entry: dict) -> list[str]:
    value = entry.get("builtinDisabled", [])
    return list(value) if isinstance(value, list) else []


def _ensure_builtins(entry: dict, archive: str, *, selected: list[Path] | None = None) -> list[dict]:
    """Return builtin records and update enabled/disabled flags for an archive."""
    builtins = _builtin_map(archive)
    if not builtins:
        return []
    disabled = set(_builtin_disabled(entry))
    enabled = list(entry.get("enabled", []))
    selected_paths = {str(Path(p).resolve()) for p in (selected or [])}
    for patch_id, record in builtins.items():
        explicitly_selected = str(_resolve_patch_path(record["path"])) in selected_paths
        if selected is not None:
            if explicitly_selected:
                disabled.discard(patch_id)
            else:
                disabled.add(patch_id)
        record["enabled"] = patch_id not in disabled
        if record["enabled"]:
            disabled.discard(patch_id)
            replaced = False
            for index, existing in enumerate(enabled):
                if existing.get("id") == patch_id:
                    enabled[index] = record
                    replaced = True
                    break
            if not replaced:
                enabled.append(record)
        else:
            enabled = [item for item in enabled if item.get("id") != patch_id]
    entry["builtinDisabled"] = sorted(disabled)
    # Builtins run last: an information page may be based on the GUI baseline
    # produced by the ordinary enabled patches.
    normal = [item for item in enabled if item.get("id") not in builtins]
    builtin_enabled = [
        record for patch_id, record in sorted(builtins.items())
        if patch_id not in disabled
    ]
    entry["enabled"] = normal + builtin_enabled
    return [record for _, record in sorted(builtins.items())]

def state_set_patches(archive: str, patch_paths: list[Path]) -> dict:
    archive = str(archive)
    if not re.fullmatch(r"[a-z0-9_-]+", archive):
        raise PatchError(f"非法归档名: {archive}")
    records = []
    seen_ids = set()
    seen_paths = set()
    for raw_path in patch_paths:
        path = Path(raw_path)
        manifest = verify_package(path)
        if manifest["archive"] != archive:
            raise PatchError(
                f"补丁 {manifest['id']} 的目标归档是 {manifest['archive']}，不是 {archive}"
            )
        record = _patch_record(path, manifest)
        if record.get("builtin", False):
            continue
        if record["id"] in seen_ids:
            raise PatchError(f"同一批补丁中存在重复 id: {record['id']}")
        if record["path"] in seen_paths:
            continue
        seen_ids.add(record["id"])
        seen_paths.add(record["path"])
        records.append(record)

    state = load_patch_state()
    entry = _archive_state(state, archive, create=True)
    baseline = get_baseline(archive, load_baseline_state())
    if baseline:
        entry["baselineSHA256"] = baseline["sha256"]
    entry["enabled"] = records
    builtins = _ensure_builtins(entry, archive, selected=patch_paths)
    entry["updatedUTC"] = now_utc()
    save_patch_state(state)
    return {"ok": True, "archive": archive, "builtins": builtins,
            "enabled": entry.get("enabled", [])}


def state_enable(archive: str, patch_paths: list[Path]) -> dict:
    state = load_patch_state()
    entry = _archive_state(state, archive, create=True)
    records = list(entry.get("enabled", []))
    builtin_ids = set(_builtin_map(archive))
    for raw_path in patch_paths:
        path = Path(raw_path)
        manifest = verify_package(path)
        if manifest["archive"] != archive:
            raise PatchError(
                f"补丁 {manifest['id']} 的目标归档是 {manifest['archive']}，不是 {archive}"
            )
        record = _patch_record(path, manifest)
        if record["id"] in builtin_ids:
            entry["builtinDisabled"] = [
                item for item in _builtin_disabled(entry) if item != record["id"]
            ]
            continue
        replaced = False
        for index, existing in enumerate(records):
            if existing.get("id") == record["id"]:
                records[index] = record
                replaced = True
                break
        if not replaced:
            records.append(record)
    entry["enabled"] = records
    builtins = _ensure_builtins(entry, archive)
    entry["updatedUTC"] = now_utc()
    save_patch_state(state)
    return {"ok": True, "archive": archive, "builtins": builtins,
            "enabled": entry.get("enabled", [])}


def state_disable(archive: str, ids: list[str] | None = None,
                  patch_paths: list[Path] | None = None) -> dict:
    state = load_patch_state()
    entry = _archive_state(state, archive, create=True)
    ids = set(ids or [])
    paths = {str(Path(p).resolve()) for p in (patch_paths or [])}
    builtin_ids = set(_builtin_map(archive))
    kept = []
    removed = []
    disabled = set(_builtin_disabled(entry))
    for record in entry.get("enabled", []):
        record_id = record.get("id")
        if record_id in ids or str(_resolve_patch_path(record.get("path"))) in paths:
            removed.append(record)
            if record_id in builtin_ids:
                disabled.add(record_id)
        else:
            kept.append(record)
    for patch_id in ids:
        if patch_id in builtin_ids:
            disabled.add(patch_id)
    entry["enabled"] = kept
    entry["builtinDisabled"] = sorted(disabled)
    builtins = _ensure_builtins(entry, archive)
    entry["updatedUTC"] = now_utc()
    save_patch_state(state)
    return {"ok": True, "archive": archive, "removed": removed,
            "builtins": builtins, "enabled": entry.get("enabled", [])}

def state_show(archive: str | None = None) -> dict:
    state = load_patch_state()
    baseline_state = load_baseline_state()
    if archive:
        entry = _archive_state(state, archive, create=False)
        builtins = _ensure_builtins(entry, archive)
        baseline = get_baseline(archive, baseline_state)
        return {
            "ok": True,
            "archive": archive,
            "baselineSHA256": entry.get("baselineSHA256"),
            "baselineExists": bool(baseline),
            "baselinePath": str(baseline["path"]) if baseline else None,
            "builtins": builtins,
            "enabled": entry.get("enabled", []),
            "lastOutputSHA256": entry.get("lastOutputSHA256"),
            "lastSyncedUTC": entry.get("lastSyncedUTC"),
        }
    archive_names = set(state.get("archives", {}))
    archive_names.update({record["archive"] for record in discover_builtins()})
    archives = []
    for name in sorted(archive_names):
        entry = _archive_state(state, name, create=False)
        builtins = _ensure_builtins(entry, name)
        baseline = get_baseline(name, baseline_state) if name in baseline_state.get("archives", {}) else None
        archives.append({
            "archive": name,
            "baselineSHA256": entry.get("baselineSHA256"),
            "baselineExists": bool(baseline),
            "builtins": builtins,
            "enabled": entry.get("enabled", []),
            "lastOutputSHA256": entry.get("lastOutputSHA256"),
            "lastSyncedUTC": entry.get("lastSyncedUTC"),
        })
    return {"ok": True, "archives": archives}

def _quirrel_string(value) -> str:
    text = str(value)
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    text = text.replace("\r", "\\r").replace("\n", "\\n")
    return '"' + text + '"'


def build_patch_metadata(records: list[dict]) -> bytes:
    lines = ["// Generated by WOP-PatchLoader. Do not edit by hand.", "return ["]
    for index, record in enumerate(records):
        path = Path(record.get("path", ""))
        lines.append("  {")
        lines.append(f"    id = {_quirrel_string(record.get('id', ''))},")
        lines.append(f"    name = {_quirrel_string(record.get('name', ''))},")
        lines.append(f"    version = {_quirrel_string(record.get('version', ''))},")
        lines.append(f"    archive = {_quirrel_string(record.get('archive', ''))},")
        lines.append(f"    file = {_quirrel_string(path.name)},")
        lines.append(f"    sha256 = {_quirrel_string(record.get('sha256', ''))},")
        lines.append(f"    builtin = {'true' if record.get('builtin', False) else 'false'},")
        lines.append(f"    description = {_quirrel_string(record.get('description', ''))}")
        lines.append("  }," if index < len(records) - 1 else "  }")
    lines.append("]")
    return ("\n".join(lines) + "\n").encode("utf-8")

def write_patch_status(project_root: Path | None = None) -> None:
    """Write the dynamic status file read by the in-game patch-info page.

    This file is intentionally outside VROMFS so enabling/disabling patches
    updates the page without rebuilding any archive.
    """
    try:
        root = Path(project_root) if project_root is not None else find_project_root(None)
    except PatchError:
        return
    data_dir = root / "data"
    if not data_dir.is_dir():
        return
    state = load_patch_state()
    archives = {}
    for name, entry in sorted(state.get("archives", {}).items()):
        enabled = []
        for record in entry.get("enabled", []):
            enabled.append({
                "id": record.get("id", ""),
                "name": record.get("name", ""),
                "version": record.get("version", ""),
                "file": Path(record.get("path", "")).name,
                "sha256": record.get("sha256", ""),
                "archive": record.get("archive", name),
                "builtin": bool(record.get("builtin", False)),
                "description": record.get("description", ""),
            })
        archive_path = root / "client" / f"{name}.vromfs.bin"
        current = sha256_file(archive_path) if archive_path.is_file() else None
        last = entry.get("lastOutputSHA256")
        applied_records = entry.get("lastAppliedEnabled")
        enabled_signature = [(r.get("id", ""), r.get("sha256", "")) for r in enabled]
        applied_signature = [(r.get("id", ""), r.get("sha256", ""))
                             for r in (applied_records or [])]
        enabled_matches = (applied_records is not None
                           and enabled_signature == applied_signature)
        archives[name] = {
            "enabled": enabled,
            "lastOutputSHA256": last,
            "currentArchiveSHA256": current,
            "lastSyncedUTC": entry.get("lastSyncedUTC"),
            "applied": bool(last and current and last.lower() == current.lower()
                            and enabled_matches),
        }
    status = {
        "schema": STATUS_SCHEMA,
        "generatedUTC": now_utc(),
        "tool": {"name": "wop_patch", "version": TOOL_VERSION},
        "gameRoot": str(root),
        "archives": archives,
    }
    target = data_dir / STATUS_FILE_NAME
    temp = target.with_name(target.name + ".tmp")
    try:
        temp.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        os.replace(temp, target)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass

def _check_output(output, project_root, game_root=None):
    destination = Path(output).resolve()
    if destination.is_relative_to(BASELINE_DIR.resolve()):
        raise PatchError('输出不能覆盖基线目录')
    for root in (project_root or find_project_root(), game_root):
        if root and any(destination.is_relative_to((Path(root) / d).resolve())
                        for d in ('client', 'data', 'runtime', 'tools')):
            raise PatchError('请将输出放入加载器 out 目录，不能直接覆盖 WOP 受管文件。')


def sync_archive(archive: str, output_path: Path | None = None, *,
                 install: bool = False, game_root: Path | None = None,
                 project_root: Path | None = None, force: bool = False,
                 dry_run: bool = False, work_tree: Path | None = None) -> dict:
    setup_vromfs(project_root or find_project_root(None))
    state = load_patch_state()
    entry = _archive_state(state, archive, create=False)
    _ensure_builtins(entry, archive)
    enabled = list(entry.get("enabled", []))
    baseline = get_baseline(archive)
    if baseline is None:
        raise PatchError(
            f"{archive} 尚未设置基线，无法从基线重建。"
            f"先运行 baseline capture --archive {archive} --source <归档>。"
        )
    if dry_run and install:
        raise PatchError("--dry-run 不能与 --install 同时使用")

    patches = [_resolve_patch_path(record["path"]) for record in enabled]
    actual_records = []
    for path in patches:
        manifest = verify_package(path)
        if manifest["archive"] != archive:
            raise PatchError(f"启用的补丁目标归档不一致: {path}")
        actual_records.append(_patch_record(path, manifest))
    if actual_records != enabled:
        # Refresh the relative paths/hashes after a move or rebuild.
        entry["enabled"] = actual_records
        enabled = actual_records

    output = Path(output_path) if output_path else TOOL_DIR / "out" / f"{archive}-stack.vromfs.bin"
    if not dry_run:
        _check_output(output, project_root, game_root)
    if not dry_run and output.resolve() == Path(baseline["path"]).resolve():
        raise PatchError("sync 输出不能覆盖基线文件")

    metadata = build_patch_metadata(enabled)
    # The in-game patch-info page lives in GUI only.  Do not inject its
    # metadata into other archives (notably base-aces on WOP 0.9.5+).
    extra_members = {METADATA_MEMBER: metadata} if archive == 'gui' and any(r.get('builtin') for r in enabled) else None

    if enabled:
        result = merge_patches(
            baseline["path"], patches, None if dry_run else output,
            install=install, game_root=game_root,
            project_root=project_root, force=force, dry_run=dry_run,
            work_tree=work_tree, extra_members=extra_members,
        )
    elif dry_run:
        result = {
            "ok": True,
            "dryRun": True,
            "base": str(baseline["path"]),
            "baseSHA256": baseline["sha256"],
            "patches": [],
            "applied": [],
            "alreadyApplied": [],
            "changed": [],
            "output": None,
            "outputSHA256": baseline["sha256"],
            "install": None,
        }
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        _copy_replace(Path(baseline['path']), output)
        output_sha = sha256_file(output)
        if output_sha != baseline['sha256']:
            raise PatchError('空队列恢复基线校验失败')
        result = {
            "ok": True,
            "base": str(baseline["path"]),
            "baseSHA256": baseline["sha256"],
            "patches": [],
            "applied": [],
            "alreadyApplied": [],
            "changed": [],
            "output": str(output),
            "outputSHA256": output_sha,
            "install": None,
        }
        if install:
            if game_root is None:
                game_root = project_root or find_project_root(None)
            result["install"] = install_archive_file(
                output, archive, Path(game_root), force=force,
            )

    result["archive"] = archive
    result["enabled"] = [record["id"] for record in enabled]
    result["baselineSHA256"] = baseline["sha256"]
    if not dry_run:
        installed_sha = None
        if isinstance(result.get("install"), dict):
            installed_sha = result["install"].get("clientSHA256")
        entry["baselineSHA256"] = baseline["sha256"]
        entry["enabled"] = enabled
        entry["lastOutputSHA256"] = installed_sha or result.get("outputSHA256")
        entry["lastAppliedEnabled"] = [
            {"id": r.get("id", ""), "sha256": r.get("sha256", "")}
            for r in enabled
        ]
        entry["lastSyncedUTC"] = now_utc()
        state.setdefault("archives", {})[archive] = entry
        save_patch_state(state)
        if install:
            write_patch_status(game_root or project_root)
    return result


def safe_member_path(name: str) -> str:
    if not isinstance(name, str) or not name:
        raise PatchError("成员路径为空")
    if "\\" in name or ":" in name or name.startswith("/"):
        raise PatchError(f"非法成员路径: {name}")
    pure = PurePosixPath(name)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise PatchError(f"非法成员路径: {name}")
    if name != name.lower():
        raise PatchError(f"成员路径必须小写: {name}")
    return pure.as_posix()


def safe_package_path(name: str) -> str:
    """Validate a non-VROMFS ZIP entry such as README.md.

    Package docs may use uppercase, unlike VROMFS member paths, but still
    may not escape the archive root.
    """
    if not isinstance(name, str) or not name:
        raise PatchError("补丁说明路径为空")
    if "\x00" in name or "\\" in name or ":" in name or name.startswith("/"):
        raise PatchError(f"非法补丁说明路径: {name}")
    pure = PurePosixPath(name)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise PatchError(f"非法补丁说明路径: {name}")
    return pure.as_posix()


def pack_archive(base: ArchiveImage, members: dict[str, bytes], output: Path,
                 archive_name: str = DEFAULT_ARCHIVE,
                 work_tree: Path | None = None) -> ArchiveImage:
    if _VromfsFile is None:
        setup_vromfs(find_project_root(None))
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    for name in members:
        safe_member_path(name)
    cleanup = work_tree is None
    if work_tree is None:
        temp_root = Path(tempfile.mkdtemp(prefix="wop-pack-"))
    else:
        temp_root = Path(work_tree)
        if not temp_root.is_dir():
            raise PatchError(f"work-tree 不存在: {temp_root}")
    try:
        for name, data in members.items():
            target = temp_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        # A supplied work tree may be a copy of an existing archive tree.
        # Remove files that are not part of the result so the pack is exact.
        for existing in list(temp_root.rglob("*")):
            if existing.is_file():
                relative = existing.relative_to(temp_root).as_posix()
                if relative not in members:
                    existing.unlink()
        image = io.BytesIO()
        _VromfsFile.pack_into(temp_root, image)
        size = image.tell()
        image.seek(0)
        with output.open("wb") as packed:
            _BinFile.pack_into(
                image, packed, _PlatformType.PC, base.version,
                base.compressed, base.checked, size,
            )
            packed.write(base.trailer)
    finally:
        if cleanup:
            shutil.rmtree(temp_root, ignore_errors=True)

    result = read_archive(output)
    if set(result.members) != set(members):
        raise PatchError("打包后的成员集合不一致")
    for name, expected in members.items():
        actual = result.members[name]
        if actual != expected:
            raise PatchError(f"打包后成员内容不一致: {name}")
    if archive_name == 'gui':
        if _verify_archive is None:
            raise PatchError('缺少 GUI 免费声明校验器')
        _verify_archive(output)
    return result


def archive_name_from_path(path: Path) -> str:
    name = Path(path).name
    if name.endswith(".vromfs.bin"):
        return name[: -len(".vromfs.bin")]
    return Path(path).stem


def load_manifest_from_zip(package: Path) -> tuple[dict, zipfile.ZipFile]:
    package = Path(package)
    if not package.is_file():
        raise PatchError(f"补丁文件不存在: {package}")
    try:
        z = zipfile.ZipFile(package, "r")
    except zipfile.BadZipFile as exc:
        raise PatchError(f"补丁不是有效的 ZIP: {package}") from exc
    try:
        raw = z.read(MANIFEST_NAME)
    except KeyError as exc:
        z.close()
        raise PatchError(f"补丁缺少 {MANIFEST_NAME}: {package}") from exc
    try:
        manifest = json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        z.close()
        raise PatchError(f"补丁 manifest.json 不是有效 JSON: {package}") from exc
    return manifest, z


def validate_manifest(manifest: dict):
    if manifest.get("schema") != SCHEMA:
        raise PatchError(f"不支持的补丁 schema: {manifest.get('schema')!r}")
    for key in ("id", "name", "version", "clientVersion", "archive", "operations"):
        if key not in manifest:
            raise PatchError(f"补丁 manifest 缺少字段: {key}")
    if manifest['clientVersion'] != wop_profile.CLIENT_VERSION:
        raise PatchError(f"补丁不是 2.63.0.9 版本：{manifest['clientVersion']}")
    if manifest['archive'] not in wop_profile.ARCHIVE_MANIFEST_KEYS:
        raise PatchError('不支持的补丁归档')
    if not isinstance(manifest["operations"], list) or not manifest["operations"]:
        raise PatchError("补丁没有 operations")
    if "readme" in manifest and not isinstance(manifest["readme"], str):
        raise PatchError("manifest.readme 必须是字符串路径")
    seen = set()
    for op in manifest["operations"]:
        if not isinstance(op, dict):
            raise PatchError("operation 不是对象")
        op_type = op.get("op")
        if op_type not in ("replace", "add", "delete"):
            raise PatchError(f"未知 operation: {op_type!r}")
        name = safe_member_path(op.get("path", ""))
        if name in seen:
            raise PatchError(f"补丁重复修改成员: {name}")
        seen.add(name)
        if op_type in ("replace", "add"):
            payload = op.get("payload")
            if not isinstance(payload, str) or not payload.startswith(PAYLOAD_PREFIX):
                raise PatchError(f"operation 缺少合法 payload: {name}")
            if op_type == "replace" and not op.get("preimageSHA1"):
                raise PatchError(f"replace 缺少 preimageSHA1: {name}")
        if op_type == "delete" and not op.get("preimageSHA1"):
            raise PatchError(f"delete 缺少 preimageSHA1: {name}")


def read_payload(z: zipfile.ZipFile, op: dict) -> bytes:
    payload_name = op["payload"]
    try:
        data = z.read(payload_name)
    except KeyError as exc:
        raise PatchError(f"补丁缺少 payload: {payload_name}") from exc
    expected = op.get("sha256")
    actual = sha256_bytes(data)
    if expected and actual.lower() != expected.lower():
        raise PatchError(f"payload 哈希不匹配: {payload_name}")
    if op.get("sha1") and sha1_bytes(data).lower() != op["sha1"].lower():
        raise PatchError(f"payload SHA1 不匹配: {payload_name}")
    return data


def _read_readme_entry(z: zipfile.ZipFile, manifest: dict) -> dict | None:
    name = manifest.get("readme")
    if name is None:
        return None
    name = safe_package_path(name)
    try:
        info = z.getinfo(name)
    except KeyError as exc:
        raise PatchError(f"manifest.readme 指向不存在的文件: {name}") from exc
    if info.file_size > MAX_README_BYTES:
        raise PatchError(
            f"补丁说明过大: {name} ({info.file_size} bytes > {MAX_README_BYTES})"
        )
    data = z.read(name)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PatchError(f"补丁说明必须是 UTF-8 文本: {name}") from exc
    return {"name": name, "text": text, "bytes": len(data)}


def verify_package(package: Path) -> dict:
    manifest, z = load_manifest_from_zip(package)
    try:
        validate_manifest(manifest)
        for op in manifest["operations"]:
            if op["op"] in ("replace", "add"):
                read_payload(z, op)
        _read_readme_entry(z, manifest)
    finally:
        z.close()
    return manifest


def read_patch_readme(package: Path) -> str | None:
    manifest, z = load_manifest_from_zip(package)
    try:
        validate_manifest(manifest)
        readme = _read_readme_entry(z, manifest)
        return None if readme is None else readme["text"]
    finally:
        z.close()


def build_patch(base_path: Path, target_path: Path, out_path: Path, *,
                patch_id: str, name: str, version: str, description: str = "",
                strict_archive: bool = False,
                archive_name_override: str | None = None,
                readme_path: Path | None = None, builtin: bool = False) -> dict:
    if _VromfsFile is None:
        setup_vromfs(find_project_root(None))
    display_name = name
    readme_bytes = None
    if readme_path is not None:
        readme_path = Path(readme_path)
        if not readme_path.is_file():
            raise PatchError(f"补丁说明文件不存在: {readme_path}")
        readme_bytes = readme_path.read_bytes()
        if len(readme_bytes) > MAX_README_BYTES:
            raise PatchError(
                f"补丁说明过大: {len(readme_bytes)} bytes > {MAX_README_BYTES}"
            )
        try:
            readme_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise PatchError("补丁说明必须是 UTF-8 文本") from exc
    base = read_archive(base_path)
    target = read_archive(target_path)
    if base.client_version != wop_profile.CLIENT_VERSION:
        raise PatchError('仅支持从 2.63.0.9 基准创建补丁')
    if base.version != target.version:
        raise PatchError("base 与 target 的归档版本不同")
    if base.compressed != target.compressed:
        raise PatchError("base 与 target 的压缩方式不同")
    archive_name = archive_name_override or archive_name_from_path(target_path)
    if not re.fullmatch(r"[a-z0-9_-]+", archive_name):
        raise PatchError(f"非法目标归档名: {archive_name}")
    base_names = set(base.members)
    target_names = set(target.members)
    changed = base_names & target_names
    changed = {member for member in changed if base.members[member] != target.members[member]}
    added = target_names - base_names
    deleted = base_names - target_names
    if not changed and not added and not deleted:
        raise PatchError("base 与 target 没有成员差异")

    base_hashes = base.hashes()
    target_hashes = target.hashes()
    operations = []
    payloads = {}
    for member in sorted(changed):
        payload_name = PAYLOAD_PREFIX + member
        payloads[payload_name] = target.members[member]
        operations.append({
            "op": "replace",
            "path": member,
            "payload": payload_name,
            "sha256": sha256_bytes(target.members[member]),
            "sha1": target_hashes[member],
            "preimageSHA1": base_hashes[member],
        })
    for member in sorted(added):
        payload_name = PAYLOAD_PREFIX + member
        payloads[payload_name] = target.members[member]
        operations.append({
            "op": "add",
            "path": member,
            "payload": payload_name,
            "sha256": sha256_bytes(target.members[member]),
            "sha1": target_hashes[member],
            "preimageSHA1": None,
        })
    for member in sorted(deleted):
        operations.append({
            "op": "delete",
            "path": member,
            "preimageSHA1": base_hashes[member],
        })

    manifest = {
        "schema": SCHEMA,
        "id": patch_id,
        "name": display_name,
        "version": version,
        "description": description,
        "clientVersion": base.client_version,
        "archive": archive_name,
        "base": {
            "mode": "archive" if strict_archive else "members",
            "archiveSHA256": [base.sha256],
            "members": {member: base_hashes[member] for member in sorted(changed | set(deleted))},
        },
        "operations": operations,
        "conflicts": {"ids": [], "members": []},
        "requires": [],
        "result": {
            "changed": sorted(changed | added | set(deleted)),
            "members": {member: target_hashes[member]
                        for member in sorted(changed | added)},
            "archiveSHA256": target.sha256,
        },
        "createdUTC": now_utc(),
        "tool": {"name": "wop_patch", "version": TOOL_VERSION},
    }
    if readme_bytes is not None:
        manifest["readme"] = README_ENTRY
    if builtin:
        manifest["builtin"] = True
        manifest["defaultEnabled"] = True
        manifest["removable"] = False

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    temp_zip = out_path.with_name(out_path.name + ".tmp")
    if temp_zip.exists():
        temp_zip.unlink()
    try:
        with zipfile.ZipFile(temp_zip, "w", zipfile.ZIP_DEFLATED) as z:
            info = zipfile.ZipInfo(MANIFEST_NAME, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            if readme_bytes is not None:
                info = zipfile.ZipInfo(README_ENTRY, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, readme_bytes)
            for payload_name, data in sorted(payloads.items()):
                info = zipfile.ZipInfo(payload_name, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
        os.replace(temp_zip, out_path)
    finally:
        if temp_zip.exists():
            temp_zip.unlink()

    verify_package(out_path)
    return manifest


def merge_patches(base_path: Path, patch_paths: list[Path], output_path: Path | None,
                  *, install: bool = False, game_root: Path | None = None,
                  project_root: Path | None = None, force: bool = False,
                  work_tree: Path | None = None, dry_run: bool = False,
                  extra_members: dict[str, bytes] | None = None) -> dict:
    setup_vromfs(project_root or find_project_root(None))
    if not dry_run and output_path:
        _check_output(output_path, project_root, game_root)
        if Path(output_path).resolve() == Path(base_path).resolve():
            raise PatchError('输出不能覆盖输入归档')
    base = read_archive(base_path)
    loaded = []
    for package in patch_paths:
        manifest, z = load_manifest_from_zip(package)
        try:
            validate_manifest(manifest)
        finally:
            z.close()
        loaded.append((Path(package), manifest))
    if not loaded:
        raise PatchError("没有补丁")
    archive_name = loaded[0][1]["archive"]
    if any(m["archive"] != archive_name for _, m in loaded):
        raise PatchError("补丁目标归档不一致")
    if base.client_version != loaded[0][1]["clientVersion"]:
        raise PatchError(f"客户端版本不匹配: base={base.client_version}, patch={loaded[0][1]['clientVersion']}")

    ids = [m["id"] for _, m in loaded]
    if len(set(ids)) != len(ids):
        raise PatchError("同一次 apply 中存在重复补丁 id")
    id_set = set(ids)
    ops_by_id = {
        manifest["id"]: {safe_member_path(op["path"]) for op in manifest["operations"]}
        for _, manifest in loaded
    }
    for package, manifest in loaded:
        for conflict in manifest.get("conflicts", {}).get("ids", []):
            if conflict in id_set and conflict != manifest["id"]:
                raise PatchError(f"补丁冲突: {manifest['id']} 与 {conflict}")
        for conflicted_path in manifest.get("conflicts", {}).get("members", []):
            conflicted_path = safe_member_path(conflicted_path)
            for other_id, other_paths in ops_by_id.items():
                if other_id != manifest["id"] and conflicted_path in other_paths:
                    raise PatchError(
                        f"补丁 {manifest['id']} 声明成员冲突: {conflicted_path} 也被 {other_id} 修改"
                    )
        for required in manifest.get("requires", []):
            if required not in id_set:
                raise PatchError(f"补丁 {manifest['id']} 缺少依赖: {required}")

    # Apply patches in manifest order; disjoint patches are order-independent.
    members = dict(base.members)
    writers: dict[str, str] = {}
    applied = []
    already = []
    changed = set()
    for package, manifest in loaded:
        mode = manifest.get("base", {}).get("mode", "members")
        if mode == "archive":
            allowed = {h.lower() for h in manifest.get("base", {}).get("archiveSHA256", [])}
            if base.sha256.lower() not in allowed:
                raise PatchError(f"补丁 {manifest['id']} 不接受当前 base 哈希: {base.sha256}")
        elif mode != "members":
            raise PatchError(f"不支持的 base.mode: {mode}")

        z = zipfile.ZipFile(package, "r")
        patch_changed = []
        patch_already = 0
        try:
            for op in manifest["operations"]:
                name = safe_member_path(op["path"])
                current_data = members.get(name)
                current_hash = None if current_data is None else sha1_bytes(current_data)
                if op["op"] in ("replace", "add"):
                    payload = read_payload(z, op)
                    result_hash = op.get("sha1") or sha1_bytes(payload)
                    if current_hash == result_hash:
                        patch_already += 1
                        continue
                    preimage = op.get("preimageSHA1")
                    if preimage and current_hash != preimage:
                        raise PatchError(
                            f"补丁 {manifest['id']} 成员 preimage 不匹配: {name}\n"
                            f"  期望 {preimage}\n  实际 {current_hash}"
                        )
                    if op["op"] == "add" and current_data is not None:
                        raise PatchError(f"add 目标已存在: {name}")
                    members[name] = payload
                    writers[name] = manifest["id"]
                    changed.add(name)
                    patch_changed.append(name)
                else:  # delete
                    if current_data is None:
                        patch_already += 1
                        continue
                    preimage = op.get("preimageSHA1")
                    if current_hash != preimage:
                        raise PatchError(
                            f"补丁 {manifest['id']} delete preimage 不匹配: {name}\n"
                            f"  期望 {preimage}\n  实际 {current_hash}"
                        )
                    del members[name]
                    writers[name] = manifest["id"]
                    changed.add(name)
                    patch_changed.append(name)
        finally:
            z.close()
        # Verify this patch's declared result immediately, before a later
        # patch is allowed to derive from this member again. This permits a
        # deliberate stack: patch A changes a member, patch B is based on A's
        # result and changes the same member further.
        for name, expected in manifest.get("result", {}).get("members", {}).items():
            name = safe_member_path(name)
            actual = None if name not in members else sha1_bytes(members[name])
            if actual != expected:
                raise PatchError(f"补丁 {manifest['id']} 结果验证失败: {name}\n  期望 {expected}\n  实际 {actual}")
        if patch_changed:
            applied.append(manifest["id"])
        else:
            already.append(manifest["id"])

    if not changed and not already:
        raise PatchError("补丁没有产生任何变化")
    if dry_run:
        return {
            "ok": True,
            "dryRun": True,
            "base": str(base.path),
            "baseSHA256": base.sha256,
            "patches": ids,
            "applied": applied,
            "alreadyApplied": already,
            "changed": sorted(changed),
            "output": None,
            "outputSHA256": None,
            "install": None,
        }
    if output_path is None:
        raise PatchError("非 dry-run 模式必须指定输出路径")
    if extra_members:
        for name, data in extra_members.items():
            safe_member_path(name)
            members[name] = data
    output_path = Path(output_path)
    output = pack_archive(base, members, output_path, archive_name, work_tree=work_tree)
    result = {
        "ok": True,
        "base": str(base.path),
        "baseSHA256": base.sha256,
        "patches": ids,
        "applied": applied,
        "alreadyApplied": already,
        "changed": sorted(changed),
        "output": str(output_path),
        "outputSHA256": output.sha256,
        "install": None,
    }
    if install:
        if game_root is None:
            game_root = project_root or find_project_root(None)
        result["install"] = install_archive_file(
            output_path, archive_name, Path(game_root), force=force,
        )
    return result


def _copy_replace(source: Path, target: Path):
    """Copy a file through a sibling temp and replace; handles read-only targets."""
    source = Path(source)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".wop-patch-copy.tmp")
    try:
        shutil.copy2(source, temp)
        try:
            os.chmod(temp, 0o666)
        except OSError:
            pass
        if target.exists():
            try:
                os.chmod(target, 0o666)
            except OSError:
                pass
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink()


def install_aces_base_plus(source: Path, game_root: Path, *,
                           force: bool = False) -> dict:
    """Install a patched base-aces archive and run the official rebuild.

    client/aces.vromfs.bin is a build product on WOP 0.9.5+.  Writing it
    directly is undone by tools/rebuild_mod_resources.py; the durable target is
    data/client-base/<version>/aces.vromfs.bin plus the client-build pin.
    """
    source = Path(source)
    root = Path(game_root)
    profile = game_profile(root)
    if not profile["is095Plus"]:
        raise PatchError("当前不是 WOP 0.9.5+ 资源构建布局，不能使用 base-aces 安装器")
    if not profile.get("baseAcesHashOK"):
        raise PatchError(
            "0.9.5+ 的 base-aces 哈希与 client-build.json 的 baseAcesSHA256 不一致；"
            "请先修复资源底座，不能继续安装。"
        )
    base_target = Path(profile["baseAcesPath"])
    client_target = root / "client" / "aces.vromfs.bin"
    manifest_path = root / "data" / "client-build.json"
    source_sha = sha256_file(source)
    if not base_target.is_file():
        raise PatchError(f"0.9.5+ 基础 ACES 不存在: {base_target}")
    if not client_target.is_file():
        raise PatchError(f"游戏目录缺少 client/aces.vromfs.bin: {client_target}")
    if not force:
        if file_is_locked(base_target) or file_is_locked(client_target):
            raise PatchError("ACES 归档被占用；请退出游戏和 Mod 管理器")
        age = newest_log_age(root)
        if age is not None and age < 10:
            raise PatchError(f"游戏日志刚刚还在写入（{age:.1f} 秒前），请等待游戏退出")
    if wop_profile.resource_lock_busy(root):
        raise PatchError("官方资源重建正在进行（resource-build.lock），请稍后重试")
    backup_dir = root / "backups" / ("wop-patch-aces-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup_dir.mkdir(parents=True, exist_ok=False)
    base_backup = backup_dir / "base-aces.vromfs.bin"
    client_backup = backup_dir / "client-aces.vromfs.bin"
    manifest_backup = backup_dir / "client-build.json"
    shutil.copy2(base_target, base_backup)
    shutil.copy2(client_target, client_backup)
    shutil.copy2(manifest_path, manifest_backup)
    old_manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    try:
        _copy_replace(source, base_target)
        data = wop_profile.load_manifest(root)
        try:
            wop_profile.update_manifest_archive(data, "aces", source_sha)
        except wop_profile.ProfileError as exc:
            raise PatchError(str(exc)) from exc
        wop_profile.save_manifest(root, data)
        if sha256_file(base_target) != source_sha:
            raise PatchError("base-aces 写入后哈希校验失败")
        rebuilt = wop_profile.official_rebuild(root)
        final = wop_profile.load_manifest(root)
        try:
            wop_profile.verify_manifest_archive(final, "aces", source_sha)
        except wop_profile.ProfileError as exc:
            raise PatchError(str(exc)) from exc
        client_sha = sha256_file(client_target)
        expected_aces = str(final.get("acesSHA256", "")).lower()
        if expected_aces != client_sha:
            raise PatchError(
                "官方 ACES 重建后 client/aces.vromfs.bin 哈希与 client-build.json 不一致"
            )
        if str(final.get("modsFingerprint", "")).lower() == "pending":
            raise PatchError("官方 ACES 重建没有更新 modsFingerprint")
    except Exception:
        try:
            _copy_replace(base_backup, base_target)
            _copy_replace(client_backup, client_target)
            os.chmod(manifest_path, 0o666)
            shutil.copy2(manifest_backup, manifest_path)
        except Exception:
            pass
        raise
    return {
        "target": str(base_target),
        "installedClient": str(client_target),
        "backup": str(backup_dir),
        "sha256": source_sha,
        "clientSHA256": client_sha,
        "oldManifest": old_manifest,
        "rebuild": rebuilt.get("result"),
        "targetKind": "base-aces",
    }


def install_archive_file(source: Path, archive_name: str, game_root: Path,
                         *, force: bool = False) -> dict:
    source = Path(source)
    if not source.is_file():
        raise PatchError(f"待安装归档不存在: {source}")
    source_sha = sha256_file(source)
    game_root = Path(game_root)
    profile = game_profile(game_root)
    if archive_name == "aces" and profile["is095Plus"]:
        return install_aces_base_plus(source, game_root, force=force)
    target = target_archive_path(game_root, archive_name, profile)
    if not target.is_file():
        raise PatchError(f"游戏目录缺少目标归档: {target}")
    if not force:
        if file_is_locked(target):
            raise PatchError(f"目标归档被占用，请退出游戏: {target}")
        age = newest_log_age(game_root)
        if age is not None and age < 10:
            raise PatchError(f"游戏日志刚刚还在写入（{age:.1f} 秒前），请等待游戏退出")
    backup_dir = game_root / "backups" / ("wop-patch-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(target, backup_dir / target.name)
    manifest_path = game_root / "data" / "client-build.json"
    backup_archive = backup_dir / target.name
    backup_manifest = None
    if manifest_path.is_file():
        backup_manifest = backup_dir / manifest_path.name
        shutil.copy2(manifest_path, backup_manifest)
    try:
        if source.resolve() != target.resolve():
            _copy_replace(source, target)
        if manifest_path.is_file():
            update_client_manifest(manifest_path, archive_name, source_sha, profile)
        if sha256_file(target) != source_sha:
            raise PatchError("安装后归档哈希校验失败")
    except Exception:
        try:
            _copy_replace(backup_archive, target)
            if backup_manifest is not None:
                os.chmod(manifest_path, 0o666)
                shutil.copy2(backup_manifest, manifest_path)
        except Exception:
            pass
        raise
    return {
        "target": str(target),
        "backup": str(backup_dir),
        "sha256": source_sha,
    }


def adopt_archive(archive: str, game_root: Path,
                  source: Path | None = None,
                  project_root: Path | None = None) -> dict:
    root = Path(project_root) if project_root is not None else find_project_root(None)
    setup_vromfs(root)
    game_root = Path(game_root)
    profile = game_profile(game_root)
    if archive == "aces" and profile["is095Plus"]:
        source = Path(source) if source else Path(profile["baseAcesPath"])
        if not source.is_file():
            raise PatchError(f"待登记的基础 ACES 不存在: {source}")
        image = read_archive(source)
        return install_archive_file(source, "aces", game_root, force=True)
    source = Path(source) if source else target_archive_path(game_root, archive, profile)
    image = read_archive(source)
    manifest_path = game_root / "data" / "client-build.json"
    if not manifest_path.is_file():
        raise PatchError(f"缺少客户端清单: {manifest_path}")
    old = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    key = wop_profile.manifest_key(archive)
    backup_dir = game_root / "backups" / ("wop-adopt-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(manifest_path, backup_dir / manifest_path.name)
    update_client_manifest(manifest_path, archive, image.sha256, profile)
    return {
        "ok": True,
        "archive": archive,
        "source": str(source),
        "sha256": image.sha256,
        "previousSHA256": str(old.get(key, "")).lower(),
        "manifest": str(manifest_path),
        "backup": str(backup_dir),
    }


def cmd_adopt(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    game_root = Path(args.game_root) if args.game_root else root
    result = adopt_archive(
        args.archive,
        game_root,
        Path(args.source) if args.source else None,
        project_root=root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def file_is_locked(path: Path) -> bool:
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    GENERIC_READ = 0x80000000
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x80
    handle = kernel32.CreateFileW(
        str(path), GENERIC_READ, 0, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None
    )
    if handle == wintypes.HANDLE(-1).value:
        return True
    kernel32.CloseHandle(handle)
    return False


def newest_log_age(game_root: Path):
    try:
        directory = Path(game_root) / "client" / ".game_logs"
        if not directory.is_dir():
            return None
        logs = list(directory.glob("*.clog"))
        if not logs:
            return None
        newest = max(p.stat().st_mtime for p in logs)
        return max(0.0, time.time() - newest)
    except Exception:
        return None


def update_client_manifest(path: Path, archive_name: str, new_hash: str,
                           profile: dict | None = None):
    path = Path(path)
    game_root = path.resolve().parent.parent
    profile = profile or game_profile(game_root)
    data = wop_profile.load_manifest(game_root)
    try:
        wop_profile.update_manifest_archive(data, archive_name, new_hash)
    except wop_profile.ProfileError as exc:
        raise PatchError(str(exc)) from exc
    wop_profile.save_manifest(game_root, data)
    check = wop_profile.load_manifest(game_root)
    try:
        wop_profile.verify_manifest_archive(check, archive_name, new_hash)
    except wop_profile.ProfileError as exc:
        raise PatchError(str(exc)) from exc


def cmd_build(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    out = args.out or (Path("out") / (archive_name_from_path(Path(args.target)) + ".woppatch"))
    manifest = build_patch(
        Path(args.base), Path(args.target), Path(out),
        patch_id=args.id, name=args.name, version=args.version,
        description=args.description, strict_archive=args.strict_archive,
        archive_name_override=args.archive,
        readme_path=Path(args.readme) if args.readme else None,
        builtin=args.builtin,
    )
    print(json.dumps({
        "ok": True,
        "patch": str(Path(out)),
        "id": manifest["id"],
        "operations": len(manifest["operations"]),
        "changed": manifest["result"]["changed"],
        "readme": manifest.get("readme"),
        "baseSHA256": manifest["base"]["archiveSHA256"][0],
        "targetSHA256": manifest["result"]["archiveSHA256"],
    }, ensure_ascii=False, indent=2))


def cmd_inspect(args):
    manifest = verify_package(Path(args.patch))
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


def cmd_profile(args):
    root = find_project_root(args.project_root)
    if args.remember:
        configure_root(root, persist=True)
    profile = game_profile(Path(args.game_root) if args.game_root else root)
    profile["resourceLockBusy"] = wop_profile.resource_lock_busy(
        Path(profile["gameRoot"])
    )
    profile["archivePaths"] = {
        name: str(target_archive_path(Path(profile["gameRoot"]), name, profile))
        for name in ("gui", "game", "char", "lang", "aces")
    }
    profile["installedPaths"] = {
        name: str(wop_profile.installed_path(Path(profile["gameRoot"]), name))
        for name in ("gui", "game", "char", "lang", "aces")
    }
    print(json.dumps(profile, ensure_ascii=False, indent=2))


def cmd_apply(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    patches = [Path(p) for p in args.patch]
    if not patches:
        raise PatchError("至少需要一个 --patch")
    first = verify_package(patches[0])
    archive = first["archive"]
    baseline = None
    if args.base:
        base_path = Path(args.base)
        base_source = "explicit"
    else:
        baseline = get_baseline(archive)
        if baseline:
            base_path = baseline["path"]
            base_source = "baseline"
        else:
            current_profile = game_profile(root)
            base_path = target_archive_path(root, archive, current_profile)
            base_source = "current"
            print(
                f"WARN: {archive} 尚未设置基线，使用当前受管归档。"
                f"建议先运行 baseline capture --archive {archive} --source <受管归档>。",
                file=sys.stderr,
            )
    current_profile = game_profile(root)
    if archive == "aces" and current_profile["is095Plus"]:
        client_aces = (root / "client" / "aces.vromfs.bin").resolve()
        if base_path.resolve() == client_aces:
            raise PatchError(
                "0.9.5+ 不能把 client/aces.vromfs.bin 作为补丁 base；"
                f"请使用 {current_profile['baseAcesPath']}（data/client-base 基础归档）。"
            )
    if args.dry_run and args.install:
        raise PatchError("--dry-run 不能与 --install 同时使用")
    if not args.dry_run and not args.out:
        raise PatchError("非 dry-run 模式必须指定 --out")
    result = merge_patches(
        base_path, patches, Path(args.out) if args.out else None, install=args.install,
        game_root=Path(args.game_root) if args.game_root else None,
        project_root=root, force=args.force,
        work_tree=Path(args.work_tree) if args.work_tree else None,
        dry_run=args.dry_run,
    )
    result["baseSource"] = base_source
    result["baselineSHA256"] = baseline["sha256"] if baseline else None
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_baseline(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    action = args.baseline_command
    if action == "status":
        print(json.dumps(baseline_status(args.archive), ensure_ascii=False, indent=2))
        return
    if action == "list":
        print(json.dumps(baseline_status(None), ensure_ascii=False, indent=2))
        return
    if action == "capture":
        result = capture_baseline(
            Path(args.source), args.archive, force=args.force,
            project_root=root,
        )
        result["path"] = str(result["path"])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    raise PatchError(f"未知 baseline 操作: {action}")



def cmd_state(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    action = args.state_command
    if action in ("show", "list"):
        print(json.dumps(state_show(args.archive), ensure_ascii=False, indent=2))
        return
    if action == "set":
        result = state_set_patches(args.archive, [Path(p) for p in args.patch])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    raise PatchError(f"未知 state 操作: {action}")


def cmd_enable(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    patches = [Path(p) for p in args.patch]
    if not patches:
        raise PatchError("至少需要一个 --patch")
    first = verify_package(patches[0])
    archive = args.archive or first["archive"]
    print(json.dumps(state_enable(archive, patches), ensure_ascii=False, indent=2))


def cmd_disable(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    if not args.id and not args.patch:
        raise PatchError("disable 至少需要 --id 或 --patch")
    print(json.dumps(
        state_disable(args.archive, args.id, [Path(p) for p in args.patch]),
        ensure_ascii=False, indent=2,
    ))


def cmd_sync(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    result = sync_archive(
        args.archive,
        Path(args.out) if args.out else None,
        install=args.install,
        game_root=Path(args.game_root) if args.game_root else None,
        project_root=root,
        force=args.force,
        dry_run=args.dry_run,
        work_tree=Path(args.work_tree) if getattr(args, "work_tree", None) else None,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def restore_all_baselines(game_root: Path, *, project_root: Path | None = None,
                          dry_run: bool = False) -> dict:
    """Clear every enabled patch and restore all captured baselines.

    GUI and game are restored by copying their baseline archives.  On WOP
    0.9.5+ ACES is restored through its base-aces baseline and the normal
    official rebuild.  A snapshot of the current client archives, base-aces,
    manifest and WOP state is kept so a failed multi-archive restore can be
    rolled back as one operation.
    """
    root = Path(project_root) if project_root is not None else find_project_root(None)
    setup_vromfs(root)
    game_root = Path(game_root)
    profile = game_profile(game_root)
    state = load_patch_state()
    state_existed = STATE_FILE.is_file()

    selected = []
    for archive in ("gui", "game", "char", "lang", "aces"):
        baseline = get_baseline(archive)
        if baseline is not None:
            selected.append((archive, baseline))
    if not selected:
        raise PatchError("没有任何已捕获基线的归档，无法恢复出厂基线")

    if dry_run:
        return {
            "ok": True,
            "dryRun": True,
            "archives": [
                {"archive": archive, "baselineSHA256": baseline["sha256"]}
                for archive, baseline in selected
            ],
        }

    backup_dir = game_root / "backups" / (
        "wop-restore-baselines-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    )
    backup_dir.mkdir(parents=True, exist_ok=False)
    backups = []

    def add_backup(path: Path, label: str) -> None:
        source = Path(path)
        if source.is_file():
            backup = backup_dir / label
            shutil.copy2(source, backup)
            backups.append((source, backup))

    manifest_path = game_root / "data" / "client-build.json"
    add_backup(STATE_FILE, "patches.json")
    add_backup(manifest_path, "client-build.json")
    add_backup(game_root / "data" / STATUS_FILE_NAME, "patchloader-status.json")
    for archive, _baseline in selected:
        add_backup(game_root / "client" / f"{archive}.vromfs.bin", f"client-{archive}.vromfs.bin")
    if profile["is095Plus"]:
        add_backup(Path(profile["baseAcesPath"]), "base-aces.vromfs.bin")

    try:
        for archive, baseline in selected:
            entry = _archive_state(state, archive, create=True)
            entry["baselineSHA256"] = baseline["sha256"]
            entry["enabled"] = []
            entry["lastAppliedEnabled"] = []
        save_patch_state(state)

        results = []
        for archive, baseline in selected:
            baseline_path = Path(baseline["path"])
            if archive == "aces" and profile["is095Plus"]:
                # The installer checks the current hash and lock before touching the base.
                installed = install_aces_base_plus(baseline_path, game_root, force=False)
                output_sha = installed["clientSHA256"]
            else:
                installed = install_archive_file(
                    baseline_path, archive, game_root, force=False,
                )
                output_sha = installed.get("sha256") or baseline["sha256"]

            entry = _archive_state(state, archive, create=True)
            entry["baselineSHA256"] = baseline["sha256"]
            entry["enabled"] = []
            entry["lastAppliedEnabled"] = []
            entry["lastOutputSHA256"] = output_sha
            entry["updatedUTC"] = now_utc()
            entry["lastSyncedUTC"] = now_utc()
            save_patch_state(state)
            results.append({
                "archive": archive,
                "baselineSHA256": baseline["sha256"],
                "outputSHA256": output_sha,
                "installed": installed,
            })

        write_patch_status(game_root)
        return {
            "ok": True,
            "dryRun": False,
            "backup": str(backup_dir),
            "archives": results,
        }
    except Exception:
        # install_archive_file()/install_aces_base_plus() keep their own
        # per-archive backups, but a multi-archive restore must also roll back
        # the archives restored before the failure.
        for target, backup in backups:
            try:
                _copy_replace(backup, target)
            except Exception:
                pass
        if not state_existed:
            try:
                STATE_FILE.unlink(missing_ok=True)
            except Exception:
                pass
        raise


def cmd_restore_baselines(args):
    root = find_project_root(args.project_root)
    setup_vromfs(root)
    game_root = Path(args.game_root) if args.game_root else root
    result = restore_all_baselines(
        game_root,
        project_root=root,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_verify(args):
    manifest = verify_package(Path(args.patch))
    print(json.dumps({
        "ok": True,
        "patch": str(Path(args.patch)),
        "id": manifest["id"],
        "archive": manifest["archive"],
        "description": manifest.get("description", ""),
        "readme": manifest.get("readme"),
        "operations": len(manifest["operations"]),
        "changed": manifest["result"]["changed"],
    }, ensure_ascii=False, indent=2))


def cmd_readme(args):
    text = read_patch_readme(Path(args.patch))
    if text is None:
        raise PatchError("补丁没有附带说明文件（manifest.readme）")
    print(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", help="WarThunderOffline 项目根目录（自动探测可省略）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="从 base/target 归档生成 .woppatch")
    p_build.add_argument("--base", required=True)
    p_build.add_argument("--target", required=True)
    p_build.add_argument("--out")
    p_build.add_argument("--id", required=True)
    p_build.add_argument("--name", required=True)
    p_build.add_argument("--version", default="1.0.0")
    p_build.add_argument("--description", default="")
    p_build.add_argument("--readme", help="可选：UTF-8 说明文件，嵌入为包内 README.md")
    p_build.add_argument("--builtin", action="store_true", help="标记为加载器内置补丁（默认启用、不可移除）")
    p_build.add_argument("--archive", help="目标归档名（默认从 target 文件名推断，例如 gui）")
    p_build.add_argument("--strict-archive", action="store_true",
                         help="只允许在 base 归档哈希完全匹配时应用")
    p_build.set_defaults(func=cmd_build)

    p_profile = sub.add_parser("profile", help="检测 WOP 2.63.0.9 及受管归档路径")
    p_profile.add_argument('--remember', action='store_true', help='保存相对 WOP 路径')
    p_profile.add_argument("--game-root", help="游戏根目录；默认 project-root")
    p_profile.set_defaults(func=cmd_profile)

    p_inspect = sub.add_parser("inspect", help="显示并校验补丁 manifest")
    p_inspect.add_argument("--patch", required=True)
    p_inspect.set_defaults(func=cmd_inspect)

    p_verify = sub.add_parser("verify", help="校验补丁包")
    p_verify.add_argument("--patch", required=True)
    p_verify.set_defaults(func=cmd_verify)

    p_readme = sub.add_parser("readme", help="输出补丁包内的说明文件")
    p_readme.add_argument("--patch", required=True)
    p_readme.set_defaults(func=cmd_readme)

    p_baseline = sub.add_parser("baseline", help="管理每台机器/每个归档的不可变基线")
    baseline_sub = p_baseline.add_subparsers(dest="baseline_command", required=True)
    p_baseline_status = baseline_sub.add_parser("status", help="查看某个归档的基线")
    p_baseline_status.add_argument("--archive", default=DEFAULT_ARCHIVE)
    p_baseline_list = baseline_sub.add_parser("list", help="列出所有已捕获基线")
    p_baseline_capture = baseline_sub.add_parser("capture", help="把现有归档捕获为基线")
    p_baseline_capture.add_argument("--archive", help="归档名；默认从 source 文件名推断")
    p_baseline_capture.add_argument("--source", required=True)
    p_baseline_capture.add_argument("--force", action="store_true",
                                    help="已有不同基线时强制替换记录（旧文件保留）")
    p_baseline.set_defaults(func=cmd_baseline)

    p_state = sub.add_parser("state", help="查看或设置启用的补丁列表")
    state_sub = p_state.add_subparsers(dest="state_command", required=True)
    p_state_show = state_sub.add_parser("show", help="查看某归档的启用列表")
    p_state_show.add_argument("--archive", default=DEFAULT_ARCHIVE)
    p_state_list = state_sub.add_parser("list", help="查看所有归档的启用列表")
    p_state_list.add_argument("--archive", default=None)
    p_state_set = state_sub.add_parser("set", help="用给定补丁精确替换启用列表")
    p_state_set.add_argument("--archive", default=DEFAULT_ARCHIVE)
    p_state_set.add_argument("--patch", action="append", default=[])
    p_state.set_defaults(func=cmd_state)

    p_enable = sub.add_parser("enable", help="把补丁加入启用列表")
    p_enable.add_argument("--archive", help="归档名；默认从补丁 manifest 推断")
    p_enable.add_argument("--patch", action="append", default=[])
    p_enable.set_defaults(func=cmd_enable)

    p_disable = sub.add_parser("disable", help="从启用列表移除补丁")
    p_disable.add_argument("--archive", default=DEFAULT_ARCHIVE)
    p_disable.add_argument("--id", action="append", default=[])
    p_disable.add_argument("--patch", action="append", default=[])
    p_disable.set_defaults(func=cmd_disable)

    p_sync = sub.add_parser("sync", help="从基线重建启用列表对应的归档")
    p_sync.add_argument("--archive", default=DEFAULT_ARCHIVE)
    p_sync.add_argument("--out")
    p_sync.add_argument("--install", action="store_true")
    p_sync.add_argument("--game-root")
    p_sync.add_argument("--force", action="store_true")
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--work-tree", help="可选：已解包目录树，用于受限环境/调试")
    p_sync.set_defaults(func=cmd_sync)

    p_restore = sub.add_parser(
        "restore-baselines",
        help="清空全部补丁，并把所有已捕获基线的归档恢复为基线",
    )
    p_restore.add_argument("--game-root", help="游戏根目录；默认 project-root")
    p_restore.add_argument("--dry-run", action="store_true",
                           help="只列出将恢复的归档，不写文件")
    p_restore.set_defaults(func=cmd_restore_baselines)

    p_adopt = sub.add_parser("adopt", help="把当前/指定归档登记为清单当前哈希（不改归档）")
    p_adopt.add_argument("--archive", default=DEFAULT_ARCHIVE)
    p_adopt.add_argument("--source", help="默认使用游戏 client/<archive>.vromfs.bin")
    p_adopt.add_argument("--game-root", help="游戏根目录；默认 project-root")
    p_adopt.set_defaults(func=cmd_adopt)

    p_apply = sub.add_parser("apply", help="应用一个或多个补丁并重建归档")
    p_apply.add_argument("--base", help="base 归档；省略时优先使用已捕获基线")
    p_apply.add_argument("--patch", action="append", default=[])
    p_apply.add_argument("--out", help="合并后的归档；dry-run 时可省略")
    p_apply.add_argument("--dry-run", action="store_true", help="只校验 base/preimage/冲突，不写文件")
    p_apply.add_argument("--install", action="store_true")
    p_apply.add_argument("--game-root", help="--install 时的游戏根目录；默认同 project-root")
    p_apply.add_argument("--work-tree", help="可选：可写的已解包目录树（通常是现成归档目录的副本）")
    p_apply.add_argument("--force", action="store_true", help="跳过占用/日志检查（危险）")
    p_apply.set_defaults(func=cmd_apply)

    args = parser.parse_args(argv)
    try:
        if not args.project_root and getattr(args, 'game_root', None):
            args.project_root = args.game_root
        return args.func(args)
    except (PatchError, wop_profile.ProfileError, OSError, ValueError, ImportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

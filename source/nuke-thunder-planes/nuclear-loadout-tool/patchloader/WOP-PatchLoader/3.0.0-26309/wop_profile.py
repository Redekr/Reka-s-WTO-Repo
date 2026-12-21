"""WOP 0.9.5 / 0.9.5+ profile detection and ACES base-resource helpers.

WOP 0.9.5+ keeps the mod-loadable ACES archive at

    data/client-base/<clientVersion>/aces.vromfs.bin

and rebuilds client/aces.vromfs.bin from that base plus Mod/ overlays.  Patching
client/aces directly is washed away by the official resource rebuild, so the
loader must write the base archive and then run the official rebuild tool.

This module is deliberately dependency-free (except the game root) so it can be
unit-tested and imported by wop_patch.py without pulling in VROMFS codecs.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

CLIENT_VERSION = '2.63.0.9'
PROFILE_095 = "wop-095"
PROFILE_095P = "wop-095p"
ARCHIVE_MANIFEST_KEYS = {
    "gui": "guiSHA256",
    "char": "charSHA256",
    "game": "gameSHA256",
    "aces": "acesSHA256",
    "lang": "langSHA256",
    "lang_extra": "lang_extraSHA256",
    "mis": "misSHA256",
    "wwdata": "wwdataSHA256",
}


class ProfileError(RuntimeError):
    pass


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(game_root: Path) -> dict:
    path = Path(game_root) / "data" / "client-build.json"
    if not path.is_file():
        raise ProfileError(f"缺少 data/client-build.json: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise ProfileError(f"client-build.json 不是有效 JSON: {path}") from exc
    if not isinstance(data, dict):
        raise ProfileError("client-build.json 顶层必须是对象")
    return data


def save_manifest(game_root: Path, data: dict) -> None:
    path = Path(game_root) / "data" / "client-build.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".wop-profile.tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _safe_base_path(game_root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative:
        raise ProfileError("resourceBuild.baseAcesArchive 为空")
    if "\\" in relative or ":" in relative or relative.startswith("/"):
        raise ProfileError("resourceBuild.baseAcesArchive 路径非法")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ProfileError("resourceBuild.baseAcesArchive 路径非法")
    root = Path(game_root).resolve()
    path = (root / pure).resolve()
    try:
        path.relative_to((root / "data" / "client-base").resolve())
    except ValueError as exc:
        raise ProfileError("resourceBuild.baseAcesArchive 越界") from exc
    return path


def detect_profile(game_root: Path) -> dict:
    """Accept only the 26309 resource-build layout; never fall back to client ACES."""
    root = Path(game_root).resolve()
    manifest = load_manifest(root)
    version = str(manifest.get("clientVersion", ""))
    if version != CLIENT_VERSION:
        raise ProfileError(f'需要 WOP {CLIENT_VERSION}，实际版本：{version}')
    profile = {
        "kind": PROFILE_095,
        "gameRoot": str(root),
        "clientVersion": version,
        "displayVersion": manifest.get("displayVersion", version),
        "manifestPath": str(root / "data" / "client-build.json"),
        "baseAcesArchive": None,
        "baseAcesPath": None,
        "baseAcesSHA256": None,
        "baseAcesHashOK": None,
        "acesManagedBy": "client",
        "modsFingerprint": manifest.get("modsFingerprint"),
    }
    resource = manifest.get("resourceBuild")
    if not isinstance(resource, dict) or resource.get('schemaVersion') != 2:
        raise ProfileError('需要 resourceBuild.schemaVersion=2')
    if resource.get('baseAcesArchive') != f'data/client-base/{version}/aces.vromfs.bin':
        raise ProfileError('基础 ACES 路径与 WOP 2.63.0.9 不符')
    if resource:
        relative = resource.get("baseAcesArchive")
        base_path = _safe_base_path(root, relative)
        if not base_path.is_file():
            raise ProfileError(f"0.9.5+ 基础 ACES 不存在: {base_path}")
        if str(resource.get("clientVersion", "")) != version:
            raise ProfileError("resourceBuild.clientVersion 与 clientVersion 不一致")
        expected = str(resource.get("baseAcesSHA256", "")).lower()
        actual = sha256_file(base_path)
        profile.update({
            "kind": PROFILE_095P,
            "baseAcesArchive": relative,
            "baseAcesPath": str(base_path),
            "baseAcesSHA256": expected,
            "baseAcesHashOK": bool(expected and actual == expected),
            "acesManagedBy": "base-aces+official-rebuild",
        })
    profile["is095Plus"] = profile["kind"] == PROFILE_095P
    return profile


def archive_path(game_root: Path, archive: str, profile: dict | None = None) -> Path:
    """Path a VROMFS patch should be built/applied against for an archive."""
    manifest_key(archive)
    root = Path(game_root)
    profile = profile or detect_profile(root)
    if archive == "aces" and profile["is095Plus"]:
        return Path(profile["baseAcesPath"])
    return root / "client" / f"{archive}.vromfs.bin"


def installed_path(game_root: Path, archive: str) -> Path:
    """Actually loaded client archive path."""
    return Path(game_root) / "client" / f"{archive}.vromfs.bin"


def manifest_key(archive: str) -> str:
    key = ARCHIVE_MANIFEST_KEYS.get(archive)
    if not key:
        raise ProfileError(f"client-build.json 不支持归档: {archive}")
    return key


def update_manifest_archive(manifest: dict, archive: str, new_sha256: str) -> dict:
    """Update one archive field, preserving all other client-build data.

    For ACES on 0.9.5+ this updates resourceBuild.baseAcesSHA256 (the source of
    the official rebuild) rather than the installed acesSHA256.
    """
    new_sha256 = str(new_sha256).lower()
    if archive == "aces" and isinstance(manifest.get("resourceBuild"), dict):
        resource = manifest["resourceBuild"]
        resource["baseAcesSHA256"] = new_sha256
        # Force the official rebuild to recompute despite an unchanged Mod set.
        manifest["modsFingerprint"] = "pending"
        return manifest
    key = manifest_key(archive)
    if key not in manifest:
        raise ProfileError(f"client-build.json 缺少 {key}")
    manifest[key] = new_sha256
    return manifest


def verify_manifest_archive(manifest: dict, archive: str, expected_sha256: str) -> None:
    expected = str(expected_sha256).lower()
    if archive == "aces" and isinstance(manifest.get("resourceBuild"), dict):
        actual = str(manifest.get("resourceBuild", {}).get("baseAcesSHA256", "")).lower()
    else:
        actual = str(manifest.get(manifest_key(archive), "")).lower()
    if actual != expected:
        raise ProfileError(f"client-build.json 中的 {archive} 哈希未更新")


def resource_lock_busy(game_root: Path) -> bool:
    """Probe the official rebuild lock without relying on file existence.

    msvcrt.locking() leaves the 1-byte lock file behind after a process exits;
    only a successful non-blocking lock proves that no rebuild is active.
    """
    path = Path(game_root) / "work" / "mod-runtime" / "resource-build.lock"
    if not path.is_file():
        return False
    if os.name != "nt":
        return False
    import msvcrt

    with path.open("r+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    return False


def official_rebuild(game_root: Path, *, timeout: int = 600) -> dict:
    """Run the game's official ACES rebuild from the current base archive."""
    root = Path(game_root).resolve()
    tool = root / "tools" / "rebuild_mod_resources.py"
    if not tool.is_file():
        raise ProfileError(f"0.9.5+ 缺少官方重建工具: {tool}")
    runtime_python = root / "runtime" / "python" / "python.exe"
    python = str(runtime_python) if runtime_python.is_file() else sys.executable
    if not Path(python).is_file():
        raise ProfileError(f"找不到可用的 Python 运行时: {python}")
    if resource_lock_busy(root):
        raise ProfileError("官方资源重建正在进行（resource-build.lock 被占用），请稍后重试")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [python, "-X", "utf8", str(tool)],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    if proc.returncode != 0:
        detail = (stderr or stdout or "").strip()
        if len(detail) > 4000:
            detail = detail[-4000:]
        raise ProfileError(f"官方 ACES 重建失败 (exit {proc.returncode}): {detail}")
    parsed = None
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            parsed = json.loads(line)
            break
        except Exception:
            continue
    return {"ok": True, "stdout": stdout, "stderr": stderr, "result": parsed}

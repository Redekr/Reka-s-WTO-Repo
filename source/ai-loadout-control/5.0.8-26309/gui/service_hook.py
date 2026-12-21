"""Install/remove the normal-startup hook for the infantry scenario plugin.

The plugin normally needs ``runner.py`` (plugin mode).  This module inserts a
small marked block into ``backend/service.py`` so the ordinary
``Start-Offline.ps1`` startup also installs the plugin in-process.

All changes are byte-exact reversible: the original service.py is backed up and
the backup path is recorded in ``work/infantry-plugin/service-hook/manifest.json``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

MARKER_START = "# --- WOP-INFANTRY-SCENARIO-HOOK v1 features=map,era,time,weather,vehicles,uses ---"
MARKER_END = "# --- end WOP-INFANTRY-SCENARIO-HOOK ---"
TEAMSIZE_START = "# --- WOP-INFANTRY-TEAMSIZE-HOOK v1 ---"
TEAMSIZE_END = "# --- end WOP-INFANTRY-TEAMSIZE-HOOK ---"
TEAMSIZE_ORIGINAL = (
    "                elif event:\n"
    "                    bot_count, size_name = (31, 'large') if event_id == great_war.EVENT_ID else (15, 'small')\n"
)
TEAMSIZE_PATCH = (
    "                elif event:\n"
    "                    " + TEAMSIZE_START + "\n"
    "                    if event_id == infantry.EVENT_ID and 'infantryUnits' in match and hasattr(infantry, 'scenario_bot_count'):\n"
    "                        bot_count, size_name = infantry.scenario_bot_count()\n"
    "                    else:\n"
    "                        bot_count, size_name = (31, 'large') if event_id == great_war.EVENT_ID else (15, 'small')\n"
    "                    " + TEAMSIZE_END + "\n"
)
HOOK = (
    MARKER_START + "\n"
    "try:\n"
    "    _wop_plugin_dir = Path(__file__).resolve().parents[1] / \"redekr's fix\" / \"infantry-plugin\"\n"
    "    if _wop_plugin_dir.is_dir():\n"
    "        if str(_wop_plugin_dir) not in sys.path:\n"
    "            sys.path.insert(0, str(_wop_plugin_dir))\n"
    "        from wop_infantry_plugin import patcher as _wop_patcher\n"
    "        _wop_patcher.install(infantry)\n"
    "except Exception:\n"
    "    pass\n"
    + MARKER_END + "\n"
)


def service_path(root: Path) -> Path:
    return Path(root) / "backend" / "service.py"


def work_dir(root: Path) -> Path:
    return Path(root) / "work" / "infantry-plugin" / "service-hook"


def manifest_path(root: Path) -> Path:
    return work_dir(root) / "manifest.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def game_running() -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq aces.exe", "/NH"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return "aces.exe" in (result.stdout or "").lower()
    except OSError:
        return False


def load_manifest(root: Path) -> dict:
    try:
        data = json.loads(manifest_path(root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_manifest(root: Path, data: dict) -> None:
    path = manifest_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def has_hook(text: str) -> bool:
    return MARKER_START in text and MARKER_END in text


def _strip_hook(text: str) -> str:
    start = text.find(MARKER_START)
    end = text.find(MARKER_END)
    if start < 0 or end < 0 or end < start:
        return text
    end += len(MARKER_END)
    while end < len(text) and text[end] in "\r\n":
        end += 1
    return _strip_teamsize_patch(text[:start] + text[end:])


def has_teamsize_patch(text: str) -> bool:
    return TEAMSIZE_START in text and TEAMSIZE_END in text


def _strip_teamsize_patch(text: str) -> str:
    start = text.find(TEAMSIZE_START)
    end = text.find(TEAMSIZE_END)
    if start < 0 or end < 0 or end < start:
        return text
    end += len(TEAMSIZE_END)
    while end < len(text) and text[end] in "\r\n":
        end += 1
    return text[:start] + text[end:]


def _insert_teamsize_patch(text: str) -> str:
    if has_teamsize_patch(text):
        return text
    if TEAMSIZE_ORIGINAL not in text:
        return text
    return text.replace(TEAMSIZE_ORIGINAL, TEAMSIZE_PATCH, 1)


def _insert_hook(text: str) -> str:
    text = _strip_hook(text)
    needle = "import infantry\n"
    if needle not in text:
        raise RuntimeError("service.py 中找不到 `import infantry`，无法安全插入钩子")
    patched = text.replace(needle, needle + HOOK, 1)
    return _insert_teamsize_patch(patched)


def status(root: Path) -> dict:
    path = service_path(root)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    data = load_manifest(root)
    return {
        "service": str(path),
        "serviceSHA256": _sha256(path) if path.is_file() else "",
        "hookPresent": has_hook(text),
        "teamSizePatchPresent": has_teamsize_patch(text),
        "manifestPresent": bool(data),
        "manifest": data,
        "gameRunning": game_running(),
    }


def install(root: Path) -> dict:
    if game_running() and not os.environ.get("WOP_INFANTRY_SKIP_GAME_CHECK"):
        raise RuntimeError("检测到 aces.exe 正在运行，请先关闭游戏。")
    path = service_path(root)
    if not path.is_file():
        raise RuntimeError(f"找不到 " + str(path))
    original = path.read_text(encoding="utf-8")
    if has_hook(original) and load_manifest(root):
        if has_teamsize_patch(original):
            return {"ok": True, "already": True, "service": str(path)}
        patched = _insert_teamsize_patch(original)
        tmp = path.with_suffix(path.suffix + ".tmp-infantry")
        tmp.write_text(patched, encoding="utf-8")
        tmp.replace(path)
        data = load_manifest(root)
        data["patchedSHA256"] = _sha256(path)
        data["teamSizePatch"] = True
        _save_manifest(root, data)
        return {"ok": True, "upgraded": True, "service": str(path), "backup": data.get("backup", "")}
    backup_dir = work_dir(root) / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = backup_dir / f"service.py.bak-{stamp}"
    shutil.copy2(path, backup)
    patched = _insert_hook(original)
    if patched == original:
        raise RuntimeError("插入钩子后文件没有变化")
    tmp = path.with_suffix(path.suffix + ".tmp-infantry")
    tmp.write_text(patched, encoding="utf-8")
    tmp.replace(path)
    _save_manifest(root, {
        "schemaVersion": 1,
        "installedAt": stamp,
        "service": str(path),
        "backup": str(backup),
        "originalSHA256": _sha256(backup),
        "patchedSHA256": _sha256(path),
        "features": "map,era,time,weather,vehicles,uses",
        "version": 1,
    })
    return {"ok": True, "already": False, "service": str(path), "backup": str(backup)}


def uninstall(root: Path) -> dict:
    if game_running() and not os.environ.get("WOP_INFANTRY_SKIP_GAME_CHECK"):
        raise RuntimeError("检测到 aces.exe 正在运行，请先关闭游戏。")
    path = service_path(root)
    data = load_manifest(root)
    backup = Path(data["backup"]) if data.get("backup") else None
    if backup and backup.is_file():
        tmp = path.with_suffix(path.suffix + ".restore")
        shutil.copy2(backup, tmp)
        tmp.replace(path)
        try:
            manifest_path(root).unlink()
        except OSError:
            pass
        return {"ok": True, "restored": str(path), "backup": str(backup)}
    text = path.read_text(encoding="utf-8")
    if not has_hook(text):
        return {"ok": True, "already": True, "service": str(path)}
    tmp = path.with_suffix(path.suffix + ".tmp-infantry")
    tmp.write_text(_strip_teamsize_patch(_strip_hook(text)), encoding="utf-8")
    tmp.replace(path)
    return {"ok": True, "stripped": True, "service": str(path)}

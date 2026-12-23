"""Offline profile optimizer.

The local profile keeps a full copy of every battle's squad ledger
(``battleHistory[].squads``).  Only the most recent battle results screen reads
that field, so older records can be trimmed without losing statistics.  This
module rewrites ``profile.sqlite3`` and its ``profile.json`` mirror while the
game service is stopped, with a timestamped backup first.

Pure stdlib on purpose: importable without tkinter so tests can exercise it.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import time
from datetime import datetime
from pathlib import Path

DB_FILE = "profile.sqlite3"
PROFILE_FILE = "profile.json"
DEFAULT_PORT = 43173
DEFAULT_KEEP = 10


class OptimizeError(RuntimeError):
    """Raised when the profile cannot be optimized safely."""


# ── 发现存档 ────────────────────────────────────────────────────────────
def find_profiles(root) -> list[dict]:
    """扫描 <root>/Save/*/profile.sqlite3，返回按修改时间倒序的存档列表。"""
    root = Path(root)
    save_root = root / "Save"
    result = []
    if not save_root.is_dir():
        return result
    for directory in sorted(save_root.iterdir()):
        db = directory / DB_FILE
        if not directory.is_dir() or not db.is_file():
            continue
        try:
            db_size = db.stat().st_size
            modified = db.stat().st_mtime
        except OSError:
            continue
        profile_json = directory / PROFILE_FILE
        try:
            json_size = profile_json.stat().st_size if profile_json.is_file() else 0
        except OSError:
            json_size = 0
        result.append({"name": directory.name, "directory": directory,
                       "db_size": db_size, "json_size": json_size,
                       "modified": modified})
    result.sort(key=lambda item: item["modified"], reverse=True)
    return result


def service_port(root) -> int:
    """从 runtime.json 读取当前本地服务端口（找不到时用默认端口）。"""
    root = Path(root)
    candidates = []
    save_root = root / "Save"
    if save_root.is_dir():
        for directory in save_root.iterdir():
            runtime = directory / "runtime.json"
            if runtime.is_file():
                candidates.append(runtime)
    work = root / "work"
    if work.is_dir():
        for directory in work.iterdir():
            runtime = directory / "runtime.json"
            if directory.is_dir() and runtime.is_file():
                candidates.append(runtime)
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    for runtime in candidates:
        try:
            data = json.loads(runtime.read_text(encoding="utf-8-sig"))
            url = str(data.get("baseUrl") or "")
            if ":" in url:
                return int(url.rsplit(":", 1)[1].split("/")[0])
        except (OSError, ValueError):
            continue
    return DEFAULT_PORT


def service_running(root) -> bool:
    """本地服务端口是否可连接（连接成功说明游戏/服务仍在运行）。"""
    try:
        with socket.create_connection(("127.0.0.1", service_port(root)), timeout=1.5):
            return True
    except OSError:
        return False


def _connect(db_path, readonly=False) -> sqlite3.Connection:
    uri = f"file:{db_path}?mode=ro" if readonly else str(db_path)
    return sqlite3.connect(uri, uri=readonly, timeout=10)


# ── 扫描/预估 ───────────────────────────────────────────────────────────
def _load_history(encoded: str) -> tuple[dict, list]:
    try:
        profile = json.loads(encoded)
    except ValueError as exc:
        raise OptimizeError(f"存档 JSON 解析失败：{exc}") from exc
    if not isinstance(profile, dict):
        raise OptimizeError("存档格式无效（不是 JSON 对象）")
    history = profile.get("battleHistory")
    if not isinstance(history, list):
        history = []
    return profile, history


def _squads_bytes(record) -> int:
    if not isinstance(record, dict) or "squads" not in record:
        return 0
    return len(json.dumps(record.get("squads"), ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8"))


def _removable_indices(history: list, keep: int) -> list[int]:
    keep = max(0, int(keep))
    if keep >= len(history):
        return []
    return list(range(0, len(history) - keep))


def scan(profile_dir, keep: int = DEFAULT_KEEP) -> dict:
    """读取存档并统计：大小、历史条数、可清理的 squads 体积、预计优化后大小。"""
    profile_dir = Path(profile_dir)
    db_path = profile_dir / DB_FILE
    if not db_path.is_file():
        raise OptimizeError(f"找不到存档数据库：{db_path}")
    connection = _connect(db_path, readonly=True)
    try:
        row = connection.execute("SELECT revision,value FROM profile WHERE id=1").fetchone()
    finally:
        connection.close()
    if not row:
        raise OptimizeError("存档数据库里没有 profile 记录")
    revision, encoded = row
    profile, history = _load_history(encoded)
    indices = _removable_indices(history, keep)
    removable = sum(_squads_bytes(history[index]) for index in indices)
    kept_squads = sum(_squads_bytes(record) for record in history[len(indices):])
    encoded_bytes = len(encoded.encode("utf-8"))
    json_path = profile_dir / PROFILE_FILE
    try:
        json_bytes = json_path.stat().st_size if json_path.is_file() else 0
    except OSError:
        json_bytes = 0
    return {
        "directory": profile_dir,
        "name": profile_dir.name,
        "revision": revision,
        "history_count": len(history),
        "keep": max(0, int(keep)),
        "removable_bytes": removable,
        "kept_squads_bytes": kept_squads,
        "profile_bytes": encoded_bytes,
        "estimate_bytes": max(0, encoded_bytes - removable),
        "json_bytes": json_bytes,
        "db_bytes": db_path.stat().st_size,
    }


# ── 优化 ────────────────────────────────────────────────────────────────
def _backup(profile_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = profile_dir / f"_optimizer-backup-{stamp}"
    suffix = 1
    while backup.exists():
        backup = profile_dir / f"_optimizer-backup-{stamp}-{suffix}"
        suffix += 1
    backup.mkdir(parents=True, exist_ok=False)
    for name in (DB_FILE, PROFILE_FILE, DB_FILE + "-wal", DB_FILE + "-shm"):
        source = profile_dir / name
        if source.is_file():
            shutil.copy2(source, backup / name)
    return backup


def _write_profile_json(path: Path, schema, revision, encoded_profile: str):
    temporary = path.with_suffix(path.suffix + ".tmp")
    metadata = json.dumps({"schemaVersion": schema, "revision": revision},
                          separators=(",", ":"))
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(metadata[:-1])
        stream.write(',"profile":')
        stream.write(encoded_profile)
        stream.write("}")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def optimize(profile_dir, keep: int = DEFAULT_KEEP, *, clean_operations: bool = True,
             vacuum: bool = True, check_running: bool = True,
             progress=None) -> dict:
    """清理历史战报 squads 明细并压缩数据库；返回前后大小与备份路径。

    keep=保留最近 N 场的 squad 明细（0=全部删除；最新一场结算界面依赖它，
    因此除非确认不再需要结果页，建议 keep>=1）。
    """
    profile_dir = Path(profile_dir)
    db_path = profile_dir / DB_FILE
    if not db_path.is_file():
        raise OptimizeError(f"找不到存档数据库：{db_path}")
    if check_running:
        root = profile_dir.parent.parent
        if service_running(root):
            raise OptimizeError("游戏服务仍在运行：请先完全退出游戏，再执行优化。")
    if progress:
        progress("正在备份存档…")
    backup = _backup(profile_dir)
    if progress:
        progress("正在读取存档…")
    db_before = db_path.stat().st_size
    json_path = profile_dir / PROFILE_FILE
    json_before = json_path.stat().st_size if json_path.is_file() else 0
    connection = _connect(db_path)
    try:
        try:
            row = connection.execute("SELECT revision,value FROM profile WHERE id=1").fetchone()
            if not row:
                raise OptimizeError("存档数据库里没有 profile 记录")
            revision, encoded = row
            profile, history = _load_history(encoded)
            indices = _removable_indices(history, keep)
            removed_records = 0
            removed_bytes = 0
            for index in indices:
                record = history[index]
                if isinstance(record, dict) and "squads" in record:
                    removed_bytes += _squads_bytes(record)
                    record.pop("squads", None)
                    removed_records += 1
            if progress:
                progress("正在写入数据库…")
            schema = profile.get("schemaVersion")
            if not isinstance(schema, int):
                schema = 1
            new_revision = int(revision) + 1
            encoded_new = json.dumps(profile, ensure_ascii=False,
                                     separators=(",", ":"))
            with connection:
                connection.execute(
                    "UPDATE profile SET revision=?, value=? WHERE id=1",
                    (new_revision, encoded_new))
                if clean_operations:
                    connection.execute("DELETE FROM operations")
        except sqlite3.Error as exc:
            raise OptimizeError(f"数据库写入失败：{exc}") from exc
    finally:
        connection.close()
    if progress:
        progress("正在压缩数据库…")
    if vacuum:
        connection = _connect(db_path)
        try:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            connection.execute("VACUUM")
        except sqlite3.Error as exc:
            raise OptimizeError(f"数据库压缩失败（存档已备份）：{exc}") from exc
        finally:
            connection.close()
    if progress:
        progress("正在同步 profile.json…")
    _write_profile_json(json_path, schema, new_revision, encoded_new)
    db_after = db_path.stat().st_size
    json_after = json_path.stat().st_size if json_path.is_file() else 0
    return {
        "backup": backup,
        "removed_records": removed_records,
        "removed_bytes": removed_bytes,
        "history_count": len(history),
        "keep": max(0, int(keep)),
        "revision": new_revision,
        "db_before": db_before,
        "db_after": db_after,
        "json_before": json_before,
        "json_after": json_after,
    }


def format_bytes(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if abs(number) < 1024 or unit == "GB":
            return f"{number:.1f}{unit}" if unit != "B" else f"{int(number)}B"
        number /= 1024.0
    return f"{number:.1f}GB"

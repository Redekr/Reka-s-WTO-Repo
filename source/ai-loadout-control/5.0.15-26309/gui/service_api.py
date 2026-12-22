"""Client for the local offline profile service (http://127.0.0.1:43173).

Map bans live in the authoritative SQLite store, so they can only be changed
through the service API while the game is running. Discovery follows the same
runtime.json the launcher writes into Save\\<account> (or the temporary
work\\login-session-* directory).

Liveness is decided by a real authenticated HTTP probe: the launcher runs the
game/service under a process isolation that hides or denies access to the
service process, and on Windows ``os.kill(pid, 0)`` is not a liveness check at
all -- it terminates the process. Never inspect the service by pid here.

The save profile can be tens of MB, so every request uses the lightest variant:
``X-WTOFFLINE-Profile-Revision`` for cheap revision reads and
``X-WTOFFLINE-Profile-Delta`` so command replies carry only the changed keys.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_NAME = "WarThunderOffline.local-profile"
PROBE_MODE = "offline_army_arcade"


class ServiceConflict(ValueError):
    """The profile revision changed under us; retry with a fresh revision."""


def _candidates(game_root):
    """runtime.json candidates: Save\\<account>\\ and work\\login-session-*\\, newest first."""
    root = Path(game_root)
    paths = []
    for pattern in ("Save/*/runtime.json", "work/login-session-*/runtime.json"):
        try:
            paths.extend(root.glob(pattern))
        except OSError:
            continue
    result = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("app") != APP_NAME:
            continue
        token, base = data.get("token"), data.get("baseUrl")
        if not isinstance(token, str) or not token or not isinstance(base, str) or not base:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        result.append({"runtime": data, "baseUrl": base.rstrip("/"), "token": token,
                       "pid": data.get("pid"), "directory": str(path.parent),
                       "mtime": mtime, "path": str(path)})
    result.sort(key=lambda item: item["mtime"], reverse=True)
    unique = []
    seen = set()
    for item in result:
        key = (item["pid"], item["token"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _service_alive(candidate, timeout=3.0):
    """Authenticated HTTP probe; loopback is permitted under the isolation."""
    request = urllib.request.Request(
        candidate["baseUrl"] + "/v1/map-preferences/" + PROBE_MODE)
    request.add_header("X-WTOFFLINE-Token", candidate["token"])
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return bool(response.status and response.status < 400)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def discover_runtime(game_root, *, max_candidates=3, timeout=3.0):
    """Find the live profile service; returns the matching runtime dict or None."""
    for candidate in _candidates(game_root)[:max_candidates]:
        if _service_alive(candidate, timeout):
            candidate["alive"] = True
            return candidate
    return None


def _error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf8")
        body = json.loads(raw)
        if isinstance(body, dict) and isinstance(body.get("error"), str):
            return body["error"]
    except (OSError, ValueError):
        pass
    return f"HTTP {exc.code}"


def _request(runtime, method, path, body=None, headers=None, timeout=8):
    url = runtime["baseUrl"] + path
    data = None if body is None else json.dumps(body).encode("utf8")
    request = urllib.request.Request(url, method=method, data=data)
    request.add_header("X-WTOFFLINE-Token", runtime["token"])
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf8")
    except urllib.error.HTTPError as exc:
        detail = _error_detail(exc)
        if exc.code == 409:
            raise ServiceConflict(detail) from exc
        raise ValueError(detail) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise ConnectionError(f"无法连接本地服务：{reason}") from exc
    try:
        return json.loads(raw) if raw else {}
    except ValueError as exc:
        raise ConnectionError("本地服务返回了无效数据，请稍后重试") from exc


def preferences(runtime, mode_id, timeout=10) -> dict:
    """One mode's map list (each map carries minBR/maxBR/banned/canBan)."""
    return _request(runtime, "GET", "/v1/map-preferences/" + mode_id, timeout=timeout)


def profile_revision(runtime, known_revision=None):
    """Cheap revision read: with a known revision the reply is ~60 bytes."""
    headers = {}
    if known_revision is not None:
        headers["X-WTOFFLINE-Profile-Revision"] = str(known_revision)
    data = _request(runtime, "GET", "/v1/profile", headers=headers, timeout=20)
    return data.get("revision")


def _refresh_revision(runtime, stale):
    """After a conflict: guess stale+1 (cheap 60-byte reply when right)."""
    data = _request(runtime, "GET", "/v1/profile",
                    headers={"X-WTOFFLINE-Profile-Revision": str(int(stale) + 1)}, timeout=20)
    return data.get("revision")


def set_map_banned(runtime, mode_id, map_id, banned, *, revision=None, retries=10):
    """Toggle one map ban; returns the command result (delta reply, tiny).

    The game client keeps writing the profile (autosave etc.), so a revision
    conflict is expected occasionally -- retry quickly with a fresh revision.
    """
    if revision is None:
        revision = profile_revision(runtime)
    last_error = None
    for attempt in range(retries):
        body = {"operationId": f"maps-{time.time_ns()}-{attempt}", "revision": revision,
                "action": "set_map_banned",
                "payload": {"modeId": mode_id, "mapId": map_id, "banned": bool(banned)}}
        try:
            return _request(runtime, "POST", "/v1/command", body,
                            headers={"X-WTOFFLINE-Profile-Delta": "1"}, timeout=20)
        except ServiceConflict as exc:
            last_error = exc
            if attempt < retries - 1:
                time.sleep(0.03 + 0.04 * attempt)
                revision = _refresh_revision(runtime, revision)
                continue
            raise ValueError(str(exc)) from exc
        except ConnectionError as exc:
            last_error = exc
            if attempt < retries - 1:
                time.sleep(0.2 * (attempt + 1))
                revision = _refresh_revision(runtime, revision)
                continue
            raise
    raise ValueError(str(last_error or "地图设置失败"))


def apply_map_selection(runtime, mode_id, allowed_levels, *, progress=None, revision=None):
    """Make exactly the allowed maps enabled (ban everything else)."""
    prefs = preferences(runtime, mode_id)
    rows = prefs.get("maps", [])
    current = {row["id"]: bool(row.get("banned")) for row in rows if isinstance(row.get("id"), str)}
    allowed = set(allowed_levels)
    unknown = allowed - set(current)
    if unknown:
        raise ValueError("地图不适用于该模式：" + "、".join(sorted(unknown)[:3]))

    from maps_view import validate_pools
    bad = validate_pools(rows, allowed)
    if bad:
        sample = "、".join(f"{value:g}" for value in bad[:5])
        raise ValueError(f"这些 BR 分档会没有可用地图：{sample}，请至少保留一张")

    banned = [map_id for map_id, is_banned in current.items()
              if map_id not in allowed and not is_banned]
    unbanned = [map_id for map_id, is_banned in current.items()
                if map_id in allowed and is_banned]
    commands = [("启用", map_id) for map_id in unbanned] + [("禁用", map_id) for map_id in banned]
    if not commands:
        return {"modeId": mode_id, "banned": 0, "unbanned": 0}
    if revision is None:
        revision = profile_revision(runtime)
    for index, (_label, map_id) in enumerate(commands):
        result = set_map_banned(runtime, mode_id, map_id, _label == "禁用", revision=revision)
        revision = result.get("revision", revision)
        if progress:
            progress(index + 1, len(commands), map_id)
    return {"modeId": mode_id, "banned": len(banned), "unbanned": len(unbanned)}

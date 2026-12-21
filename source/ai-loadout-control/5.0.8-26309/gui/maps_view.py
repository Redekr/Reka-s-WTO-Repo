"""Map catalog view: mode id → map list with BR ranges and Chinese names."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MODE_IDS = [
    {"id": "offline_army_arcade", "label": "陆战 · 街机", "group": "army", "difficulty": "arcade"},
    {"id": "offline_aviation_arcade", "label": "空战 · 街机", "group": "aviation", "difficulty": "arcade"},
    {"id": "offline_fleet_arcade", "label": "海战 · 街机", "group": "fleet", "difficulty": "arcade"},
    {"id": "offline_army_realistic", "label": "陆战 · 历史", "group": "army", "difficulty": "realistic"},
    {"id": "offline_aviation_realistic", "label": "空战 · 历史", "group": "aviation", "difficulty": "realistic"},
    {"id": "offline_fleet_realistic", "label": "海战 · 历史", "group": "fleet", "difficulty": "realistic"},
]
MODE_BY_ID = {item["id"]: item for item in MODE_IDS}


def _local_data_dir() -> Path:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "data"
    return Path(__file__).resolve().parent / "data"


def load_map_names() -> dict:
    try:
        data = json.loads((_local_data_dir() / "map-names-zh.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


def level_bare(level: str) -> str:
    name = Path(str(level)).name
    if name.endswith(".bin"):
        name = name[:-4]
    return name


def map_label(level: str, names: dict) -> str:
    bare = level_bare(level)
    candidates = [bare]
    for prefix in ("avn_", "air_"):
        if bare.startswith(prefix):
            candidates.append(bare[len(prefix):])
    if bare.endswith("_snow"):
        candidates.append(bare[:-len("_snow")])
    for candidate in list(candidates):
        for prefix in ("avn_", "air_"):
            if candidate.startswith(prefix):
                candidates.append(candidate[len(prefix):])
    for candidate in candidates:
        if candidate in names:
            return names[candidate]
    # 海战/空战任务名常在地图键后带后缀：phang_nga_bay_islands -> phang_nga
    for candidate in candidates:
        matches = [key for key in names
                   if len(key) >= 5 and candidate.startswith(key)]
        if matches:
            return names[max(matches, key=len)]
    return bare


def _steps(low, high):
    """Rating steps covered by a [low, high] BR window (steps advance by 1/3)."""
    try:
        first = int(round((float(low) - 1.0) * 3))
        last = int(round((float(high) - 1.0) * 3))
    except (TypeError, ValueError):
        return range(0)
    return range(min(first, last), max(first, last) + 1)


class MapCatalog:
    """Offline view over data/mode-worlds/catalog.json (used when service is down)."""

    def __init__(self, root):
        self.root = Path(root)
        self.names = load_map_names()
        self._maps = None

    def _load(self):
        if self._maps is not None:
            return self._maps
        try:
            raw = json.loads((self.root / "data/mode-worlds/catalog.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raw = {}
        self._maps = raw.get("maps", []) if isinstance(raw, dict) else []
        return self._maps

    def mode_maps(self, mode_id: str) -> list:
        """地图列表（按 level 聚合 BR 区间）：[{id, level, name, minBR, maxBR, steps}]"""
        meta = MODE_BY_ID.get(mode_id)
        if not meta:
            return []
        rows = {}
        for world in self._load():
            if world.get("group") != meta["group"] or world.get("difficulty") != meta["difficulty"]:
                continue
            level = world.get("level")
            if not isinstance(level, str) or not level:
                continue
            low = float(world.get("geometryMinBR") or 1.0)
            high = float(world.get("geometryMaxBR") or low)
            if world.get("minBR") is not None:
                low = max(low, float(world["minBR"]))
            if world.get("maxBR") is not None:
                high = min(high, float(world["maxBR"]))
            row = rows.get(level)
            if row is None:
                rows[level] = {"id": level, "level": level, "low": low, "high": high}
            else:
                row["low"] = min(row["low"], low)
                row["high"] = max(row["high"], high)
        result = []
        for level, row in rows.items():
            steps = set(_steps(row["low"], row["high"]))
            result.append({"id": level, "level": level,
                           "name": map_label(level, self.names),
                           "minBR": round(row["low"], 1), "maxBR": round(row["high"], 1),
                           "steps": steps})
        result.sort(key=lambda item: (item["name"], item["id"]))
        return result


def validate_pools(rows, allowed) -> list:
    """确保每个 BR 分档至少有一张允许的地图；返回违规分档的 BR 列表。"""
    allowed = set(allowed)
    pools = {}
    for row in rows:
        if row.get("id") not in allowed:
            continue
        for step in _steps(row.get("minBR"), row.get("maxBR")):
            pools.setdefault(step, True)
    bad = []
    for row in rows:
        for step in _steps(row.get("minBR"), row.get("maxBR")):
            if step not in pools:
                bad.append(round(1.0 + step / 3.0, 1))
    return sorted(set(bad))

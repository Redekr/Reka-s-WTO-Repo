"""Config model shared by the GUI and tests."""
from __future__ import annotations

import copy
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from maps_view import MODE_IDS

GROUPS = {
    "army": {"label": "陆战", "kinds": [("light", "轻坦"), ("medium", "中坦"),
                                        ("heavy", "重坦"), ("td", "坦歼"), ("spaa", "防空")]},
    "aviation": {"label": "空战", "kinds": [("fighter", "战斗机"), ("assault", "攻击机"),
                                            ("bomber", "轰炸机"), ("helicopter", "直升机")]},
    "fleet": {"label": "海战", "kinds": [("destroyer", "驱逐舰"), ("cruiser", "巡洋/战列"),
                                         ("torpedo_boat", "鱼雷艇"), ("gun_boat", "炮艇"),
                                         ("submarine_chaser", "猎潜艇"), ("torpedo_gun_boat", "鱼雷炮艇"),
                                         ("naval_ferry_barge", "登陆驳船"), ("frigate", "护卫舰"),
                                         ("submarine", "潜艇")]},
}
MODES = [("arcade", "街机"), ("realistic", "历史"), ("custom", "自定义比赛")]
SIDES = [("ally", "我方"), ("enemy", "敌方")]
MAP_MODE_IDS = [item["id"] for item in MODE_IDS]

DEFAULT_SECTION = {
    "army": {"light": 25, "medium": 40, "heavy": 15, "td": 12, "spaa": 8},
    "aviation": {"fighter": 50, "assault": 28, "bomber": 17, "helicopter": 5},
    "fleet": {"destroyer": 45, "cruiser": 25, "torpedo_boat": 20, "gun_boat": 10,
              "submarine_chaser": 0, "torpedo_gun_boat": 0, "naval_ferry_barge": 0,
              "frigate": 0, "submarine": 0},
}

WEIGHTS_FILE = Path("data") / "ai-loadout-weights.json"
LEGACY_FILE = Path("data") / "bot-vehicle-mode.json"
FALLBACK_AUTO = "auto"
FALLBACK_NONE = "none"
BR_MIN = 1.0
BR_MAX = 20.0

TOOL_VERSION = "5.2.5-ec0.6-26309"
NAVAL_AIR_LIMIT = 32
NAVAL_PRESENCE_LIMIT = 32
NAVAL_START_MODES = {"ship": "舰艇首发", "airFirst": "飞机优先", "airOnly": "仅用飞机"}
EC_SPAWN_DEFAULTS = {"initial": 450, "surfaceStep": 50, "surfaceCap": 450, "air": 653,
                     "teamSize": 16}
PATCH_FEATURES = ("weights", "br", "picks", "airSortie", "noNuke", "nuclearAI",
                  "airSubsidy", "strictAir", "experimentalGuard")
FEATURE_LABELS = {"weights": "权重", "br": "BR 范围", "picks": "载具列表",
                  "airSortie": "空军出勤", "noNuke": "AI 禁核弹",
                  "nuclearAI": "AI 核弹载机（可选）", "airSubsidy": "空军补贴",
                  "strictAir": "严格禁飞", "experimentalGuard": "非标准兵种防崩溃"}
SPAWN_PATCH_MARKER = "# AI-LOADOUT-SPAWN-PATCH:"
SPAWN_PATCH_RE = re.compile(r"#\s*AI-LOADOUT-SPAWN-PATCH:\s*v?(\d+(?:\.\d+)*)"
                            r"(?:\s+features\s*=\s*([\w,]+))?")
SPAWN_PATCH_MIN_VERSION = "0.3.6"
RESPAWN_FEATURES = ("respawnOverride",)
RESPAWN_CLASSES = {
    "exp_tank": "坦克", "exp_heavy_tank": "重坦", "exp_tank_destroyer": "坦歼",
    "exp_SPAA": "SPAA", "exp_fighter": "战斗机", "exp_assault": "攻击机",
    "exp_bomber": "轰炸机", "exp_helicopter": "直升机",
}
PATCH_MARKER = "# AI-LOADOUT-PATCH:"
PATCH_RE = re.compile(r"#\s*AI-LOADOUT-PATCH:\s*v?(\d+(?:\.\d+)*)"
                      r"(?:\s+features\s*=\s*([\w,]+))?")

MATCH_PRESET_KIND = "matchPreset"
VEH_PRESET_KIND = "vehPreset"
PRESET_SCHEMA = 1
VEH_SCHEMA = 2


def _clean_fallback(value, group: str) -> str:
    if value in (None, FALLBACK_AUTO, ""):
        return FALLBACK_AUTO
    if value == FALLBACK_NONE:
        return FALLBACK_NONE
    return value if isinstance(value, str) and value in dict(GROUPS[group]["kinds"]) else FALLBACK_AUTO


def _clean_br(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number < BR_MIN or number > BR_MAX:
        return None
    return round(number, 1)


def _clean_br_range(source: dict) -> dict:
    result = {}
    for side, _ in SIDES:
        item = source.get(side) if isinstance(source.get(side), dict) else {}
        low, high = _clean_br(item.get("min")), _clean_br(item.get("max"))
        if low is not None and high is not None and low > high:
            low, high = high, low
        result[side] = {"min": low, "max": high}
    return result


def parse_br_text(value) -> float | None:
    """空字符串 -> None（跟随本局）；否则校验并圆整到 0.1 步进，非法值抛错。"""
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        raise ValueError(f"无效的 BR 数值：{text!r}（应为数字，例如 8.7）")
    if number < BR_MIN or number > BR_MAX:
        raise ValueError(f"BR 必须在 {BR_MIN:g} 到 {BR_MAX:g} 之间：{text}")
    return round(number, 1)


def parse_air_text(value) -> int | None:
    """空军出勤概率文本：空 -> None（沿用原版概率）；否则 0-100 整数。"""
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        raise ValueError(f"无效的出勤概率：{text!r}（应为 0 到 100 的数字）")
    if number < 0 or number > 100:
        raise ValueError(f"出勤概率必须在 0 到 100 之间：{text}")
    return int(round(number))


def _clean_air_sortie(source) -> dict:
    """清理空军出勤配置：概率 0-100 或 None；ignoreReserve/strict 布尔。"""
    result = {}
    for side, _ in SIDES:
        item = source.get(side) if isinstance(source.get(side), dict) else {}
        entry = {"chance": None, "transition": None,
                 "ignoreReserve": bool(item.get("ignoreReserve")),
                 "strict": bool(item.get("strict"))}
        for key in ("chance", "transition"):
            try:
                number = float(item.get(key))
            except (TypeError, ValueError):
                continue
            if 0 <= number <= 100:
                entry[key] = int(round(number))
        result[side] = entry
    return result


def _clean_vehicle_picks(source) -> dict:
    """清理 vehiclePicks：非法名称/非正权重丢弃；列表为空时 enabled 置 False。"""
    result = {}
    for side, _ in SIDES:
        item = source.get(side) if isinstance(source.get(side), dict) else {}
        units = item.get("units") if isinstance(item.get("units"), dict) else {}
        clean = {}
        for name, weight in units.items():
            if not isinstance(name, str) or not name:
                continue
            try:
                value = float(weight)
            except (TypeError, ValueError):
                continue
            if value > 0:
                clean[name] = round(value, 1)
        result[side] = {"enabled": bool(item.get("enabled")) and bool(clean), "units": clean,
                        "allowExperimental": bool(item.get("allowExperimental")) and bool(clean),
        "ignoreRoomCountries": bool(item.get("ignoreRoomCountries")) and bool(clean)}
    return result


def _clean_mode_ids(value) -> list:
    """清理模式 id 列表（去重、去空白、保留顺序）。"""
    result = []
    if isinstance(value, str):
        value = value.replace("，", ",").replace(" ", ",").split(",")
    if not isinstance(value, (list, tuple)):
        return result
    for item in value:
        if isinstance(item, str):
            item = item.strip()
            if item and item not in result:
                result.append(item)
    return result


def parse_naval_limit(text, mode):
    text = text.strip()
    if not re.fullmatch(r"[0-9]{1,2}", text) or not 1 <= int(text) <= NAVAL_AIR_LIMIT:
        raise ValueError(f"海战 · {dict(MODES)[mode]}：每队同时在空上限请输入 1–{NAVAL_AIR_LIMIT} 的整数。")
    return int(text)


def clean_naval_air(source=None) -> dict:
    """Independent per-mode fleet aircraft lists; an empty list means auto."""
    source = source if isinstance(source, dict) else {}
    enabled = source.get("enabled", True)
    limit = source.get("maxPerTeam", 2)
    if isinstance(limit, str) and re.fullmatch(r"[0-9]{1,3}", limit.strip()):
        limit = int(limit)
    result = {"enabled": enabled if isinstance(enabled, bool) else True,
              "maxPerTeam": max(1, min(NAVAL_AIR_LIMIT, limit)) if type(limit) is int else 2}
    starts = source.get("startMode")
    starts = starts if isinstance(starts, dict) else {}
    result["startMode"] = {}
    for side, _ in SIDES:
        value = starts.get(side)
        result["startMode"][side] = value if isinstance(value, str) and value in NAVAL_START_MODES else "ship"
        ids = source.get(side)
        result[side] = list(dict.fromkeys(uid.strip() for uid in ids
                                         if isinstance(uid, str) and uid.strip())) if isinstance(ids, list) else []
    return result


def clean_fleet_presence(source=None) -> dict:
    """Ordered target-presence queue; entries are ships or fixed-wing aircraft."""
    source = source if isinstance(source, dict) else {}
    result = {}
    for side, _ in SIDES:
        raw = source.get(side) if isinstance(source.get(side), dict) else {}
        queue = []
        seen = set()
        for item in raw.get("queue") or []:
            if not isinstance(item, dict):
                continue
            uid = item.get("unit") if isinstance(item.get("unit"), str) else item.get("id")
            if not isinstance(uid, str):
                continue
            uid = uid.strip()
            if not uid or uid in seen:
                continue
            try:
                target = int(item.get("target", 1))
            except (TypeError, ValueError):
                continue
            if not 1 <= target <= NAVAL_PRESENCE_LIMIT:
                continue
            try:
                max_spawns = int(item.get("maxSpawns", 0))
            except (TypeError, ValueError):
                max_spawns = 0
            max_spawns = max(0, max_spawns)
            seen.add(uid)
            queue.append({"unit": uid, "target": target, "maxSpawns": max_spawns})
        after = raw.get("after") if raw.get("after") in ("fallback", "hold") else "hold"
        fallback = raw.get("fallback") if isinstance(raw.get("fallback"), str) else ""
        fallback = fallback.strip()
        if fallback in seen:
            fallback = ""
        result[side] = {
            "enabled": bool(raw.get("enabled")) and bool(queue),
            "queue": queue,
            "after": after,
            "fallback": fallback,
            # Explicit target queues are user-authored. Keep country bypass on
            # by default (legacy configs have no field) while allowing it to be
            # turned off per queue for strict room-country validation.
            "ignoreRoomCountries": bool(raw.get("ignoreRoomCountries", True)),
        }
    return result


def clean_ec_spawn_points(source=None) -> dict:
    """Editable Naval EC player respawn-point policy."""
    source = source if isinstance(source, dict) else {}
    result = {}
    for key, default in EC_SPAWN_DEFAULTS.items():
        try:
            value = int(source.get(key, default))
        except (TypeError, ValueError):
            value = default
        result[key] = min(32, max(1, value)) if key == "teamSize" else min(100000, max(0, value))
    return result


def validate_fleet_presence_limits(config: dict) -> None:
    """Validate per-vehicle target counts; the target list has no total cap."""
    for mode, mode_label in MODES:
        section = config.get(mode, {}).get("fleet", {})
        if not isinstance(section, dict):
            continue
        for field, label in (("presence", "目标队列"), ("ecPresence", "EC 目标队列")):
            presence = section.get(field)
            if not isinstance(presence, dict):
                continue
            for side, side_label in SIDES:
                entry = presence.get(side) if isinstance(presence.get(side), dict) else {}
                queue = entry.get("queue") if isinstance(entry.get("queue"), list) else []
                for item in queue:
                    if not isinstance(item, dict):
                        continue
                    if not 1 <= int(item.get("target", 0)) <= NAVAL_PRESENCE_LIMIT:
                        raise ValueError(
                            f"海战 · {mode_label} · {side_label}：{label}目标在场数必须是 "
                            f"1–{NAVAL_PRESENCE_LIMIT}。")
                    if int(item.get("maxSpawns", 0)) < 0:
                        raise ValueError(
                            f"海战 · {mode_label} · {side_label}：{label}总生成次数不能为负数。")


def default_config() -> dict:
    config = {"version": 1}
    for mode, _ in MODES:
        config[mode] = {}
        for group, meta in GROUPS.items():
            config[mode][group] = {
                side: {kind: DEFAULT_SECTION[group][kind] for kind, _ in meta["kinds"]}
                for side, _ in SIDES
            }
            config[mode][group]["fallback"] = {side: FALLBACK_AUTO for side, _ in SIDES}
            config[mode][group]["brRange"] = {
                side: {"min": None, "max": None} for side, _ in SIDES}
            config[mode][group]["airSortie"] = {
                side: {"chance": None, "transition": None,
                       "ignoreReserve": False, "strict": False}
                for side, _ in SIDES}
            config[mode][group]["vehiclePicks"] = {
                side: {"enabled": False, "units": {},
                       "allowExperimental": False,
                       "ignoreRoomCountries": False} for side, _ in SIDES}
            if group == "fleet":
                config[mode][group]["navalAir"] = clean_naval_air()
                config[mode][group]["presence"] = clean_fleet_presence()
                config[mode][group]["ecSpawnPoints"] = clean_ec_spawn_points()
                config[mode][group]["ecPresence"] = clean_fleet_presence()
            if group == "aviation":
                config[mode][group]["allowNuclearCarriers"] = False
                config[mode][group]["nuclearCarrierModes"] = []
                config[mode][group]["airModeIds"] = []
    config["compatPriority"] = {"vehicleRatio": False}
    return config


def validate_root(root) -> tuple[bool, str]:
    root = Path(root)
    if not (root / "backend" / "bots.py").is_file():
        return False, "缺少 backend\\bots.py"
    if not (root / "data" / "unit-catalog.json").is_file():
        return False, "缺少 data\\unit-catalog.json"
    try:
        info = json.loads((root / 'data/client-build.json').read_bytes())
        if info.get('clientVersion') != '2.63.0.9' or any(info.get('archiveVersions', {}).get(k) != '2.63.0.9' for k in ('game','gui','aces','char','lang')):
            return False, '仅支持 WOP 2.63.0.9；请选择离线版根目录，不能选择官方副本。'
    except (ValueError, AttributeError, OSError):
        return False, '无法读取 WOP 客户端版本清单'
    return True, "游戏目录有效"


def detect_root(start=None) -> Path | None:
    current = Path(start or Path.cwd()).resolve()
    for candidate in [current, *current.parents]:
        if validate_root(candidate)[0]:
            return candidate
    return None


def _normalise(weights: dict, group: str) -> dict:
    values = {}
    for kind, _ in GROUPS[group]["kinds"]:
        try:
            values[kind] = max(0.0, float(weights.get(kind, 0)))
        except (TypeError, ValueError):
            values[kind] = 0.0
    total = sum(values.values())
    if total <= 0:
        return {kind: float(DEFAULT_SECTION[group][kind]) for kind, _ in GROUPS[group]["kinds"]}
    scaled = {kind: round(value * 100.0 / total, 1) for kind, value in values.items()}
    # Make the rounded values add up to exactly 100.
    diff = round(100.0 - sum(scaled.values()), 1)
    if diff:
        biggest = max(scaled, key=scaled.get)
        scaled[biggest] = round(scaled[biggest] + diff, 1)
    return scaled


def normalise_config(config: dict) -> dict:
    result = copy.deepcopy(config)
    result["version"] = 1
    for mode, _ in MODES:
        for group in GROUPS:
            section = result.setdefault(mode, {}).setdefault(group, {})
            for side, _ in SIDES:
                section[side] = _normalise(section.get(side, {}), group)
            source = section.get("fallback") if isinstance(section.get("fallback"), dict) else {}
            section["fallback"] = {side: _clean_fallback(source.get(side), group) for side, _ in SIDES}
            br_source = section.get("brRange") if isinstance(section.get("brRange"), dict) else {}
            section["brRange"] = _clean_br_range(br_source)
            air_source = section.get("airSortie") if isinstance(section.get("airSortie"), dict) else {}
            section["airSortie"] = _clean_air_sortie(air_source)
            picks_source = section.get("vehiclePicks") if isinstance(section.get("vehiclePicks"), dict) else {}
            section["vehiclePicks"] = _clean_vehicle_picks(picks_source)
            if group == "fleet":
                section["navalAir"] = clean_naval_air(section.get("navalAir"))
                section["presence"] = clean_fleet_presence(section.get("presence"))
                section["ecSpawnPoints"] = clean_ec_spawn_points(section.get("ecSpawnPoints"))
                section["ecPresence"] = clean_fleet_presence(section.get("ecPresence"))
            if group == "aviation":
                section["allowNuclearCarriers"] = bool(section.get("allowNuclearCarriers"))
                section["nuclearCarrierModes"] = _clean_mode_ids(section.get("nuclearCarrierModes"))
                section["airModeIds"] = _clean_mode_ids(section.get("airModeIds"))
    priority = result.get("compatPriority")
    priority = priority if isinstance(priority, dict) else {}
    result["compatPriority"] = {"vehicleRatio": bool(priority.get("vehicleRatio"))}
    return result


def _legacy_ground(root: Path) -> dict | None:
    path = root / LEGACY_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    source = raw.get("weights")
    if not isinstance(source, dict):
        source = raw
    keys = [kind for kind, _ in GROUPS["army"]["kinds"]]
    if not any(key in source for key in keys):
        return None
    return {kind: source.get(kind, 0) for kind in keys}


def load_config(root) -> dict:
    root = Path(root)
    config = default_config()
    legacy = _legacy_ground(root)
    if legacy:
        for mode, _ in MODES:
            for side, _ in SIDES:
                config[mode]["army"][side] = dict(legacy)
    path = root / WEIGHTS_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raw = None
    if isinstance(raw, dict):
        for mode, _ in MODES:
            for group in GROUPS:
                for side, _ in SIDES:
                    section = raw.get(mode, {}).get(group, {}).get(side)
                    if isinstance(section, dict):
                        config[mode][group][side] = {
                            kind: section.get(kind, config[mode][group][side][kind])
                            for kind, _ in GROUPS[group]["kinds"]}
                raw_section = raw.get(mode, {}).get(group, {})
                raw_fallback = raw_section.get("fallback") if isinstance(raw_section, dict) else None
                if isinstance(raw_fallback, dict):
                    for side, _ in SIDES:
                        if side in raw_fallback:
                            config[mode][group]["fallback"][side] = _clean_fallback(
                                raw_fallback.get(side), group)
                raw_br = raw_section.get("brRange") if isinstance(raw_section, dict) else None
                if isinstance(raw_br, dict):
                    for side, _ in SIDES:
                        limits = raw_br.get(side)
                        if isinstance(limits, dict):
                            config[mode][group]["brRange"][side] = {
                                "min": _clean_br(limits.get("min")),
                                "max": _clean_br(limits.get("max")),
                            }
                raw_air = raw_section.get("airSortie") if isinstance(raw_section, dict) else None
                if isinstance(raw_air, dict):
                    for side, _ in SIDES:
                        entry = raw_air.get(side)
                        if not isinstance(entry, dict):
                            continue
                        for key in ("chance", "transition"):
                            try:
                                number = float(entry.get(key))
                            except (TypeError, ValueError):
                                continue
                            if 0 <= number <= 100:
                                config[mode][group]["airSortie"][side][key] = int(round(number))
                        if "ignoreReserve" in entry:
                            config[mode][group]["airSortie"][side]["ignoreReserve"] = bool(
                                entry["ignoreReserve"])
                        if "strict" in entry:
                            config[mode][group]["airSortie"][side]["strict"] = bool(
                                entry["strict"])
                raw_picks = raw_section.get("vehiclePicks") if isinstance(raw_section, dict) else None
                if isinstance(raw_picks, dict):
                    for side, _ in SIDES:
                        entry = raw_picks.get(side)
                        if isinstance(entry, dict):
                            if isinstance(entry.get("units"), dict):
                                config[mode][group]["vehiclePicks"][side]["units"] = dict(entry["units"])
                            if "enabled" in entry:
                                config[mode][group]["vehiclePicks"][side]["enabled"] = bool(entry["enabled"])
                            if "allowExperimental" in entry:
                                config[mode][group]["vehiclePicks"][side]["allowExperimental"] = bool(
                                    entry["allowExperimental"])
                            if "ignoreRoomCountries" in entry:
                                config[mode][group]["vehiclePicks"][side]["ignoreRoomCountries"] = bool(
                                    entry["ignoreRoomCountries"])
                if group == "fleet" and isinstance(raw_section, dict):
                    config[mode][group]["navalAir"] = clean_naval_air(raw_section.get("navalAir"))
                    config[mode][group]["presence"] = clean_fleet_presence(raw_section.get("presence"))
                    config[mode][group]["ecSpawnPoints"] = clean_ec_spawn_points(
                        raw_section.get("ecSpawnPoints"))
                    config[mode][group]["ecPresence"] = clean_fleet_presence(
                        raw_section.get("ecPresence"))
                if group == "aviation" and isinstance(raw_section, dict):
                    if "allowNuclearCarriers" in raw_section:
                        config[mode][group]["allowNuclearCarriers"] = bool(
                            raw_section["allowNuclearCarriers"])
                    if "nuclearCarrierModes" in raw_section:
                        config[mode][group]["nuclearCarrierModes"] = _clean_mode_ids(
                            raw_section["nuclearCarrierModes"])
                    if "airModeIds" in raw_section:
                        config[mode][group]["airModeIds"] = _clean_mode_ids(
                            raw_section["airModeIds"])
        priority = raw.get("compatPriority")
        if isinstance(priority, dict):
            config["compatPriority"]["vehicleRatio"] = bool(priority.get("vehicleRatio"))
    return normalise_config(config)


def save_config(root, config: dict) -> Path:
    root = Path(root)
    ok, reason = validate_root(root)
    if not ok:
        raise ValueError(reason)
    path = root / WEIGHTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = normalise_config(config)
    validate_fleet_presence_limits(payload)
    if path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{stamp}"))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return path


def respawn_override_path(root) -> Path:
    return Path(root) / "data" / "ai-loadout-respawn.json"


def default_respawn_override() -> dict:
    return {
        "schemaVersion": 1,
        "player": {"initialPoints": None, "costMultiplier": 1.0, "classMultipliers": {}},
        "bot": {"initialPoints": None, "costMultiplier": 1.0,
                "classMultipliers": {}, "airCostMultiplier": 1.0},
        "airSubsidy": {"enabled": False, "points": 0, "side": "both"},
    }


def _clean_multiplier(value, default=1.0) -> float:
    if value in (None, ""):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number < 0 or number > 10:
        return default
    return round(number, 2)


def _clean_initial_points(value):
    if value in (None, ""):
        return None
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return number if 10 <= number <= 5000 else None


def _clean_respawn_role(source) -> dict:
    source = source if isinstance(source, dict) else {}
    classes = source.get("classMultipliers")
    classes = classes if isinstance(classes, dict) else {}
    return {
        "initialPoints": _clean_initial_points(source.get("initialPoints")),
        "costMultiplier": _clean_multiplier(source.get("costMultiplier")),
        "classMultipliers": {key: _clean_multiplier(classes.get(key))
                             for key in RESPAWN_CLASSES if key in classes},
    }


def clean_respawn_override(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    player = _clean_respawn_role(raw.get("player"))
    bot = _clean_respawn_role(raw.get("bot"))
    bot["airCostMultiplier"] = _clean_multiplier(
        (raw.get("bot") or {}).get("airCostMultiplier") if isinstance(raw.get("bot"), dict) else None)
    subsidy = raw.get("airSubsidy") if isinstance(raw.get("airSubsidy"), dict) else {}
    try:
        points = int(round(float(subsidy.get("points", 0))))
    except (TypeError, ValueError):
        points = 0
    side = subsidy.get("side")
    return {
        "schemaVersion": 1,
        "player": player,
        "bot": bot,
        "airSubsidy": {"enabled": bool(subsidy.get("enabled")),
                       "points": points if 0 <= points <= 2000 else 0,
                       "side": side if side in ("both", "ally", "enemy") else "both"},
    }


def load_respawn_override(root) -> dict:
    path = respawn_override_path(root)
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default_respawn_override()
    return clean_respawn_override(raw)


def save_respawn_override(root, data: dict) -> Path:
    root = Path(root)
    ok, reason = validate_root(root)
    if not ok:
        raise ValueError(reason)
    path = respawn_override_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{stamp}"))
    payload = clean_respawn_override(data)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return path


def _read_preset_json(path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取预设文件：{path}\n{exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("预设文件格式无效（不是 JSON 对象）")
    return raw


def _clean_section_weights(source, group: str) -> dict:
    """清理一个 (mode,group) 段的权重/兜底/BR。"""
    source = source if isinstance(source, dict) else {}
    section = {}
    for side, _ in SIDES:
        section[side] = _normalise(source.get(side, {}), group)
    fallback = source.get("fallback") if isinstance(source.get("fallback"), dict) else {}
    section["fallback"] = {side: _clean_fallback(fallback.get(side), group) for side, _ in SIDES}
    br = source.get("brRange") if isinstance(source.get("brRange"), dict) else {}
    section["brRange"] = _clean_br_range(br)
    air = source.get("airSortie") if isinstance(source.get("airSortie"), dict) else {}
    section["airSortie"] = _clean_air_sortie(air)
    if group == "fleet" and "navalAir" in source:
        section["navalAir"] = clean_naval_air(source["navalAir"])
    if group == "fleet":
        section["presence"] = clean_fleet_presence(source.get("presence"))
        section["ecSpawnPoints"] = clean_ec_spawn_points(source.get("ecSpawnPoints"))
        section["ecPresence"] = clean_fleet_presence(source.get("ecPresence"))
    if group == "aviation":
        section["allowNuclearCarriers"] = bool(source.get("allowNuclearCarriers"))
        section["nuclearCarrierModes"] = _clean_mode_ids(source.get("nuclearCarrierModes"))
        section["airModeIds"] = _clean_mode_ids(source.get("airModeIds"))
    return section


def save_match_preset(path, config: dict, veh_presets: dict, bot_count: dict, maps: dict) -> Path:
    """保存对局预设：权重/兜底/BR + 人数（预留）+ 各模式载具预设文件名 + 允许地图。"""
    modes = {}
    for mode, _ in MODES:
        modes[mode] = {}
        for group in GROUPS:
            source = config.get(mode, {}).get(group, {})
            clean = _clean_section_weights(source, group)
            modes[mode][group] = clean
    cleaned_veh = {mode: {} for mode, _ in MODES}
    for mode, _ in MODES:
        for group in GROUPS:
            value = (veh_presets.get(mode, {}) or {}).get(group)
            cleaned_veh[mode][group] = value if isinstance(value, str) and value else None
    cleaned_maps = {}
    for mode_id in MAP_MODE_IDS:
        value = maps.get(mode_id)
        if isinstance(value, list):
            cleaned_maps[mode_id] = sorted({item for item in value if isinstance(item, str) and item})
        else:
            cleaned_maps[mode_id] = None
    payload = {
        "kind": MATCH_PRESET_KIND,
        "schemaVersion": PRESET_SCHEMA,
        "createdBy": f"离线战局控制台 v{TOOL_VERSION}",
        "botCount": _clean_bot_count(bot_count),
        "vehPresets": cleaned_veh,
        "maps": cleaned_maps,
        "modes": modes,
    }
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return path


def _clean_bot_count(source) -> dict:
    result = {"enabled": False, "arcade": None, "realistic": None}
    if not isinstance(source, dict):
        return result
    result["enabled"] = bool(source.get("enabled"))
    for mode in ("arcade", "realistic"):
        value = source.get(mode)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = int(value)
            if 4 <= number <= 63:
                result[mode] = number
    return result


def load_match_preset(path) -> dict:
    """读取对局预设（已清理）。返回 modes / vehPresets / botCount / maps。"""
    raw = _read_preset_json(path)
    if raw.get("kind") != MATCH_PRESET_KIND:
        raise ValueError("这不是对局预设文件（缺少 kind=matchPreset）")
    if raw.get("schemaVersion") != PRESET_SCHEMA:
        raise ValueError("对局预设版本不受支持")
    modes = {}
    for mode, _ in MODES:
        modes[mode] = {}
        for group in GROUPS:
            source = raw.get("modes", {}).get(mode, {}).get(group, {})
            modes[mode][group] = _clean_section_weights(source, group)
    veh = {mode: {} for mode, _ in MODES}
    raw_veh = raw.get("vehPresets") if isinstance(raw.get("vehPresets"), dict) else {}
    for mode, _ in MODES:
        for group in GROUPS:
            value = raw_veh.get(mode, {}).get(group) if isinstance(raw_veh.get(mode), dict) else None
            veh[mode][group] = value if isinstance(value, str) and value else None
    maps = {}
    raw_maps = raw.get("maps") if isinstance(raw.get("maps"), dict) else {}
    for mode_id in MAP_MODE_IDS:
        value = raw_maps.get(mode_id)
        if isinstance(value, list):
            maps[mode_id] = sorted({item for item in value if isinstance(item, str) and item})
        else:
            maps[mode_id] = None
    return {"modes": modes, "vehPresets": veh, "botCount": _clean_bot_count(raw.get("botCount")),
            "maps": maps}


def save_veh_preset_scoped(path, config: dict, mode: str, group: str) -> Path:
    """保存某个 (模式,兵种) 的载具列表预设（v2 单段格式）。"""
    source = config.get(mode, {}).get(group, {}).get("vehiclePicks", {})
    clean = _clean_vehicle_picks(source)
    payload = {"kind": VEH_PRESET_KIND, "schemaVersion": VEH_SCHEMA,
               "mode": mode, "group": group, "sides": clean}
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return path


def read_veh_preset_file(path) -> dict:
    """读取载具预设：v2 单段或旧版整文件（12 段）都支持。

    返回 {sections: {(mode, group): {"ally": {...}, "enemy": {...}}}}。
    """
    raw = _read_preset_json(path)
    kind = raw.get("kind")
    sections = {}
    if kind == VEH_PRESET_KIND:
        schema = raw.get("schemaVersion")
        mode = raw.get("mode")
        group = raw.get("group")
        if schema == VEH_SCHEMA and mode in dict(MODES) and group in GROUPS:
            sides = raw.get("sides") if isinstance(raw.get("sides"), dict) else {}
            cleaned = _clean_vehicle_picks(sides)
            sections[(mode, group)] = {side: cleaned[side] for side, _ in SIDES}
            return {"sections": sections}
        # 老式整文件 vehPreset（无 mode/group，按 12 段解析）
        for mode, _ in MODES:
            for group in GROUPS:
                segment = raw.get(mode, {}).get(group) if isinstance(raw.get(mode), dict) else None
                if isinstance(segment, dict):
                    sections[(mode, group)] = {side: _clean_vehicle_picks(segment)[side]
                                               for side, _ in SIDES}
        return {"sections": sections}
    if kind is None:
        # 0.3.1 及更早保存的整文件格式（无 kind）
        for mode, _ in MODES:
            for group in GROUPS:
                segment = raw.get(mode, {}).get(group) if isinstance(raw.get(mode), dict) else None
                if isinstance(segment, dict):
                    sections[(mode, group)] = {side: _clean_vehicle_picks(segment)[side]
                                               for side, _ in SIDES}
        return {"sections": sections}
    raise ValueError("这不是载具预设文件")


def load_veh_preset_for(path, mode: str, group: str):
    """取预设在某个 (mode,group) 的列表；没有该段返回 None。"""
    try:
        data = read_veh_preset_file(path)
    except ValueError:
        return None
    return data["sections"].get((mode, group))


def list_veh_presets(directory, mode: str, group: str) -> list:
    """列出目录中适用于该 (mode,group) 的载具预设文件名（basename）。"""
    directory = Path(directory)
    result = []
    if not directory.is_dir():
        return result
    for path in sorted(directory.glob("*.json")):
        try:
            if (mode, group) in read_veh_preset_file(path)["sections"]:
                result.append(path.name)
        except ValueError:
            continue
    return result


def list_match_presets(directory) -> list:
    directory = Path(directory)
    result = []
    if not directory.is_dir():
        return result
    for path in sorted(directory.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and raw.get("kind") == MATCH_PRESET_KIND:
            result.append(path.name)
    return result


def vehicle_picks_section(config: dict) -> dict:
    """取出整个 vehiclePicks 结构（所有模式/兵种/阵营）。"""
    section = {}
    for mode, _ in MODES:
        section[mode] = {}
        for group in GROUPS:
            section[mode][group] = copy.deepcopy(
                config.get(mode, {}).get(group, {}).get("vehiclePicks", {}))
    return section


def save_vehicle_preset(path, config: dict) -> Path:
    """旧接口：把全部 12 组的载具列表保存为单个整文件（兼容保留）。"""
    payload = vehicle_picks_section(config)
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return path


def load_vehicle_preset(path) -> dict:
    """旧接口：读取整文件载具列表预设（已清理）。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("预设文件格式无效")
    result = {}
    for mode, _ in MODES:
        result[mode] = {}
        for group in GROUPS:
            section = raw.get(mode, {}).get(group) if isinstance(raw.get(mode), dict) else None
            result[mode][group] = _clean_vehicle_picks(section or {})
    return result


def parse_patch_text(text: str) -> dict | None:
    """解析 bots.py 内的补丁标记：{version, features}；没有标记返回 None。"""
    if not isinstance(text, str) or PATCH_MARKER not in text:
        return None
    match = PATCH_RE.search(text)
    if not match:
        return None
    features = [item for item in (match.group(2) or "").split(",") if item]
    return {"version": match.group(1), "features": features}


def compare_versions(a: str, b: str) -> int:
    """版本按数字段比较（0.10 > 0.9）；返回 -1 / 0 / 1。"""
    def parts(value):
        return tuple(int(x) for x in re.findall(r"\d+", str(value)))

    pa, pb = parts(a), parts(b)
    length = max(len(pa), len(pb))
    pa += (0,) * (length - len(pa))
    pb += (0,) * (length - len(pb))
    return (pa > pb) - (pa < pb)


def read_patch_info(root) -> dict | None:
    """读取游戏 backend\\bots.py 的补丁标记。"""
    path = Path(root) / "backend" / "bots.py"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return parse_patch_text(text)


def parse_spawn_patch_text(text) -> dict | None:
    match = SPAWN_PATCH_RE.search(text or "")
    if not match:
        return None
    return {"version": match.group(1),
            "features": [item for item in (match.group(2) or "").split(",") if item]}


def read_spawn_patch_info(root) -> dict | None:
    """读取游戏 backend\\spawn_points.py 的重生点补丁标记。"""
    path = Path(root) / "backend" / "spawn_points.py"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return parse_spawn_patch_text(text)


def spawn_patch_state(root) -> dict:
    """重生点补丁状态：missing / older / same / newer + 是否能力齐全。"""
    info = read_spawn_patch_info(root)
    if info is None:
        return {"status": "missing", "version": None, "features": [],
                "missing_features": list(RESPAWN_FEATURES), "compatible": False}
    features = info.get("features") or []
    missing = [feature for feature in RESPAWN_FEATURES if feature not in features]
    order = compare_versions(info["version"], SPAWN_PATCH_MIN_VERSION)
    status = "same" if order == 0 else "older" if order < 0 else "newer"
    return {"status": status, "version": info["version"], "features": features,
            "missing_features": missing,
            "compatible": not missing and order >= 0}


def patch_state(root) -> dict:
    """补丁状态：bots.py + spawn_points.py；missing/older/same/newer + 缺失能力 + 兼容。"""
    info = read_patch_info(root)
    spawn = spawn_patch_state(root)
    if info is None:
        status, version, features = "missing", None, []
        missing = list(PATCH_FEATURES)
    else:
        installed = info.get("features") or []
        missing = [feature for feature in PATCH_FEATURES if feature not in installed]
        version, features = info["version"], installed
        order = compare_versions(version, TOOL_VERSION)
        status = "same" if order == 0 else "older" if order < 0 else "newer"
    missing = missing + list(spawn["missing_features"])
    return {"status": status, "version": version, "features": features,
            "missing_features": missing,
            "compatible": (not missing) and spawn["compatible"],
            "spawn": spawn}


def presets_dir() -> Path:
    """载具/对局预设默认目录：exe 所在目录（或源码根目录）下的 presets 文件夹。"""
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parents[1]
    return base / "presets"


def install_patches(root, payload_dir) -> list:
    """安装 bots.py 与 spawn_points.py（存在时）；返回备份文件列表。"""
    root = Path(root)
    ok, reason = validate_root(root)
    if not ok:
        raise ValueError(reason)
    payload_dir = Path(payload_dir)
    bots = payload_dir / "bots.py"
    if not bots.is_file():
        raise ValueError("程序目录缺少 bots.py")
    if not parse_patch_text(bots.read_text(encoding="utf-8-sig")):
        raise ValueError("bots.py 不是本工具的补丁（缺少 AI-LOADOUT-PATCH 标记）")
    spawn = payload_dir / "spawn_points.py"
    if spawn.is_file() and not SPAWN_PATCH_RE.search(spawn.read_text(encoding="utf-8-sig")):
        raise ValueError("spawn_points.py 不是本工具的补丁（缺少 AI-LOADOUT-SPAWN-PATCH 标记）")
    targets = {"bots.py": root / "backend" / "bots.py",
               "spawn_points.py": root / "backend" / "spawn_points.py"}
    sources = {"bots.py": bots, "spawn_points.py": spawn}
    backups = []
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for name, target in targets.items():
        source = sources[name]
        if not source.is_file():
            continue
        if not target.is_file():
            raise ValueError(f"游戏目录缺少 backend\\{name}")
        backup = target.with_name(f"{name}.bak-ai-loadout-{stamp}")
        shutil.copy2(target, backup)
        shutil.copy2(source, target)
        backups.append(backup)
    return backups


def install_bots(root, source) -> Path:
    """兼容旧接口：只安装 bots.py（source 为 bots.py 路径）。"""
    backups = install_patches(root, Path(source).parent)
    return backups[0]

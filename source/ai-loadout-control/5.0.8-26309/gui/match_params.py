"""Offline match parameters: environment / weather / duration / ticket multipliers.

Data-only feature: it never edits the original world blk files.  For every
world entry of one mode it writes a variant blk under
``data/mode-worlds/_match_params/`` and rewrites the only mutable record -
``catalog.json`` - so the game client (``worldbuilder.nut``) loads the variant.

The client copies ``environment``, ``weather``, ``timeLimit`` and
``scoreLimit`` from the world blk into the generated mission, so no client or
backend patch is needed.  Ground battles multiply ``scoreLimit`` by 1.5 in the
client, which is taken into account by the preview/warnings here.

Original data safety:
* original ``*_<n>.blk`` world files are read only, never written;
* ``catalog.json`` is backed up once per mode to
  ``data/mode-worlds/_match_params_backup/<mode>/catalog.json`` before the
  first apply;
* every apply stores the original->variant mapping in
  ``data/ai-loadout-match-settings.json`` so restore is exact;
* variants are plain new files, deleting them is always safe.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

MODES = {
    "offline_army_arcade": ("army", "arcade", "陆战 · 街机"),
    "offline_army_realistic": ("army", "realistic", "陆战 · 历史"),
    "offline_aviation_arcade": ("aviation", "arcade", "空战 · 街机"),
    "offline_aviation_realistic": ("aviation", "realistic", "空战 · 历史"),
    "offline_fleet_arcade": ("fleet", "arcade", "海战 · 街机"),
    "offline_fleet_realistic": ("fleet", "realistic", "海战 · 历史"),
}

ENVIRONMENTS = ("Day", "Evening", "Night")
WEATHERS = ("clear", "hazy", "cloudy", "rain")

TIME_MINUTES_RANGE = (5.0, 90.0)
TICKET_RANGE = (1000.0, 100000.0)
# 超过 65535 只影响分数条的显示，不影响票数功能；这里不做 16 位上限制约。
ARMY_SCORE_CLIENT_MULTIPLIER = 1.5
TIME_MULTIPLIER_RANGE = (0.2, 5.0)
TICKET_MULTIPLIER_RANGE = (0.1, 5.0)
_MULTIPLIER_HARD = (0.05, 20.0)

SETTINGS_REL = Path("data/ai-loadout-match-settings.json")
WORLDS_REL = Path("data/mode-worlds")
VARIANT_REL = WORLDS_REL / "_match_params"
BACKUP_REL = WORLDS_REL / "_match_params_backup"

_FIELD_RE = re.compile(r"^(\s*)(timeLimit|scoreLimit)(:i=)(\d+)(\s*)$")
_ENV_RE = re.compile(r'^(\s*)(environment|weather):t="([^"]*)"')
_DIFF_RE = re.compile(r'^\s*difficulty:t="([^"]+)"')
_OPEN_RE = re.compile(r"([A-Za-z_][\w]*)?\s*\{")


class MatchParamsError(RuntimeError):
    """Raised when match parameters cannot be applied or restored safely."""


# ── 设置读写 ────────────────────────────────────────────────────────────
def default_params() -> dict:
    return {"environment": None, "weather": None,
            "timeMultiplier": 1.0, "ticketMultiplier": 1.0}


def load_settings(root) -> dict:
    root = Path(root)
    path = root / SETTINGS_REL
    if not path.is_file():
        return {"version": 1, "modes": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise MatchParamsError(f"任务参数配置损坏：{exc}") from exc
    if not isinstance(data, dict):
        raise MatchParamsError("任务参数配置格式无效")
    modes = data.get("modes")
    data["modes"] = modes if isinstance(modes, dict) else {}
    return data


def save_settings(root, data: dict):
    root = Path(root)
    path = root / SETTINGS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_json(path, data)


def mode_params(root, mode_id) -> dict:
    settings = load_settings(root)
    entry = settings["modes"].get(mode_id) or {}
    params = default_params()
    params.update({key: entry.get(key) for key in params if key in entry})
    return clean_params(params)


def applied_entries(root, mode_id) -> list:
    settings = load_settings(root)
    entry = settings["modes"].get(mode_id) or {}
    applied = entry.get("applied")
    return list(applied.get("entries") or []) if isinstance(applied, dict) else []


# ── 参数校验/预览 ───────────────────────────────────────────────────────
def clean_params(params: dict) -> dict:
    result = default_params()
    environment = params.get("environment")
    if environment not in (None, *ENVIRONMENTS):
        raise MatchParamsError(f"不支持的时间：{environment}")
    weather = params.get("weather")
    if weather not in (None, *WEATHERS):
        raise MatchParamsError(f"不支持的天气：{weather}")
    result["environment"] = environment
    result["weather"] = weather
    for key, limits in (("timeMultiplier", TIME_MULTIPLIER_RANGE),
                        ("ticketMultiplier", TICKET_MULTIPLIER_RANGE)):
        try:
            value = float(params.get(key, 1.0))
        except (TypeError, ValueError) as exc:
            raise MatchParamsError(f"{key} 必须是数字") from exc
        if not math.isfinite(value) or not (_MULTIPLIER_HARD[0] <= value <= _MULTIPLIER_HARD[1]):
            raise MatchParamsError(f"{key} 超出允许范围（{_MULTIPLIER_HARD[0]}–{_MULTIPLIER_HARD[1]}）")
        result[key] = value
    return result


def neutral(params: dict) -> bool:
    params = clean_params(params)
    return (params["environment"] is None and params["weather"] is None
            and abs(params["timeMultiplier"] - 1.0) < 1e-9
            and abs(params["ticketMultiplier"] - 1.0) < 1e-9)


def preview(analysis: dict, params: dict) -> dict:
    """根据原生统计与倍率计算换算后的时长/票数和红字警告。"""
    params = clean_params(params)
    group = analysis.get("group")
    time_native = float(analysis.get("time_native") or 0)
    ticket_min = float(analysis.get("tickets_raw_min") or 0)
    ticket_max = float(analysis.get("tickets_raw_max") or 0)
    army_mul = 1.5 if group == "army" else 1.0
    time_effective = time_native * params["timeMultiplier"]
    tickets_native_min = int(round(ticket_min * army_mul))
    tickets_native_max = int(round(ticket_max * army_mul))
    tickets_min = int(round(round(ticket_min * params["ticketMultiplier"]) * army_mul))
    tickets_max = int(round(round(ticket_max * params["ticketMultiplier"]) * army_mul))
    warnings = []
    if time_effective < TIME_MINUTES_RANGE[0]:
        warnings.append(f"时长 {time_effective:.0f} 分钟低于推荐下限 {TIME_MINUTES_RANGE[0]:.0f} 分钟")
    if time_effective > TIME_MINUTES_RANGE[1]:
        warnings.append(f"时长 {time_effective:.0f} 分钟超过推荐上限 {TIME_MINUTES_RANGE[1]:.0f} 分钟")
    if tickets_min < TICKET_RANGE[0]:
        warnings.append(f"实际票数最低 {tickets_min} 低于推荐下限 {TICKET_RANGE[0]:.0f}")
    if tickets_max > TICKET_RANGE[1]:
        warnings.append(f"实际票数最高 {tickets_max} 超过推荐上限 {TICKET_RANGE[1]:.0f}")
    return {"timeNative": time_native, "timeEffective": time_effective,
            "ticketsNativeMin": tickets_native_min, "ticketsNativeMax": tickets_native_max,
            "ticketsMin": tickets_min, "ticketsMax": tickets_max,
            "armyMultiplier": army_mul, "warnings": warnings}


def format_preview(analysis: dict, params: dict) -> tuple:
    info = preview(analysis, params)
    time_text = (f"时长：原生 {info['timeNative']:g} 分钟 × {params['timeMultiplier']:g} "
                 f"≈ {info['timeEffective']:.0f} 分钟")
    ticket_text = (f"票数：原生实际 {info['ticketsNativeMin']}–{info['ticketsNativeMax']} × "
                   f"{params['ticketMultiplier']:g} ≈ {info['ticketsMin']}–{info['ticketsMax']}"
                   + ("（陆战客户端 ×1.5 已计入）" if info["armyMultiplier"] != 1.0 else ""))
    return time_text, ticket_text, info["warnings"]


# ── 目录/世界 blk 解析 ──────────────────────────────────────────────────
def catalog_path(root) -> Path:
    return Path(root) / WORLDS_REL / "catalog.json"


def load_catalog(root) -> dict:
    path = catalog_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise MatchParamsError(f"读取地图目录失败：{exc}") from exc
    except ValueError as exc:
        raise MatchParamsError(f"地图目录 JSON 损坏：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("maps"), list):
        raise MatchParamsError("地图目录格式无效")
    return data


def mode_worlds(catalog: dict, mode_id) -> list:
    if mode_id not in MODES:
        raise MatchParamsError(f"未知模式：{mode_id}")
    group, difficulty, _label = MODES[mode_id]
    result = []
    for index, world in enumerate(catalog.get("maps") or []):
        if not isinstance(world, dict):
            continue
        if world.get("group") == group and world.get("difficulty") == difficulty:
            result.append((index, world))
    return result


def _scan_missions(text):
    """解析 mission_settings 下的 mission 块（基础块 + difficulty 覆盖块）。"""
    contexts = []
    stack = []
    missions = []
    level = 0
    for line in text.splitlines():
        field = _FIELD_RE.match(line)
        if field and missions:
            missions[-1][field.group(2)] = int(field.group(4))
        env_match = _ENV_RE.match(line)
        if env_match and missions:
            missions[-1][env_match.group(2)] = env_match.group(3)
        for opening in _OPEN_RE.finditer(line):
            level += 1
            name = opening.group(1) or ""
            if name == "mission":
                is_top = any(item[0] == "mission_settings" for item in stack) \
                    and not any(item[0] == "mission" for item in stack)
                context = {"level": level, "is_top": is_top, "difficulty": None}
                stack.append(("mission", level))
                missions.append(context)
                contexts.append(context)
            else:
                stack.append((name, level))
        for _ in range(line.count("}")):
            while stack and stack[-1][1] == level:
                stack.pop()
            if missions and missions[-1]["level"] == level:
                missions.pop()
            level = max(0, level - 1)
        diff_match = _DIFF_RE.match(line)
        if diff_match and missions:
            missions[-1]["difficulty"] = diff_match.group(1)
    return contexts


def native_values(text: str, difficulty: str) -> dict:
    """返回该 blk 对给定难度的有效值（基础值 + difficulty 覆盖）。"""
    contexts = _scan_missions(text)
    base = next((ctx for ctx in contexts if ctx.get("is_top")), {})
    overrides = [ctx for ctx in contexts
                 if not ctx.get("is_top") and ctx.get("difficulty") == difficulty]
    values = {}
    for field in ("timeLimit", "scoreLimit", "environment", "weather"):
        value = base.get(field)
        for override in overrides:
            if field in override:
                value = override[field]
        values[field] = value
    return values


def _rewrite_text(text: str, *, environment=None, weather=None,
                  time_mult: float = 1.0, ticket_mult: float = 1.0) -> str:
    if environment is None and weather is None and time_mult == 1.0 and ticket_mult == 1.0:
        return text
    stack = []
    missions = []
    level = 0
    output = []
    for raw in text.splitlines(keepends=True):
        newline = "\r\n" if raw.endswith("\r\n") else "\n" if raw.endswith("\n") else ""
        body = raw[:-len(newline)] if newline else raw
        field = _FIELD_RE.match(body)
        if field and missions:
            multiplier = time_mult if field.group(2) == "timeLimit" else ticket_mult
            if abs(multiplier - 1.0) > 1e-9:
                value = max(1, int(round(int(field.group(4)) * multiplier)))
                body = f"{field.group(1)}{field.group(2)}{field.group(3)}{value}{field.group(5)}"
        env_match = _ENV_RE.match(body)
        if env_match and missions and missions[-1].get("is_top"):
            replacement = environment if env_match.group(2) == "environment" else weather
            if replacement is not None:
                body = f'{env_match.group(1)}{env_match.group(2)}:t="{replacement}"'
        output.append(body + newline)
        for opening in _OPEN_RE.finditer(body):
            level += 1
            name = opening.group(1) or ""
            if name == "mission":
                is_top = any(item[0] == "mission_settings" for item in stack) \
                    and not any(item[0] == "mission" for item in stack)
                stack.append(("mission", level))
                missions.append({"level": level, "is_top": is_top, "difficulty": None})
            else:
                stack.append((name, level))
        for _ in range(body.count("}")):
            while stack and stack[-1][1] == level:
                stack.pop()
            if missions and missions[-1]["level"] == level:
                missions.pop()
            level = max(0, level - 1)
        diff_match = _DIFF_RE.match(body)
        if diff_match and missions:
            missions[-1]["difficulty"] = diff_match.group(1)
    return "".join(output)


# ── 统计 ────────────────────────────────────────────────────────────────
def analyze(root, mode_id) -> dict:
    root = Path(root)
    group, difficulty, label = MODES[mode_id]
    catalog = load_catalog(root)
    entries = mode_worlds(catalog, mode_id)
    # 已应用的模式 catalog 指向 _match_params 变体；原生值必须读原版 blk，
    # 否则预览会把倍率再乘一遍（显式 2x 变体读成原生后再乘 2x）。
    originals = {}
    for entry in applied_entries(root, mode_id):
        try:
            originals[int(entry["index"])] = entry["file"]
        except (KeyError, TypeError, ValueError):
            continue
    times = []
    tickets = []
    missing = 0
    for index, world in entries:
        original = originals.get(index, world.get("file"))
        path = root / WORLDS_REL / str(original or "")
        if not path.is_file():
            missing += 1
            continue
        values = native_values(path.read_text(encoding="utf-8", errors="ignore"), difficulty)
        if values.get("timeLimit"):
            times.append(float(values["timeLimit"]))
        if values.get("scoreLimit"):
            raw = float(values["scoreLimit"])
            tickets.append(raw)  # 客户端对陆战再乘 1.5，这里保留原生值
    if not times or not tickets:
        raise MatchParamsError(f"「{label}」没有可读取的地图任务文件")
    return {"mode": mode_id, "group": group, "label": label,
            "count": len(entries), "missing": missing,
            "time_native": round(sum(times) / len(times), 2),
            "tickets_raw_min": min(tickets), "tickets_raw_max": max(tickets)}


# ── 应用/恢复 ───────────────────────────────────────────────────────────
def _atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _backup_catalog(root: Path, mode_id: str, catalog_file: Path) -> Path:
    backup = root / BACKUP_REL / mode_id
    target = backup / "catalog.json"
    if not target.is_file():
        backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(catalog_file, target)
        _atomic_json(backup / "manifest.json",
                     {"mode": mode_id, "created": datetime.now().isoformat(timespec="seconds"),
                      "catalog": str(catalog_file.relative_to(root))})
    return backup


def _original_map(root, mode_id) -> dict:
    result = {}
    for entry in applied_entries(root, mode_id):
        try:
            result[int(entry["index"])] = entry["file"]
        except (KeyError, TypeError, ValueError):
            continue
    return result


def apply(root, mode_id, params: dict, progress=None) -> dict:
    root = Path(root)
    params = clean_params(params)
    group, difficulty, label = MODES[mode_id]
    catalog_file = catalog_path(root)
    catalog = load_catalog(root)
    entries = mode_worlds(catalog, mode_id)
    originals = _original_map(root, mode_id)
    if neutral(params):
        report = restore(root, mode_id, progress=progress)
        report["neutral"] = True
        return report
    backup = _backup_catalog(root, mode_id, catalog_file)
    variant_dir = root / VARIANT_REL
    variant_dir.mkdir(parents=True, exist_ok=True)
    token = hashlib.sha256(
        f"{mode_id}|{params['environment']}|{params['weather']}|"
        f"{params['timeMultiplier']}|{params['ticketMultiplier']}".encode()).hexdigest()[:10]
    entries_log = []
    used_variants = set()
    unchanged = 0
    for position, (index, world) in enumerate(entries):
        if progress:
            progress(f"正在生成任务变体：{position + 1}/{len(entries)}")
        source_rel = originals.get(index, str(world.get("file") or ""))
        source = root / WORLDS_REL / source_rel
        if not source.is_file():
            raise MatchParamsError(f"找不到原版任务文件：{source_rel}")
        original_text = source.read_text(encoding="utf-8", errors="ignore")
        new_text = _rewrite_text(
            original_text, environment=params["environment"], weather=params["weather"],
            time_mult=params["timeMultiplier"],
            ticket_mult=params["ticketMultiplier"])
        if new_text == original_text:
            unchanged += 1
            catalog["maps"][index]["file"] = source_rel
            continue
        digest = hashlib.sha256(new_text.encode("utf-8")).hexdigest()[:10]
        variant_rel = (f"_match_params/{Path(source_rel).stem}__{mode_id}__{token}__{digest}.blk")
        variant = root / WORLDS_REL / variant_rel
        if not variant.is_file() or variant.read_text(encoding="utf-8") != new_text:
            _atomic_text(variant, new_text)
        catalog["maps"][index]["file"] = variant_rel
        used_variants.add(variant_rel)
        entries_log.append({"index": index, "file": source_rel, "variant": variant_rel})
    for entry in applied_entries(root, mode_id):
        old_variant = entry.get("variant")
        if old_variant and old_variant not in used_variants:
            try:
                (root / WORLDS_REL / old_variant).unlink()
            except OSError:
                pass
    _atomic_json(catalog_file, catalog)
    settings = load_settings(root)
    entry = settings["modes"].setdefault(mode_id, default_params())
    entry.update(params)
    entry["applied"] = {"backup": str(backup.relative_to(root)), "entries": entries_log,
                        "appliedAt": datetime.now().strftime("%Y%m%d-%H%M%S"), "token": token}
    save_settings(root, settings)
    analysis = analyze(root, mode_id)
    return {"mode": mode_id, "label": label, "variants": len(entries_log),
            "unchanged": unchanged, "backup": str(backup), "params": params,
            "preview": preview(analysis, params)}


def restore(root, mode_id, progress=None) -> dict:
    root = Path(root)
    _, _, label = MODES[mode_id]
    catalog_file = catalog_path(root)
    entries = applied_entries(root, mode_id)
    if entries:
        catalog = load_catalog(root)
        for position, entry in enumerate(entries):
            if progress:
                progress(f"正在恢复原版任务：{position + 1}/{len(entries)}")
            try:
                index = int(entry["index"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= index < len(catalog["maps"]) and catalog["maps"][index].get("file") == entry.get("variant"):
                catalog["maps"][index]["file"] = entry.get("file")
            variant = root / WORLDS_REL / str(entry.get("variant") or "")
            try:
                if variant.is_file():
                    variant.unlink()
            except OSError:
                pass
        _atomic_json(catalog_file, catalog)
    settings = load_settings(root)
    entry = settings["modes"].setdefault(mode_id, default_params())
    entry.pop("applied", None)
    entry.update(default_params())
    save_settings(root, settings)
    return {"mode": mode_id, "label": label, "restored": len(entries)}


def _atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def backups(root) -> list:
    root = Path(root)
    base = root / BACKUP_REL
    if not base.is_dir():
        return []
    return sorted((path for path in base.iterdir() if path.is_dir()),
                  key=lambda path: path.name, reverse=True)

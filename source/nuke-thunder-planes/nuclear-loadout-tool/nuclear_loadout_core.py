#!/usr/bin/env python3
r"""Core backend for the Nuclear Loadout Tool.

Runs under the game's runtime Python (it ships extract_resources/blk/zstandard):
  runtime\python\python.exe nuclear_loadout_core.py --game-root <GameRoot> <command>

Commands print exactly one JSON object on stdout:
  list-targets
  analyze --unit <unit>
  list-weapons
  weapon-info --weapon <aces-member>
  plan            (spec JSON on stdin)
  build [--install] (spec JSON on stdin)
  status
  rollback [--backup <dir>]

The desktop GUI is nuclear_loadout_gui.py; it talks to this file via stdin/stdout.
"""
from __future__ import annotations

import argparse
import csv
from contextlib import contextmanager
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
DATA_DIR = TOOL_DIR / "data"
OUTPUT_ROOT = TOOL_DIR / "output"
TOOL_VERSION = "1.4.7-26309"
CLIENT_VERSION = "2.63.0.9"
LOADER_VERSION = "3.0.0-26309"
BUNDLED_LOADER_DIR = TOOL_DIR / "patchloader" / "WOP-PatchLoader" / LOADER_VERSION
sys.dont_write_bytecode = True
GAME = None
WOP_DIR = None
WORK_DIR = None
NUCLEAR_HOME = None
BASE_DIR = None
ACTIVE_PATCH_DIR = None
BACKUP_DIR = None
OUTPUT_OVERRIDE = None
PROGRESS_FILE = None
CANCEL_FILE = None
_CACHE_SIG_OVERRIDE = None
COMPOSE_MODE = False
_OVERLAY_STATE = None
WOP = None
CA = None
B = None
UNIT_NAMES = {}
COUNTRY_NAMES = {}


class Cancelled(Exception):
    """Raised when the user requests a lossless stop."""


class ConflictError(ValueError):
    """A standard row/loadout conflict that may be force-overwritten by the user."""

    def __init__(self, message, conflict=None):
        super().__init__(message)
        self.conflict = dict(conflict or {})


def check_cancel():
    path = str(CANCEL_FILE or os.environ.get("NUKE_TOOL_CANCEL_FILE") or "").strip()
    if path and Path(path).is_file():
        raise Cancelled("已按请求停止；当前操作已安全回滚/未改动")
WEAPON_DIRS = {
    "bombguns": "bombguns",
    "rocketguns": "rocketguns",
    "containers": "containers",
    "equipment": "equipment",
    "drop_tank": "drop_tank",
    "payloadguns": "payloadguns",
    "torpedoes": "torpedoes",
    "mines": "mines",
}
WEAPON_LABELS = {
    "bombguns": "炸弹",
    "rocketguns": "火箭/导弹",
    "containers": "挂架/容器",
    "equipment": "吊舱/设备",
    "drop_tank": "副油箱",
    "payloadguns": "助推器/挂载",
    "torpedoes": "鱼雷",
    "mines": "水雷/炸弹",
}
TRIGGER_VALUES = [
    "bombs", "guided bombs", "atgm", "aam", "rockets", "fuel tanks",
    "targetingPod", "torpedoes", "mines", "payload", "boosters", "additional gun", "gunner0",
]
# Models that usually carry a broad spread of weapons; scanned first when
# building the weapon-template cache so common lookups are fast.
PRIORITY_MODEL_STEMS = [
    "f_15e", "f_16c_block_50", "f_16c_block_52_aesa", "f_111f", "f_16a_block_15_adf",
    "a_10a_early", "a_10c", "f-4e", "f_4e", "f_4j", "f_14a", "f_4c", "f_105d", "f-105d",
    "f_100d", "f_8e", "f_5e", "a_7d", "a_6e", "a_4b", "su_25", "su_24m", "su_27", "su_30",
    "mig_29", "mig_23", "mig_21", "mig_27", "ah_64a", "ah_64d", "ah_1f", "mi_24", "ka_52",
    "b_52h", "b-17g", "b_25j_1", "p_47d", "p-47d", "p_51b", "p-51b", "f4u_1d", "f4u-1d",
    "spitfire_ix", "yak_9t", "yak-9t", "il_2m", "f_117a", "a_10a_late", "jaguar_gr_1",
    "tornado_gr_1", "harrier_gr_3", "f_15c", "f_16c_block_70", "j_10a", "j_11a", "jh_7a",
]
CACHE_SCHEMA = 4
COUNTRY_PREFIXES = (
    "ussr_", "us_", "uk_", "gb_", "fr_", "germ_", "jp_", "cn_", "it_", "swe_",
    "il_", "au_", "ca_", "usa_", "ger_", "rus_", "britain_",
)
IMAGE_DEFAULT = {
    "bombguns": "!#ui/gameuiskin#bomb_middle_01.avif",
    "rocketguns": "!#ui/gameuiskin#air_to_air_missile_bomb.avif",
    "containers": "!#ui/gameuiskin#air_to_air_missile_bomb.avif",
    "equipment": "!#ui/gameuiskin#air_to_air_missile_bomb.avif",
    "drop_tank": "!#ui/gameuiskin#air_to_air_missile_bomb.avif",
    "payloadguns": "!#ui/gameuiskin#air_to_air_missile_bomb.avif",
    "torpedoes": "!#ui/gameuiskin#air_to_air_missile_bomb.avif",
    "mines": "!#ui/gameuiskin#bomb_middle_01.avif",
}


# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _progress(phase: str, message: str, current=None, total=None):
    """Write a small progress document for the GUI.  Only active when the
    launcher supplies NUKE_TOOL_PROGRESS_FILE; stdout remains the single JSON
    result expected by the CLI/GUI."""
    global PROGRESS_FILE
    if PROGRESS_FILE is None:
        return
    check_cancel()
    try:
        p = Path(PROGRESS_FILE)
        data = {"phase": phase, "message": message, "current": current,
                "total": total, "ts": time.time()}
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass


def sanitize(value: str, fallback: str = "x") -> str:
    out = re.sub(r"[^a-zA-Z0-9_]+", "_", str(value or "")).strip("_").lower()
    return out or fallback


def pretty_name(stem: str) -> str:
    s = stem
    low = s.lower()
    for pref in sorted(COUNTRY_PREFIXES, key=len, reverse=True):
        if low.startswith(pref):
            s = s[len(pref):]
            break
    parts = [p for p in s.split("_") if p]
    if not parts:
        return s
    first = parts[0].lower()
    known = {
        "aim9l": "AIM-9L", "aim9m": "AIM-9M", "aim9x": "AIM-9X", "aim120": "AIM-120",
        "aim7": "AIM-7", "aim54": "AIM-54", "agm65": "AGM-65", "agm130": "AGM-130",
        "agm154": "AGM-154", "gbu12": "GBU-12", "gbu10": "GBU-10", "gbu24": "GBU-24",
        "b28": "B28", "b61": "B61", "mk82": "Mk82", "mk83": "Mk83", "mk84": "Mk84",
        "m117": "M117", "rn28": "RN-28", "rn40": "RN-40", "rds37": "RDS-37",
    }
    first_out = known.get(first, first.upper() if len(first) <= 4 else first.capitalize())
    rest = [p.capitalize() if not re.search(r"\d", p) else p for p in parts[1:] if p.lower() != "default"]
    return " ".join([first_out] + rest).strip()


def weapon_key(stem: str) -> str:
    s = stem.lower()
    for pref in sorted(COUNTRY_PREFIXES, key=len, reverse=True):
        if s.startswith(pref):
            s = s[len(pref):]
            break
    return sanitize(s, "weapon")


def default_damage(yield_kt, category: str) -> int:
    if category in ("bombguns", "rocketguns") and yield_kt:
        if yield_kt <= 10:
            return 200000
        if yield_kt <= 100:
            return 1200000
        if yield_kt <= 500:
            return 16000000
        return 58000000
    if category in ("drop_tank", "equipment", "payloadguns"):
        return 0
    if category == "torpedoes":
        return 1000000
    if category == "mines":
        return 500000
    return 200000


def default_image(yield_kt, category: str) -> str:
    if category == "bombguns":
        if yield_kt and yield_kt > 100:
            return "!#ui/gameuiskin#bomb_big_01.avif"
        return IMAGE_DEFAULT["bombguns"]
    return IMAGE_DEFAULT.get(category, IMAGE_DEFAULT["rocketguns"])


def infer_trigger(folder: str, stem: str, icon_type: str = "") -> str:
    """Best-effort trigger when no source WeaponPreset template is known."""
    s = (stem or "").lower()
    icon = (icon_type or "").lower()
    # The game's iconType is available on every weapon and is the most
    # reliable category hint when a source preset template is missing.
    # Handle the broad icon families here so this is not a per-weapon rule.
    if ("glide" in icon and "bomb" in icon) or "guided_bomb" in icon:
        return "guided bombs"
    if "air_to_air" in icon or "aam" in icon:
        return "aam"
    if "air_to_uni" in icon or "air_to_ground" in icon or "atgm" in icon:
        return "atgm"
    if icon.startswith("nar_") or "rocket" in icon:
        return "rockets"
    if "torpedo" in icon:
        return "torpedoes"
    if "mine" in icon:
        return "mines"
    if "fuel" in icon:
        return "fuel tanks"
    if "targeting" in icon or icon.startswith("pod"):
        return "targetingPod"
    if "booster" in icon:
        return "boosters"
    if "payload" in icon:
        return "payload"
    if "bomb" in icon:
        return "bombs"
    if folder == "bombguns":
        if any(k in s for k in ("gbu", "jdam", "paveway", "laser", "jsow", "glide", "agm_154")):
            return "guided bombs"
        if s.startswith("agm") or "agm_" in s or "maverick" in s or "hellfire" in s:
            return "atgm"
        return "bombs"
    if folder == "rocketguns":
        if any(k in s for k in ("gb6", "gb-", "gbu", "jdam", "paveway", "glide", "jsow", "agm_154")):
            return "guided bombs"
        if s.startswith("aim") or "sidewinder" in s or "amraam" in s or "aim_" in s:
            return "aam"
        if (s.startswith("agm") or "agm_" in s or "maverick" in s or
                "hellfire" in s or "kh_" in s or "penguin" in s or "bullpup" in s):
            return "atgm"
        if "hydra" in s or "rocket" in s or "nar_" in s:
            return "rockets"
        return "aam"
    if folder == "containers":
        if s.startswith("aim") or "sidewinder" in s or "amraam" in s or "aim_" in s:
            return "aam"
        if "agm" in s or "hellfire" in s or "apkws" in s or "kh_" in s or "atgm" in s:
            return "atgm"
        if "hydra" in s or "rocket" in s or "m247" in s:
            return "rockets"
        if "gbu" in s or "guided" in s or "jsow" in s or "glide" in s:
            return "guided bombs"
        return "bombs"
    if folder == "drop_tank":
        return "fuel tanks"
    if folder == "equipment":
        return "targetingPod"
    if folder == "torpedoes":
        return "torpedoes"
    if folder == "mines":
        return "mines"
    if folder == "payloadguns":
        return "payload"
    return "bombs"


def yield_text(yield_kt) -> str:
    if not yield_kt:
        return ""
    if yield_kt >= 1000:
        return f"{yield_kt / 1000.0:g}Mt"
    return f"{yield_kt:g}kt"


# ---------------------------------------------------------------------------
# BLK text helpers (same conventions as the game's native text serialization)
# ---------------------------------------------------------------------------
def find_brace(text: str, pos: int):
    brace = text.find("{", pos)
    if brace < 0:
        return None, pos
    depth = 0
    in_str = False
    esc = False
    for j in range(brace, len(text)):
        c = text[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[pos:j + 1], j + 1
    return None, pos


def find_block(text: str, key: str, start: int = 0):
    m = re.search(r'(?m)^[ \t]*"' + re.escape(key) + r'"[ \t]*\{', text[start:])
    if not m:
        return None
    block, _ = find_brace(text, start + m.start())
    return block


def all_blocks(text: str, key: str):
    out = []
    pos = 0
    pat = re.compile(r'(?m)^[ \t]*"' + re.escape(key) + r'"[ \t]*\{')
    while True:
        m = pat.search(text, pos)
        if not m:
            break
        block, nxt = find_brace(text, m.start())
        if block is None:
            break
        out.append(block)
        pos = nxt
    return out


def slot_blocks(text: str):
    ws = find_block(text, "WeaponSlots")
    if not ws:
        return {}
    out = {}
    for block in all_blocks(ws, "WeaponSlot"):
        m = re.search(r'"index":i\s*=\s*(\d+)', block)
        if m:
            out[int(m.group(1))] = block
    return out


def preset_blocks(slot_block: str):
    out = {}
    for block in all_blocks(slot_block, "WeaponPreset"):
        m = re.search(r'"name":t\s*=\s*"([^"]+)"', block)
        if m:
            out[m.group(1)] = block
    return out


def child_indent(block: str, key: str) -> str:
    m = re.search(r'(?m)^([ \t]*)"' + re.escape(key) + r'"\s*\{', block)
    return m.group(1) if m else "    "


def reindent(block: str, indent: str) -> str:
    lines = block.strip("\n").splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    base = len(lines[0]) - len(lines[0].lstrip(" \t"))
    out = []
    for line in lines:
        if not line.strip():
            out.append("")
        else:
            lead = len(line) - len(line.lstrip(" \t"))
            # Under-indented lines (e.g. a generated ShowNodes block inserted
            # at column 0) must not lose their leading characters.
            out.append(indent + (line[base:] if lead >= base else line))
    return "\n".join(out)


def insert_children(block: str, children, key: str) -> str:
    indent = child_indent(block, key)
    snippets = [reindent(c, indent) for c in children]
    idx = block.rfind("}")
    if idx < 0:
        raise ValueError("block closing brace missing")
    head, tail = block[:idx].rsplit("\n", 1)
    return head + "\n" + "\n".join(snippets) + "\n" + tail + "}"


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"replacement target not unique: count={text.count(old)}")
    return text.replace(old, new, 1)


def strip_reqmod(block: str) -> str:
    return "\n".join(line for line in block.splitlines() if '"reqModification"' not in line)


def make_preset_entry(name: str, blk: str) -> str:
    return ('"preset" {\n'
            f'  "name":t = "{name}"\n'
            f'  "blk":t = "{blk}"\n'
            '}')


def brace_balance(text: str) -> int:
    depth = 0
    in_str = False
    esc = False
    for c in text:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth < 0:
                    return depth
    return depth


def weapon_preset_entries(text: str):
    wb = find_block(text, "weapon_presets")
    if not wb:
        return []
    out = []
    for block in all_blocks(wb, "preset"):
        n = re.search(r'"name":t\s*=\s*"([^"]+)"', block)
        k = re.search(r'"blk":t\s*=\s*"([^"]+)"', block)
        if n and k:
            out.append((n.group(1), k.group(1)))
    return out


# ---------------------------------------------------------------------------
# Archive access
# ---------------------------------------------------------------------------
def _state_dir(game, selected=None):
    # Discover existing state, never infer a program location from a workspace.
    default = game / "data" / "WOP-PatchLoader" / LOADER_VERSION
    candidates = {default, game / "WOP-PatchLoader" / LOADER_VERSION}
    candidates.update(game.glob(f"*/WOP-PatchLoader/{LOADER_VERSION}"))
    existing = {d.resolve() for d in candidates if any((d / f).is_file()
                for f in ("patches.json", "baselines.json"))}
    if selected:
        chosen = (TOOL_DIR / selected).resolve()
        if chosen not in existing and not (chosen / "patches.json").is_file():
            raise ValueError("请选择已有补丁状态目录，或留空自动识别。")
        return chosen
    if len(existing) > 1:
        raise ValueError("发现多套补丁状态，请明确选择：" + "；".join(map(str, sorted(existing))))
    return next(iter(existing), default.resolve())


def _lower_member_map(members, kind: str | None = None):
    """Return a lowercase-member-name map, sharing the compose overlay cache."""
    if (COMPOSE_MODE and _OVERLAY_STATE is not None and kind is not None
            and members is _OVERLAY_STATE.get(kind)):
        cache = _OVERLAY_STATE.get(kind + "_l2k")
        if cache is None:
            cache = {name.lower(): name for name in members}
            _OVERLAY_STATE[kind + "_l2k"] = cache
        return cache
    return {name.lower(): name for name in members}


def init(game_root: Path, patchloader_dir=None, light=False):
    global GAME, WOP_DIR, WORK_DIR, NUCLEAR_HOME, BASE_DIR, ACTIVE_PATCH_DIR, BACKUP_DIR
    global WOP, CA, B, UNIT_NAMES, COUNTRY_NAMES
    GAME = (TOOL_DIR / game_root).resolve()
    version = client_version()
    if version != CLIENT_VERSION:
        raise ValueError(f"需要 WOP {CLIENT_VERSION}，实际为 {version or '未知版本'}；请选择含 data/client-build.json 的根目录。")
    for rel in ("client/gui.vromfs.bin", "client/aces.vromfs.bin", "client/lang.vromfs.bin",
                "data/weapon-entitlements.json", "runtime/python/python.exe", "tools/community_archive.py"):
        if not (GAME / rel).is_file():
            raise ValueError(f"WOP 文件缺失: {GAME / rel}")
    WOP_DIR = _state_dir(GAME, patchloader_dir)
    # Portable runtime: base snapshots, active patches, backups and queue state
    # live next to the tool, not inside the game tree or the WOP installation.
    NUCLEAR_HOME = TOOL_DIR
    WORK_DIR = TOOL_DIR / "runtime"
    BASE_DIR = WORK_DIR / "base"
    # PatchLoader records only relative paths; cross-drive deployments need
    # the staged files on its volume. Never stage during preview or preflight.
    ACTIVE_PATCH_DIR = (WORK_DIR / "patches" if WOP_DIR.drive.lower() == TOOL_DIR.drive.lower()
                        else WOP_DIR / "loadout-26309" / "patches")
    BACKUP_DIR = WORK_DIR / "backups"
    for name, dest in (("unit-names-zh.json", UNIT_NAMES), ("country-names-zh.json", COUNTRY_NAMES)):
        p = DATA_DIR / name
        if p.exists():
            try:
                dest.update(json.loads(p.read_text("utf-8")))
            except Exception:
                pass
    # Local library/cache commands do not read VROMFS archives or PatchLoader.
    # Avoid importing extract_resources/construct/vromfs for every edit; that
    # imported roughly half a second of code just to list a JSON directory.
    if light:
        return
    tools_dir = GAME / "tools"
    sys.path.insert(0, str(tools_dir))
    sys.path.insert(0, str(TOOL_DIR))  # Embedded Python omits the script directory.
    from loader_bridge import bind
    _wop = bind(WOP_DIR)
    if _wop.TOOL_VERSION != LOADER_VERSION:
        raise ValueError("内置 PatchLoader 版本不匹配")
    _wop.configure_root(GAME)
    _wop.setup_vromfs(GAME)
    import extract_resources  # noqa: F401
    import community_archive as _ca
    WOP = _wop
    CA = _ca


def client_version() -> str:
    try:
        data = json.loads((GAME / "data" / "client-build.json").read_text("utf-8-sig"))
        return str(data.get("clientVersion") or "")
    except Exception:
        return ""


def base_aces_path() -> Path:
    """Resolve the 0.9.5+ pinned base ACES archive from client-build.json."""
    try:
        data = json.loads((GAME / "data" / "client-build.json").read_text("utf-8-sig"))
        rb = data.get("resourceBuild") or {}
        rel = rb.get("baseAcesArchive") or ""
        if rel:
            p = GAME / rel
            if p.exists():
                return p
        ver = data.get("clientVersion") or ""
        if ver:
            p = GAME / "data" / "client-base" / ver / "aces.vromfs.bin"
            if p.exists():
                return p
    except Exception:
        pass
    return GAME / "data" / "client-base" / (client_version() or CLIENT_VERSION) / "aces.vromfs.bin"


def new_output_dir(prefix: str) -> Path:
    if OUTPUT_OVERRIDE is not None:
        p = Path(OUTPUT_OVERRIDE)
    else:
        p = OUTPUT_ROOT / prefix
    p.mkdir(parents=True, exist_ok=True)
    return p


def portable_path(path: Path) -> str:
    """Return a path that is safe to write into manifests/artifacts.

    Files inside the tool directory are relative to the tool directory; any
    other path is represented by its basename so no machine-specific drive
    letter or user directory leaks into generated artifacts.
    """
    p = Path(path)
    try:
        return p.resolve().relative_to(TOOL_DIR.resolve()).as_posix()
    except Exception:
        return p.name


def _out_dir_from_info(info: dict) -> Path:
    raw = str(info.get("outDir") or "")
    if raw:
        p = Path(raw)
        if p.is_absolute():
            return p
        return TOOL_DIR / p
    return TOOL_DIR / "output"


def _file_from_info(info: dict, key: str) -> Path:
    raw = str(info.get(key) or "")
    if not raw:
        return Path("")
    p = Path(raw)
    if p.is_absolute():
        return p
    out = _out_dir_from_info(info)
    cand = out / p
    if cand.exists():
        return cand
    cand2 = TOOL_DIR / p
    return cand2 if cand2.exists() else cand


def _looks_like_text_blk(raw: bytes) -> bool:
    """Detect both the old quoted text BLK and the newer unquoted text BLK."""
    if raw[:1] in (b'"', b"#") or raw[:3] == b"\xef\xbb\xbf":
        return True
    head = raw[:600]
    if any(b < 9 or (13 < b < 32) for b in head[:200]):
        return False
    try:
        s = head.decode("utf-8")
    except Exception:
        return False
    if re.search(r'(?m)^\s*[A-Za-z_][A-Za-z0-9_]*:[A-Za-z0-9_\[\]]+\s*=', s):
        return True
    if re.search(r'(?m)^\s*"[A-Za-z_][^"]*"\s*[:{]', s):
        return True
    return False


def normalize_text_blk(text: str) -> str:
    """Convert the newer unquoted text BLK format to the old quoted format.

    F-15EX uses e.g.:
        model:t="f_15ex"
        WeaponSlots{
          WeaponSlot{
            index:i=0
          }
        }
    The game's text parser accepts the old quoted/true-false format, and all of
    our block helpers are written for it. Old-format files pass through as-is.
    """
    if not text:
        return text
    if re.search(r'(?m)^\s*"[A-Za-z_][^"]*"\s*\{', text) or '"WeaponSlots"' in text:
        return text
    changed = False
    out = []
    for line in text.splitlines():
        m = re.match(r'^(\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*)\{\s*$', line)
        if m:
            out.append(f'{m.group(1)}"{m.group(2)}" {{')
            changed = True
            continue
        m = re.match(r'^(\s*)([A-Za-z_][A-Za-z0-9_]*):([A-Za-z0-9_\[\]]+)\s*=\s*(.*)$', line)
        if m:
            ind, key, typ, val = m.groups()
            if typ == "b" and val.strip() in ("yes", "no"):
                val = "true" if val.strip() == "yes" else "false"
            out.append(f'{ind}"{key}":{typ} = {val}')
            changed = True
            continue
        out.append(line)
    if not changed:
        return text
    res = "\n".join(out)
    if text.endswith("\n"):
        res += "\n"
    return res


def decode_member(arc, table, member_lower: str):
    raw = None
    if table is None:
        # Fast read for a single member: avoid building the archive-wide
        # digest table just to display one saved weapon's base information.
        try:
            actual = next(
                (n for n in arc.name_list
                 if n.as_posix().lower() == member_lower.lower()),
                None,
            )
            if actual is not None:
                raw = arc.unpack_into(actual).getvalue()
        except Exception:
            raw = None
    else:
        try:
            raw = CA.read_member(arc, table, member_lower)
            if raw is None:
                raw = CA.read_member(arc, table, member_lower.lower())
        except Exception:
            raw = None
    if raw is None:
        return None
    if _looks_like_text_blk(raw):
        return normalize_text_blk(raw.decode("utf-8-sig", errors="replace"))
    from blk.binary import (BlkType, compose_partial_fat, compose_partial_fat_zst,
                            compose_partial_slim, compose_partial_slim_zst)
    from blk.text import serialize
    kind = BlkType.from_byte(raw[:1])
    stream = io.BytesIO(raw[1:])
    if kind == BlkType.FAT:
        block = compose_partial_fat(stream)
    elif kind == BlkType.FAT_ZST:
        block = compose_partial_fat_zst(stream, arc.dctx)
    elif kind == BlkType.SLIM:
        block = compose_partial_slim(arc.nm, stream)
    else:
        block = compose_partial_slim_zst(arc.nm, stream, arc.dctx)
    out = io.StringIO()
    serialize(block, out, check_cycle=True)
    return out.getvalue()


def _aces_member_text(member_lower: str):
    """Decode one ACES member with a signature-scoped text cache.

    Queue composition works on an in-memory overlay, so it must not use the
    on-disk cache.  Normal editor/plan calls can reuse previously decoded
    model/weapon text; the cache is cleared when the ACES signature changes.
    """
    member_lower = member_lower.lower()
    key = "aces_text:" + member_lower
    if not COMPOSE_MODE:
        cached = cache_kv_get(key)
        if cached is not None:
            return cached or None
    try:
        bin_file, _, vrom_file = CA.codecs(GAME)
        with bin_file(GAME / "client" / "aces.vromfs.bin") as packed, vrom_file(packed) as archive:
            text = decode_member(archive, None, member_lower)
    except Exception:
        with open_aces() as (arc, table):
            text = decode_member(arc, table, member_lower)
    if not COMPOSE_MODE:
        cache_kv_set(key, text or "")
    return text


def open_aces():
    return CA.open_archive(GAME, GAME / "client" / "aces.vromfs.bin", tuple(map(int, CLIENT_VERSION.split("."))))


def read_aces_model(unit: str, model_member: str):
    return _aces_member_text(model_member)


def aces_member_map():
    if COMPOSE_MODE and _OVERLAY_STATE is not None:
        members = _OVERLAY_STATE.get("aces")
        if isinstance(members, dict):
            return _lower_member_map(members, "aces"), None
    if not COMPOSE_MODE:
        cached = cache_kv_get("aces_member_map")
        if isinstance(cached, dict) and cached:
            return cached, None
    a = WOP.read_archive(GAME / "client" / "aces.vromfs.bin")
    members = {n.lower(): n for n in a.members}
    if not COMPOSE_MODE:
        cache_kv_set("aces_member_map", members)
    return members, a


# ---------------------------------------------------------------------------
# SQLite cache (avoids re-reading ACES models/weapons on every action)
# ---------------------------------------------------------------------------
CACHE_DIR = TOOL_DIR / "library" / "cache"
LEGACY_CACHE_DIR = TOOL_DIR / "cache"
CACHE_DB = CACHE_DIR / "loadout-cache.sqlite"
LIB_DIR = TOOL_DIR / "library"
LIB_WEAPONS_DIR = LIB_DIR / "weapons"
LIB_WEAPON_FILES = LIB_WEAPONS_DIR / "files"
LIB_LOADOUTS_DIR = LIB_DIR / "loadouts"
_CACHE_CONN = None
_CACHE_SIG = None
_TEMPLATE_MISS_CACHE = set()


def _cache_file_sig():
    if _CACHE_SIG_OVERRIDE is not None:
        return _CACHE_SIG_OVERRIDE
    parts = []
    for rel in ("client/aces.vromfs.bin", "client/gui.vromfs.bin"):
        p = GAME / rel
        try:
            st = p.stat()
            parts.append(f"{rel}:{st.st_size}:{st.st_mtime_ns}")
        except Exception:
            parts.append(f"{rel}:missing")
    return "|".join(parts)


def _migrate_legacy_cache():
    """Seed library/cache from a previous portable installation when possible."""
    if CACHE_DIR != TOOL_DIR / "library" / "cache" or CACHE_DB.exists():
        return
    candidates = []
    possibilities = [LEGACY_CACHE_DIR / CACHE_DB.name]
    try:
        possibilities.extend(TOOL_DIR.parent.glob("NuclearLoadoutTool-*/cache/loadout-cache.sqlite"))
        possibilities.extend(TOOL_DIR.parent.glob("NuclearLoadoutTool-*/release/*/cache/loadout-cache.sqlite"))
    except OSError:
        pass
    for path in possibilities:
        try:
            if path.is_file() and path.resolve() != CACHE_DB.resolve():
                candidates.append(path)
        except OSError:
            pass
    if not candidates:
        return
    source = max(candidates, key=lambda p: p.stat().st_mtime)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(source) + suffix)
            if src.is_file():
                shutil.copy2(src, Path(str(CACHE_DB) + suffix))
    except OSError:
        pass


def _cache_open():
    global _CACHE_CONN, _CACHE_SIG
    sig = _cache_file_sig()
    if _CACHE_CONN is not None and _CACHE_SIG == sig:
        return _CACHE_CONN
    if _CACHE_CONN is not None:
        try:
            _CACHE_CONN.close()
        except Exception:
            pass
        _CACHE_CONN = None
    _migrate_legacy_cache()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(CACHE_DB), timeout=60)
    try:
        qc = db.execute("PRAGMA quick_check").fetchone()
    except Exception:
        db.close()
        raise
    if not qc or str(qc[0]).lower() != "ok":
        db.close()
        raise sqlite3.DatabaseError("SQLite cache quick_check failed")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    for table, col in (("meta", "key TEXT PRIMARY KEY, value TEXT"),
                       ("kv", "key TEXT PRIMARY KEY, value TEXT"),
                       ("models", "key TEXT PRIMARY KEY, value TEXT"),
                       ("weapons", "key TEXT PRIMARY KEY, value TEXT"),
                       ("templates", "key TEXT PRIMARY KEY, value TEXT")):
        db.execute(f"CREATE TABLE IF NOT EXISTS {table} ({col})")
    def meta(k):
        r = db.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
        return r[0] if r else None
    schema_ok = meta("schema") == str(CACHE_SCHEMA)
    sig_ok = meta("signature") == sig
    if not schema_ok:
        for tbl in ("kv", "models", "weapons", "templates"):
            db.execute(f"DELETE FROM {tbl}")
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema',?)", (str(CACHE_SCHEMA),))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('signature',?)", (sig,))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('scan_cursor','0')")
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('templates_complete','0')")
        db.commit()
    elif not sig_ok:
        # ACES/GUI can change frequently (WOP patches / queue apply).  Keep the
        # expensive weapon-template table; only archive-specific per-member
        # caches need invalidation.  The user can still force a full rebuild
        # with "清理缓存".
        for tbl in ("kv", "models", "weapons"):
            db.execute(f"DELETE FROM {tbl}")
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('signature',?)", (sig,))
        db.commit()
    try:
        current_ver = client_version()
    except Exception:
        current_ver = ""
    stored_ver = meta("clientVersion")
    if current_ver and stored_ver and stored_ver != current_ver:
        for tbl in ("kv", "models", "weapons", "templates"):
            db.execute(f"DELETE FROM {tbl}")
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('scan_cursor','0')")
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('templates_complete','0')")
    if current_ver and stored_ver != current_ver:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('clientVersion',?)", (current_ver,))
    db.commit()
    _CACHE_CONN = db
    _CACHE_SIG = sig
    return db


def _cache_recover(reason=""):
    """Move a malformed cache DB aside and start fresh; user data is separate."""
    global _CACHE_CONN, _CACHE_SIG
    if _CACHE_CONN is not None:
        try:
            _CACHE_CONN.close()
        except Exception:
            pass
    _CACHE_CONN = None
    _CACHE_SIG = None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    moved = []
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(CACHE_DB) + suffix)
        if not p.exists():
            continue
        dst = p.with_name(p.name + f".corrupt-{stamp}")
        try:
            p.replace(dst)
            moved.append(str(dst))
        except Exception:
            try:
                p.unlink()
                moved.append(str(p))
            except Exception:
                pass
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with (CACHE_DIR / "recovery.log").open("a", encoding="utf-8") as fh:
            fh.write(
                f"{datetime.now().isoformat(timespec='seconds')} cache recovered"
                f" reason={reason or 'malformed'} moved={moved}\n"
            )
    except Exception:
        pass
    return moved


def _cache_connect():
    """Open the cache; auto-recover once if the SQLite image is malformed."""
    global _CACHE_CONN, _CACHE_SIG
    sig = _cache_file_sig()
    if _CACHE_CONN is not None and _CACHE_SIG == sig:
        return _CACHE_CONN
    try:
        return _cache_open()
    except sqlite3.DatabaseError as e:
        _cache_recover(str(e))
        return _cache_open()


def cache_meta_get(key, default=None):
    r = _cache_connect().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def cache_meta_set(key, value):
    db = _cache_connect()
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, str(value)))
    db.commit()


def cache_kv_get(key):
    r = _cache_connect().execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    if not r:
        return None
    try:
        return json.loads(r[0])
    except Exception:
        return None


def cache_kv_set(key, obj):
    db = _cache_connect()
    db.execute("INSERT OR REPLACE INTO kv(key,value) VALUES(?,?)",
               (key, json.dumps(obj, ensure_ascii=False, separators=(",", ":"))))
    db.commit()


def cache_row_get(table, key):
    r = _cache_connect().execute(f"SELECT value FROM {table} WHERE key=?", (key,)).fetchone()
    if not r:
        return None
    try:
        return json.loads(r[0])
    except Exception:
        return None


def cache_row_set(table, key, obj):
    db = _cache_connect()
    db.execute(f"INSERT OR REPLACE INTO {table}(key,value) VALUES(?,?)",
               (key, json.dumps(obj, ensure_ascii=False, separators=(",", ":"))))
    db.commit()


def cache_summary():
    global _CACHE_CONN
    db = _cache_connect()
    def count(tbl):
        return db.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
    size = 0
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(CACHE_DB) + suffix)
        if p.exists():
            size += p.stat().st_size
    return {
        "path": str(CACHE_DB),
        "exists": CACHE_DB.exists(),
        "sizeBytes": size,
        "signature": _CACHE_SIG,
        "schema": CACHE_SCHEMA,
        "targetsCached": cache_kv_get("targets") is not None,
        "weaponsCached": cache_kv_get("weapons") is not None,
        "weapons": count("weapons"),
        "models": count("models"),
        "templates": count("templates"),
        "scanCursor": int(cache_meta_get("scan_cursor", "0") or 0),
        "templatesComplete": cache_meta_get("templates_complete", "0") == "1",
    }


def cache_clear():
    global _CACHE_CONN, _CACHE_SIG
    if _CACHE_CONN is not None:
        try:
            _CACHE_CONN.close()
        except Exception:
            pass
        _CACHE_CONN = None
    _CACHE_SIG = None
    removed = []
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(CACHE_DB) + suffix)
        if p.exists():
            try:
                p.unlink()
                removed.append(str(p))
            except Exception:
                pass
    return {"ok": True, "removed": removed}


def _strip_family_suffix(stem: str) -> str:
    s = (stem or "").lower()
    changed = True
    while changed:
        changed = False
        for suf in ("_default", "_bol_pod", "_wingtip", "_fuse", "_tank", "_left", "_right", "_lm", "_rm", "_air", "_out"):
            if s.endswith(suf):
                s = s[:-len(suf)]
                changed = True
        s2 = re.sub(r"_(i|x\d+|slot\d+|ang\d+|mk\d+|v\d+)$", "", s)
        if s2 != s:
            s = s2
            changed = True
    return s


def _template_match_score(weapon_blk: str, tpl_blk: str) -> int:
    if not weapon_blk or not tpl_blk:
        return 0
    wf = Path(weapon_blk).parent.name
    tf = Path(tpl_blk).parent.name
    if wf.lower() != tf.lower():
        return 0
    ws = _strip_family_suffix(Path(weapon_blk).stem)
    ts = _strip_family_suffix(Path(tpl_blk).stem)
    if not ws or not ts:
        return 0
    if ws == ts:
        return 1000
    if ws.startswith(ts) or ts.startswith(ws):
        return min(len(ws), len(ts))
    # A shared long prefix (e.g. us_aim9l_sidewinder vs ..._i_sidewinder).
    common = 0
    for a, b in zip(ws, ts):
        if a != b:
            break
        common += 1
    return common if common >= 8 else 0


def _cached_template_for(weapon_blk: str):
    db = _cache_connect()
    key = weapon_blk.lower()
    row = db.execute("SELECT value FROM templates WHERE key=?", (key,)).fetchone()
    if row:
        try:
            t = json.loads(row[0])
            t["match"] = "exact"
            return t
        except Exception:
            pass
    folder = Path(weapon_blk).parent.name
    best = None
    best_score = 0
    for k, v in db.execute("SELECT key,value FROM templates WHERE key LIKE ?",
                           (f"gamedata/weapons/{folder}/%",)):
        try:
            t = json.loads(v)
        except Exception:
            continue
        sc = _template_match_score(weapon_blk, t.get("blk", ""))
        if sc > best_score:
            best, best_score = t, sc
    if best is not None:
        best["match"] = "family"
        return best
    return None


def _extract_templates(text: str, unit: str, model: str):
    out = {}
    for idx, sl in slot_blocks(text).items():
        for pname, pb in preset_blocks(sl).items():
            wb = find_block(pb, "Weapon")
            if not wb:
                continue
            blk = re.search(r'"blk":t\s*=\s*"([^"]+)"', wb)
            if not blk:
                continue
            blk_path = blk.group(1)
            folder = None
            for f in WEAPON_LABELS:
                if blk_path.lower().startswith(f"gamedata/weapons/{f}/"):
                    folder = f
                    break
            if folder is None:
                continue
            key = blk_path.lower()
            if key in out:
                continue
            def rg(pattern, default=None):
                m = re.search(pattern, wb)
                return m.group(1) if m else default
            def parse_bool(v):
                return None if v is None else (str(v).lower() == "true")
            trig = rg(r'"trigger":t\s*=\s*"([^"]*)"')
            im = re.search(r'"iconType":t\s*=\s*"([^"]*)"', pb)
            nodes = re.findall(r'"node":t\s*=\s*"([^"]+)"', find_block(pb, "ShowNodes") or "")
            out[key] = {
                "blk": blk_path,
                "blkKey": key,
                "preset": pname,
                "unit": unit,
                "model": model,
                "slot": idx,
                "folder": folder,
                "trigger": trig or infer_trigger(folder, Path(blk_path).stem),
                "iconType": im.group(1) if im else "",
                "bullets": rg(r'"bullets":i\s*=\s*(\d+)'),
                "external": parse_bool(rg(r'"external":b\s*=\s*(true|false)')),
                "separate": parse_bool(rg(r'"separate":b\s*=\s*(true|false)')),
                "machLimit": rg(r'"machLimit":r\s*=\s*([-+0-9.eE]+)'),
                "nodes": nodes,
                "emitter": rg(r'"emitter":t\s*=\s*"([^"]*)"', ""),
                "presetText": pb,
                "weaponText": wb,
            }
    return out


def _model_scan_list():
    cached = cache_kv_get("model_scan_list")
    if cached:
        return cached
    members, _a = aces_member_map()
    items = []
    for low, real in members.items():
        if low.startswith("gamedata/flightmodels/") and low.endswith(".blk") and low.count("/") == 2:
            items.append([Path(real).stem, real])
    prio = {s: i for i, s in enumerate(PRIORITY_MODEL_STEMS)}
    items.sort(key=lambda x: (0, prio[x[0]]) if x[0] in prio else (1, x[0].lower()))
    cache_kv_set("model_scan_list", items)
    return items


def _scan_model_templates(max_models: int = None, target_blk: str = None):
    """Decode models from the cached cursor, storing all WeaponPreset templates."""
    db = _cache_connect()
    models = _model_scan_list()
    cursor = int(cache_meta_get("scan_cursor", "0") or 0)
    end = len(models)
    if max_models is not None:
        end = min(end, cursor + max(0, int(max_models)))
    if cursor >= len(models):
        if cache_meta_get("templates_complete", "0") != "1":
            cache_meta_set("templates_complete", "1")
        return 0
    scanned = 0
    found_target = False
    with open_aces() as (arc, table):
        while cursor < end:
            stem, member = models[cursor]
            cursor += 1
            try:
                text = decode_member(arc, table, member.lower())
            except Exception:
                text = None
            if text:
                tpls = _extract_templates(text, stem, member)
                for key, tpl in tpls.items():
                    db.execute("INSERT OR IGNORE INTO templates(key,value) VALUES(?,?)",
                               (key, json.dumps(tpl, ensure_ascii=False, separators=(",", ":"))))
                    if target_blk and _template_match_score(target_blk, tpl.get("blk", "")) > 0:
                        found_target = True
                scanned += 1
            if found_target:
                break
            if cursor % 20 == 0:
                cache_meta_set("scan_cursor", cursor)
                db.commit()
    cache_meta_set("scan_cursor", cursor)
    if cursor >= len(models):
        cache_meta_set("templates_complete", "1")
    db.commit()
    return scanned


def template_lookup(weapon_blk: str, max_scan: int = 80):
    """Return a source WeaponPreset template for a weapon file.

    Exact match first, then a same-family template, then progressively scan
    models (cached, never re-decoding the same model). Returns None if not found.
    """
    if not weapon_blk:
        return None
    t = _cached_template_for(weapon_blk)
    if t:
        return t
    if cache_meta_get("templates_complete", "0") == "1":
        return None
    cursor = int(cache_meta_get("scan_cursor", "0") or 0)
    miss_key = (weapon_blk.lower(), cursor)
    if miss_key in _TEMPLATE_MISS_CACHE:
        # The same build often asks for the same weapon several times (mount
        # validation, preview, preset construction).  Do not advance the
        # global model cursor for every one of those calls.
        return None
    _scan_model_templates(max_scan, target_blk=weapon_blk)
    t = _cached_template_for(weapon_blk)
    if not t:
        _TEMPLATE_MISS_CACHE.add(
            (weapon_blk.lower(), int(cache_meta_get("scan_cursor", "0") or 0))
        )
    return t


def template_summary(weapon_blk: str, max_scan: int = 80, icon_type: str = ""):
    folder = Path(weapon_blk).parent.name if weapon_blk else ""
    stem = Path(weapon_blk).stem if weapon_blk else ""
    tpl = template_lookup(weapon_blk, max_scan=max_scan)
    if tpl:
        return {
            "source": "template",
            "match": tpl.get("match", "exact"),
            "trigger": tpl.get("trigger") or infer_trigger(folder, stem, icon_type),
            "iconType": tpl.get("iconType", ""),
            "bullets": tpl.get("bullets"),
            "external": tpl.get("external"),
            "separate": tpl.get("separate"),
            "machLimit": tpl.get("machLimit"),
            "nodes": tpl.get("nodes") or [],
            "emitter": tpl.get("emitter") or "",
            "sourceUnit": tpl.get("unit", ""),
            "sourcePreset": tpl.get("preset", ""),
            "sourceBlk": tpl.get("blk", ""),
            "sourceSlot": tpl.get("slot"),
        }
    return {
        "source": "heuristic",
        "match": "none",
        "trigger": infer_trigger(folder, stem, icon_type),
        "iconType": "",
        "bullets": None,
        "external": None,
        "separate": None,
        "machLimit": None,
        "nodes": [],
        "emitter": "",
        "sourceUnit": "",
        "sourcePreset": "",
        "sourceBlk": "",
        "sourceSlot": None,
    }


def build_all_templates(max_models: int = None):
    """Scan remaining models into the template cache."""
    total = 0
    while cache_meta_get("templates_complete", "0") != "1":
        before = int(cache_meta_get("scan_cursor", "0") or 0)
        n = _scan_model_templates(max_models if max_models is not None else 80)
        total += n
        after = int(cache_meta_get("scan_cursor", "0") or 0)
        if after <= before:
            break
    return {"ok": True, "scanned": total, "cache": cache_summary()}


# ---------------------------------------------------------------------------
# Target / weapon catalog
# ---------------------------------------------------------------------------
def model_for_unit(unit: str, members_lower: dict):
    cands = [unit, unit.replace("-", "_"), unit.replace("_", "-")]
    for cand in cands:
        key = f"gamedata/flightmodels/{cand}.blk".lower()
        if key in members_lower:
            return members_lower[key]
    return None


def list_targets():
    cached = cache_kv_get("targets")
    if cached is not None:
        return {"ok": True, "targets": cached, "cached": True}
    members, _a = aces_member_map()
    cat = json.loads((GAME / "data" / "unit-catalog.json").read_text("utf-8"))["units"]
    rows = []
    for unit, info in cat.items():
        if info.get("shopGroup") != "aviation":
            continue
        model = model_for_unit(unit, members)
        if not model:
            continue
        rows.append({
            "unit": unit,
            "name": UNIT_NAMES.get(unit, unit),
            "country": info.get("country", ""),
            "countryName": COUNTRY_NAMES.get(info.get("country", ""), info.get("country", "")),
            "rank": info.get("rank"),
            "br": info.get("battleRating"),
            "model": model,
        })
    rows.sort(key=lambda r: (r["countryName"], r["name"], r["unit"]))
    cache_kv_set("targets", rows)
    return {"ok": True, "targets": rows, "cached": False}


def weapon_members():
    members, _a = aces_member_map()
    out = []
    for folder, label in WEAPON_LABELS.items():
        prefix = f"gamedata/weapons/{folder}/"
        for low, real in members.items():
            if not low.startswith(prefix) or not low.endswith(".blk"):
                continue
            rest = low[len(prefix):]
            if "/" in rest:
                continue
            stem = Path(rest).stem
            out.append({"folder": folder, "label": label, "stem": stem, "member": real,
                        "name": pretty_name(stem)})
    out.sort(key=lambda w: (w["folder"], w["name"].lower()))
    return out


def list_weapons():
    cached = cache_kv_get("weapons")
    if cached is not None:
        counts = {}
        for w in cached:
            counts[w["folder"]] = counts.get(w["folder"], 0) + 1
        return {"ok": True, "weapons": cached, "counts": counts, "cached": True}
    ws = weapon_members()
    counts = {}
    for w in ws:
        counts[w["folder"]] = counts.get(w["folder"], 0) + 1
    cache_kv_set("weapons", ws)
    return {"ok": True, "weapons": ws, "counts": counts, "cached": False}


def parse_weapon_text(text: str, folder: str, stem: str, member: str = ""):
    def rg(pat, default=None):
        m = re.search(pat, text)
        return m.group(1).strip() if m else default

    yld = rg(r'"yield":r\s*=\s*([-+0-9.eE]+)')
    try:
        yld = float(yld) if yld is not None else None
    except Exception:
        yld = None
    mass = rg(r'"mass":r\s*=\s*([-+0-9.eE]+)')
    try:
        mass = float(mass) if mass is not None else None
    except Exception:
        mass = None
    icon = rg(r'"iconType":t\s*=\s*"([^"]+)"')
    mesh = rg(r'"mesh":t\s*=\s*"([^"]+)"')
    radius = None
    timeout = None
    pf = find_block(text, "proximityFuse")
    if pf:
        r = re.search(r'"radius":r\s*=\s*([-+0-9.eE]+)', pf)
        t = re.search(r'"timeOut":r\s*=\s*([-+0-9.eE]+)', pf)
        radius = float(r.group(1)) if r else None
        timeout = float(t.group(1)) if t else None
    is_nuke = bool(icon and "nuke" in icon.lower())
    nuke_yield = yld if is_nuke and yld else 0.0
    dmg = int(default_damage(yld, folder))
    info = {
        "folder": folder,
        "label": WEAPON_LABELS.get(folder, folder),
        "stem": stem,
        "member": member,
        "component": f"{folder}_{stem}",
        "weaponKey": weapon_key(stem),
        "name": pretty_name(stem),
        "yield": yld,
        "nuclear": is_nuke,
        "totalNuclearYield": nuke_yield,
        "mass": mass,
        "iconType": icon,
        "mesh": mesh,
        "radius": radius,
        "timeOut": timeout,
        "weaponDamage": dmg,
        "image": default_image(yld, folder),
        "weaponmask": 8,
    }
    return info


def weapon_info(member: str, with_template: bool = True, max_scan: int = 80,
                refresh_template: bool = False):
    cache_key = member.lower()
    cached = cache_row_get("weapons", cache_key)
    if cached is not None:
        if with_template and (refresh_template or not cached.get("template")):
            cached["template"] = template_summary(
                cached.get("member") or member, max_scan=max_scan,
                icon_type=cached.get("iconType") or "",
            )
            cache_row_set("weapons", cache_key, cached)
        return {"ok": True, "info": cached}
    members, _a = aces_member_map()
    key = member.lower()
    if key not in members:
        return {"ok": False, "error": f"武器文件不存在: {member}"}
    folder = None
    for f in WEAPON_LABELS:
        if key.startswith(f"gamedata/weapons/{f}/"):
            folder = f
            break
    if folder is None:
        return {"ok": False, "error": f"不支持的武器目录: {member}"}
    stem = Path(members[key]).stem
    text = _aces_member_text(key)
    if text is None:
        return {"ok": False, "error": f"无法解码武器: {member}"}
    info = parse_weapon_text(text, folder, stem, member)
    if with_template:
        info["template"] = template_summary(
            member, max_scan=max_scan, icon_type=info.get("iconType") or "",
        )
    cache_row_set("weapons", cache_key, info)
    return {"ok": True, "info": info}


def analyze(unit: str):
    cached = cache_row_get("models", unit)
    if cached is not None:
        cached["cached"] = True
        return cached
    members, _a = aces_member_map()
    model = model_for_unit(unit, members)
    if not model:
        return {"ok": False, "error": f"未找到机型模型: {unit}"}
    text = read_aces_model(unit, model)
    if text is None:
        return {"ok": False, "error": f"模型无法解码: {unit}"}
    slots = slot_blocks(text)
    result = []
    for idx in sorted(slots):
        donors = []
        for pname, pblock in preset_blocks(slots[idx]).items():
            wb = find_block(pblock, "Weapon")
            if not wb:
                continue
            blk = re.search(r'"blk":t\s*=\s*"([^"]+)"', wb)
            trig = re.search(r'"trigger":t\s*=\s*"([^"]+)"', wb)
            emit = re.search(r'"emitter":t\s*=\s*"([^"]+)"', wb)
            if not blk:
                continue
            blk_path = blk.group(1)
            folder = None
            for f in WEAPON_LABELS:
                if blk_path.lower().startswith(f"gamedata/weapons/{f}/"):
                    folder = f
                    break
            if folder is None:
                continue
            nodes = re.findall(r'"node":t\s*=\s*"([^"]+)"', find_block(pblock, "ShowNodes") or "")
            im = re.search(r'"iconType":t\s*=\s*"([^"]+)"', pblock)
            donors.append({
                "preset": pname,
                "blk": blk_path,
                "folder": folder,
                "trigger": trig.group(1) if trig else "",
                "emitter": emit.group(1) if emit else "",
                "nodes": nodes,
                "iconType": im.group(1) if im else "",
            })
        # Prefer a bomb preset for the default donor hint.
        donors.sort(key=lambda d: (0 if d["folder"] == "bombguns" else 1, d["preset"]))
        result.append({"index": idx, "donors": donors})
    data = {"ok": True, "unit": unit, "name": UNIT_NAMES.get(unit, unit), "model": model,
            "slots": result, "cached": False}
    cache_row_set("models", unit, data)
    return data


def whole_presets(unit: str):
    """List model-level whole-aircraft loadouts (``weapon_presets``).

    Strategic bombers such as Tu-4/B-29/B-17G/IL-28 do not expose
    ``WeaponSlots``; their loadouts are whole-aircraft presets whose bombs are
    listed in ``gamedata/flightModels/weaponPresets/<name>.blk``.  This is a
    separate mechanism from per-slot editing.
    """
    members, _a = aces_member_map()
    model_member = model_for_unit(unit, members)
    if not model_member:
        return {"ok": False, "error": f"未找到机型模型: {unit}"}
    text = read_aces_model(unit, model_member)
    if text is None:
        return {"ok": False, "error": f"模型无法解码: {unit}"}
    wp = find_block(text, "weapon_presets")
    if not wp:
        return {"ok": True, "unit": unit, "model": model_member, "presets": []}
    out = []
    for pb in all_blocks(wp, "preset"):
        nm = re.search(r'"name":t\s*=\s*"([^"]+)"', pb)
        if not nm:
            continue
        name = nm.group(1)
        blk_m = re.search(r'"blk":t\s*=\s*"([^"]+)"', pb)
        preset_file = blk_m.group(1) if blk_m else ""
        req_m = re.search(r'"reqModification":t\s*=\s*"([^"]+)"', pb)
        wc = find_block(pb, "weaponConfig") or ""
        wc_icon = ""
        m_icon = re.search(r'"iconType":t\s*=\s*"([^"]+)"', wc)
        if m_icon:
            wc_icon = m_icon.group(1)
        # Weapon types described by the model's weaponConfig.
        cfg = {}
        for wb in all_blocks(wc, "Weapon"):
            bm = re.search(r'"blk":t\s*=\s*"([^"]+)"', wb)
            if not bm:
                continue
            base = bm.group(1)
            im = re.search(r'"iconType":t\s*=\s*"([^"]+)"', wb)
            cfg.setdefault(base, {"iconType": im.group(1) if im else wc_icon})
        # Actual dropped weapons/emitters are in the preset file.
        preset_text = _aces_member_text(preset_file.lower()) or "" if preset_file else ""
        entries = {}
        order = []
        for wb in all_blocks(preset_text, "Weapon"):
            bm = re.search(r'"blk":t\s*=\s*"([^"]+)"', wb)
            if not bm:
                continue
            base = bm.group(1)
            if base not in entries:
                folder = ""
                for f in WEAPON_LABELS:
                    if base.lower().startswith(f"gamedata/weapons/{f}/"):
                        folder = f
                        break
                stem = Path(base).stem
                tm = re.search(r'"trigger":t\s*=\s*"([^"]+)"', wb)
                em = re.search(r'"emitter":t\s*=\s*"([^"]+)"', wb)
                entries[base] = {
                    "baseWeapon": base,
                    "folder": folder,
                    "stem": stem,
                    "name": pretty_name(stem),
                    "count": 0,
                    "trigger": tm.group(1) if tm else "",
                    "emitters": [],
                    "iconType": (cfg.get(base) or {}).get("iconType") or "",
                    "inWeaponConfig": base in cfg,
                    "inPresetFile": True,
                    "replaceable": True,
                }
                order.append(base)
            entries[base]["count"] += 1
            em = re.search(r'"emitter":t\s*=\s*"([^"]+)"', wb)
            if em and em.group(1) not in entries[base]["emitters"]:
                entries[base]["emitters"].append(em.group(1))
        # weaponConfig entries not present in the preset file (e.g. default row).
        for base, meta in cfg.items():
            if base in entries:
                continue
            folder = ""
            for f in WEAPON_LABELS:
                if base.lower().startswith(f"gamedata/weapons/{f}/"):
                    folder = f
                    break
            stem = Path(base).stem
            entries[base] = {
                "baseWeapon": base, "folder": folder, "stem": stem,
                "name": pretty_name(stem), "count": 1,
                "trigger": "", "emitters": [], "iconType": meta.get("iconType") or wc_icon,
                "inWeaponConfig": True, "inPresetFile": False,
                "replaceable": False,
            }
            order.append(base)
        weapons = [entries[b] for b in order]
        out.append({
            "name": name,
            "label": pretty_name(name),
            "presetFile": preset_file,
            "presetFileExists": bool(preset_text),
            "reqModification": req_m.group(1) if req_m else "",
            "iconType": wc_icon,
            "weapons": weapons,
            "totalCount": sum(w["count"] for w in weapons),
        })
    return {"ok": True, "unit": unit, "model": model_member, "presets": out}


# ---------------------------------------------------------------------------
# Plan / build
# ---------------------------------------------------------------------------
def choose_donor(slot_info: dict, weapon_folder: str, weapon_stem: str = "", requested: str = ""):
    donors = slot_info.get("donors", [])
    if requested:
        for d in donors:
            if d["preset"] == requested:
                return d, None
        raise ValueError(f"挂点 {slot_info['index']} 没有预设 {requested}")
    same = [d for d in donors if d["folder"] == weapon_folder]
    if same:
        def norm(v):
            return re.sub(r"[^a-z0-9]", "", str(v).lower())
        wn = norm(weapon_key(weapon_stem)) if weapon_stem else ""
        short = norm(weapon_key(weapon_stem).split("_")[0]) if weapon_stem else ""
        ranked = []
        for d in same:
            dn = norm(d["preset"])
            bn = norm(Path(d["blk"]).stem)
            score = 50
            if short and (short in dn or short in bn):
                score = 0
            elif wn and (wn in dn or wn in bn):
                score = 0
            elif weapon_folder == "bombguns" and d["preset"] in ("us_mk84", "us_mk84_air", "us_mk82", "us_mk83", "us_mk82_snakeye"):
                score = 5
            elif weapon_folder == "rocketguns" and d["preset"] in ("aim_9m", "aim_9l", "aim_120a", "agm_65d"):
                score = 5
            ranked.append((score, d["preset"], d))
        ranked.sort(key=lambda x: (x[0], x[1]))
        return ranked[0][2], None
    # Allow a compatible-ish donor, but report warning.
    for pref in ("us_mk84", "us_mk84_air", "us_mk82", "aim_9m", "aim_9l"):
        for d in donors:
            if d["preset"] == pref:
                return d, f"挂点 {slot_info['index']} 没有 {WEAPON_LABELS.get(weapon_folder, weapon_folder)} 类挂点，借用 {d['preset']} 的节点"
    if donors:
        return donors[0], f"挂点 {slot_info['index']} 没有同类挂点，借用 {donors[0]['preset']} 的节点"
    return None, f"挂点 {slot_info['index']} 没有可借用的预设，将使用武器模板的节点/发射器（目标机型可能不存在这些节点）"


def replace_first_regex(text: str, pattern: str, value: str) -> str:
    m = re.search(pattern, text)
    if not m:
        raise ValueError(f"武器文件缺少可修改字段: {pattern}")
    return text[:m.start(1)] + value + text[m.end(1):]


NUCLEAR_CONVERSION_FOLDERS = ("bombguns", "rocketguns")

# Value-catalog registry.  Add one entry here to make another BLK field
# searchable/selectable in the GUI catalog; then rebuild field-catalog.json
# (field-catalog refresh) and optionally add defaultFavorites.
VALUE_CATALOG_SPECS = [
    {
        "id": "yield", "label": "武器当量 (kt)", "keys": ["yield"], "kind": "numeric",
        "paths": ["rocket.yield", "bomb.yield"],
        "mergePaths": True,
        "defaultFavorites": ["rocket.yield", "bomb.yield"],
    },
    {
        "id": "explosiveType", "label": "炸药类型", "keys": ["explosiveType"], "kind": "text",
        "paths": ["rocket.explosiveType", "bomb.explosiveType", "bullet.explosiveType", "torpedo.explosiveType"],
        "defaultFavorites": ["rocket.explosiveType", "bomb.explosiveType"],
    },
    {
        "id": "explosiveMass", "label": "炸药装药量 (kg)", "keys": ["explosiveMass"], "kind": "numeric",
        "paths": ["rocket.explosiveMass", "bomb.explosiveMass", "bullet.explosiveMass", "torpedo.explosiveMass"],
        "defaultFavorites": ["rocket.explosiveMass", "bomb.explosiveMass"],
    },
    {
        "id": "guidanceType", "label": "引导方式", "keys": ["guidanceType"], "kind": "text",
        "paths": ["rocket.guidanceType", "bomb.guidanceType", "bullet.guidanceType", "torpedo.guidanceType"],
        "defaultFavorites": ["rocket.guidanceType"],
    },
    {
        "id": "explosionEffect", "label": "爆炸效果", "keys": ["explosionEffect"], "kind": "text",
        "paths": ["rocket.explosionEffect", "bomb.explosionEffect", "bullet.explosionEffect", "torpedo.explosionEffect"],
        "mergePaths": True,
        "defaultFavorites": ["rocket.explosionEffect", "bomb.explosionEffect"],
    },
    {
        "id": "groundCollisionEffect", "label": "地面爆炸/碰撞效果",
        "keys": ["groundCollisionEffect"], "kind": "text",
        "paths": ["rocket.groundCollisionEffect", "bomb.groundCollisionEffect", "bullet.groundCollisionEffect", "torpedo.groundCollisionEffect"],
        "defaultFavorites": ["rocket.groundCollisionEffect", "bomb.groundCollisionEffect"],
    },
    {
        "id": "waterCollisionEffect", "label": "水面爆炸/碰撞效果",
        "keys": ["waterCollisionEffect"], "kind": "text",
        "paths": ["rocket.waterCollisionEffect", "bomb.waterCollisionEffect", "bullet.waterCollisionEffect", "torpedo.waterCollisionEffect"],
        "defaultFavorites": ["rocket.waterCollisionEffect", "bomb.waterCollisionEffect"],
    },
]


def nuclear_icon_for(yield_kt: float) -> str:
    if yield_kt <= 10:
        return "bombs_large_nuke"
    if yield_kt <= 100:
        return "bombs_heavy_middle_nuke"
    return "bombs_heavy_nuke"


def nuclear_radius_for(yield_kt: float) -> float:
    if yield_kt <= 10:
        return 20.0
    if yield_kt <= 100:
        return 45.0
    if yield_kt <= 500:
        return 80.0
    return 125.0


def _set_block_scalar_field(block: str, key: str, line: str) -> str:
    pat = re.compile(r'(?m)^([ \t]*)"' + re.escape(key) + r'"[ \t]*:[^\n]*$')
    if pat.search(block):
        return pat.sub(lambda m: m.group(1) + line, block, count=1)
    m = re.search(r'(?m)^([ \t]*)"', block)
    indent = m.group(1) if m else "  "
    idx = block.rfind("}")
    if idx < 0:
        raise ValueError("弹体块缺少结束括号")
    head = block[:idx].rstrip()
    return head + "\n" + indent + line + "\n" + block[idx:]


def _remove_block_fields(block: str, keys) -> str:
    for key in keys:
        block = re.sub(
            r'(?m)^[ \t]*"' + re.escape(key) + r'"[ \t]*:[^\n]*\n?', "", block
        )
    return block


_NUCLEAR_HIT_FIELDS = (
    ("hitPowerMult", '"hitPowerMult":r = 1'),
    ("nearHitPower", '"nearHitPower":p2 = 1, 50'),
    ("midHitPower", '"midHitPower":p2 = 0.9, 400'),
    ("farHitPower", '"farHitPower":p2 = 0.1, 1000'),
    ("endHitPower", '"endHitPower":p2 = 0.01, 1500'),
    ("relativeVelHitShift", '"relativeVelHitShift":p2 = 300, 1000'),
    ("nearArmorPower", '"nearArmorPower":p2 = 50, 50'),
    ("midArmorPower", '"midArmorPower":p2 = 50, 400'),
    ("farArmorPower", '"farArmorPower":p2 = 50, 700'),
    ("relativeVelArmorShift", '"relativeVelArmorShift":p2 = 200, 1000'),
)


def _convert_to_nuclear_warhead(text: str, folder: str, variant: dict, yield_kt: float) -> tuple[str, str]:
    """Add nuclear warhead fields to a conventional bomb/rocket BLK.

    Nuclear bombs in the game carry ``yield`` (no explosiveType/explosiveMass),
    nuclear icon, pressureDamage and nuclear hitPower fields.  We mirror that
    structure in the existing ``bomb``/``rocket`` block while keeping flight,
    guidance and mass untouched.
    """
    if folder not in NUCLEAR_CONVERSION_FOLDERS:
        raise ValueError("仅支持炸弹/制导炸弹（bombguns）与火箭弹/空空/空地导弹（rocketguns）转换为核战斗部")
    parent_key = "bomb" if folder == "bombguns" else "rocket"
    old_parent = find_block(text, parent_key)
    if not old_parent:
        raise ValueError(f"武器缺少 {parent_key} 弹体块，不能转换核战斗部")
    parent = _set_block_scalar_field(old_parent, "yield", f'"yield":r = {yield_kt:g}')
    parent = _remove_block_fields(parent, ["explosiveType", "explosiveMass", "explosionEffect"])
    # Official nuclear bombs all use the he_bomb projectile type.  Use the
    # same type for converted missiles/rockets so the engine enters the
    # nuclear blast path; flight/guidance stays in the rocket block.
    parent = _set_block_scalar_field(parent, "bulletType", '"bulletType":t = "he_bomb"')
    for key, line in _NUCLEAR_HIT_FIELDS:
        parent = _set_block_scalar_field(parent, key, line)
    icon = nuclear_icon_for(yield_kt)
    parent = _set_block_scalar_field(parent, "iconType", f'"iconType":t = "{icon}"')
    if not find_block(parent, "pressureDamage"):
        parent = insert_children(
            parent,
            ['"pressureDamage" {\n  "damageType":t = "pressure"\n}'],
            "mass",
        )
    if folder == "bombguns":
        parent = _set_block_scalar_field(parent, "hasProximityFuse", '"hasProximityFuse":b = true')
        if not find_block(parent, "proximityFuse"):
            radius = variant.get("radius")
            radius = float(radius) if radius not in (None, "") else nuclear_radius_for(yield_kt)
            timeout = variant.get("timeOut")
            timeout = float(timeout) if timeout not in (None, "") else (20.0 if yield_kt > 500 else 10.0)
            parent = insert_children(
                parent,
                [
                    '"proximityFuse" {\n'
                    f'  "timeOut":r = {timeout:g}\n'
                    f'  "radius":r = {radius:g}\n'
                    '  "detectAirUnits":b = false\n'
                    '  "detectGroundUnits":b = false\n'
                    '  "detectGround":b = true\n'
                    '}'
                ],
                "mass",
            )
    text = replace_once(text, old_parent, parent)
    return text, icon


_BLK_EDITOR_TYPES = ("r", "i", "b", "t", "p2", "p3", "p4")


def _blk_strip_comment(line: str) -> str:
    out = []
    in_string = False
    escaped = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _blk_display_value(ftype: str, raw: str) -> str:
    raw = str(raw).strip()
    if ftype == "t":
        try:
            value = json.loads(raw)
            return str(value)
        except Exception:
            return raw.strip('"')
    return raw


def validate_blk_field_value(ftype: str, value) -> str:
    """Validate one BLK scalar value and return its normalized text form."""
    ftype = str(ftype or "").strip()
    val = str(value if value is not None else "").strip()
    if ftype == "t":
        return val
    if ftype == "b":
        low = val.lower()
        if low in ("1", "true", "yes", "y", "on"):
            return "true"
        if low in ("0", "false", "no", "n", "off"):
            return "false"
        raise ValueError("布尔值只能是 true 或 false")
    if ftype == "i":
        try:
            int(val, 0)
        except Exception:
            raise ValueError("整数字段值无效")
        return val
    if ftype == "r":
        try:
            float(val)
        except Exception:
            raise ValueError("浮点字段值无效")
        return val
    if ftype in ("p2", "p3", "p4"):
        count = int(ftype[1])
        parts = [p.strip() for p in val.split(",")]
        if len(parts) != count:
            raise ValueError(f"{ftype} 字段需要 {count} 个数值，用逗号分隔")
        try:
            for p in parts:
                float(p)
        except Exception:
            raise ValueError(f"{ftype} 字段包含无效数值")
        return ", ".join(parts)
    raise ValueError(f"不支持的字段类型: {ftype}")


def _blk_format_value(ftype: str, value) -> str:
    if ftype == "t":
        return json.dumps(validate_blk_field_value(ftype, value), ensure_ascii=False)
    return validate_blk_field_value(ftype, value)


def parse_blk_fields(text: str) -> dict:
    """Parse a text BLK into scalar fields + block spans (for the field editor)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    stack = []
    blocks = []
    raw_fields = []
    for idx, line in enumerate(lines):
        clean = _blk_strip_comment(line)
        stripped = clean.strip()
        if not stripped:
            continue
        m_block = re.match(r'^"([^"]+)"\s*\{\s*$', stripped) or re.match(r'^([A-Za-z0-9_]+)\s*\{\s*$', stripped)
        if m_block:
            indent = clean[:len(clean) - len(clean.lstrip())]
            stack.append({"key": m_block.group(1), "start": idx, "indent": indent})
            continue
        if stripped == "}":
            if stack:
                b = stack.pop()
                path = tuple(x["key"] for x in stack) + (b["key"],)
                blocks.append({
                    "path": path, "start": b["start"], "end": idx, "indent": b["indent"],
                })
            continue
        m = re.match(r'^"([^"]+)"\s*:\s*([A-Za-z0-9_]+)\s*=\s*(.*)$', stripped)
        if m:
            block_path = tuple(x["key"] for x in stack)
            indent = clean[:len(clean) - len(clean.lstrip())]
            raw_fields.append({
                "block_path": block_path,
                "key": m.group(1),
                "type": m.group(2),
                "value": _blk_display_value(m.group(2), m.group(3)),
                "raw": m.group(3).strip(),
                "line": idx,
                "indent": indent,
            })
    counts = {}
    for f in raw_fields:
        base = (f["block_path"], f["key"])
        occ = counts.get(base, 0)
        counts[base] = occ + 1
        f["occ"] = occ
        f["path"] = f["block_path"] + (f["key"],)
        f["ident"] = ".".join(f["path"]) + (f"#{occ + 1}" if occ else "")
        f["block"] = ".".join(f["block_path"])
    return {"lines": lines, "fields": raw_fields, "blocks": blocks}


def _blk_ident_parts(ident: str) -> tuple[tuple[str, ...], str]:
    ident = str(ident or "").strip()
    if not ident:
        raise ValueError("缺少字段路径")
    base = ident.split("#", 1)[0]
    parts = tuple(p for p in base.split(".") if p)
    if not parts:
        raise ValueError("字段路径无效")
    return parts[:-1], parts[-1]


def _blk_child_indent(block_path: tuple[str, ...], doc: dict) -> str:
    for f in doc["fields"]:
        if f["block_path"] == block_path:
            return f["indent"]
    for b in doc["blocks"]:
        if b["path"] == block_path:
            return b["indent"] + "  "
    return ""


def apply_field_edits(text: str, edits: dict) -> str:
    """Apply fieldEdits (set/delete by BLK path) after normal variant edits."""
    if not edits:
        return text
    if not isinstance(edits, dict):
        raise ValueError("字段编辑数据无效")
    current = text.replace("\r\n", "\n").replace("\r", "\n")
    for ident, edit in edits.items():
        if not isinstance(edit, dict):
            raise ValueError(f"字段编辑数据无效: {ident}")
        action = str(edit.get("action") or "set").lower()
        doc = parse_blk_fields(current)
        field = next((f for f in doc["fields"] if f["ident"] == ident), None)
        lines = doc["lines"]
        if action == "delete":
            if field is not None:
                del lines[field["line"]]
                current = "\n".join(lines)
            continue
        if action != "set":
            raise ValueError(f"未知字段编辑动作: {action}")
        block_path, key = _blk_ident_parts(ident)
        ftype = str(edit.get("type") or (field["type"] if field else "r")).strip()
        if ftype not in _BLK_EDITOR_TYPES and field is None:
            raise ValueError(f"不支持的字段类型: {ftype}")
        value = edit.get("value", "")
        if field is not None:
            line = field["indent"] + f'"{key}":{ftype} = {_blk_format_value(ftype, value)}'
            lines[field["line"]] = line
            current = "\n".join(lines)
            continue
        # Add a new field: keep it inside an existing block (or at the root).
        if any(f["block_path"] == block_path and f["key"] == key for f in doc["fields"]):
            raise ValueError(f"字段已存在: {ident}")
        if block_path:
            block = next((b for b in doc["blocks"] if b["path"] == block_path), None)
            if block is None:
                raise ValueError(f"父块不存在: {'.'.join(block_path)}")
            insert_at = block["end"]
            indent = _blk_child_indent(block_path, doc) or (block["indent"] + "  ")
        else:
            insert_at = len(lines) - 1 if lines and lines[-1] == "" else len(lines)
            indent = ""
        lines.insert(insert_at, indent + f'"{key}":{ftype} = {_blk_format_value(ftype, value)}')
        current = "\n".join(lines)
    return current


def _field_catalog_path() -> Path:
    return Path(NUCLEAR_HOME or TOOL_DIR) / "field-catalog.json"


def _field_catalog_signature() -> str:
    try:
        p = GAME / "client" / "aces.vromfs.bin"
        st = p.stat()
        return f"{st.st_size}:{st.st_mtime_ns}"
    except Exception:
        return "unknown"


def _field_catalog_spec_hash() -> str:
    raw = json.dumps(VALUE_CATALOG_SPECS, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_CATALOG_BLOCKS = ("rocket", "bomb", "bullet", "torpedo", "payload", "shell", "gun", "missile")


def _catalog_canonical_path(path: str) -> str:
    """Collapse per-weapon/nested paths to a stable field domain.

    e.g. ``37mm_xxx.bullet.explosiveType`` -> ``bullet.explosiveType``;
    ``rocket.strikingPart.explosiveMass`` -> ``rocket.explosiveMass``.
    """
    parts = [p for p in str(path or "").split(".") if p]
    if not parts:
        return ""
    key = parts[-1]
    for part in reversed(parts[:-1]):
        if part in _CATALOG_BLOCKS:
            return f"{part}.{key}"
    return key


def build_field_catalog():
    """Scan all weapon BLKs for the configured catalog fields (slow: cache it)."""
    target = {}
    for spec in VALUE_CATALOG_SPECS:
        for key in spec.get("keys") or []:
            target[str(key)] = spec
    members, _ = aces_member_map()
    counts = {}
    examples = {}
    started = time.time()
    with open_aces() as (arc, table):
        for low, real in members.items():
            if not low.startswith("gamedata/weapons/") or not low.endswith(".blk"):
                continue
            try:
                text = decode_member(arc, table, low)
            except Exception:
                continue
            if not text:
                continue
            doc = parse_blk_fields(text)
            stem = Path(real).stem
            for f in doc["fields"]:
                spec = target.get(f["key"])
                if spec is None:
                    continue
                path = _catalog_canonical_path(".".join(f["path"]))
                value = str(f["value"])
                counts.setdefault(path, {})
                counts[path][value] = counts[path].get(value, 0) + 1
                ex = examples.setdefault(path, {}).setdefault(value, [])
                if stem not in ex and len(ex) < 3:
                    ex.append(stem)
    fields = {}
    for path, counter in counts.items():
        kind = target.get(path.split(".")[-1], {}).get("kind", "text")
        values = []
        for value, count in counter.items():
            values.append({
                "value": value, "count": count,
                "examples": sorted(examples.get(path, {}).get(value, [])),
            })
        if kind == "numeric":
            def num_key(item):
                try:
                    return (0, float(item["value"]), item["value"])
                except Exception:
                    return (1, 0.0, item["value"])
            values.sort(key=num_key)
        else:
            values.sort(key=lambda item: item["value"].lower())
        fields[path] = {"kind": kind, "values": values}
    return {
        "schema": 1,
        "generatedAt": _now_iso(),
        "signature": _field_catalog_signature(),
        "specHash": _field_catalog_spec_hash(),
        "elapsedSeconds": round(time.time() - started, 1),
        "specs": VALUE_CATALOG_SPECS,
        "fields": fields,
    }


def field_catalog(force: bool = False):
    """Return the cached weapon field-value catalog; rebuild only when asked."""
    path = _field_catalog_path()
    spec_hash = _field_catalog_spec_hash()
    cached = None
    if path.is_file():
        try:
            cached = json.loads(path.read_text("utf-8"))
        except Exception:
            cached = None
    if cached and not force and cached.get("specHash") == spec_hash:
        cached["stale"] = cached.get("signature") != _field_catalog_signature()
        cached["cached"] = True
        cached["ok"] = True
        return cached
    data = build_field_catalog()
    try:
        _atomic_write_json(path, data)
    except Exception:
        pass
    data["stale"] = False
    data["cached"] = False
    data["ok"] = True
    return data


def apply_variant(base_text: str, folder: str, variant: dict):
    """Clone a weapon BLK and apply data edits. Returns (new_text, applied)."""
    text = base_text
    applied = {}
    conversion = bool(variant.get("nuclearConversion"))
    conversion_icon = ""
    if conversion:
        if variant.get("yield") in (None, ""):
            raise ValueError("转换为核战斗部时必须填写当量")
        yv = float(variant["yield"])
        if yv <= 0:
            raise ValueError("核当量必须大于 0")
        text, conversion_icon = _convert_to_nuclear_warhead(text, folder, variant, yv)
        applied["nuclearConversion"] = True
        applied["yield"] = yv
        variant = dict(variant)
        # Conversion writes a safe nuclear default into the BLK, but an
        # explicitly selected icon (for example a glide-bomb icon) must win.
        if not variant.get("iconType"):
            variant["iconType"] = conversion_icon
    if variant.get("yield") not in (None, ""):
        val = float(variant["yield"])
        if not re.search(r'"yield":r\s*=\s*[-+0-9.eE]+', text):
            raise ValueError("该武器没有 yield 字段，不能修改当量")
        text = replace_first_regex(text, r'"yield":r\s*=\s*([-+0-9.eE]+)', f"{val:g}")
        applied["yield"] = val
    if variant.get("mass") not in (None, ""):
        val = float(variant["mass"])
        if not re.search(r'"mass":r\s*=\s*[-+0-9.eE]+', text):
            raise ValueError("该武器没有 mass 字段，不能修改质量")
        text = replace_first_regex(text, r'"mass":r\s*=\s*([-+0-9.eE]+)', f"{val:g}")
        applied["mass"] = val
    pf = find_block(text, "proximityFuse")
    radius_set = variant.get("radius") not in (None, "")
    timeout_set = variant.get("timeOut") not in (None, "")
    if (radius_set or timeout_set) and not pf:
        raise ValueError("该武器没有 proximityFuse 块，不能修改近炸半径/引信时间")
    if pf and radius_set:
        val = float(variant["radius"])
        if not re.search(r'"radius":r\s*=\s*[-+0-9.eE]+', pf):
            raise ValueError("proximityFuse 没有 radius 字段")
        new_pf = replace_first_regex(pf, r'"radius":r\s*=\s*([-+0-9.eE]+)', f"{val:g}")
        text = replace_once(text, pf, new_pf)
        applied["radius"] = val
    if timeout_set:
        # Re-read after the radius edit: the first replacement changed the
        # block, so the old string is no longer present in ``text``.
        pf = find_block(text, "proximityFuse")
        if not pf:
            raise ValueError("该武器没有 proximityFuse 块，不能修改近炸半径/引信时间")
        val = float(variant["timeOut"])
        if not re.search(r'"timeOut":r\s*=\s*[-+0-9.eE]+', pf):
            raise ValueError("proximityFuse 没有 timeOut 字段")
        new_pf = replace_first_regex(pf, r'"timeOut":r\s*=\s*([-+0-9.eE]+)', f"{val:g}")
        text = replace_once(text, pf, new_pf)
        applied["timeOut"] = val
    if variant.get("iconType"):
        if re.search(r'"iconType":t\s*=\s*"[^"]*"', text):
            text = replace_first_regex(text, r'"iconType":t\s*=\s*"([^"]*)"', str(variant["iconType"]))
            applied["iconType"] = variant["iconType"]
        else:
            raise ValueError("该武器没有 iconType 字段")
    if variant.get("mesh"):
        if re.search(r'"mesh":t\s*=\s*"[^"]*"', text):
            text = replace_first_regex(text, r'"mesh":t\s*=\s*"([^"]*)"', str(variant["mesh"]))
            applied["mesh"] = variant["mesh"]
    if variant.get("fieldEdits"):
        text = apply_field_edits(text, variant["fieldEdits"])
        applied["fieldEdits"] = len(variant["fieldEdits"])
    return text, applied


def _as_bool(value, default=None):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "y", "on", "是"):
        return True
    if s in ("0", "false", "no", "n", "off", "否"):
        return False
    return default


def _parse_nodes(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [x for x in re.split(r"[\s,;]+", str(value).strip()) if x]


def normalize_whole_plan(spec: dict):
    """Normalize a whole-aircraft (weapon_presets) loadout edit."""
    unit = str(spec.get("unit") or "").strip()
    if not unit:
        raise ValueError("未选择机型")
    whole = spec.get("whole") or {}
    whole_mode = str(whole.get("mode") or "overwrite").strip().lower()
    is_new = whole_mode == "new"
    preset_name = str(whole.get("preset") or "").strip()
    base_name = str(whole.get("basePreset") or ("" if is_new else preset_name)).strip()
    if is_new:
        if not preset_name:
            raise ValueError("新建整机挂载缺少新预设名")
        preset_name = sanitize(preset_name, "preset")
        if not base_name:
            raise ValueError("新建整机挂载缺少基准整机预设")
    elif not preset_name:
        raise ValueError("整机挂载缺少预设名")
    members, _a = aces_member_map()
    model_member = model_for_unit(unit, members)
    if not model_member:
        raise ValueError(f"机型没有可用模型: {unit}")
    W = whole_presets(unit)
    if not W.get("ok"):
        raise ValueError(W.get("error", "整机挂载分析失败"))
    preset = next((p for p in (W.get("presets") or []) if p.get("name") == base_name), None)
    if not preset:
        raise ValueError(f"机型 {unit} 没有整机预设: {base_name}")
    preset_file = preset.get("presetFile") or ""
    preset_text = _aces_member_text(preset_file.lower()) if preset_file else None
    if not preset_text:
        raise ValueError(f"整机预设文件无法读取: {preset_file}")
    if is_new:
        target_preset_file = f"gamedata/flightModels/weaponPresets/{preset_name}.blk"
        if preset_name.lower() in {str(p.get("name") or "").lower() for p in (W.get("presets") or [])}:
            raise ValueError(f"机型 {unit} 已存在整机预设: {preset_name}；请换一个名称")
        if target_preset_file.lower() in members:
            raise ValueError(f"整机预设文件已存在: {target_preset_file}；请换一个名称")
    else:
        target_preset_file = preset_file
    replacements_raw = whole.get("replacements")
    if not isinstance(replacements_raw, list) or not replacements_raw:
        raise ValueError("整机挂载至少需要一个武器替换项")
    opts = spec.get("_options") or {}
    strip_req = bool(opts.get("stripReqModification", True))
    variant_files = {}
    planned = []
    warnings = []
    target_by_blk = {w["baseWeapon"]: w for w in (preset.get("weapons") or [])}
    seen_targets = set()
    for idx, raw in enumerate(replacements_raw):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {idx + 1} 个整机替换项无效")
        target = str(raw.get("targetWeapon") or raw.get("target") or "").strip()
        if not target:
            raise ValueError(f"第 {idx + 1} 个整机替换项未选择目标武器")
        if target in seen_targets:
            raise ValueError(f"整机预设中的武器被重复替换: {Path(target).name}")
        seen_targets.add(target)
        tmeta = target_by_blk.get(target)
        if not tmeta or not tmeta.get("replaceable"):
            raise ValueError(f"整机预设文件里没有该武器: {Path(target).name}")
        chosen = str(raw.get("weapon") or raw.get("baseWeapon") or "").strip()
        if not chosen:
            raise ValueError(f"第 {idx + 1} 个整机替换项未选择替换武器")
        variant = raw.get("variant") or {}
        resolved = resolve_mount_weapon({
            "baseWeapon": chosen,
            "variant": variant,
            "name": raw.get("name") or raw.get("label") or "",
        })
        variant_member = resolved["variantMember"] or chosen
        if resolved["variantEnabled"]:
            vpath = resolved["variantMember"]
            vtext = resolved["variantText"]
            if vpath in variant_files:
                raise ValueError(f"多个替换项使用了同名变体: {Path(vpath).name}")
            if vpath.lower() in members:
                ex = _aces_member_text(vpath.lower())
                if ex is None or ex.strip() != vtext.strip():
                    raise ValueError(f"变体武器已存在且内容不同: {vpath}；请改名或先回滚")
            else:
                variant_files[vpath] = vtext
        use_info = resolved["info"]
        count = int(tmeta.get("count") or 1)
        if not 1 <= count <= 200:
            raise ValueError("整机预设武器数量超出范围")
        variant_label = str((variant or {}).get("label") or "").strip()
        label = str(raw.get("label") or variant_label or resolved.get("name") or use_info.get("name") or "").strip()
        preset_icon = str((variant or {}).get("iconType") or "").strip() or use_info.get("iconType") or tmeta.get("iconType") or ""
        stats = {
            "weaponDamage": int(use_info.get("weaponDamage") or 0),
            "totalNuclearYield": float(use_info.get("totalNuclearYield") or 0.0),
            "totalBombRocketMass": float(use_info.get("mass") or 0.0),
            "totalBombCount": count,
            "image": use_info.get("image") or default_image(use_info.get("yield"), resolved["folder"]),
            "iconType": preset_icon,
            "weaponmask": int(use_info.get("weaponmask") or 8),
        }
        planned.append({
            "targetWeapon": target,
            "weapon": variant_member,
            "baseWeapon": chosen,
            "folder": resolved["folder"],
            "count": count,
            "label": label,
            "variant": resolved["variantEnabled"],
            "variantMember": variant_member,
            "variantLabel": variant_label,
            "info": use_info,
            "stats": stats,
            "component": resolved["component"],
            "trigger": tmeta.get("trigger") or "",
            "emitters": list(tmeta.get("emitters") or []),
            "presetIcon": preset_icon,
            "libraryId": str(raw.get("libraryId") or ""),
        })
    if is_new:
        if strip_req and preset.get("reqModification"):
            warnings.append(f"新预设将不保留基准预设 {base_name} 的解锁要求 {preset['reqModification']}")
        warnings.append(f"将新建整机预设 {preset_name}（基于 {base_name}）；原预设 {base_name} 保留不变")
        warnings.append("新预设保留基准预设的武器数量、发射器/挂点结构")
    else:
        if strip_req and preset.get("reqModification"):
            warnings.append(f"将移除预设 {preset_name} 的解锁要求 {preset['reqModification']}")
        warnings.append(f"将覆盖整机预设 {preset_name} 的原有武器；游戏内仍使用原预设名")
    total_damage = sum(p["stats"]["weaponDamage"] * p["count"] for p in planned)
    total_yield = sum(p["stats"]["totalNuclearYield"] * p["count"] for p in planned)
    total_mass = sum(p["stats"]["totalBombRocketMass"] * p["count"] for p in planned)
    total_count = sum(p["count"] for p in planned)
    row = preset_name
    label = str(spec.get("label") or "").strip()
    if not label:
        label = " + ".join(p["label"] for p in planned if p["label"]) or preset.get("label") or preset_name
    row_image = planned[0]["stats"]["image"]
    # Entitlement: existing preset row; clear modification gate when requested.
    ent_path = GAME / "data" / "weapon-entitlements.json"
    ent = json.loads(ent_path.read_text("utf-8"))
    units = ent.setdefault("units", {})
    ur = units.setdefault(unit, {"moveType": "air", "presets": {}, "slots": {}})
    ur.setdefault("presets", {})
    ur.setdefault("slots", {})
    if is_new:
        if preset_name in ur["presets"] or any(str(k).lower() == preset_name.lower() for k in ur["presets"]):
            raise ValueError(f"entitlement 已存在整机预设: {preset_name}；请换一个名称")
        if strip_req:
            ur["presets"][preset_name] = []
        else:
            ur["presets"][preset_name] = list(ur["presets"].get(base_name) or [])
        existing_entitlement_row = False
    else:
        existing_entitlement_row = row in ur["presets"]
        if strip_req:
            ur["presets"][preset_name] = []
    ent_text = json.dumps(ent, ensure_ascii=False, separators=(",", ":"))
    return {
        "ok": True, "mode": "whole",
        "unit": unit, "unitName": UNIT_NAMES.get(unit, unit),
        "wholeMode": "new" if is_new else "overwrite",
        "basePreset": base_name if is_new else "",
        "preset": preset_name, "presetFile": target_preset_file,
        "row": row, "label": label, "rowImage": row_image,
        "mounts": [],
        "whole": {
            "mode": "new" if is_new else "overwrite",
            "preset": preset_name, "presetFile": target_preset_file,
            "basePreset": base_name, "basePresetFile": preset_file,
            "replacements": planned,
        },
        "replacements": planned,
        "totals": {
            "weaponDamage": total_damage,
            "totalNuclearYield": total_yield,
            "totalBombRocketMass": total_mass,
            "totalBombCount": total_count,
        },
        "warnings": warnings,
        "entitlement": {"preset": preset_name, "slots": {}},
        "variantFiles": sorted(variant_files.keys()),
        "options": {"stripReqModification": strip_req},
        "forceOverwriteStandardRow": False,
        "overwriteStandardRow": False,
        "_variantTexts": variant_files,
        "_entText": ent_text,
        "_entPath": str(ent_path),
    }


def normalize_plan(spec: dict):
    if isinstance(spec, dict) and isinstance(spec.get("whole"), dict) and spec["whole"].get("preset"):
        return normalize_whole_plan(spec)
    if not isinstance(spec, dict):
        raise ValueError("无效的配置")
    unit = str(spec.get("unit") or "").strip()
    if not unit:
        raise ValueError("未选择机型")
    raw_mounts = spec.get("mounts")
    if not isinstance(raw_mounts, list) or not raw_mounts:
        raise ValueError("至少需要添加一个挂点")
    members, _a = aces_member_map()
    model_member = model_for_unit(unit, members)
    if not model_member:
        raise ValueError(f"机型没有可用模型: {unit}")
    opts = spec.get("_options") or {}
    strip_req = bool(opts.get("stripReqModification", True))
    force_standard = bool(
        opts.get("forceOverwriteStandardRow")
        or spec.get("forceOverwriteStandardRow")
        or spec.get("forceStandardRow")
    )

    A = analyze(unit)
    if not A.get("ok"):
        raise ValueError(A.get("error", "机型分析失败"))
    slots = {s["index"]: s for s in A["slots"]}
    used_slots = set()
    used_presets = {}
    planned = []
    variant_files = {}
    warnings = []

    for idx, raw in enumerate(raw_mounts):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {idx + 1} 个挂点数据无效")
        try:
            slot_idx = int(raw.get("slot"))
        except Exception:
            raise ValueError(f"第 {idx + 1} 个挂点未选择槽位")
        if slot_idx not in slots:
            raise ValueError(f"槽位 {slot_idx} 没有可用挂点预设")
        if slot_idx in used_slots:
            raise ValueError(f"槽位 {slot_idx} 被重复使用")
        used_slots.add(slot_idx)
        weapon = str(raw.get("weapon") or "").strip()
        if not weapon:
            raise ValueError(f"槽位 {slot_idx} 未选择武器")
        wi = weapon_info(weapon)
        if not wi.get("ok"):
            raise ValueError(wi.get("error", f"武器不存在: {weapon}"))
        info = wi["info"]
        folder = info["folder"]
        variant = raw.get("variant") or {}
        variant_enabled = bool(variant.get("enabled"))
        use_info = dict(info)
        variant_member = ""
        variant_applied = {}
        if variant_enabled:
            vname = sanitize(variant.get("name") or (info["stem"] + "_variant"), "variant")
            vpath = f"gamedata/weapons/{folder}/{vname}.blk"
            variant_already_installed = vpath.lower() in members
            if vpath in variant_files:
                raise ValueError(f"多个挂点使用了同名变体: {vname}")
            # If a conventional bomb is given a yield, also make its BLK/icon
            # nuclear unless the user supplied an explicit icon.
            if variant.get("yield") not in (None, "") and "nuke" not in (info.get("iconType") or "").lower():
                variant = dict(variant)
                yv = float(variant["yield"])
                if not variant.get("iconType"):
                    variant["iconType"] = (
                        nuclear_icon_for(yv) if variant.get("nuclearConversion")
                        else ("bombs_heavy_nuke" if yv > 100 else "bombs_heavy_middle_nuke")
                    )
            base_text = _aces_member_text(weapon.lower())
            if base_text is None:
                raise ValueError("无法读取基础武器数据")
            try:
                new_text, applied = apply_variant(base_text, folder, variant)
            except ValueError:
                raise
            if variant_already_installed:
                # Reuse an already-installed variant if the data is identical
                # (e.g. it was first deployed as a custom-editor weapon mount).
                ex_text = _aces_member_text(vpath.lower())
                if ex_text is None or ex_text.strip() != new_text.strip():
                    raise ValueError(f"变体武器已存在且内容不同: {vpath}；请改名或先回滚")
            else:
                variant_files[vpath] = new_text
            variant_member = vpath
            use_info = parse_weapon_text(new_text, folder, vname, vpath)
            # Explicit variant overrides for stats not in the BLK.
            if not variant.get("fieldEdits"):
                if variant.get("yield") not in (None, ""):
                    y = float(variant["yield"])
                    use_info["yield"] = y
                    use_info["totalNuclearYield"] = y
                    if not use_info.get("iconType") or "nuke" not in (use_info.get("iconType") or "").lower():
                        use_info["iconType"] = "bombs_heavy_nuke" if y > 100 else "bombs_heavy_middle_nuke"
                    use_info["nuclear"] = True
                    use_info["weaponDamage"] = default_damage(y, folder)
                    use_info["image"] = variant.get("image") or default_image(y, folder)
                for k in ("weaponDamage", "image", "iconType"):
                    if variant.get(k) not in (None, ""):
                        if k == "weaponDamage" and variant.get("nuclearConversion"):
                            continue
                        use_info[k] = int(variant[k]) if k == "weaponDamage" else str(variant[k])
                if variant.get("mass") not in (None, ""):
                    use_info["mass"] = float(variant["mass"])
            variant_applied = applied
            variant_label = str(variant.get("label") or "").strip()
        else:
            variant_label = ""
        # Optional per-mount overrides.
        if raw.get("weaponDamage") not in (None, ""):
            use_info["weaponDamage"] = int(raw["weaponDamage"])
        if raw.get("image"):
            use_info["image"] = str(raw["image"])
        count = 1
        try:
            count = int(raw.get("count") or 1)
        except Exception:
            count = 1
        if not 1 <= count <= 20:
            raise ValueError("每个挂点数量只能是 1~20")
        target_stem = use_info["stem"]
        base_icon = info.get("iconType") or ""
        tpl = template_summary(weapon, max_scan=80, icon_type=base_icon)
        if tpl.get("source") != "template":
            warnings.append(f"未找到 {Path(weapon).name} 的现有武器模板，trigger 使用启发式值 {tpl.get('trigger')}；可在高级配置中手动指定 trigger/emitter/nodes")
        donor, warn = choose_donor(slots[slot_idx], folder, target_stem, str(raw.get("donor") or ""))
        if warn:
            warnings.append(warn)
        donor_preset = donor["preset"] if donor else ""
        donor_blk = donor["blk"] if donor else ""
        donor_nodes = list(donor.get("nodes") or []) if donor else []
        donor_emitter = donor.get("emitter", "") if donor else ""
        donor_icon = donor.get("iconType", "") if donor else ""
        # Per-mount advanced overrides: trigger / bullets / external / separate /
        # machLimit / nodes / emitter. Empty means "take template/donor default".
        raw_trigger = str(raw.get("trigger") or "").strip()
        if raw_trigger:
            trigger = raw_trigger
            trigger_source = "manual"
        elif tpl.get("source") == "template" and tpl.get("trigger"):
            trigger = tpl["trigger"]
            trigger_source = "template"
        else:
            trigger = tpl.get("trigger") or infer_trigger(folder, target_stem, base_icon)
            trigger_source = "heuristic"
        raw_nodes = _parse_nodes(raw.get("nodes"))
        if raw_nodes:
            nodes, nodes_source = raw_nodes, "manual"
        elif donor_nodes:
            nodes, nodes_source = donor_nodes, "donor"
        elif tpl.get("nodes"):
            nodes, nodes_source = list(tpl["nodes"]), "template"
        else:
            nodes, nodes_source = [], "none"
        raw_emitter = str(raw.get("emitter") or "").strip()
        if raw_emitter:
            emitter, emitter_source = raw_emitter, "manual"
        elif donor_emitter:
            emitter, emitter_source = donor_emitter, "donor"
        elif tpl.get("emitter"):
            emitter, emitter_source = tpl["emitter"], "template"
        else:
            emitter, emitter_source = "", "none"
        try:
            bullets = int(raw.get("bullets")) if raw.get("bullets") not in (None, "") else None
        except Exception:
            raise ValueError("bullets 必须是整数")
        if bullets is None:
            try:
                bullets = int(tpl.get("bullets")) if tpl.get("bullets") not in (None, "") else 1
            except Exception:
                bullets = 1
        if not 1 <= bullets <= 200:
            raise ValueError("bullets 范围应为 1~200")
        ext = _as_bool(raw.get("external"), None)
        if ext is None:
            ext = tpl.get("external")
        if ext is None:
            ext = folder not in ("equipment",)
        sep = _as_bool(raw.get("separate"), None)
        if sep is None:
            sep = tpl.get("separate")
        if sep is None:
            sep = ext
        try:
            mach_limit = float(raw.get("machLimit")) if raw.get("machLimit") not in (None, "") else None
        except Exception:
            raise ValueError("machLimit 必须是数字")
        if mach_limit is None and tpl.get("machLimit") not in (None, ""):
            try:
                mach_limit = float(tpl["machLimit"])
            except Exception:
                mach_limit = None
        variant_icon = str(variant.get("iconType") or "").strip() if variant_enabled else ""
        tpl_icon = tpl.get("iconType") if tpl.get("source") == "template" else ""
        preset_icon = variant_icon or tpl_icon or (use_info.get("iconType") or "") or donor_icon
        comp = str(raw.get("component") or use_info["component"]).strip()
        comp = sanitize(comp, "weapon")
        if not comp.startswith(folder + "_"):
            comp = f"{folder}_{comp}"
        wkey = weapon_key(target_stem)
        # Target preset key: reuse an existing preset only if it is exactly the
        # same weapon file; otherwise allocate a unique key in this slot.
        existing = preset_blocks(slot_blocks(read_aces_model(unit, model_member))[slot_idx])
        requested = sanitize(raw.get("preset") or "", "")
        if requested:
            if requested in existing:
                ex = existing[requested]
                exblk = re.search(r'"blk":t\s*=\s*"([^"]+)"', ex)
                if not exblk or exblk.group(1) != (variant_member or weapon):
                    raise ValueError(f"槽位 {slot_idx} 已存在预设 {requested} 且武器不同")
            preset = requested
            reuse = preset in existing
        else:
            base_key = f"{wkey}_nt"
            preset = base_key
            n = 2
            while preset in existing:
                ex = existing[preset]
                exblk = re.search(r'"blk":t\s*=\s*"([^"]+)"', ex)
                if exblk and exblk.group(1) == (variant_member or weapon):
                    break
                preset = f"{base_key}_{n}"
                n += 1
            reuse = False
            if preset in existing:
                exblk = re.search(r'"blk":t\s*=\s*"([^"]+)"', existing[preset])
                reuse = bool(exblk and exblk.group(1) == (variant_member or weapon))
        if preset in used_presets and used_presets[preset] != slot_idx:
            raise ValueError("预设名重复")
        used_presets[preset] = slot_idx
        nlabel = str(raw.get("label") or "").strip()
        if not nlabel:
            lbl = pretty_name(target_stem)
            yt = yield_text(use_info.get("yield"))
            nlabel = lbl if (not yt or yt.lower() in lbl.lower()) else f"{lbl} {yt}".strip()
        planned.append({
            "slot": slot_idx,
            "weapon": variant_member or weapon,
            "baseWeapon": weapon,
            "folder": folder,
            "donor": donor_preset,
            "donorBlk": donor_blk,
            "preset": preset,
            "reuse": reuse,
            "component": comp,
            "count": count,
            "label": nlabel,
            "variant": variant_enabled,
            "variantMember": variant_member,
            "variantApplied": variant_applied,
            "variantLabel": variant_label,
            "info": use_info,
            "template": tpl,
            "trigger": trigger,
            "triggerSource": trigger_source,
            "bullets": bullets,
            "external": bool(ext),
            "separate": bool(sep),
            "machLimit": mach_limit,
            "nodes": nodes,
            "nodesSource": nodes_source,
            "emitter": emitter,
            "emitterSource": emitter_source,
            "presetIcon": preset_icon,
            "stats": {
                "weaponDamage": int(use_info["weaponDamage"]),
                "totalNuclearYield": float(use_info.get("totalNuclearYield") or 0.0),
                "totalBombRocketMass": float(use_info.get("mass") or 0.0),
                "totalBombCount": count,
                "image": use_info.get("image") or default_image(use_info.get("yield"), folder),
                "iconType": preset_icon,
                "weaponmask": int(use_info.get("weaponmask") or 8),
            },
        })

    # Row name / label.
    row = sanitize(spec.get("row") or "", "")
    if not row:
        tag = "_".join(weapon_key(p["info"]["stem"]) for p in planned[:3])
        row = sanitize(f"{unit}_{tag}_nt", "loadout")
    if not row.endswith("_nt"):
        row = row + "_nt"
    model_text = read_aces_model(unit, model_member)
    existing_model_row = any(n == row for n, _ in weapon_preset_entries(model_text))
    loadout_member = f"gamedata/flightmodels/weaponpresets/{row}.blk"
    existing_loadout_member = loadout_member.lower() in members
    if not force_standard:
        if existing_model_row:
            raise ConflictError(
                f"标准挂载行已存在: {row}",
                {"type": "standard_row", "unit": unit, "row": row,
                 "model": True, "loadout": existing_loadout_member},
            )
        if existing_loadout_member:
            raise ConflictError(
                f"装载预设文件已存在: {loadout_member}",
                {"type": "loadout_member", "unit": unit, "row": row,
                 "model": existing_model_row, "loadout": True},
            )
    row_label = str(spec.get("label") or "").strip()
    if not row_label:
        row_label = " + ".join(p["label"] for p in planned)
    row_image = str(spec.get("image") or "").strip()
    if not row_image:
        row_image = planned[0]["stats"]["image"]
    total_damage = sum(p["stats"]["weaponDamage"] * p["count"] for p in planned)
    total_yield = sum(p["stats"]["totalNuclearYield"] * p["count"] for p in planned)
    total_mass = sum(p["stats"]["totalBombRocketMass"] * p["count"] for p in planned)
    total_count = sum(p["count"] for p in planned)
    sum_components = {}
    for p in planned:
        sum_components[p["component"]] = sum_components.get(p["component"], 0) + p["count"]

    # Entitlement.
    ent_path = GAME / "data" / "weapon-entitlements.json"
    ent = json.loads(ent_path.read_text("utf-8"))
    units = ent.setdefault("units", {})
    ur = units.setdefault(unit, {"moveType": "air", "presets": {}, "slots": {}})
    ur.setdefault("presets", {})
    ur.setdefault("slots", {})
    existing_entitlement_row = row in ur["presets"]
    if row in ur["presets"] and not str(row).endswith("_tool_nt"):
        if not force_standard:
            raise ConflictError(
                f"entitlement 已存在标准行: {row}",
                {"type": "entitlement_standard_row", "unit": unit, "row": row,
                 "model": existing_model_row, "loadout": existing_loadout_member},
            )
    if force_standard and (existing_model_row or existing_loadout_member):
        old_text = _aces_member_text(loadout_member.lower()) or ""
        old_pairs = re.findall(
            r'"slot":i\s*=\s*(\d+)\s*\n\s*"preset":t\s*=\s*"([^"]+)"', old_text
        )
        new_pairs = {(int(p["slot"]), p["preset"]) for p in planned}
        for old_slot, old_preset in old_pairs:
            if (int(old_slot), old_preset) not in new_pairs:
                sl = ur["slots"].get(str(old_slot)) or {}
                if old_preset in sl:
                    sl.pop(old_preset, None)
    ur["presets"][row] = []
    for p in planned:
        sl = ur["slots"].setdefault(str(p["slot"]), {})
        sl[p["preset"]] = [{p["component"]: p["count"]}, []]
    ent_text = json.dumps(ent, ensure_ascii=False, separators=(",", ":"))

    plan = {
        "ok": True,
        "unit": unit,
        "unitName": UNIT_NAMES.get(unit, unit),
        "row": row,
        "label": row_label,
        "rowImage": row_image,
        "mounts": planned,
        "sumComponents": sum_components,
        "totals": {
            "weaponDamage": total_damage,
            "totalNuclearYield": total_yield,
            "totalBombRocketMass": total_mass,
            "totalBombCount": total_count,
        },
        "warnings": warnings,
        "entitlement": {
            "preset": row,
            "slots": {str(p["slot"]): {p["preset"]: [{p["component"]: p["count"]}, []]} for p in planned},
        },
        "variantFiles": sorted(variant_files.keys()),
        "options": {"stripReqModification": strip_req},
        "forceOverwriteStandardRow": force_standard,
        "overwriteStandardRow": bool(force_standard and (existing_model_row or existing_loadout_member or existing_entitlement_row)),
        "_variantTexts": variant_files,
        "_entText": ent_text,
        "_entPath": str(ent_path),
    }
    return plan


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def _nut_escape(text) -> str:
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def build_gui_helper(plan: dict):
    unit = plan["unit"]
    row = plan["row"]
    label = _nut_escape(plan["label"])
    tag = hashlib.sha1((unit + "|" + row).encode("utf-8")).hexdigest()[:10]
    fn = f"addNukeTool_{tag}"
    lines = []
    lines.append(f"// Nuclear Loadout Tool: {unit} -> {row}")
    lines.append(f"function {fn}(blk) {{")
    lines.append(f'  let weapons = blk?["{unit}"]?.weapons')
    lines.append("  if (weapons == null)")
    lines.append("    return")
    # components
    comps_seen = set()
    for i, m in enumerate(plan["mounts"]):
        comp = m["component"]
        if comp in comps_seen:
            continue
        comps_seen.add(comp)
        st = m["stats"]
        lines.append(f'  if (weapons?["{comp}"] == null) {{')
        lines.append(f'    let c{i} = weapons.addBlock("{comp}")')
        lines.append(f"    c{i}.isWeaponForCustomSlot = true")
        lines.append(f"    c{i}.totalBombRocketMass = {st['totalBombRocketMass']:.6g}")
        lines.append(f"    c{i}.totalBombCount = {int(st['totalBombCount'])}")
        lines.append(f"    c{i}.totalNuclearYield = {st['totalNuclearYield']:.6g}")
        lines.append(f"    c{i}.weaponDamage = {int(st['weaponDamage'])}")
        lines.append(f"    c{i}.weaponmask = {int(st['weaponmask'])}")
        lines.append("  }")
    # standard row
    lines.append(f'  if (weapons?["{row}"] == null) {{')
    lines.append(f'    let r = weapons.addBlock("{row}")')
    lines.append(f'    r.image = "{_nut_escape(plan["rowImage"])}"')
    lines.append(f'    r.weaponDamage = {int(plan["totals"]["weaponDamage"])}')
    lines.append(f'    r.totalNuclearYield = {plan["totals"]["totalNuclearYield"]:.6g}')
    lines.append(f'    r.totalBombCount = {int(plan["totals"]["totalBombCount"])}')
    lines.append(f'    r.totalBombRocketMass = {plan["totals"]["totalBombRocketMass"]:.6g}')
    lines.append("    r.weaponmask = 10")
    lines.append("    let sum = r.addBlock(\"sum_weapons\")")
    for comp, cnt in plan["sumComponents"].items():
        lines.append(f'    sum["{comp}"] = {int(cnt)}')
    lines.append("  }")
    # custom presets
    for i, m in enumerate(plan["mounts"]):
        slot = int(m["slot"])
        key = m["preset"]
        comp = m["component"]
        lines.append(f'  local cp{i} = weapons?["custom_presets"]')
        lines.append(f"  if (cp{i} == null)")
        lines.append(f'    cp{i} = weapons.addBlock("custom_presets")')
        lines.append(f"  local sl{i} = null")
        lines.append(f"  for (local j{i} = 0; j{i} < cp{i}.blockCount(); j{i}++) {{")
        lines.append(f"    let cand{i} = cp{i}.getBlock(j{i})")
        lines.append(f"    if ((cand{i}?[\"index\"] ?? -1) == {slot}) {{ sl{i} = cand{i}; break }}")
        lines.append("  }")
        lines.append(f"  if (sl{i} == null) {{")
        lines.append(f'    sl{i} = cp{i}.addBlock("slot")')
        lines.append(f"    sl{i}[\"index\"] = {slot}")
        lines.append("  }")
        lines.append(f'  if (sl{i}?["{key}"] == null) {{')
        lines.append(f'    let pr{i} = sl{i}.addBlock("{key}")')
        lines.append(f'    pr{i}["{comp}"] = {int(m["count"])}')
        lines.append("  }")
    lines.append("}")
    return fn, "\n".join(lines)


def build_gui_texts(base_members: dict, plan: dict):
    fn, helper = build_gui_helper(plan)
    bg = base_members["scripts/offline/blkgetters.nut"].decode("utf-8")
    wv = base_members["scripts/weaponry/weaponryvisual.nut"].decode("utf-8")
    marker = "function loadLocal(name, path) {"
    if bg.count(marker) != 1:
        raise ValueError("blkgetters loadLocal marker not unique")
    bg2 = bg.replace(marker, helper + "\n\n" + marker, 1)
    overlay = "  modRegistry.overlay(name, blk)"
    if bg2.count(overlay) != 1:
        raise ValueError("blkgetters overlay marker not unique")
    bg2 = bg2.replace(overlay, overlay + f'\n  if (name == "get_wpcost_blk")\n    {fn}(blk)', 1)
    if brace_balance(bg2) != 0:
        raise ValueError("blkgetters brace imbalance")
    anchor = "  if (isBulletsWithoutTracer(unit, visualItem))"
    if wv.count(anchor) != 1:
        raise ValueError("weaponryvisual marker not unique")
    row = plan["row"]
    lbl = _nut_escape(plan["label"])
    snippet = f'  if (visualItem?.name == "{row}")\n    res.nameText = "{lbl}"\n'
    wv2 = wv.replace(anchor, snippet + anchor, 1)
    return bg2, wv2


def _remove_preset_context(text: str) -> str:
    """Drop source-aircraft-specific dependencies/bans from a copied preset."""
    for key in ("DependentWeaponPreset", "BannedWeaponPreset", "ShowDmParts"):
        for block in all_blocks(text, key):
            text = text.replace(block, "")
    text = strip_reqmod(text)
    # Collapse excessive blank lines left behind by removed blocks.
    text = re.sub(r"\n[ \t]*\n[ \t]*\n", "\n\n", text)
    return text


def _set_preset_identity(text: str, preset: str, icon: str) -> str:
    b = re.sub(r'"name":t\s*=\s*"[^"]*"', f'"name":t = "{preset}"', text, count=1)
    if icon:
        if re.search(r'"iconType":t\s*=\s*"[^"]*"', b):
            b = re.sub(r'"iconType":t\s*=\s*"[^"]*"', f'"iconType":t = "{icon}"', b, count=1)
        else:
            b = b.replace("{", "{\n      \"iconType\":t = \"" + icon + "\"", 1)
    return b


def _make_show_nodes(nodes, indent: str = "") -> str:
    lines = [f'{indent}"ShowNodes" {{']
    for n in nodes:
        lines.append(f'{indent}  "node":t = "{n}"')
    lines.append(f"{indent}}}")
    return "\n".join(lines)


def _insert_weapon_field(block: str, line: str) -> str:
    idx = block.rfind("}")
    if idx < 0:
        raise ValueError("Weapon block has no closing brace")
    head = block[:idx].rstrip()
    return head + "\n    " + line + "\n" + block[idx:]


def _set_weapon_fields(block: str, m: dict) -> str:
    """Apply trigger/blk/emitter/bullets/external/separate/machLimit to a Weapon block."""
    b = block
    str_fields = {
        "blk": m.get("weapon"),
        "trigger": m.get("trigger"),
        "emitter": m.get("emitter"),
    }
    for key, val in str_fields.items():
        if val in (None, ""):
            continue
        pat = r'"' + re.escape(key) + r'":t\s*=\s*"[^"]*"'
        rep = f'"{key}":t = "{val}"'
        if re.search(pat, b):
            b = re.sub(pat, rep, b, count=1)
        else:
            b = _insert_weapon_field(b, rep)
    if m.get("bullets") is not None:
        val = int(m["bullets"])
        pat = r'"bullets":i\s*=\s*[-+0-9]+'
        rep = f'"bullets":i = {val}'
        if re.search(pat, b):
            b = re.sub(pat, rep, b, count=1)
        else:
            b = _insert_weapon_field(b, rep)
    for key in ("external", "separate"):
        val = m.get(key)
        if val is None:
            continue
        rep = f'"{key}":b = {"true" if val else "false"}'
        pat = r'"' + re.escape(key) + r'":b\s*=\s*(?:true|false)'
        if re.search(pat, b):
            b = re.sub(pat, rep, b, count=1)
        else:
            b = _insert_weapon_field(b, rep)
    if m.get("machLimit") is not None:
        rep = f'"machLimit":r = {float(m["machLimit"]):g}'
        pat = r'"machLimit":r\s*=\s*[-+0-9.eE]+'
        if re.search(pat, b):
            b = re.sub(pat, rep, b, count=1)
        else:
            b = _insert_weapon_field(b, rep)
    else:
        b = re.sub(r'(?m)^[ \t]*"machLimit":r[^\n]*\n?', "", b)
    return b


def make_preset_block(m: dict, tpl: dict | None, donor: str | None) -> str:
    """Build a target WeaponPreset from a weapon template, falling back to donor."""
    nodes = list(m.get("nodes") or [])
    if not m.get("emitter"):
        raise ValueError(f"槽位 {m['slot']} 没有可用的 emitter；请在高级配置填写 emitter，或选择借用挂点")
    if tpl and tpl.get("presetText"):
        b = _remove_preset_context(tpl["presetText"])
        b = _set_preset_identity(b, m["preset"], m.get("presetIcon") or m["stats"].get("iconType") or "")
        if nodes:
            old_sn = find_block(b, "ShowNodes")
            sn = _make_show_nodes(nodes, child_indent(b, "ShowNodes") if old_sn else "      ")
            if old_sn:
                b = replace_once(b, old_sn, sn)
            else:
                wb = find_block(b, "Weapon")
                if wb is None:
                    raise ValueError("模板预设缺少 Weapon 块")
                idx = b.find(wb)
                b = b[:idx] + sn + "\n    " + b[idx:]
        wb = find_block(b, "Weapon")
        if wb is None:
            raise ValueError("模板预设缺少 Weapon 块")
        new_wb = _set_weapon_fields(wb, m)
        b = replace_once(b, wb, new_wb)
        if brace_balance(b) != 0:
            raise ValueError("模板预设括号不平衡")
        return b
    if donor:
        b = _remove_preset_context(donor)
        b = _set_preset_identity(b, m["preset"], m.get("presetIcon") or m["stats"].get("iconType") or "")
        if nodes:
            old_sn = find_block(b, "ShowNodes")
            sn = _make_show_nodes(nodes, child_indent(b, "ShowNodes") if old_sn else "      ")
            if old_sn:
                b = replace_once(b, old_sn, sn)
            else:
                wb = find_block(b, "Weapon")
                if wb is not None:
                    idx = b.find(wb)
                    b = b[:idx] + sn + "\n    " + b[idx:]
        wb = find_block(b, "Weapon")
        if wb is None:
            raise ValueError("donor 预设缺少 Weapon 块")
        new_wb = _set_weapon_fields(wb, m)
        b = replace_once(b, wb, new_wb)
        return b
    # Last resort: minimal self-contained preset (target has no donor/template).
    icon = m.get("presetIcon") or m["stats"].get("iconType") or ""
    lines = ['"WeaponPreset" {']
    if icon:
        lines.append(f'  "iconType":t = "{icon}"')
    lines.append(f'  "name":t = "{m["preset"]}"')
    if nodes:
        lines.append('  "ShowNodes" {')
        for n in nodes:
            lines.append(f'    "node":t = "{n}"')
        lines.append("  }")
    lines.append('  "Weapon" {')
    lines.append(f'    "trigger":t = "{m["trigger"]}"')
    lines.append(f'    "blk":t = "{m["weapon"]}"')
    lines.append(f'    "emitter":t = "{m["emitter"]}"')
    lines.append(f'    "bullets":i = {int(m["bullets"])}')
    lines.append(f'    "external":b = {"true" if m.get("external") else "false"}')
    lines.append(f'    "separate":b = {"true" if m.get("separate") else "false"}')
    if m.get("machLimit") is not None:
        lines.append(f'    "machLimit":r = {float(m["machLimit"]):g}')
    lines.append("  }")
    lines.append("}")
    return "\n".join(lines)


def _build_whole_gui_members(base_members: dict, preset: str, label: str):
    wv = base_members["scripts/weaponry/weaponryvisual.nut"].decode("utf-8")
    anchor = "  if (isBulletsWithoutTracer(unit, visualItem))"
    if wv.count(anchor) != 1:
        raise ValueError("weaponryvisual marker not unique")
    if label:
        snippet = f'  if (visualItem?.name == "{preset}")\n    res.nameText = "{_nut_escape(label)}"\n'
        wv = wv.replace(anchor, snippet + anchor, 1)
    return wv


def build_whole_patches(plan: dict, out_dir: Path, spec: dict):
    """Build a patch replacing weapons inside an existing whole-aircraft preset."""
    check_cancel()
    unit = plan["unit"]
    preset = plan["preset"]
    preset_file = plan["presetFile"]
    whole_info = plan.get("whole") or {}
    is_new = whole_info.get("mode") == "new" or plan.get("wholeMode") == "new"
    base_preset = whole_info.get("basePreset") or preset
    base_preset_file = whole_info.get("basePresetFile") or preset_file
    replacements = plan["whole"]["replacements"]
    strip_req = bool((plan.get("options") or {}).get("stripReqModification", True))
    members, _a = aces_member_map()
    model_member = model_for_unit(unit, members)
    model_text = read_aces_model(unit, model_member)
    if model_text is None:
        raise ValueError("无法读取模型")
    preset_text = _aces_member_text(base_preset_file.lower())
    if preset_text is None:
        raise ValueError(f"无法读取整机预设文件: {base_preset_file}")

    # --- model preset entry ---
    wp = find_block(model_text, "weapon_presets")
    if not wp:
        raise ValueError("模型缺少 weapon_presets")
    target_block = None
    for pb in all_blocks(wp, "preset"):
        nm = re.search(r'"name":t\s*=\s*"([^"]+)"', pb)
        if nm and nm.group(1) == base_preset:
            target_block = pb
            break
    if target_block is None:
        raise ValueError(f"模型缺少整机预设: {base_preset}")
    new_block = target_block
    icons = [r.get("presetIcon") for r in replacements if r.get("presetIcon")]
    for rep in replacements:
        target = rep["targetWeapon"]
        new_weapon = rep["weapon"]
        icon = rep.get("presetIcon") or ""
        wc = find_block(new_block, "weaponConfig")
        if not wc:
            continue
        new_wc = wc
        for wb in all_blocks(wc, "Weapon"):
            bm = re.search(r'"blk":t\s*=\s*"([^"]+)"', wb)
            if not bm or bm.group(1) != target:
                continue
            nb = re.sub(r'"blk":t\s*=\s*"[^"]*"', f'"blk":t = "{new_weapon}"', wb, count=1)
            if icon:
                nb = re.sub(r'"iconType":t\s*=\s*"[^"]*"', f'"iconType":t = "{icon}"', nb)
            new_wc = new_wc.replace(wb, nb, 1)
        new_block = new_block.replace(wc, new_wc, 1)
        if icon:
            wc2 = find_block(new_block, "weaponConfig")
            if wc2:
                new_wc2 = re.sub(
                    r'("iconType":t\s*=\s*")bombs_[^"]*(")',
                    lambda m, _icon=icon: m.group(1) + _icon + m.group(2),
                    wc2,
                )
                new_block = new_block.replace(wc2, new_wc2, 1)
    if strip_req:
        new_block = strip_reqmod(new_block)
    if brace_balance(new_block) != 0:
        raise ValueError("整机预设块花括号不平衡")
    if is_new:
        if any(str(n).lower() == str(preset).lower() for n, _ in weapon_preset_entries(model_text)):
            raise ValueError(f"模型已存在整机预设: {preset}")
        new_block = re.sub(r'"name":t\s*=\s*"[^"]*"', f'"name":t = "{preset}"', new_block, count=1)
        new_block = re.sub(r'"blk":t\s*=\s*"[^"]*"', f'"blk":t = "{preset_file}"', new_block, count=1)
        model_text = replace_once(model_text, wp, insert_children(wp, [new_block], "preset"))
    else:
        model_text = model_text.replace(target_block, new_block, 1)
    if brace_balance(model_text) != 0:
        raise ValueError("ACES 模型花括号不平衡")

    # --- weapon preset file (actual dropped weapons/emitters) ---
    new_preset = preset_text
    for rep in replacements:
        target = rep["targetWeapon"]
        new_weapon = rep["weapon"]
        changed = 0
        for wb in list(all_blocks(new_preset, "Weapon")):
            bm = re.search(r'"blk":t\s*=\s*"([^"]+)"', wb)
            if not bm or bm.group(1) != target:
                continue
            nb = re.sub(r'"blk":t\s*=\s*"[^"]*"', f'"blk":t = "{new_weapon}"', wb, count=1)
            new_preset = new_preset.replace(wb, nb, 1)
            changed += 1
        if changed == 0:
            raise ValueError(f"整机预设文件里找不到要替换的武器: {Path(target).name}")
    if brace_balance(new_preset) != 0:
        raise ValueError("整机预设文件花括号不平衡")

    # --- GUI label for the existing preset row ---
    check_cancel()
    base_gui = WOP.read_archive(GAME / "client" / "gui.vromfs.bin")
    gui_members = base_gui.members if COMPOSE_MODE else dict(base_gui.members)
    wv2 = _build_whole_gui_members(base_gui.members, preset, plan.get("label") or "")
    gui_members["scripts/weaponry/weaponryvisual.nut"] = wv2.encode("utf-8")

    # --- ACES target ---
    base_aces = WOP.read_archive(GAME / "client" / "aces.vromfs.bin")
    aces_members = base_aces.members if COMPOSE_MODE else dict(base_aces.members)
    l2k = _lower_member_map(aces_members, "aces")
    key = l2k.get(f"gamedata/flightmodels/{unit}.blk".lower()) or model_member
    aces_members[key] = model_text.encode("utf-8")
    pkey = l2k.get(preset_file.lower()) or preset_file.lower()
    pkey_present = pkey.lower() in l2k
    if is_new and pkey_present:
        raise ValueError(f"整机预设文件已存在: {preset_file}")
    aces_members[pkey] = new_preset.encode("utf-8")
    added = []
    if not pkey_present:
        l2k[pkey.lower()] = pkey
        added.append(pkey)
    for vpath, vtext in (plan.get("_variantTexts") or {}).items():
        if vpath.lower() in l2k:
            ex = aces_members.get(l2k[vpath.lower()])
            if ex is not None and ex.decode("utf-8", errors="replace").strip() != vtext.strip():
                raise ValueError(f"变体武器已存在且内容不同: {vpath}")
            continue
        aces_members[vpath] = vtext.encode("utf-8")
        l2k[vpath.lower()] = vpath
        added.append(vpath)

    # --- entitlement ---
    ent_text = plan["_entText"]
    if not COMPOSE_MODE:
        out_dir.mkdir(parents=True, exist_ok=True)
        src = out_dir / "sources"
        src.mkdir(exist_ok=True)
        (src / f"{unit}.blk").write_text(model_text, encoding="utf-8", newline="\n")
        (src / f"preset-{preset.replace('/', '_')}.blk").write_text(new_preset, encoding="utf-8", newline="\n")
        for vpath, vtext in (plan.get("_variantTexts") or {}).items():
            (src / vpath.replace("/", "__")).write_text(vtext, encoding="utf-8", newline="\n")
        (src / "weaponryvisual.nut").write_text(wv2, encoding="utf-8", newline="\n")
        (out_dir / "weapon-entitlements.json").write_text(ent_text, encoding="utf-8")

    aces_target = out_dir / "aces.target.vromfs.bin"
    gui_target = out_dir / "gui.target.vromfs.bin"
    aces_target_img = gui_target_img = None
    if COMPOSE_MODE:
        aces_target_img = WOP.pack_archive(base_aces, aces_members, aces_target, archive_name="aces")
        gui_target_img = WOP.pack_archive(base_gui, gui_members, gui_target, archive_name="gui")
    check_cancel()

    tag = hashlib.sha1(f"{unit}|whole|{preset}|{time.time()}".encode("utf-8")).hexdigest()[:10]
    pid_aces = f"nuclear-loadout-tool-{tag}-aces"
    pid_gui = f"nuclear-loadout-tool-{tag}-gui"
    aces_patch = out_dir / f"nuclear-loadout-tool-{tag}-aces-1.0.0.woppatch"
    gui_patch = out_dir / f"nuclear-loadout-tool-{tag}-gui-1.0.0.woppatch"
    readme = None
    if not COMPOSE_MODE:
        readme = out_dir / "patch-README.md"
        readme.write_text(
            "Nuclear Loadout Tool generated whole-aircraft patch\n"
            f"Unit: {unit} ({UNIT_NAMES.get(unit, unit)})\n"
            f"Mode: {'new preset (base preserved)' if is_new else 'overwrite existing preset'}\n"
            f"Whole preset: {preset}\n"
            + (f"Base preset: {base_preset}\n" if is_new else "")
            + f"Label: {plan.get('label')}\nReplacements:\n" +
            "\n".join(
                f"- {Path(r['targetWeapon']).name} x{r['count']} -> {r['weapon']} "
                f"(variant={r['variant']}, component={r['component']}, label={r['label']})"
                for r in replacements
            ) + "\n",
            encoding="utf-8", newline="\n",
        )
    aces_manifest = gui_manifest = None
    if not COMPOSE_MODE:
        aces_manifest = _build_patch_from_state(
            GAME / "client" / "aces.vromfs.bin", base_aces, aces_members, aces_patch,
            patch_id=pid_aces, name="Nuclear Loadout Tool (ACES / whole loadout)",
            version="1.0.0", description=f"{unit}: whole {preset}",
            readme_path=readme, archive_name="aces",
        )
        gui_manifest = _build_patch_from_state(
            GAME / "client" / "gui.vromfs.bin", base_gui, gui_members, gui_patch,
            patch_id=pid_gui, name="Nuclear Loadout Tool (GUI / whole loadout)",
            version="1.0.0", description=f"{unit}: whole {preset}",
            readme_path=readme, archive_name="gui",
        )
    info = {
        "ok": True, "manifestSchema": 2, "mode": "whole",
        "unit": unit, "preset": preset, "presetFile": preset_file,
        "wholeMode": "new" if is_new else "overwrite",
        "basePreset": base_preset if is_new else "",
        "row": preset, "label": plan.get("label"),
        "replacements": [
            {k: r.get(k) for k in ("targetWeapon", "weapon", "count", "variant", "component", "label", "libraryId")}
            for r in replacements
        ],
        "mounts": [],
        "totals": plan["totals"],
        "warnings": plan.get("warnings") or [],
        "outDir": portable_path(out_dir),
        "acesPatch": aces_patch.name,
        "guiPatch": gui_patch.name,
        "entitlement": "weapon-entitlements.json",
        "acesTargetSHA256": (aces_target_img.sha256 if aces_target_img else
                             ((aces_manifest or {}).get("result") or {}).get("archiveSHA256", "")),
        "guiTargetSHA256": (gui_target_img.sha256 if gui_target_img else
                            ((gui_manifest or {}).get("result") or {}).get("archiveSHA256", "")),
        "acesPatchSHA256": sha256_file(aces_patch) if aces_patch and aces_patch.exists() else "",
        "guiPatchSHA256": sha256_file(gui_patch) if gui_patch and gui_patch.exists() else "",
        "entitlementSHA256": sha256_bytes(ent_text.encode("utf-8")),
        "addedAces": added,
    }
    lang_names = {}
    for r in replacements:
        if r.get("variant") and r.get("variantMember"):
            stem = Path(r["variantMember"]).stem
            label = str(r.get("variantLabel") or r.get("label") or plan.get("label") or "").strip()
            if label:
                lang_names[stem] = label
    info["langNames"] = lang_names
    if COMPOSE_MODE:
        info["_composeAcesTarget"] = str(aces_target)
        info["_composeGuiTarget"] = str(gui_target)
        info["_entText"] = ent_text
    if not COMPOSE_MODE:
        (out_dir / "tool-manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not COMPOSE_MODE:
        _ensure_info_lang_patch(info)
    if bool(spec.get("_install")):
        info["install"] = install_built(info)
    return info


def build_patches(plan: dict, out_dir: Path, spec: dict):
    if plan.get("mode") == "whole":
        return build_whole_patches(plan, out_dir, spec)
    check_cancel()
    unit = plan["unit"]
    members, _a = aces_member_map()
    model_member = model_for_unit(unit, members)
    model_text = read_aces_model(unit, model_member)
    if model_text is None:
        raise ValueError("无法读取模型")
    # --- ACES model text ---
    text = model_text
    for m in plan["mounts"]:
        slot = int(m["slot"])
        slots = slot_blocks(text)
        if slot not in slots:
            raise ValueError(f"模型缺少槽位 {slot}")
        if m["reuse"]:
            continue
        if m["preset"] in preset_blocks(slots[slot]):
            raise ValueError(f"槽位 {slot} 预设已存在: {m['preset']}")
        donor = preset_blocks(slots[slot]).get(m["donor"]) if m.get("donor") else None
        tpl = template_lookup(m.get("baseWeapon") or m["weapon"], max_scan=80)
        new_block = make_preset_block(m, tpl, donor)
        text = replace_once(text, slots[slot], insert_children(slots[slot], [new_block], "WeaponPreset"))
    # weapon_presets entry + loadout file
    wp = find_block(text, "weapon_presets")
    if not wp:
        raise ValueError("模型缺少 weapon_presets")
    force_standard = bool(plan.get("forceOverwriteStandardRow"))
    entry = make_preset_entry(plan["row"], f"gamedata/flightmodels/weaponpresets/{plan['row']}.blk")
    existing_entry = None
    for pb in all_blocks(wp, "preset"):
        nm = re.search(r'"name":t\s*=\s*"([^"]+)"', pb)
        if nm and nm.group(1) == plan["row"]:
            existing_entry = pb
            break
    if existing_entry is not None:
        if not force_standard:
            raise ConflictError(
                f"标准挂载行已存在: {plan['row']}",
                {"type": "standard_row", "unit": unit, "row": plan["row"],
                 "model": True, "loadout": True},
            )
        text = text.replace(existing_entry, reindent(entry, child_indent(wp, "preset")), 1)
    else:
        if f'"name":t = "{plan["row"]}"' in text and not force_standard:
            raise ConflictError(
                "模型已存在同名装载行",
                {"type": "standard_row", "unit": unit, "row": plan["row"],
                 "model": True, "loadout": False},
            )
        text = replace_once(text, wp, insert_children(wp, [entry], "preset"))
    # CCIP flags for any bomb/rocket/container mount
    if any(m["folder"] in ("bombguns", "rocketguns", "containers", "torpedoes", "mines") for m in plan["mounts"]):
        if '"haveCCIPForBombs"' not in text:
            anchor = '"haveCCRPForGun":b = true'
            if anchor not in text:
                anchor = '"haveCCIPForGun":b = true'
            if anchor in text:
                text = text.replace(anchor, anchor + '\n"haveCCIPForBombs":b = true\n"haveCCRPForBombs":b = true', 1)
    if brace_balance(text) != 0:
        raise ValueError("ACES model brace imbalance")
    loadout_text = "".join(f'"Weapon" {{\n  "slot":i = {int(m["slot"])}\n  "preset":t = "{m["preset"]}"\n}}\n' for m in plan["mounts"])
    if brace_balance(loadout_text) != 0:
        raise ValueError("loadout brace imbalance")

    # --- GUI texts ---
    base_gui = WOP.read_archive(GAME / "client" / "gui.vromfs.bin")
    gui_members = base_gui.members if COMPOSE_MODE else dict(base_gui.members)
    bg2, wv2 = build_gui_texts(base_gui.members, plan)
    gui_members["scripts/offline/blkgetters.nut"] = bg2.encode("utf-8")
    gui_members["scripts/weaponry/weaponryvisual.nut"] = wv2.encode("utf-8")

    # --- entitlement file ---
    ent_text = plan["_entText"]

    # --- pack targets / write sources ---
    if not COMPOSE_MODE:
        out_dir.mkdir(parents=True, exist_ok=True)
        src = out_dir / "sources"
        src.mkdir(exist_ok=True)
        (src / f"{unit}.blk").write_text(text, encoding="utf-8", newline="\n")
        (src / f"{plan['row']}.blk").write_text(loadout_text, encoding="utf-8", newline="\n")
        for vpath, vtext in plan.get("_variantTexts", {}).items():
            safe = vpath.replace("/", "__")
            (src / safe).write_text(vtext, encoding="utf-8", newline="\n")
        (src / "blkgetters.nut").write_text(bg2, encoding="utf-8", newline="\n")
        (src / "weaponryvisual.nut").write_text(wv2, encoding="utf-8", newline="\n")
        (out_dir / "weapon-entitlements.json").write_text(ent_text, encoding="utf-8")

    # --- ACES target ---
    base_aces = WOP.read_archive(GAME / "client" / "aces.vromfs.bin")
    aces_members = base_aces.members if COMPOSE_MODE else dict(base_aces.members)
    l2k = _lower_member_map(aces_members, "aces")
    key = l2k.get(f"gamedata/flightmodels/{unit}.blk".lower()) or model_member
    aces_members[key] = text.encode("utf-8")
    added = []
    loadout_member = f"gamedata/flightmodels/weaponpresets/{plan['row']}.blk"
    aces_members[loadout_member] = loadout_text.encode("utf-8")
    l2k[loadout_member.lower()] = loadout_member
    added.append(loadout_member)
    for vpath, vtext in plan.get("_variantTexts", {}).items():
        if vpath.lower() in l2k:
            # Already present in the current ACES (e.g. deployed as custom
            # mount); normalize_plan verified the content is identical.
            continue
        aces_members[vpath] = vtext.encode("utf-8")
        l2k[vpath.lower()] = vpath
        added.append(vpath)
    aces_target = out_dir / "aces.target.vromfs.bin"
    gui_target = out_dir / "gui.target.vromfs.bin"
    aces_target_img = gui_target_img = None
    if COMPOSE_MODE:
        aces_target_img = WOP.pack_archive(base_aces, aces_members, aces_target, archive_name="aces")
        gui_target_img = WOP.pack_archive(base_gui, gui_members, gui_target, archive_name="gui")
    check_cancel()

    tag = hashlib.sha1(f"{unit}|{plan['row']}|{time.time()}".encode("utf-8")).hexdigest()[:10]
    pid_aces = f"nuclear-loadout-tool-{tag}-aces"
    pid_gui = f"nuclear-loadout-tool-{tag}-gui"
    aces_patch = out_dir / f"nuclear-loadout-tool-{tag}-aces-1.0.0.woppatch"
    gui_patch = out_dir / f"nuclear-loadout-tool-{tag}-gui-1.0.0.woppatch"
    readme = None
    if not COMPOSE_MODE:
        readme = out_dir / "patch-README.md"
        readme.write_text(f"""Nuclear Loadout Tool generated patch
Unit: {unit} ({UNIT_NAMES.get(unit, unit)})
Loadout row: {plan['row']}
Label: {plan['label']}
Mounts:
""" + "\n".join(f"- slot {m['slot']}: {m['weapon']} (preset {m['preset']}, donor {m['donor']}, component {m['component']})" for m in plan["mounts"]) + "\n",
            encoding="utf-8", newline="\n")
    aces_manifest = gui_manifest = None
    if not COMPOSE_MODE:
        aces_manifest = _build_patch_from_state(
            GAME / "client" / "aces.vromfs.bin", base_aces, aces_members, aces_patch,
            patch_id=pid_aces, name="Nuclear Loadout Tool (ACES)",
            version="1.0.0", description=f"{unit}: {plan['row']}",
            readme_path=readme, archive_name="aces",
        )
        gui_manifest = _build_patch_from_state(
            GAME / "client" / "gui.vromfs.bin", base_gui, gui_members, gui_patch,
            patch_id=pid_gui, name="Nuclear Loadout Tool (GUI)",
            version="1.0.0", description=f"{unit}: {plan['row']}",
            readme_path=readme, archive_name="gui",
        )
    info = {
        "ok": True,
        "manifestSchema": 2,
        "unit": unit,
        "row": plan["row"],
        "label": plan["label"],
        "mounts": [{k: m[k] for k in ("slot", "weapon", "preset", "donor", "component", "count", "label", "variant", "variantMember")} for m in plan["mounts"]],
        "totals": plan["totals"],
        "warnings": plan["warnings"],
        # All manifest paths are portable: outDir is relative to the tool
        # directory and the files are relative to outDir.
        "outDir": portable_path(out_dir),
        "acesPatch": aces_patch.name,
        "guiPatch": gui_patch.name,
        "entitlement": "weapon-entitlements.json",
        "acesTargetSHA256": (aces_target_img.sha256 if aces_target_img else
                             ((aces_manifest or {}).get("result") or {}).get("archiveSHA256", "")),
        "guiTargetSHA256": (gui_target_img.sha256 if gui_target_img else
                            ((gui_manifest or {}).get("result") or {}).get("archiveSHA256", "")),
        "acesPatchSHA256": sha256_file(aces_patch) if aces_patch and aces_patch.exists() else "",
        "guiPatchSHA256": sha256_file(gui_patch) if gui_patch and gui_patch.exists() else "",
        "entitlementSHA256": sha256_bytes(ent_text.encode("utf-8")),
        "addedAces": added,
    }
    lang_names = {}
    for m in plan["mounts"]:
        if m.get("variant") and m.get("variantMember"):
            stem = Path(m["variantMember"]).stem
            label = str(
                m.get("variantLabel") or plan.get("label") or m.get("label") or pretty_name(stem)
            ).strip()
            if label:
                lang_names[stem] = label
    info["langNames"] = lang_names
    if COMPOSE_MODE:
        info["_composeAcesTarget"] = str(aces_target)
        info["_composeGuiTarget"] = str(gui_target)
        info["_entText"] = ent_text
    # Store metadata for install/rollback.
    if not COMPOSE_MODE:
        (out_dir / "tool-manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not COMPOSE_MODE:
        _ensure_info_lang_patch(info)
    return info


# ---------------------------------------------------------------------------
# Install / rollback
# ---------------------------------------------------------------------------
def _war_thunder_window_open():
    """True only for a real game window, never a browser tab or launcher."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.c_wchar_p,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        found = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, _lparam):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                t = (buf.value or "").strip().lower()
                # The game window is "War Thunder (...)" or exactly "War Thunder".
                # Browser tabs such as "War Thunder Offline ..." must not count.
                if t == "war thunder" or t.startswith("war thunder ("):
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value:
                        handle = kernel32.OpenProcess(0x1000, False, pid.value)
                        if handle:
                            try:
                                path = ctypes.create_unicode_buffer(1024)
                                size = wintypes.DWORD(len(path))
                                if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                                    if Path(path.value).name.lower() in (
                                        "aces.exe", "warthunder.exe", "warthunder_x64.exe"
                                    ):
                                        found.append(buf.value)
                                        return False
                            finally:
                                kernel32.CloseHandle(handle)
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return bool(found)
    except Exception:
        return False


def game_running():
    # On Windows, enumerate processes with the Toolhelp API. This works even
    # when the core was started with CREATE_NO_WINDOW / from a GUI process,
    # where `tasklist` can come back empty. Fall back to tasklist (absolute path)
    # and sample several times so a transient miss never allows an install.
    if os.name == "nt":
        api_ok = False
        try:
            import ctypes
            from ctypes import wintypes
            TH32CS_SNAPPROCESS = 0x00000002

            class PROCESSENTRY32W(ctypes.Structure):
                _fields_ = [
                    ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
                ]

            k32 = ctypes.windll.kernel32
            k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if snap and snap != wintypes.HANDLE(-1).value:
                try:
                    api_ok = True
                    entry = PROCESSENTRY32W()
                    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
                    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
                    ok = k32.Process32FirstW(snap, ctypes.byref(entry))
                    while ok:
                        if (entry.szExeFile or "").lower() == "aces.exe":
                            return True
                        ok = k32.Process32NextW(snap, ctypes.byref(entry))
                finally:
                    k32.CloseHandle(snap)
        except Exception:
            pass
        # A successful Toolhelp snapshot is authoritative; don't spawn a
        # slow tasklist.exe three times just to confirm that aces.exe is absent.
        if api_ok:
            return False
    tasklist = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe")
    if not os.path.exists(tasklist):
        tasklist = "tasklist"
    for attempt in range(3):
        try:
            out = subprocess.run([tasklist, "/NH", "/FO", "CSV", "/FI", "IMAGENAME eq aces.exe"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
            if "aces.exe" in (out.stdout or "").lower():
                return True
        except Exception:
            pass
        if attempt < 2:
            time.sleep(0.35)
    return _war_thunder_window_open()


def wop_cmd():
    if WOP_DIR is None:
        raise RuntimeError("尚未指定 PatchLoader 目录")
    return str(TOOL_DIR / "loader_bridge.py")


def run_wop(args, timeout=600):
    p = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", wop_cmd(), str(WOP_DIR), "--project-root", str(GAME)] + list(args),
        cwd=str(GAME), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    if p.returncode != 0:
        raise RuntimeError("WOP failed: " + (p.stdout or "")[-1500:] + "\n" + (p.stderr or "")[-1500:])
    return p.stdout


def _backup_game_rels(extra=()):
    rels = [
        "client/gui.vromfs.bin", "client/aces.vromfs.bin", "client/lang.vromfs.bin",
        "data/weapon-entitlements.json", "data/client-build.json",
        "data/patchloader-status.json",
        "work/mod-runtime/registry.json", "work/mod-runtime/rebuild-state.json",
    ]
    try:
        rel = base_aces_path().resolve().relative_to(GAME.resolve()).as_posix()
        rels.append(rel)
    except Exception:
        pass
    for r in extra:
        if r not in rels:
            rels.append(r)
    return rels


def create_backup(extra_game_rels=()):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIR / f"nuke-tool-{stamp}"
    n = 2
    while backup.exists():
        backup = BACKUP_DIR / f"nuke-tool-{stamp}-{n}"
        n += 1
    backup.mkdir(parents=True, exist_ok=True)
    game_files = []
    managed = _backup_game_rels(extra_game_rels)
    for rel in managed:
        src = GAME / rel
        if src.exists():
            dst = backup / "game" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            game_files.append(rel)
    wop_files = []
    wop_managed = ["patches.json"]
    state = WOP_DIR / "patches.json"
    if state.exists():
        dst = backup / "wop" / "patches.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(state, dst)
        wop_files.append("patches.json")
    active_patch_backup = backup / "active-patches"
    active_patches_saved = False
    if ACTIVE_PATCH_DIR.is_dir():
        shutil.copytree(ACTIVE_PATCH_DIR, active_patch_backup)
        active_patches_saved = True
    meta = {
        "schema": "nuke-tool-backup/3",
        "clientVersion": CLIENT_VERSION,
        "createdAt": datetime.now().isoformat(timespec="seconds"),
        "gameFiles": game_files,
        "gameManaged": managed,
        "wopFiles": wop_files,
        "wopManaged": wop_managed,
        "activePatches": active_patches_saved,
    }
    (backup / "backup.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return backup


def restore_backup(backup: Path):
    meta_path = backup / "backup.json"
    count = 0
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
        except Exception:
            meta = {}
        if meta.get("schema") != "nuke-tool-backup/3" or meta.get("clientVersion") != CLIENT_VERSION:
            raise ValueError("拒绝恢复其他版本的备份。")
        for key, allowed in (("gameFiles", _backup_game_rels()), ("gameManaged", _backup_game_rels()),
                             ("wopFiles", ["patches.json"]), ("wopManaged", ["patches.json"])):
            if not set(meta.get(key) or []).issubset(allowed):
                raise ValueError("备份包含非挂载工具管理的文件。")
        for rel in meta.get("gameFiles") or []:
            src = backup / "game" / rel
            if src.is_file():
                dst = GAME / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                count += 1
        restored = set(meta.get("gameFiles") or [])
        for rel in meta.get("gameManaged") or []:
            if rel not in restored:
                dst = GAME / rel
                if dst.is_file():
                    dst.unlink()
                    count += 1
        for rel in meta.get("wopFiles") or []:
            src = backup / "wop" / rel
            if src.is_file():
                dst = WOP_DIR / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                count += 1
        restored_w = set(meta.get("wopFiles") or [])
        for rel in meta.get("wopManaged") or []:
            if rel not in restored_w:
                dst = WOP_DIR / rel
                if dst.is_file():
                    dst.unlink()
                    count += 1
        if meta.get("activePatches") and (backup / "active-patches").is_dir():
            if ACTIVE_PATCH_DIR.exists():
                shutil.rmtree(ACTIVE_PATCH_DIR)
            shutil.copytree(backup / "active-patches", ACTIVE_PATCH_DIR)
            count += 1
        return count
    raise ValueError("缺少本版备份清单，拒绝恢复。")


def _loader_baseline(archive: str, capture: bool = False) -> dict:
    rec = WOP.get_baseline(archive)
    if rec:
        if rec.get("clientVersion") != CLIENT_VERSION:
            raise ValueError(f"{archive}: PatchLoader 基线版本不匹配。")
        return rec
    state = _load_wop_state()
    if _enabled(state, archive):
        raise ValueError(f"{archive}: 已有启用补丁却没有基线，请先在 PatchLoader 中修复。")
    problems = _wop_is_clean(state, (archive,))
    if problems:
        raise ValueError("；".join(problems))
    path = WOP.target_archive_path(GAME, archive)
    if not capture:
        return {"path": path, "clientVersion": CLIENT_VERSION}
    WOP.capture_baseline(path, archive, project_root=GAME)
    return WOP.get_baseline(archive)


def _prepare_install():
    for archive in ("aces", "gui", "lang"):
        _loader_baseline(archive, capture=True)


def _stage_patch_for_wop(patch: Path) -> Path:
    """Copy a generated patch under the WOP project root so WOP stores a
    relative path in patches.json instead of an absolute user path."""
    ACTIVE_PATCH_DIR.mkdir(parents=True, exist_ok=True)
    dst = ACTIVE_PATCH_DIR / patch.name
    if patch.resolve() != dst.resolve():
        temp = dst.with_name(dst.name + f".tmp-{os.getpid()}")
        shutil.copy2(patch, temp)
        os.replace(temp, dst)
    return dst


def install_built(info: dict):
    if game_running():
        raise RuntimeError("游戏正在运行，请先完全退出游戏再安装。")
    check_cancel()
    _prepare_install()
    backup = create_backup()
    entitlement = _file_from_info(info, "entitlement")
    aces_patch = _file_from_info(info, "acesPatch")
    gui_patch = _file_from_info(info, "guiPatch")
    try:
        check_cancel()
        shutil.copy2(entitlement, GAME / "data" / "weapon-entitlements.json")
        aces_patch = _stage_patch_for_wop(aces_patch)
        gui_patch = _stage_patch_for_wop(gui_patch)
        run_wop(["enable", "--archive", "aces", "--patch", str(aces_patch)])
        run_wop(["enable", "--archive", "gui", "--patch", str(gui_patch)])
        run_wop(["sync", "--archive", "aces", "--install", "--game-root", str(GAME)])
        check_cancel()
        run_wop(["sync", "--archive", "gui", "--install", "--game-root", str(GAME)])
        check_cancel()
        lang_patch = _ensure_info_lang_patch(info)
        if lang_patch:
            lang_patch = _stage_patch_for_wop(lang_patch)
            state = _load_wop_state()
            non_tool = []
            for e in _enabled(state, "lang"):
                if _is_tool_patch(e):
                    continue
                p = _resolve_wop_entry_path(e)
                if not p.is_file():
                    raise ValueError(f"WOP 启用的 lang 补丁文件不存在: {p}")
                non_tool.append(p)
            non_tool.append(lang_patch)
            _set_wop_state("lang", non_tool)
            run_wop(["sync", "--archive", "lang", "--install", "--game-root", str(GAME)])
            check_cancel()
        else:
            state_now = _load_wop_state()
            if any(_is_tool_patch(e) for e in _enabled(state_now, "lang")):
                _reset_lang_to_base()
    except Exception:
        restore_backup(backup)
        raise
    return {"ok": True, "backup": str(backup), "needsRestart": True}


def rollback(backup_dir: str = ""):
    if game_running():
        raise RuntimeError("游戏正在运行，请先完全退出游戏再回滚。")
    if not backup_dir:
        cands = [p for p in BACKUP_DIR.glob("nuke-tool-*") if p.is_dir()]
        cands = sorted(set(cands), key=lambda p: (p.stat().st_mtime, p.name))
        if not cands:
            raise RuntimeError("没有找到 nuke-tool-* 备份")
        backup = cands[-1]
    else:
        backup = (TOOL_DIR / backup_dir).resolve()
    if backup.resolve().parent != BACKUP_DIR.resolve():
        raise ValueError("只能恢复本工具 runtime/backups 中的备份。")
    if not backup.exists():
        raise RuntimeError(f"备份不存在: {backup}")
    count = restore_backup(backup)
    return {"ok": True, "backup": str(backup), "restored": count, "needsRestart": True}


def status():
    ent = GAME / "data" / "weapon-entitlements.json"
    state = WOP_DIR / "patches.json"
    base_aces = base_aces_path()
    return {"ok": True, "gameRoot": str(GAME), "gameRunning": game_running(),
            "patchLoaderDir": str(BUNDLED_LOADER_DIR), "patchStateDir": str(WOP_DIR), "workDir": str(WORK_DIR),
            "outputDir": portable_path(OUTPUT_ROOT),
            "gameCheck": game_check_debug(),
            "cache": cache_summary(),
            "guiSHA256": sha256_file(GAME / "client" / "gui.vromfs.bin"),
            "acesSHA256": sha256_file(GAME / "client" / "aces.vromfs.bin"),
            "baseAcesSHA256": sha256_file(base_aces) if base_aces.exists() else "",
            "entitlementSHA256": sha256_file(ent) if ent.exists() else "",
            "wopStateExists": state.exists()}


def game_check_debug():
    """Small diagnostic payload for the GUI status call (no secrets)."""
    out = {"pid": os.getpid(), "ppid": os.getppid(), "session": os.environ.get("SESSIONNAME", ""),
           "arch": f"{sys.maxsize > 2**32 and '64' or '32'}bit"}
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            sid = wintypes.DWORD()
            k32.ProcessIdToSessionId(k32.GetCurrentProcessId(), ctypes.byref(sid))
            out["sessionId"] = sid.value
            TH32CS_SNAPPROCESS = 0x2

            class PE(ctypes.Structure):
                _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                            ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                            ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]
            k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            names = []
            if snap and snap != wintypes.HANDLE(-1).value:
                try:
                    e = PE(); e.dwSize = ctypes.sizeof(PE)
                    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PE)]
                    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PE)]
                    ok = k32.Process32FirstW(snap, ctypes.byref(e))
                    while ok:
                        names.append(e.szExeFile)
                        ok = k32.Process32NextW(snap, ctypes.byref(e))
                finally:
                    k32.CloseHandle(snap)
            out["snapshotCount"] = len(names)
            out["snapshotAces"] = [n for n in names if "aces" in (n or "").lower()][:5]
            out["snapshotSample"] = names[:24]
        except Exception as e:
            out["ctypesError"] = repr(e)
        try:
            user32 = ctypes.windll.user32
            titles = []
            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def _cb(hwnd, lparam):
                n = user32.GetWindowTextLengthW(hwnd)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    t = buf.value
                    if t:
                        titles.append(t)
                return True
            user32.EnumWindows(WNDENUMPROC(_cb), 0)
            out["windows"] = [t for t in titles if any(k in t.lower() for k in ("war thunder", "wop", "aces", "launcher"))][:8]
            out["windowCount"] = len(titles)
        except Exception as e:
            out["windowError"] = repr(e)
        try:
            tl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe")
            p = subprocess.run([tl, "/NH", "/FO", "CSV", "/FI", "IMAGENAME eq aces.exe"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
            out["tasklist"] = (p.stdout or "").strip()[:300]
            out["tasklistRC"] = p.returncode
        except Exception as e:
            out["tasklistError"] = repr(e)
    return out


# ---------------------------------------------------------------------------
# Library: weapon mounts (weapon variants + multi-aircraft/slot bindings)
# ---------------------------------------------------------------------------
def _lib_dirs():
    LIB_WEAPONS_DIR.mkdir(parents=True, exist_ok=True)
    LIB_WEAPON_FILES.mkdir(parents=True, exist_ok=True)
    LIB_LOADOUTS_DIR.mkdir(parents=True, exist_ok=True)


def _now_iso():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def resolve_mount_weapon(mount: dict):
    """Resolve a library mount's base weapon + variant into concrete data."""
    base = str(mount.get("baseWeapon") or "").strip()
    if not base:
        raise ValueError("未选择基础武器")
    wi = weapon_info(base)
    if not wi.get("ok"):
        raise ValueError(wi.get("error", "基础武器不存在"))
    info = dict(wi["info"])
    folder = info["folder"]
    raw_variant = dict(mount.get("variant") or {})
    enabled = bool(raw_variant.get("enabled"))
    variant_member = ""
    variant_text = None
    applied = {}
    use_info = dict(info)
    variant = raw_variant
    if enabled:
        vname = sanitize(raw_variant.get("name") or (info["stem"] + "_variant"), "variant")
        vpath = f"gamedata/weapons/{folder}/{vname}.blk"
        variant = dict(raw_variant)
        variant["name"] = vname
        if variant.get("yield") not in (None, "") and "nuke" not in (info.get("iconType") or "").lower():
            yv = float(variant["yield"])
            if not variant.get("iconType"):
                variant["iconType"] = (
                    nuclear_icon_for(yv) if variant.get("nuclearConversion")
                    else ("bombs_heavy_nuke" if yv > 100 else "bombs_heavy_middle_nuke")
                )
        base_text = _aces_member_text(base.lower())
        if base_text is None:
            raise ValueError(f"无法读取基础武器: {base}")
        new_text, applied = apply_variant(base_text, folder, variant)
        use_info = parse_weapon_text(new_text, folder, vname, vpath)
        if not variant.get("fieldEdits"):
            if variant.get("yield") not in (None, ""):
                y = float(variant["yield"])
                use_info["yield"] = y
                use_info["totalNuclearYield"] = y
                if not use_info.get("iconType") or "nuke" not in (use_info.get("iconType") or "").lower():
                    use_info["iconType"] = "bombs_heavy_nuke" if y > 100 else "bombs_heavy_middle_nuke"
                use_info["nuclear"] = True
                use_info["weaponDamage"] = default_damage(y, folder)
                use_info["image"] = variant.get("image") or default_image(y, folder)
            for k in ("weaponDamage", "image", "iconType"):
                if variant.get(k) not in (None, ""):
                    if k == "weaponDamage" and variant.get("nuclearConversion"):
                        continue
                    use_info[k] = int(variant[k]) if k == "weaponDamage" else str(variant[k])
            if variant.get("mass") not in (None, ""):
                use_info["mass"] = float(variant["mass"])
        variant_member = vpath
        variant_text = new_text
    return {
        "baseWeapon": base,
        "folder": folder,
        "info": use_info,
        "baseInfo": info,
        "variant": variant,
        "variantEnabled": enabled,
        "variantMember": variant_member,
        "variantText": variant_text,
        "variantApplied": applied,
        "component": f"{folder}_{use_info['stem']}",
        "weaponKey": weapon_key(use_info["stem"]),
        "name": str(variant.get("label") or mount.get("name") or pretty_name(use_info["stem"])),
    }


def weapon_mount_list():
    _lib_dirs()
    mounts = []
    for p in sorted(LIB_WEAPONS_DIR.glob("*.json")):
        try:
            m = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        binds = m.get("bindings") or []
        mounts.append({
            "id": m.get("id", p.stem),
            "name": m.get("name", p.stem),
            "baseWeapon": m.get("baseWeapon", ""),
            "draft": bool(m.get("draft")),
            "variantEnabled": bool((m.get("variant") or {}).get("enabled")),
            "variantName": (m.get("variant") or {}).get("name", ""),
            "bindings": binds,
            "bindingCount": len(binds),
            "units": sorted(set(b.get("unit", "") for b in binds if b.get("unit"))),
            "updatedAt": m.get("updatedAt", ""),
        })
    return {"ok": True, "mounts": mounts, "dir": str(LIB_WEAPONS_DIR)}


def weapon_mount_get(mount_id: str):
    _lib_dirs()
    p = LIB_WEAPONS_DIR / f"{sanitize(mount_id, '')}.json"
    if not p.exists():
        raise ValueError(f"武器挂载不存在: {mount_id}")
    return {"ok": True, "mount": json.loads(p.read_text("utf-8"))}


def blk_fields(data: dict):
    """Return all scalar BLK fields of a mount's base+structured variant.

    ``baseline`` is the BLK before fieldEdits; ``fields`` includes fieldEdits.
    The GUI field editor edits ``fields`` and stores differences as fieldEdits.
    """
    base = str(data.get("baseWeapon") or "").strip()
    if not base:
        raise ValueError("请选择基础武器")
    wi = weapon_info(base)
    if not wi.get("ok"):
        raise ValueError(wi.get("error", "基础武器不存在"))
    info = wi["info"]
    folder = info["folder"]
    variant = dict(data.get("variant") or {})
    vname = sanitize(variant.get("name") or (info["stem"] + "_variant"), "variant")
    enabled = bool(variant.get("enabled"))
    variant["name"] = vname
    base_variant = {k: v for k, v in variant.items() if k != "fieldEdits"}
    if enabled:
        resolved = resolve_mount_weapon({
            "baseWeapon": base, "variant": base_variant, "name": str(data.get("name") or ""),
        })
        baseline_text = resolved.get("variantText") or ""
    else:
        baseline_text = _aces_member_text(base.lower()) or ""
    if not baseline_text:
        raise ValueError("无法读取基础武器 BLK")
    edits = variant.get("fieldEdits") or {}
    effective_text = apply_field_edits(baseline_text, edits) if edits else baseline_text
    baseline_doc = parse_blk_fields(baseline_text)
    effective_doc = parse_blk_fields(effective_text)
    use_info = parse_weapon_text(effective_text, folder, vname, "")
    blocks = [{"path": "", "label": "(根)"}]
    seen_blocks = set()
    for block in sorted(baseline_doc["blocks"], key=lambda b: b["start"]):
        path = ".".join(block["path"])
        if path and path not in seen_blocks:
            seen_blocks.add(path)
            blocks.append({"path": path, "label": path})
    def pack(fields):
        return [{
            "ident": f["ident"], "path": ".".join(f["path"]), "block": f["block"],
            "key": f["key"], "type": f["type"], "value": f["value"],
            "indent": f["indent"], "occ": f["occ"],
        } for f in fields]
    return {
        "ok": True, "baseWeapon": base, "folder": folder,
        "variantName": vname, "variantEnabled": enabled,
        "baseline": pack(baseline_doc["fields"]),
        "fields": pack(effective_doc["fields"]),
        "blocks": blocks,
        "fieldEdits": edits,
        "info": {
            "yield": use_info.get("yield"), "nuclear": use_info.get("nuclear"),
            "totalNuclearYield": use_info.get("totalNuclearYield"),
            "mass": use_info.get("mass"), "iconType": use_info.get("iconType"),
            "weaponDamage": use_info.get("weaponDamage"),
        },
    }


def weapon_mount_new(data: dict | None = None):
    """Create an immediately visible draft wm record in the library."""
    _lib_dirs()
    data = data or {}
    requested = str(data.get("name") or "").strip()
    if requested:
        name = requested
        base_id = _id_from_custom_name(name, "wm_")
        vid = base_id
        n = 2
        while (LIB_WEAPONS_DIR / f"{vid}.json").exists():
            vid = f"{base_id}_{n}"
            n += 1
    else:
        existing_names = {m.get("name") for m in weapon_mount_list()["mounts"]}
        n = 1
        while True:
            vid = f"wm_new_{n}"
            name = f"新武器挂载 {n}"
            if not (LIB_WEAPONS_DIR / f"{vid}.json").exists() and name not in existing_names:
                break
            n += 1
    now = _now_iso()
    mount = {
        "id": vid,
        "name": name,
        "label": name,
        "baseWeapon": "",
        "folder": "",
        "variant": {"enabled": True, "name": "", "label": ""},
        "variantEnabled": True,
        "variantName": "",
        "variantFile": "",
        "component": "",
        "weaponKey": "",
        "bindings": [],
        "draft": True,
        "createdAt": now,
        "updatedAt": now,
    }
    (LIB_WEAPONS_DIR / f"{vid}.json").write_text(
        json.dumps(mount, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"ok": True, "mount": mount, "dir": str(LIB_WEAPONS_DIR)}


def weapon_mount_save(data: dict):
    _lib_dirs()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("请填写武器挂载名称")
    base = str(data.get("baseWeapon") or "").strip()
    if not base:
        raise ValueError("请选择基础武器")
    resolved = resolve_mount_weapon({"baseWeapon": base, "variant": data.get("variant") or {}, "name": name})
    variant = resolved["variant"]
    vid = sanitize(data.get("id") or "", "")
    existing = None
    if vid and (LIB_WEAPONS_DIR / f"{vid}.json").exists():
        existing = json.loads((LIB_WEAPONS_DIR / f"{vid}.json").read_text("utf-8"))
    if not vid:
        base_id = _id_from_custom_name(name, "wm_")
        vid = base_id
        n = 2
        while (LIB_WEAPONS_DIR / f"{vid}.json").exists():
            vid = f"{base_id}_{n}"
            n += 1
    # Validate variant filename uniqueness across mounts.
    vname = variant.get("name", "") if resolved["variantEnabled"] else ""
    if vname:
        for other in weapon_mount_list()["mounts"]:
            if other["id"] != vid and other.get("variantName") == vname:
                raise ValueError(f"变体文件名已被另一个武器挂载使用: {vname}")
    bindings = []
    seen = set()
    for raw in data.get("bindings") or []:
        unit = str(raw.get("unit") or "").strip()
        try:
            slot = int(raw.get("slot"))
        except Exception:
            raise ValueError("绑定缺少有效槽位")
        if not unit:
            raise ValueError("绑定缺少机型")
        key = (unit, slot)
        if key in seen:
            raise ValueError(f"重复绑定: {unit} 槽 {slot}")
        seen.add(key)
        b = {"unit": unit, "slot": slot, "donor": str(raw.get("donor") or "").strip()}
        for k in ("preset", "trigger", "emitter"):
            if str(raw.get(k) or "").strip():
                b[k] = str(raw[k]).strip()
        nd = _parse_nodes(raw.get("nodes"))
        if nd:
            b["nodes"] = nd
        for k in ("bullets", "machLimit"):
            if raw.get(k) not in (None, ""):
                b[k] = raw[k]
        for k in ("external", "separate"):
            v = _as_bool(raw.get(k), None)
            if v is not None:
                b[k] = v
        bindings.append(b)
    tag = " ".join(f"{b['unit']}:{b['slot']}" for b in bindings[:2])
    mount = {
        "id": vid,
        "name": name,
        "label": str(data.get("label") or variant.get("label") or name).strip(),
        "baseWeapon": base,
        "folder": resolved["folder"],
        "variant": variant,
        "variantEnabled": resolved["variantEnabled"],
        "variantName": vname,
        "variantFile": f"library/weapons/files/{vname}.blk" if vname else "",
        "component": resolved["component"],
        "weaponKey": resolved["weaponKey"],
        "bindings": bindings,
        "createdAt": (existing or {}).get("createdAt") or _now_iso(),
        "updatedAt": _now_iso(),
    }
    if vname:
        (LIB_WEAPON_FILES / f"{vname}.blk").write_text(resolved["variantText"], encoding="utf-8", newline="\n")
    (LIB_WEAPONS_DIR / f"{vid}.json").write_text(
        json.dumps(mount, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "mount": mount, "dir": str(LIB_WEAPONS_DIR)}


def weapon_mount_delete(mount_id: str):
    _lib_dirs()
    p = LIB_WEAPONS_DIR / f"{sanitize(mount_id, '')}.json"
    if not p.exists():
        raise ValueError(f"武器挂载不存在: {mount_id}")
    try:
        mount_data = json.loads(p.read_text("utf-8"))
    except Exception:
        mount_data = {}
    vname = str((mount_data.get("variant") or {}).get("name") or mount_data.get("variantName") or "")
    p.unlink()
    queue_removed = _remove_queue_reference("mount", mount_id)
    variant_removed = False
    if vname:
        in_use = False
        for other in LIB_WEAPONS_DIR.glob("*.json"):
            try:
                txt = other.read_text("utf-8")
            except Exception:
                continue
            if f'"{vname}"' in txt:
                in_use = True
                break
        if not in_use:
            for lo in LIB_LOADOUTS_DIR.glob("*.json"):
                try:
                    if vname in lo.read_text("utf-8"):
                        in_use = True
                        break
                except Exception:
                    continue
        if not in_use:
            vf = LIB_WEAPON_FILES / f"{vname}.blk"
            if vf.is_file():
                vf.unlink()
                variant_removed = True
    return {"ok": True, "deleted": mount_id, "queueRemoved": queue_removed, "variantFileRemoved": variant_removed}


def weapon_mount_copy(mount_id: str, name: str = ""):
    """Clone a saved wm into a new wm with unique id/variant filename + bindings."""
    src = weapon_mount_get(mount_id)["mount"]
    if not src.get("baseWeapon"):
        raise ValueError("草稿武器挂载没有基础武器，不能复制")
    new_name = str(name or "").strip() or (str(src.get("name") or "武器挂载") + " 副本")
    base_id = _id_from_custom_name(new_name, "wm_")
    new_id = base_id
    n = 2
    while (LIB_WEAPONS_DIR / f"{new_id}.json").exists():
        new_id = f"{base_id}_{n}"
        n += 1
    variant = json.loads(json.dumps(src.get("variant") or {}, ensure_ascii=False))
    if variant.get("enabled"):
        old_vname = str(variant.get("name") or "").strip()
        if old_vname:
            used = {str(m.get("variantName") or "") for m in weapon_mount_list()["mounts"]}
            base_vname = sanitize(old_vname + "_copy", "variant")
            new_vname = base_vname
            vn = 2
            while new_vname in used:
                new_vname = f"{base_vname}_{vn}"
                vn += 1
            variant["name"] = new_vname
        variant["name"] = sanitize(variant.get("name") or "", "variant")
    return weapon_mount_save({
        "id": new_id,
        "name": new_name,
        "label": new_name,
        "baseWeapon": src.get("baseWeapon"),
        "variant": variant,
        "bindings": json.loads(json.dumps(src.get("bindings") or [], ensure_ascii=False)),
    })


def loadout_list():
    _lib_dirs()
    rows = []
    for p in sorted(LIB_LOADOUTS_DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        rows.append({
            "id": d.get("id", p.stem), "name": d.get("name", p.stem),
            "unit": d.get("unit", ""), "row": d.get("row", ""),
            "draft": bool(d.get("draft")),
            "mountCount": len(d.get("mounts") or []) or (1 if d.get("whole") else 0),
            "whole": bool(d.get("whole")),
            "wholePreset": (d.get("whole") or {}).get("preset", ""),
            "updatedAt": d.get("updatedAt", ""),
        })
    return {"ok": True, "loadouts": rows, "dir": str(LIB_LOADOUTS_DIR)}


def loadout_get(loadout_id: str):
    _lib_dirs()
    p = LIB_LOADOUTS_DIR / f"{sanitize(loadout_id, '')}.json"
    if not p.exists():
        raise ValueError(f"挂载方案不存在: {loadout_id}")
    return {"ok": True, "loadout": json.loads(p.read_text("utf-8"))}


def loadout_new(data: dict | None = None):
    """Create an immediately visible draft loadout scheme for the target unit."""
    _lib_dirs()
    data = data or {}
    unit = str(data.get("unit") or "").strip()
    if not unit:
        raise ValueError("请先选择机型，再新建挂载方案")
    unit_name = str(data.get("unitName") or unit).strip()
    requested = str(data.get("name") or "").strip()
    if requested:
        name = requested
        base_id = _id_from_custom_name(name, "lo_")
        vid = base_id
        n = 2
        while (LIB_LOADOUTS_DIR / f"{vid}.json").exists():
            vid = f"{base_id}_{n}"
            n += 1
    else:
        existing_names = {lo.get("name") for lo in loadout_list()["loadouts"]}
        n = 1
        while True:
            vid = f"lo_new_{n}"
            name = f"新挂载方案 {n}"
            if not (LIB_LOADOUTS_DIR / f"{vid}.json").exists() and name not in existing_names:
                break
            n += 1
    now = _now_iso()
    row = _unique_loadout_row(unit, str(data.get("row") or "").strip())
    label = str(data.get("label") or "").strip() or f"{unit_name} 自定义挂载"
    scheme = {
        "id": vid,
        "name": name,
        "unit": unit,
        "row": row,
        "label": label,
        "mounts": [],
        "options": {"stripReqModification": True},
        "draft": True,
        "createdAt": now,
        "updatedAt": now,
    }
    (LIB_LOADOUTS_DIR / f"{vid}.json").write_text(
        json.dumps(scheme, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"ok": True, "loadout": scheme, "dir": str(LIB_LOADOUTS_DIR)}


def loadout_save(data: dict):
    _lib_dirs()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("请填写挂载方案名称")
    unit = str(data.get("unit") or "").strip()
    if not unit:
        raise ValueError("挂载方案缺少机型")
    mounts = data.get("mounts")
    whole = data.get("whole") if isinstance(data.get("whole"), dict) else None
    if whole and whole.get("preset"):
        if not isinstance(whole.get("replacements"), list) or not whole["replacements"]:
            raise ValueError("整机挂载至少需要一个武器替换项")
        if mounts:
            raise ValueError("整机挂载与逐槽位挂点不能同时保存")
        mounts = []
    else:
        whole = None
        if not isinstance(mounts, list) or not mounts:
            raise ValueError("挂载方案至少需要一个挂点或整机挂载")
        for m in mounts:
            if not isinstance(m, dict):
                raise ValueError("挂载方案包含无效挂点")
            try:
                int(m.get("slot"))
            except Exception:
                raise ValueError("挂载方案包含缺少有效槽位的挂点")
            if not str(m.get("weapon") or "").strip():
                raise ValueError("挂载方案包含缺少武器的挂点")
    lid = sanitize(data.get("id") or "", "")
    existing = None
    if lid and (LIB_LOADOUTS_DIR / f"{lid}.json").exists():
        existing = json.loads((LIB_LOADOUTS_DIR / f"{lid}.json").read_text("utf-8"))
    if not lid:
        base_id = _id_from_custom_name(name, "lo_")
        lid = base_id
        n = 2
        while (LIB_LOADOUTS_DIR / f"{lid}.json").exists():
            lid = f"{base_id}_{n}"
            n += 1
    if whole:
        row = str(whole.get("preset") or data.get("row") or "").strip()
    else:
        row = _unique_loadout_row(
            unit, str(data.get("row") or "").strip(),
            exclude_id=lid if existing else "",
        )
    scheme = {
        "id": lid, "name": name, "unit": unit,
        "row": row,
        "label": str(data.get("label") or "").strip(),
        "mounts": mounts,
        "options": data.get("_options") or {"stripReqModification": True},
        "createdAt": (existing or {}).get("createdAt") or _now_iso(),
        "updatedAt": _now_iso(),
    }
    if whole:
        scheme["whole"] = json.loads(json.dumps(whole, ensure_ascii=False))
    (LIB_LOADOUTS_DIR / f"{lid}.json").write_text(
        json.dumps(scheme, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "loadout": scheme, "dir": str(LIB_LOADOUTS_DIR)}


def loadout_delete(loadout_id: str):
    _lib_dirs()
    p = LIB_LOADOUTS_DIR / f"{sanitize(loadout_id, '')}.json"
    if not p.exists():
        raise ValueError(f"挂载方案不存在: {loadout_id}")
    p.unlink()
    queue_removed = _remove_queue_reference("loadout", loadout_id)
    return {"ok": True, "deleted": loadout_id, "queueRemoved": queue_removed}


def loadout_copy(loadout_id: str, name: str = ""):
    """Clone a saved lo into a new lo (same mounts/options, new lo id/name)."""
    src = loadout_get(loadout_id)["loadout"]
    new_name = str(name or "").strip() or (str(src.get("name") or "挂载方案") + " 副本")
    base_id = _id_from_custom_name(new_name, "lo_")
    new_id = base_id
    n = 2
    while (LIB_LOADOUTS_DIR / f"{new_id}.json").exists():
        new_id = f"{base_id}_{n}"
        n += 1
    data = {
        "id": new_id,
        "name": new_name,
        "label": new_name,
        "unit": src.get("unit", ""),
        "row": src.get("row", ""),
        "mounts": json.loads(json.dumps(src.get("mounts") or [], ensure_ascii=False)),
        "_options": json.loads(json.dumps(src.get("options") or {"stripReqModification": True}, ensure_ascii=False)),
    }
    if src.get("whole"):
        data["whole"] = json.loads(json.dumps(src["whole"], ensure_ascii=False))
    return loadout_save(data)


def library_info():
    _lib_dirs()
    return {"ok": True, "dir": str(LIB_DIR),
            "weaponsDir": str(LIB_WEAPONS_DIR), "weaponFilesDir": str(LIB_WEAPON_FILES),
            "loadoutsDir": str(LIB_LOADOUTS_DIR),
            "weaponMounts": len(weapon_mount_list()["mounts"]),
            "loadouts": len(loadout_list()["loadouts"])}


def _custom_gui_helper(plan: dict):
    """Squirrel plugin for custom-editor-only mounts (no standard loadout row)."""
    signature = []
    for g in plan["groups"]:
        for m in g["mounts"]:
            signature.append(
                f"{g['unit']}|{m.get('slot')}|{m.get('preset')}|{m.get('component')}"
            )
    tag = hashlib.sha1(("|".join(signature) + "|custom").encode("utf-8")).hexdigest()[:10]
    fn = f"addCustomMount_{tag}"
    lines = [f"// Nuclear Loadout Tool custom mounts ({tag})", f"function {fn}(blk) {{"]
    vi = 0
    for gi, g in enumerate(plan["groups"]):
        lines.append(f'  let w{gi} = blk?["{g["unit"]}"]?.weapons')
        lines.append(f"  if (w{gi} != null) {{")
        comps_seen = set()
        for m in g["mounts"]:
            comp = m["component"]
            if comp in comps_seen:
                continue
            comps_seen.add(comp)
            st = m["stats"]
            lines.append(f'    if (w{gi}?["{comp}"] == null) {{')
            lines.append(f'      let c{vi} = w{gi}.addBlock("{comp}")')
            lines.append(f"      c{vi}.isWeaponForCustomSlot = true")
            lines.append(f"      c{vi}.totalBombRocketMass = {st['totalBombRocketMass']:.6g}")
            lines.append(f"      c{vi}.totalBombCount = {int(st['totalBombCount'])}")
            lines.append(f"      c{vi}.totalNuclearYield = {st['totalNuclearYield']:.6g}")
            lines.append(f"      c{vi}.weaponDamage = {int(st['weaponDamage'])}")
            lines.append(f"      c{vi}.weaponmask = {int(st['weaponmask'])}")
            lines.append("    }")
            vi += 1
        for mi, m in enumerate(g["mounts"]):
            slot = int(m["slot"]); key = m["preset"]; comp = m["component"]
            lines.append(f'    local cp{gi}_{mi} = w{gi}?["custom_presets"]')
            lines.append(f"    if (cp{gi}_{mi} == null)")
            lines.append(f'      cp{gi}_{mi} = w{gi}.addBlock("custom_presets")')
            lines.append(f"    local sl{gi}_{mi} = null")
            lines.append(f"    for (local j{gi}_{mi} = 0; j{gi}_{mi} < cp{gi}_{mi}.blockCount(); j{gi}_{mi}++) {{")
            lines.append(f"      let cand{gi}_{mi} = cp{gi}_{mi}.getBlock(j{gi}_{mi})")
            lines.append(f"      if ((cand{gi}_{mi}?[\"index\"] ?? -1) == {slot}) {{ sl{gi}_{mi} = cand{gi}_{mi}; break }}")
            lines.append("    }")
            lines.append(f"    if (sl{gi}_{mi} == null) {{")
            lines.append(f'      sl{gi}_{mi} = cp{gi}_{mi}.addBlock("slot")')
            lines.append(f"      sl{gi}_{mi}[\"index\"] = {slot}")
            lines.append("    }")
            lines.append(f'    if (sl{gi}_{mi}?["{key}"] == null) {{')
            lines.append(f'      let pr{gi}_{mi} = sl{gi}_{mi}.addBlock("{key}")')
            lines.append(f'      pr{gi}_{mi}["{comp}"] = {int(m["count"])}')
            lines.append("    }")
        lines.append("  }")
    lines.append("}")
    return fn, "\n".join(lines)


def _custom_gui_texts(base_members: dict, plan: dict):
    fn, helper = _custom_gui_helper(plan)
    bg = base_members["scripts/offline/blkgetters.nut"].decode("utf-8")
    marker = "function loadLocal(name, path) {"
    overlay = "  modRegistry.overlay(name, blk)"
    if bg.count(marker) != 1 or bg.count(overlay) != 1:
        raise ValueError("blkgetters markers not found/unique")
    bg2 = bg.replace(marker, helper + "\n\n" + marker, 1)
    bg2 = bg2.replace(overlay, overlay + f'\n  if (name == "get_wpcost_blk")\n    {fn}(blk)', 1)
    if brace_balance(bg2) != 0:
        raise ValueError("blkgetters brace imbalance")
    return bg2


def deploy_weapon_mount(payload: dict):
    """Deploy one weapon mount to one or more aircraft/slot bindings.

    Only custom-editor entries are created (custom_presets + entitlement slots),
    no standard loadout row. Optional install uses the same backup/rollback path.
    """
    install = bool(payload.get("install"))
    if payload.get("mount"):
        mount = payload["mount"]
    else:
        mount = weapon_mount_get(str(payload.get("mountId") or ""))["mount"]
    bindings = payload.get("bindings")
    if bindings is None:
        bindings = mount.get("bindings") or []
    if not bindings:
        raise ValueError("至少需要一个绑定（机型+槽位）")
    resolved = resolve_mount_weapon(mount)
    variant = resolved["variant"]
    folder = resolved["folder"]
    use_info = resolved["info"]
    base_weapon = resolved["baseWeapon"]
    variant_enabled = resolved["variantEnabled"]
    variant_member = resolved["variantMember"]
    variant_text = resolved["variantText"]
    comp = resolved["component"]
    wkey = resolved["weaponKey"]
    members, _a = aces_member_map()
    variant_new = {}
    if variant_enabled:
        if variant_member.lower() in members:
            ex_text = _aces_member_text(variant_member.lower())
            if ex_text is None or ex_text.strip() != variant_text.strip():
                raise ValueError(f"变体武器已存在且内容不同: {variant_member}")
        else:
            variant_new[variant_member] = variant_text
    planned = []
    seen = set()
    warnings_all = []
    for raw in bindings:
        unit = str(raw.get("unit") or "").strip()
        try:
            slot_idx = int(raw.get("slot"))
        except Exception:
            raise ValueError("绑定缺少有效槽位")
        if not unit:
            raise ValueError("绑定缺少机型")
        if (unit, slot_idx) in seen:
            raise ValueError(f"重复绑定: {unit} 槽 {slot_idx}")
        seen.add((unit, slot_idx))
        A = analyze(unit)
        if not A.get("ok"):
            raise ValueError(A.get("error", f"机型分析失败: {unit}"))
        slots = {s["index"]: s for s in A["slots"]}
        if slot_idx not in slots:
            raise ValueError(f"{unit} 没有槽位 {slot_idx}")
        tpl = template_summary(
            base_weapon, max_scan=80,
            icon_type=(resolved.get("baseInfo") or {}).get("iconType") or "",
        )
        donor, warn = choose_donor(slots[slot_idx], folder, use_info["stem"], str(raw.get("donor") or ""))
        warnings = [warn] if warn else []
        if tpl.get("source") != "template":
            warnings.append(f"未找到 {Path(base_weapon).name} 的武器模板，trigger 使用启发式 {tpl.get('trigger')}")
        warnings_all.extend(warnings)
        trigger = str(raw.get("trigger") or "").strip()
        if trigger:
            trigger_source = "manual"
        elif tpl.get("source") == "template" and tpl.get("trigger"):
            trigger, trigger_source = tpl["trigger"], "template"
        else:
            base_icon = (resolved.get("baseInfo") or {}).get("iconType") or ""
            trigger, trigger_source = (
                tpl.get("trigger") or infer_trigger(folder, use_info["stem"], base_icon)
            ), "heuristic"
        donor_nodes = list(donor.get("nodes") or []) if donor else []
        donor_emitter = donor.get("emitter", "") if donor else ""
        raw_nodes = _parse_nodes(raw.get("nodes"))
        if raw_nodes:
            nodes, nodes_source = raw_nodes, "manual"
        elif donor_nodes:
            nodes, nodes_source = donor_nodes, "donor"
        elif tpl.get("nodes"):
            nodes, nodes_source = list(tpl["nodes"]), "template"
        else:
            nodes, nodes_source = [], "none"
        raw_emitter = str(raw.get("emitter") or "").strip()
        if raw_emitter:
            emitter, emitter_source = raw_emitter, "manual"
        elif donor_emitter:
            emitter, emitter_source = donor_emitter, "donor"
        elif tpl.get("emitter"):
            emitter, emitter_source = tpl["emitter"], "template"
        else:
            emitter, emitter_source = "", "none"
        if not emitter:
            raise ValueError(f"{unit} 槽 {slot_idx} 没有可用 emitter；请指定 donor 或 emitter")
        try:
            bullets = int(raw.get("bullets")) if raw.get("bullets") not in (None, "") else None
        except Exception:
            raise ValueError("bullets 必须是整数")
        if bullets is None:
            try:
                bullets = int(tpl.get("bullets")) if tpl.get("bullets") not in (None, "") else 1
            except Exception:
                bullets = 1
        ext = _as_bool(raw.get("external"), None)
        if ext is None:
            ext = tpl.get("external")
        if ext is None:
            ext = folder not in ("equipment",)
        sep = _as_bool(raw.get("separate"), None)
        if sep is None:
            sep = tpl.get("separate")
        if sep is None:
            sep = ext
        mach_limit = raw.get("machLimit")
        if mach_limit in (None, ""):
            mach_limit = tpl.get("machLimit")
        elif mach_limit is not None:
            mach_limit = float(mach_limit)
        tpl_icon = tpl.get("iconType") if tpl.get("source") == "template" else ""
        preset_icon = tpl_icon or (use_info.get("iconType") or "") or ((donor.get("iconType") if donor else "") or "")
        # Preset key in the target slot.
        model_member = model_for_unit(unit, members)
        existing = preset_blocks(slot_blocks(read_aces_model(unit, model_member))[slot_idx])
        requested = sanitize(raw.get("preset") or "", "")
        if requested:
            if requested in existing:
                exblk = re.search(r'"blk":t\s*=\s*"([^"]+)"', existing[requested])
                if not exblk or exblk.group(1) != (variant_member or base_weapon):
                    raise ValueError(f"{unit} 槽 {slot_idx} 已存在预设 {requested} 且武器不同")
            preset = requested
            reuse = preset in existing
        else:
            base_key = f"{wkey}_custom"
            preset = base_key
            n = 2
            while preset in existing:
                exblk = re.search(r'"blk":t\s*=\s*"([^"]+)"', existing[preset])
                if exblk and exblk.group(1) == (variant_member or base_weapon):
                    break
                preset = f"{base_key}_{n}"
                n += 1
            reuse = False
            if preset in existing:
                exblk = re.search(r'"blk":t\s*=\s*"([^"]+)"', existing[preset])
                reuse = bool(exblk and exblk.group(1) == (variant_member or base_weapon))
        stats = {
            "weaponDamage": int(use_info["weaponDamage"]),
            "totalNuclearYield": float(use_info.get("totalNuclearYield") or 0.0),
            "totalBombRocketMass": float(use_info.get("mass") or 0.0),
            "totalBombCount": 1,
            "image": use_info.get("image") or default_image(use_info.get("yield"), folder),
            "iconType": preset_icon,
            "weaponmask": int(use_info.get("weaponmask") or 8),
        }
        m = {
            "slot": slot_idx, "unit": unit, "weapon": variant_member or base_weapon,
            "baseWeapon": base_weapon, "folder": folder,
            "donor": donor["preset"] if donor else "", "donorBlk": donor["blk"] if donor else "",
            "preset": preset, "reuse": reuse, "component": comp, "count": 1,
            "variant": variant_enabled, "variantMember": variant_member,
            "trigger": trigger, "triggerSource": trigger_source,
            "bullets": bullets, "external": bool(ext), "separate": bool(sep),
            "machLimit": float(mach_limit) if mach_limit not in (None, "") else None,
            "nodes": nodes, "nodesSource": nodes_source,
            "emitter": emitter, "emitterSource": emitter_source,
            "presetIcon": preset_icon, "stats": stats,
        }
        planned.append(m)
    # Groups by aircraft.
    groups_map = {}
    for m in planned:
        groups_map.setdefault(m["unit"], []).append(m)
    groups = []
    for unit, ms in groups_map.items():
        groups.append({"unit": unit, "name": UNIT_NAMES.get(unit, unit), "mounts": ms})
    # Entitlement: custom slots only.
    ent_path = GAME / "data" / "weapon-entitlements.json"
    ent = json.loads(ent_path.read_text("utf-8"))
    units = ent.setdefault("units", {})
    for m in planned:
        ur = units.setdefault(m["unit"], {"moveType": "air", "presets": {}, "slots": {}})
        ur.setdefault("presets", {})
        sl = ur.setdefault("slots", {}).setdefault(str(m["slot"]), {})
        sl[m["preset"]] = [{m["component"]: m["count"]}, []]
    ent_text = json.dumps(ent, ensure_ascii=False, separators=(",", ":"))
    # ACES.
    base_aces = WOP.read_archive(GAME / "client" / "aces.vromfs.bin")
    aces_members = base_aces.members if COMPOSE_MODE else dict(base_aces.members)
    l2k = _lower_member_map(aces_members, "aces")
    added = []
    for g in groups:
        unit = g["unit"]
        model_member = model_for_unit(unit, members)
        text = read_aces_model(unit, model_member)
        if text is None:
            raise ValueError(f"无法读取模型: {unit}")
        for m in g["mounts"]:
            if m["reuse"]:
                continue
            slot = int(m["slot"])
            slots = slot_blocks(text)
            if slot not in slots:
                raise ValueError(f"{unit} 模型缺少槽位 {slot}")
            if m["preset"] in preset_blocks(slots[slot]):
                raise ValueError(f"{unit} 槽 {slot} 预设已存在: {m['preset']}")
            donor = preset_blocks(slots[slot]).get(m["donor"]) if m.get("donor") else None
            tpl = template_lookup(m.get("baseWeapon") or m["weapon"], max_scan=80)
            new_block = make_preset_block(m, tpl, donor)
            text = replace_once(text, slots[slot], insert_children(slots[slot], [new_block], "WeaponPreset"))
        if any(m["folder"] in ("bombguns", "rocketguns", "containers", "torpedoes", "mines") for m in g["mounts"]):
            if '"haveCCIPForBombs"' not in text:
                anchor = '"haveCCRPForGun":b = true'
                if anchor not in text:
                    anchor = '"haveCCIPForGun":b = true'
                if anchor in text:
                    text = text.replace(anchor, anchor + '\n"haveCCIPForBombs":b = true\n"haveCCRPForBombs":b = true', 1)
        if brace_balance(text) != 0:
            raise ValueError(f"{unit} ACES model brace imbalance")
        key = l2k.get(f"gamedata/flightmodels/{unit}.blk".lower()) or model_member
        aces_members[key] = text.encode("utf-8")
        g["newText"] = text
    for vpath, vtext in variant_new.items():
        if vpath.lower() in l2k:
            raise ValueError(f"变体成员已存在: {vpath}")
        aces_members[vpath] = vtext.encode("utf-8")
        l2k[vpath.lower()] = vpath
        added.append(vpath)
    # GUI.
    base_gui = WOP.read_archive(GAME / "client" / "gui.vromfs.bin")
    gui_members = base_gui.members if COMPOSE_MODE else dict(base_gui.members)
    bg2 = _custom_gui_texts(base_gui.members, {"groups": groups})
    gui_members["scripts/offline/blkgetters.nut"] = bg2.encode("utf-8")
    out_dir = new_output_dir(
        datetime.now().strftime("%Y%m%d-%H%M%S")
        + f"-{sanitize(mount.get('name') or mount.get('id') or 'mount')}-custom"
    )
    src = out_dir / "sources"
    if not COMPOSE_MODE:
        src.mkdir(exist_ok=True)
        for g in groups:
            unit = g["unit"]
            try:
                (src / f"{unit}.blk").write_text(g.get("newText") or read_aces_model(unit, model_for_unit(unit, members)), encoding="utf-8", newline="\n")
            except Exception:
                pass
        for vpath, vtext in variant_new.items():
            (src / vpath.replace("/", "__")).write_text(vtext, encoding="utf-8", newline="\n")
        (src / "blkgetters.nut").write_text(bg2, encoding="utf-8", newline="\n")
        (out_dir / "weapon-entitlements.json").write_text(ent_text, encoding="utf-8")
    aces_target = out_dir / "aces.target.vromfs.bin"
    gui_target = out_dir / "gui.target.vromfs.bin"
    aces_img = gui_img = None
    if COMPOSE_MODE:
        aces_img = WOP.pack_archive(base_aces, aces_members, aces_target, archive_name="aces")
        gui_img = WOP.pack_archive(base_gui, gui_members, gui_target, archive_name="gui")
    tag = hashlib.sha1(f"{mount.get('id')}|{time.time()}".encode("utf-8")).hexdigest()[:10]
    pid_aces = f"nuclear-loadout-tool-{tag}-aces"
    pid_gui = f"nuclear-loadout-tool-{tag}-gui"
    aces_patch = out_dir / f"nuclear-loadout-tool-{tag}-aces-1.0.0.woppatch"
    gui_patch = out_dir / f"nuclear-loadout-tool-{tag}-gui-1.0.0.woppatch"
    readme = None
    if not COMPOSE_MODE:
        readme = out_dir / "patch-README.md"
        readme.write_text(
            f"Nuclear Loadout Tool custom mount deploy\nMount: {mount.get('name')} ({mount.get('id')})\n"
            f"Base weapon: {base_weapon}\nVariant: {variant_member or '(none)'}\nBindings:\n" +
            "\n".join(f"- {m['unit']} slot {m['slot']}: preset {m['preset']}, component {m['component']}, trigger {m['trigger']}, donor {m['donor']}" for m in planned) + "\n",
            encoding="utf-8", newline="\n")
    aces_manifest = gui_manifest = None
    if not COMPOSE_MODE:
        aces_manifest = _build_patch_from_state(
            GAME / "client" / "aces.vromfs.bin", base_aces, aces_members, aces_patch,
            patch_id=pid_aces, name="Nuclear Loadout Tool (ACES / custom mount)",
            version="1.0.0", description=f"custom mount: {mount.get('name')}",
            readme_path=readme, archive_name="aces",
        )
        gui_manifest = _build_patch_from_state(
            GAME / "client" / "gui.vromfs.bin", base_gui, gui_members, gui_patch,
            patch_id=pid_gui, name="Nuclear Loadout Tool (GUI / custom mount)",
            version="1.0.0", description=f"custom mount: {mount.get('name')}",
            readme_path=readme, archive_name="gui",
        )
    aces_t_sha = (aces_img.sha256 if aces_img else
                  ((aces_manifest or {}).get("result") or {}).get("archiveSHA256", ""))
    gui_t_sha = (gui_img.sha256 if gui_img else
                 ((gui_manifest or {}).get("result") or {}).get("archiveSHA256", ""))
    info = {
        "ok": True, "manifestSchema": 2, "mode": "custom",
        "mount": {"id": mount.get("id"), "name": mount.get("name")},
        "outDir": portable_path(out_dir), "acesPatch": aces_patch.name, "guiPatch": gui_patch.name,
        "entitlement": "weapon-entitlements.json",
        "bindings": [{"unit": m["unit"], "slot": m["slot"], "preset": m["preset"], "component": m["component"],
                      "donor": m["donor"], "trigger": m["trigger"], "triggerSource": m["triggerSource"],
                      "nodes": m["nodes"], "emitter": m["emitter"], "reuse": m["reuse"]} for m in planned],
        "warnings": warnings_all,
        "addedAces": added,
        "acesTargetSHA256": aces_t_sha, "guiTargetSHA256": gui_t_sha,
        "acesPatchSHA256": sha256_file(aces_patch) if aces_patch and aces_patch.exists() else "",
        "guiPatchSHA256": sha256_file(gui_patch) if gui_patch and gui_patch.exists() else "",
        "entitlementSHA256": sha256_bytes(ent_text.encode("utf-8")),
    }
    if variant_enabled and variant_member:
        stem = Path(variant_member).stem
        label = str(variant.get("label") or mount.get("name") or pretty_name(stem)).strip()
        info["langNames"] = {stem: label} if label else {}
    if COMPOSE_MODE:
        info["_composeAcesTarget"] = str(aces_target)
        info["_composeGuiTarget"] = str(gui_target)
        info["_entText"] = ent_text
    if not COMPOSE_MODE:
        (out_dir / "tool-manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not COMPOSE_MODE:
        _ensure_info_lang_patch(info)
    if install:
        info["install"] = install_built(info)
    return info


# ---------------------------------------------------------------------------
# Portable environment: WOP patch state and deployment queue
# ---------------------------------------------------------------------------
TOOL_PATCH_PREFIX = "nuclear-loadout-tool-"
QUEUE_ACES_ID = "nuclear-loadout-tool-active-aces"
QUEUE_GUI_ID = "nuclear-loadout-tool-active-gui"
QUEUE_LANG_ID = "nuclear-loadout-tool-active-lang"
BASE_SCHEMA = "nuclear-loadout-base/1"
QUEUE_SCHEMA = "nuclear-loadout-queue/1"
DEPLOYMENT_FILE = LIB_DIR / "deployment.json"
LEGACY_DEPLOYMENT_FILE = TOOL_DIR / "deployment.json"


def _wop_state_path() -> Path:
    return WOP_DIR / "patches.json"


def _load_wop_state() -> dict:
    p = _wop_state_path()
    if not p.is_file():
        return {"schema": "wop-state/1", "archives": {}}
    return json.loads(p.read_text("utf-8-sig"))


def _enabled(state: dict, archive: str) -> list:
    return list(((state.get("archives") or {}).get(archive) or {}).get("enabled") or [])


def _is_tool_patch(entry: dict) -> bool:
    return str(entry.get("id") or "").startswith(TOOL_PATCH_PREFIX)


def _resolve_wop_entry_path(entry: dict) -> Path:
    return WOP._resolve_patch_path(entry.get("path") or "")


def _archive_current_path(archive: str) -> Path:
    return GAME / "client" / f"{archive}.vromfs.bin"


def _wop_archive_output(state: dict, archive: str) -> str:
    last = ((state.get("archives") or {}).get(archive) or {}).get("lastOutputSHA256")
    if not last and not _enabled(state, archive):
        # Fresh PatchLoader: only accept the outputs pinned by this WOP build.
        manifest = json.loads((GAME / "data/client-build.json").read_text("utf-8-sig"))
        last = manifest.get(archive + "SHA256")
    return str(last or "").lower()


def _tool_patches_in_state(state: dict) -> list:
    out = []
    for archive in ("gui", "aces", "game", "char", "lang"):
        for e in _enabled(state, archive):
            if _is_tool_patch(e):
                out.append({"archive": archive, "id": e.get("id"), "path": e.get("path")})
    return out


def _base_meta_path() -> Path:
    return BASE_DIR / "base.json"


def _load_base_meta() -> dict | None:
    p = _base_meta_path()
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text("utf-8"))
    except Exception:
        return None


def _wop_is_clean(state: dict, archives=("gui", "aces")) -> list:
    problems = []
    for archive in archives:
        cur = sha256_file(_archive_current_path(archive)) if _archive_current_path(archive).exists() else "MISSING"
        last = _wop_archive_output(state, archive)
        if not last:
            problems.append(f"{archive}: WOP 没有 lastOutputSHA256")
        elif cur != last:
            problems.append(f"{archive}: 当前哈希 {cur[:12]} != WOP lastOutput {last[:12]}")
    return problems


def _current_mod_hashes() -> dict:
    out = {}
    mod_dir = GAME / "Mod"
    if mod_dir.is_dir():
        for p in sorted(mod_dir.glob("*")):
            if p.is_file() and (p.suffix.lower() == ".zip" or p.name.lower() == "config.json"):
                out[p.name] = sha256_file(p)
    return out


def _state_signature(entries: list) -> list:
    return [{"id": e.get("id"), "order": i + 1, "sha256": str(e.get("sha256") or "").lower()}
            for i, e in enumerate(entries)]


def _strip_tool_entitlement(ent: dict, applied: dict | None = None) -> list:
    """Remove entitlement rows/slots written by earlier tool queue layers.

    A base captured after tool patches were manually removed can still carry
    the old queue's standard row and custom slot entries.  Left in place they
    make a later ``queue-apply`` fail with "entitlement 已存在标准行".
    """
    units = ent.get("units") or {}
    removed = []
    infos = []
    if isinstance(applied, dict):
        info = applied.get("info")
        if isinstance(info, dict):
            infos.append(info)
            for it in info.get("items") or []:
                if isinstance(it, dict):
                    infos.append(it)
    for info in infos:
        iunit = str(info.get("unit") or "")
        irow = str(info.get("row") or "")
        if iunit and irow:
            iur = units.get(iunit) or {}
            ipresets = iur.get("presets") or {}
            if irow in ipresets:
                ipresets.pop(irow, None)
                removed.append(f"{iunit}:{irow}")
        for m in info.get("mounts") or []:
            unit = str(m.get("unit") or "")
            row = str(m.get("row") or "")
            preset = str(m.get("preset") or "")
            slot = m.get("slot")
            ur = units.get(unit) or {}
            presets = ur.get("presets") or {}
            if row and row in presets:
                presets.pop(row, None)
                removed.append(f"{unit}:{row}")
            if preset and slot is not None:
                sl = (ur.get("slots") or {}).get(str(slot)) or {}
                if preset in sl:
                    sl.pop(preset, None)
                    removed.append(f"{unit}:{slot}:{preset}")
        for b in info.get("bindings") or []:
            unit = str(b.get("unit") or "")
            preset = str(b.get("preset") or "")
            slot = b.get("slot")
            ur = units.get(unit) or {}
            if preset and slot is not None:
                sl = (ur.get("slots") or {}).get(str(slot)) or {}
                if preset in sl:
                    sl.pop(preset, None)
                    removed.append(f"{unit}:{slot}:{preset}")
    for unit, ur in units.items():
        presets = ur.get("presets") or {}
        for row in [r for r in list(presets) if str(r).endswith("_tool_nt") or "_tool_" in str(r)]:
            presets.pop(row, None)
            removed.append(f"{unit}:{row}")
    return removed


def _remove_tool_patches_for_capture() -> None:
    """Remove tool patches from active WOP chain and restore their baselines."""
    state = _load_wop_state()
    changed = []
    for archive in ("aces", "gui", "lang"):
        enabled = _enabled(state, archive)
        if not any(_is_tool_patch(e) for e in enabled):
            continue
        non_tool = []
        for e in enabled:
            if _is_tool_patch(e):
                continue
            p = _resolve_wop_entry_path(e)
            if not p.is_file():
                raise ValueError(f"WOP 启用的 {archive} 补丁文件不存在: {p}")
            non_tool.append(p)
        _set_wop_state(archive, non_tool)
        changed.append(archive)
    for archive in changed:
        run_wop(["sync", "--archive", archive, "--install", "--game-root", str(GAME)])


def capture_base(remove_tool_patches: bool = False) -> dict:
    """Capture the clean, non-tool state used as the deployment queue base."""
    if game_running():
        raise RuntimeError("游戏正在运行，请先完全退出游戏再捕获基线。")
    if remove_tool_patches:
        _remove_tool_patches_for_capture()
    state = _load_wop_state()
    # The language archive is not part of the queue base (ACES/GUI/game).
    # A tool language patch may legitimately remain for base weapons such as
    # us_b61_400kt, and must not block a clean ACES/GUI base capture.
    active = [
        x for x in _tool_patches_in_state(state)
        if x.get("archive") != "lang"
    ]
    if active:
        raise ValueError(
            "检测到已启用的工具补丁（" + ", ".join(str(x.get("id")) for x in active) +
            "）。捕获基线前请先回滚/移除工具补丁。"
        )
    problems = _wop_is_clean(state)
    if problems:
        raise ValueError(
            "当前游戏归档与 WOP 状态不一致，不能捕获基线：\n" + "\n".join(problems) +
            "\n请先用 WOP 重新 sync，或恢复到一致状态。"
        )
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_archive_current_path("aces"), BASE_DIR / "aces.vromfs.bin")
    shutil.copy2(_archive_current_path("gui"), BASE_DIR / "gui.vromfs.bin")
    ent = GAME / "data" / "weapon-entitlements.json"
    if not ent.is_file():
        raise ValueError("缺少 data/weapon-entitlements.json")
    ent_data = json.loads(ent.read_text("utf-8"))
    stripped = _strip_tool_entitlement(ent_data, _queue_applied())
    (BASE_DIR / "weapon-entitlements.json").write_text(
        json.dumps(ent_data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    meta = {
        "schema": BASE_SCHEMA,
        "createdAt": _now_iso(),
        "clientVersion": client_version(),
        "gameHashes": {
            "gui": sha256_file(BASE_DIR / "gui.vromfs.bin"),
            "aces": sha256_file(BASE_DIR / "aces.vromfs.bin"),
            "entitlements": sha256_file(BASE_DIR / "weapon-entitlements.json"),
        },
        "wop": {a: _state_signature(_enabled(state, a)) for a in ("gui", "aces", "game")},
        "mods": _current_mod_hashes(),
        "baseAcesSHA256": sha256_file(base_aces_path()) if base_aces_path().exists() else "",
        "clientBuildSHA256": sha256_file(GAME / "data" / "client-build.json") if (GAME / "data" / "client-build.json").exists() else "",
        "strippedToolEntitlement": stripped,
    }
    _base_meta_path().write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "base": meta, "baseDir": str(BASE_DIR)}


def _validate_base(meta: dict) -> None:
    state = _load_wop_state()
    if meta.get("clientVersion") != CLIENT_VERSION:
        raise ValueError("队列基线版本不匹配，请重新捕获。")
    expected_hashes = meta.get("gameHashes") or {}
    for rel, key in (
        ("aces.vromfs.bin", "aces"),
        ("gui.vromfs.bin", "gui"),
        ("weapon-entitlements.json", "entitlements"),
    ):
        p = BASE_DIR / rel
        if not p.is_file():
            raise ValueError(f"队列基线文件缺失: {p.name}")
        want = str(expected_hashes.get(key) or "").lower()
        got = sha256_file(p).lower()
        if want and got != want:
            raise ValueError(f"队列基线文件已变化: {p.name}；请重新捕获基线。")
    for archive in ("gui", "aces", "game"):
        cur = _state_signature(_enabled(state, archive))
        # Ignore tool patches in the current state; they are what the base is
        # for, and queue apply removes/replaces them.
        cur = [x for x in cur if not str(x.get("id") or "").startswith(TOOL_PATCH_PREFIX)]
        want = meta.get("wop", {}).get(archive, [])
        if cur != want:
            raise ValueError(
                f"{archive} 的非工具补丁集合或顺序已与捕获的基线不同；"
                "请先移除工具内容并重新捕获基线。"
            )
    cur_mods = _current_mod_hashes()
    want_mods = meta.get("mods") or {}
    if cur_mods != want_mods:
        raise ValueError(
            "Mod 文件已与捕获基线时不同；队列补丁的 ACES 基线已失效。"
            "请移除工具内容后重新捕获基线，或恢复 Mod 文件。"
        )
    problems = _wop_is_clean(state, ("gui", "aces", "game"))
    if problems:
        raise ValueError("当前 WOP 状态与客户端不一致：" + "；".join(problems))


def _ensure_base() -> dict:
    meta = _load_base_meta()
    if meta is None:
        capture_base()
        meta = _load_base_meta()
    _validate_base(meta)
    return meta


class _OverlayArchive:
    """Read-only archive facade backed by an in-memory member dictionary.

    Used only while composing a deployment queue so that every item does not
    have to unpack/repack the ~20MB ACES archive on disk.
    """

    def __init__(self, dctx, nm, version, members):
        self.dctx = dctx
        self.nm = nm
        self.version = version
        self.members = members

    def unpack_into(self, path):
        name = Path(path).as_posix()
        data = self.members.get(name)
        if data is None:
            raise KeyError(name)
        return io.BytesIO(data)


class _DigestTable:
    """Lazy member -> sha1 mapping for CA.read_member()."""

    def __init__(self, members):
        self.members = members

    def __contains__(self, name):
        return name in self.members

    def __getitem__(self, name):
        return hashlib.sha1(self.members[name]).digest()

    def __len__(self):
        return len(self.members)

    def __iter__(self):
        return iter(self.members)

    def get(self, name, default=None):
        return self[name] if name in self.members else default


class _DummyArchiveImage:
    """Placeholder returned by the in-memory pack_archive override."""

    def __init__(self, archive_name):
        self.archive_name = archive_name
        self.version = tuple(map(int, CLIENT_VERSION.split(".")))
        self.compressed = True
        self.checked = True

    @property
    def sha256(self):
        return ""


def _compose_install_overlay(state: dict):
    """Install WOP/CA in-memory overlay functions; return restore callable."""
    orig_read = WOP.read_archive
    orig_pack = WOP.pack_archive
    orig_ca = CA.open_archive
    orig_aces_img = orig_read(BASE_DIR / "aces.vromfs.bin")
    orig_gui_img = orig_read(BASE_DIR / "gui.vromfs.bin")
    state["_base_aces_img"] = orig_aces_img
    state["_base_gui_img"] = orig_gui_img
    state["aces"] = dict(orig_aces_img.members)
    state["gui"] = dict(orig_gui_img.members)
    with orig_ca(GAME, BASE_DIR / "aces.vromfs.bin", tuple(orig_aces_img.version)) as (base_arc, _t):
        aces_dctx = getattr(base_arc, "dctx", None)
        aces_nm = getattr(base_arc, "nm", None)
    state["_aces_meta"] = (aces_dctx, aces_nm, orig_aces_img.version)
    state["_gui_meta"] = (None, None, orig_gui_img.version)

    def overlay_read(path):
        name = Path(path).name.lower()
        if name == "aces.vromfs.bin":
            return WOP.ArchiveImage(orig_aces_img.path, orig_aces_img.version,
                                    orig_aces_img.compressed, orig_aces_img.checked,
                                    orig_aces_img.trailer, state["aces"])
        if name == "gui.vromfs.bin":
            return WOP.ArchiveImage(orig_gui_img.path, orig_gui_img.version,
                                    orig_gui_img.compressed, orig_gui_img.checked,
                                    orig_gui_img.trailer, state["gui"])
        return orig_read(path)

    def overlay_pack(base, members, output, archive_name="gui", work_tree=None):
        if archive_name in ("aces", "gui"):
            if members is not state.get(archive_name):
                state[archive_name] = dict(members)
                state[archive_name + "_l2k"] = None
            return _DummyArchiveImage(archive_name)
        return orig_pack(base, members, output, archive_name=archive_name, work_tree=work_tree)

    @contextmanager
    def overlay_ca(source, path, version):
        name = Path(path).name.lower()
        if name == "aces.vromfs.bin":
            dctx, nm, ver = state["_aces_meta"]
            yield _OverlayArchive(dctx, nm, ver, state["aces"]), _DigestTable(state["aces"])
        elif name == "gui.vromfs.bin":
            dctx, nm, ver = state["_gui_meta"]
            yield _OverlayArchive(dctx, nm, ver, state["gui"]), _DigestTable(state["gui"])
        else:
            with orig_ca(source, path, version) as pair:
                yield pair

    WOP.read_archive = overlay_read
    WOP.pack_archive = overlay_pack
    CA.open_archive = overlay_ca

    def restore():
        WOP.read_archive = orig_read
        WOP.pack_archive = orig_pack
        CA.open_archive = orig_ca
        return orig_pack, orig_aces_img, orig_gui_img

    return restore


def patch_status() -> dict:
    state = _load_wop_state()
    enabled, issues = {}, []
    for archive in ("gui", "aces", "game", "lang"):
        enabled[archive] = []
        for entry in _enabled(state, archive):
            path = _resolve_wop_entry_path(entry)
            valid = path.is_file() and (not entry.get("sha256") or sha256_file(path) == entry["sha256"].lower())
            if not valid:
                issues.append(f"{archive}: {entry.get('id')} 文件缺失或哈希不符")
            enabled[archive].append({**entry, "tool": _is_tool_patch(entry), "fileOK": valid})
    return {"ok": True, "enabled": enabled, "issues": issues, "tools": _tool_patches_in_state(state)}


def _queue_items_from_file() -> list:
    data = _read_deployment_file()
    return data.get("items") or []


def _read_deployment_file() -> dict:
    """Read library/deployment.json, migrating a legacy root deployment.json."""
    for path in (DEPLOYMENT_FILE, LEGACY_DEPLOYMENT_FILE):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text("utf-8"))
        except Exception:
            continue
        if path == LEGACY_DEPLOYMENT_FILE and not DEPLOYMENT_FILE.exists():
            try:
                _write_deployment_file(data)
            except Exception:
                pass
        return data
    return {"items": []}


def _write_deployment_file(data: dict) -> None:
    DEPLOYMENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(DEPLOYMENT_FILE, data)


def queue_get() -> dict:
    items = _queue_items_from_file()
    return {"ok": True, "items": items, "status": queue_status()}


def queue_save(payload: dict) -> dict:
    items = payload.get("items")
    if not isinstance(items, list):
        raise ValueError("队列 items 必须是列表")
    out = []
    seen = set()
    for it in items:
        kind = str(it.get("kind") or "")
        iid = str(it.get("id") or "")
        if kind not in ("mount", "loadout") or not iid:
            raise ValueError("队列项格式无效")
        key = (kind, iid)
        if key in seen:
            continue
        seen.add(key)
        if kind == "mount":
            m = weapon_mount_get(iid)["mount"]
            if m.get("draft"):
                raise ValueError(f"草稿武器挂载尚未配置基础武器，不能加入队列: {iid}")
        else:
            lo = loadout_get(iid)["loadout"]
            if lo.get("draft"):
                raise ValueError(f"草稿挂载方案还没有挂点，不能加入队列: {iid}")
        out.append({"kind": kind, "id": iid})
    data = {"schema": QUEUE_SCHEMA, "items": out, "updatedAt": _now_iso()}
    _write_deployment_file(data)
    return {"ok": True, "items": out, "status": queue_status()}


def _queue_applied_path() -> Path:
    return WORK_DIR / "queue-state.json"


def _remove_queue_reference(kind: str, item_id: str) -> bool:
    """Remove a deleted library item from deployment.json."""
    data = _read_deployment_file()
    items = data.get("items") or []
    kept = [
        it for it in items
        if not (str(it.get("kind") or "") == kind and str(it.get("id") or "") == item_id)
    ]
    if len(kept) == len(items):
        return False
    data["schema"] = QUEUE_SCHEMA
    data["items"] = kept
    data["updatedAt"] = _now_iso()
    _write_deployment_file(data)
    return True


def _queue_applied() -> dict:
    p = _queue_applied_path()
    if p.is_file():
        try:
            return json.loads(p.read_text("utf-8"))
        except Exception:
            pass
    return {}


def _queue_content_hash(items: list) -> str:
    parts = []
    for it in items:
        kind = str(it.get("kind") or "")
        iid = str(it.get("id") or "")
        try:
            if kind == "mount":
                payload = weapon_mount_get(iid)["mount"]
            elif kind == "loadout":
                payload = loadout_get(iid)["loadout"]
            else:
                payload = {"error": "unknown kind"}
        except Exception as e:
            payload = {"error": str(e)}
        parts.append({"kind": kind, "id": iid, "payload": payload})
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_LIBRARY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")


def _normalize_library_id(kind: str, raw) -> str:
    prefix = "wm_" if kind == "mount" else "lo_"
    value = str(raw or "").strip().lower()
    if not value:
        raise ValueError("资料库 ID 不能为空")
    if not value.startswith(prefix):
        value = prefix + value
    if value == prefix or not _LIBRARY_ID_RE.match(value):
        raise ValueError(
            f"资料库 ID 必须以 {prefix} 开头，后面只能使用小写字母、数字、下划线（长度 1-64）"
        )
    return value


def _id_from_custom_name(name: str, prefix: str) -> str:
    fallback = "mount" if prefix == "wm_" else "loadout"
    base = sanitize(name or "", fallback)
    if base.startswith(prefix):
        base = base[len(prefix):].strip("_")
    return prefix + (base or fallback)


def _loadout_row_used_by_other(unit: str, row: str, exclude_id: str = "") -> bool:
    for path in LIB_LOADOUTS_DIR.glob("*.json"):
        if exclude_id and path.stem == exclude_id:
            continue
        try:
            data = json.loads(path.read_text("utf-8"))
        except Exception:
            continue
        if str(data.get("unit") or "") != unit:
            continue
        other = str(data.get("row") or "").strip()
        if other and not other.endswith("_nt"):
            other += "_nt"
        if other == row:
            return True
    return False


def _unique_loadout_row(unit: str, requested: str = "", exclude_id: str = "") -> str:
    row = sanitize(requested or "", "")
    if not row:
        row = f"{unit.replace('-', '_')}_tool_nt"
    if not row.endswith("_nt"):
        row += "_nt"
    base = row
    n = 2
    while _loadout_row_used_by_other(unit, row, exclude_id):
        stem = base[:-3] if base.endswith("_nt") else base
        row = f"{stem}_{n}_nt"
        n += 1
    return row


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _atomic_write_json(path: Path, data) -> None:
    _atomic_write_bytes(
        path,
        (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )


def library_rename(kind: str, item_id: str, new_id: str) -> dict:
    """Rename a wm/lo library id and keep loadout/queue references in sync."""
    _lib_dirs()
    kind = str(kind or "")
    if kind not in ("mount", "loadout"):
        raise ValueError("未知资料库类型")
    old = str(item_id or "").strip()
    new = str(new_id or "").strip()
    if not old:
        raise ValueError("缺少原资料库 ID")
    new = _normalize_library_id(kind, new)
    if new == old:
        return {"ok": True, "unchanged": True, "kind": kind, "oldId": old, "newId": new}
    if kind == "mount":
        folder = LIB_WEAPONS_DIR
        src = folder / f"{old}.json"
        dst = folder / f"{new}.json"
        loadout_files = sorted(LIB_LOADOUTS_DIR.glob("*.json"))
    else:
        folder = LIB_LOADOUTS_DIR
        src = folder / f"{old}.json"
        dst = folder / f"{new}.json"
        loadout_files = []
    if not src.is_file():
        raise ValueError(("武器挂载" if kind == "mount" else "挂载方案") + f"不存在: {old}")
    if dst.exists():
        raise ValueError(f"资料库 ID 已存在: {new}")
    try:
        item = json.loads(src.read_text("utf-8"))
    except Exception as e:
        raise ValueError(f"资料库文件无法读取: {e}")
    # Remember the clean/dirty state before changing ids.
    old_items = _queue_items_from_file()
    try:
        old_current_hash = _queue_content_hash(old_items)
    except Exception:
        old_current_hash = ""
    dep_path = DEPLOYMENT_FILE
    applied_path = _queue_applied_path()
    dep_data = _read_deployment_file()
    applied_data = _queue_applied()
    watch = [src, dst, dep_path, applied_path] + loadout_files
    backups = {p: p.read_bytes() for p in watch if p.is_file()}
    updated_loadouts = []
    try:
        item["id"] = new
        item["updatedAt"] = _now_iso()
        _atomic_write_json(dst, item)
        if src.exists():
            src.unlink()
        if kind == "mount":
            for lp in loadout_files:
                try:
                    lo = json.loads(lp.read_text("utf-8"))
                except Exception:
                    continue
                changed = False
                for m in lo.get("mounts") or []:
                    if isinstance(m, dict) and str(m.get("libraryId") or "") == old:
                        m["libraryId"] = new
                        changed = True
                for rep in (lo.get("whole") or {}).get("replacements") or []:
                    if isinstance(rep, dict) and str(rep.get("libraryId") or "") == old:
                        rep["libraryId"] = new
                        changed = True
                if changed:
                    lo["updatedAt"] = _now_iso()
                    _atomic_write_json(lp, lo)
                    updated_loadouts.append(lp.name)
        new_items = [
            (dict(it, id=new) if str(it.get("kind")) == kind and str(it.get("id")) == old else it)
            for it in old_items
        ]
        if isinstance(dep_data, dict):
            dep_items = dep_data.get("items") or []
            dep_changed = False
            for it in dep_items:
                if str(it.get("kind")) == kind and str(it.get("id")) == old:
                    it["id"] = new
                    dep_changed = True
            if dep_changed:
                dep_data["schema"] = QUEUE_SCHEMA
                dep_data["items"] = dep_items
                dep_data["updatedAt"] = _now_iso()
                _write_deployment_file(dep_data)
                new_items = dep_items
        applied_changed = False
        hash_updated = False
        if isinstance(applied_data, dict) and applied_data:
            a_items = applied_data.get("items") or []
            for it in a_items:
                if str(it.get("kind")) == kind and str(it.get("id")) == old:
                    it["id"] = new
                    applied_changed = True
            a_info = applied_data.get("info")
            if isinstance(a_info, dict):
                for it in a_info.get("items") or []:
                    if isinstance(it, dict) and str(it.get("kind")) == kind and str(it.get("id")) == old:
                        it["id"] = new
                        applied_changed = True
            applied_hash = str(applied_data.get("contentHash") or "")
            if applied_hash and applied_hash == old_current_hash:
                try:
                    new_hash = _queue_content_hash(new_items)
                except Exception:
                    new_hash = ""
                if new_hash and new_hash != applied_hash:
                    applied_data["contentHash"] = new_hash
                    hash_updated = True
            if applied_changed or hash_updated:
                _atomic_write_json(applied_path, applied_data)
        return {
            "ok": True, "kind": kind, "oldId": old, "newId": new,
            "updatedLoadouts": updated_loadouts,
            "appliedHashUpdated": hash_updated,
        }
    except Exception:
        for p in watch:
            if p in backups:
                _atomic_write_bytes(p, backups[p])
            elif p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
        raise


def queue_status() -> dict:
    items = _queue_items_from_file()
    state = _load_wop_state()
    active_aces = any(e.get("id") == QUEUE_ACES_ID for e in _enabled(state, "aces"))
    active_gui = any(e.get("id") == QUEUE_GUI_ID for e in _enabled(state, "gui"))
    active_lang = any(e.get("id") == QUEUE_LANG_ID for e in _enabled(state, "lang"))
    applied = _queue_applied()
    applied_items = applied.get("items") or []
    content_hash = _queue_content_hash(items)
    applied_hash = str(applied.get("contentHash") or "")
    try:
        lang_needed = bool(_base_localization_names() or _queue_localization_names(items))
    except Exception:
        lang_needed = True
    base_meta = _load_base_meta()
    base_ok = base_meta is not None
    base_error = ""
    if base_meta is not None:
        try:
            _validate_base(base_meta)
        except Exception as e:
            base_ok = False
            base_error = str(e)
    active = active_aces and active_gui and (active_lang or not lang_needed)
    dirty = bool(items) and (
        not active
        or not applied_hash
        or [it.get("kind") + ":" + it.get("id") for it in items]
        != [it.get("kind") + ":" + it.get("id") for it in applied_items]
        or (applied_hash and content_hash != applied_hash)
    )
    if not items and (active or applied_items):
        dirty = True
    return {
        "items": items,
        "baseCaptured": base_meta is not None,
        "baseValid": base_ok,
        "baseError": base_error,
        "baseCreatedAt": (base_meta or {}).get("createdAt", ""),
        "active": active,
        "activeAces": active_aces,
        "activeGui": active_gui,
        "activeLang": active_lang,
        "dirty": dirty,
        "contentHash": content_hash,
        "applied": {k: applied.get(k) for k in ("items", "appliedAt", "targetHashes")},
    }


def _item_spec(item: dict, force_standard: bool = False):
    kind = item.get("kind")
    iid = item.get("id")
    if kind == "mount":
        return kind, iid, {"mountId": iid, "install": False}
    if kind == "loadout":
        lo = loadout_get(iid)["loadout"]
        opts = dict(lo.get("options") or (lo.get("_options") or {"stripReqModification": True}))
        if force_standard:
            opts["forceOverwriteStandardRow"] = True
        spec = {
            "unit": lo.get("unit", ""), "row": lo.get("row", ""),
            "label": lo.get("label", ""),
            "_options": opts,
            "mounts": lo.get("mounts") or [],
        }
        if lo.get("whole"):
            spec["whole"] = lo["whole"]
        return kind, iid, spec
    raise ValueError("未知队列项类型")


def _apply_built_to_sandbox(info: dict) -> None:
    """Apply one item's generated patches to the queue sandbox."""
    ent = _file_from_info(info, "entitlement")
    if COMPOSE_MODE:
        # The overlay's fake pack_archive already updated the in-memory
        # ACES/GUI member maps.  Only the entitlement file is still per item.
        ent_text = info.get("_entText")
        if ent_text is not None:
            (GAME / "data" / "weapon-entitlements.json").write_text(ent_text, encoding="utf-8")
        else:
            shutil.copy2(ent, GAME / "data" / "weapon-entitlements.json")
        return
    if info.get("_composeAcesTarget") and info.get("_composeGuiTarget"):
        # Composition mode: the builder already packed the exact target
        # archives.  Copying them avoids generating and merging a WOP patch
        # for every item (the former doubled the full-archive repack cost).
        shutil.copy2(info["_composeAcesTarget"], _archive_current_path("aces"))
        shutil.copy2(info["_composeGuiTarget"], _archive_current_path("gui"))
        shutil.copy2(ent, GAME / "data" / "weapon-entitlements.json")
        return
    aces_patch = _file_from_info(info, "acesPatch")
    gui_patch = _file_from_info(info, "guiPatch")
    for archive, patch in (("aces", aces_patch), ("gui", gui_patch)):
        target = _archive_current_path(archive)
        tmp = target.with_name(target.name + ".queue.tmp")
        WOP.merge_patches(target, [patch], tmp, dry_run=False)
        os.replace(tmp, target)
    shutil.copy2(ent, GAME / "data" / "weapon-entitlements.json")


def _compose_queue(items: list, force_standard: bool = False):
    global GAME, OUTPUT_OVERRIDE, _CACHE_SIG_OVERRIDE, COMPOSE_MODE, _OVERLAY_STATE
    sandbox = Path(tempfile.mkdtemp(prefix="queue-", dir=str(TOOL_DIR)))
    (sandbox / "client").mkdir(parents=True, exist_ok=True)
    (sandbox / "data").mkdir(parents=True, exist_ok=True)
    base_meta = _ensure_base()
    shutil.copy2(BASE_DIR / "weapon-entitlements.json", sandbox / "data" / "weapon-entitlements.json")
    try:
        sandbox_ent_path = sandbox / "data" / "weapon-entitlements.json"
        sandbox_ent = json.loads(sandbox_ent_path.read_text("utf-8"))
        if _strip_tool_entitlement(sandbox_ent, _queue_applied()):
            sandbox_ent_path.write_text(
                json.dumps(sandbox_ent, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
    except Exception:
        # Normalize/validate the entitlement later; a damaged base file must
        # still surface as a clear build error rather than being hidden here.
        pass
    old_game, old_override = GAME, OUTPUT_OVERRIDE
    # Keep the SQLite template/weapon cache valid while composing against the
    # temporary sandbox.  Without this the sandbox archive signature clears the
    # 1789-template cache for every item, making generation extremely slow.
    real_cache_sig = _cache_file_sig()
    old_cache_override = _CACHE_SIG_OVERRIDE
    _CACHE_SIG_OVERRIDE = real_cache_sig
    old_compose_mode = COMPOSE_MODE
    old_overlay_state = _OVERLAY_STATE
    COMPOSE_MODE = True
    overlay_state = {}
    _progress("compose", "正在读取基线归档...")
    restore_overlay = _compose_install_overlay(overlay_state)
    _OVERLAY_STATE = overlay_state
    results = []
    warnings = []
    try:
        GAME = sandbox
        _progress("compose", f"正在准备队列（{len(items)} 项）...", 0, len(items))
        for idx, item in enumerate(items):
            kind, iid, spec = _item_spec(item, force_standard=force_standard)
            label = f"{'挂载' if kind == 'mount' else '方案'} {iid}"
            _progress("compose", f"正在合成 {idx + 1}/{len(items)}：{label}", idx + 1, len(items))
            item_out = sandbox / f"item-{idx}"
            item_out.mkdir(parents=True, exist_ok=True)
            OUTPUT_OVERRIDE = item_out
            if kind == "mount":
                info = deploy_weapon_mount(spec)
            else:
                plan = normalize_plan(spec)
                info = build_patches(plan, item_out, spec)
            _apply_built_to_sandbox(info)
            warnings.extend(info.get("warnings") or [])
            results.append({"kind": kind, "id": iid, "warnings": info.get("warnings") or []})
            _progress("compose", f"已合成 {idx + 1}/{len(items)}：{label}", idx + 1, len(items))
        restore_overlay()
        restore_overlay = None
    except Exception:
        if restore_overlay is not None:
            try:
                restore_overlay()
            except Exception:
                pass
        shutil.rmtree(sandbox, ignore_errors=True)
        raise
    finally:
        if restore_overlay is not None:
            try:
                restore_overlay()
            except Exception:
                pass
        GAME = old_game
        OUTPUT_OVERRIDE = old_override
        _CACHE_SIG_OVERRIDE = old_cache_override
        COMPOSE_MODE = old_compose_mode
        _OVERLAY_STATE = old_overlay_state
    return sandbox, base_meta, results, warnings, overlay_state


def _build_patch_from_state(base_path: Path, base_img, final_members: dict, out_path: Path, *,
                            patch_id: str, name: str, version: str, description: str,
                            readme_path: Path, archive_name: str):
    """Build a WOP patch from in-memory final members without packing the whole
    target archive.  The patch's result.archiveSHA256 is a deterministic member
    state digest; WOP installs by applying operations and verifies result
    member hashes (not that reference archive hash)."""
    class _VirtualTarget(WOP.ArchiveImage):
        def __init__(self):
            super().__init__(base_img.path, base_img.version, base_img.compressed,
                             base_img.checked, base_img.trailer, final_members)
            h = hashlib.sha256()
            for member in sorted(final_members):
                h.update(member.encode("utf-8"))
                h.update(hashlib.sha1(final_members[member]).digest())
            self._virtual_sha = h.hexdigest()

        @property
        def sha256(self):
            return self._virtual_sha

    target_path = out_path.with_name(out_path.name + ".virtual-target.vromfs.bin")
    target = _VirtualTarget()
    orig_read = WOP.read_archive

    def overlay_read(path):
        p = Path(path).resolve()
        if p == Path(base_path).resolve():
            return base_img
        if p == target_path.resolve():
            return target
        return orig_read(path)

    WOP.read_archive = overlay_read
    try:
        return WOP.build_patch(base_path, target_path, out_path,
                               patch_id=patch_id, name=name, version=version,
                               description=description, readme_path=readme_path,
                               archive_name_override=archive_name)
    finally:
        WOP.read_archive = orig_read


def _build_queue(items: list, pack_final: bool = False, stage: bool = True,
                 force_standard: bool = False) -> dict:
    sandbox, base_meta, results, warnings, overlay_state = _compose_queue(
        items, force_standard=force_standard)
    try:
        if pack_final and items:
            _progress("build", "正在打包最终归档（应用队列需要，约数十秒）...")
        else:
            _progress("build", "正在构建合并补丁（无需重新打包完整归档）...")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = new_output_dir(f"{stamp}-queue")
        final_ent = sandbox / "data" / "weapon-entitlements.json"
        shutil.copy2(final_ent, out_dir / "weapon-entitlements.json")
        aces_patch = gui_patch = None
        target_hashes = {}
        target_hashes_packed = False
        if items:
            if pack_final:
                final_aces = sandbox / "client" / "aces.vromfs.bin"
                final_gui = sandbox / "client" / "gui.vromfs.bin"
                WOP.pack_archive(overlay_state["_base_aces_img"], overlay_state["aces"],
                                 final_aces, archive_name="aces")
                WOP.pack_archive(overlay_state["_base_gui_img"], overlay_state["gui"],
                                 final_gui, archive_name="gui")
                target_hashes = {"gui": sha256_file(final_gui), "aces": sha256_file(final_aces)}
                target_hashes_packed = True
        else:
            target_hashes = {
                "gui": sha256_file(BASE_DIR / "gui.vromfs.bin"),
                "aces": sha256_file(BASE_DIR / "aces.vromfs.bin"),
            }
            target_hashes_packed = True
        if items:
            aces_patch = out_dir / f"{QUEUE_ACES_ID}-1.0.0.woppatch"
            gui_patch = out_dir / f"{QUEUE_GUI_ID}-1.0.0.woppatch"
            readme = out_dir / "queue-README.md"
            readme.write_text(
                "Nuclear Loadout Tool deployment queue\n"
                "Items:\n" +
                "\n".join(f"- {r['kind']}: {r['id']}" for r in results) + "\n",
                encoding="utf-8", newline="\n",
            )
            if pack_final:
                WOP.build_patch(BASE_DIR / "aces.vromfs.bin", final_aces, aces_patch,
                                patch_id=QUEUE_ACES_ID, name="Nuclear Loadout Tool (queue / ACES)",
                                version="1.0.0", description="Deployment queue composite ACES patch",
                                readme_path=readme, archive_name_override="aces")
                WOP.build_patch(BASE_DIR / "gui.vromfs.bin", final_gui, gui_patch,
                                patch_id=QUEUE_GUI_ID, name="Nuclear Loadout Tool (queue / GUI)",
                                version="1.0.0", description="Deployment queue composite GUI patch",
                                readme_path=readme, archive_name_override="gui")
            else:
                _build_patch_from_state(
                    BASE_DIR / "aces.vromfs.bin", overlay_state["_base_aces_img"],
                    overlay_state["aces"], aces_patch,
                    patch_id=QUEUE_ACES_ID, name="Nuclear Loadout Tool (queue / ACES)",
                    version="1.0.0", description="Deployment queue composite ACES patch",
                    readme_path=readme, archive_name="aces")
                _build_patch_from_state(
                    BASE_DIR / "gui.vromfs.bin", overlay_state["_base_gui_img"],
                    overlay_state["gui"], gui_patch,
                    patch_id=QUEUE_GUI_ID, name="Nuclear Loadout Tool (queue / GUI)",
                    version="1.0.0", description="Deployment queue composite GUI patch",
                    readme_path=readme, archive_name="gui")
            if stage:
                _stage_patch_for_wop(aces_patch)
                _stage_patch_for_wop(gui_patch)
        info = {
            "ok": True, "manifestSchema": 2, "mode": "queue",
            "outDir": portable_path(out_dir),
            "acesPatch": aces_patch.name if aces_patch else "",
            "guiPatch": gui_patch.name if gui_patch else "",
            "entitlement": "weapon-entitlements.json",
            "acesPatchSHA256": sha256_file(aces_patch) if aces_patch else "",
            "guiPatchSHA256": sha256_file(gui_patch) if gui_patch else "",
            "entitlementSHA256": sha256_file(out_dir / "weapon-entitlements.json"),
            "targetHashes": target_hashes,
            "targetHashesPacked": target_hashes_packed,
            "baseHashes": base_meta.get("gameHashes") or {},
            "items": results, "warnings": warnings,
            "active": {
                "aces": str((ACTIVE_PATCH_DIR if stage else out_dir) / aces_patch.name) if aces_patch else "",
                "gui": str((ACTIVE_PATCH_DIR if stage else out_dir) / gui_patch.name) if gui_patch else "",
            },
            "empty": not bool(items),
        }
        (out_dir / "tool-manifest.json").write_text(
            json.dumps({k: v for k, v in info.items() if k != "active"}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        _progress("done", "合并补丁生成完成")
        return info
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def queue_build(payload: dict | None = None) -> dict:
    payload = payload or {}
    if payload.get("items") is not None:
        items = payload["items"]
    else:
        items = queue_get()["items"]
    info = _build_queue(items, pack_final=False, stage=False,
                        force_standard=bool(payload.get("forceStandardRow")))
    lang_names = _base_localization_names()
    lang_names.update(_queue_localization_names(items))
    lang_patch = _build_queue_lang_patch(lang_names, TOOL_DIR / info["outDir"])
    if lang_patch:
        info["langPatch"] = lang_patch.name
        info["langPatchSHA256"] = sha256_file(lang_patch)
        info["active"]["lang"] = str(lang_patch)
        manifest = TOOL_DIR / info["outDir"] / "tool-manifest.json"
        manifest.write_text(
            json.dumps({k: v for k, v in info.items() if k != "active"}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return info


def _set_wop_state(archive: str, patch_paths: list) -> None:
    WOP.state_set_patches(archive, [Path(p).resolve() for p in patch_paths])


def _queue_localization_names(items: list) -> dict:
    """Map custom weapon stems to their in-game display names."""
    names = {}
    for item in items:
        kind, iid, spec = _item_spec(item)
        entries = []
        if kind == "mount":
            try:
                mount = weapon_mount_get(iid)["mount"]
            except Exception:
                continue
            entries.append((
                mount.get("variant") or {},
                mount.get("name") or "",
                Path(str(mount.get("baseWeapon") or "")).stem,
            ))
        else:
            fallback = str(spec.get("label") or "")
            if not fallback:
                try:
                    fallback = str(loadout_get(iid)["loadout"].get("name") or "")
                except Exception:
                    fallback = ""
            for mount in spec.get("mounts") or []:
                entries.append((
                    mount.get("variant") or {},
                    fallback,
                    Path(str(mount.get("weapon") or "")).stem,
                ))
            for rep in ((spec.get("whole") or {}).get("replacements") or []):
                entries.append((
                    rep.get("variant") or {},
                    str(rep.get("label") or rep.get("name") or fallback),
                    Path(str(rep.get("weapon") or "")).stem,
                ))
        for variant, fallback, base_stem in entries:
            if not variant.get("enabled"):
                continue
            stem = sanitize(
                variant.get("name") or (f"{base_stem}_variant" if base_stem else ""),
                "variant",
            )
            if not stem:
                continue
            label = str(
                variant.get("displayName")
                or variant.get("label")
                or fallback
                or pretty_name(stem)
            ).strip()
            if label:
                names[stem] = label
    return names


def _base_localization_names() -> dict:
    """Names for custom weapons shipped by the active base ACES layer."""
    return {}  # No bundled ACES layer; only local variants need translation.


def _library_localization_names() -> dict:
    """Display names for all saved custom weapon variants."""
    names = {}
    try:
        weapon_files = sorted(LIB_WEAPONS_DIR.glob("*.json"))
    except Exception:
        weapon_files = []
    for p in weapon_files:
        try:
            d = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        v = d.get("variant") or {}
        if not v.get("enabled"):
            continue
        stem = sanitize(v.get("name") or "", "variant")
        if not stem:
            continue
        label = str(
            v.get("displayName") or v.get("label") or d.get("name") or pretty_name(stem)
        ).strip()
        if label:
            names[stem] = label
    try:
        loadout_files = sorted(LIB_LOADOUTS_DIR.glob("*.json"))
    except Exception:
        loadout_files = []
    for p in loadout_files:
        try:
            d = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        fallback = str(d.get("label") or d.get("name") or "")
        for mount in d.get("mounts") or []:
            v = mount.get("variant") or {}
            if not v.get("enabled"):
                continue
            stem = sanitize(v.get("name") or "", "variant")
            if not stem:
                continue
            label = str(
                v.get("displayName") or v.get("label") or fallback or pretty_name(stem)
            ).strip()
            if label:
                names[stem] = label
    return names


def _localize_weapon_csv(raw: bytes, names: dict) -> bytes:
    """Add weapons/<stem> and weapons/<stem>/short rows to units_weaponry.csv."""
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()

    def fields(line):
        try:
            return next(csv.reader([line], delimiter=";"))
        except Exception:
            return []

    full_tpl = None
    short_tpl = None
    for line in lines:
        f = fields(line)
        if not f:
            continue
        if f[0] == "weapons/su_rds37":
            full_tpl = f
        elif f[0] == "weapons/su_rds37/short":
            short_tpl = f
        if full_tpl and short_tpl:
            break
    if full_tpl is None or short_tpl is None:
        for line in lines:
            f = fields(line)
            if not f or not f[0].startswith("weapons/"):
                continue
            if f[0].endswith("/short"):
                short_tpl = short_tpl or f
            elif full_tpl is None:
                full_tpl = f
            if full_tpl and short_tpl:
                break
    if full_tpl is None or short_tpl is None:
        raise ValueError("units_weaponry.csv 缺少武器名称模板行")

    # Never overwrite existing official or previously installed rows.  A
    # custom variant must use a new file name; if it collides, keep the
    # existing localization and report no change for that key.
    existing_keys = set()
    for line in lines:
        f = fields(line)
        if f:
            existing_keys.add(f[0])
    names = {
        stem: label for stem, label in names.items()
        if f"weapons/{stem}" not in existing_keys
        and f"weapons/{stem}/short" not in existing_keys
    }
    if not names:
        return raw

    custom_keys = set()
    for stem in names:
        custom_keys.add(f"weapons/{stem}")
        custom_keys.add(f"weapons/{stem}/short")
    kept = []
    for line in lines:
        f = fields(line)
        if f and f[0] in custom_keys:
            continue
        kept.append(line)

    def make_row(template, key, label):
        f = list(template)
        f[0] = key
        for i in range(1, len(f)):
            if f[i] != "":
                f[i] = label
        out = io.StringIO()
        csv.writer(
            out, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_ALL
        ).writerow(f)
        return out.getvalue().rstrip("\r\n")

    for stem, label in names.items():
        kept.append(make_row(full_tpl, f"weapons/{stem}", label))
        kept.append(make_row(short_tpl, f"weapons/{stem}/short", label))
    result = nl.join(kept) + nl
    return result.encode("utf-8-sig" if bom else "utf-8")


def _build_queue_lang_patch(names: dict, out_dir: Path):
    """Build a WOP lang patch with custom weapon display-name rows."""
    if not names:
        return None
    baseline = _loader_baseline("lang")
    base_path = Path(baseline["path"])
    base_img = WOP.read_archive(base_path)
    members = dict(base_img.members)
    member = "lang/units_weaponry.csv"
    if member not in members:
        raise ValueError("lang 基线缺少 units_weaponry.csv")
    changed = _localize_weapon_csv(members[member], names)
    if changed == members[member]:
        return None
    members[member] = changed
    target = out_dir / "lang.target.vromfs.bin"
    WOP.pack_archive(base_img, members, target, archive_name="lang")
    patch = out_dir / f"{QUEUE_LANG_ID}-1.0.0.woppatch"
    WOP.build_patch(
        base_path, target, patch,
        patch_id=QUEUE_LANG_ID,
        name="Nuclear Loadout Tool (queue / language)",
        version="1.0.0",
        description="Custom weapon display names",
        archive_name_override="lang",
    )
    try:
        target.unlink()
    except OSError:
        pass
    return patch


def _direct_lang_names(info: dict) -> dict:
    names = _base_localization_names()
    try:
        names.update(_queue_localization_names(_queue_items_from_file()))
    except Exception:
        pass
    names.update(info.get("langNames") or {})
    return names


def _reset_lang_to_base() -> None:
    """Remove the tool language layer without WOP's metadata-injecting empty sync."""
    state = _load_wop_state()
    non_tool = []
    for e in _enabled(state, "lang"):
        if _is_tool_patch(e):
            continue
        p = _resolve_wop_entry_path(e)
        if not p.is_file():
            raise ValueError(f"WOP 启用的 lang 补丁文件不存在: {p}")
        non_tool.append(p)
    if non_tool:
        _set_wop_state("lang", non_tool)
        run_wop(["sync", "--archive", "lang", "--install", "--game-root", str(GAME)])
        return
    rec = WOP.get_baseline("lang")
    if not rec:
        return
    installed = WOP.install_archive_file(
        Path(rec["path"]), "lang", GAME, force=True
    )
    st = WOP.load_patch_state()
    entry = st.setdefault("archives", {}).setdefault("lang", {})
    entry["enabled"] = []
    entry["baselineSHA256"] = rec.get("sha256")
    entry["lastOutputSHA256"] = installed.get("sha256")
    entry["lastAppliedEnabled"] = []
    now = WOP.now_utc() if hasattr(WOP, "now_utc") else _now_iso()
    entry["updatedUTC"] = now
    entry["lastSyncedUTC"] = now
    WOP.save_patch_state(st)
    WOP.write_patch_status()


def _ensure_info_lang_patch(info: dict):
    """Create/reuse the language patch for a direct build/install info dict."""
    out_dir = TOOL_DIR / info.get("outDir", "")
    existing = str(info.get("langPatch") or "")
    if existing:
        p = out_dir / existing
        if p.is_file():
            return p
    names = _direct_lang_names(info)
    if not names:
        return None
    patch = _build_queue_lang_patch(names, out_dir)
    if patch:
        info["langPatch"] = patch.name
        info["langPatchSHA256"] = sha256_file(patch)
        try:
            manifest = out_dir / "tool-manifest.json"
            manifest.write_text(
                json.dumps(
                    {k: v for k, v in info.items() if k != "active"},
                    ensure_ascii=False, indent=2,
                ) + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass
    return patch


def queue_apply(payload: dict | None = None) -> dict:
    payload = payload or {}
    if game_running():
        raise RuntimeError("游戏正在运行，请先完全退出游戏再应用队列。")
    check_cancel()
    items = payload.get("items") if payload.get("items") is not None else queue_get()["items"]
    # Build first (read-only) so a bad queue never touches the game.
    # Apply through WOP directly; WOP may add metadata members (for example
    # scripts/offline/installed_patches.nut), so a pre-packed
    # target archive hash is not a valid post-install expectation.
    info = _build_queue(items, pack_final=False, stage=False,
                        force_standard=bool(payload.get("forceStandardRow")))
    check_cancel()
    lang_names = _base_localization_names()
    lang_names.update(_queue_localization_names(items))
    lang_patch = _build_queue_lang_patch(
        lang_names, TOOL_DIR / info["outDir"]
    ) if lang_names else None
    if lang_patch:
        info["langPatch"] = lang_patch.name
        info["langPatchSHA256"] = sha256_file(lang_patch)
        _progress("apply", "已生成自定义武器显示名语言补丁")
    check_cancel()
    _progress("apply", "正在备份当前游戏/WOP 状态...")
    _prepare_install()
    backup = create_backup()
    state = _load_wop_state()
    try:
        check_cancel()
        if items:
            for name in (info.get("acesPatch"), info.get("guiPatch")):
                if name:
                    _stage_patch_for_wop(TOOL_DIR / info["outDir"] / name)
        check_cancel()
        if lang_patch:
            _stage_patch_for_wop(lang_patch)
        for archive, tool_id, patch_file in (
            ("aces", QUEUE_ACES_ID, ACTIVE_PATCH_DIR / f"{QUEUE_ACES_ID}-1.0.0.woppatch"),
            ("gui", QUEUE_GUI_ID, ACTIVE_PATCH_DIR / f"{QUEUE_GUI_ID}-1.0.0.woppatch"),
        ):
            non_tool = []
            for e in _enabled(state, archive):
                if _is_tool_patch(e):
                    continue
                p = _resolve_wop_entry_path(e)
                if not p.is_file():
                    raise ValueError(f"WOP 启用的补丁文件不存在: {p} ({e.get('id')})")
                non_tool.append(p)
            if items:
                non_tool.append(patch_file)
            _set_wop_state(archive, non_tool)
            check_cancel()
        if lang_patch:
            non_tool = []
            for e in _enabled(state, "lang"):
                if _is_tool_patch(e):
                    continue
                p = _resolve_wop_entry_path(e)
                if not p.is_file():
                    raise ValueError(f"WOP 启用的 lang 补丁文件不存在: {p} ({e.get('id')})")
                non_tool.append(p)
            non_tool.append(ACTIVE_PATCH_DIR / lang_patch.name)
            _set_wop_state("lang", non_tool)
            check_cancel()
        else:
            state_now = _load_wop_state()
            if any(_is_tool_patch(e) for e in _enabled(state_now, "lang")):
                _reset_lang_to_base()
        _progress("apply", "正在重建 ACES（WOP 官方重建，约 1~2 分钟）...")
        run_wop(["sync", "--archive", "aces", "--install", "--game-root", str(GAME)])
        check_cancel()
        _progress("apply", "正在重建 GUI 并写入 entitlement...")
        run_wop(["sync", "--archive", "gui", "--install", "--game-root", str(GAME)])
        check_cancel()
        if lang_patch:
            _progress("apply", "正在写入自定义武器显示名...")
            run_wop(["sync", "--archive", "lang", "--install", "--game-root", str(GAME)])
            check_cancel()
        ent = TOOL_DIR / info["outDir"] / "weapon-entitlements.json"
        shutil.copy2(ent, GAME / "data" / "weapon-entitlements.json")
        check_cancel()
        # WOP is authoritative: it may inject GUI metadata members during sync.
        # Verify current archives against WOP's recorded lastOutput.
        state_after = _load_wop_state()
        actual_hashes = {}
        verify_archives = ["gui", "aces"] + (["lang"] if lang_patch else [])
        for archive in verify_archives:
            got = sha256_file(_archive_current_path(archive))
            last = _wop_archive_output(state_after, archive)
            if last and got != last:
                raise RuntimeError(
                    f"{archive} 应用后与 WOP lastOutput 不一致: {got[:12]} != {last[:12]}"
                )
            actual_hashes[archive] = got
        info["targetHashes"] = actual_hashes
        applied = {
            "schema": "nuclear-loadout-queue-state/1",
            "items": items, "appliedAt": _now_iso(),
            "contentHash": _queue_content_hash(items),
            "targetHashes": info.get("targetHashes") or {},
            "info": {k: v for k, v in info.items() if k not in ("active",)},
        }
        check_cancel()
        _queue_applied_path().write_text(
            json.dumps(applied, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _progress("done", "队列应用完成")
    except Exception:
        restore_backup(backup)
        raise
    info["install"] = {"ok": True, "backup": str(backup), "needsRestart": True}
    info["status"] = queue_status()
    return info


def env_status() -> dict:
    state = _load_wop_state()
    base_meta = _load_base_meta()
    base_problems = []
    if base_meta is not None:
        try:
            _validate_base(base_meta)
        except Exception as e:
            base_problems.append(str(e))
    wop_consistency = {}
    for archive in ("gui", "aces", "game"):
        cur = sha256_file(_archive_current_path(archive)) if _archive_current_path(archive).exists() else "MISSING"
        last = _wop_archive_output(state, archive)
        wop_consistency[archive] = {
            "current": cur, "lastOutput": last,
            "consistent": bool(last) and cur == last,
        }
    man = {}
    try:
        b = json.loads((GAME / "data" / "client-build.json").read_text("utf-8-sig"))
        man = {
            "gui": b.get("guiSHA256"), "aces": b.get("acesSHA256"),
            "baseAces": ((b.get("resourceBuild") or {}).get("baseAcesSHA256")),
            "clientVersion": b.get("clientVersion"),
        }
    except Exception:
        pass
    return {
        "ok": True,
        "gameRunning": game_running(),
        "gameRoot": str(GAME), "patchLoaderDir": str(BUNDLED_LOADER_DIR), "patchStateDir": str(WOP_DIR), "workDir": str(WORK_DIR),
        "cache": cache_summary(),
        "clientVersion": client_version(),
        "hashes": {
            "gui": sha256_file(GAME / "client" / "gui.vromfs.bin"),
            "aces": sha256_file(GAME / "client" / "aces.vromfs.bin"),
            "baseAces": sha256_file(base_aces_path()) if base_aces_path().exists() else "",
            "entitlement": sha256_file(GAME / "data" / "weapon-entitlements.json"),
        },
        "manifest": man,
        "wopConsistency": wop_consistency,
        "base": {
            "captured": base_meta is not None,
            "valid": base_meta is not None and not base_problems,
            "problems": base_problems,
            "meta": base_meta,
        },
        "queue": queue_status(),
        "patches": patch_status(),
        "toolVersion": TOOL_VERSION,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
LIGHT_COMMANDS = {
    "cache-info", "cache-clear", "library-info",
    "weapon-mount-list", "weapon-mount-get", "weapon-mount-new",
    "weapon-mount-delete", "weapon-mount-rename",
    "loadout-list", "loadout-get", "loadout-new", "loadout-save",
    "loadout-delete", "loadout-rename", "loadout-copy",
}

def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))


def read_stdin_json():
    raw = sys.stdin.read()
    if not raw.strip():
        raise ValueError("missing JSON spec on stdin")
    return json.loads(raw)


def read_stdin_json_optional():
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    return json.loads(raw)


def main():
    global PROGRESS_FILE, CANCEL_FILE
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-root", required=True)
    ap.add_argument("--patchloader-dir", default="")
    ap.add_argument("command", choices=["list-targets", "analyze", "list-weapons", "weapon-info",
                                        "weapon-template", "plan", "build", "install", "rollback",
                                        "status", "cache-info", "cache-clear", "cache-build-templates",
                                        "library-info", "weapon-mount-list", "weapon-mount-get",
    "weapon-mount-new", "weapon-mount-save", "weapon-mount-delete", "weapon-mount-rename", "weapon-mount-copy", "weapon-deploy",
    "blk-fields", "field-catalog", "whole-presets",
    "loadout-list", "loadout-get", "loadout-new", "loadout-save", "loadout-delete", "loadout-rename", "loadout-copy",
                                        "env-status", "preflight", "patch-status",
                                        "queue-get", "queue-save", "queue-capture-base",
                                        "queue-build", "queue-apply", "queue-status"])
    ap.add_argument("--unit")
    ap.add_argument("--weapon")
    ap.add_argument("--backup", default="")
    ap.add_argument("--id", default="")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--max-models", type=int, default=None)
    ap.add_argument("--template-max-scan", type=int, default=None)
    ap.add_argument("--refresh-template", action="store_true")
    ap.add_argument("--cancel-file", default="")
    args = ap.parse_args()
    progress_path = os.environ.get("NUKE_TOOL_PROGRESS_FILE")
    if progress_path:
        PROGRESS_FILE = Path(progress_path)
    cancel_path = args.cancel_file or os.environ.get("NUKE_TOOL_CANCEL_FILE") or ""
    if cancel_path:
        CANCEL_FILE = Path(cancel_path)
    try:
        init(Path(args.game_root), args.patchloader_dir or None,
             light=args.command in LIGHT_COMMANDS)
        if args.command == "list-targets":
            emit(list_targets())
        elif args.command == "list-weapons":
            emit(list_weapons())
        elif args.command == "status":
            emit(status())
        elif args.command == "cache-info":
            emit({"ok": True, **cache_summary()})
        elif args.command == "cache-clear":
            emit(cache_clear())
        elif args.command == "cache-build-templates":
            emit(build_all_templates(max_models=args.max_models))
        elif args.command == "weapon-template":
            if not args.weapon:
                raise ValueError("--weapon required")
            wi = weapon_info(args.weapon, with_template=False)
            icon = (wi.get("info") or {}).get("iconType") or "" if wi.get("ok") else ""
            emit({"ok": True, "weapon": args.weapon,
                  "template": template_summary(args.weapon, max_scan=80, icon_type=icon)})
        elif args.command == "library-info":
            emit(library_info())
        elif args.command == "weapon-mount-list":
            emit(weapon_mount_list())
        elif args.command == "weapon-mount-get":
            emit(weapon_mount_get(args.id))
        elif args.command == "weapon-mount-new":
            emit(weapon_mount_new(read_stdin_json_optional()))
        elif args.command == "weapon-mount-save":
            emit(weapon_mount_save(read_stdin_json()))
        elif args.command == "weapon-mount-delete":
            emit(weapon_mount_delete(args.id))
        elif args.command == "weapon-mount-rename":
            payload = read_stdin_json()
            emit(library_rename("mount", payload.get("id"), payload.get("newId")))
        elif args.command == "weapon-mount-copy":
            payload = read_stdin_json()
            emit(weapon_mount_copy(str(payload.get("id") or ""), str(payload.get("name") or "")))
        elif args.command == "blk-fields":
            emit(blk_fields(read_stdin_json()))
        elif args.command == "field-catalog":
            payload = read_stdin_json()
            emit(field_catalog(bool(payload.get("refresh"))))
        elif args.command == "whole-presets":
            if not args.unit:
                raise ValueError("--unit required")
            emit(whole_presets(args.unit))
        elif args.command == "weapon-deploy":
            payload = read_stdin_json()
            if args.install:
                payload["install"] = True
            emit(deploy_weapon_mount(payload))
        elif args.command == "loadout-list":
            emit(loadout_list())
        elif args.command == "loadout-get":
            emit(loadout_get(args.id))
        elif args.command == "loadout-new":
            emit(loadout_new(read_stdin_json_optional()))
        elif args.command == "loadout-save":
            emit(loadout_save(read_stdin_json()))
        elif args.command == "loadout-delete":
            emit(loadout_delete(args.id))
        elif args.command == "loadout-rename":
            payload = read_stdin_json()
            emit(library_rename("loadout", payload.get("id"), payload.get("newId")))
        elif args.command == "loadout-copy":
            payload = read_stdin_json()
            emit(loadout_copy(str(payload.get("id") or ""), str(payload.get("name") or "")))
        elif args.command == "env-status":
            emit(env_status())
        elif args.command == "preflight":
            emit({"ok": True, "toolVersion": TOOL_VERSION, "clientVersion": client_version(),
                  "gameRoot": str(GAME), "patchLoaderDir": str(BUNDLED_LOADER_DIR), "patchStateDir": str(WOP_DIR), "loaderVersion": WOP.TOOL_VERSION})
        elif args.command == "patch-status":
            emit(patch_status())
        elif args.command == "queue-get":
            emit(queue_get())
        elif args.command == "queue-save":
            emit(queue_save(read_stdin_json()))
        elif args.command == "queue-capture-base":
            payload = read_stdin_json_optional()
            emit(capture_base(remove_tool_patches=bool(payload.get("removeToolPatches"))))
        elif args.command == "queue-build":
            emit(queue_build(read_stdin_json_optional()))
        elif args.command == "queue-apply":
            emit(queue_apply(read_stdin_json_optional()))
        elif args.command == "queue-status":
            emit({"ok": True, "status": queue_status()})
        elif args.command == "analyze":
            if not args.unit:
                raise ValueError("--unit required")
            emit(analyze(args.unit))
        elif args.command == "weapon-info":
            if not args.weapon:
                raise ValueError("--weapon required")
            emit(weapon_info(
                args.weapon,
                max_scan=(80 if args.template_max_scan is None else args.template_max_scan),
                refresh_template=args.refresh_template,
            ))
        elif args.command == "plan":
            spec = read_stdin_json()
            plan = normalize_plan(spec)
            plan.pop("_variantTexts", None)
            plan.pop("_entText", None)
            plan.pop("_entPath", None)
            emit(plan)
        elif args.command in ("build", "install"):
            spec = read_stdin_json()
            plan = normalize_plan(spec)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            out_dir = new_output_dir(f"{stamp}-{sanitize(plan['unit'])}-{sanitize(plan['row'])}")
            plan["_variantTexts"] = plan.get("_variantTexts", {})
            info = build_patches(plan, out_dir, spec)
            if args.command == "install" or args.install:
                info["install"] = install_built(info)
            emit(info)
        elif args.command == "rollback":
            emit(rollback(args.backup))
    except ConflictError as e:
        emit({"ok": False, "conflict": e.conflict, "error": str(e)})
        sys.exit(1)
    except Cancelled as e:
        emit({"ok": False, "cancelled": True, "error": str(e)})
        sys.exit(1)
    except Exception as e:
        emit({"ok": False, "error": str(e)})
        sys.exit(1)


if __name__ == "__main__":
    main()

"""Unit catalog view: searchable index over data/unit-catalog.json.

Display names come from client/lang.vromfs.bin (read-only). Falls back to raw
ids when the archive cannot be opened.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

from config_model import GROUPS

SHOP_GROUP_TO_KIND_GROUP = {
    "army": "army",
    "aviation": "aviation",
    "helicopters": "aviation",
    "boats": "fleet",
    "ships": "fleet",
}

AIR_KINDS = {"exp_fighter": "fighter", "exp_assault": "assault",
             "exp_bomber": "bomber", "exp_helicopter": "helicopter"}
NAVAL_KINDS = {"exp_destroyer": "destroyer", "exp_cruiser": "cruiser",
               "exp_torpedo_boat": "torpedo_boat", "exp_torpedo_gun_boat": "torpedo_boat",
               "exp_gun_boat": "gun_boat", "exp_submarine_chaser": "gun_boat",
               "exp_naval_ferry_barge": "gun_boat"}
ARMY_KINDS = {"exp_light_tank": "light", "exp_medium_tank": "medium", "exp_tank": "medium",
              "exp_heavy_tank": "heavy", "exp_tank_destroyer": "td", "exp_SPAA": "spaa",
              "exp_human": "human"}
EXTRA_KIND_LABELS = {"human": "步兵武器"}

_ZW_CHARS = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"))


def _clean_name(text) -> str:
    """去掉名称里的零宽字符与不换行空格（游戏 CSV 用它们做断行提示）。"""
    return str(text).translate(_ZW_CHARS).replace("\xa0", " ").strip()


def _lang_archive(root: Path):
    """Open client/lang.vromfs.bin; raise on failure."""
    tools = root / "tools"
    sys.path.insert(0, str(tools))
    for rel in ("work/python-libs", "work/vromfs-tool/src"):
        sys.path.insert(0, str(root / rel))
    import extract_resources  # noqa: F401
    from vromfs.bin import BinFile
    from vromfs.vromfs import VromfsFile
    return VromfsFile(BinFile(root / "client/lang.vromfs.bin"))


def _csv_rows(archive, name: str):
    data = archive.unpack_into(Path(name)).getvalue()
    text = data.decode("utf-8-sig", errors="replace")
    return csv.reader(io.StringIO(text), delimiter=";")


def _local_data_dir() -> Path:
    """随工具分发的名称表目录：frozen 时 _MEIPASS/data，源码时 gui/data。"""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "data"
    return Path(__file__).resolve().parent / "data"


def _load_local_names(filename: str) -> dict:
    path = _local_data_dir() / filename
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


MAIN_SUBTREE = "主科技树"


def load_subtree_map() -> dict:
    path = _local_data_dir() / "unit-subtrees-zh.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    glyphs = data.get("glyphs") if isinstance(data.get("glyphs"), dict) else {}
    hints = data.get("idHints") if isinstance(data.get("idHints"), dict) else {}
    special = data.get("specialGlyphs") if isinstance(data.get("specialGlyphs"), dict) else {}
    operators = data.get("operatorHints") if isinstance(data.get("operatorHints"), dict) else {}
    return {"glyphs": glyphs, "idHints": hints, "specialGlyphs": special,
            "operatorHints": operators}


def resolve_subtree(uid: str, name: str, table: dict) -> str:
    """按运营商 ID 后缀/旗标前缀推断子树；识别不了归入主科技树。"""
    operator = (table.get("operatorHints") or {}).get(uid)
    if operator:
        return str(operator)
    uid_low = str(uid).lower()
    hints = table.get("idHints") or {}
    for token in sorted(hints, key=len, reverse=True):
        if token.lower() in uid_low:
            return str(hints[token])
    clean = _clean_name(name)
    if clean:
        first = clean[0]
        glyphs = table.get("glyphs") or {}
        if first in glyphs:
            return str(glyphs[first])
        # Special glyphs (▄/␗/...) are economy/export badges, not reliable
        # subtree markers.  When no operatorCountry exists, use the shop tree
        # (main) instead of inventing an "export" subtree.
    return MAIN_SUBTREE


def load_unit_display_names(root: Path) -> dict:
    """unit id -> 中文显示名；优先读随工具分发的导出表，其次读 lang.vromfs.bin。"""
    local = _load_local_names("unit-names-zh.json")
    if local:
        return local
    try:
        archive = _lang_archive(Path(root))
        names = {}
        rows = _csv_rows(archive, "lang/units.csv")
        next(rows, None)
        for row in rows:
            if len(row) <= 10:
                continue
            raw = row[0].strip()
            zh = row[10].strip()
            if not raw or not zh:
                continue
            bare = raw.rsplit("/", 1)[-1]
            names.setdefault(bare, zh)
            base = re.sub(r"_\d+$", "", bare)
            if base and base != bare:
                names.setdefault(base, zh)
        return names
    except Exception:
        return {}


def load_country_display_names(root: Path) -> dict:
    """country_xxx -> 中文名；优先本地导出表，其次 _common_languages.csv。"""
    local = _load_local_names("country-names-zh.json")
    if local:
        return local
    try:
        archive = _lang_archive(Path(root))
        names = {}
        rows = _csv_rows(archive, "lang/_common_languages.csv")
        next(rows, None)
        for row in rows:
            if len(row) <= 10:
                continue
            key = row[0].strip()
            if not key.startswith("country_"):
                continue
            zh = row[10].strip()
            if zh:
                names.setdefault(key, zh)
        return names
    except Exception:
        return {}


class UnitIndex:
    """轻量索引：unit id -> 展示信息（名称/国家/类别/BR），供搜索与筛选。"""

    def __init__(self, root):
        self.root = Path(root)
        self.names = load_unit_display_names(self.root)
        self.countries = load_country_display_names(self.root)
        self.subtrees = load_subtree_map()
        self.entries = []
        self.by_id = {}
        self._kinds = {}
        self._build()

    def _build(self):
        catalog_path = self.root / "data" / "unit-catalog.json"
        try:
            catalog = json.loads(catalog_path.read_text(encoding="utf-8-sig")).get("units", {})
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"读取单位目录失败：{catalog_path}\n{exc}\n"
                "（文件可能正在被其他工具写入，请稍后重试）") from exc
        if not isinstance(catalog, dict):
            raise ValueError(f"单位目录格式无效：{catalog_path}")
        kinds_path = self.root / "data" / "unit-kinds.json"
        try:
            self._kinds = json.loads(kinds_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            self._kinds = {}
        for uid, unit in catalog.items():
            if not isinstance(unit, dict) or not uid:
                continue
            kind = self.kind_of(uid, unit)
            name = _clean_name(self.names.get(uid, uid))
            entry = {
                "id": uid,
                "name": name,
                "searchName": name.lower(),
                "country": unit.get("country", ""),
                "subtree": resolve_subtree(uid, name, self.subtrees),
                "kind": kind or "",
                "shopGroup": unit.get("shopGroup", ""),
                "brArcade": self._number(unit.get("battleRatings", {}).get("arcade", unit.get("battleRating"))),
                "brRealistic": self._number(unit.get("battleRatings", {}).get("realistic", unit.get("battleRating"))),
                "inShop": bool(unit.get("inShop")),
                "class": unit.get("class", ""),
            }
            self.entries.append(entry)
            self.by_id[uid] = entry

    @staticmethod
    def _number(value):
        try:
            return round(float(value), 1)
        except (TypeError, ValueError):
            return None

    def kind_of(self, uid, unit=None):
        kind = self._kinds.get(uid)
        if kind:
            return kind
        unit = unit or {}
        cls = unit.get("class") or unit.get("unitClass") or ""
        group = unit.get("shopGroup", "")
        if group in ("aviation", "helicopters"):
            return AIR_KINDS.get(cls)
        if group in ("boats", "ships"):
            return NAVAL_KINDS.get(cls)
        return ARMY_KINDS.get(cls)

    def group_of(self, uid):
        entry = self.by_id.get(uid, {})
        return SHOP_GROUP_TO_KIND_GROUP.get(entry.get("shopGroup", ""), "")

    def br_of(self, uid, mode):
        entry = self.by_id.get(uid, {})
        return entry.get("brArcade" if mode == "arcade" else "brRealistic")

    def country_label(self, key):
        if not key:
            return ""
        zh = self.countries.get(key)
        return f"{zh} ({key})" if zh else key

    def search(self, query="", br_min=None, br_max=None, country="", subtree="", kind="",
               mode="arcade", group="", all_groups=False):
        """按 id/名称、BR 区间、国家、类别、兵种（陆/空/海）筛选；返回 entry 列表。

        all_groups=True 时忽略兵种过滤（用于“显示所有载具”，包括步兵武器等非标准兵种）。
        """
        q = _clean_name(query).lower()
        results = []
        br_key = "brArcade" if mode == "arcade" else "brRealistic"
        for entry in self.entries:
            if group and not all_groups and SHOP_GROUP_TO_KIND_GROUP.get(entry["shopGroup"], "") != group:
                continue
            if q:
                if q not in entry["id"].lower() and q not in entry["searchName"]:
                    continue
            if br_min is not None and br_max is not None:
                br = entry.get(br_key)
                if br is None or not (br_min <= br <= br_max):
                    continue
            if country and entry["country"] != country:
                continue
            if subtree and entry.get("subtree") != subtree:
                continue
            if kind and entry["kind"] != kind:
                continue
            results.append(entry)
        results.sort(key=lambda e: (e.get(br_key) is None, e.get(br_key) or 0, e["id"]))
        return results

    def country_keys(self):
        return sorted({e["country"] for e in self.entries if e["country"]})

    def subtree_keys(self, country=None):
        entries = self.entries
        if country:
            entries = [e for e in entries if e.get("country") == country]
        return sorted({e.get("subtree") for e in entries if e.get("subtree")})

    def subtree_label(self, key):
        return key or MAIN_SUBTREE

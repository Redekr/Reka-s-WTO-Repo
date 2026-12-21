#!/usr/bin/env python3
"""Nuclear Loadout Tool desktop GUI (Tkinter).

Run with system Python 3.13 (has Tk):
    py -3.13 nuclear_loadout_gui.py
or use the built exe in dist/.

The GUI collects a spec and invokes nuclear_loadout_core.py with the game's
runtime Python (it needs the game's blk/vromfs libraries).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

TOOL_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DATA_DIR = TOOL_DIR / "data"
CORE_PATH = TOOL_DIR / "nuclear_loadout_core.py"
CONFIG_PATH = TOOL_DIR / "library" / "tool-config.json"
LEGACY_CONFIG_PATH = TOOL_DIR / "tool-config.json"
FAVORITES_PATH = TOOL_DIR / "field-favorites.json"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

CATEGORIES = [
    ("全部", "all"), ("炸弹", "bombguns"), ("火箭/导弹", "rocketguns"),
    ("挂架/容器", "containers"), ("吊舱/设备", "equipment"), ("副油箱", "drop_tank"),
    ("助推器/挂载", "payloadguns"), ("鱼雷", "torpedoes"), ("水雷/炸弹", "mines"),
]
FOLDER_LABELS = {
    "bombguns": "炸弹", "rocketguns": "火箭/导弹", "containers": "挂架/容器",
    "equipment": "吊舱/设备", "drop_tank": "副油箱", "payloadguns": "助推器/挂载",
    "torpedoes": "鱼雷", "mines": "水雷/炸弹",
}
TRIGGER_VALUES = [
    "bombs", "guided bombs", "atgm", "aam", "rockets", "fuel tanks",
    "targetingPod", "torpedoes", "mines", "payload", "boosters", "additional gun", "gunner0",
]

NUCLEAR_CONVERT_FOLDERS = ("bombguns", "rocketguns")
DEFAULT_FIELD_FAVORITES = [
    "rocket.yield", "rocket.explosiveType", "rocket.explosiveMass", "rocket.guidanceType",
    "rocket.explosionEffect", "rocket.groundCollisionEffect", "rocket.waterCollisionEffect",
    "bomb.yield", "bomb.explosiveType", "bomb.explosiveMass",
    "bomb.explosionEffect", "bomb.groundCollisionEffect", "bomb.waterCollisionEffect",
]


def auto_nuclear_damage(yield_kt) -> int:
    y = float(yield_kt)
    if y <= 10:
        return 200000
    if y <= 100:
        return 1200000
    if y <= 500:
        return 16000000
    return 58000000


def auto_nuclear_icon(yield_kt) -> str:
    y = float(yield_kt)
    if y <= 10:
        return "bombs_large_nuke"
    if y <= 100:
        return "bombs_heavy_middle_nuke"
    return "bombs_heavy_nuke"


def load_field_favorites():
    try:
        if FAVORITES_PATH.exists():
            data = json.loads(FAVORITES_PATH.read_text("utf-8-sig"))
            migrated = False
            if isinstance(data, list):
                # v1.3.12 format: one-time migration, add newly built-in fields.
                out = []
                for item in list(data) + list(DEFAULT_FIELD_FAVORITES):
                    s = str(item).strip()
                    if s and s not in out:
                        out.append(s)
                migrated = True
                try:
                    FAVORITES_PATH.write_text(
                        json.dumps({"schema": 2, "favorites": out}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                except Exception:
                    pass
            elif isinstance(data, dict):
                out = []
                for item in data.get("favorites") or []:
                    s = str(item).strip()
                    if s and s not in out:
                        out.append(s)
            else:
                out = list(DEFAULT_FIELD_FAVORITES)
            return out
    except Exception:
        pass
    return list(DEFAULT_FIELD_FAVORITES)


def save_field_favorites(items):
    try:
        values = []
        for item in items or []:
            s = str(item).strip()
            if s and s not in values:
                values.append(s)
        FAVORITES_PATH.write_text(
            json.dumps({"schema": 2, "favorites": values}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass


def load_config():
    try:
        for path in (CONFIG_PATH, LEGACY_CONFIG_PATH):
            if path.exists():
                data = json.loads(path.read_text("utf-8-sig"))
                if path == LEGACY_CONFIG_PATH and not CONFIG_PATH.exists():
                    save_config(data)
                return data
    except Exception:
        pass
    return {}


def save_config(cfg):
    try:
        payload = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(payload, encoding="utf-8")
        # Keep the old root file in sync for users running an older build.
        LEGACY_CONFIG_PATH.write_text(payload, encoding="utf-8")
    except Exception:
        pass


BLK_EDITOR_TYPES = ("r", "i", "b", "t", "p2", "p3", "p4")


def validate_gui_blk_value(ftype, value):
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


class ValuePickerDialog:
    """Searchable dropdown for a BLK field value catalog."""

    def __init__(self, app, title, field_label, values, current=""):
        self.app = app
        self.title = title
        self.field_label = field_label
        self.values = list(values or [])
        self.current = str(current or "")
        self.result = None
        self.top = tk.Toplevel(app.root)
        self.top.title(f"{title} — {field_label}")
        self.top.geometry("760x560")
        self.top.minsize(620, 420)
        self.top.transient(app.root)
        self._build()
        self._refresh()
        self.top.grab_set()
        app.root.wait_window(self.top)

    def _build(self):
        top = self.top
        bar = ttk.Frame(top, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Label(bar, text="搜索:").pack(side="left")
        self.search_var = tk.StringVar()
        search_entry = ttk.Entry(bar, textvariable=self.search_var, width=40)
        search_entry.pack(side="left", padx=6)
        self.search_var.trace_add("write", lambda *_: self._refresh())
        ttk.Label(bar, text=f"{self.field_label} · 共 {len(self.values)} 个目录值；也可取消后手动输入").pack(side="left", padx=8)
        ttk.Button(bar, text="取消", command=self._cancel).pack(side="right")
        ttk.Button(bar, text="使用选中值", command=self._pick).pack(side="right", padx=6)
        frame = ttk.Frame(top, padding=(8, 0, 8, 8))
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("value", "count", "example"), show="headings", selectmode="browse")
        for col, text, width in (("value", "值", 360), ("count", "使用次数", 80), ("example", "示例武器", 260)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="w", stretch=(col in ("value", "example")))
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tree.bind("<Double-1>", lambda _e: self._pick())
        self.tree.bind("<Return>", lambda _e: self._pick())
        self.top.bind("<Escape>", lambda _e: self._cancel())
        self.top.after_idle(search_entry.focus_set)

    def _match(self, row):
        q = (self.search_var.get() or "").strip().lower()
        if not q:
            return True
        value = str(row.get("value", ""))
        examples = " ".join(str(x) for x in (row.get("examples") or []))
        return q in value.lower() or q in examples.lower()

    def _refresh(self):
        self.tree.delete(*self.tree.get_children())
        chosen = None
        for row in self.values:
            if not self._match(row):
                continue
            value = str(row.get("value", ""))
            iid = value
            n = 2
            while self.tree.exists(iid):
                iid = f"{value}#{n}"
                n += 1
            display = value if value != "" else "(空)"
            examples = ", ".join(str(x) for x in (row.get("examples") or [])[:3])
            self.tree.insert("", "end", iid=iid, values=(display, row.get("count", 0), examples))
            if value == self.current and chosen is None:
                chosen = iid
        children = self.tree.get_children()
        if chosen and self.tree.exists(chosen):
            self.tree.selection_set(chosen)
            self.tree.see(chosen)
        elif children:
            self.tree.selection_set(children[0])

    def _pick(self):
        sel = self.tree.selection()
        if not sel:
            return
        vals = self.tree.item(sel[0], "values")
        value = str(vals[0]) if vals else ""
        if value == "(空)":
            value = ""
        self.result = value
        self.top.destroy()

    def _cancel(self):
        self.result = None
        self.top.destroy()


class BlkFieldDialog:
    """Edit every scalar BLK field with input boxes; returns fieldEdits."""

    def __init__(self, app, base_weapon, fields, baseline, blocks, favorites):
        self.app = app
        self.base_weapon = base_weapon
        self.fields = {f["ident"]: dict(f) for f in (fields or [])}
        self.baseline = {f["ident"]: dict(f) for f in (baseline or [])}
        self.blocks = list(blocks or [{"path": "", "label": "(根)"}])
        self.favorites = [str(x) for x in (favorites or [])]
        self.result = None
        self._catalog_values = []
        self.order = [f["ident"] for f in (fields or [])]
        self.top = tk.Toplevel(app.root)
        self.top.title("完整 BLK 字段编辑 — 核弹/武器挂载工具")
        self.top.geometry("1080x760")
        self.top.minsize(900, 620)
        self.top.transient(app.root)
        self._build()
        self._refresh()
        self.top.grab_set()
        app.root.wait_window(self.top)

    def _build(self):
        top = self.top
        bar = ttk.Frame(top, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Label(bar, text="搜索字段:").pack(side="left")
        self.search_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.search_var, width=36).pack(side="left", padx=6)
        self.search_var.trace_add("write", lambda *_: self._refresh())
        ttk.Label(bar, text="选中字段后在下方输入框修改；★收藏字段会显示在常用字段区").pack(side="left", padx=8)
        ttk.Button(bar, text="取消", command=self._cancel).pack(side="right")
        ttk.Button(bar, text="应用字段修改", command=self._apply).pack(side="right", padx=6)

        tree_frame = ttk.Frame(top, padding=(8, 0, 8, 4))
        tree_frame.pack(fill="both", expand=True)
        cols = ("fav", "path", "type", "value")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        for col, text, width in (
            ("fav", "收藏", 46), ("path", "字段路径", 330),
            ("type", "类型", 55), ("value", "当前值", 560),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="w", stretch=(col == "value"))
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        edit = ttk.LabelFrame(top, text="编辑选中字段（输入框）", padding=8)
        edit.pack(fill="x", padx=8, pady=(0, 4))
        ttk.Label(edit, text="路径").grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.sel_path_var = tk.StringVar()
        ttk.Entry(edit, textvariable=self.sel_path_var, state="readonly", width=38).grid(row=0, column=1, sticky="ew", padx=(0, 10))
        ttk.Label(edit, text="类型").grid(row=0, column=2, sticky="w", padx=(0, 4))
        self.sel_type_var = tk.StringVar(value="r")
        ttk.Combobox(edit, textvariable=self.sel_type_var, values=BLK_EDITOR_TYPES,
                     state="readonly", width=7).grid(row=0, column=3, sticky="w", padx=(0, 10))
        ttk.Label(edit, text="值").grid(row=0, column=4, sticky="w", padx=(0, 4))
        self.sel_value_var = tk.StringVar()
        self.sel_value_entry = ttk.Entry(edit, textvariable=self.sel_value_var)
        self.sel_value_entry.grid(row=0, column=5, sticky="ew")
        self.sel_value_entry.bind("<Return>", lambda _e: self._update_selected())
        edit.columnconfigure(5, weight=1)
        btns = ttk.Frame(edit)
        btns.grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 0))
        ttk.Button(btns, text="更新选中字段", command=self._update_selected).pack(side="left")
        self.pick_btn = ttk.Button(btns, text="选择目录值…", command=self._pick_selected_value, state="disabled")
        self.pick_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="删除选中字段", command=self._delete_selected).pack(side="left", padx=6)
        self.fav_btn = ttk.Button(btns, text="☆ 收藏 / 取消收藏", command=self._toggle_favorite)
        self.fav_btn.pack(side="left", padx=6)
        ttk.Label(btns, text="修改后点“更新选中字段”，最后点上方“应用字段修改”").pack(side="left", padx=8)

        add = ttk.LabelFrame(top, text="新增字段（写入现有父块；父块选“(根)”写到文件末尾）", padding=8)
        add.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Label(add, text="父块").grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.add_parent_var = tk.StringVar()
        self.add_parent_box = ttk.Combobox(add, textvariable=self.add_parent_var, state="readonly", width=34)
        self.add_parent_box["values"] = [f"{b['label']}  [{b['path'] or '(根)'}]" for b in self.blocks]
        if self.blocks:
            self.add_parent_var.set(self.add_parent_box["values"][0])
        self.add_parent_box.grid(row=0, column=1, sticky="w", padx=(0, 10))
        ttk.Label(add, text="字段名").grid(row=0, column=2, sticky="w", padx=(0, 4))
        self.add_key_var = tk.StringVar()
        ttk.Entry(add, textvariable=self.add_key_var, width=22).grid(row=0, column=3, sticky="w", padx=(0, 10))
        ttk.Label(add, text="类型").grid(row=0, column=4, sticky="w", padx=(0, 4))
        self.add_type_var = tk.StringVar(value="r")
        ttk.Combobox(add, textvariable=self.add_type_var, values=BLK_EDITOR_TYPES,
                     state="readonly", width=7).grid(row=0, column=5, sticky="w", padx=(0, 10))
        ttk.Label(add, text="值").grid(row=0, column=6, sticky="w", padx=(0, 4))
        self.add_value_var = tk.StringVar()
        ttk.Entry(add, textvariable=self.add_value_var, width=28).grid(row=0, column=7, sticky="w")
        ttk.Button(add, text="添加字段", command=self._add_field).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(add, text="字段名只能是字母/数字/下划线；同一父块内不能重名（已有字段请直接在列表中编辑）。",
                  foreground="#666").grid(row=1, column=2, columnspan=6, sticky="w", pady=(6, 0))
        for i in (7,):
            add.columnconfigure(i, weight=1)

    def _selected(self):
        sel = self.tree.selection()
        return sel[0] if sel else ""

    def _on_select(self, _evt=None):
        ident = self._selected()
        if not ident or ident not in self.fields:
            return
        f = self.fields[ident]
        self.sel_path_var.set(ident)
        self.sel_type_var.set(f.get("type") or "r")
        self.sel_value_var.set(f.get("value") or "")
        _spec, values = self.app._catalog_values_for(ident)
        self._catalog_values = values
        self.pick_btn.config(state="normal" if values else "disabled")
        self.top.after_idle(self.sel_value_entry.focus_set)

    def _pick_selected_value(self):
        ident = self._selected()
        if not ident or not getattr(self, "_catalog_values", None):
            return
        spec, values = self.app._catalog_values_for(ident)
        label = f"{spec['label']} · {ident}" if spec else ident
        dlg = ValuePickerDialog(
            self.app, "选择字段值", label, values, self.sel_value_var.get().strip(),
        )
        if dlg.result is None:
            return
        self.sel_value_var.set(dlg.result)
        self._update_selected()

    def _refresh(self, keep=None):
        keep = keep or self._selected()
        query = (self.search_var.get() or "").strip().lower()
        self.tree.delete(*self.tree.get_children())
        for ident in self.order:
            f = self.fields.get(ident)
            if not f:
                continue
            if query and query not in ident.lower() and query not in str(f.get("value", "")).lower():
                continue
            fav = "★" if ident in self.favorites else ""
            self.tree.insert("", "end", iid=ident, values=(fav, ident, f.get("type", ""), f.get("value", "")))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
            self.tree.see(keep)
        elif self.tree.get_children():
            self.tree.selection_set(self.tree.get_children()[0])

    def _update_selected(self):
        ident = self._selected()
        if not ident or ident not in self.fields:
            messagebox.showinfo("提示", "请先在列表中选择一个字段", parent=self.top)
            return
        try:
            ftype = self.sel_type_var.get().strip()
            value = validate_gui_blk_value(ftype, self.sel_value_var.get())
        except ValueError as e:
            messagebox.showwarning("提示", str(e), parent=self.top)
            return
        f = self.fields[ident]
        f["type"] = ftype
        f["value"] = value
        self._refresh(keep=ident)

    def _delete_selected(self):
        ident = self._selected()
        if not ident:
            return
        self.fields.pop(ident, None)
        self.order = [x for x in self.order if x != ident]
        self.sel_path_var.set("")
        self.sel_value_var.set("")
        children = self.tree.get_children()
        self._refresh(keep=(children[0] if children else None))

    def _toggle_favorite(self):
        ident = self._selected()
        if not ident:
            messagebox.showinfo("提示", "请先选择字段", parent=self.top)
            return
        if ident in self.favorites:
            self.favorites = [x for x in self.favorites if x != ident]
        else:
            self.favorites.append(ident)
        self._refresh(keep=ident)

    def _add_field(self):
        label = self.add_parent_var.get()
        parent = ""
        for b in self.blocks:
            if f"{b['label']}  [{b['path'] or '(根)'}]" == label:
                parent = b["path"]
                break
        key = self.add_key_var.get().strip()
        if not key or not key.replace("_", "").isalnum() or key[0].isdigit():
            messagebox.showwarning("提示", "字段名只能包含字母、数字、下划线，且不能以数字开头", parent=self.top)
            return
        if any(ch in key for ch in ".#"):
            messagebox.showwarning("提示", "字段名不能包含 . 或 #", parent=self.top)
            return
        ident = f"{parent}.{key}" if parent else key
        if ident in self.fields or any(f.get("path") == ident for f in self.fields.values()):
            messagebox.showwarning("提示", "该字段已存在；请直接在列表中选中编辑", parent=self.top)
            return
        ftype = self.add_type_var.get().strip()
        try:
            value = validate_gui_blk_value(ftype, self.add_value_var.get())
        except ValueError as e:
            messagebox.showwarning("提示", str(e), parent=self.top)
            return
        field = {
            "ident": ident, "path": ident, "block": parent, "key": key,
            "type": ftype, "value": value, "indent": "", "occ": 0,
        }
        self.fields[ident] = field
        self.order.append(ident)
        self.add_key_var.set("")
        self.add_value_var.set("")
        self._refresh(keep=ident)

    def _apply(self):
        edits = {}
        for ident, field in self.fields.items():
            base = self.baseline.get(ident)
            if base is None or str(field.get("value", "")) != str(base.get("value", "")) or field.get("type") != base.get("type"):
                edits[ident] = {"action": "set", "type": field.get("type") or "r", "value": field.get("value", "")}
        for ident in self.baseline:
            if ident not in self.fields:
                edits[ident] = {"action": "delete"}
        # Validate before closing: build a temporary fieldEdits and ask core.
        self.favorites = [x for x in self.favorites if x]
        self.result = {"fieldEdits": edits, "favorites": list(self.favorites)}
        self.top.destroy()

    def _cancel(self):
        self.result = None
        self.top.destroy()


def tool_path(value):
    return (TOOL_DIR / value).resolve()


def discover_game():
    for parent in (TOOL_DIR, *TOOL_DIR.parents):
        if (parent / "data/client-build.json").is_file():
            return str(parent)
    return ""


def portable_setting(value):
    if not value:
        return ""
    try:
        return Path(os.path.relpath(tool_path(value), TOOL_DIR)).as_posix()
    except ValueError:  # another drive: explicit local selection only
        return str(tool_path(value))


def loader_path(game, value):
    return tool_path(value) if value else None


class App:
    def __init__(self, root: tk.Tk, game_root: str | None = None, check_only: bool = False, patchloader=None):
        self.root = root
        self.cfg = load_config()
        configured_game = game_root or self.cfg.get("gameRoot") or discover_game()
        self.game_root = tool_path(configured_game) if configured_game else Path("")
        configured_wop = patchloader if patchloader is not None else self.cfg.get("patchloaderDir", "")
        self.patchloader_root = loader_path(self.game_root, configured_wop)
        self._configured_game = configured_game
        self._configured_wop = configured_wop
        self.targets = []
        self.targets_filtered = []
        self.target = None
        self.analysis = None
        self.weapons = []
        self.weapon_cache = {}
        self.mounts = []
        self.whole = None
        self.plan = None
        self.last_out = ""
        self.check_only = check_only
        self._prebuild_running = False
        self._plan_running = False
        self._plan_request_id = 0
        self._plan_pending = False
        self._bg_result = None
        self._cancel_path = TOOL_DIR / "tool-cancel.flag"
        self._cancel_requested = False
        self._async_command = None
        self._async_payload = None
        self.library_mounts = []
        self.library_loadouts = []
        self.scheme_rows = []
        self.lib_current_id = None
        self.lib_bindings = []
        self.lib_info = None
        self.field_favorites = load_field_favorites()
        self.lib_field_edits = {}
        self.lib_blk_baseline = {}
        self.lib_blk_effective = {}
        self.lib_blk_blocks = []
        self.lib_fav_vars = {}
        self.lib_fav_meta = {}
        self.lib_fav_dirty = set()
        self.lib_fav_suppress = False
        self.field_catalog = None
        self.field_catalog_specs = []
        self.field_catalog_stale = False
        self._catalog_running = False
        self._catalog_result = None
        self.lib_weapon_list = []
        self.lib_existing_weapon = None
        self.current_scheme_id = None
        self.current_scheme_name = ""
        self._selected_weapon = None
        self._weapon_info = None
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        if check_only:
            self.root.after(100, self.do_check)
        else:
            self.root.after(50, self.initial_load)

    # ---------------- UI ----------------
    def _build_ui(self):
        self.root.title("核弹/武器挂载工具 v1.4.7-26309 — WOP 2.63.0.9")
        self.root.geometry("1280x860")
        self.root.minsize(1080, 720)
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except Exception:
            pass

        top = ttk.Frame(self.root, padding=(8, 6))
        top.pack(fill="x")
        row1 = ttk.Frame(top)
        row1.pack(fill="x")
        ttk.Label(row1, text="游戏根目录:").pack(side="left")
        self.game_var = tk.StringVar(value=self._configured_game)
        ttk.Entry(row1, textvariable=self.game_var, width=64).pack(side="left", padx=(4, 4), fill="x", expand=True)
        ttk.Button(row1, text="浏览...", command=self.browse_game).pack(side="left")
        self.status_var = tk.StringVar(value="未加载")
        ttk.Label(row1, textvariable=self.status_var, foreground="#555").pack(side="left", padx=10)
        self.global_stop_btn = ttk.Button(
            row1, text="停止（无损）", command=self.stop_current_operation, state="disabled",
        )
        self.global_stop_btn.pack(side="left")
        row2 = ttk.Frame(top)
        row2.pack(fill="x", pady=(4, 0))
        ttk.Label(row2, text="补丁状态目录（留空自动）:").pack(side="left")
        self.patchloader_var = tk.StringVar(value=self._configured_wop)
        ttk.Entry(row2, textvariable=self.patchloader_var, width=64).pack(side="left", padx=(4, 4), fill="x", expand=True)
        ttk.Button(row2, text="浏览...", command=self.browse_patchloader).pack(side="left")
        ttk.Button(row2, text="加载/刷新", command=self.initial_load).pack(side="left", padx=4)

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.guide_tab = ttk.Frame(self.tabs)
        self.mount_tab = ttk.Frame(self.tabs)
        self.loadout_tab = ttk.Frame(self.tabs)
        self.env_tab = ttk.Frame(self.tabs)
        self.queue_tab = ttk.Frame(self.tabs)
        self.tabs.add(self.guide_tab, text="  开始 / 使用说明  ")
        self.tabs.add(self.mount_tab, text="  ① 武器挂载库  ")
        self.tabs.add(self.loadout_tab, text="  ② 挂载方案  ")
        self.tabs.add(self.env_tab, text="  ③ 补丁 / 基线  ")
        self.tabs.add(self.queue_tab, text="  ④ 待部署队列  ")
        self._build_guide_tab()
        self._build_mount_tab()
        self._build_loadout_tab()
        self._build_env_tab()
        self._build_queue_tab()

        bottom = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="打开输出目录", command=self.open_out).pack(side="left")
        ttk.Button(bottom, text="打开武器库目录", command=self.open_library_dir).pack(side="left", padx=4)
        ttk.Button(bottom, text="打开工具说明", command=self.open_readme).pack(side="left", padx=4)
        ttk.Button(bottom, text="缓存信息", command=self.show_cache_info).pack(side="left", padx=4)
        ttk.Button(bottom, text="清理缓存", command=self.clear_cache).pack(side="left", padx=4)
        ttk.Button(bottom, text="预建模板缓存", command=self.prebuild_templates).pack(side="left", padx=4)
        self.hint = ttk.Label(bottom, text="提示：生成补丁只读游戏；安装/回滚必须先完全退出游戏。", foreground="#555")
        self.hint.pack(side="right")

    def _build_guide_tab(self):
        outer = ttk.Frame(self.guide_tab, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="先选游戏根目录，再按需要放进待部署队列", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(outer, text="选择 WOP 2.63.0.9 根目录（含 client/、data/）。内置完整 PatchLoader 3.0.0-26309，直接从工具包运行，不复制程序到游戏目录。\n"
                              "① 武器挂载库：创建/修改武器（如 KB1 30kt → O27 35kt）并绑定多机型/多槽位；② 挂载方案：给一架飞机配多挂点。\n"
                              "③ 补丁 / 基线：检测 WOP 补丁顺序与归档状态，管理队列基线；④ 待部署队列：选择最终生效的挂载/方案，一次生成一套合并补丁。",
                  wraplength=1180, justify="left", foreground="#333").pack(anchor="w", pady=(6, 8))
        txt_frame = ttk.Frame(outer)
        txt_frame.pack(fill="both", expand=True)
        guide = tk.Text(txt_frame, wrap="word", font=("Segoe UI", 10), relief="flat", background="#f7f9fc")
        gsb = ttk.Scrollbar(txt_frame, orient="vertical", command=guide.yview)
        guide.configure(yscrollcommand=gsb.set)
        guide.pack(side="left", fill="both", expand=True)
        gsb.pack(side="right", fill="y")
        text = r"""【路径 A：只想要一个新武器 / 把它放进游戏的自定义挂载编辑模式】
1. 点上方“① 武器挂载库”标签。
2. 点左侧“新建”。
3. 在“基础武器”里选类别（建议先选“全部”）并搜索原武器，例如搜索 KB1，选 cn_kb1_30kt。
4. 保持勾选“克隆并生成新变体”，填写：
   - 名称：显示给你自己看的名字，例如 O27 35kt
   - 变体文件名：写进游戏的武器文件名，例如 cn_o27_35kt_variant
 - 新当量：例如 35；质量/近炸半径/引信时间/damage 按需改
  - iconType 通常保持 bombs_heavy_middle_nuke / bombs_heavy_nuke
  - 游戏内显示名：写进 lang 语言包，游戏里武器列表显示这个名字（不填则用挂载名称）
5. 在“绑定机型与槽位”里点“添加绑定（多机型/多槽位）”：选一架飞机、按住 Ctrl 选一个或多个槽位，点“添加所选槽位”；再换另一架飞机继续加。这样同一个武器挂载就绑到了多个机型、多个槽位。
6. 点“保存到武器挂载库”。文件保存在工具目录 library\weapons\ 和 library\weapons\files\。
7. 退出游戏后，在④加入并应用队列。工具会：
   - 把变体武器文件写进 ACES；
   - 为每个绑定的机型/槽位增加挂点预设、wpcost 组件、custom_presets 和 entitlement；
   - 不创建标准装载行。
8. 重启游戏，进入该飞机的“编辑挂载（自定义挂载）”，在对应槽位里就能选到 O27；不要把“武器挂载”理解成标准装载方案。

【路径 B：给一架飞机配一套多挂点方案】
1. 点上方“② 挂载方案”标签。
2. 左侧搜索并选择机型（同名改型很多，建议输入完整名称，例如 P-47D-25、F-15EX）。
3. 填“装载名”（标准行内部 ID，自动生成即可）和“显示名”。
4. 点“添加挂点”：
   - 选目标槽位（会列出该槽所有现成预设；没有预设的槽位也能选，但需手动节点/发射器）；
   - 选武器：可在“全部”里搜索，也可在对话框顶部“本地武器挂载库”里选之前保存的 O27 等；选本地武器时变体数据会自动带入；
   - 需要改数据时勾“生成新变体”；“高级配置”可覆盖 trigger/emitter/ShowNodes/bullets/external/separate/machLimit。
5. 重复添加多个槽位；看“预览”里的 trigger 来源、借用挂点、节点/发射器。
6. 点“保存方案”存到工具目录 library\loadouts\；以后点“加载方案”可继续编辑。
7. 退出游戏后，在“④ 待部署队列”加入当前方案并点“应用队列（重建 ACES）”；工具会创建标准装载行 + 自定义挂载 + entitlement，并自动备份。

【路径 C：F-15EX / 新格式机型】
- F-15EX 是游戏里的新文本格式机型；本工具已支持分析、生成自定义挂载和标准装载补丁。
- F-15EX 原生已有 GBU-53（us_gbu_53 / bru_61_bomb_pylon_gbu_53_x4 等）；要做新变体或新组合时，在武器挂载库选 GBU-53 容器，绑定到 F-15EX 槽 6/8/10 等。
- 跨类别极端组合（例如二战机挂 AIM-9）：trigger 取武器模板，节点/发射器借用目标槽位 donor；可能在预览里看到警告，必要时在“高级配置”手动改 emitter/ShowNodes。游戏内发射/投放需要实机验证。

【③ 补丁 / 基线】
1. 选择 WOP 2.63.0.9 根目录。PatchLoader 已内置 3.0.0-26309，留空即可；直接使用内置程序，自动识别现有补丁状态。输入的相对路径均以本工具目录为起点。
2. “刷新状态”显示当前启用补丁及文件校验结果。本版不安装后端或旧版基础补丁。
3. 退出游戏后捕获队列基线：不得启用本工具的 GUI/ACES 补丁，归档需与 WOP 记录一致。首次使用未启用补丁时，按客户端清单核对。

【④ 待部署队列（推荐的新方式）】
1. 先在①保存武器挂载、在②保存挂载方案。
2. 打开“④ 待部署队列”：左边选中要生效的挂载/方案（可多选）→“加入队列”；右边调整顺序/移除。队列保存的是“最终生效集合”，不是叠加层。
3. 点“生成合并补丁（不安装）”可先验证；生成一套 GUI+ACES 合并补丁到工具目录 output\\，不写游戏。
4. 退出游戏后点“应用队列（重建 ACES）”：工具从基线重新生成单一 GUI 补丁 + 单一 ACES 补丁 + entitlement，移除旧工具补丁，再同步一次（ACES 官方重建约 1~2 分钟）。
5. 以后想只保留 B、去掉 A：在队列里移除 A，再点“应用队列”即可；B 会重新生成。不要用 WOP 单独禁用 A 而保留 B（B 可能依赖 A 的 preimage）。
6. 在 WOP 里不要手动混用工具合并补丁和旧工具单补丁；工具会管理自己的固定补丁 ID。

【安装 / 回滚 / 缓存】
- 生成补丁只读游戏；真正写入必须点队列“应用队列”、或手动回滚。
- 安装前必须完全退出游戏（aces.exe 关闭）；工具会自动备份到 工具目录 runtime/backups/nuke-tool-*，失败会自动恢复，也可点“回滚最近备份”。
- 安装后必须重启游戏；新武器出现在“编辑挂载”/标准挂载里。
- 缓存位于工具目录 cache\\loadout-cache.sqlite；首次读取时生成；安装/回滚后会自动失效并重建。底部“缓存信息/清理缓存/预建模板缓存”可查看或重建。

【最短对照表】
- 改一个武器的数据（当量等）并让多架飞机都能挂 → ① 武器挂载库 → 保存 → 在④加入并应用队列。
- 给一架飞机配 AIM-9 + B28 + 副油箱等多挂点 → ② 挂载方案 → 添加挂点 → 保存 → 在④待部署队列加入 → 应用队列。
- 只是看/试，不确定 → 先在队列点“生成合并补丁（不安装）”，输出在工具目录 output\\。
- 要检测补丁和基线 → ③ 补丁 / 基线。
"""
        guide.insert("1.0", text)
        guide.config(state="disabled")
        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="① 去武器挂载库", command=lambda: self.tabs.select(self.mount_tab)).pack(side="left")
        ttk.Button(btns, text="② 去挂载方案", command=lambda: self.tabs.select(self.loadout_tab)).pack(side="left", padx=6)
        ttk.Button(btns, text="③ 补丁 / 基线", command=lambda: self.tabs.select(self.env_tab)).pack(side="left", padx=6)
        ttk.Button(btns, text="④ 待部署队列", command=lambda: self.tabs.select(self.queue_tab)).pack(side="left", padx=6)
        ttk.Button(btns, text="打开工具说明", command=self.open_readme).pack(side="left", padx=6)
        ttk.Button(btns, text="回滚最近备份", command=self.do_rollback).pack(side="left", padx=6)
        ttk.Label(btns, text="安装/回滚前请先退出游戏", foreground="#a33").pack(side="right")

    def _build_mount_tab(self):
        ttk.Label(self.mount_tab, padding=(8, 6, 8, 0), foreground="#1a4a7a",
                  text="武器挂载库步骤：① 选基础武器  →  ② 改数据（变体）并命名  →  ③ 添加绑定（可多机型、多槽位）  →  ④ 保存  →  ⑤ 退出游戏后在④加入并应用队列或先在挂载方案里使用").pack(fill="x")
        body = ttk.Panedwindow(self.mount_tab, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        # Left: saved mounts
        left = ttk.Frame(body, padding=4)
        body.add(left, weight=0)
        ttk.Label(left, text="已保存的武器挂载").pack(anchor="w")
        lb_frame = ttk.Frame(left)
        lb_frame.pack(fill="both", expand=True, pady=(4, 4))
        self.mount_list = tk.Listbox(lb_frame, width=32, height=20, exportselection=False)
        self.mount_list.pack(side="left", fill="both", expand=True)
        msb = ttk.Scrollbar(lb_frame, orient="vertical", command=self.mount_list.yview)
        msb.pack(side="right", fill="y")
        self.mount_list.config(yscrollcommand=msb.set)
        self.mount_list.bind("<<ListboxSelect>>", self.on_mount_list_select)
        mb = ttk.Frame(left)
        mb.pack(fill="x")
        ttk.Button(mb, text="新建", command=self.mount_tab_new).pack(side="left")
        ttk.Button(mb, text="复制", command=self.copy_current_mount).pack(side="left", padx=(4, 0))
        ttk.Button(mb, text="修改 ID", command=self.rename_current_mount).pack(side="left", padx=(4, 0))
        ttk.Button(mb, text="删除", command=self.mount_tab_delete).pack(side="left", padx=4)
        ttk.Button(mb, text="刷新", command=self.mount_tab_refresh).pack(side="left")
        self.mount_list_info = ttk.Label(left, text="", foreground="#555", wraplength=250, justify="left")
        self.mount_list_info.pack(anchor="w", pady=(6, 0))

        # Right: editor
        right = ttk.Frame(body, padding=4)
        body.add(right, weight=1)
        head = ttk.Frame(right)
        head.pack(fill="x")
        ttk.Label(head, text="武器挂载名称:").grid(row=0, column=0, sticky="w")
        self.lib_name_var = tk.StringVar()
        ttk.Entry(head, textvariable=self.lib_name_var, width=42).grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Button(head, text="保存到武器挂载库", command=self.mount_tab_save).grid(row=0, column=2, padx=4)
        self.lib_current_label = ttk.Label(head, text="（新建）", foreground="#777")
        self.lib_current_label.grid(row=0, column=3, sticky="w", padx=8)

        # Base weapon
        bw = ttk.LabelFrame(right, text="1) 基础武器（从游戏现有武器克隆）", padding=8)
        bw.pack(fill="x", pady=(8, 6))
        bw.columnconfigure(3, weight=1)
        ttk.Label(bw, text="类别").grid(row=0, column=0, sticky="w")
        self.lib_cat_var = tk.StringVar(value="全部")
        self.lib_cat_box = ttk.Combobox(bw, textvariable=self.lib_cat_var, state="readonly",
                                        values=[x[0] for x in CATEGORIES], width=14)
        self.lib_cat_box.grid(row=0, column=1, sticky="w", padx=(4, 12))
        self.lib_cat_box.bind("<<ComboboxSelected>>", lambda e: self.lib_filter_weapons())
        ttk.Label(bw, text="搜索").grid(row=0, column=2, sticky="w")
        self.lib_wsearch_var = tk.StringVar()
        self.lib_wsearch_var.trace_add("write", lambda *_: self.lib_filter_weapons())
        ttk.Entry(bw, textvariable=self.lib_wsearch_var, width=28).grid(row=0, column=3, sticky="ew", padx=(4, 0))
        ttk.Label(bw, text="武器模板").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.lib_weapon_var = tk.StringVar()
        self.lib_weapon_box = ttk.Combobox(bw, textvariable=self.lib_weapon_var, state="readonly")
        self.lib_weapon_box.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(4, 0), pady=(4, 0))
        self.lib_weapon_box.bind("<<ComboboxSelected>>", self.on_lib_weapon)
        self.lib_info_var = tk.StringVar(value="先在“类别/搜索/武器模板”中选择一个游戏现有武器")
        ttk.Label(bw, textvariable=self.lib_info_var, wraplength=760, foreground="#444", justify="left").grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))

        # Variant
        vf = ttk.LabelFrame(right, text="2) 武器变体（默认克隆并改数据；不覆盖原武器）", padding=8)
        vf.pack(fill="x", pady=(0, 6))
        self.lib_variant_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(vf, text="克隆并生成新变体（取消则直接使用原武器）", variable=self.lib_variant_var,
                        command=self.lib_variant_toggle).grid(row=0, column=0, columnspan=2, sticky="w")
        self.lib_nuke_var = tk.BooleanVar(value=False)
        self.lib_nuke_chk = ttk.Checkbutton(
            vf, text="转换为核战斗部（无 yield 时添加；仅炸弹/导弹）",
            variable=self.lib_nuke_var, command=self._lib_nuke_toggle,
        )
        self.lib_nuke_chk.grid(row=0, column=2, columnspan=2, sticky="w")
        self.lib_vname_var = tk.StringVar()
        self.lib_vyield_var = tk.StringVar()
        self.lib_vmass_var = tk.StringVar()
        self.lib_vradius_var = tk.StringVar()
        self.lib_vtimeout_var = tk.StringVar()
        self.lib_vdamage_var = tk.StringVar()
        self.lib_vicon_var = tk.StringVar()
        self.lib_vimage_var = tk.StringVar()
        self.lib_vdisplay_var = tk.StringVar()
        self.lib_vyield_var.trace_add("write", lambda *_: self._lib_yield_changed())
        rows = [
            ("变体文件名（无 .blk）", self.lib_vname_var), ("新当量 (kt)", self.lib_vyield_var),
            ("质量 (kg)", self.lib_vmass_var), ("近炸半径", self.lib_vradius_var),
            ("引信时间", self.lib_vtimeout_var), ("weaponDamage", self.lib_vdamage_var),
            ("iconType", self.lib_vicon_var), ("image", self.lib_vimage_var),
            ("游戏内显示名", self.lib_vdisplay_var),
        ]
        self.lib_variant_entries = []
        for i, (label, var) in enumerate(rows):
            r, c = 1 + i // 2, (i % 2) * 2
            ttk.Label(vf, text=label).grid(row=r, column=c, sticky="w", padx=(0, 4), pady=2)
            e = ttk.Entry(vf, textvariable=var, width=30)
            e.grid(row=r, column=c + 1, sticky="ew", padx=(0, 12), pady=2)
            self.lib_variant_entries.append(e)
        vf.columnconfigure(1, weight=1)
        vf.columnconfigure(3, weight=1)
        rawbar = ttk.Frame(vf)
        rawbar.grid(row=6, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.lib_blk_btn = ttk.Button(rawbar, text="完整 BLK 字段编辑…", command=self.lib_blk_edit)
        self.lib_blk_btn.pack(side="left")
        ttk.Button(rawbar, text="选择当量…", command=self.pick_yield_value).pack(side="left", padx=(6, 0))
        self.lib_blk_info_var = tk.StringVar(value="可编辑所有 BLK 字段；常用字段可收藏到下方")
        ttk.Label(rawbar, textvariable=self.lib_blk_info_var, foreground="#555").pack(side="left", padx=8)

        self.lib_fav_lf = ttk.LabelFrame(right, text="常用 BLK 字段（收藏；可直接在输入框修改）", padding=8)
        self.lib_fav_lf.pack(fill="x", pady=(0, 6))
        fav_top = ttk.Frame(self.lib_fav_lf)
        fav_top.pack(fill="x", pady=(0, 4))
        ttk.Button(fav_top, text="刷新字段值目录", command=self.refresh_field_catalog).pack(side="left")
        self.lib_catalog_info_var = tk.StringVar(value="")
        ttk.Label(fav_top, textvariable=self.lib_catalog_info_var, foreground="#555").pack(side="left", padx=8)
        self.lib_fav_inner = ttk.Frame(self.lib_fav_lf)
        self.lib_fav_inner.pack(fill="x")
        self.lib_fav_empty = ttk.Label(
            self.lib_fav_inner,
            text="暂无匹配的收藏字段；在“完整 BLK 字段编辑”里点“收藏”可固定常用字段。",
            foreground="#666", wraplength=760,
        )
        self.lib_fav_empty.pack(anchor="w")

        # Bindings
        bf = ttk.LabelFrame(right, text="3) 绑定机型与槽位（同一个武器挂载可以绑多个机型、多个槽位）", padding=8)
        bf.pack(fill="both", expand=True, pady=(0, 6))
        btb = ttk.Frame(bf)
        btb.pack(fill="x", pady=(0, 4))
        ttk.Button(btb, text="＋ 添加绑定（多机型/多槽位）", command=self.lib_add_bindings).pack(side="left")
        ttk.Button(btb, text="编辑绑定", command=self.lib_edit_binding).pack(side="left", padx=4)
        ttk.Button(btb, text="删除绑定", command=self.lib_remove_binding).pack(side="left")
        ttk.Button(btb, text="清空绑定", command=self.lib_clear_bindings).pack(side="left", padx=4)
        self.lib_binding_tree = ttk.Treeview(bf, columns=("unit", "name", "slot", "donor", "preset"), show="headings", height=5, selectmode="browse")
        for c, t, w in (("unit", "机型", 150), ("name", "机型名称", 200), ("slot", "槽位", 60), ("donor", "借用挂点", 140), ("preset", "预设名（留空=自动）", 200)):
            self.lib_binding_tree.heading(c, text=t)
            self.lib_binding_tree.column(c, width=w, anchor="w", stretch=True)
        self.lib_binding_tree.pack(fill="both", expand=True)

        # Actions
        ab = ttk.Frame(right)
        ab.pack(fill="x", pady=(4, 0))
        self.lib_build_btn = ttk.Button(ab, text="生成补丁（仅自定义挂载）", command=lambda: self.mount_tab_deploy(False))
        self.lib_build_btn.pack(side="left")
        ttk.Button(ab, text="打开武器库目录", command=self.open_library_dir).pack(side="left", padx=6)
        ttk.Label(ab, text="安装前请先退出游戏；仅自定义挂载不会创建标准装载行", foreground="#a33").pack(side="right")

    def _build_loadout_tab(self):
        hint = ttk.Label(self.loadout_tab, padding=(8, 6, 8, 0), foreground="#1a4a7a",
                         text="挂载方案步骤：① 左侧选择机型  →  ② 外挂机型点“添加挂点”；Tu-4/B-29 等内置弹舱机型点“整机挂载”  →  ③ 查看预览  →  ④ “保存方案”  →  ⑤ 在④待部署队列加入并点“应用队列”（由内置 PatchLoader 安装）")
        hint.pack(fill="x")
        body = ttk.Panedwindow(self.loadout_tab, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        # Left: aircraft search/list
        left = ttk.Frame(body, padding=4)
        body.add(left, weight=0)
        ttk.Label(left, text="目标机型（可搜索）").pack(anchor="w")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_target_list())
        ttk.Entry(left, textvariable=self.search_var).pack(fill="x", pady=(2, 4))
        self.target_count = ttk.Label(left, text="", foreground="#555")
        self.target_count.pack(anchor="w")
        lb_frame = ttk.Frame(left)
        lb_frame.pack(fill="both", expand=True)
        self.target_list = tk.Listbox(lb_frame, width=34, height=13, exportselection=False)
        self.target_list.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(lb_frame, orient="vertical", command=self.target_list.yview)
        sb.pack(side="right", fill="y")
        self.target_list.config(yscrollcommand=sb.set)
        self.target_list.bind("<<ListboxSelect>>", self.on_target_select)
        self.target_info = ttk.Label(left, text="", wraplength=300, justify="left", foreground="#333")
        self.target_info.pack(anchor="w", pady=(4, 0))
        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=(8, 4))
        sched_head = ttk.Frame(left)
        sched_head.pack(fill="x")
        ttk.Label(sched_head, text="挂载方案库（点击加载）").pack(side="left")
        ttk.Button(sched_head, text="复制方案", command=self.copy_current_scheme).pack(side="right", padx=(0, 4))
        ttk.Button(sched_head, text="修改当前 ID", command=self.rename_current_scheme).pack(side="right")
        sl_frame = ttk.Frame(left)
        sl_frame.pack(fill="both", expand=True, pady=(2, 0))
        self.scheme_list = tk.Listbox(sl_frame, width=34, height=8, exportselection=False)
        self.scheme_list.pack(side="left", fill="both", expand=True)
        ssb = ttk.Scrollbar(sl_frame, orient="vertical", command=self.scheme_list.yview)
        ssb.pack(side="right", fill="y")
        self.scheme_list.config(yscrollcommand=ssb.set)
        self.scheme_list.bind("<<ListboxSelect>>", self.on_scheme_list_select)

        # Right: loadout editor
        right = ttk.Frame(body, padding=4)
        body.add(right, weight=1)
        head = ttk.Frame(right)
        head.pack(fill="x")
        ttk.Label(head, text="装载名:").grid(row=0, column=0, sticky="w")
        self.row_var = tk.StringVar()
        ttk.Entry(head, textvariable=self.row_var, width=42).grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(head, text="方案显示名:").grid(row=0, column=2, sticky="w")
        self.label_var = tk.StringVar()
        ttk.Entry(head, textvariable=self.label_var, width=32).grid(row=0, column=3, sticky="w", padx=(4, 0))
        self.row_var.trace_add("write", lambda *_: self.schedule_plan())
        self.label_var.trace_add("write", lambda *_: self.schedule_plan())

        toolbar = ttk.Frame(right)
        toolbar.pack(fill="x", pady=(6, 4))
        ttk.Button(toolbar, text="＋ 添加挂点", command=self.add_mount).pack(side="left")
        ttk.Button(toolbar, text="整机挂载…", command=self.edit_whole_loadout).pack(side="left", padx=(4, 0))
        ttk.Button(toolbar, text="编辑挂点", command=self.edit_mount).pack(side="left", padx=4)
        ttk.Button(toolbar, text="删除挂点", command=self.remove_mount).pack(side="left")
        ttk.Button(toolbar, text="刷新预览", command=self.refresh_plan).pack(side="left", padx=(16, 0))
        ttk.Button(toolbar, text="新建方案", command=self.new_scheme).pack(side="left", padx=(16, 0))
        ttk.Button(toolbar, text="保存方案", command=self.save_scheme).pack(side="left", padx=(16, 0))
        ttk.Button(toolbar, text="加载方案", command=self.load_scheme_dialog).pack(side="left", padx=4)
        self.build_btn = ttk.Button(toolbar, text="生成补丁", command=lambda: self.do_build(False))
        self.build_btn.pack(side="right")
        ttk.Button(toolbar, text="回滚最近备份", command=self.do_rollback).pack(side="right")

        tree_frame = ttk.Frame(right)
        tree_frame.pack(fill="x")
        cols = ("slot", "weapon", "variant", "donor", "preset", "component", "count")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=7, selectmode="browse")
        headings = {"slot": "槽位", "weapon": "武器", "variant": "变体", "donor": "借用挂点", "preset": "预设名", "component": "组件", "count": "数量"}
        widths = {"slot": 50, "weapon": 230, "variant": 130, "donor": 130, "preset": 190, "component": 250, "count": 50}
        for c in cols:
            self.tree.heading(c, text=headings[c])
            self.tree.column(c, width=widths[c], anchor="w", stretch=True)
        self.tree.pack(side="left", fill="x", expand=True)
        tsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        tsb.pack(side="right", fill="y")
        self.tree.config(yscrollcommand=tsb.set)
        self.tree.bind("<Double-1>", lambda e: self.edit_mount())

        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True, pady=(6, 0))
        prev = ttk.Frame(nb)
        logf = ttk.Frame(nb)
        nb.add(prev, text="预览")
        nb.add(logf, text="日志")
        self.preview = tk.Text(prev, wrap="word", height=16, state="disabled", font=("Consolas", 9))
        self.preview.pack(fill="both", expand=True)
        self.log_text = tk.Text(logf, wrap="word", height=16, state="disabled", font=("Consolas", 9))
        self.log_text.pack(fill="both", expand=True)

    # ---------------- environment / patch / backend tab ----------------
    def _build_env_tab(self):
        outer = ttk.Frame(self.env_tab, padding=8)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer,
            text="检测 WOP 归档与补丁一致性，捕获当前队列基线。本工具不覆盖后端。",
            foreground="#1a4a7a", wraplength=1220, justify="left",
        ).pack(anchor="w")
        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(6, 4))
        ttk.Button(btns, text="刷新状态", command=self.refresh_env).pack(side="left")
        ttk.Button(btns, text="捕获队列基线", command=self.env_capture_base).pack(side="left", padx=4)


        ttk.Button(btns, text="回滚最近备份", command=self.do_rollback).pack(side="left", padx=4)
        ttk.Label(btns, text="注意：应用空队列将移除工具队列内容", foreground="#a33").pack(side="right")

        self.env_text = tk.Text(outer, wrap="word", height=9, font=("Consolas", 9), background="#f7f9fc", relief="flat")
        self.env_text.pack(fill="x", pady=(0, 6))

        pf = ttk.LabelFrame(
            outer,
            text="WOP 当前启用补丁（按归档和顺序）",
            padding=4,
        )
        pf.pack(fill="both", expand=True, pady=(0, 6))
        cols = ("archive", "id", "version", "kind", "status")
        self.env_patch_tree = ttk.Treeview(pf, columns=cols, show="headings", height=7)
        for c, t, w in (("archive", "归档", 60), ("id", "ID", 330), ("version", "版本", 80),
                        ("kind", "类型", 110), ("status", "状态", 300)):
            self.env_patch_tree.heading(c, text=t)
            self.env_patch_tree.column(c, width=w, anchor="w")
        pscroll = ttk.Scrollbar(pf, orient="vertical", command=self.env_patch_tree.yview)
        self.env_patch_tree.configure(yscrollcommand=pscroll.set)
        self.env_patch_tree.pack(side="left", fill="both", expand=True)
        pscroll.pack(side="right", fill="y")

    def refresh_env(self, show_errors=True):
        r = self.core("env-status")
        if not r.get("ok"):
            if show_errors:
                messagebox.showerror("环境状态", r.get("error", "未知错误"))
            self.log("环境状态失败: " + str(r.get("error")))
            return
        self.env_data = r
        q = r.get("queue") or {}
        p = r.get("patches") or {}
        lines = [
            f"客户端: {r.get('clientVersion')}    工具: {r.get('toolVersion')}   游戏运行中: {r.get('gameRunning')}",
            f"游戏根目录: {r.get('gameRoot')}",
            f"内置 PatchLoader: {r.get('patchLoaderDir')}", f"补丁状态: {r.get('patchStateDir')}",
            f"基线: 已捕获={q.get('baseCaptured')} 有效={q.get('baseValid')}  {q.get('baseError') or ''}",
            f"队列: {len(q.get('items') or [])} 项  已启用工具内容={q.get('active')}  待应用={q.get('dirty')}",
            "WOP 一致性: " + " ".join(
                f"{a}={'OK' if v.get('consistent') else '不一致'}" for a, v in (r.get("wopConsistency") or {}).items()
            ),
            "补丁文件检查: " + ("；".join(p.get("issues") or []) or "正常"),
        ]
        self.env_text.config(state="normal")
        self.env_text.delete("1.0", "end")
        self.env_text.insert("1.0", "\n".join(lines))
        self.env_text.config(state="disabled")
        for item in self.env_patch_tree.get_children():
            self.env_patch_tree.delete(item)
        for archive, rows in (p.get("enabled") or {}).items():
            for i, x in enumerate(rows):
                kind = "工具补丁" if x.get("tool") else "额外补丁"
                status = "已启用" + (" / 文件OK" if x.get("fileOK") else " / 文件缺失或哈希不符")
                self.env_patch_tree.insert("", "end", values=(
                    archive, x.get("id"), x.get("version"), kind, status))
        self.log(f"环境: 队列 {len(q.get('items') or [])} 项；补丁问题 {len(p.get('issues') or [])} 条")

    def env_capture_base(self):
        if self._block_if_background():
            return
        if not messagebox.askyesno(
            "捕获队列基线",
            "基线必须在不含工具补丁、且当前 GUI/ACES 与 WOP 输出或客户端清单 一致时捕获。\n"
            "当前已安装的基础补丁会成为队列的底稿。继续？",
        ):
            return
        self.set_status("正在捕获队列基线...")
        self._run_core_progress("queue-capture-base", {}, self._env_capture_done)

    def _env_capture_done(self, r):
        if not r.get("ok"):
            messagebox.showerror("捕获失败", str(r.get("error")))
            return
        self.log("已捕获队列基线: " + str(r.get("baseDir")))
        self.refresh_env()
        self.refresh_queue_tab()
        self.set_status("队列基线已捕获")
        messagebox.showinfo("完成", "已捕获队列基线。")

    # ---------------- deployment queue tab ----------------
    def _build_queue_tab(self):
        outer = ttk.Frame(self.queue_tab, padding=8)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer,
            text="待部署队列：勾选/加入最终要生效的武器挂载和挂载方案；每次修改组成，应用时会从基线重新生成一套 GUI+ACES 合并补丁。",
            foreground="#1a4a7a", wraplength=1220, justify="left",
        ).pack(anchor="w")
        self.queue_status_var = tk.StringVar(value="未加载")
        ttk.Label(outer, textvariable=self.queue_status_var, foreground="#333").pack(anchor="w", pady=(4, 4))
        self.queue_progress_var = tk.StringVar(value="")
        ttk.Label(outer, textvariable=self.queue_progress_var, foreground="#1a4a7a").pack(anchor="w")
        self.queue_progressbar = ttk.Progressbar(outer, mode="indeterminate", length=300)
        self.queue_progressbar.pack(anchor="w", pady=(2, 4))
        body = ttk.Panedwindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.LabelFrame(body, text="可加入的武器挂载 / 挂载方案", padding=4)
        body.add(left, weight=1)
        self.queue_avail_tree = ttk.Treeview(left, columns=("kind", "id", "name"), show="headings",
                                             selectmode="extended", height=16)
        for c, t, w in (("kind", "类型", 70), ("id", "ID", 200), ("name", "名称", 320)):
            self.queue_avail_tree.heading(c, text=t)
            self.queue_avail_tree.column(c, width=w, anchor="w")
        self.queue_avail_tree.pack(fill="both", expand=True)
        ttk.Button(left, text="加入队列 →", command=self.queue_add_selected).pack(pady=4)

        right = ttk.LabelFrame(body, text="待部署队列（最终生效集合）", padding=4)
        body.add(right, weight=1)
        self.queue_tree = ttk.Treeview(right, columns=("order", "kind", "id", "name"), show="headings",
                                       selectmode="extended", height=16)
        for c, t, w in (("order", "#", 35), ("kind", "类型", 70), ("id", "ID", 200), ("name", "名称", 320)):
            self.queue_tree.heading(c, text=t)
            self.queue_tree.column(c, width=w, anchor="w")
        self.queue_tree.pack(fill="both", expand=True)
        qbtns = ttk.Frame(right)
        qbtns.pack(fill="x", pady=(4, 0))
        ttk.Button(qbtns, text="上移", command=lambda: self.queue_move(-1)).pack(side="left")
        ttk.Button(qbtns, text="下移", command=lambda: self.queue_move(1)).pack(side="left", padx=4)
        ttk.Button(qbtns, text="移除", command=self.queue_remove_selected).pack(side="left")
        ttk.Button(qbtns, text="清空", command=self.queue_clear).pack(side="left", padx=4)

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(6, 0))
        ttk.Button(actions, text="捕获基线", command=self.env_capture_base).pack(side="left")
        self.queue_build_btn = ttk.Button(actions, text="生成合并补丁（不安装）", command=self.queue_build_click)
        self.queue_build_btn.pack(side="left", padx=4)
        self.queue_apply_btn = ttk.Button(actions, text="应用队列（重建 ACES，约 1~2 分钟）", command=self.queue_apply_click)
        self.queue_apply_btn.pack(side="left", padx=4)
        self.queue_stop_btn = ttk.Button(actions, text="停止（无损）", command=self.stop_current_operation, state="disabled")
        self.queue_stop_btn.pack(side="left", padx=4)
        ttk.Button(actions, text="回滚最近备份", command=self.do_rollback).pack(side="left", padx=4)
        ttk.Label(actions, text="修改组成后只保存选择，不会自动重建；点“应用队列”才重新生成并安装。",
                  foreground="#a33").pack(side="right")
        self.queue_items = []
        self.queue_available = []
        self._queue_running = False

    def refresh_queue_tab(self):
        r = self.core("queue-get")
        if not r.get("ok"):
            self.queue_status_var.set("队列读取失败: " + str(r.get("error")))
            return
        self.queue_items = r.get("items") or []
        st = r.get("status") or {}
        status = (
            f"基线: {'有效' if st.get('baseValid') else ('未捕获' if not st.get('baseCaptured') else '失效')}   "
            f"已启用工具内容: {'是' if st.get('active') else '否'}   "
            f"待应用: {'是' if st.get('dirty') else '否'}   队列 {len(self.queue_items)} 项"
        )
        if st.get("baseError"):
            status += "   " + str(st["baseError"])
        self.queue_status_var.set(status)
        all_mounts = (self.core("weapon-mount-list") or {}).get("mounts") or []
        mounts = [m for m in all_mounts if not m.get("draft")]
        all_loadouts = (self.core("loadout-list") or {}).get("loadouts") or []
        loadouts = [l for l in all_loadouts if not l.get("draft")]
        self.queue_available = (
            [{"kind": "mount", "id": m.get("id"), "name": m.get("name", "")} for m in mounts]
            + [{"kind": "loadout", "id": l.get("id"), "name": f"{l.get('name','')} [{l.get('unit','')}]" } for l in loadouts]
        )
        for i in self.queue_avail_tree.get_children():
            self.queue_avail_tree.delete(i)
        for idx, x in enumerate(self.queue_available):
            self.queue_avail_tree.insert("", "end", iid=f"avail-{idx}",
                                         values=("挂载" if x["kind"] == "mount" else "方案", x["id"], x["name"]))
        mount_names = {m.get("id"): m.get("name", "") for m in all_mounts}
        loadout_names = {l.get("id"): l.get("name", "") for l in all_loadouts}
        for i in self.queue_tree.get_children():
            self.queue_tree.delete(i)
        for idx, x in enumerate(self.queue_items):
            name = (mount_names if x.get("kind") == "mount" else loadout_names).get(x.get("id"), "")
            self.queue_tree.insert("", "end", iid=f"queue-{idx}", values=(
                idx + 1, "挂载" if x.get("kind") == "mount" else "方案", x.get("id"), name))

    def _queue_commit(self):
        r = self.core("queue-save", payload={"items": self.queue_items})
        if not r.get("ok"):
            messagebox.showerror("队列保存失败", str(r.get("error")))
            return False
        self.queue_items = r.get("items") or []
        self.refresh_queue_tab()
        return True

    def queue_add_selected(self):
        if self._block_if_background():
            return
        for iid in self.queue_avail_tree.selection():
            try:
                idx = int(str(iid).split("-")[-1])
            except Exception:
                continue
            if idx < 0 or idx >= len(self.queue_available):
                continue
            x = self.queue_available[idx]
            if not any(it.get("kind") == x["kind"] and it.get("id") == x["id"] for it in self.queue_items):
                self.queue_items.append({"kind": x["kind"], "id": x["id"]})
        self._queue_commit()

    def queue_remove_selected(self):
        if self._block_if_background():
            return
        sel = sorted([int(str(i).split("-")[-1]) for i in self.queue_tree.selection()], reverse=True)
        for idx in sel:
            if 0 <= idx < len(self.queue_items):
                del self.queue_items[idx]
        self._queue_commit()

    def queue_move(self, delta):
        if self._block_if_background():
            return
        sel = [int(str(i).split("-")[-1]) for i in self.queue_tree.selection()]
        if len(sel) != 1:
            return
        idx = sel[0]
        new = idx + delta
        if new < 0 or new >= len(self.queue_items):
            return
        self.queue_items[idx], self.queue_items[new] = self.queue_items[new], self.queue_items[idx]
        self._queue_commit()
        self.queue_tree.selection_set(f"queue-{new}")

    def queue_clear(self):
        if self._block_if_background():
            return
        if not self.queue_items:
            return
        if not messagebox.askyesno("清空队列", "清空待部署队列？（只改队列选择，不会立即卸载已生效内容）"):
            return
        self.queue_items = []
        self._queue_commit()

    def queue_build_click(self):
        if self._block_if_background():
            return
        if not self._queue_commit():
            return
        self.busy("正在从基线生成合并补丁（不安装）...")
        self._run_core_progress("queue-build", {}, self._queue_build_done)

    def _queue_build_done(self, r):
        if self._maybe_handle_conflict(r, self._queue_build_done):
            return
        if r.get("cancelled"):
            self.log("已停止（无损）: " + str(r.get("error", "")))
            messagebox.showinfo("已停止（无损）", "已停止生成合并补丁。\n未安装、未改动游戏文件；队列保持不变。")
            return
        if not r.get("ok"):
            if self._offer_remove_tool_patches(r.get("error"), self.queue_build_click):
                return
            messagebox.showerror("生成失败", str(r.get("error")))
            self.log("队列生成失败: " + str(r.get("error")))
            return
        self.last_out = r.get("outDir", "")
        self.log(f"队列合并补丁已生成（未安装）: {self.last_out}")
        for w in r.get("warnings") or []:
            self.log("警告: " + str(w))
        if r.get("empty"):
            messagebox.showinfo("完成", "队列为空；已生成空的基线清单/entitlement，不会安装。\n\n" + str(self.last_out))
        else:
            messagebox.showinfo("完成", "已生成 GUI/ACES 合并补丁（未安装）。\n\n" + str(self.last_out))

    def queue_apply_click(self):
        if self._block_if_background():
            return
        if not self._queue_commit():
            return
        if not messagebox.askyesno(
            "应用队列",
            "将从基线重新生成 GUI/ACES 合并补丁，并重建 ACES（约 1~2 分钟）。\n"
            "会移除旧工具补丁（旧层），只保留当前队列。\n\n安装前必须完全退出游戏。继续？",
        ):
            return
        self.busy("正在应用待部署队列（ACES 官方重建约需 1~2 分钟）...")
        self._run_core_progress("queue-apply", {}, self._queue_apply_done)

    def _queue_apply_done(self, r):
        if self._maybe_handle_conflict(r, self._queue_apply_done):
            return
        if r.get("cancelled"):
            self.log("已停止（无损）: " + str(r.get("error", "")))
            try:
                self.refresh_env()
                self.refresh_queue_tab()
            except Exception:
                pass
            messagebox.showinfo(
                "已停止（无损）",
                "已停止应用队列。\n若已开始写入，已恢复应用前的备份；队列仍为待应用状态，游戏文件保持原样。",
            )
            return
        if not r.get("ok"):
            if self._offer_remove_tool_patches(r.get("error"), self.queue_apply_click):
                return
            messagebox.showerror("应用失败", str(r.get("error")))
            self.log("队列应用失败: " + str(r.get("error")))
            return
        self.last_out = r.get("outDir", "")
        ins = r.get("install") or {}
        self.log(f"队列已应用，备份: {ins.get('backup')}")
        self.log(f"目标哈希: {r.get('targetHashes')}")
        self.refresh_env()
        self.refresh_queue_tab()
        messagebox.showinfo("安装完成", "当前队列已应用并重建归档。\n请完全重启游戏后测试。\n\n备份: " + str(ins.get("backup")))

    def _offer_remove_tool_patches(self, error, retry):
        text = str(error or "")
        if "工具补丁" not in text or not any(
            phrase in text for phrase in ("移除工具补丁", "重建基线", "捕获基线", "回滚")
        ):
            return False
        if not messagebox.askyesno(
            "移除旧版工具补丁",
            "检测到其他版本留下的工具补丁，导致无法捕获当前队列基线。\n\n"
            "是否移除这些工具补丁并重建队列基线，然后自动重试？\n\n"
            "这会恢复受工具补丁影响的 ACES/GUI/lang 基线；不会删除武器挂载库、挂载方案或待应用队列。",
        ):
            return True
        self.busy("正在移除旧版工具补丁并重建队列基线...")
        self._run_core_progress(
            "queue-capture-base",
            {"removeToolPatches": True},
            lambda result: self._finish_remove_tool_patches(result, retry),
        )
        return True

    def _finish_remove_tool_patches(self, result, retry):
        self.idle()
        if not result.get("ok"):
            if result.get("cancelled"):
                self.log("移除旧版工具补丁已停止")
                return
            message = str(result.get("error", "未知错误"))
            if "Permission denied" in message or "Errno 13" in message:
                message += "\n\n请退出工具，右键 NuclearLoadoutTool.exe 选择“以管理员身份运行”。"
            messagebox.showerror("移除失败", message)
            self.log("移除旧版工具补丁失败: " + str(result.get("error")))
            return
        self.log("已移除旧版工具补丁并重建队列基线，重试当前操作")
        self.refresh_env()
        retry()

    def _set_stop_buttons(self, enabled):
        state = "normal" if enabled else "disabled"
        for b in (getattr(self, "global_stop_btn", None), getattr(self, "queue_stop_btn", None)):
            if b is not None:
                try:
                    b.config(state=state)
                except Exception:
                    pass

    def stop_current_operation(self):
        if not getattr(self, "_queue_running", False):
            return
        if not getattr(self, "_stop_allowed", True):
            return
        if self._cancel_requested:
            return
        self._cancel_requested = True
        try:
            self._cancel_path.write_text("stop\n", encoding="utf-8")
        except Exception as e:
            self.log("写入停止信号失败: " + str(e))
            self._cancel_requested = False
            return
        self._set_stop_buttons(False)
        self.queue_progress_var.set("已请求停止：等待当前步骤结束，随后无损回滚…")
        self.log("已请求停止：不会保留本次半成品；若已开始写入，将在当前 WOP 步骤结束后恢复备份。")

    def _maybe_handle_conflict(self, r, done_callback):
        """Offer a manual force-overwrite when a standard row already exists."""
        if not isinstance(r, dict):
            return False
        conflict = r.get("conflict")
        if not conflict or r.get("ok"):
            return False
        # If this run was already the force-retry and still conflicts, let the
        # normal error path surface it instead of prompting in a loop.
        if (self._async_payload or {}).get("forceStandardRow"):
            return False
        labels = {
            "entitlement_standard_row": "entitlement 中已存在该行",
            "standard_row": "模型 weapon_presets 中已存在该行",
            "loadout_member": "weaponPresets 装载文件已存在",
        }
        ctype = str(conflict.get("type") or "")
        row = str(conflict.get("row") or "")
        unit = str(conflict.get("unit") or "")
        detail = labels.get(ctype, ctype or "标准行冲突")
        msg = (
            "检测到标准行冲突：\n\n"
            f"机型: {unit}\n"
            f"行名: {row}\n"
            f"类型: {detail}\n\n"
            "该行已存在于标准装载/entitlement 中。是否强制覆盖并继续？\n\n"
            "强制覆盖会替换该行在模型 weapon_presets、weaponPresets/<row>.blk "
            "与 entitlement 中的内容；写入前仍会按正常流程创建备份，失败可回滚。"
        )
        if not messagebox.askyesno("标准行冲突", msg, parent=self.root):
            self.log(f"已取消强制覆盖标准行: {unit}/{row}")
            self.set_status("已取消（标准行冲突）")
            self.queue_progress_var.set("已取消（标准行冲突）")
            return "declined"
        payload = dict(self._async_payload or {})
        payload["forceStandardRow"] = True
        self.log(f"用户确认强制覆盖标准行: {unit}/{row}（{detail}）")
        self._run_core_progress(self._async_command, payload, done_callback)
        return "retry"

    def _run_core_progress(self, command, payload, done_callback, allow_stop=True):
        if self._queue_running:
            return
        self._queue_running = True
        self._async_command = command
        try:
            self._async_payload = json.loads(json.dumps(payload or {}, ensure_ascii=False))
        except Exception:
            self._async_payload = payload
        self._stop_allowed = bool(allow_stop)
        self._cancel_requested = False
        try:
            if self._cancel_path.exists():
                self._cancel_path.unlink()
        except Exception:
            pass
        self._set_stop_buttons(allow_stop)
        for b in (getattr(self, "queue_build_btn", None), getattr(self, "queue_apply_btn", None)):
            if b is not None:
                b.config(state="disabled")
        progress_path = TOOL_DIR / "tool-progress.json"
        try:
            if progress_path.exists():
                progress_path.unlink()
        except Exception:
            pass
        game = self.game_var.get().strip()
        patchloader = self.patchloader_var.get().strip()
        box = {}

        def worker():
            try:
                box["result"] = self._core_game(
                    game, command, payload=payload, progress_file=progress_path,
                    patchloader=patchloader,
                    cancel_file=(self._cancel_path if allow_stop else None),
                )
            except Exception as e:
                box["result"] = {"ok": False, "error": str(e)}

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        self.queue_progressbar.start(10)
        self.queue_progress_var.set("正在准备...")
        last = {"message": ""}

        def poll():
            try:
                if progress_path.is_file():
                    d = json.loads(progress_path.read_text("utf-8"))
                    msg = str(d.get("message") or "")
                    if msg and msg != last["message"]:
                        last["message"] = msg
                        self.queue_progress_var.set(msg)
                        self.log("进度: " + msg)
            except Exception:
                pass
            if allow_stop and not self._cancel_requested and self._cancel_path.exists():
                self._cancel_requested = True
                self._set_stop_buttons(False)
                self.queue_progress_var.set("正在停止：等待当前步骤结束后无损回滚…")
                self.log("核心已收到停止信号，等待当前步骤结束并回滚…")
            if t.is_alive():
                self.root.after(120, poll)
                return
            try:
                t.join()
            except Exception:
                pass
            self.queue_progressbar.stop()
            self._queue_running = False
            self._stop_allowed = False
            self._set_stop_buttons(False)
            for b in (getattr(self, "queue_build_btn", None), getattr(self, "queue_apply_btn", None)):
                if b is not None:
                    b.config(state="normal")
            try:
                if progress_path.exists():
                    progress_path.unlink()
                if self._cancel_path.exists():
                    self._cancel_path.unlink()
            except Exception:
                pass
            r = box.get("result") or {"ok": False, "error": "核心没有返回结果"}
            if r.get("cancelled"):
                self.queue_progress_var.set("已停止（无损）")
            else:
                self.queue_progress_var.set("已完成" if r.get("ok") else "失败")
            self.idle()
            done_callback(r)

        self.root.after(120, poll)

    # ---------------- library / weapon mounts ----------------
    def refresh_library_mounts(self):
        r = self.core("weapon-mount-list")
        if r.get("ok"):
            self.library_mounts = [m for m in (r.get("mounts") or []) if not m.get("draft")]
        return self.library_mounts

    def mount_tab_refresh(self, select_id=None):
        r = self.core("weapon-mount-list")
        if not r.get("ok"):
            self.log("读取武器挂载库失败: " + str(r.get("error")))
            return
        self.library_mounts = r.get("mounts") or []
        self.mount_list.delete(0, "end")
        for m in self.library_mounts:
            draft = "  [草稿]" if m.get("draft") else ""
            self.mount_list.insert("end", f"{m['name']}  [{m['id']}]  ({m['bindingCount']} 绑定){draft}")
        self.mount_list_info.config(text=f"武器挂载 {len(self.library_mounts)} 个；目录: {r.get('dir', '')}\n绑定可跨多个机型和槽位；保存后可在“挂载方案”的本地武器挂载中使用。")
        try:
            self.ensure_weapons()
            self.lib_filter_weapons()
        except Exception as e:
            self.log("武器模板预加载失败: " + str(e))
        if select_id:
            for i, m in enumerate(self.library_mounts):
                if m["id"] == select_id:
                    self.mount_list.selection_clear(0, "end")
                    self.mount_list.selection_set(i)
                    self.mount_list.see(i)
                    break

    def on_mount_list_select(self, _evt=None):
        sel = self.mount_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self.library_mounts):
            m = self.library_mounts[idx]
            r = self.core("weapon-mount-get", extra=["--id", m["id"]])
            if r.get("ok"):
                self._lib_apply_mount(r["mount"])

    def _lib_apply_mount(self, mount):
        self.ensure_weapons()
        self.lib_current_id = mount.get("id")
        self.lib_current_label.config(text=f"正在编辑: {mount.get('id')}")
        self.lib_name_var.set(mount.get("name", ""))
        base_weapon = mount.get("baseWeapon", "")
        if base_weapon:
            self._lib_set_weapon(base_weapon)
        else:
            self.lib_info = None
            self.lib_existing_weapon = None
            self.lib_weapon_var.set("")
            try:
                self.lib_filter_weapons()
            except Exception:
                pass
        var = mount.get("variant") or {}
        self.lib_field_edits = json.loads(json.dumps(var.get("fieldEdits") or {}, ensure_ascii=False))
        self.lib_fav_dirty.clear()
        self.lib_variant_var.set(bool(var.get("enabled")))
        self.lib_vname_var.set(var.get("name", ""))
        self.lib_vyield_var.set(str(var.get("yield", "")) if var.get("yield") is not None else "")
        self.lib_vmass_var.set(str(var.get("mass", "")) if var.get("mass") is not None else "")
        self.lib_vradius_var.set(str(var.get("radius", "")) if var.get("radius") is not None else "")
        self.lib_vtimeout_var.set(str(var.get("timeOut", "")) if var.get("timeOut") is not None else "")
        self.lib_vdamage_var.set(str(var.get("weaponDamage", "")) if var.get("weaponDamage") is not None else "")
        self.lib_vicon_var.set(var.get("iconType", ""))
        self.lib_vimage_var.set(var.get("image", ""))
        self.lib_vdisplay_var.set(var.get("displayName", "") or var.get("label", ""))
        self.lib_nuke_var.set(bool(var.get("nuclearConversion")))
        self.lib_bindings = [dict(b) for b in (mount.get("bindings") or [])]
        self._lib_refresh_bindings()
        self._lib_refresh_variant_states()
        self._lib_refresh_favorites()

    def mount_tab_new(self):
        if self._block_if_background():
            return
        r = self.core("weapon-mount-new", payload={})
        if not r.get("ok"):
            messagebox.showerror("新建失败", str(r.get("error", "未知错误")))
            return
        m = r["mount"]
        self.mount_tab_refresh(select_id=m["id"])
        self._lib_apply_mount(m)
        self.log(f"已新建武器挂载草稿: {m['name']} ({m['id']})；请选择基础武器并保存到武器挂载库。")

    def mount_tab_clear(self):
        self.lib_current_id = None
        self.lib_current_label.config(text="（新建）")
        self.lib_name_var.set("")
        self.lib_bindings = []
        self._lib_refresh_bindings()
        self.lib_variant_var.set(True)
        self.lib_nuke_var.set(False)
        self.lib_vname_var.set(""); self.lib_vyield_var.set(""); self.lib_vmass_var.set("")
        self.lib_vradius_var.set(""); self.lib_vtimeout_var.set(""); self.lib_vdamage_var.set("")
        self.lib_vicon_var.set(""); self.lib_vimage_var.set("")
        self.lib_vdisplay_var.set("")
        self.lib_cat_var.set("全部"); self.lib_wsearch_var.set("")
        self.lib_weapon_var.set("")
        self.lib_info = None
        self.lib_existing_weapon = None
        self.lib_field_edits = {}
        self.lib_fav_dirty.clear()
        self.lib_blk_info_var.set("可编辑所有 BLK 字段；常用字段可收藏到下方")
        self.lib_info_var.set("先在“类别/搜索/武器模板”中选择一个游戏现有武器")
        try:
            self.lib_weapon_box.set("")
            self.lib_filter_weapons()
            self._lib_refresh_variant_states()
            self._lib_refresh_favorites()
        except Exception:
            pass
        if self.mount_list.curselection():
            self.mount_list.selection_clear(0, "end")

    def _lib_set_weapon(self, member):
        member = member or ""
        if not member:
            return
        self.ensure_weapons()
        folder = ""
        for f in FOLDER_LABELS:
            if f"/{f}/" in member.lower():
                folder = f
                break
        for disp, val in CATEGORIES:
            if val == folder:
                self.lib_cat_var.set(disp)
                break
        self.lib_wsearch_var.set("")
        self.lib_filter_weapons()
        for i, w in enumerate(self.lib_weapon_list):
            if w["member"].lower() == member.lower():
                self.lib_weapon_box.current(i)
                self.lib_weapon_var.set(self.lib_weapon_box.get())
                self.on_lib_weapon()
                return

    def lib_filter_weapons(self):
        if not self.weapons:
            self.ensure_weapons()
            if not self.weapons:
                self.lib_weapon_list = []
                self.lib_weapon_box["values"] = []
                return
        cat = dict(CATEGORIES).get(self.lib_cat_var.get(), "all")
        q = self.lib_wsearch_var.get().strip().lower()
        rows = []
        for w in self.weapons:
            if cat != "all" and w["folder"] != cat:
                continue
            if q and q not in w["name"].lower() and q not in w["stem"].lower() and q not in w["member"].lower():
                continue
            rows.append(w)
        self.lib_weapon_list = rows
        displays = [f"{w['name']}  [ {w['stem']} ]" for w in rows]
        cur = self.lib_weapon_var.get()
        self.lib_weapon_box["values"] = displays
        if cur in displays:
            self.lib_weapon_var.set(cur)
        else:
            self.lib_weapon_var.set("")

    def on_lib_weapon(self, _evt=None):
        idx = self.lib_weapon_box.current()
        if idx < 0 or idx >= len(self.lib_weapon_list):
            return
        w = self.lib_weapon_list[idx]
        cache = getattr(self, "_weapon_info_cache", None)
        if cache is None:
            cache = self._weapon_info_cache = {}
        if w["member"] in cache:
            r = {"ok": True, "info": cache[w["member"]]}
        else:
            # Display/apply clicks must not scan 80 flight models each time.
            # Use the already cached template (or a cheap heuristic) and let
            # explicit template/save actions scan when they actually need it.
            r = self.core("weapon-info", extra=[
                "--weapon", w["member"], "--template-max-scan", "0"
            ])
            if r.get("ok"):
                cache[w["member"]] = r["info"]
        if not r.get("ok"):
            messagebox.showerror("武器读取失败", r.get("error", "未知错误"))
            return
        self.lib_info = r["info"]
        self.lib_existing_weapon = w["member"]
        i = self.lib_info
        bits = [FOLDER_LABELS.get(i.get("folder"), i.get("folder", "")), i.get("name", "")]
        if i.get("yield"):
            bits.append(f"当量 {i['yield']:g} kt" + (" (核)" if i.get("nuclear") else ""))
        if i.get("mass"):
            bits.append(f"质量 {i['mass']:g} kg")
        if i.get("radius") is not None:
            bits.append(f"近炸半径 {i['radius']:g}")
        tpl = i.get("template") or {}
        if tpl.get("source") == "template":
            bits.append(f"trigger={tpl.get('trigger')}（模板 {tpl.get('sourceUnit')}/{tpl.get('sourcePreset')}）")
        else:
            bits.append(f"无现成模板，trigger 暂用 {tpl.get('trigger')}；可在挂载方案高级配置覆盖")
        self.lib_info_var.set(" · ".join(str(x) for x in bits))
        self.lib_nuke_var.set(False)
        self.lib_field_edits = {}
        self.lib_fav_dirty.clear()
        if self.lib_variant_var.get():
            self._lib_fill_defaults(force=True)
        self._lib_refresh_variant_states()
        self._lib_refresh_favorites()

    def _lib_refresh_variant_states(self):
        on = bool(self.lib_variant_var.get())
        i = self.lib_info or {}
        has_yield = i.get("yield") is not None
        has_radius = i.get("radius") is not None
        can_convert = on and not has_yield and i.get("folder") in NUCLEAR_CONVERT_FOLDERS
        self.lib_nuke_chk.config(state="normal" if can_convert else "disabled")
        if not can_convert:
            self.lib_nuke_var.set(False)
        converting = bool(self.lib_nuke_var.get()) and can_convert
        states = [True, has_yield or converting, True, has_radius, has_radius, True, True, True, True]
        for e, st in zip(self.lib_variant_entries, states):
            e.config(state="normal" if (on and st) else "disabled")
        if not has_yield and not converting:
            self.lib_vyield_var.set("")
        if not has_radius:
            self.lib_vradius_var.set("")
            self.lib_vtimeout_var.set("")

    def _lib_nuke_toggle(self):
        i = self.lib_info or {}
        if self.lib_nuke_var.get():
            self._lib_refresh_variant_states()
            return
        self.lib_vyield_var.set("")
        if i:
            self.lib_vdamage_var.set(str(i.get("weaponDamage", "")))
            self.lib_vicon_var.set(i.get("iconType") or "")
            self.lib_vimage_var.set(i.get("image") or "")
        self._lib_refresh_variant_states()
        try:
            self._lib_refresh_favorites()
        except Exception:
            pass

    def _lib_yield_changed(self):
        try:
            y = float(self.lib_vyield_var.get().strip())
        except Exception:
            return
        if y <= 0:
            return
        i = self.lib_info or {}
        if i.get("yield") is None and not self.lib_nuke_var.get():
            return
        self.lib_vdamage_var.set(str(auto_nuclear_damage(y)))
        current_icon = self.lib_vicon_var.get().strip()
        if not current_icon or "nuke" in current_icon.lower():
            self.lib_vicon_var.set(auto_nuclear_icon(y))

    def _lib_base_member(self):
        if self.lib_info and self.lib_existing_weapon:
            return self.lib_existing_weapon
        return ""

    def _ensure_field_catalog(self, force=False):
        if self.field_catalog is not None and not force:
            return True
        try:
            r = self.core("field-catalog", payload={"refresh": bool(force)})
        except Exception as e:
            self.log("字段值目录读取失败: " + str(e))
            return False
        if not r.get("ok"):
            self.log("字段值目录读取失败: " + str(r.get("error", "未知错误")))
            return False
        self.field_catalog = r
        self.field_catalog_specs = r.get("specs") or []
        self.field_catalog_stale = bool(r.get("stale"))
        self._update_catalog_info()
        return True

    def _update_catalog_info(self):
        if not hasattr(self, "lib_catalog_info_var"):
            return
        if self._catalog_running:
            self.lib_catalog_info_var.set("值目录：正在扫描所有弹药 BLK…")
            return
        if self.field_catalog:
            fields = self.field_catalog.get("fields") or {}
            count = sum(len(f.get("values") or []) for f in fields.values())
            suffix = "（可能过期，点“刷新字段值目录”）" if self.field_catalog_stale else ""
            self.lib_catalog_info_var.set(f"值目录：{len(fields)} 个字段 / {count} 个值{suffix}")
        else:
            self.lib_catalog_info_var.set("值目录：未加载")

    def _catalog_spec_for(self, ident):
        ident = str(ident or "")
        key = ident.split(".")[-1]
        for spec in (self.field_catalog_specs or []):
            if ident in (spec.get("paths") or []) or key in (spec.get("keys") or []):
                return spec
        return None

    def _catalog_values_for(self, ident):
        spec = self._catalog_spec_for(ident)
        if not self._ensure_field_catalog():
            return spec, []
        fields = (self.field_catalog or {}).get("fields") or {}
        def merged(spec_obj):
            merged_counts = {}
            merged_examples = {}
            for path in spec_obj.get("paths") or []:
                for row in (fields.get(path) or {}).get("values") or []:
                    value = str(row.get("value", ""))
                    merged_counts[value] = merged_counts.get(value, 0) + int(row.get("count") or 0)
                    ex = merged_examples.setdefault(value, [])
                    for item in row.get("examples") or []:
                        if item not in ex and len(ex) < 4:
                            ex.append(item)
            out = [{"value": v, "count": c, "examples": merged_examples.get(v, [])}
                   for v, c in merged_counts.items()]
            if spec_obj.get("kind") == "numeric":
                def num_key(item):
                    try:
                        return (0, float(item["value"]), item["value"])
                    except Exception:
                        return (1, 0.0, item["value"])
                out.sort(key=num_key)
            else:
                out.sort(key=lambda item: item["value"].lower())
            return out
        if spec and spec.get("mergePaths"):
            values = merged(spec)
            if values:
                return spec, values
        exact = fields.get(ident)
        if exact:
            return spec, exact.get("values") or []
        if spec:
            values = merged(spec)
            if values:
                return spec, values
        return spec, []

    def _pick_catalog_value(self, ident, current="", title="选择字段值"):
        spec, values = self._catalog_values_for(ident)
        if not values:
            messagebox.showinfo("字段值目录", "当前字段在目录中没有匹配值；可直接在输入框手动填写。")
            return None
        label = f"{spec['label']} · {ident}" if spec else ident
        dlg = ValuePickerDialog(self, title, label, values, current)
        return dlg.result

    def _pick_fav_value(self, ident):
        var = self.lib_fav_vars.get(ident)
        if var is None:
            return
        spec, _values = self._catalog_values_for(ident)
        title = f"选择{spec['label']}" if spec else "选择字段值"
        value = self._pick_catalog_value(ident, var.get().strip(), title=title)
        if value is None:
            return
        self._lib_fav_set(var, value)
        self.lib_fav_dirty.add(ident)

    def pick_yield_value(self):
        if not self._lib_base_member():
            messagebox.showinfo("提示", "请先选择基础武器")
            return
        folder = (self.lib_info or {}).get("folder")
        ident = "rocket.yield" if folder == "rocketguns" else "bomb.yield" if folder == "bombguns" else "yield"
        value = self._pick_catalog_value(ident, self.lib_vyield_var.get().strip(), title="选择武器当量 (kt)")
        if value is None or not str(value).strip():
            return
        self.lib_variant_var.set(True)
        if not self.lib_vname_var.get().strip():
            self._lib_fill_defaults(force=False)
        if (self.lib_info or {}).get("yield") is None:
            self.lib_nuke_var.set(True)
        self.lib_vyield_var.set(str(value))
        self._lib_refresh_variant_states()
        self._lib_refresh_favorites()

    def refresh_field_catalog(self):
        if self._catalog_running:
            return
        self._catalog_running = True
        self._catalog_result = None
        self._update_catalog_info()
        self.log("开始扫描所有武器 BLK 生成字段值目录（约 1-2 分钟）…")
        game = self.game_var.get().strip() or str(self.game_root)
        patchloader = self.patchloader_var.get().strip()
        def worker():
            try:
                r = self._core_game(game, "field-catalog", payload={"refresh": True}, patchloader=patchloader)
            except Exception as e:
                r = {"ok": False, "error": str(e)}
            self._catalog_result = r
        threading.Thread(target=worker, daemon=True).start()
        self.root.after(300, self._catalog_poll)

    def _catalog_poll(self):
        if self._catalog_result is None:
            self.root.after(300, self._catalog_poll)
            return
        r = self._catalog_result
        self._catalog_result = None
        self._catalog_running = False
        if not r.get("ok"):
            self.log("字段值目录刷新失败: " + str(r.get("error", "未知错误")))
            self._update_catalog_info()
            messagebox.showerror("目录刷新失败", str(r.get("error", "未知错误")))
            return
        self.field_catalog = r
        self.field_catalog_specs = r.get("specs") or []
        self.field_catalog_stale = bool(r.get("stale"))
        self._update_catalog_info()
        self._lib_refresh_favorites()
        self.log(f"字段值目录已刷新：{len(r.get('fields') or {})} 个字段")
        messagebox.showinfo("目录已刷新", f"已重建字段值目录：{len(r.get('fields') or {})} 个字段。")

    def _lib_fav_set(self, var, value):
        self.lib_fav_suppress = True
        try:
            var.set(value)
        finally:
            self.lib_fav_suppress = False

    def _lib_fav_changed(self, ident):
        if self.lib_fav_suppress:
            return
        self.lib_fav_dirty.add(ident)

    def _lib_remove_favorite(self, ident):
        self.field_favorites = [x for x in self.field_favorites if x != ident]
        save_field_favorites(self.field_favorites)
        self.lib_fav_dirty.discard(ident)
        self._lib_refresh_favorites()

    def _lib_rebuild_fav_rows(self, update_values=True):
        for child in self.lib_fav_inner.winfo_children():
            child.destroy()
        self.lib_fav_meta = {}
        shown = 0
        for ident in list(self.field_favorites):
            base = self.lib_blk_baseline.get(ident)
            eff = self.lib_blk_effective.get(ident)
            if base is None and eff is None:
                continue
            var = self.lib_fav_vars.get(ident)
            if var is None:
                var = tk.StringVar(value="")
                self.lib_fav_vars[ident] = var
                var.trace_add("write", lambda *_args, p=ident: self._lib_fav_changed(p))
            eff_exists = eff is not None
            if eff_exists:
                ftype = eff.get("type") or (base or {}).get("type") or "r"
                if update_values and ident not in self.lib_fav_dirty:
                    self._lib_fav_set(var, str(eff.get("value", "")))
            else:
                ftype = (base or {}).get("type") or "r"
                self._lib_fav_set(var, "")
                self.lib_fav_dirty.discard(ident)
            row = ttk.Frame(self.lib_fav_inner)
            row.pack(fill="x", pady=1)
            spec, catalog_values = self._catalog_values_for(ident)
            row_label = f"{spec['label']} · {ident}" if spec else ident
            ttk.Label(row, text=row_label, width=42, anchor="w").pack(side="left")
            ent = ttk.Entry(row, textvariable=var, width=32,
                            state="normal" if eff_exists else "disabled")
            ent.pack(side="left", fill="x", expand=True, padx=(4, 4))
            ttk.Label(row, text=("已删除" if not eff_exists else ftype),
                      foreground=("#999" if not eff_exists else "#555"), width=8).pack(side="left")
            if catalog_values and eff_exists:
                ttk.Button(row, text="选择", command=lambda p=ident: self._pick_fav_value(p)).pack(side="left", padx=(4, 0))
            ttk.Button(row, text="取消收藏", command=lambda p=ident: self._lib_remove_favorite(p)).pack(side="left", padx=(4, 0))
            self.lib_fav_meta[ident] = {
                "effective_exists": eff_exists, "type": ftype,
                "baseline": base, "effective": eff,
            }
            shown += 1
        if shown == 0:
            ttk.Label(
                self.lib_fav_inner,
                text="暂无匹配的收藏字段；在“完整 BLK 字段编辑”里点“收藏”可固定常用字段。",
                foreground="#666", wraplength=760,
            ).pack(anchor="w")
        self._update_catalog_info()

    def _lib_refresh_favorites_data(self, variant):
        base = self._lib_base_member()
        if not base:
            self.lib_blk_baseline = {}
            self.lib_blk_effective = {}
            self.lib_blk_blocks = []
            self._lib_rebuild_fav_rows(update_values=True)
            return False
        try:
            r = self.core("blk-fields", payload={
                "baseWeapon": base, "name": self.lib_name_var.get().strip(), "variant": variant,
            })
        except Exception:
            return False
        if not r.get("ok"):
            return False
        self.lib_blk_baseline = {f["ident"]: f for f in (r.get("baseline") or [])}
        self.lib_blk_effective = {f["ident"]: f for f in (r.get("fields") or [])}
        self.lib_blk_blocks = r.get("blocks") or []
        self._lib_rebuild_fav_rows(update_values=True)
        return True

    def _lib_apply_favorites_edits(self, variant):
        edits = dict(variant.get("fieldEdits") or {})
        for ident, meta in self.lib_fav_meta.items():
            var = self.lib_fav_vars.get(ident)
            if var is None or not meta.get("effective_exists"):
                continue
            val = var.get().strip()
            base = meta.get("baseline")
            if val == "":
                edits.pop(ident, None)
                continue
            if base is not None and val == str(base.get("value", "")):
                edits.pop(ident, None)
            else:
                edits[ident] = {"action": "set", "type": meta.get("type") or "r", "value": val}
        variant["fieldEdits"] = edits

    def _lib_refresh_favorites(self):
        if not self._lib_base_member() or not self.lib_variant_var.get():
            self.lib_blk_baseline = {}
            self.lib_blk_effective = {}
            self.lib_blk_blocks = []
            self._lib_rebuild_fav_rows(update_values=True)
            return False
        try:
            data = self._lib_collect(include_favorites=False)
        except Exception:
            return False
        return self._lib_refresh_favorites_data(data["variant"])

    def lib_blk_edit(self):
        if self._block_if_background():
            return
        if not self._lib_base_member():
            messagebox.showinfo("提示", "请先选择基础武器")
            return
        if not self.lib_variant_var.get():
            self.lib_variant_var.set(True)
            self._lib_fill_defaults(force=True)
        if not self.lib_vname_var.get().strip():
            self._lib_fill_defaults(force=False)
        self._lib_refresh_variant_states()
        try:
            data = self._lib_collect()
        except ValueError as e:
            messagebox.showwarning("提示", str(e))
            return
        r = self.core("blk-fields", payload={
            "baseWeapon": data["baseWeapon"],
            "name": data["name"],
            "variant": data["variant"],
        })
        if not r.get("ok"):
            messagebox.showerror("字段读取失败", str(r.get("error", "未知错误")))
            return
        dlg = BlkFieldDialog(
            self, data["baseWeapon"],
            r.get("fields") or [], r.get("baseline") or [],
            r.get("blocks") or [], self.field_favorites,
        )
        if dlg.result is None:
            return
        old_edits = json.loads(json.dumps(self.lib_field_edits, ensure_ascii=False))
        old_favs = list(self.field_favorites)
        self.lib_field_edits = json.loads(json.dumps(dlg.result.get("fieldEdits") or {}, ensure_ascii=False))
        self.field_favorites = list(dlg.result.get("favorites") or [])
        save_field_favorites(self.field_favorites)
        self.lib_fav_dirty.clear()
        if not self._lib_refresh_favorites():
            self.lib_field_edits = old_edits
            self.field_favorites = old_favs
            save_field_favorites(self.field_favorites)
            self._lib_refresh_favorites()
            messagebox.showerror("字段应用失败", "修改后的字段无法写入 BLK，请检查字段路径/父子块关系。")
            return
        self.lib_blk_info_var.set(f"完整 BLK 字段已应用：{len(self.lib_field_edits)} 项覆盖")
        self.log(f"完整 BLK 字段已更新: {self.lib_current_id or '(草稿)'}，覆盖 {len(self.lib_field_edits)} 项")

    def _lib_fill_defaults(self, force=False):
        i = self.lib_info or {}
        if force or not self.lib_vname_var.get().strip():
            base_vname = (i.get("stem") or "weapon") + "_variant"
            self.lib_vname_var.set(self.unique_variant_name(base_vname, self.lib_current_id))
        if force or not self.lib_vyield_var.get().strip():
            self.lib_vyield_var.set(f"{i['yield']:g}" if i.get("yield") is not None else "")
        if force or not self.lib_vmass_var.get().strip():
            self.lib_vmass_var.set(f"{i['mass']:g}" if i.get("mass") is not None else "")
        if force or not self.lib_vradius_var.get().strip():
            self.lib_vradius_var.set(f"{i['radius']:g}" if i.get("radius") is not None else "")
        if force or not self.lib_vtimeout_var.get().strip():
            self.lib_vtimeout_var.set(f"{i['timeOut']:g}" if i.get("timeOut") is not None else "")
        if force or not self.lib_vdamage_var.get().strip():
            self.lib_vdamage_var.set(str(i.get("weaponDamage", "")))
        if force or not self.lib_vicon_var.get().strip():
            self.lib_vicon_var.set(i.get("iconType") or "")
        if force or not self.lib_vimage_var.get().strip():
            self.lib_vimage_var.set(i.get("image") or "")
        if force or not self.lib_vdisplay_var.get().strip():
            self.lib_vdisplay_var.set(i.get("name") or "")
        self._lib_refresh_variant_states()

    def unique_variant_name(self, base, ignore_id=None):
        used = set()
        for m in self.library_mounts:
            if ignore_id and m.get("id") == ignore_id:
                continue
            if m.get("variantName"):
                used.add(m["variantName"])
        name = base
        n = 2
        while name in used:
            name = f"{base}_{n}"
            n += 1
        return name

    def lib_variant_toggle(self):
        self._lib_refresh_variant_states()
        if self.lib_variant_var.get():
            self._lib_fill_defaults()

    def _lib_refresh_bindings(self):
        for i in self.lib_binding_tree.get_children():
            self.lib_binding_tree.delete(i)
        names = {t["unit"]: t["name"] for t in self.targets}
        for i, b in enumerate(self.lib_bindings):
            self.lib_binding_tree.insert("", "end", iid=f"b{i}", values=(
                b.get("unit", ""), names.get(b.get("unit", ""), ""), b.get("slot", ""),
                b.get("donor", "") or "(自动)", b.get("preset", "") or "(自动)"))

    def _lib_sel_binding(self):
        sel = self.lib_binding_tree.selection()
        if not sel:
            return None
        try:
            idx = self.lib_binding_tree.index(sel[0])
        except Exception:
            return None
        if 0 <= idx < len(self.lib_bindings):
            return idx
        return None

    def lib_add_bindings(self):
        if not self.targets:
            messagebox.showinfo("提示", "请先加载游戏数据")
            return
        dlg = BindingAddDialog(self)
        self.root.wait_window(dlg.top)
        if dlg.result:
            existing = {(b["unit"], int(b["slot"])) for b in self.lib_bindings}
            added = 0
            for b in dlg.result:
                key = (b["unit"], int(b["slot"]))
                if key not in existing:
                    self.lib_bindings.append(b)
                    existing.add(key)
                    added += 1
            self._lib_refresh_bindings()
            self.log(f"添加绑定 {added} 个；共 {len(self.lib_bindings)} 个绑定")

    def lib_edit_binding(self):
        idx = self._lib_sel_binding()
        if idx is None:
            messagebox.showinfo("提示", "请先选中一个绑定")
            return
        dlg = BindingEditDialog(self, self.lib_bindings[idx])
        self.root.wait_window(dlg.top)
        if dlg.result:
            self.lib_bindings[idx] = dlg.result
            self._lib_refresh_bindings()

    def lib_remove_binding(self):
        idx = self._lib_sel_binding()
        if idx is None:
            return
        del self.lib_bindings[idx]
        self._lib_refresh_bindings()

    def lib_clear_bindings(self):
        if self.lib_bindings and not messagebox.askyesno("清空绑定", "清空当前武器挂载的全部绑定？"):
            return
        self.lib_bindings = []
        self._lib_refresh_bindings()

    def _lib_collect(self, include_favorites=True):
        if not self.lib_weapon_var.get().strip():
            raise ValueError("请先选择基础武器")
        idx = self.lib_weapon_box.current()
        if idx < 0 or idx >= len(self.lib_weapon_list):
            raise ValueError("请先选择基础武器")
        w = self.lib_weapon_list[idx]
        name = self.lib_name_var.get().strip()
        if not name:
            raise ValueError("请填写武器挂载名称")
        variant = {"enabled": bool(self.lib_variant_var.get())}
        if variant["enabled"]:
            vname = self.lib_vname_var.get().strip()
            if not vname:
                raise ValueError("请填写变体文件名")
            variant["name"] = vname
            has_yield = bool(self.lib_info and self.lib_info.get("yield") is not None)
            converting = bool(self.lib_nuke_var.get()) and not has_yield
            if converting:
                if not self.lib_vyield_var.get().strip():
                    raise ValueError("转换为核战斗部时必须填写当量")
                variant["nuclearConversion"] = True
            try:
                if self.lib_vyield_var.get().strip():
                    variant["yield"] = float(self.lib_vyield_var.get())
                if self.lib_vmass_var.get().strip():
                    variant["mass"] = float(self.lib_vmass_var.get())
                if self.lib_vradius_var.get().strip():
                    variant["radius"] = float(self.lib_vradius_var.get())
                if self.lib_vtimeout_var.get().strip():
                    variant["timeOut"] = float(self.lib_vtimeout_var.get())
                if self.lib_vdamage_var.get().strip():
                    variant["weaponDamage"] = int(float(self.lib_vdamage_var.get()))
            except Exception:
                raise ValueError("变体数值格式无效")
            if self.lib_vicon_var.get().strip():
                variant["iconType"] = self.lib_vicon_var.get().strip()
            if self.lib_vimage_var.get().strip():
                variant["image"] = self.lib_vimage_var.get().strip()
            variant["label"] = self.lib_vdisplay_var.get().strip() or name
            if converting:
                yv = float(variant["yield"])
                if yv <= 0:
                    raise ValueError("核当量必须大于 0")
                variant["weaponDamage"] = auto_nuclear_damage(yv)
                if not variant.get("iconType"):
                    variant["iconType"] = auto_nuclear_icon(yv)
        if self.lib_field_edits and variant.get("enabled"):
            variant["fieldEdits"] = json.loads(json.dumps(self.lib_field_edits, ensure_ascii=False))
        if include_favorites and variant.get("enabled"):
            self._lib_refresh_favorites_data(variant)
            self._lib_apply_favorites_edits(variant)
            self.lib_field_edits = json.loads(json.dumps(variant.get("fieldEdits") or {}, ensure_ascii=False))
            self.lib_fav_dirty.clear()
        return {"id": self.lib_current_id or "", "name": name, "baseWeapon": w["member"],
                "variant": variant, "bindings": self.lib_bindings}

    def mount_tab_save(self, show=True):
        if self._background_busy():
            if show:
                messagebox.showinfo("后台任务进行中", "请等待当前队列/缓存任务完成后再保存。")
            return None
        try:
            data = self._lib_collect()
        except ValueError as e:
            if show:
                messagebox.showwarning("提示", str(e))
            self.log("保存武器挂载失败: " + str(e))
            return None
        r = self.core("weapon-mount-save", payload=data)
        if not r.get("ok"):
            if show:
                messagebox.showerror("保存失败", str(r.get("error")))
            self.log("保存武器挂载失败: " + str(r.get("error")))
            return None
        m = r["mount"]
        self.lib_current_id = m["id"]
        self.lib_current_label.config(text=f"正在编辑: {m['id']}")
        self.log(f"已保存武器挂载: {m['name']} ({m['id']})，绑定 {len(m.get('bindings') or [])} 个；库目录 {r.get('dir')}")
        self.mount_tab_refresh(select_id=m["id"])
        try:
            self.refresh_queue_tab()
        except Exception:
            pass
        if show:
            messagebox.showinfo("已保存", f"已保存到武器挂载库：\n{m['id']}\n\n可在“挂载方案”的本地武器挂载里选用，或在④加入并应用队列。")
        return m["id"]

    def mount_tab_deploy(self, install):
        if self._block_if_background():
            return
        mid = self.mount_tab_save(show=False)
        if not mid:
            messagebox.showwarning("提示", "保存失败或信息不完整")
            return
        if not self.lib_bindings:
            messagebox.showinfo("提示", "还没有绑定机型/槽位。请先点“添加绑定（多机型/多槽位）”，否则无法部署到自定义挂载。\n（只保存武器挂载而不部署也可以。）")
            return
        if install:
            if not messagebox.askyesno("确认安装", "将先备份 GUI/ACES/WOP 状态/entitlement，再把该武器挂载部署到所有绑定机型/槽位（仅自定义挂载，不生成标准装载行）。\n\n安装前必须完全退出游戏。继续？"):
                return
        self.set_status("正在生成并安装自定义武器挂载..." if install else "正在生成自定义武器挂载补丁...")
        self.lib_build_btn.config(state="disabled")
        self._run_core_progress(
            "weapon-deploy",
            {"mountId": mid, "install": bool(install)},
            lambda r: self._mount_deploy_done(r, install),
        )

    def _mount_deploy_done(self, r, install):
        try:
            if r.get("cancelled"):
                self.log("已停止（无损）: " + str(r.get("error", "")))
                self.set_status("已停止（无损）")
                messagebox.showinfo(
                    "已停止（无损）",
                    "已停止自定义挂载部署/安装。\n若已开始安装，已恢复安装前备份。",
                )
                return
            if not r.get("ok"):
                self.log("部署失败: " + str(r.get("error")))
                messagebox.showerror("部署失败", str(r.get("error", "未知错误")))
                return
            self.last_out = r.get("outDir", "")
            self.log(f"自定义挂载补丁已生成: {self.last_out}")
            for b in r.get("bindings") or []:
                self.log(f"  {b['unit']} 槽 {b['slot']}: 预设={b['preset']} 组件={b['component']} 借用={b['donor'] or '(无)'} trigger={b['trigger']}[{b['triggerSource']}] nodes={b['nodes']} emitter={b['emitter']}")
            if install:
                ins = r.get("install") or {}
                self.log(f"安装完成，备份: {ins.get('backup')}")
                self.refresh_env()
                self.refresh_queue_tab()
                self.set_status("自定义挂载已安装，请重启游戏")
                messagebox.showinfo("安装完成", "已安装到自定义挂载并重建归档。\n请完全重启游戏后，在对应飞机的“编辑挂载”里测试。\n\n备份: " + str(ins.get("backup")))
            else:
                self.set_status("自定义挂载补丁已生成（未安装）")
                messagebox.showinfo("生成完成", "自定义挂载补丁已生成。\n\n" + self.last_out + "\n\n在④加入并应用队列才会写入游戏（需先退出游戏）。")
        finally:
            self.lib_build_btn.config(state="normal")
            self.idle()

    def mount_tab_delete(self):
        if self._block_if_background():
            return
        if not self.lib_current_id:
            messagebox.showinfo("提示", "请先在左侧选中一个已保存的武器挂载")
            return
        if not messagebox.askyesno("删除武器挂载", f"从武器挂载库删除 {self.lib_current_id}？\n（不会自动回滚游戏内已安装的补丁）"):
            return
        r = self.core("weapon-mount-delete", extra=["--id", self.lib_current_id])
        if not r.get("ok"):
            messagebox.showerror("删除失败", str(r.get("error")))
            return
        self.log("已删除武器挂载: " + self.lib_current_id)
        self.lib_current_id = None
        self.mount_tab_clear()
        self.mount_tab_refresh()
        try:
            self.refresh_queue_tab()
        except Exception:
            pass

    def rename_current_mount(self):
        if self._block_if_background():
            return
        old = self.lib_current_id
        if not old:
            messagebox.showinfo("提示", "请先在左侧选择一个已保存/草稿的武器挂载")
            return
        raw = simpledialog.askstring(
            "修改武器挂载 ID",
            "当前 ID: {}\n\n新 ID（小写字母/数字/下划线；无需手动加 wm_，工具会自动补，且不会重复加）：".format(old),
            initialvalue=old, parent=self.root,
        )
        if raw is None:
            return
        new = raw.strip()
        if not new or new.lower() == old.lower():
            return
        r = self.core("weapon-mount-rename", payload={"id": old, "newId": new})
        if not r.get("ok"):
            messagebox.showerror("修改 ID 失败", str(r.get("error", "未知错误")))
            return
        new_id = r["newId"]
        for m in self.mounts:
            if isinstance(m, dict) and m.get("libraryId") == old:
                m["libraryId"] = new_id
        self.lib_current_id = new_id
        self.mount_tab_refresh(select_id=new_id)
        self.lib_current_label.config(text=f"正在编辑: {new_id}")
        try:
            self.refresh_queue_tab()
        except Exception:
            pass
        self.log(f"武器挂载 ID 已修改: {old} -> {new_id}")
        messagebox.showinfo("已修改", f"武器挂载 ID 已改为：\n{new_id}\n\n方案引用与队列已同步更新。")

    def copy_current_mount(self):
        if self._block_if_background():
            return
        old = self.lib_current_id
        if not old:
            messagebox.showinfo("提示", "请先在左侧选择一个已保存的武器挂载")
            return
        default_name = (self.lib_name_var.get().strip() or old) + " 副本"
        new_name = simpledialog.askstring(
            "复制武器挂载", "新名称（会生成新的 wm ID 和变体文件名，原件不变）：",
            initialvalue=default_name, parent=self.root,
        )
        if new_name is None:
            return
        r = self.core("weapon-mount-copy", payload={"id": old, "name": new_name.strip()})
        if not r.get("ok"):
            messagebox.showerror("复制失败", str(r.get("error", "未知错误")))
            return
        m = r["mount"]
        self.mount_tab_refresh(select_id=m["id"])
        self._lib_apply_mount(m)
        try:
            self.refresh_queue_tab()
        except Exception:
            pass
        self.log(f"武器挂载已复制: {old} -> {m['id']} (变体 {m.get('variantName') or '(无)'})")
        messagebox.showinfo("已复制", f"已生成副本：\n{m['id']}\n变体：{m.get('variantName') or '(无)'}\n\n原件未改动。")

    def open_library_dir(self):
        r = self.core("library-info")
        d = r.get("dir") if r.get("ok") else str(TOOL_DIR / "library")
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))
        except Exception as e:
            messagebox.showinfo("武器库目录", f"{d}\n{e}")

    # ---------------- loadout schemes ----------------
    def refresh_scheme_list(self, select_id=None):
        r = self.core("loadout-list")
        if not r.get("ok"):
            return
        self.scheme_rows = r.get("loadouts") or []
        self.scheme_list.delete(0, "end")
        for lo in self.scheme_rows:
            draft = "  [草稿]" if lo.get("draft") else ""
            self.scheme_list.insert(
                "end", f"{lo['name']}  [{lo['id']}]  {lo.get('unit', '')}{draft}"
            )
        if select_id:
            for i, lo in enumerate(self.scheme_rows):
                if lo.get("id") == select_id:
                    self.scheme_list.selection_clear(0, "end")
                    self.scheme_list.selection_set(i)
                    self.scheme_list.see(i)
                    break

    def on_scheme_list_select(self, _evt=None):
        sel = self.scheme_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx < 0 or idx >= len(self.scheme_rows):
            return
        lo = self.scheme_rows[idx]
        if self.current_scheme_id == lo.get("id"):
            return
        r = self.core("loadout-get", extra=["--id", lo["id"]])
        if r.get("ok"):
            self._apply_scheme(r["loadout"])
        else:
            messagebox.showerror("加载失败", str(r.get("error", "未知错误")))

    def new_scheme(self):
        if self._block_if_background():
            return
        if not self.target:
            messagebox.showinfo("提示", "请先选择机型，再新建挂载方案")
            return
        self._plan_request_id += 1
        self._plan_pending = False
        if getattr(self, "_plan_job", None):
            try:
                self.root.after_cancel(self._plan_job)
            except Exception:
                pass
            self._plan_job = None
        r = self.core("loadout-new", payload={
            "unit": self.target["unit"],
            "unitName": self.target.get("name", ""),
        })
        if not r.get("ok"):
            messagebox.showerror("新建失败", str(r.get("error", "未知错误")))
            return
        lo = r["loadout"]
        self.current_scheme_id = lo["id"]
        self.current_scheme_name = lo["name"]
        self.mounts = []
        self.whole = None
        self.plan = None
        self.update_tree()
        self.row_var.set(lo.get("row") or f"{self.target['unit'].replace('-', '_')}_tool_nt")
        self.label_var.set(lo.get("label") or f"{self.target['name']} 自定义挂载")
        self.set_preview(self.preview_text())
        self.refresh_scheme_list(select_id=lo["id"])
        self.log(f"已新建挂载方案草稿: {lo['name']} ({lo['id']})；添加挂点后保存即可。")

    def save_scheme(self):
        if self._block_if_background():
            return
        if not self.target:
            messagebox.showinfo("提示", "请先选择机型并添加挂点")
            return
        spec = self.make_spec()
        default = self.current_scheme_name or (self.target.get("name", "") + " 方案")
        name = simpledialog.askstring("保存挂载方案", "方案名称（保存在工具目录 library/loadouts）：", initialvalue=default, parent=self.root)
        if not name:
            return
        payload = dict(spec)
        payload["name"] = name
        payload["id"] = self.current_scheme_id or ""
        if self.current_scheme_id:
            answer = messagebox.askyesnocancel(
                "保存挂载方案",
                "当前正在编辑已有方案。\n\n"
                "“是”：覆盖当前方案\n"
                "“否”：另存为新方案\n"
                "“取消”：不保存",
            )
            if answer is None:
                return
            if not answer:
                payload["id"] = ""
        r = self.core("loadout-save", payload=payload)
        if not r.get("ok"):
            messagebox.showerror("保存失败", str(r.get("error")))
            return
        self.current_scheme_id = r["loadout"]["id"]
        self.current_scheme_name = name
        self.row_var.set(r["loadout"].get("row") or self.row_var.get())
        self.refresh_scheme_list(select_id=self.current_scheme_id)
        self.log(f"已保存挂载方案: {name} ({self.current_scheme_id})；目录 {r.get('dir')}")
        try:
            self.refresh_queue_tab()
        except Exception:
            pass
        messagebox.showinfo("已保存", f"挂载方案已保存：\n{self.current_scheme_id}\n\n以后点“加载方案”继续编辑。")

    def rename_current_scheme(self):
        if self._block_if_background():
            return
        old = self.current_scheme_id
        if not old:
            messagebox.showinfo("提示", "请先加载或新建一个挂载方案")
            return
        raw = simpledialog.askstring(
            "修改挂载方案 ID",
            "当前 ID: {}\n\n新 ID（小写字母/数字/下划线；无需手动加 lo_，工具会自动补，且不会重复加）：".format(old),
            initialvalue=old, parent=self.root,
        )
        if raw is None:
            return
        new = raw.strip()
        if not new or new.lower() == old.lower():
            return
        r = self.core("loadout-rename", payload={"id": old, "newId": new})
        if not r.get("ok"):
            messagebox.showerror("修改 ID 失败", str(r.get("error", "未知错误")))
            return
        new_id = r["newId"]
        self.current_scheme_id = new_id
        self.refresh_scheme_list(select_id=new_id)
        try:
            self.refresh_queue_tab()
        except Exception:
            pass
        self.log(f"挂载方案 ID 已修改: {old} -> {new_id}")
        messagebox.showinfo("已修改", f"挂载方案 ID 已改为：\n{new_id}\n\n方案库与队列已同步更新。")

    def copy_current_scheme(self):
        if self._block_if_background():
            return
        old = self.current_scheme_id
        if not old:
            messagebox.showinfo("提示", "请先加载或新建一个挂载方案")
            return
        default_name = (self.current_scheme_name or old) + " 副本"
        new_name = simpledialog.askstring(
            "复制挂载方案", "新名称（会生成新的 lo ID；挂点和选项复制，原件不变）：",
            initialvalue=default_name, parent=self.root,
        )
        if new_name is None:
            return
        r = self.core("loadout-copy", payload={"id": old, "name": new_name.strip()})
        if not r.get("ok"):
            messagebox.showerror("复制失败", str(r.get("error", "未知错误")))
            return
        lo = r["loadout"]
        # The copied scheme has the same mounts as the loaded one; switch editing to the copy.
        self.current_scheme_id = lo["id"]
        self.current_scheme_name = lo.get("name", "")
        self.row_var.set(lo.get("row") or self.row_var.get())
        self.refresh_scheme_list(select_id=lo["id"])
        try:
            self.refresh_queue_tab()
        except Exception:
            pass
        self.log(f"挂载方案已复制: {old} -> {lo['id']}")
        messagebox.showinfo("已复制", f"已生成方案副本：\n{lo['id']}\n\n已切换到副本继续编辑；原件未改动。")

    def load_scheme_dialog(self):
        dlg = SchemeDialog(self)
        self.root.wait_window(dlg.top)
        if dlg.result:
            self._apply_scheme(dlg.result)

    def _apply_scheme(self, loadout):
        unit = loadout.get("unit", "")
        target = next((t for t in self.targets if t["unit"] == unit), None)
        if not target:
            messagebox.showerror("加载失败", f"当前游戏数据里没有机型 {unit}")
            return
        self.search_var.set(unit)
        self.refresh_target_list()
        idx = next((i for i, t in enumerate(self.targets_filtered) if t["unit"] == unit), -1)
        if idx < 0:
            self.search_var.set(target["name"])
            self.refresh_target_list()
            idx = next((i for i, t in enumerate(self.targets_filtered) if t["unit"] == unit), -1)
        if idx >= 0:
            self.target_list.selection_clear(0, "end")
            self.target_list.selection_set(idx)
            self.target_list.see(idx)
            self.on_target_select()
        self.whole = json.loads(json.dumps(loadout.get("whole"), ensure_ascii=False)) if loadout.get("whole") else None
        self.mounts = [] if self.whole else [dict(m) for m in (loadout.get("mounts") or [])]
        self.row_var.set(loadout.get("row") or "")
        self.label_var.set(loadout.get("label") or "")
        self.current_scheme_id = loadout.get("id")
        self.current_scheme_name = loadout.get("name", "")
        self.refresh_plan()
        self.refresh_scheme_list(select_id=loadout.get("id"))
        self.tabs.select(self.loadout_tab)
        if self.whole:
            self.log(f"已加载挂载方案: {loadout.get('name')} ({loadout.get('id')})，整机预设 {self.whole.get('preset')}")
        else:
            self.log(f"已加载挂载方案: {loadout.get('name')} ({loadout.get('id')})，{len(self.mounts)} 个挂点")

    # ---------------- core calls ----------------
    def _runtime_python(self):
        p = Path(self.game_root) / "runtime" / "python" / "python.exe"
        return str(p)

    def _core_game(self, game, command, payload=None, extra=None,
                   progress_file=None, patchloader=None, cancel_file=None):
        if not game or str(game) == "." and not self._configured_game and not self.check_only:
            return {"ok": False, "error": "尚未选择游戏根目录"}
        game = tool_path(game)
        patchloader = patchloader if patchloader is not None else self.patchloader_var.get().strip()
        patchloader = str(loader_path(game, patchloader) or "")
        core = CORE_PATH
        if not core.exists():
            return {"ok": False, "error": f"缺少核心脚本: {core}"}
        py = game / "runtime" / "python" / "python.exe"
        if not py.exists():
            return {"ok": False, "error": f"缺少游戏运行时 Python: {py}"}
        args = [str(py), "-B", "-X", "utf8", str(core), "--game-root", str(game),
                "--patchloader-dir", patchloader, command] + (extra or [])
        env = os.environ.copy()
        if progress_file:
            env["NUKE_TOOL_PROGRESS_FILE"] = str(progress_file)
        if cancel_file:
            env["NUKE_TOOL_CANCEL_FILE"] = str(cancel_file)
        try:
            p = subprocess.run(args, input=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=900, creationflags=CREATE_NO_WINDOW, env=env)
        except Exception as e:
            return {"ok": False, "error": f"调用核心失败: {e}"}
        out = (p.stdout or "").strip()
        obj = None
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                    break
                except Exception:
                    continue
        if obj is None:
            err = (p.stderr or out)[-3000:]
            return {"ok": False, "error": f"核心没有返回 JSON (exit {p.returncode}):\n{err}"}
        if not obj.get("ok") and p.stderr:
            obj["stderr"] = (p.stderr or "")[-1500:]
        return obj

    def core(self, command, payload=None, extra=None):
        game = self.game_var.get().strip() or str(self.game_root)
        return self._core_game(game, command, payload=payload, extra=extra)

    def log(self, text):
        self.log_text.config(state="normal")
        self.log_text.insert("end", text.rstrip() + "\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        self.root.update_idletasks()

    def set_preview(self, text):
        self.preview.config(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.config(state="disabled")

    def set_status(self, text):
        self.status_var.set(text)
        self.root.update_idletasks()

    def _background_busy(self):
        return bool(getattr(self, "_queue_running", False) or getattr(self, "_prebuild_running", False))

    def _block_if_background(self):
        if self._background_busy():
            messagebox.showinfo("后台任务进行中", "请等待当前队列/缓存任务完成后再操作。")
            return True
        return False

    def busy(self, text):
        self.set_status(text)
        self.root.config(cursor="watch")
        self.root.update_idletasks()

    def idle(self, text=None):
        self.root.config(cursor="")
        if text is not None:
            self.set_status(text)

    # ---------------- lifecycle ----------------
    def initial_load(self):
        if self._block_if_background():
            return
        game = self.game_var.get().strip()
        patchloader = self.patchloader_var.get().strip()
        if not game:
            messagebox.showwarning("需要目录", "请先选择游戏根目录（包含 client/ 和 data/）。")
            return
        self.game_root = tool_path(game)
        self.patchloader_root = loader_path(self.game_root, patchloader)
        if not self.game_root.is_dir():
            messagebox.showwarning("目录无效", "游戏根目录不存在：" + str(self.game_root))
            return
        self.cfg["gameRoot"] = portable_setting(game)
        self.cfg["patchloaderDir"] = portable_setting(patchloader)
        save_config(self.cfg)
        self.busy("正在读取机型列表...")
        try:
            r = self.core("list-targets")
            if not r.get("ok"):
                self.idle("加载失败")
                messagebox.showerror("加载失败", r.get("error", "未知错误"))
                return
            self.targets = r["targets"]
            self.log(f"机型 {len(self.targets)} 个，游戏根: {game}；内置 PatchLoader；状态: {self.patchloader_root or '自动识别'}")
            self.refresh_target_list()
            try:
                self.mount_tab_refresh()
            except Exception as e:
                self.log("武器挂载库刷新失败: " + str(e))
            try:
                self.refresh_scheme_list()
            except Exception as e:
                self.log("挂载方案库刷新失败: " + str(e))
            st = self.core("status")
            if st.get("ok"):
                self.set_status("游戏运行中（安装前请退出）" if st.get("gameRunning") else "游戏已退出，可安装")
                c = st.get("cache") or {}
                self.log(f"缓存: {c.get('path')}  模板 {c.get('templates', 0)}  模型 {c.get('models', 0)}  扫描游标 {c.get('scanCursor', 0)}{' (完成)' if c.get('templatesComplete') else ''}")
            else:
                self.set_status("已加载")
            try:
                self.refresh_env(show_errors=False)
            except Exception as e:
                self.log("环境状态刷新失败: " + str(e))
            try:
                self.refresh_queue_tab()
            except Exception as e:
                self.log("队列刷新失败: " + str(e))
        finally:
            self.idle()

    def do_check(self):
        r = self.core("preflight")
        safe = {k: r.get(k) for k in ("ok", "clientVersion", "toolVersion", "loaderVersion", "error")}
        p = TOOL_DIR / "tool-check.txt"
        p.write_text(json.dumps({
            "toolDirRelative": ".",
            "gameRootSelected": bool(self.game_var.get().strip()),
            "patchloaderSelected": bool(r.get("patchLoaderDir")),
            "status": safe, "coreExists": CORE_PATH.exists(),
        }, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        self.root.destroy()

    def on_close(self):
        if self._background_busy() or getattr(self, "_plan_running", False):
            messagebox.showinfo("后台任务进行中", "请等待当前队列/缓存任务完成后再退出。")
            return
        self.cfg["gameRoot"] = portable_setting(self.game_var.get().strip())
        self.cfg["patchloaderDir"] = portable_setting(self.patchloader_var.get().strip())
        save_config(self.cfg)
        self.root.destroy()

    def browse_game(self):
        p = filedialog.askdirectory(initialdir=str(self.game_root),
                                    title="选择 WarThunderOffline 根目录（含 client/data）")
        if p:
            self.game_var.set(p)

    def browse_patchloader(self):
        p = filedialog.askdirectory(initialdir=str(self.patchloader_root or self.game_root),
                                    title="选择已有状态目录（含 patches.json）")
        if p:
            self.patchloader_var.set(p)

    def open_readme(self):
        for p in (TOOL_DIR / "README.md", TOOL_DIR.parent / "FIX-20261215-nuclear-loadouts-f16cm-pobit-f105d-f111f.md"):
            if p.exists():
                os.startfile(str(p))
                return
        messagebox.showinfo("说明", "未找到 README.md")

    # ---------------- targets ----------------
    def refresh_target_list(self):
        q = self.search_var.get().strip().lower()
        if q:
            rows = [t for t in self.targets if q in t["name"].lower() or q in t["unit"].lower() or q in t.get("countryName", "").lower()]
        else:
            rows = self.targets
        self.targets_filtered = rows
        self.target_list.delete(0, "end")
        for t in rows[:400]:
            self.target_list.insert("end", f"{t['name']}  [{t['unit']}]  {t.get('countryName','')}")
        self.target_count.config(text=f"显示 {min(len(rows),400)} / {len(rows)} 个")

    def on_target_select(self, _evt=None):
        sel = self.target_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self.targets_filtered):
            return
        t = self.targets_filtered[idx]
        if self.target and self.target["unit"] == t["unit"] and self.analysis:
            return
        self.target = t
        self.current_scheme_id = None
        self.current_scheme_name = ""
        try:
            self.scheme_list.selection_clear(0, "end")
        except Exception:
            pass
        self._plan_request_id += 1
        self._plan_pending = False
        self.mounts = []
        self.whole = None
        self.plan = None
        self.set_preview("")
        self.update_tree()
        self.row_var.set(f"{t['unit'].replace('-', '_')}_tool_nt")
        self.label_var.set(f"{t['name']} 自定义挂载")
        self.target_info.config(text=f"{t['name']}\n{t['unit']}\n{t.get('countryName','')}  BR {t.get('br','')}")
        self.busy(f"正在分析 {t['name']} 的挂点...")
        try:
            r = self.core("analyze", extra=["--unit", t["unit"]])
            if not r.get("ok"):
                self.analysis = None
                messagebox.showerror("机型分析失败", r.get("error", "未知错误"))
                return
            self.analysis = r
            self.log(f"分析 {t['name']}: {len(r['slots'])} 个可挂载槽位（内置弹舱机型可用“整机挂载”）")
            self.set_preview(self.preview_text())
        finally:
            self.idle()

    # ---------------- mounts ----------------
    def add_mount(self):
        if not self.analysis:
            messagebox.showinfo("提示", "请先选择机型")
            return
        if self.whole:
            if not messagebox.askyesno(
                "切换为逐槽位挂载",
                "当前方案使用“整机挂载”。添加逐槽位挂点会清除整机挂载，继续？",
            ):
                return
            self.whole = None
        if not (self.analysis.get("slots") or []):
            messagebox.showinfo(
                "无外挂槽位",
                "该机型没有外挂槽位（WeaponSlots）。\n"
                "Tu-4、B-29、B-17G、IL-28 等内置弹舱机型请使用“整机挂载…”。",
            )
            return
        if not self.targets:
            return
        self.ensure_weapons()
        self.refresh_library_mounts()
        dlg = MountDialog(self, None)
        self.root.wait_window(dlg.top)
        if dlg.result:
            self.mounts.append(dlg.result)
            self.refresh_plan()

    def edit_mount(self):
        if self.whole:
            self.edit_whole_loadout()
            return
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先选中一个挂点")
            return
        idx = self.tree.index(sel[0])
        if idx < 0 or idx >= len(self.mounts):
            return
        self.ensure_weapons()
        self.refresh_library_mounts()
        dlg = MountDialog(self, self.mounts[idx])
        self.root.wait_window(dlg.top)
        if dlg.result:
            self.mounts[idx] = dlg.result
            self.refresh_plan()

    def remove_mount(self):
        if self.whole:
            self.whole = None
            self.plan = None
            self.refresh_plan()
            return
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if 0 <= idx < len(self.mounts):
            del self.mounts[idx]
            self.refresh_plan()

    def edit_whole_loadout(self):
        if not self.target:
            messagebox.showinfo("提示", "请先选择机型")
            return
        if self.mounts and not self.whole:
            if not messagebox.askyesno(
                "切换为整机挂载",
                "当前方案使用逐槽位挂点。编辑整机挂载会清除这些挂点，继续？",
            ):
                return
        self.refresh_library_mounts()
        dlg = WholeLoadoutDialog(self, self.whole)
        if getattr(dlg, "top", None) is None:
            return
        if not dlg.result:
            return
        self.whole = dlg.result
        self.mounts = []
        preset = self.whole.get("preset") or ""
        self.row_var.set(preset)
        cur_label = self.label_var.get().strip()
        if not cur_label or "自定义挂载" in cur_label or cur_label == preset:
            self.label_var.set(f"{self.target['name']} {preset}")
        self.log(f"已设置整机挂载: {self.target['unit']} / {preset}")
        self.refresh_plan()

    def update_tree(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        if self.plan and self.plan.get("ok") and self.plan.get("mode") == "whole":
            for i, r in enumerate(self.plan.get("replacements") or []):
                self.tree.insert("", "end", iid=f"row{i}", values=(
                    "整机", Path(r.get("targetWeapon") or "").name,
                    "是" if r.get("variant") else "",
                    r.get("label") or "", self.plan.get("preset") or "",
                    r.get("component") or "", r.get("count", 1)))
        elif self.plan and self.plan.get("ok"):
            for i, m in enumerate(self.plan["mounts"]):
                self.tree.insert("", "end", iid=f"row{i}", values=(
                    m["slot"], Path(m["weapon"]).name, "是" if m.get("variant") else "",
                    m.get("donor") or "(无)", m["preset"], m["component"], m["count"]))
        elif self.whole:
            for i, r in enumerate(self.whole.get("replacements") or []):
                self.tree.insert("", "end", iid=f"row{i}", values=(
                    "整机", Path(r.get("targetWeapon") or "").name,
                    "是" if (r.get("variant") or {}).get("enabled") else "",
                    r.get("label") or "", self.whole.get("preset") or "",
                    "", r.get("count", 1)))
        else:
            for i, m in enumerate(self.mounts):
                w = Path(m.get("weapon", "")).name
                self.tree.insert("", "end", iid=f"row{i}", values=(
                    m.get("slot", ""), w, "是" if (m.get("variant") or {}).get("enabled") else "",
                    m.get("donor", "") or "(自动)", m.get("preset", "") or "(自动)", "", m.get("count", 1)))

    # ---------------- planning ----------------
    def make_spec(self):
        unit = self.target["unit"] if self.target else ""
        if self.whole:
            return {
                "unit": unit,
                "row": self.whole.get("preset", ""),
                "label": self.label_var.get().strip(),
                "_options": {"stripReqModification": True},
                "mounts": [],
                "whole": self.whole,
            }
        spec = {
            "unit": unit,
            "row": self.row_var.get().strip(),
            "label": self.label_var.get().strip(),
            "_options": {"stripReqModification": True},
            "mounts": self.mounts,
        }
        return spec

    def ensure_weapons(self):
        if self.weapons:
            return
        self.busy("正在读取武器列表...")
        try:
            r = self.core("list-weapons")
            if r.get("ok"):
                self.weapons = r["weapons"]
                self.log(f"武器模板 {len(self.weapons)} 个")
            else:
                messagebox.showerror("武器列表失败", r.get("error", "未知错误"))
        finally:
            self.idle()

    def schedule_plan(self):
        if not self.target:
            return
        if getattr(self, "_plan_job", None):
            try:
                self.root.after_cancel(self._plan_job)
            except Exception:
                pass
        self._plan_job = self.root.after(300, self.refresh_plan)

    def refresh_plan(self):
        if not self.target:
            return
        self._plan_job = None
        self._plan_request_id += 1
        request_id = self._plan_request_id
        if not self.mounts and not self.whole:
            self._plan_pending = False
            self.plan = None
            self.update_tree()
            self.set_preview(self.preview_text())
            return
        if self._plan_running:
            self._plan_pending = True
            return
        spec = self.make_spec()
        game = self.game_var.get().strip()
        patchloader = self.patchloader_var.get().strip()
        self._plan_running = True
        self.set_status("正在计算挂载...")
        box = {}

        def worker():
            try:
                box["result"] = self._core_game(
                    game, "plan", payload=spec, patchloader=patchloader
                )
            except Exception as e:
                box["result"] = {"ok": False, "error": str(e)}

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(80, lambda: self._plan_poll(request_id, box))

    def _plan_poll(self, request_id, box):
        if "result" not in box:
            self.root.after(80, lambda: self._plan_poll(request_id, box))
            return
        r = box.get("result") or {"ok": False, "error": "未知错误"}
        self._plan_running = False
        if request_id == self._plan_request_id:
            if r.get("ok"):
                self.plan = r
                self.update_tree()
                self.set_preview(self.preview_text())
                for w in r.get("warnings") or []:
                    self.log("警告: " + w)
                self.set_status("挂载预览已更新")
            else:
                self.plan = None
                self.update_tree()
                self.set_preview(self.preview_text(error=r.get("error")))
                self.log("计划失败: " + str(r.get("error")))
                self.set_status("挂载预览失败")
        if self._plan_pending:
            self._plan_pending = False
            self.refresh_plan()

    def preview_text(self, error=None):
        lines = []
        if self.target:
            lines.append(f"机型: {self.target['name']} ({self.target['unit']})")
        if error:
            lines.append("")
            lines.append("【错误】")
            lines.append(str(error))
            return "\n".join(lines)
        if not self.mounts and not self.whole:
            lines.append("尚未添加挂点。外挂机型点“添加挂点”；Tu-4/B-29 等内置弹舱机型点“整机挂载…”。")
            return "\n".join(lines)
        if not self.plan:
            lines.append("挂点/整机挂载已添加，等待计算预览...")
            return "\n".join(lines)
        p = self.plan
        if p.get("mode") == "whole":
            if p.get("wholeMode") == "new":
                lines.append("模式: 新建整机预设（保留原预设）")
                lines.append(f"基准整机预设: {p.get('basePreset')}（保留不变）")
                lines.append(f"新整机预设: {p.get('preset')}")
                lines.append(f"新预设文件: {p.get('presetFile')}")
            else:
                lines.append("模式: 整机挂载（覆盖机型现有预设）")
                lines.append(f"整机预设: {p.get('preset')}")
                lines.append(f"预设文件: {p.get('presetFile')}")
            lines.append(f"显示名: {p.get('label')}")
            lines.append(f"核当量合计: {p['totals']['totalNuclearYield']:g} kt   伤害合计: {p['totals']['weaponDamage']:,}   数量: {p['totals']['totalBombCount']}")
            lines.append("")
            lines.append("替换:")
            for r in p.get("replacements") or []:
                v = f" [新变体: {r['weapon']}]" if r.get("variant") else ""
                lines.append(f"  {Path(r['targetWeapon']).name} ×{r['count']}  ->  {r['label']}  |  {r['weapon']}{v}")
                lines.append(f"        组件={r.get('component')}  触发={r.get('trigger') or '(保留原值)'}  emitter={', '.join(r.get('emitters') or []) or '(保留原值)'}")
            if p.get("warnings"):
                lines.append("")
                lines.append("警告:")
                for w in p["warnings"]:
                    lines.append("  - " + w)
            lines.append("")
            if p.get("wholeMode") == "new":
                lines.append(f"后端 entitlement: 新增整机预设行 {p['entitlement']['preset']}；原预设行保持不变。")
            else:
                lines.append(f"后端 entitlement: 预设 {p['entitlement']['preset']} 保持已有行；如移除解锁要求则清空其要求列表。")
            if p.get("variantFiles"):
                lines.append("")
                lines.append("新增武器变体文件: " + ", ".join(p["variantFiles"]))
            lines.append("")
            lines.append("生成补丁时会修改：ACES（机型 weapon_presets + 对应 weaponPresets/*.blk + 武器变体）、GUI（该预设显示名）、weapon-entitlements.json。")
            return "\n".join(lines)
        lines.append(f"装载名: {p['row']}")
        lines.append(f"显示名: {p['label']}")
        lines.append(f"核当量合计: {p['totals']['totalNuclearYield']:g} kt   伤害合计: {p['totals']['weaponDamage']:,}   数量: {p['totals']['totalBombCount']}")
        lines.append("")
        lines.append("挂点:")
        for m in p["mounts"]:
            v = " [新变体: " + m["weapon"] + "]" if m.get("variant") else ""
            lines.append(f"  槽 {m['slot']}: {m['label']}  |  {m['weapon']}{v}")
            lines.append(f"        预设={m['preset']}  组件={m['component']}  数量={m['count']}")
            don = m.get("donor") or "(无，使用模板/手动节点)"
            lines.append(f"        借用={don}  trigger={m.get('trigger')} ({m.get('triggerSource')})  子弹数={m.get('bullets')}")
            nodes = m.get("nodes") or []
            lines.append(f"        节点={(' '.join(nodes) if nodes else '(无)')} [{m.get('nodesSource')}]  emitter={m.get('emitter') or '(无)'} [{m.get('emitterSource')}]")
            tpl = m.get("template") or {}
            if tpl.get("source") == "template":
                lines.append(f"        模板={tpl.get('sourceUnit')}/{tpl.get('sourcePreset')} ({tpl.get('match')})")
            else:
                lines.append("        模板=无（trigger 为启发式，可在“高级配置”手动覆盖）")
        if p.get("warnings"):
            lines.append("")
            lines.append("警告:")
            for w in p["warnings"]:
                lines.append("  - " + w)
        lines.append("")
        lines.append("后端 entitlement:")
        lines.append(f"  标准行 {p['entitlement']['preset']} 已加入 presets；自定义槽位: " +
                     ", ".join(f"slot {k} -> {', '.join(v.keys())}" for k, v in p["entitlement"]["slots"].items()))
        if p.get("variantFiles"):
            lines.append("")
            lines.append("新增武器变体文件: " + ", ".join(p["variantFiles"]))
        lines.append("")
        lines.append("生成补丁时会创建：ACES 补丁（模型/装载/变体）+ GUI 补丁（wpcost 行/自定义挂载/标签）+ 更新后的 weapon-entitlements.json。")
        return "\n".join(lines)

    # ---------------- build / install / rollback ----------------
    def do_build(self, install: bool):
        if self._block_if_background():
            return
        if not self.target:
            messagebox.showinfo("提示", "请先选择机型")
            return
        if not self.mounts and not self.whole:
            messagebox.showinfo("提示", "请先添加至少一个挂点或整机挂载")
            return
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中；请等待完成后再生成/安装（避免同时读写 ACES）")
            return
        spec = self.make_spec()
        if install:
            if not messagebox.askyesno("确认安装", "将先备份 GUI/ACES/WOP 状态/entitlement，再启用补丁并重建归档。\n\n安装前必须完全退出游戏。继续？"):
                return
        self.set_status("正在生成并安装补丁..." if install else "正在生成补丁...")
        self.build_btn.config(state="disabled")
        cmd = "install" if install else "build"
        self._run_core_progress(cmd, spec, lambda r: self._direct_build_done(r, install))

    def _direct_build_done(self, r, install):
        conflict_result = self._maybe_handle_conflict(r, lambda rr: self._direct_build_done(rr, install))
        if conflict_result == "retry":
            return
        if conflict_result == "declined":
            self.build_btn.config(state="normal")
            self.idle()
            return
        try:
            if r.get("cancelled"):
                self.log("已停止（无损）: " + str(r.get("error", "")))
                self.set_status("已停止（无损）")
                messagebox.showinfo(
                    "已停止（无损）",
                    "已停止。\n若已开始安装，已恢复安装前备份；未保留半成品补丁。",
                )
                return
            if not r.get("ok"):
                self.log("失败: " + str(r.get("error")))
                messagebox.showerror("失败", str(r.get("error", "未知错误")))
                return
            self.last_out = r.get("outDir", "")
            self.log(f"生成成功: {self.last_out}")
            self.log(f"  ACES: {r.get('acesPatch')}")
            self.log(f"  GUI : {r.get('guiPatch')}")
            if r.get("langPatch"):
                self.log(f"  LANG: {r.get('langPatch')}")
            self.log(f"  entitlement: {r.get('entitlement')}  sha={r.get('entitlementSHA256')}")
            if install:
                ins = r.get("install") or {}
                self.log(f"安装完成，备份: {ins.get('backup')}")
                self.refresh_env()
                self.refresh_queue_tab()
                messagebox.showinfo("安装完成", "已安装并重建归档。\n请完全重启游戏后测试。\n\n备份: " + str(ins.get("backup")))
                self.set_status("安装完成，请重启游戏")
            else:
                messagebox.showinfo("生成完成", "补丁已生成。\n\n" + self.last_out + "\n\n请在“④ 待部署队列”加入该方案并点“应用队列”才会写入游戏（需先退出游戏）。")
                self.set_status("补丁已生成（未安装）")
        finally:
            self.build_btn.config(state="normal")
            self.idle()

    def do_rollback(self):
        if self._block_if_background():
            return
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中，请等待完成后再回滚")
            return
        if not messagebox.askyesno("确认回滚", "将恢复最近一次 nuke-tool-* 备份中的 GUI/ACES/WOP 状态/entitlement。\n\n回滚前必须完全退出游戏。继续？"):
            return
        self.set_status("正在回滚...")
        self._run_core_progress("rollback", {}, self._rollback_done, allow_stop=False)

    def _rollback_done(self, r):
        if not r.get("ok"):
            messagebox.showerror("回滚失败", r.get("error", "未知错误"))
            self.log("回滚失败: " + str(r.get("error")))
            self.set_status("回滚失败")
            return
        self.log(f"已回滚: {r.get('backup')} ({r.get('restored')} files)")
        self.refresh_env()
        self.refresh_queue_tab()
        self.set_status("回滚完成")
        messagebox.showinfo("回滚完成", f"已恢复 {r.get('restored')} 个文件。\n请重启游戏。")

    def open_out(self):
        p = Path(self.last_out) if self.last_out else None
        if p is not None and not p.is_absolute():
            p = TOOL_DIR / p
        if p is None or not p.exists():
            messagebox.showinfo("提示", "还没有生成过补丁")
            return
        os.startfile(str(p))

    # ---------------- cache ----------------
    def show_cache_info(self):
        r = self.core("cache-info")
        if not r.get("ok"):
            messagebox.showerror("缓存信息", r.get("error", "未知错误"))
            return
        text = (f"缓存文件: {r.get('path')}\n"
                f"大小: {r.get('sizeBytes', 0) / 1024 / 1024:.2f} MB\n"
                f"缓存签名: {r.get('signature')}\n"
                f"机型列表: {'已缓存' if r.get('targetsCached') else '未缓存'}\n"
                f"武器列表: {'已缓存' if r.get('weaponsCached') else '未缓存'} ({r.get('weapons', 0)} 个武器详情)\n"
                f"已缓存机型分析: {r.get('models', 0)}\n"
                f"武器模板: {r.get('templates', 0)}  (扫描游标 {r.get('scanCursor', 0)}, "
                f"{'已完成' if r.get('templatesComplete') else '可继续预建'})\n\n"
                "缓存按 ACES/GUI 文件大小与修改时间自动失效；重建时旧缓存自动丢弃。")
        self.log("缓存信息: " + text.replace("\n", " | "))
        messagebox.showinfo("缓存信息", text)

    def clear_cache(self):
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中，请等待完成后再清理")
            return
        if not messagebox.askyesno("清理缓存", "将删除本地 SQLite 缓存（不会改动游戏；下次使用会重建）。继续？"):
            return
        r = self.core("cache-clear")
        if not r.get("ok"):
            messagebox.showerror("清理缓存", r.get("error", "未知错误"))
            return
        self.targets = []
        self.weapons = []
        self.weapon_cache = {}
        self.analysis = None
        self.plan = None
        self.target = None
        self.log("缓存已清理: " + ", ".join(r.get("removed") or []))
        self.initial_load()

    def prebuild_templates(self):
        if self._block_if_background():
            return
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中")
            return
        if not messagebox.askyesno("预建模板缓存",
                                    "将扫描游戏全部机型，收集所有挂载的发射方式/节点模板并写入 SQLite 缓存。\n"
                                    "首次约需 1~3 分钟；之后不再重复读取。\n\n继续？"):
            return
        game = self.game_var.get().strip() or str(self.game_root)
        patchloader = self.patchloader_var.get().strip()
        self._prebuild_running = True
        self._bg_result = None
        self.log("开始预建武器模板缓存（后台运行，可继续操作界面）...")
        self.set_status("后台预建模板缓存中...")

        def worker():
            try:
                r = self._core_game(game, "cache-build-templates", patchloader=patchloader)
            except Exception as e:
                r = {"ok": False, "error": str(e)}
            self._bg_result = r

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(400, self._prebuild_poll)

    def _prebuild_poll(self):
        if self._bg_result is None:
            self.root.after(400, self._prebuild_poll)
            return
        r = self._bg_result
        self._prebuild_running = False
        if r.get("ok"):
            c = r.get("cache") or {}
            self.log(f"模板缓存预建完成: 扫描 {r.get('scanned', 0)} 个机型，模板 {c.get('templates', 0)} 个，游标 {c.get('scanCursor', 0)}")
            self.set_status("模板缓存预建完成")
            messagebox.showinfo("预建完成", f"模板 {c.get('templates', 0)} 个，已缓存。")
        else:
            self.log("模板缓存预建失败: " + str(r.get("error")))
            self.set_status("模板缓存预建失败")
            messagebox.showerror("预建失败", str(r.get("error", "未知错误")))


class WholeLoadoutDialog:
    """Edit a whole-aircraft loadout (model weapon_presets) by replacing a weapon type."""

    def __init__(self, app, current=None):
        self.app = app
        self.current = current or {}
        self.result = None
        self.top = tk.Toplevel(app.root)
        self.top.title("整机挂载编辑 — 核弹/武器挂载工具")
        self.top.geometry("1040x760")
        self.top.minsize(860, 620)
        self.top.transient(app.root)
        self.presets = []
        self.weapons = []
        self._last_suggestion = ""
        self.mounts = [m for m in (app.library_mounts or []) if not m.get("draft")]
        unit = app.target["unit"] if app.target else ""
        r = app.core("whole-presets", extra=["--unit", unit])
        if not r.get("ok"):
            messagebox.showerror("整机挂载", str(r.get("error", "未知错误")))
            self.top.destroy()
            self.top = None
            return
        self.presets = r.get("presets") or []
        if not self.presets:
            messagebox.showinfo("整机挂载", "该机型没有整机预设（weapon_presets）。")
            self.top.destroy()
            self.top = None
            return
        self._build()
        self._fill()
        self.top.grab_set()
        app.root.wait_window(self.top)

    def _build(self):
        top = self.top
        ttk.Label(
            top, padding=(10, 8, 10, 2), foreground="#1a4a7a", wraplength=980, justify="left",
            text="整机挂载：选择该机型已有的整机预设（例如 Tu-4 的 4×FAB-3000 或 I-153 的 8×RBS-82），把其中一类武器整体替换为本地武器挂载。"
                 "默认新建一个整机预设行（保留原预设）；也可选择覆盖原预设。武器数量与挂点/发射器结构保留。",
        ).pack(fill="x")
        body = ttk.Frame(top, padding=8)
        body.pack(fill="both", expand=True)
        left = ttk.LabelFrame(body, text="整机预设", padding=6)
        left.pack(side="left", fill="both", expand=True)
        self.tree = ttk.Treeview(left, columns=("name", "weapons", "req"), show="headings", selectmode="browse", height=16)
        for col, txt, w in (("name", "预设名", 250), ("weapons", "武器", 240), ("req", "解锁要求", 100)):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w, anchor="w", stretch=(col != "req"))
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_preset)
        right = ttk.LabelFrame(body, text="整机挂载替换", padding=8)
        right.pack(side="left", fill="both", expand=False, padx=(8, 0))
        mode_frame = ttk.Frame(right)
        mode_frame.grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.mode_var = tk.StringVar(value="new")
        ttk.Radiobutton(
            mode_frame, text="新建整机预设（保留所选预设）", variable=self.mode_var,
            value="new", command=self._on_mode,
        ).pack(side="left")
        ttk.Radiobutton(
            mode_frame, text="覆盖所选现有预设", variable=self.mode_var,
            value="overwrite", command=self._on_mode,
        ).pack(side="left", padx=(12, 0))
        self.name_frame = ttk.Frame(right)
        self.name_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(self.name_frame, text="新整机预设名：", foreground="#333").pack(side="left")
        self.new_name_var = tk.StringVar()
        self.new_name_entry = ttk.Entry(self.name_frame, textvariable=self.new_name_var, width=34)
        self.new_name_entry.pack(side="left", padx=(4, 0), fill="x", expand=True)
        ttk.Label(right, text="将预设中的武器替换为：", foreground="#333").grid(row=2, column=0, sticky="w")
        self.target_var = tk.StringVar()
        self.target_box = ttk.Combobox(right, textvariable=self.target_var, state="readonly", width=44)
        self.target_box.grid(row=3, column=0, sticky="ew", pady=(2, 8))
        self.target_box.bind("<<ComboboxSelected>>", self._on_target)
        ttk.Label(right, text="替换为本地武器挂载：", foreground="#333").grid(row=4, column=0, sticky="w")
        self.wm_var = tk.StringVar()
        self.wm_box = ttk.Combobox(right, textvariable=self.wm_var, state="readonly", width=44)
        self.wm_box.grid(row=5, column=0, sticky="ew", pady=(2, 8))
        self.wm_box.bind("<<ComboboxSelected>>", self._on_wm)
        self.info_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.info_var, wraplength=390, justify="left", foreground="#333").grid(row=6, column=0, sticky="w")
        self.detail_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.detail_var, wraplength=390, justify="left", foreground="#555").grid(row=7, column=0, sticky="w", pady=(8, 0))
        ttk.Label(
            right, wraplength=390, justify="left", foreground="#a33",
            text="注意：会替换所选武器的全部数量；当前仅支持本地武器挂载。新建模式会复制基准预设的武器/挂点结构并保留原预设；覆盖模式会替换原预设内容。",
        ).grid(row=8, column=0, sticky="w", pady=(12, 0))
        right.columnconfigure(0, weight=1)
        btns = ttk.Frame(top, padding=(8, 0, 8, 8))
        btns.pack(fill="x")
        ttk.Button(btns, text="确定", command=self._ok).pack(side="right")
        ttk.Button(btns, text="取消", command=self._cancel).pack(side="right", padx=6)
        self.top.bind("<Escape>", lambda _e: self._cancel())

    def _mount_label(self, m):
        return f"{m.get('name') or m.get('id')} [{m.get('id')}] · {Path(str(m.get('baseWeapon') or '')).stem}"

    def _fill(self):
        cur_mode = str(self.current.get("mode") or "overwrite")
        default_mode = "new" if (not self.current or cur_mode == "new") else "overwrite"
        self.mode_var.set(default_mode)
        if default_mode == "new":
            self.name_frame.grid()
        else:
            self.name_frame.grid_remove()
        self._current_base = self.current.get("basePreset") if cur_mode == "new" else self.current.get("preset")
        for i, p in enumerate(self.presets):
            ws = " + ".join(f"{w.get('name')}×{w.get('count', 1)}" for w in (p.get("weapons") or []) if w.get("replaceable"))
            self.tree.insert("", "end", iid=str(i), values=(
                p.get("name"), ws or "(无可用武器)", p.get("reqModification") or "无",
            ))
        if self.mounts:
            vals = [self._mount_label(m) for m in self.mounts]
        else:
            vals = ["(武器挂载库为空，请先在①武器挂载库创建)"]
        self.wm_box["values"] = vals
        cur_preset = self._current_base
        idx = next((i for i, p in enumerate(self.presets) if p.get("name") == cur_preset), None)
        if idx is None:
            idx = next((
                i for i, p in enumerate(self.presets)
                if any(w.get("replaceable") for w in (p.get("weapons") or []))
            ), 0)
        self.tree.selection_set(str(idx))
        self.tree.see(str(idx))
        self._on_preset()
        if default_mode == "new":
            if cur_mode == "new" and self.current.get("preset"):
                self.new_name_var.set(self.current.get("preset"))
                self._last_suggestion = ""
            else:
                self._last_suggestion = self._suggest_name()
                self.new_name_var.set(self._last_suggestion)
            self._on_target()
        else:
            self._last_suggestion = self._suggest_name()
            self.new_name_var.set(self._last_suggestion)
        cur_lib = ""
        reps = self.current.get("replacements") or []
        if reps and len(reps) == 1:
            cur_lib = str(reps[0].get("libraryId") or "")
        if self.mounts and cur_lib:
            for i, m in enumerate(self.mounts):
                if m.get("id") == cur_lib:
                    self.wm_box.current(i)
                    self._on_wm()
                    break

    def _suggest_name(self):
        p = self._preset()
        t = self._target()
        base = p.get("name") if p else "preset"
        stem = Path(str(t.get("baseWeapon") or "")).stem if t else ""
        raw = f"{base}_{stem}" if stem else f"{base}_custom"
        s = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in raw)
        names = {x.get("name") for x in self.presets}
        candidate = s
        n = 2
        while candidate in names:
            candidate = f"{s}_{n}"
            n += 1
        return candidate

    def _on_mode(self, _evt=None):
        if self.mode_var.get() == "new":
            self.name_frame.grid()
            cur_name = self.new_name_var.get().strip()
            if not cur_name or cur_name == self._last_suggestion:
                self._last_suggestion = self._suggest_name()
                self.new_name_var.set(self._last_suggestion)
        else:
            self.name_frame.grid_remove()
        self._on_target()

    def _preset(self):
        sel = self.tree.selection()
        if not sel:
            return None
        try:
            return self.presets[int(sel[0])]
        except Exception:
            return None

    def _on_preset(self, _evt=None):
        preset = self._preset()
        if not preset:
            return
        self.weapons = [w for w in (preset.get("weapons") or []) if w.get("replaceable")]
        self.target_box["values"] = [
            f"{w.get('name')} ×{w.get('count', 1)} · {w.get('folder') or ''} [{Path(str(w.get('baseWeapon') or '')).stem}]"
            for w in self.weapons
        ]
        if not self.weapons:
            self.target_var.set("")
            self.detail_var.set("该预设没有可替换的武器。")
            return
        self.target_box.current(0)
        cur = self.current
        if cur and self._current_base == preset.get("name"):
            reps = cur.get("replacements") or []
            if reps:
                target = reps[0].get("targetWeapon")
                for i, w in enumerate(self.weapons):
                    if w.get("baseWeapon") == target:
                        self.target_box.current(i)
                        break
        self._on_target()
        if self.mounts and not self.wm_var.get():
            self.wm_box.current(0)
            self._on_wm()

    def _target(self):
        try:
            return self.weapons[self.target_box.current()]
        except Exception:
            return None

    def _on_target(self, _evt=None):
        w = self._target()
        p = self._preset()
        if not w or not p:
            return
        if self.mode_var.get() == "new":
            cur_name = self.new_name_var.get().strip()
            if not cur_name or cur_name == self._last_suggestion:
                self._last_suggestion = self._suggest_name()
                self.new_name_var.set(self._last_suggestion)
        if self.mode_var.get() == "new":
            new_name = self.new_name_var.get().strip() or "(未填写)"
            self.detail_var.set(
                f"基准预设（保留不变）: {p.get('name')}\n"
                f"新整机预设: {new_name}\n"
                f"新预设文件: gamedata/flightModels/weaponPresets/{new_name}.blk\n"
                f"将替换: {w.get('baseWeapon')} × {w.get('count', 1)}（保留数量）\n"
                f"触发: {w.get('trigger') or '(未知)'}；emitter: {', '.join((w.get('emitters') or [])[:3]) or '(无)'}"
            )
        else:
            self.detail_var.set(
                f"预设（将被覆盖）: {p.get('name')}\n"
                f"预设文件: {p.get('presetFile')}\n"
                f"将替换: {w.get('baseWeapon')} × {w.get('count', 1)}（保留数量）\n"
                f"触发: {w.get('trigger') or '(未知)'}；emitter: {', '.join((w.get('emitters') or [])[:3]) or '(无)'}"
            )

    def _on_wm(self, _evt=None):
        idx = self.wm_box.current()
        if idx < 0 or idx >= len(self.mounts):
            self.info_var.set("请先选择一个本地武器挂载。")
            return
        m = self.mounts[idx]
        v = m.get("variant") or {}
        self.info_var.set(
            f"挂载: {m.get('name')} [{m.get('id')}]\n"
            f"基础武器: {m.get('baseWeapon')}\n"
            f"变体: {v.get('name') or '(不生成)'}；当量: {v.get('yield', '')}；"
            f"显示名: {v.get('label') or m.get('name') or ''}"
        )

    def _ok(self):
        preset = self._preset()
        target = self._target()
        if not preset or not target:
            messagebox.showwarning("整机挂载", "请选择整机预设和要替换的武器", parent=self.top)
            return
        idx = self.wm_box.current()
        if idx < 0 or idx >= len(self.mounts):
            messagebox.showwarning("整机挂载", "当前没有可用的本地武器挂载；请先在①武器挂载库创建并保存一个挂载。", parent=self.top)
            return
        m = self.mounts[idx]
        r = self.app.core("weapon-mount-get", extra=["--id", m.get("id")])
        if not r.get("ok"):
            messagebox.showerror("读取挂载失败", str(r.get("error", "未知错误")), parent=self.top)
            return
        mount = r["mount"]
        variant = json.loads(json.dumps(mount.get("variant") or {}, ensure_ascii=False))
        label = str(variant.get("label") or mount.get("name") or target.get("name") or "").strip()
        replacement = {
            "targetWeapon": target.get("baseWeapon"),
            "weapon": mount.get("baseWeapon"),
            "variant": variant,
            "libraryId": mount.get("id"),
            "name": mount.get("name") or "",
            "label": label,
        }
        if self.mode_var.get() == "new":
            new_name = self.new_name_var.get().strip()
            if not new_name:
                messagebox.showwarning("整机挂载", "请填写新整机预设名", parent=self.top)
                return
            if any(not (ch.isalnum() or ch in "_-") for ch in new_name):
                messagebox.showwarning("整机挂载", "新整机预设名只能包含字母、数字、下划线和连字符", parent=self.top)
                return
            if new_name.lower() in {str(p.get("name") or "").lower() for p in self.presets}:
                messagebox.showwarning("整机挂载", f"整机预设 {new_name} 已存在；请换一个名称，或选择“覆盖所选现有预设”", parent=self.top)
                return
            self.result = {
                "mode": "new",
                "basePreset": preset.get("name"),
                "preset": new_name,
                "replacements": [replacement],
            }
        else:
            self.result = {
                "mode": "overwrite",
                "preset": preset.get("name"),
                "presetFile": preset.get("presetFile"),
                "replacements": [replacement],
            }
        self.top.destroy()

    def _cancel(self):
        self.result = None
        self.top.destroy()


class MountDialog:
    def __init__(self, app: App, raw):
        self.app = app
        self.raw = raw or {}
        self.result = None
        self.info = None
        self.weapon_list = []
        self.weapon_display = []
        self.top = tk.Toplevel(app.root)
        self.top.title("挂点编辑 — 核弹/武器挂载工具")
        self.top.geometry("900x860")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self.cancel)
        self._build()
        self._fill_initial()

    def _build(self):
        self._library_id = ""
        self._applying_library = False
        topbar = ttk.Frame(self.top, padding=(10, 8, 10, 0))
        topbar.pack(fill="x")
        ttk.Label(topbar, text="本地武器挂载库:").pack(side="left")
        self.lib_mount_var = tk.StringVar(value="(不使用)")
        self.lib_mount_box = ttk.Combobox(topbar, textvariable=self.lib_mount_var, state="readonly", width=50)
        self.lib_mount_box.pack(side="left", padx=(4, 8))
        self.lib_mount_box.bind("<<ComboboxSelected>>", self.on_library_mount)
        ttk.Label(topbar, text="选已保存的 O27 等本地武器（未安装也能直接用；变体数据会自动带入）",
                  foreground="#666").pack(side="left")
        self.save_wm_var = tk.BooleanVar(value=True)
        self.save_wm_chk = ttk.Checkbutton(topbar, text="确认时存到 wm 库", variable=self.save_wm_var)
        self.save_wm_chk.pack(side="left", padx=(8, 0))
        frm = ttk.Frame(self.top, padding=10)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        ttk.Label(frm, text="目标槽位").grid(row=0, column=0, sticky="w", pady=4)
        self.slot_var = tk.StringVar()
        self.slot_box = ttk.Combobox(frm, textvariable=self.slot_var, state="readonly")
        self.slot_box.grid(row=0, column=1, sticky="ew", pady=4)
        self.slot_box.bind("<<ComboboxSelected>>", self.on_slot)
        self.slot_map = {}

        ttk.Label(frm, text="借用挂点预设").grid(row=1, column=0, sticky="w", pady=4)
        self.donor_var = tk.StringVar()
        self.donor_box = ttk.Combobox(frm, textvariable=self.donor_var, state="readonly")
        self.donor_box.grid(row=1, column=1, sticky="ew", pady=4)
        self.donor_map = {}

        ttk.Label(frm, text="武器类别").grid(row=2, column=0, sticky="w", pady=4)
        self.cat_var = tk.StringVar(value="全部")
        self.cat_box = ttk.Combobox(frm, textvariable=self.cat_var, state="readonly",
                                    values=[x[0] for x in CATEGORIES])
        self.cat_box.grid(row=2, column=1, sticky="w", pady=4)
        self.cat_box.bind("<<ComboboxSelected>>", self.on_filter)

        ttk.Label(frm, text="武器搜索").grid(row=3, column=0, sticky="w", pady=4)
        self.wsearch_var = tk.StringVar()
        self.wsearch_var.trace_add("write", lambda *_: self.on_filter())
        ttk.Entry(frm, textvariable=self.wsearch_var).grid(row=3, column=1, sticky="ew", pady=4)

        ttk.Label(frm, text="选择武器模板").grid(row=4, column=0, sticky="w", pady=4)
        self.weapon_var = tk.StringVar()
        self.weapon_box = ttk.Combobox(frm, textvariable=self.weapon_var, state="readonly")
        self.weapon_box.grid(row=4, column=1, sticky="ew", pady=4)
        self.weapon_box.bind("<<ComboboxSelected>>", self.on_weapon)

        self.info_var = tk.StringVar(value="选择武器后显示当量/质量/类型")
        ttk.Label(frm, textvariable=self.info_var, wraplength=650, foreground="#444").grid(row=5, column=0, columnspan=2, sticky="w", pady=4)

        lf = ttk.LabelFrame(frm, text="新建武器变体（克隆现有武器并修改数据）", padding=8)
        lf.grid(row=6, column=0, columnspan=2, sticky="ew", pady=8)
        self.variant_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(lf, text="生成新变体（不覆盖原武器）", variable=self.variant_var,
                        command=self.on_variant_toggle).grid(row=0, column=0, columnspan=2, sticky="w")
        self.nuke_var = tk.BooleanVar(value=False)
        self.nuke_chk = ttk.Checkbutton(
            lf, text="转换为核战斗部（无 yield 时添加；仅炸弹/导弹）",
            variable=self.nuke_var, command=self.on_nuke_toggle,
        )
        self.nuke_chk.grid(row=0, column=2, columnspan=2, sticky="w")
        self.vname_var = tk.StringVar()
        self.vyield_var = tk.StringVar()
        self.vmass_var = tk.StringVar()
        self.vradius_var = tk.StringVar()
        self.vtimeout_var = tk.StringVar()
        self.vdamage_var = tk.StringVar()
        self.vicon_var = tk.StringVar()
        self.vimage_var = tk.StringVar()
        self.vlabel_var = tk.StringVar()
        self.vyield_var.trace_add("write", lambda *_: self._yield_changed())
        rows = [
            ("变体文件名（无 .blk）", self.vname_var), ("新当量 (kt)", self.vyield_var),
            ("质量 (kg)", self.vmass_var), ("近炸半径", self.vradius_var), ("引信时间", self.vtimeout_var),
            ("weaponDamage", self.vdamage_var), ("iconType", self.vicon_var),
            ("image", self.vimage_var), ("游戏内显示名", self.vlabel_var),
        ]
        self.variant_entries = []
        for i, (label, var) in enumerate(rows):
            r, c = 1 + i // 2, (i % 2) * 2
            ttk.Label(lf, text=label).grid(row=r, column=c, sticky="w", padx=(0, 4), pady=2)
            e = ttk.Entry(lf, textvariable=var, width=30)
            e.grid(row=r, column=c + 1, sticky="ew", padx=(0, 12), pady=2)
            self.variant_entries.append(e)
        lf.columnconfigure(1, weight=1)
        lf.columnconfigure(3, weight=1)

        af = ttk.LabelFrame(frm, text="高级配置（可选；留空=自动。自动规则：trigger/子弹数/外挂来自武器模板，节点/发射器来自借用挂点）", padding=8)
        af.grid(row=7, column=0, columnspan=2, sticky="ew", pady=8)
        self.adv_trigger_var = tk.StringVar()
        self.adv_emitter_var = tk.StringVar()
        self.adv_nodes_var = tk.StringVar()
        self.adv_bullets_var = tk.StringVar()
        self.adv_mach_var = tk.StringVar()
        self.adv_ext_var = tk.StringVar(value="自动")
        self.adv_sep_var = tk.StringVar(value="自动")
        adv_rows = [
            ("trigger", "entry", self.adv_trigger_var), ("emitter", "entry", self.adv_emitter_var),
            ("ShowNodes（空格分隔）", "entry", self.adv_nodes_var), ("bullets", "entry", self.adv_bullets_var),
            ("machLimit", "entry", self.adv_mach_var), ("external", "bool", self.adv_ext_var),
            ("separate", "bool", self.adv_sep_var),
        ]
        for i, (label, kind, var) in enumerate(adv_rows):
            r, c = i // 2, (i % 2) * 2
            ttk.Label(af, text=label).grid(row=r, column=c, sticky="w", padx=(0, 4), pady=2)
            if label == "trigger":
                w = ttk.Combobox(af, textvariable=var, values=TRIGGER_VALUES, width=28)
            elif kind == "bool":
                w = ttk.Combobox(af, textvariable=var, values=["自动", "是", "否"], state="readonly", width=28)
            else:
                w = ttk.Entry(af, textvariable=var, width=30)
            w.grid(row=r, column=c + 1, sticky="ew", padx=(0, 12), pady=2)
        af.columnconfigure(1, weight=1)
        af.columnconfigure(3, weight=1)
        ttk.Label(af, text="极端组合（如二战机挂 AIM-9）：trigger 默认取武器模板（aam），节点/发射器取目标槽位 donor；必要时手动填写。",
                  foreground="#666", wraplength=800).grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 0))

        ttk.Label(frm, text="本挂点数量").grid(row=8, column=0, sticky="w", pady=4)
        self.count_var = tk.IntVar(value=1)
        ttk.Spinbox(frm, from_=1, to=20, textvariable=self.count_var, width=6).grid(row=8, column=1, sticky="w", pady=4)

        btns = ttk.Frame(frm)
        btns.grid(row=9, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="确定", command=self.ok).pack(side="left", padx=4)
        ttk.Button(btns, text="取消", command=self.cancel).pack(side="left")

    # --- populate ---
    def _fill_initial(self):
        analysis = self.app.analysis or {"slots": []}
        self.slot_options = []
        self.selected = None
        self.slot_map = {}
        for s in analysis.get("slots", []):
            donors = s.get("donors", [])
            folders = sorted(set(d["folder"] for d in donors))
            hint = donors[0]["preset"] if donors else ""
            if donors:
                text = f"槽 {s['index']}  ({'/'.join(FOLDER_LABELS.get(f, f) for f in folders)})  推荐: {hint}"
            else:
                text = f"槽 {s['index']}  (无现成预设；需模板/手动节点)"
            self.slot_options.append((text, s))
            self.slot_map[text] = s
        self.slot_box["values"] = [x[0] for x in self.slot_options]
        raw_slot = self.raw.get("slot")
        chosen = None
        for text, s in self.slot_options:
            if raw_slot is not None and int(raw_slot) == s["index"]:
                chosen = text
                break
        if chosen is None and self.slot_options:
            with_donors = [x for x in self.slot_options if x[1].get("donors")]
            bomb_first = [x for x in with_donors if any(d["folder"] == "bombguns" for d in x[1]["donors"])]
            chosen = (bomb_first or with_donors or self.slot_options)[0][0]
        if chosen:
            self.slot_var.set(chosen)
            self._update_donors()
        if raw_slot is not None:
            self.count_var.set(int(self.raw.get("count") or 1))
            self._set_weapon_ui(self.raw.get("weapon", ""))
            var = self.raw.get("variant") or {}
            if var.get("enabled"):
                self.variant_var.set(True)
                self.vname_var.set(var.get("name", ""))
                self.vyield_var.set(str(var.get("yield", "")))
                self.vmass_var.set(str(var.get("mass", "")))
                self.vradius_var.set(str(var.get("radius", "")))
                self.vtimeout_var.set(str(var.get("timeOut", "")))
                self.vdamage_var.set(str(var.get("weaponDamage", "")))
                self.vicon_var.set(var.get("iconType", ""))
                self.vimage_var.set(var.get("image", ""))
                self.vlabel_var.set(var.get("label", ""))
                self.nuke_var.set(bool(var.get("nuclearConversion")))
            self._set_donor(self.raw.get("donor", ""))
            self.adv_trigger_var.set(str(self.raw.get("trigger") or ""))
            self.adv_emitter_var.set(str(self.raw.get("emitter") or ""))
            nd = self.raw.get("nodes") or []
            self.adv_nodes_var.set(" ".join(nd) if isinstance(nd, (list, tuple)) else str(nd))
            self.adv_bullets_var.set(str(self.raw.get("bullets") or ""))
            self.adv_mach_var.set(str(self.raw.get("machLimit") if self.raw.get("machLimit") is not None else ""))
            ev = self.raw.get("external")
            self.adv_ext_var.set("自动" if ev is None else ("是" if ev else "否"))
            sv = self.raw.get("separate")
            self.adv_sep_var.set("自动" if sv is None else ("是" if sv else "否"))
            self.on_variant_toggle()
        # Populate local weapon-mount picker (library), preserving raw libraryId.
        self._lib_mount_map = {"(不使用)": ""}
        values = ["(不使用)"]
        for m in self.app.library_mounts:
            key = f"{m['name']}  [{m['id']}]"
            values.append(key)
            self._lib_mount_map[key] = m["id"]
        self.lib_mount_box["values"] = values
        raw_lib = self.raw.get("libraryId") or ""
        if raw_lib:
            for k, v in self._lib_mount_map.items():
                if v == raw_lib:
                    self.lib_mount_var.set(k)
                    self._library_id = raw_lib
                    break
        self._sync_save_wm()

    def _sync_save_wm(self):
        if self._library_id:
            self.save_wm_var.set(False)
            self.save_wm_chk.config(state="disabled")
        else:
            self.save_wm_chk.config(state="normal")
            self.save_wm_var.set(True)

    def _unique_wm_name(self, base):
        used = {m.get("name") for m in self.app.library_mounts}
        name = base
        n = 2
        while name in used:
            name = f"{base} {n}"
            n += 1
        return name

    def _save_mount_to_library(self, result, w, variant):
        target = self.app.target or {}
        unit = target.get("unit", "")
        base_name = str(
            variant.get("label") or w.get("name") or w.get("stem") or "自定义挂载"
        ).strip()
        bindings = []
        if unit:
            b = {"unit": unit, "slot": int(result["slot"]), "donor": result.get("donor", "")}
            for key in ("trigger", "emitter", "nodes", "bullets", "machLimit", "external", "separate"):
                if key in result:
                    b[key] = result[key]
            bindings.append(b)
        data = {
            "id": "",
            "name": self._unique_wm_name(base_name),
            "baseWeapon": w["member"],
            "variant": variant,
            "bindings": bindings,
        }
        r = self.app.core("weapon-mount-save", payload=data)
        if not r.get("ok"):
            messagebox.showerror("保存到 wm 库失败", str(r.get("error", "未知错误")))
            return None
        mid = r["mount"]["id"]
        self._library_id = mid
        try:
            self.app.mount_tab_refresh()
            self.app.refresh_queue_tab()
        except Exception:
            pass
        self.app.log(f"已从挂载方案编辑器保存武器挂载到 wm 库: {r['mount']['name']} ({mid})")
        return mid

    def _set_weapon_ui(self, member):
        member = member or ""
        if not member:
            return
        # Find category from member path.
        folder = ""
        for f in ("bombguns", "rocketguns", "containers", "equipment", "drop_tank", "payloadguns", "torpedoes", "mines"):
            if f"/{f}/" in member.lower():
                folder = f
                break
        for disp, val in CATEGORIES:
            if val == folder:
                self.cat_var.set(disp)
                break
        self.on_filter()
        self.app.busy("正在读取武器信息...")
        try:
            r = self.app.core("weapon-info", extra=["--weapon", member])
            if not r.get("ok"):
                return
            self.info = r["info"]
            self._show_info()
            # Select matching combobox item if available.
            for i, w in enumerate(self.weapon_list):
                if w["member"].lower() == member.lower():
                    self.weapon_box.current(i)
                    self.weapon_var.set(self.weapon_box.get())
                    break
            if self.variant_var.get():
                self._fill_variant_defaults()
        finally:
            self.app.idle()

    def on_slot(self, _evt=None):
        self._update_donors()
        self.donor_var.set("")
        if self.info:
            self._auto_donor()

    def on_library_mount(self, _evt=None):
        mid = self._lib_mount_map.get(self.lib_mount_var.get(), "")
        if not mid:
            self._library_id = ""
            self._sync_save_wm()
            return
        r = self.app.core("weapon-mount-get", extra=["--id", mid])
        if not r.get("ok"):
            messagebox.showerror("本地武器挂载", str(r.get("error")))
            return
        mount = r["mount"]
        self._applying_library = True
        try:
            self._library_id = mid
            self._set_weapon_ui(mount.get("baseWeapon", ""))
            var = mount.get("variant") or {}
            self.variant_var.set(bool(var.get("enabled")))
            self.vname_var.set(var.get("name", ""))
            self.vyield_var.set(str(var.get("yield", "")) if var.get("yield") is not None else "")
            self.vmass_var.set(str(var.get("mass", "")) if var.get("mass") is not None else "")
            self.vradius_var.set(str(var.get("radius", "")) if var.get("radius") is not None else "")
            self.vtimeout_var.set(str(var.get("timeOut", "")) if var.get("timeOut") is not None else "")
            self.vdamage_var.set(str(var.get("weaponDamage", "")) if var.get("weaponDamage") is not None else "")
            self.vicon_var.set(var.get("iconType", ""))
            self.vimage_var.set(var.get("image", ""))
            self.vlabel_var.set(var.get("label", "") or mount.get("name", ""))
            self.nuke_var.set(bool(var.get("nuclearConversion")))
            self._refresh_variant_states()
            self._sync_save_wm()
            # Apply binding overrides if this mount is bound to the selected unit/slot.
            unit = self.app.target["unit"] if self.app.target else ""
            s = self.slot_map.get(self.slot_var.get())
            slot = s["index"] if s else None
            b = next((x for x in (mount.get("bindings") or [])
                      if x.get("unit") == unit and int(x.get("slot", -1)) == slot), None)
            if b:
                self._set_donor(b.get("donor", ""))
                self.adv_trigger_var.set(str(b.get("trigger") or ""))
                self.adv_emitter_var.set(str(b.get("emitter") or ""))
                nd = b.get("nodes") or []
                self.adv_nodes_var.set(" ".join(nd) if isinstance(nd, (list, tuple)) else str(nd))
                self.adv_bullets_var.set(str(b.get("bullets") or ""))
                self.adv_mach_var.set(str(b.get("machLimit")) if b.get("machLimit") is not None else "")
                self.adv_ext_var.set("自动" if b.get("external") is None else ("是" if b.get("external") else "否"))
                self.adv_sep_var.set("自动" if b.get("separate") is None else ("是" if b.get("separate") else "否"))
            else:
                self._auto_donor()
        finally:
            self._applying_library = False

    def _update_donors(self):
        s = self.slot_map.get(self.slot_var.get())
        self.donor_map = {}
        vals = ["(自动推荐)"]
        if s:
            for d in s.get("donors", []):
                key = f"{d['preset']}  [{FOLDER_LABELS.get(d['folder'], d['folder'])}]"
                vals.append(key)
                self.donor_map[key] = d["preset"]
        self.donor_map["(自动推荐)"] = ""
        self.donor_box["values"] = vals
        self.donor_var.set("(自动推荐)")

    def _set_donor(self, preset):
        if not preset:
            self.donor_var.set("(自动推荐)")
            return
        for k, v in self.donor_map.items():
            if v == preset:
                self.donor_var.set(k)
                return

    def _auto_donor(self):
        if not self.info:
            return
        s = self.slot_map.get(self.slot_var.get())
        if not s:
            return
        folder = self.info["folder"]
        stem = self.info["stem"]
        import re
        short = re.sub(r"[^a-z0-9]", "", stem.lower().split("_")[0])
        same = [d for d in s.get("donors", []) if d["folder"] == folder]
        pick = None
        for d in same:
            dn = re.sub(r"[^a-z0-9]", "", d["preset"].lower())
            bn = re.sub(r"[^a-z0-9]", "", Path(d["blk"]).stem.lower())
            if short and (short in dn or short in bn):
                pick = d["preset"]
                break
        if not pick:
            for pref in ("us_mk84", "us_mk84_air", "aim_9m", "aim_9l"):
                for d in same:
                    if d["preset"] == pref:
                        pick = d["preset"]
                        break
                if pick:
                    break
        if not pick and same:
            pick = same[0]["preset"]
        if not pick and s.get("donors"):
            # Extreme combination: no same-category donor; borrow the first
            # available preset (e.g. a bomb pylon for an AIM-9 on a WWII plane).
            pick = s["donors"][0]["preset"]
        if pick:
            for k, v in self.donor_map.items():
                if v == pick:
                    self.donor_var.set(k)
                    break

    def on_filter(self, _evt=None):
        if not self.app.weapons:
            return
        cat_label = self.cat_var.get()
        cat = dict(CATEGORIES).get(cat_label, "all")
        q = self.wsearch_var.get().strip().lower()
        rows = []
        for w in self.app.weapons:
            if cat != "all" and w["folder"] != cat:
                continue
            if q and q not in w["name"].lower() and q not in w["stem"].lower() and q not in w["member"].lower():
                continue
            rows.append(w)
        self.weapon_list = rows
        self.weapon_display = [f"{w['name']}  [ {w['stem']} ]" for w in rows]
        cur = self.weapon_var.get()
        self.weapon_box["values"] = self.weapon_display
        if cur in self.weapon_display:
            self.weapon_var.set(cur)
        else:
            self.weapon_var.set("")

    def on_weapon(self, _evt=None):
        idx = self.weapon_box.current()
        if idx < 0 or idx >= len(self.weapon_list):
            return
        w = self.weapon_list[idx]
        if not self._applying_library:
            self._library_id = ""
            self.lib_mount_var.set("(不使用)")
            self._sync_save_wm()
            self.nuke_var.set(False)
        self.app.busy("正在读取武器信息...")
        try:
            r = self.app.core("weapon-info", extra=["--weapon", w["member"]])
            if not r.get("ok"):
                messagebox.showerror("武器读取失败", r.get("error", "未知错误"))
                return
            self.info = r["info"]
            self._show_info()
            self._auto_donor()
            if self.variant_var.get():
                self._fill_variant_defaults(force=True)
        finally:
            self.app.idle()

    def _show_info(self):
        i = self.info or {}
        bits = [FOLDER_LABELS.get(i.get("folder"), i.get("folder", "")), i.get("name", "")]
        if i.get("yield"):
            bits.append(f"当量 {i['yield']:g} kt" + (" (核)" if i.get("nuclear") else ""))
        if i.get("mass"):
            bits.append(f"质量 {i['mass']:g} kg")
        if i.get("radius") is not None:
            bits.append(f"近炸半径 {i['radius']:g}")
        bits.append(f"默认 damage {i.get('weaponDamage')}")
        tpl = i.get("template") or {}
        if tpl.get("source") == "template":
            bits.append(f"trigger={tpl.get('trigger')}（模板 {tpl.get('sourceUnit')}/{tpl.get('sourcePreset')}, {tpl.get('match')}）")
        else:
            bits.append(f"无现成模板，trigger 暂用启发式 {tpl.get('trigger')}（可在高级配置修改）")
        self.info_var.set(" · ".join(str(x) for x in bits))

    def _refresh_variant_states(self):
        """Enable/disable variant fields according to the current weapon info.

        This must be re-run whenever the selected weapon changes, otherwise
        checking "新变体" before choosing a weapon leaves yield/radius entries
        disabled even after a nuclear weapon is selected.
        """
        on = bool(self.variant_var.get())
        i = self.info or {}
        has_yield = i.get("yield") is not None
        has_radius = i.get("radius") is not None
        can_convert = on and not has_yield and i.get("folder") in NUCLEAR_CONVERT_FOLDERS
        self.nuke_chk.config(state="normal" if can_convert else "disabled")
        if not can_convert:
            self.nuke_var.set(False)
        converting = bool(self.nuke_var.get()) and can_convert
        # order: vname, vyield, vmass, vradius, vtimeout, vdamage, vicon, vimage, vlabel
        states = [True, has_yield or converting, True, has_radius, has_radius, True, True, True, True]
        for e, st in zip(self.variant_entries, states):
            e.config(state="normal" if (on and st) else "disabled")
        if not has_yield and not converting:
            self.vyield_var.set("")
        if not has_radius:
            self.vradius_var.set("")
            self.vtimeout_var.set("")

    def on_nuke_toggle(self):
        i = self.info or {}
        if self.nuke_var.get():
            self._refresh_variant_states()
            return
        self.vyield_var.set("")
        if i:
            self.vdamage_var.set(str(i.get("weaponDamage", "")))
            self.vicon_var.set(i.get("iconType") or "")
            self.vimage_var.set(i.get("image") or "")
        self._refresh_variant_states()

    def _yield_changed(self):
        try:
            y = float(self.vyield_var.get().strip())
        except Exception:
            return
        if y <= 0:
            return
        i = self.info or {}
        if i.get("yield") is None and not self.nuke_var.get():
            return
        self.vdamage_var.set(str(auto_nuclear_damage(y)))
        current_icon = self.vicon_var.get().strip()
        if not current_icon or "nuke" in current_icon.lower():
            self.vicon_var.set(auto_nuclear_icon(y))

    def _fill_variant_defaults(self, force=False):
        i = self.info or {}
        if force or not self.vname_var.get().strip():
            base_vname = (i.get("stem") or "weapon") + "_variant"
            self.vname_var.set(
                self.app.unique_variant_name(base_vname, self._library_id)
            )
        if force or not self.vyield_var.get().strip():
            self.vyield_var.set(f"{i['yield']:g}" if i.get("yield") is not None else "")
        if force or not self.vmass_var.get().strip():
            self.vmass_var.set(f"{i['mass']:g}" if i.get("mass") is not None else "")
        if force or not self.vradius_var.get().strip():
            self.vradius_var.set(f"{i['radius']:g}" if i.get("radius") is not None else "")
        if force or not self.vtimeout_var.get().strip():
            self.vtimeout_var.set(f"{i['timeOut']:g}" if i.get("timeOut") is not None else "")
        if force or not self.vdamage_var.get().strip():
            self.vdamage_var.set(str(i.get("weaponDamage", "")))
        if force or not self.vicon_var.get().strip():
            self.vicon_var.set(i.get("iconType") or "")
        if force or not self.vimage_var.get().strip():
            self.vimage_var.set(i.get("image") or "")
        self._refresh_variant_states()

    def on_variant_toggle(self):
        on = bool(self.variant_var.get())
        self._refresh_variant_states()
        if on:
            self._fill_variant_defaults()

    def ok(self):
        s = self.slot_map.get(self.slot_var.get())
        if not s:
            messagebox.showwarning("提示", "请选择槽位")
            return
        idx = self.weapon_box.current()
        if idx < 0 or idx >= len(self.weapon_list):
            messagebox.showwarning("提示", "请选择武器模板")
            return
        w = self.weapon_list[idx]
        donor = self.donor_map.get(self.donor_var.get(), "")
        variant = {"enabled": bool(self.variant_var.get())}
        if variant["enabled"]:
            vname = self.vname_var.get().strip()
            if not vname:
                messagebox.showwarning("提示", "请填写变体文件名")
                return
            variant["name"] = vname
            has_yield = bool(self.info and self.info.get("yield") is not None)
            converting = bool(self.nuke_var.get()) and not has_yield
            if converting:
                if not self.vyield_var.get().strip():
                    messagebox.showwarning("提示", "转换为核战斗部时必须填写当量")
                    return
                variant["nuclearConversion"] = True
            try:
                if self.vyield_var.get().strip():
                    variant["yield"] = float(self.vyield_var.get())
                if self.vmass_var.get().strip():
                    variant["mass"] = float(self.vmass_var.get())
                if self.vradius_var.get().strip():
                    variant["radius"] = float(self.vradius_var.get())
                if self.vtimeout_var.get().strip():
                    variant["timeOut"] = float(self.vtimeout_var.get())
                if self.vdamage_var.get().strip():
                    variant["weaponDamage"] = int(float(self.vdamage_var.get()))
            except Exception:
                messagebox.showwarning("提示", "变体数值格式无效")
                return
            for key, var in (("iconType", self.vicon_var), ("image", self.vimage_var), ("label", self.vlabel_var)):
                if var.get().strip():
                    variant[key] = var.get().strip()
            if converting:
                yv = float(variant["yield"])
                if yv <= 0:
                    messagebox.showwarning("提示", "核当量必须大于 0")
                    return
                variant["weaponDamage"] = auto_nuclear_damage(yv)
                if not variant.get("iconType"):
                    variant["iconType"] = auto_nuclear_icon(yv)
        try:
            cnt = int(self.count_var.get())
        except Exception:
            cnt = 1
        result = {"slot": s["index"], "weapon": w["member"], "donor": donor,
                  "variant": variant, "count": max(1, min(20, cnt))}
        if self._library_id:
            result["libraryId"] = self._library_id
        if self.adv_trigger_var.get().strip():
            result["trigger"] = self.adv_trigger_var.get().strip()
        if self.adv_emitter_var.get().strip():
            result["emitter"] = self.adv_emitter_var.get().strip()
        if self.adv_nodes_var.get().strip():
            result["nodes"] = self.adv_nodes_var.get().strip()
        if self.adv_bullets_var.get().strip():
            try:
                bv = int(self.adv_bullets_var.get().strip())
            except Exception:
                messagebox.showwarning("提示", "bullets 必须是整数")
                return
            if not 1 <= bv <= 200:
                messagebox.showwarning("提示", "bullets 范围应为 1~200")
                return
            result["bullets"] = bv
        if self.adv_mach_var.get().strip():
            try:
                result["machLimit"] = float(self.adv_mach_var.get().strip())
            except Exception:
                messagebox.showwarning("提示", "machLimit 必须是数字")
                return
        if self.adv_ext_var.get() in ("是", "否"):
            result["external"] = self.adv_ext_var.get() == "是"
        if self.adv_sep_var.get() in ("是", "否"):
            result["separate"] = self.adv_sep_var.get() == "是"
        if self.save_wm_var.get() and not self._library_id:
            mid = self._save_mount_to_library(result, w, variant)
            if not mid:
                return
            result["libraryId"] = mid
        self.result = result
        self.top.destroy()

    def cancel(self):
        self.result = None
        self.top.destroy()


class BindingAddDialog:
    """Add one aircraft's selected slots as bindings for a weapon mount."""

    def __init__(self, app):
        self.app = app
        self.result = None
        self.selected = None
        self.slot_options = []
        self.top = tk.Toplevel(app.root)
        self.top.title("添加绑定 — 选择机型与槽位（可多选）")
        self.top.geometry("760x620")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self.cancel)
        frm = ttk.Frame(self.top, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="① 先搜索并选择机型（可以重复添加不同机型）", foreground="#1a4a7a").pack(anchor="w")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_targets())
        ttk.Entry(frm, textvariable=self.search_var).pack(fill="x", pady=(4, 4))
        body = ttk.Frame(frm)
        body.pack(fill="both", expand=True)
        tf = ttk.Frame(body)
        tf.pack(side="left", fill="both", expand=True)
        ttk.Label(tf, text="机型").pack(anchor="w")
        self.target_list = tk.Listbox(tf, height=16, exportselection=False)
        self.target_list.pack(fill="both", expand=True)
        self.target_list.bind("<<ListboxSelect>>", self.on_aircraft)
        sf = ttk.Frame(body)
        sf.pack(side="left", fill="both", expand=True, padx=(10, 0))
        ttk.Label(sf, text="② 选择槽位（按住 Ctrl / Shift 多选；可一次绑定多个槽位）").pack(anchor="w")
        self.slot_list = tk.Listbox(sf, height=16, selectmode="extended", exportselection=False)
        self.slot_list.pack(fill="both", expand=True)
        self.info_var = tk.StringVar(value="请选择左侧机型")
        ttk.Label(frm, textvariable=self.info_var, wraplength=720, foreground="#444").pack(anchor="w", pady=(6, 0))
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="添加所选槽位", command=self.ok).pack(side="left")
        ttk.Button(btns, text="取消", command=self.cancel).pack(side="left", padx=4)
        ttk.Label(btns, text="提示：绑定后会自动借用该槽位现有挂点；需要改 donor/trigger 可在绑定列表里点“编辑绑定”。", foreground="#a33").pack(side="right")
        self.refresh_targets()

    def refresh_targets(self):
        q = self.search_var.get().strip().lower()
        rows = [t for t in self.app.targets if not q or q in t["name"].lower() or q in t["unit"].lower()]
        self.targets = rows
        self.target_list.delete(0, "end")
        self.selected = None
        self.slot_options = []
        try:
            self.slot_list.delete(0, "end")
        except Exception:
            pass
        for t in rows[:400]:
            self.target_list.insert("end", f"{t['name']}  [{t['unit']}]")

    def on_aircraft(self, _evt=None):
        sel = self.target_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self.targets):
            return
        t = self.targets[idx]
        self.selected = None
        self.slot_options = []
        self.slot_list.delete(0, "end")
        self.app.busy(f"正在分析 {t['name']} 槽位...")
        try:
            r = self.app.core("analyze", extra=["--unit", t["unit"]])
            if not r.get("ok"):
                self.selected = None
                messagebox.showerror("分析失败", str(r.get("error")))
                return
            self.slot_options = []
            self.slot_list.delete(0, "end")
            for s in r.get("slots", []):
                donors = s.get("donors", [])
                folders = sorted(set(d["folder"] for d in donors))
                hint = donors[0]["preset"] if donors else "无现成预设（需手动节点）"
                text = f"槽 {s['index']}  ({'/'.join(FOLDER_LABELS.get(f, f) for f in folders)})  {hint}"
                self.slot_options.append((text, s["index"]))
                self.slot_list.insert("end", text)
            self.selected = t
            self.info_var.set(f"已选机型: {t['name']} ({t['unit']})，共 {len(self.slot_options)} 个槽位；请多选槽位后点“添加所选槽位”。")
        finally:
            self.app.idle()

    def ok(self):
        if not self.selected:
            messagebox.showwarning("提示", "请先选择机型")
            return
        slots = list(self.slot_list.curselection())
        if not slots:
            messagebox.showwarning("提示", "请至少选择一个槽位（可按住 Ctrl/Shift 多选）")
            return
        self.result = [{"unit": self.selected["unit"], "slot": self.slot_options[i][1], "donor": ""} for i in slots]
        self.top.destroy()

    def cancel(self):
        self.result = None
        self.top.destroy()


class BindingEditDialog:
    """Edit a single binding's donor/trigger/nodes/emitter/bullets/etc."""

    def __init__(self, app, binding):
        self.app = app
        self.binding = dict(binding)
        self.result = None
        self.top = tk.Toplevel(app.root)
        self.top.title("编辑绑定 — 借用挂点与高级字段")
        self.top.geometry("720x560")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self.cancel)
        frm = ttk.Frame(self.top, padding=10)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        ttk.Label(frm, text=f"机型: {binding.get('unit')}   槽位: {binding.get('slot')}", foreground="#1a4a7a").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        r = app.core("analyze", extra=["--unit", binding.get("unit", "")])
        self.slot_info = None
        if r.get("ok"):
            self.slot_info = next((s for s in r.get("slots", []) if int(s["index"]) == int(binding.get("slot"))), None)
        self.donor_var = tk.StringVar()
        self.donor_map = {"(自动推荐)": ""}
        ds = ["(自动推荐)"]
        if self.slot_info:
            for d in self.slot_info.get("donors", []):
                key = f"{d['preset']} [{FOLDER_LABELS.get(d['folder'], d['folder'])}]"
                ds.append(key)
                self.donor_map[key] = d["preset"]
        ttk.Label(frm, text="借用挂点预设").grid(row=1, column=0, sticky="w", pady=3)
        self.donor_box = ttk.Combobox(frm, textvariable=self.donor_var, values=ds, state="readonly")
        self.donor_box.grid(row=1, column=1, sticky="ew", pady=3)
        cur_donor = binding.get("donor", "")
        for k, v in self.donor_map.items():
            if v == cur_donor:
                self.donor_var.set(k)
                break
        if not self.donor_var.get():
            self.donor_var.set("(自动推荐)")
        ttk.Label(frm, text="预设名（留空=自动）").grid(row=1, column=2, sticky="w", padx=(8, 0))
        self.preset_var = tk.StringVar(value=binding.get("preset", ""))
        ttk.Entry(frm, textvariable=self.preset_var).grid(row=1, column=3, sticky="ew")
        self.trigger_var = tk.StringVar(value=binding.get("trigger", ""))
        self.emitter_var = tk.StringVar(value=binding.get("emitter", ""))
        nodes = binding.get("nodes")
        self.nodes_var = tk.StringVar(
            value=" ".join(nodes) if isinstance(nodes, (list, tuple)) else str(nodes or "")
        )
        self.bullets_var = tk.StringVar(value=str(binding.get("bullets", "")) if binding.get("bullets") is not None else "")
        self.mach_var = tk.StringVar(value=str(binding.get("machLimit", "")) if binding.get("machLimit") is not None else "")
        self.ext_var = tk.StringVar(value="自动" if binding.get("external") is None else ("是" if binding.get("external") else "否"))
        self.sep_var = tk.StringVar(value="自动" if binding.get("separate") is None else ("是" if binding.get("separate") else "否"))
        labels = [("trigger（留空=武器模板）", self.trigger_var), ("emitter（留空=借用挂点）", self.emitter_var),
                  ("ShowNodes（空格分隔，留空=借用）", self.nodes_var), ("bullets（留空=模板）", self.bullets_var),
                  ("machLimit（留空=模板）", self.mach_var)]
        for i, (lab, var) in enumerate(labels):
            ttk.Label(frm, text=lab).grid(row=2 + i, column=0, sticky="w", pady=3)
            if i == 0:
                w = ttk.Combobox(frm, textvariable=var, values=TRIGGER_VALUES)
            else:
                w = ttk.Entry(frm, textvariable=var)
            w.grid(row=2 + i, column=1, columnspan=3, sticky="ew", pady=3)
        ttk.Label(frm, text="external").grid(row=8, column=0, sticky="w", pady=3)
        ttk.Combobox(frm, textvariable=self.ext_var, values=["自动", "是", "否"], state="readonly").grid(row=8, column=1, sticky="w")
        ttk.Label(frm, text="separate").grid(row=8, column=2, sticky="w", padx=(8, 0))
        ttk.Combobox(frm, textvariable=self.sep_var, values=["自动", "是", "否"], state="readonly").grid(row=8, column=3, sticky="w")
        btns = ttk.Frame(frm)
        btns.grid(row=9, column=0, columnspan=4, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="确定", command=self.ok).pack(side="left", padx=4)
        ttk.Button(btns, text="取消", command=self.cancel).pack(side="left")

    def ok(self):
        b = {"unit": self.binding.get("unit"), "slot": int(self.binding.get("slot", 0))}
        donor = self.donor_map.get(self.donor_var.get(), "")
        if donor:
            b["donor"] = donor
        if self.preset_var.get().strip():
            b["preset"] = self.preset_var.get().strip()
        if self.trigger_var.get().strip():
            b["trigger"] = self.trigger_var.get().strip()
        if self.emitter_var.get().strip():
            b["emitter"] = self.emitter_var.get().strip()
        if self.nodes_var.get().strip():
            b["nodes"] = self.nodes_var.get().strip()
        if self.bullets_var.get().strip():
            try:
                b["bullets"] = int(self.bullets_var.get().strip())
            except Exception:
                messagebox.showwarning("提示", "bullets 必须是整数")
                return
        if self.mach_var.get().strip():
            try:
                b["machLimit"] = float(self.mach_var.get().strip())
            except Exception:
                messagebox.showwarning("提示", "machLimit 必须是数字")
                return
        if self.ext_var.get() in ("是", "否"):
            b["external"] = self.ext_var.get() == "是"
        if self.sep_var.get() in ("是", "否"):
            b["separate"] = self.sep_var.get() == "是"
        self.result = b
        self.top.destroy()

    def cancel(self):
        self.result = None
        self.top.destroy()


class SchemeDialog:
    """Load or delete a saved loadout scheme."""

    def __init__(self, app):
        self.app = app
        self.result = None
        self.rows = []
        self.top = tk.Toplevel(app.root)
        self.top.title("加载挂载方案")
        self.top.geometry("620x480")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self.cancel)
        frm = ttk.Frame(self.top, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="选择已保存的挂载方案（工具目录 library/loadouts）").pack(anchor="w")
        self.listbox = tk.Listbox(frm, height=16, exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=6)
        self.listbox.bind("<Double-1>", lambda e: self.load())
        self.info = ttk.Label(frm, text="", foreground="#555")
        self.info.pack(anchor="w")
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="加载", command=self.load).pack(side="left")
        ttk.Button(btns, text="删除", command=self.delete).pack(side="left", padx=4)
        ttk.Button(btns, text="取消", command=self.cancel).pack(side="left")
        self.refresh()

    def refresh(self):
        r = self.app.core("loadout-list")
        self.rows = r.get("loadouts") or []
        self.listbox.delete(0, "end")
        for lo in self.rows:
            draft = "  [草稿]" if lo.get("draft") else ""
            self.listbox.insert("end", f"{lo['name']}  [{lo['id']}]  {lo.get('unit','')}  {lo.get('mountCount',0)} 挂点{draft}")
        self.info.config(text=f"共 {len(self.rows)} 个方案" if self.rows else "还没有保存的方案；先在“挂载方案”页点“保存方案”。")

    def load(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        lo = self.rows[sel[0]]
        r = self.app.core("loadout-get", extra=["--id", lo["id"]])
        if r.get("ok"):
            self.result = r["loadout"]
            self.top.destroy()
        else:
            messagebox.showerror("加载失败", str(r.get("error")))

    def delete(self):
        if self.app._background_busy():
            messagebox.showinfo("后台任务进行中", "请等待当前队列/缓存任务完成后再删除方案。")
            return
        sel = self.listbox.curselection()
        if not sel:
            return
        lo = self.rows[sel[0]]
        if not messagebox.askyesno("删除方案", f"删除挂载方案 {lo['name']}？"):
            return
        r = self.app.core("loadout-delete", extra=["--id", lo["id"]])
        if not r.get("ok"):
            messagebox.showerror("删除失败", str(r.get("error")))
            return
        self.refresh()
        try:
            self.app.refresh_queue_tab()
        except Exception:
            pass
        try:
            self.app.refresh_scheme_list()
        except Exception:
            pass

    def cancel(self):
        self.top.destroy()


def main():
    try:
        (TOOL_DIR / "tool-boot.log").write_text(
            f"start argv={sys.argv!r} frozen={getattr(sys, 'frozen', False)} toolDir={TOOL_DIR}\n",
            encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-root", default="")
    ap.add_argument("--patchloader-dir")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    try:
        root = tk.Tk()
        App(root, args.game_root or None, check_only=args.check, patchloader=args.patchloader_dir)
        root.mainloop()
    except Exception:
        try:
            with open(TOOL_DIR / "tool-boot.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc())
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()

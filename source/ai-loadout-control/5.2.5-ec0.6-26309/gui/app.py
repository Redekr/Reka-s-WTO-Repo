"""AI loadout weight editor for War Thunder Offline 0.9.6."""
from __future__ import annotations

import base64
import copy
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import catalog_view
import backend_patches
import compat
import infantry_view
import maps_view
import match_params
import release_install
import save_optimizer
import service_api
from unit_picker import UnitPickerBase, UnitPickerPane
from config_model import (FALLBACK_AUTO, FALLBACK_NONE, FEATURE_LABELS, GROUPS,
                          MODES, RESPAWN_CLASSES, SIDES, TOOL_VERSION,
                          _clean_mode_ids, clean_ec_spawn_points, clean_fleet_presence, clean_naval_air,
                          parse_naval_limit, NAVAL_AIR_LIMIT, NAVAL_PRESENCE_LIMIT, NAVAL_START_MODES,
                          default_config, default_respawn_override, detect_root,
                          load_config, load_match_preset,
                          load_respawn_override,
                          load_veh_preset_for, list_match_presets, list_veh_presets,
                          normalise_config, parse_air_text, parse_br_text,
                          patch_state, presets_dir, save_config, save_match_preset,
                          save_respawn_override, save_veh_preset_scoped,
                          spawn_patch_state, validate_root)


def _settings_path() -> Path:
    base = Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]
    return base / 'portable' / 'settings.json' 


def _load_settings() -> dict:
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8-sig"))
        if not isinstance(data,dict):
            return {}
        for key in ('gameRoot','backendBackupParent','backendBackupManifest'):
            if data.get(key):
                data[key] = str((_settings_path().parent / data[key]).resolve())
        return data
    except (OSError, ValueError):
        return {}


def _save_settings(**updates) -> None:
    try:
        path = _settings_path()
        data = _load_settings()
        data.update(updates)
        for key in ('gameRoot','backendBackupParent','backendBackupManifest'):
            if data.get(key):
                try:
                    data[key] = Path(os.path.relpath(data[key],path.parent)).as_posix()
                except ValueError:
                    data.pop(key,None)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"离线战局控制台 {TOOL_VERSION} · 本插件完全免费")
        self.geometry("1320x880")
        self.minsize(1100, 720)
        self.data = default_config()
        self.vars: dict[tuple[str, str, str, str], tk.DoubleVar] = {}
        self.weight_entry_vars: dict[tuple[str, str, str, str], tk.StringVar] = {}
        self.value_labels: dict[tuple[str, str, str, str], ttk.Label] = {}
        self.totals: dict[tuple[str, str, str], ttk.Label] = {}
        self.fallback_vars: dict[tuple[str, str, str], tk.StringVar] = {}
        self.br_vars: dict[tuple[str, str, str], tuple[tk.StringVar, tk.StringVar]] = {}
        self.air_chance_vars: dict[tuple[str, str, str], tk.StringVar] = {}
        self.air_transition_vars: dict[tuple[str, str, str], tk.StringVar] = {}
        self.air_ignore_vars: dict[tuple[str, str, str], tk.BooleanVar] = {}
        self.air_strict_vars: dict[tuple[str, str, str], tk.BooleanVar] = {}
        self.pick_buttons: dict[tuple[str, str, str], ttk.Button] = {}
        self.presence_buttons: dict[tuple[str, str], ttk.Button] = {}
        self.fleet_weight_widgets: dict[tuple[str, str], list[tk.Widget]] = {}
        self.fleet_override_notes: dict[tuple[str, str], ttk.Label] = {}
        self.pick_enable_vars: dict[tuple[str, str, str], tk.BooleanVar] = {}
        self.ignore_country_vars: dict[tuple[str, str, str], tk.BooleanVar] = {}
        self._base_title = self.title()
        self._applying = False
        self.dirty = False
        self._baseline_config = None
        self.compat_priority_var = tk.BooleanVar(value=False)
        self.saved_labels: dict[tuple, ttk.Label] = {}
        self._indicator_job = None
        self.mode_books: dict[str, ttk.Notebook] = {}
        self.mode_frames: dict[tuple[str, str], ttk.Frame] = {}
        self.current_group = "army"
        self.current_mode = "arcade"
        self._unit_index = None
        self._map_catalog = None
        self._patch_label = None
        self.map_choice = {item["id"]: None for item in maps_view.MODE_IDS}
        # True = 工具内有未应用到游戏的草稿（载入预设/保存到预设），打开地图窗口时保留草稿；
        # False/None = 以游戏内实际禁用状态为准。
        self.map_choice_dirty = {item["id"]: False for item in maps_view.MODE_IDS}
        self.veh_presets = {mode: {group: None for group in GROUPS} for mode, _ in MODES}
        self.match_bot_count = {"enabled": False, "arcade": None, "realistic": None}
        self._backend_dialog = None
        self.protocol("WM_DELETE_WINDOW", self._close_app)
        self._build()
        self._build_about_menu()
        start = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__)
        saved_root = _load_settings().get("gameRoot")
        root = detect_root(Path(saved_root)) if saved_root else None
        root = root or detect_root(start) or detect_root(Path.cwd())
        if root:
            self._load(root)
        else:
            self.status_var.set("请选择游戏根目录（包含 backend\\bots.py）")
            self._refresh_unified_backend_status()

    # ── 数据辅助 ─────────────────────────────────────────────────────────
    def unit_index(self) -> catalog_view.UnitIndex:
        root = self.path_var.get()
        if self._unit_index is None or self._unit_index.root != Path(root):
            ok, reason = validate_root(Path(root))
            if not ok:
                raise ValueError(reason)
            self._unit_index = catalog_view.UnitIndex(root)
        return self._unit_index

    def map_catalog(self) -> maps_view.MapCatalog:
        root = self.path_var.get()
        if self._map_catalog is None or self._map_catalog.root != Path(root):
            self._map_catalog = maps_view.MapCatalog(root)
        return self._map_catalog

    def _invalidate_index(self):
        self._unit_index = None
        self._map_catalog = None

    def _set_dirty(self):
        if not self.dirty:
            self.dirty = True
            self.title(self._base_title + " *")
        if hasattr(self, "dirty_var"):
            self.dirty_var.set("● 未保存")
        if hasattr(self, "dirty_label"):
            self.dirty_label.configure(foreground="#b06000")

    def _clear_dirty(self):
        self.dirty = False
        self.title(self._base_title)
        if hasattr(self, "dirty_var"):
            self.dirty_var.set("✓ 已保存")
        if hasattr(self, "dirty_label"):
            self.dirty_label.configure(foreground="#4f7f4f")

    def _indicator_check(self, parent, text, variable, padx=(0, 0)):
        box = tk.Checkbutton(parent, text=text, variable=variable,
                             fg="#b00020", activeforeground="#b00020",
                             command=self._request_saved_indicators)
        box.pack(side="left", padx=padx)
        return box

    def _request_saved_indicators(self):
        if self._indicator_job is not None:
            try:
                self.after_cancel(self._indicator_job)
            except tk.TclError:
                pass
        self._indicator_job = self.after(80, self._refresh_saved_indicators)

    def _paint_saved(self, label, saved):
        if saved is None:
            label.configure(text="—", foreground="#777777")
        elif saved:
            label.configure(text="已保存", foreground="#1a7f37")
        else:
            label.configure(text="未保存", foreground="#b00020")

    def _refresh_saved_indicators(self):
        self._indicator_job = None
        baseline = self._baseline_config
        if not self.saved_labels:
            return
        if baseline is None:
            for label in self.saved_labels.values():
                self._paint_saved(label, None)
            return
        try:
            current = normalise_config(self._collect())
        except Exception:
            return
        for key, label in self.saved_labels.items():
            kind = key[0]
            saved = False
            try:
                if kind == "weight":
                    _, mode, group, side, unit_kind = key
                    saved = abs(float(current[mode][group][side][unit_kind]) -
                                float(baseline[mode][group][side][unit_kind])) < 1e-6
                elif kind == "fallback":
                    _, mode, group, side = key
                    saved = current[mode][group]["fallback"][side] == \
                        baseline[mode][group]["fallback"][side]
                elif kind == "br":
                    _, mode, group, side = key
                    saved = current[mode][group]["brRange"][side] == \
                        baseline[mode][group]["brRange"][side]
                elif kind == "picks":
                    _, mode, group, side = key
                    saved = current[mode][group]["vehiclePicks"][side] == \
                        baseline[mode][group]["vehiclePicks"][side]
                elif kind == "presence":
                    _, mode, group, side = key
                    saved = current[mode][group]["presence"][side] == \
                        baseline[mode][group]["presence"][side]
                elif kind == "air":
                    _, mode, group, side = key
                    saved = current[mode][group]["airSortie"][side] == \
                        baseline[mode][group]["airSortie"][side]
                elif kind == "navalAir":
                    _, mode = key
                    saved = current[mode]["fleet"]["navalAir"] == baseline[mode]["fleet"]["navalAir"]
                elif kind == "nuclear":
                    _, mode = key
                    current_air = current[mode]["aviation"]
                    baseline_air = baseline[mode]["aviation"]
                    saved = (bool(current_air.get("allowNuclearCarriers")) ==
                             bool(baseline_air.get("allowNuclearCarriers")) and
                             list(current_air.get("nuclearCarrierModes") or []) ==
                             list(baseline_air.get("nuclearCarrierModes") or []) and
                             list(current_air.get("airModeIds") or []) ==
                             list(baseline_air.get("airModeIds") or []))
                elif kind == "compat":
                    saved = current.get("compatPriority") == baseline.get("compatPriority")
            except (KeyError, TypeError, ValueError):
                saved = False
            self._paint_saved(label, saved)

    def _current_tab(self):
        return self.current_mode, self.current_group

    # ── UI ──────────────────────────────────────────────────────────────
    def _build(self):
        style = ttk.Style(self)
        style.configure("Primary.TButton", font=("", 10, "bold"), padding=(10, 4))
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="游戏根目录：").pack(side="left")
        self.path_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.path_var).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(top, text="浏览", command=self._browse).pack(side="left", padx=2)
        ttk.Button(top, text="自动检测", command=self._detect).pack(side="left", padx=2)
        ttk.Button(top, text="只读加载", command=self._load_from_entry).pack(side="left", padx=2)

        # One visible version block for the complete backend.  The game
        # normally loads the infantry backend through the hook embedded in
        # payload/backend/service.py; this block makes the installed and
        # bundled halves of that unified backend explicit.
        self.unified_box = ttk.LabelFrame(
            self, text="统一后端（普通启动自动加载步兵后端）", padding=(10, 4))
        self.unified_box.pack(fill="x", padx=10, pady=(0, 2))
        unified_row = ttk.Frame(self.unified_box)
        unified_row.pack(fill="x")
        self.unified_installed_var = tk.StringVar(value="已安装后端版本：读取中…")
        self.unified_bundled_var = tk.StringVar(value="插件内置后端版本：读取中…")
        self._unified_installed_label = ttk.Label(
            unified_row, textvariable=self.unified_installed_var, font=("", 10, "bold"))
        self._unified_installed_label.pack(side="left")
        ttk.Button(unified_row, text="启动游戏", command=self._launch_unified_game
                   ).pack(side="right", padx=2)
        ttk.Button(unified_row, text="安装 / 更新后端…", style="Primary.TButton",
                   command=self._install).pack(side="right", padx=2)
        self._unified_bundled_label = ttk.Label(
            self.unified_box, textvariable=self.unified_bundled_var, font=("", 10, "bold"))
        self._unified_bundled_label.pack(anchor="w", pady=(2, 0))
        self.wop_status_var = tk.StringVar(value="WOP 补丁：读取中…")
        self._wop_label = ttk.Label(self.unified_box, textvariable=self.wop_status_var)
        self._wop_label.pack(anchor="w")

        # 顶部操作栏：高频动作固定在顶部，低频动作进菜单。
        self.dirty_var = tk.StringVar(value="✓ 已保存")
        actions = ttk.Frame(self, padding=(10, 3))
        actions.pack(fill="x")
        self.dirty_label = ttk.Label(actions, textvariable=self.dirty_var, width=9,
                                     foreground="#777777")
        self.dirty_label.pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="保存配置", style="Primary.TButton",
                   command=self._save).pack(side="left", padx=2)
        self.check_btn = ttk.Button(actions, text="检查配置…", command=self._open_config_check)
        self.check_btn.pack(side="left", padx=2)

        self.presets_menu = tk.Menu(self, tearoff=False)
        self.presets_menu.add_command(label="载具预设：保存…", command=self._save_veh_preset)
        self.presets_menu.add_command(label="载具预设：加载…", command=self._load_veh_preset)
        self.presets_menu.add_separator()
        self.presets_menu.add_command(label="对局预设：保存…", command=self._save_match_preset)
        self.presets_menu.add_command(label="对局预设：加载…", command=self._load_match_preset)
        self.presets_menu.add_separator()
        self.presets_menu.add_command(label="恢复默认…", command=self._reset)
        ttk.Menubutton(actions, text="预设", menu=self.presets_menu).pack(side="left", padx=2)

        self.tools_menu = tk.Menu(self, tearoff=False)
        self.tools_menu.add_command(label="检查配置…", command=self._open_config_check)
        self.tools_menu.add_command(label="AI巡航高度…", command=self._open_ai_cruise_altitudes)
        self.tools_menu.add_command(label="优化存档…", command=self._open_save_optimizer)
        ttk.Menubutton(actions, text="工具", menu=self.tools_menu).pack(side="left", padx=2)

        self.maintenance_menu = tk.Menu(self, tearoff=False)
        self.maintenance_menu.add_command(label="安装 / 更新后端…", command=self._install)
        self.maintenance_menu.add_command(label="从备份清单回滚…", command=self._restore_backend)
        self.maintenance_menu.add_separator()
        self.maintenance_menu.add_command(label="只读加载", command=self._load_from_entry)
        ttk.Menubutton(actions, text="维护", menu=self.maintenance_menu).pack(side="left", padx=2)

        self.help_menu = tk.Menu(self, tearoff=False)
        self.help_menu.add_command(label="安装教程…", command=self._open_install_guide)
        self.help_menu.add_command(label="关于…", command=self._open_about)
        ttk.Menubutton(actions, text="帮助", menu=self.help_menu).pack(side="left", padx=2)

        self.tab_label = ttk.Label(actions, text="当前页签：陆战 · 街机")
        self.tab_label.pack(side="right")

        self.status_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.status_var, padding=(12, 0)).pack(fill="x")
        self.patch_var = tk.StringVar(value="补丁状态：请选择游戏根目录")
        self._patch_label = ttk.Label(self, textvariable=self.patch_var, padding=(12, 0))
        self._patch_label.pack(fill="x")
        self.compat_hint_var = tk.StringVar(value="")
        self._compat_hint = ttk.Label(self, textvariable=self.compat_hint_var, padding=(12, 0),
                                      foreground="#a05000", wraplength=980, justify="left")
        self._compat_hint.pack(fill="x")
        priority_frame = ttk.Frame(self)
        priority_frame.pack(fill="x", padx=12, pady=(0, 4))
        self.compat_priority_check = ttk.Checkbutton(
            priority_frame,
            text="陆战 / 空战载具选择比例优先于 AI 增强包（不影响海战）",
            variable=self.compat_priority_var,
            command=self._on_compat_priority_changed,
            state="disabled")
        self.compat_priority_check.pack(side="left")
        saved = ttk.Label(priority_frame, text="—", width=6, anchor="e", foreground="#777777")
        saved.pack(side="left", padx=(8, 0))
        self.saved_labels[("compat",)] = saved

        self.map_buttons: dict = {}
        self.map_counts: dict = {}
        self.nuke_vars: dict = {}
        self.nuke_modes_vars: dict = {}
        self.air_mode_vars: dict = {}
        self.naval_air_controls = {}
        self.group_book = ttk.Notebook(self)
        self.group_book.pack(fill="both", expand=True, padx=10, pady=6)
        for group, meta in GROUPS.items():
            group_frame = ttk.Frame(self.group_book, padding=6)
            self.group_book.add(group_frame, text=meta["label"])
            mode_book = ttk.Notebook(group_frame)
            mode_book.pack(fill="both", expand=True)
            self.mode_books[group] = mode_book
            for mode, mode_label in MODES:
                mode_frame = ttk.Frame(mode_book, padding=6)
                self.mode_frames[(mode, group)] = mode_frame
                mode_book.add(mode_frame, text=mode_label)
                self._build_sync_bar(mode_frame, mode, group)
                self._build_map_bar(mode_frame, mode, group)
                if group == "army" and mode == "realistic":
                    self._build_respawn_bar(mode_frame)
                if group == "aviation":
                    self._build_nuclear_bar(mode_frame, mode)
                if group == "fleet":
                    self._build_naval_air_bar(mode_frame, mode)
                    ttk.Label(mode_frame, foreground="#1a5379", wraplength=990,
                              text="舰艇权重与 BR 独立于兼容优先开关。启用舰艇列表后按单舰权重抽取；仅用飞机时不选舰艇。权重可按回车确认。"
                              ).pack(fill="x")
                for side, side_label in SIDES:
                    self._build_side_box(mode_frame, mode, group, side, side_label, meta)
        infantry_frame = ttk.Frame(self.group_book, padding=14)
        self.group_book.add(infantry_frame, text="步兵")
        self._build_infantry_tab(infantry_frame)
        self.group_book.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        for book in self.mode_books.values():
            book.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        log_frame = ttk.LabelFrame(self, text="操作记录", padding=(10, 4))
        log_frame.pack(fill="x", padx=10, pady=(4, 8))
        self.log_var = tk.StringVar(value="就绪。修改配置后请点顶部的「保存配置」写入游戏。")
        ttk.Label(log_frame, textvariable=self.log_var, foreground="#666666",
                  wraplength=1180, justify="left").pack(fill="x")

    def _build_naval_air_bar(self, parent, mode):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 4))
        enabled, limit = tk.BooleanVar(), tk.StringVar()
        buttons, starts = {}, {}
        self.naval_air_controls[mode] = enabled, limit, buttons, starts

        def change(_event=None):
            keys = tuple(NAVAL_START_MODES)
            self.data[mode]["fleet"]["navalAir"].update(
                enabled=enabled.get(),
                startMode={side: keys[combo.current()] for side, combo in starts.items()})
            self._set_dirty()
            self._request_saved_indicators()

        def edit_limit(*_):
            entry = self.data[mode]["fleet"]["navalAir"]
            try:
                value = parse_naval_limit(limit.get(), mode)
            except ValueError:
                # Allow a transient blank while replacing the number, but never save it.
                cap.state(["invalid"])
                self._paint_saved(saved, False)
            else:
                cap.state(["!invalid"])
                self._request_saved_indicators()
                if entry["maxPerTeam"] == value:
                    return
                entry["maxPerTeam"] = value
            self._set_dirty()

        ttk.Checkbutton(bar, text="启用 AI 海战航空兵", variable=enabled, command=change).pack(side="left")
        ttk.Label(bar, text=f"每队同时在空上限（1–{NAVAL_AIR_LIMIT}）").pack(side="left", padx=(12, 4))
        cap = ttk.Spinbox(bar, from_=1, to=NAVAL_AIR_LIMIT, textvariable=limit, width=4)
        cap.pack(side="left")
        for side, label in SIDES:
            ttk.Label(bar, text=f"{label}首发").pack(side="left", padx=(12, 4))
            starts[side] = ttk.Combobox(bar, values=tuple(NAVAL_START_MODES.values()),
                                       width=9, state="readonly")
            starts[side].pack(side="left")
            starts[side].bind("<<ComboboxSelected>>", change)
            buttons[side] = ttk.Button(bar, command=lambda s=side: self._choose_naval_air(mode, s))
            buttons[side].pack(side="left", padx=(4, 0))
        if mode in ("arcade", "realistic"):
            ttk.Button(bar, text="无间断 EC 设置…",
                       command=lambda m=mode: self._open_ec_settings(m)
                       ).pack(side="left", padx=(12, 0))
        ttk.Label(parent, foreground="#555555", anchor="w", wraplength=990,
                  text="机型留空自动选择，受国家和 BR 限制。飞机优先：按上限首发，之后可返舰。仅用飞机：该队 AI 不编入舰艇、忽略上限，无合法机型时无法创建战局。"
                  ).pack(fill="x", pady=(0, 3))
        saved = ttk.Label(bar, width=6, anchor="e")
        saved.pack(side="right")
        self.saved_labels["navalAir", mode] = saved
        self._show_naval_air(mode, self.data[mode]["fleet"])
        limit.trace_add("write", edit_limit)

    def _show_naval_air(self, mode, section):
        entry = clean_naval_air(section.get("navalAir"))
        enabled, limit, buttons, starts = self.naval_air_controls[mode]
        enabled.set(entry["enabled"])
        limit.set(str(entry["maxPerTeam"]))
        for side, label in SIDES:
            starts[side].set(NAVAL_START_MODES[entry["startMode"][side]])
            count = len(entry[side])
            summary = f"{count} 种" if count else "自动"
            buttons[side].configure(text=f"{label}机型：{summary}…")

    def _choose_naval_air(self, mode, side):
        try:
            index = self.unit_index()
        except ValueError as exc:
            messagebox.showerror("无法打开机型列表", str(exc), parent=self)
            return
        section = self.data[mode]["fleet"]
        entry = section["navalAir"]
        dialog = NavalAirPicker(self, index, mode, side, entry[side])
        self.wait_window(dialog)
        if dialog.result is not None and entry[side] != dialog.result:
            entry[side] = dialog.result
            self._show_naval_air(mode, section)
            self._set_dirty()
            self._request_saved_indicators()

    def _build_respawn_bar(self, mode_frame):
        bar = ttk.Frame(mode_frame)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Button(bar, text="重生点设置…", command=self._open_respawn_settings).pack(side="left")
        ttk.Label(bar, text="仅陆战历史生效", foreground="#777777").pack(side="left", padx=8)

    def _build_infantry_tab(self, frame):
        ttk.Label(frame, text="步兵模式", font=("", 14, "bold")).pack(anchor="w")
        ttk.Label(
            frame,
            text="步兵后端已并入标准后端安装/启动流程，普通启动会自动加载。\n"
                 "场景、出生点和 AI 队列配置在下面的入口。",
            foreground="#666666", justify="left").pack(anchor="w", pady=(4, 12))
        box = ttk.LabelFrame(frame, text="步兵模式设置", padding=12)
        box.pack(fill="x", anchor="n")
        ttk.Button(box, text="打开步兵模式设置…",
                   command=self._open_infantry_settings).pack(side="left")
        ttk.Button(box, text="检查配置…",
                   command=self._open_config_check).pack(side="left", padx=8)

    def _build_side_box(self, mode_frame, mode, group, side, side_label, meta):
        box = ttk.LabelFrame(mode_frame, text=side_label, padding=8)
        box.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        fleet = group == "fleet"
        rows = len(meta["kinds"])
        if fleet:
            weights = ttk.Frame(box)
            weights.grid(row=0, column=0, columnspan=5, sticky="ew")
            weights.columnconfigure((1, 5), weight=1)
            rows = 1
        for index, (kind, kind_label) in enumerate(meta["kinds"]):
            host = weights if fleet else box
            row, col = (index % 5, (index // 5) * 4) if fleet else (index, 0)
            ttk.Label(host, text=kind_label, width=9 if fleet else 8).grid(row=row, column=col, sticky="w", pady=3)
            var = tk.DoubleVar(value=self.data[mode][group][side][kind])
            self.vars[(mode, group, side, kind)] = var
            ttk.Scale(host, from_=0, to=100, variable=var, length=60 if fleet else 150,
                      command=lambda _v, m=mode, g=group, s=side: self._update_total(m, g, s)
                      ).grid(row=row, column=col+1, padx=4, sticky="ew" if fleet else "")
            entry_var = tk.StringVar(value=f"{var.get():.1f}")
            entry = ttk.Entry(host, textvariable=entry_var, width=6, justify="right")
            entry.grid(row=row, column=col+2, padx=(4, 2))
            entry.bind("<Return>",
                       lambda _e, m=mode, g=group, s=side, k=kind: self._confirm_weight(m, g, s, k))
            if not fleet:
                ttk.Button(box, text="确认", width=4,
                           command=lambda m=mode, g=group, s=side, k=kind:
                           self._confirm_weight(m, g, s, k)
                           ).grid(row=row, column=3, padx=(0, 2))
            self.weight_entry_vars[(mode, group, side, kind)] = entry_var
            saved = ttk.Label(host, text="—", width=6, anchor="e", foreground="#777777")
            saved.grid(row=row, column=col+3 if fleet else 4, padx=(2, 6 if fleet else 0))
            self.saved_labels[("weight", mode, group, side, kind)] = saved
            var.trace_add(
                "write",
                lambda *_a, m=mode, g=group, s=side, k=kind: self._on_weight_change(m, g, s, k))
        total_row = rows
        total = ttk.Label(box, text="合计 0%")
        total.grid(row=total_row, column=0, columnspan=3, sticky="e", pady=(8, 0))
        self.totals[(mode, group, side)] = total
        normalise_button = ttk.Button(
            box, text="归一化", width=7,
            command=lambda m=mode, g=group, s=side: self._normalise_side(m, g, s))
        normalise_button.grid(row=total_row, column=3, sticky="e", pady=(8, 0))
        fallback_label = ttk.Label(box, text="兜底", width=8)
        fallback_label.grid(
            row=rows + 1, column=0, sticky="w", pady=(8, 0))
        fallback_var = tk.StringVar(value=self._fallback_display(mode, group, side))
        self.fallback_vars[(mode, group, side)] = fallback_var
        fallback_box = ttk.Combobox(box, textvariable=fallback_var, state="readonly", width=24 if fleet else 16,
                                    values=[label for label, _ in self._fallback_choices(group)])
        fallback_box.grid(row=rows + 1, column=1, columnspan=3,
                          sticky="w", padx=6, pady=(8, 0))
        fallback_box.bind("<<ComboboxSelected>>",
                          lambda _e: self._request_saved_indicators())
        fallback_saved = ttk.Label(box, text="—", width=6, anchor="e", foreground="#777777")
        fallback_saved.grid(row=rows + 1, column=4)
        self.saved_labels[("fallback", mode, group, side)] = fallback_saved
        br_row = rows + 2
        ttk.Label(box, text="BR 范围", width=8).grid(row=br_row, column=0, sticky="w", pady=(8, 0))
        br_frame = ttk.Frame(box)
        br_frame.grid(row=br_row, column=1, columnspan=3, sticky="w", padx=6, pady=(8, 0))
        br_min_var = tk.StringVar(value=self._br_display(mode, group, side, "min"))
        br_max_var = tk.StringVar(value=self._br_display(mode, group, side, "max"))
        self.br_vars[(mode, group, side)] = (br_min_var, br_max_var)
        ttk.Entry(br_frame, textvariable=br_min_var, width=6).pack(side="left")
        ttk.Label(br_frame, text="–").pack(side="left", padx=3)
        ttk.Entry(br_frame, textvariable=br_max_var, width=6).pack(side="left")
        ttk.Label(br_frame, text="（留空=跟随本局）").pack(side="left", padx=6)
        br_min_var.trace_add("write", lambda *_a: self._request_saved_indicators())
        br_max_var.trace_add("write", lambda *_a: self._request_saved_indicators())
        saved = ttk.Label(box, text="—", width=6, anchor="e", foreground="#777777")
        saved.grid(row=br_row, column=4)
        self.saved_labels[("br", mode, group, side)] = saved
        pick_row = rows + 3
        pick_frame = ttk.Frame(box)
        pick_frame.grid(row=pick_row, column=0, columnspan=4, sticky="w", padx=6, pady=(8, 0))
        pick_saved = ttk.Label(box, text="—", width=6, anchor="e", foreground="#777777")
        pick_saved.grid(row=pick_row, column=4)
        self.saved_labels[("picks", mode, group, side)] = pick_saved
        pick_button = tk.Button(pick_frame, text=self._picks_label(mode, group, side),
                                command=lambda m=mode, g=group, s=side: self._open_vehicle_editor(m, g, s),
                                anchor="w", relief="groove", padx=6)
        pick_button.pack(side="left")
        self.pick_buttons[(mode, group, side)] = pick_button
        enable_var = tk.BooleanVar(
            value=bool(self.data[mode][group].get("vehiclePicks", {})
                       .get(side, {}).get("enabled")))
        self.pick_enable_vars[(mode, group, side)] = enable_var
        ttk.Checkbutton(pick_frame, text="启用此载具列表", variable=enable_var,
                        command=lambda m=mode, g=group, s=side:
                        self._toggle_pick_enabled(m, g, s)
                        ).pack(side="left", padx=(8, 0))
        if mode == "custom":
            ignore_var = tk.BooleanVar(
                value=bool(self.data[mode][group].get("vehiclePicks", {})
                           .get(side, {}).get("ignoreRoomCountries")))
            self.ignore_country_vars[(mode, group, side)] = ignore_var
            ttk.Checkbutton(pick_frame, text="忽略房间国家（AI）" if fleet else "忽略房间国家限制（仅 AI）", variable=ignore_var,
                            command=lambda m=mode, g=group, s=side:
                            self._toggle_ignore_countries(m, g, s)
                            ).pack(side="left", padx=(8, 0))
        if fleet:
            override_note = ttk.Label(
                box, justify="left", wraplength=410, foreground="#1a5379",
                text="本队目标队列已启用：AI 目标由队列生成，舰艇权重、舰种兜底和随机首发被覆盖；每个 bot 的队列包含全部目标载具。飞机目标仍需启用上方海战航空兵。")
            override_note.grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 4))
            override_note.grid_remove()
            self.fleet_override_notes[(mode, side)] = override_note
            self.fleet_weight_widgets[(mode, side)] = [
                weights, total, normalise_button, fallback_label, fallback_box,
                fallback_saved, pick_frame, pick_saved]
            presence_row = rows + 4
            ttk.Label(box, text="目标队列", width=8).grid(
                row=presence_row, column=0, sticky="w", pady=(8, 0))
            presence_frame = ttk.Frame(box)
            presence_frame.grid(row=presence_row, column=1, columnspan=3,
                                sticky="w", padx=6, pady=(8, 0))
            self.presence_buttons[(mode, side)] = ttk.Button(
                presence_frame, text="目标在场队列…",
                command=lambda m=mode, s=side: self._open_presence_queue(m, s))
            self.presence_buttons[(mode, side)].pack(side="left")
            ttk.Label(presence_frame, foreground="#666666",
                      text="每 bot 含全部目标；配额用完后兜底或暂不重生").pack(side="left", padx=6)
            saved = ttk.Label(box, text="—", width=6, anchor="e", foreground="#777777")
            saved.grid(row=presence_row, column=4)
            self.saved_labels[("presence", mode, "fleet", side)] = saved
        if mode in ("realistic", "custom") and group == "army":
            air_row = len(meta["kinds"]) + 4
            ttk.Label(box, text="空军出勤", width=8).grid(
                row=air_row, column=0, sticky="w", pady=(8, 0))
            air_frame = ttk.Frame(box)
            air_frame.grid(row=air_row, column=1, columnspan=3, sticky="w", padx=6, pady=(8, 0))
            saved = ttk.Label(box, text="—", width=6, anchor="e", foreground="#777777")
            saved.grid(row=air_row, column=4)
            self.saved_labels[("air", mode, group, side)] = saved
            ttk.Label(air_frame, text="起机%").pack(side="left")
            chance_var = tk.StringVar(value=self._air_display(mode, group, side, "chance"))
            self.air_chance_vars[(mode, group, side)] = chance_var
            chance_var.trace_add("write", lambda *_a: self._request_saved_indicators())
            ttk.Entry(air_frame, textvariable=chance_var, width=5).pack(side="left", padx=(0, 8))
            ttk.Label(air_frame, text="跳机%").pack(side="left")
            transition_var = tk.StringVar(value=self._air_display(mode, group, side, "transition"))
            self.air_transition_vars[(mode, group, side)] = transition_var
            transition_var.trace_add("write", lambda *_a: self._request_saved_indicators())
            ttk.Entry(air_frame, textvariable=transition_var, width=5).pack(side="left", padx=(0, 8))
            ignore_var = tk.BooleanVar(
                value=bool(self.data[mode][group].get("airSortie", {})
                           .get(side, {}).get("ignoreReserve")))
            self.air_ignore_vars[(mode, group, side)] = ignore_var
            self._indicator_check(air_frame, "保底时也优先出机", ignore_var)

            strict_var = tk.BooleanVar(
                value=bool(self.data[mode][group].get("airSortie", {})
                           .get(side, {}).get("strict")))
            self.air_strict_vars[(mode, group, side)] = strict_var
            self._indicator_check(air_frame, "严格模式（起机率0=完全禁飞）", strict_var,
                                  padx=(8, 0))

    # ── 街机/历史/自定义比赛同步 ──────────────────────────────────────
    @staticmethod
    def _sync_source(mode: str) -> str:
        # 自定义比赛从历史复制；街机从历史复制；历史从街机复制。
        return "realistic" if mode in ("arcade", "custom") else "arcade"

    def _build_sync_bar(self, mode_frame, mode, group):
        modes = dict(MODES)
        bar = ttk.Frame(mode_frame)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Label(bar, text=f"当前：{modes[mode]}（{GROUPS[group]['label']}）",
                  foreground="#555555").pack(side="left")
        for source, _label in MODES:
            if source == mode:
                continue
            ttk.Button(bar, text=f"从{modes[source]}同步配置…",
                       command=lambda m=mode, g=group, s=source:
                       self._sync_from_other_mode(m, g, s)
                       ).pack(side="right")
        if mode == "custom":
            ttk.Button(bar, text="从历史同步全部配置…",
                       command=self._sync_custom_all_from_realistic
                       ).pack(side="right", padx=(0, 4))

    def _snapshot_editor(self):
        """Include uncommitted weights, BR and fallback before copying or exporting."""
        self._commit_weight_entries()
        try:
            self.data = normalise_config(self._collect())
        except ValueError as exc:
            messagebox.showerror("配置无效", str(exc), parent=self)
            return False
        return True

    def _sync_custom_all_from_realistic(self) -> None:
        """Copy every custom-battle group from the historical mode."""
        if not messagebox.askyesno(
                "同步全部自定义比赛配置",
                "用「历史」的陆战、空战、海战全部配置覆盖「自定义比赛」？\n\n"
                "会复制：权重、兜底类别、BR 范围、载具列表（含启用状态）、海战航空兵。\n"
                "同步后记得点「保存配置」写入游戏。"):
            return
        if not self._snapshot_editor():
            return
        for group in GROUPS:
            src = self.data["realistic"][group]
            dst = self.data["custom"][group]
            for side, _ in SIDES:
                dst[side] = copy.deepcopy(src[side])
            dst["fallback"] = copy.deepcopy(src["fallback"])
            dst["brRange"] = copy.deepcopy(src["brRange"])
            dst["vehiclePicks"] = copy.deepcopy(src["vehiclePicks"])
            if group == "fleet":
                dst["navalAir"] = clean_naval_air(src.get("navalAir"))
                dst["presence"] = clean_fleet_presence(src.get("presence"))
                dst["ecSpawnPoints"] = clean_ec_spawn_points(src.get("ecSpawnPoints"))
                dst["ecPresence"] = clean_fleet_presence(src.get("ecPresence"))
        self._apply(self.data)
        self._set_dirty()
        self.status_var.set("已从「历史」同步全部配置到「自定义比赛」——记得点「保存配置」写入游戏")

    def _sync_from_other_mode(self, mode, group, source=None):
        """用同兵种另一模式的配置覆盖当前模式（权重/兜底/BR/载具列表）。"""
        source = source or self._sync_source(mode)
        if source == mode or source not in dict(MODES):
            raise ValueError("同步来源模式无效。")
        modes = dict(MODES)
        group_label = GROUPS[group]["label"]
        if not messagebox.askyesno(
                "同步配置",
                f"用「{group_label} · {modes[source]}」的配置覆盖当前「{group_label} · {modes[mode]}」？\n\n"
                "会复制：权重、兜底类别、BR 范围、载具列表（含启用状态）。\n"
                "海战航空兵参与同步；陆战历史的空军出勤设置不参与同步。\n\n"
                "同步后记得点「保存配置」写入游戏。"):
            return
        if not self._snapshot_editor():
            return
        for side, _ in SIDES:
            self.data[mode][group][side] = copy.deepcopy(self.data[source][group][side])
        self.data[mode][group]["fallback"] = copy.deepcopy(self.data[source][group]["fallback"])
        self.data[mode][group]["brRange"] = copy.deepcopy(self.data[source][group]["brRange"])
        self.data[mode][group]["vehiclePicks"] = copy.deepcopy(
            self.data[source][group]["vehiclePicks"])
        if group == "fleet":
            self.data[mode][group]["navalAir"] = clean_naval_air(self.data[source][group].get("navalAir"))
            self.data[mode][group]["presence"] = clean_fleet_presence(
                self.data[source][group].get("presence"))
            self.data[mode][group]["ecSpawnPoints"] = clean_ec_spawn_points(
                self.data[source][group].get("ecSpawnPoints"))
            self.data[mode][group]["ecPresence"] = clean_fleet_presence(
                self.data[source][group].get("ecPresence"))
        self._apply(self.data)
        self._set_dirty()
        self.status_var.set(
            f"已从「{group_label} · {modes[source]}」同步到「{group_label} · {modes[mode]}」"
            "——记得点「保存配置」写入游戏")

    # ── 显示辅助 ─────────────────────────────────────────────────────────
    @staticmethod
    def _fallback_choices(group):
        meta = GROUPS[group]
        if group == "fleet":
            return ([("自动（向低 BR 扩展）", FALLBACK_AUTO), ("严格（不扩展）", FALLBACK_NONE)] +
                    [(f"指定：{label}", kind) for kind, label in meta["kinds"]])
        return ([("自动（推荐）", FALLBACK_AUTO), ("无兜底（严格）", FALLBACK_NONE)] +
                [(label, kind) for kind, label in meta["kinds"]])

    def _fallback_display(self, mode, group, side):
        key = self.data.get(mode, {}).get(group, {}).get("fallback", {}).get(side, FALLBACK_AUTO)
        for label, kind in self._fallback_choices(group):
            if kind == key:
                return label
        return self._fallback_choices(group)[0][0]

    def _fallback_key(self, mode, group, side):
        display = self.fallback_vars[(mode, group, side)].get()
        for label, kind in self._fallback_choices(group):
            if label == display:
                return kind
        return FALLBACK_AUTO

    def _br_display(self, mode, group, side, key):
        limits = self.data.get(mode, {}).get(group, {}).get("brRange", {}).get(side, {})
        value = limits.get(key)
        return "" if value is None else str(value)

    def _air_display(self, mode, group, side, key):
        entry = self.data.get(mode, {}).get(group, {}).get("airSortie", {}).get(side, {})
        value = entry.get(key)
        return "" if value is None else str(value)

    def _picks_label(self, mode, group, side):
        picks = self.data.get(mode, {}).get(group, {}).get("vehiclePicks", {}).get(side, {})
        units = picks.get("units", {})
        enabled = picks.get("enabled") and bool(units)
        if group == "fleet":
            suffix = "，未启用" if units and not enabled else ""
            return f"舰艇列表…（{len(units)} 艘{suffix}）"
        if enabled:
            return f"载具列表…（已启用，{len(units)} 辆）"
        if units:
            return f"载具列表…（{len(units)} 辆，⚠ 未启用，不会生效）"
        return f"载具列表…（0 辆）"

    def _update_picks_button(self, mode, group, side):
        picks = self.data.get(mode, {}).get(group, {}).get("vehiclePicks", {}).get(side, {})
        units = picks.get("units", {})
        warning = bool(units) and not picks.get("enabled")
        button = self.pick_buttons[(mode, group, side)]
        button.configure(text=self._picks_label(mode, group, side),
                         fg="#b00020" if warning else "black")
        enable_var = self.pick_enable_vars.get((mode, group, side))
        if enable_var is not None:
            enable_var.set(bool(picks.get("enabled")))
        ignore_var = self.ignore_country_vars.get((mode, group, side))
        if ignore_var is not None:
            ignore_var.set(bool(picks.get("ignoreRoomCountries")))
        if hasattr(self, "saved_labels"):
            self._request_saved_indicators()

    def _toggle_ignore_countries(self, mode, group, side):
        picks = self.data[mode][group].setdefault("vehiclePicks", {}).setdefault(
            side, {"enabled": False, "units": {}, "ignoreRoomCountries": False})
        picks["ignoreRoomCountries"] = bool(self.ignore_country_vars[(mode, group, side)].get())
        self._set_dirty()
        self._request_saved_indicators()
        self.status_var.set("已修改房间国家限制策略（仅影响自定义比赛 AI）——点「保存配置」写入游戏")

    def _toggle_pick_enabled(self, mode, group, side):
        picks = self.data[mode][group].setdefault("vehiclePicks", {}).setdefault(
            side, {"enabled": False, "units": {}})
        picks["enabled"] = bool(self.pick_enable_vars[(mode, group, side)].get())
        self._update_picks_button(mode, group, side)
        self._set_dirty()
        self._request_saved_indicators()
        if picks["enabled"] and not picks.get("units"):
            self.status_var.set("已启用载具列表，但列表为空——请点「载具列表…」添加单位后再保存")
        else:
            self.status_var.set("载具列表启用状态已修改（未保存）——点「保存配置」写入游戏")
        self._refresh_compat_hint()

    def _on_weight_change(self, mode, group, side, kind):
        var = self.vars[(mode, group, side, kind)]
        entry = self.weight_entry_vars.get((mode, group, side, kind))
        if entry is not None:
            entry.set(f"{var.get():.1f}")
        self._update_total(mode, group, side)
        if not self._applying:
            self._set_dirty()
            self._request_saved_indicators()

    def _update_total(self, mode, group, side):
        total = sum(self.vars[(mode, group, side, k)].get() for k, _ in GROUPS[group]["kinds"])
        label = self.totals[(mode, group, side)]
        label.configure(text=f"合计 {total:.1f}%",
                        foreground="#b00020" if abs(total - 100.0) > 0.2 else "")

    def _parse_weight_entry(self, text, current):
        text = str(text or "").strip().replace("%", "")
        try:
            value = float(text)
        except ValueError:
            return None
        if not (value >= 0 and value == value and value < 1e6):
            return None
        return value

    def _confirm_weight(self, mode, group, side, kind):
        entry = self.weight_entry_vars[(mode, group, side, kind)]
        current = self.vars[(mode, group, side, kind)].get()
        value = self._parse_weight_entry(entry.get(), current)
        if value is None:
            entry.set(f"{current:.1f}")
            self.status_var.set("权重输入无效：请输入 ≥0 的数字")
            return
        self._applying = True
        try:
            self.vars[(mode, group, side, kind)].set(value)
            self._normalise_side(mode, group, side, announce=False)
        finally:
            self._applying = False
        self._set_dirty()
        self._request_saved_indicators()
        self.status_var.set("已输入并归一化到合计 100%（未保存）——点「保存配置」写入游戏")

    def _normalise_side(self, mode, group, side, announce=True):
        kinds = [kind for kind, _ in GROUPS[group]["kinds"]]
        total = sum(max(0.0, float(self.vars[(mode, group, side, k)].get())) for k in kinds)
        if total <= 0:
            self.status_var.set("不能全部为 0：请至少给一个类别分配权重")
            return
        self._applying = True
        try:
            for kind in kinds:
                value = max(0.0, float(self.vars[(mode, group, side, kind)].get()))
                self.vars[(mode, group, side, kind)].set(round(value * 100.0 / total, 1))
        finally:
            self._applying = False
        self._update_total(mode, group, side)
        if announce:
            self._set_dirty()
            self._request_saved_indicators()
            self.status_var.set("已归一化到合计 100%（未保存）——点「保存配置」写入游戏")

    def _on_tab_changed(self, _event=None):
        try:
            index = self.group_book.index(self.group_book.select())
        except tk.TclError:
            return
        if index >= len(GROUPS):
            self.current_group = "infantry"
            self.tab_label.configure(text="当前页签：步兵")
            return
        group = list(GROUPS)[index]
        book = self.mode_books.get(group)
        if book is None:
            return
        try:
            mindex = book.index(book.select())
        except tk.TclError:
            mindex = 0
        self.current_group = group
        self.current_mode = MODES[mindex][0]
        label = f"当前页签：{GROUPS[group]['label']} · {dict(MODES)[self.current_mode]}"
        self.tab_label.configure(text=label)

    def _mode_id(self, mode, group):
        """(街机/历史, 兵种) -> 游戏模式 id。"""
        if mode == "custom":
            mode = "realistic"
        for meta in maps_view.MODE_IDS:
            if meta["group"] == group and meta["difficulty"] == mode:
                return meta["id"]
        return None

    def _build_map_bar(self, mode_frame, mode, group):
        """模式顶部栏：自定义模式不控制地图，只开放分数上限。"""
        bar = ttk.Frame(mode_frame)
        bar.pack(fill="x", pady=(0, 4))
        if mode == "custom":
            ttk.Label(bar, text="自定义模式的地图 / 环境 / 持续时间由房间原生设置控制。").pack(side="left")
            ttk.Button(bar, text="分数上限…",
                       command=lambda: self._open_score_limit_editor(self._mode_id(mode, group))).pack(side="left", padx=6)
            return
        ttk.Label(bar, text="该模式允许出现的地图（在「战局设置」里一并调整任务参数）：").pack(side="left")
        button = ttk.Button(bar, text="战局设置…",
                            command=lambda m=mode, g=group: self._open_map_editor(m, g))
        button.pack(side="left", padx=4)
        self.map_buttons[(mode, group)] = button
        count = ttk.Label(bar, text="", foreground="#666666")
        count.pack(side="left", padx=4)
        self.map_counts[(mode, group)] = count
        self._update_map_button(mode, group)

    def _build_nuclear_bar(self, mode_frame, mode):
        """空战页签的核战兼容开关（默认关；只放行 nt_ 核弹载机）。"""
        entry = self.data.get(mode, {}).get("aviation", {})
        bar = ttk.Frame(mode_frame)
        bar.pack(fill="x", pady=(0, 4))
        var = tk.BooleanVar(value=bool(entry.get("allowNuclearCarriers")))
        self.nuke_vars[mode] = var
        tk.Checkbutton(bar, text="允许 AI 使用核弹载机（默认关，仅核战模式建议开启）",
                       variable=var, fg="#b00020", activeforeground="#b00020",
                       command=self._request_saved_indicators).pack(side="left")
        ttk.Label(bar, text="限定模式 id（逗号分隔，空=全部）：").pack(side="left", padx=(10, 0))
        modes_var = tk.StringVar(value=", ".join(entry.get("nuclearCarrierModes") or []))
        self.nuke_modes_vars[mode] = modes_var
        modes_var.trace_add("write", lambda *_a: self._request_saved_indicators())
        ttk.Entry(bar, textvariable=modes_var, width=24).pack(side="left", padx=(0, 8))
        ttk.Label(bar, text="额外空战模式 id（逗号分隔）：").pack(side="left")
        air_var = tk.StringVar(value=", ".join(entry.get("airModeIds") or []))
        self.air_mode_vars[mode] = air_var
        air_var.trace_add("write", lambda *_a: self._request_saved_indicators())
        ttk.Entry(bar, textvariable=air_var, width=24).pack(side="left")
        saved = ttk.Label(bar, text="—", width=6, anchor="e", foreground="#777777")
        saved.pack(side="right", padx=(8, 0))
        self.saved_labels[("nuclear", mode)] = saved

    @staticmethod
    def _parse_mode_ids(text):
        return _clean_mode_ids(str(text or ""))

    def _update_map_button(self, mode=None, group=None):
        pairs = [(mode, group)] if mode is not None else list(self.map_buttons)
        for m, g in pairs:
            button = self.map_buttons.get((m, g))
            if button is None:
                continue
            mode_id = self._mode_id(m, g)
            chosen = self.map_choice.get(mode_id)
            count = self.map_counts.get((m, g))
            if chosen is None:
                button.configure(text="选择地图…")
                if count is not None:
                    count.configure(text="（未设置：游戏默认全部允许）")
            else:
                button.configure(text=f"选择地图…（已选 {len(chosen)} 张）")
                if count is not None:
                    count.configure(text="")

    def _build_about_menu(self):
        menubar = tk.Menu(self)
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="安装教程…", command=self._open_install_guide)
        help_menu.add_command(label="关于 离线战局控制台…", command=self._open_about)
        menubar.add_cascade(label="帮助", menu=help_menu)
        self.config(menu=menubar)

    def _open_about(self):
        AboutDialog(self)

    def _open_install_guide(self):
        name = "安装教程.txt"
        candidates = [Path(__file__).resolve().parent / "data" / name]
        bundled = getattr(sys, "_MEIPASS", None)
        if bundled:
            base = Path(bundled)
            candidates.extend((base / "data" / name, base / "gui" / "data" / name))
        for path in candidates:
            try:
                guide = path.read_text(encoding="utf-8-sig")
                break
            except (OSError, ValueError):
                continue
        else:
            messagebox.showerror("无法打开安装教程", f"未找到可读取的 {name}。", parent=self)
            return
        window = tk.Toplevel(self)
        window.title("安装教程")
        window.geometry("760x570")
        window.transient(self)
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame, wrap="word", padx=8, pady=8, font="TkDefaultFont")
        scroll = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.insert("1.0", guide)
        text.configure(state="disabled")
        ttk.Button(window, text="关闭", command=window.destroy).pack(pady=(0, 10))

    def _open_config_check(self):
        root = Path(self.path_var.get())
        ok, reason = validate_root(root)
        if not ok:
            messagebox.showerror("目录无效", reason)
            return
        ConfigCheckDialog(self, root)

    # ── 载具列表编辑器 ───────────────────────────────────────────────────
    def _open_vehicle_editor(self, mode, group, side):
        try:
            index = self.unit_index()
        except ValueError as exc:
            messagebox.showerror("无法打开载具列表", str(exc))
            return
        VehicleEditor(self, index, mode, group, side)

    def _update_presence_button(self, mode, side):
        button = self.presence_buttons.get((mode, side))
        if button is None:
            return
        entry = clean_fleet_presence(self.data[mode]["fleet"].get("presence"))[side]
        if not entry["queue"]:
            text = "目标在场队列（未设置）"
        else:
            total = sum(item["target"] for item in entry["queue"])
            state = "已启用" if entry["enabled"] else "未启用"
            text = f"目标队列：{len(entry['queue'])} 项 / 初始在场 {total}（{state}）"
        button.configure(text=text)
        widgets = self.fleet_weight_widgets.get((mode, side), [])
        note = self.fleet_override_notes.get((mode, side))
        if entry["enabled"]:
            for widget in widgets:
                widget.grid_remove()
            if note is not None:
                note.grid()
        else:
            for widget in widgets:
                widget.grid()
            if note is not None:
                note.grid_remove()

    def _open_presence_queue(self, mode, side):
        try:
            index = self.unit_index()
        except ValueError as exc:
            messagebox.showerror("无法打开目标队列", str(exc))
            return
        section = self.data[mode]["fleet"]
        entry = clean_fleet_presence(section.get("presence"))[side]
        dialog = PresenceQueueDialog(self, index, mode, side, entry)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        section.setdefault("presence", clean_fleet_presence())[side] = dialog.result
        self._update_presence_button(mode, side)
        self._set_dirty()
        self._request_saved_indicators()

    def _open_ec_settings(self, mode):
        if mode not in ("arcade", "realistic"):
            return
        try:
            index = self.unit_index()
        except ValueError as exc:
            messagebox.showerror("无法打开海战无间断设置", str(exc))
            return
        ECSettingsDialog(self, index, mode)

    # ── 载具预设（当前页签，v2 单段） ────────────────────────────────────
    def _save_veh_preset(self):
        mode, group = self._current_tab()
        directory = presets_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        default = f"{dict(MODES)[mode]}-{GROUPS[group]['label']}.veh.json"
        path = filedialog.asksaveasfilename(
            title=f"保存载具预设（{GROUPS[group]['label']} · {dict(MODES)[mode]}）",
            initialdir=str(directory), initialfile=default, defaultextension=".veh.json",
            filetypes=[("载具预设", "*.veh.json"), ("JSON 预设", "*.json"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            saved = save_veh_preset_scoped(path, self.data, mode, group)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("保存失败", str(exc))
            return
        self.veh_presets[mode][group] = Path(saved).name
        messagebox.showinfo("已保存", f"载具预设已写入：\n{saved}\n\n"
                                     f"（当前页签：{GROUPS[group]['label']} · {dict(MODES)[mode]}）")

    def _load_veh_preset(self):
        mode, group = self._current_tab()
        directory = presets_dir()
        path = filedialog.askopenfilename(
            title=f"加载载具预设（{GROUPS[group]['label']} · {dict(MODES)[mode]}）",
            initialdir=str(directory) if directory.is_dir() else "",
            filetypes=[("载具预设", "*.veh.json"), ("JSON 预设", "*.json"), ("所有文件", "*.*")])
        if not path:
            return
        sides = load_veh_preset_for(path, mode, group)
        if sides is None:
            messagebox.showerror("无法加载", "该预设文件里没有 "
                                 f"{GROUPS[group]['label']} · {dict(MODES)[mode]} 这一段载具列表。")
            return
        self.data[mode][group]["vehiclePicks"] = copy.deepcopy(sides)
        self.veh_presets[mode][group] = Path(path).name
        for side, _ in SIDES:
            self._update_picks_button(mode, group, side)
        messagebox.showinfo("已加载", "载具列表已应用到当前页签（记得点「保存配置」写入游戏）。")

    # ── 对局预设 ────────────────────────────────────────────────────────
    def _save_match_preset(self):
        if self._snapshot_editor():
            MatchPresetSaveDialog(self)

    def _load_match_preset(self):
        directory = presets_dir()
        path = filedialog.askopenfilename(
            title="加载对局预设",
            initialdir=str(directory) if directory.is_dir() else "",
            filetypes=[("对局预设", "*.match.json"), ("JSON 预设", "*.json"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            preset = load_match_preset(path)
        except ValueError as exc:
            messagebox.showerror("加载失败", str(exc))
            return
        base = Path(path).parent
        missing = []
        for mode, _ in MODES:
            for group in GROUPS:
                segment = preset["modes"].get(mode, {}).get(group)
                if isinstance(segment, dict):
                    for side, _ in SIDES:
                        if side in segment:
                            self.data[mode][group][side] = copy.deepcopy(segment[side])
                    if "fallback" in segment:
                        self.data[mode][group]["fallback"] = copy.deepcopy(segment["fallback"])
                    if "brRange" in segment:
                        self.data[mode][group]["brRange"] = copy.deepcopy(segment["brRange"])
                    if "airSortie" in segment:
                        self.data[mode][group]["airSortie"] = copy.deepcopy(segment["airSortie"])
                    if group == "fleet" and "navalAir" in segment:
                        self.data[mode][group]["navalAir"] = clean_naval_air(segment["navalAir"])
                    if group == "fleet" and "presence" in segment:
                        self.data[mode][group]["presence"] = clean_fleet_presence(segment["presence"])
                    if group == "fleet" and "ecSpawnPoints" in segment:
                        self.data[mode][group]["ecSpawnPoints"] = clean_ec_spawn_points(
                            segment["ecSpawnPoints"])
                    if group == "fleet" and "ecPresence" in segment:
                        self.data[mode][group]["ecPresence"] = clean_fleet_presence(
                            segment["ecPresence"])
                name = preset["vehPresets"].get(mode, {}).get(group)
                if name:
                    sides = load_veh_preset_for(base / name, mode, group)
                    if sides is None:
                        missing.append(f"{GROUPS[group]['label']} · {dict(MODES)[mode]} → {name}")
                    else:
                        self.data[mode][group]["vehiclePicks"] = copy.deepcopy(sides)
                self.veh_presets[mode][group] = name
        self.match_bot_count = preset["botCount"]
        self.map_choice = {mode_id: value for mode_id, value in preset["maps"].items()}
        self.map_choice_dirty = {mode_id: value is not None
                                 for mode_id, value in preset["maps"].items()}
        self._apply(self.data)
        note = ""
        if missing:
            note = "\n\n⚠ 以下载具预设缺失/不匹配，对应列表保持原状：\n" + "\n".join(missing)
        messagebox.showinfo("已加载", "对局预设已应用（权重/兜底/BR/载具列表/地图选择）。\n"
                                     "记得点「保存配置」写入游戏。" + note)

    def _open_map_editor(self, mode=None, group=None):
        if mode is None or group is None:
            mode, group = self._current_tab()
        mode_id = self._mode_id(mode, group)
        if mode_id is None:
            return
        MapEditor(self, mode_id)

    def _open_score_limit_editor(self, mode_id):
        if mode_id is None:
            return
        MapEditor(self, mode_id, score_only=True)

    def _open_save_optimizer(self):
        root = Path(self.path_var.get())
        ok, reason = validate_root(root)
        if not ok:
            messagebox.showerror("目录无效", reason)
            return
        SaveOptimizerDialog(self, root)

    def _open_ai_cruise_altitudes(self):
        path = self.path_var.get().strip()
        if not path:
            messagebox.showerror("目录无效", "请先选择游戏根目录。", parent=self)
            return
        try:
            root = Path(path).resolve()
            ok, reason = validate_root(root)
        except (OSError, RuntimeError, ValueError) as exc:
            ok, reason = False, str(exc)
        if not ok:
            messagebox.showerror("目录无效", reason, parent=self)
            return
        config_path = root / "data" / "ai-cruise-altitudes.json"
        try:
            data, warning = CruiseAltitudesDialog.read_config(config_path)
        except OSError as exc:
            messagebox.showerror("读取巡航高度失败", f"{config_path}\n\n{exc}", parent=self)
            return
        CruiseAltitudesDialog(self, config_path, data, warning)

    # ── 基础操作 ─────────────────────────────────────────────────────────
    def _browse(self):
        chosen = filedialog.askdirectory(title="选择游戏根目录", parent=self)
        if chosen and self._load(Path(chosen)):
            self._install()

    def _detect(self):
        root = detect_root(Path(self.path_var.get() or Path.cwd()))
        if root:
            if self._load(root):
                self._install()
        else:
            messagebox.showerror("目录无效", "未找到包含 backend\\bots.py 的游戏目录", parent=self)

    def _load_from_entry(self):
        path = self.path_var.get().strip()
        if not path:
            messagebox.showerror("目录无效", "请先选择游戏根目录。", parent=self)
            return
        self._load(Path(path))

    def _refresh_unified_backend_status(self):
        """Show installed vs bundled versions of the complete backend."""
        if not hasattr(self, "unified_installed_var"):
            return
        root = Path(self.path_var.get()) if getattr(self, "path_var", None) else None
        ok = False
        if root is not None and self.path_var.get().strip():
            try:
                ok, _reason = validate_root(root)
            except OSError:
                ok = False
        if not ok:
            self.unified_installed_var.set("已安装后端版本：请选择游戏根目录")
            self.unified_bundled_var.set(f"插件内置标准后端版本：{TOOL_VERSION}")
            self.wop_status_var.set("WOP 补丁：请选择游戏根目录")
            self._wop_label.configure(foreground="")
            self._unified_installed_label.configure(foreground="")
            self._unified_bundled_label.configure(foreground="")
            return {"matches": False}
        try:
            state = backend_patches.sync_state(root)
        except Exception as exc:  # noqa: BLE001
            state = {"matches": False, "mismatches": ["读取失败"],
                     "manifestVersion": None, "bundleVersion": "未知"}
            self.status_var.set(self.status_var.get() + f" | 标准后端版本读取失败：{exc}")
        try:
            installed_plugin, installed_build = infantry_view._installed_plugin_info(root)
            bundled_plugin, bundled_build = infantry_view._bundled_plugin_info()
        except Exception as exc:  # noqa: BLE001
            installed_plugin, installed_build = "unknown", "unknown"
            bundled_plugin, bundled_build = "unknown", "unknown"
            self.status_var.set(self.status_var.get() + f" | 步兵后端版本读取失败：{exc}")

        bundle_version = state.get("bundleVersion") or "未知"
        installed = state.get("installedVersion")
        standard_installed = f"标准后端 {installed or '未检测到版本'}"
        if not state.get("matches"):
            standard_installed += "（待同步）" if installed else "（需安装 / 更新）"
        wop = backend_patches.wop_state(root)
        state['wop'] = wop
        self.wop_status_var.set(f"WOP 补丁：{wop['status']}  {wop['details']}")
        self._wop_label.configure(foreground="#1a7f37" if wop['matches'] else "#b00020")
        if installed_plugin == "unknown":
            plugin_installed = "步兵后端 未检测到版本"
        else:
            plugin_installed = f"步兵后端 v{installed_plugin} (build {installed_build})"
            if (installed_plugin, installed_build) != (bundled_plugin, bundled_build):
                plugin_installed += "（需更新）"
        if bundled_plugin in ("unknown", "未内置"):
            plugin_bundled = "步兵后端 未内置"
        else:
            plugin_bundled = f"步兵后端 v{bundled_plugin} (build {bundled_build})"
        self.unified_installed_var.set(
            f"已安装后端版本：{standard_installed} · {plugin_installed}")
        self.unified_bundled_var.set(
            f"插件内置后端版本：标准后端 {bundle_version} · {plugin_bundled}")
        all_current = (
            bool(state.get("matches"))
            and installed_plugin != "unknown"
            and (installed_plugin, installed_build) == (bundled_plugin, bundled_build)
        )
        self._unified_installed_label.configure(
            foreground="#1a7f37" if all_current else "#b00020")
        self._unified_bundled_label.configure(foreground="")
        return state

    def _launch_unified_game(self):
        root = Path(self.path_var.get())
        ok, reason = validate_root(root)
        if not ok:
            messagebox.showerror("目录无效", reason)
            return
        if backend_patches.game_running():
            messagebox.showinfo("游戏已在运行", "检测到游戏正在运行。\n请先完全退出游戏后再启动。")
            return
        start_script = root / "Start-Offline.ps1"
        if not start_script.is_file():
            messagebox.showerror("无法启动游戏", f"未找到：\n{start_script}")
            return
        try:
            quoted = "'" + str(start_script).replace("'", "''") + "'"
            inner = f"& {quoted}"
            encoded = base64.b64encode(inner.encode("utf-16-le")).decode("ascii")
            outer = (
                "Start-Process -FilePath 'powershell.exe' -Verb RunAs "
                "-ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass',"
                "'-EncodedCommand','" + encoded + "')"
            )
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-Command", outer],
                cwd=str(root),
                creationflags=(0x08000000 if sys.platform == "win32" else 0),
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("启动游戏失败", str(exc))
            return
        self.status_var.set(
            "已请求管理员权限启动游戏（统一后端：标准后端 + 步兵后端），"
            "请在 UAC 提示中允许。")

    def _load(self, root):
        """Load the selected game read-only; preferences live outside the game."""
        try:
            root = Path(root).resolve()
            ok, reason = validate_root(root)
        except (OSError, RuntimeError, ValueError) as exc:
            ok, reason = False, str(exc)
        if not ok:
            self.status_var.set(f"目录无效：{reason}")
            messagebox.showerror("目录无效", f"{root}\n\n{reason}", parent=self)
            return False
        self.path_var.set(str(root))
        self.data = load_config(root)
        self._baseline_config = copy.deepcopy(self.data)
        self._invalidate_index()
        self._apply(self.data)
        self._clear_dirty()
        self.status_var.set(f"已只读加载：{root / 'data' / 'ai-loadout-weights.json'}")
        if hasattr(self, "log_var"):
            self.log_var.set("已只读加载配置。安装或更新后端请点「安装 / 更新后端…」。")
        self._refresh_patch_status(self._refresh_unified_backend_status())
        try:
            if not _settings_path().resolve().is_relative_to(root):
                _save_settings(gameRoot=str(root))
        except (OSError, RuntimeError):
            pass
        return True

    def _refresh_patch_status(self, backend_state=None):
        root = Path(self.path_var.get())
        ok, _reason = validate_root(root)
        if not ok:
            self.patch_var.set("补丁状态：目录无效")
            self._patch_label.configure(foreground="")
            self.compat_hint_var.set("")
            self.compat_priority_check.configure(state="disabled")
            return
        if backend_state is None:
            backend_state = self._refresh_unified_backend_status() or {}
        if backend_state.get("filesMatch", backend_state.get("matches")):
            self.patch_var.set("补丁状态：AI 载具选择 / 重生点已由统一后端管理")
            self._patch_label.configure(foreground="")
            self.compat_priority_check.configure(state="normal")
            self._refresh_compat_hint()
            return
        mod = compat.mod_state(root)
        if mod["present"]:
            self._refresh_compat_status(root, mod)
            return
        self.compat_hint_var.set("")
        self.compat_priority_check.configure(state="disabled")
        state = patch_state(root)
        spawn = state.get("spawn") or spawn_patch_state(root)
        installed = "、".join(FEATURE_LABELS.get(f, f) for f in state["features"]) or "无"
        missing = "、".join(FEATURE_LABELS.get(f, f) for f in state["missing_features"]) or "无"
        spawn_text = (f"重生点补丁 v{spawn['version']}（{'可用' if spawn['compatible'] else '缺少覆盖能力'}）"
                      if spawn["status"] != "missing" else "重生点补丁未安装")
        color = ""
        if state["status"] == "same":
            self.patch_var.set(f"补丁状态：已安装 v{state['version']}（能力：{installed}）；{spawn_text}")
        elif state["status"] == "older" and state["compatible"]:
            self.patch_var.set(
                f"补丁状态：已安装 v{state['version']}（能力：{installed}；"
                f"工具为 v{TOOL_VERSION}，功能兼容）；{spawn_text}")
        elif state["status"] == "older":
            self.patch_var.set(
                f"补丁状态：已安装旧版 v{state['version']}（能力：{installed}）"
                f" — 缺少：{missing}；{spawn_text}")
            color = "#b00020"
        elif state["status"] == "newer":
            self.patch_var.set(f"补丁状态：已安装更新版 v{state['version']}（能力：{installed}）；{spawn_text}")
            color = "#b00020" if state["missing_features"] else ""
        else:
            self.patch_var.set("补丁状态：未检测到本补丁 — 请点「安装 / 更新后端…」并重启游戏")
            color = "#b00020"
        if spawn["status"] == "missing" or not spawn["compatible"]:
            color = "#b00020"
        self._patch_label.configure(foreground=color)

    def _refresh_compat_status(self, root, mod):
        state = compat.compat_state(root)
        if state["installed"]:
            label = mod.get("label") or (state.get("manifest") or {}).get("mod") or compat.MOD_LABEL
            self.patch_var.set(
                f"补丁状态：兼容补丁已安装（{label}）"
                " — 载具列表/重生点已接管，重启游戏后生效")
            self._patch_label.configure(foreground="")
            self.compat_priority_check.configure(state="normal")
            self._refresh_compat_hint()
            return
        self.compat_priority_check.configure(state="disabled")
        self._patch_label.configure(foreground="#b00020")
        if state.get("stale"):
            self.compat_hint_var.set(
                f"检测到旧兼容记录，但当前整合包已更新（{mod['label']}）。"
                "请使用「安装 / 更新后端…」检查能否安装。")
            self.patch_var.set(f"补丁状态：{mod['label']}（旧兼容钩子已被覆盖）")
        elif mod["supported"]:
            self.compat_hint_var.set(
                "检测到空战 AI 增强 / 合并包。请使用「安装 / 更新后端…」检查能否安装。")
            self.patch_var.set(f"补丁状态：检测到 {mod['label']}（尚未整合）")
        else:
            self.compat_hint_var.set(
                "检测到未识别的空战 AI 增强包版本。安装时会检查后端文件，避免覆盖不兼容的版本。")
            self.patch_var.set("补丁状态：检测到未识别的整合包")

    def _on_compat_priority_changed(self):
        self._set_dirty()
        self._request_saved_indicators()
        enabled = bool(self.compat_priority_var.get())
        self.status_var.set(
            ("已开启：陆战和空战载具比例由本工具接管；点「保存配置」写入游戏"
             if enabled else
             "已关闭：陆战和空战载具比例交还给空战AI增强包；海战不受影响"))
        self._refresh_compat_hint()

    def _refresh_compat_hint(self):
        root = Path(self.path_var.get())
        ok, _reason = validate_root(root)
        if not ok:
            self.compat_hint_var.set("")
            return
        mod = compat.mod_state(root)
        if not mod["present"]:
            self.compat_hint_var.set("")
            return
        state = compat.compat_state(root)
        try:
            self.compat_priority_check.configure(
                state="normal" if state["installed"] else "disabled")
        except Exception:
            pass
        if state["installed"]:
            priority = bool(self.compat_priority_var.get())
            if priority:
                self.compat_hint_var.set(
                    "兼容模式：载具选择比例优先已开启——本工具按类别权重/BR 范围重排 AI 地面/空战阵容，"
                    "防空车比例也随之由本工具控制；自定义载具列表仍最高优先，并且完全覆盖国家/BR/类别权重；"
                    "mod 的 AI 战术/难度/空战飞行行为仍保留。自定义载具列表只约束 AI，不约束玩家自己的载具。")
            else:
                self.compat_hint_var.set(
                    "兼容模式（Phase 1）可用：自定义载具列表、重生点、地图、任务参数、预设、存档优化。"
                    " 陆战和空战的类别权重 / BR 范围 / 空军出勤 / 核载具白名单仍由「空战AI增强包」控制，"
                    "本工具暂不接管；自定义载具列表启用时会完全覆盖国家/BR/类别权重。"
                    " 自定义载具列表只约束 AI，不约束玩家自己的载具。"
                    " 【海战始终独立配置】")
        else:
            try:
                self.compat_priority_check.configure(state="disabled")
            except Exception:
                pass
            self.compat_hint_var.set(
                "检测到空战 AI 增强整合包：请使用「安装 / 更新后端…」检查能否安装。")

    def _apply(self, data):
        self._applying = True
        try:
            for (mode, group, side, kind), var in self.vars.items():
                var.set(data[mode][group][side][kind])
                entry = self.weight_entry_vars.get((mode, group, side, kind))
                if entry is not None:
                    entry.set(f"{var.get():.1f}")
        finally:
            self._applying = False
        for (mode, group, side), var in self.fallback_vars.items():
            var.set(self._fallback_display(mode, group, side))
        for (mode, group, side), (vmin, vmax) in self.br_vars.items():
            vmin.set(self._br_display(mode, group, side, "min"))
            vmax.set(self._br_display(mode, group, side, "max"))
        for (mode, group, side), var in self.air_chance_vars.items():
            var.set(self._air_display(mode, group, side, "chance"))
        for (mode, group, side), var in self.air_transition_vars.items():
            var.set(self._air_display(mode, group, side, "transition"))
        for (mode, group, side), var in self.air_ignore_vars.items():
            entry = data.get(mode, {}).get(group, {}).get("airSortie", {}).get(side, {})
            var.set(bool(entry.get("ignoreReserve")))
        for (mode, group, side), var in self.air_strict_vars.items():
            entry = data.get(mode, {}).get(group, {}).get("airSortie", {}).get(side, {})
            var.set(bool(entry.get("strict")))
        priority = data.get("compatPriority") if isinstance(data.get("compatPriority"), dict) else {}
        self.compat_priority_var.set(bool(priority.get("vehicleRatio")))
        for mode in self.naval_air_controls:
            self._show_naval_air(mode, data[mode]["fleet"])
        for mode, var in self.nuke_vars.items():
            entry = data.get(mode, {}).get("aviation", {})
            var.set(bool(entry.get("allowNuclearCarriers")))
            modes_var = self.nuke_modes_vars.get(mode)
            if modes_var is not None:
                modes_var.set(", ".join(entry.get("nuclearCarrierModes") or []))
            air_var = self.air_mode_vars.get(mode)
            if air_var is not None:
                air_var.set(", ".join(entry.get("airModeIds") or []))
        for (mode, group, side), button in self.pick_buttons.items():
            self._update_picks_button(mode, group, side)
        for mode, side in self.presence_buttons:
            self._update_presence_button(mode, side)
        for mode, group, side in self.totals:
            self._update_total(mode, group, side)
        self._update_map_button()
        self._refresh_saved_indicators()

    def _collect(self):
        result = {}
        for mode, _ in MODES:
            result[mode] = {}
            for group in GROUPS:
                result[mode][group] = {}
                for side, _ in SIDES:
                    result[mode][group][side] = {
                        kind: self.vars[(mode, group, side, kind)].get()
                        for kind, _ in GROUPS[group]["kinds"]}
                result[mode][group]["fallback"] = {
                    side: self._fallback_key(mode, group, side) for side, _ in SIDES}
                br_range = {}
                for side, _ in SIDES:
                    vmin, vmax = self.br_vars[(mode, group, side)]
                    br_range[side] = {
                        "min": parse_br_text(vmin.get()),
                        "max": parse_br_text(vmax.get()),
                    }
                result[mode][group]["brRange"] = br_range
                air_sortie = {}
                for side, _ in SIDES:
                    chance_var = self.air_chance_vars.get((mode, group, side))
                    transition_var = self.air_transition_vars.get((mode, group, side))
                    ignore_var = self.air_ignore_vars.get((mode, group, side))
                    strict_var = self.air_strict_vars.get((mode, group, side))
                    air_sortie[side] = {
                        "chance": parse_air_text(chance_var.get()) if chance_var else None,
                        "transition": parse_air_text(transition_var.get()) if transition_var else None,
                        "ignoreReserve": bool(ignore_var.get()) if ignore_var else False,
                        "strict": bool(strict_var.get()) if strict_var else False,
                    }
                result[mode][group]["airSortie"] = air_sortie
                result[mode][group]["vehiclePicks"] = copy.deepcopy(
                    self.data[mode][group].get("vehiclePicks", {}))
                if group == "fleet":
                    result[mode][group]["navalAir"] = clean_naval_air(self.data[mode][group].get("navalAir"))
                    result[mode][group]["presence"] = clean_fleet_presence(
                        self.data[mode][group].get("presence"))
                    result[mode][group]["ecSpawnPoints"] = clean_ec_spawn_points(
                        self.data[mode][group].get("ecSpawnPoints"))
                    result[mode][group]["ecPresence"] = clean_fleet_presence(
                        self.data[mode][group].get("ecPresence"))
                    limit = self.naval_air_controls[mode][1]
                    result[mode][group]["navalAir"]["maxPerTeam"] = parse_naval_limit(limit.get(), mode)
                if group == "aviation":
                    result[mode][group]["allowNuclearCarriers"] = bool(
                        self.nuke_vars[mode].get()) if mode in self.nuke_vars else False
                    if mode in self.nuke_modes_vars:
                        result[mode][group]["nuclearCarrierModes"] = self._parse_mode_ids(
                            self.nuke_modes_vars[mode].get())
                    if mode in self.air_mode_vars:
                        result[mode][group]["airModeIds"] = self._parse_mode_ids(
                            self.air_mode_vars[mode].get())
        result["compatPriority"] = {"vehicleRatio": bool(self.compat_priority_var.get())}
        return result

    def _commit_weight_entries(self):
        touched = set()
        for key, entry_var in self.weight_entry_vars.items():
            mode, group, side, kind = key
            var = self.vars[key]
            value = self._parse_weight_entry(entry_var.get(), var.get())
            if value is not None and abs(value - var.get()) > 1e-9:
                var.set(value)
                touched.add((mode, group, side))
        for mode, group, side in touched:
            self._normalise_side(mode, group, side, announce=False)

    def _save(self):
        root = Path(self.path_var.get())
        ok, reason = validate_root(root)
        if not ok:
            messagebox.showerror("目录无效", reason)
            return
        self._commit_weight_entries()
        try:
            data = normalise_config(self._collect())
            save_config(root, data)
        except Exception as exc:  # noqa: BLE001 - show the real error to the user
            messagebox.showerror("保存失败", str(exc))
            return
        self.data = data
        self._baseline_config = copy.deepcopy(data)
        self._apply(data)
        self._clear_dirty()
        backend_state = self._refresh_unified_backend_status() or {}
        note = self._backend_save_note(root, backend_state)
        messagebox.showinfo("已保存", f"配置已写入：\n{root / 'data' / 'ai-loadout-weights.json'}\n\n{note}")
        if hasattr(self, "log_var"):
            self.log_var.set(f"配置已写入：{root / 'data' / 'ai-loadout-weights.json'} · {note}")
        self._refresh_patch_status(backend_state)

    @staticmethod
    def _backend_save_note(root, backend_state):
        ready = "下一局战斗生效，无需重启游戏。"
        if backend_state.get("matches") or backend_state.get("filesMatch"):
            return ready
        if backend_state.get("installedVersion"):
            return f"标准后端 {backend_state['installedVersion']} 待同步，请点「安装 / 更新后端…」并重启游戏。"
        if "读取失败" in backend_state.get("mismatches", []):
            return "无法核实标准后端状态，请检查安装目录。"
        if compat.compat_state(root)["installed"]:
            return ready
        state = patch_state(root)
        if state["status"] == "missing":
            return "⚠ 未检测到后端，请点「安装 / 更新后端…」并重启游戏。"
        if state["missing_features"]:
            missing = "、".join(FEATURE_LABELS.get(f, f) for f in state["missing_features"])
            return f"⚠ 旧版补丁缺少：{missing}。请点「安装 / 更新后端…」并重启游戏。"
        return ready

    def _install(self):
        self._open_backend_dialog(restore=False)

    def _restore_backend(self):
        self._open_backend_dialog(restore=True)

    def _open_backend_dialog(self, *, restore):
        if self._backend_dialog is not None:
            self._backend_dialog.lift()
            return
        path = self.path_var.get().strip()
        if not path:
            messagebox.showerror("目录无效", "请先选择游戏根目录。", parent=self)
            return
        try:
            root = Path(path).resolve()
            ok, reason = validate_root(root)
        except (OSError, RuntimeError, ValueError) as exc:
            ok, reason = False, str(exc)
        if not ok:
            messagebox.showerror("目录无效", reason, parent=self)
            return
        self._backend_dialog = BackendDialog(self, root, restore=restore)

    def _close_app(self):
        if self._backend_dialog is not None:
            self._backend_dialog._close()
            if self._backend_dialog is not None:
                return
        self.destroy()

    def _open_infantry_settings(self):
        root = Path(self.path_var.get())
        ok, reason = validate_root(root)
        if not ok:
            messagebox.showerror("目录无效", reason)
            return
        infantry_view.open_infantry_dialog(self, root)

    def _open_respawn_settings(self):
        root = Path(self.path_var.get())
        ok, reason = validate_root(root)
        if not ok:
            messagebox.showerror("目录无效", reason)
            return
        RespawnSettingsDialog(self)

    def _reset(self):
        if messagebox.askyesno("恢复默认", "将所有页签恢复为内置默认比例（含 BR 范围与载具列表清空）？"):
            self.data = default_config()
            self._apply(self.data)


class BackendJob:
    """Own the worker's state; the thread never touches Tk objects."""

    def __init__(self):
        self.events = queue.Queue()
        self._condition = threading.Condition()
        self.paused = False
        self.cancelled = False

    def set_paused(self, paused):
        with self._condition:
            self.paused = paused
            self._condition.notify_all()

    def cancel(self):
        with self._condition:
            self.cancelled = True
            self._condition.notify_all()

    def checkpoint(self, message):
        with self._condition:
            if self.paused and not self.cancelled:
                self.events.put(("paused", None))
                self._condition.wait_for(lambda: not self.paused or self.cancelled)
            if self.cancelled:
                raise release_install.Cancelled("操作已取消")
            self.events.put(("progress", message))

    def run(self, root, path, restore):
        try:
            if restore:
                result = release_install.restore(root, path, self.checkpoint)
            else:
                result = release_install.install(root, path, self.checkpoint)
        except release_install.Cancelled:
            self.events.put(("cancelled", None))
        except Exception as exc:  # noqa: BLE001 - give the user the actual failure details
            self.events.put(("error", str(exc) or type(exc).__name__))
        else:
            self.events.put(("done", result))


class BackendDialog(tk.Toplevel):
    def __init__(self, app: App, root: Path, *, restore: bool):
        super().__init__(app)
        self.app, self.root, self.restore = app, root, restore
        self.action = "回滚" if restore else "安装 / 更新"
        self.job = None
        self.operation_path = None
        self.title(f"{self.action}统一后端")
        self.minsize(660, 275)
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self._close)

        settings = _load_settings()
        default_parent = Path(root).parent / 'WOP-Backups'
        if restore:
            path = settings.get("backendBackupManifest") or ""
        else:
            path = settings.get("backendBackupParent") or str(default_parent)
        self.target_var = tk.StringVar(self, str(root))
        self.path_var = tk.StringVar(self, path)
        self.status_var = tk.StringVar(self, f"等待确认。点击「开始{self.action}」之前不会写入游戏。")

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="游戏根目录：").grid(row=0, column=0, sticky="w")
        ttk.Entry(body, textvariable=self.target_var, state="readonly").grid(
            row=0, column=1, columnspan=2, sticky="ew", pady=3)
        ttk.Label(body, text="备份清单：" if restore else "备份保存到：").grid(
            row=1, column=0, sticky="w")
        self.path_entry = ttk.Entry(body, textvariable=self.path_var)
        self.path_entry.grid(row=1, column=1, sticky="ew", pady=3)
        self.browse_button = ttk.Button(body, text="浏览…", command=self._browse_path)
        self.browse_button.grid(row=1, column=2, padx=(6, 0))

        if restore:
            note = ("请选择此游戏目录安装时生成的 install-manifest.json。回滚会恢复这次安装前的文件。"
                    "操作期间请保持游戏和启动器关闭。")
        else:
            note = ("请完全退出游戏与启动器。确认后将先在选定目录创建独立备份，再安装标准后端和步兵后端。"
                    "请保留安装后显示的备份清单和同目录的备份文件。")
        ttk.Label(body, text=note, wraplength=610, justify="left").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(body, textvariable=self.status_var, wraplength=610, justify="left").grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(12, 4))
        self.progress = ttk.Progressbar(body, mode="indeterminate")
        self.progress.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(0, 5))
        self.manifest_row = ttk.Frame(body)
        self.manifest_row.grid(row=5, column=0, columnspan=3, sticky="ew", pady=4)
        self.manifest_row.grid_remove()
        self.manifest_var = tk.StringVar(self)
        ttk.Label(self.manifest_row, text="回滚清单：").pack(side="left")
        ttk.Entry(self.manifest_row, textvariable=self.manifest_var, state="readonly").pack(
            side="left", fill="x", expand=True)
        ttk.Button(self.manifest_row, text="复制路径", command=self._copy_manifest).pack(
            side="right", padx=(6, 0))
        controls = ttk.Frame(body)
        controls.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.start_button = ttk.Button(controls, text=f"开始{self.action}", style="Primary.TButton",
                                       command=self._start)
        self.start_button.pack(side="left", padx=(0, 5))
        self.pause_button = ttk.Button(controls, text="暂停", state="disabled", command=self._pause)
        self.pause_button.pack(side="left", padx=5)
        self.cancel_button = ttk.Button(controls, text="取消并回滚", state="disabled", command=self._cancel)
        self.cancel_button.pack(side="left", padx=5)
        self.close_button = ttk.Button(controls, text="关闭", command=self._close)
        self.close_button.pack(side="right")
        self.bind("<Escape>", lambda _event: self._close())
        self.grab_set()
        self.path_entry.focus_set()

    def _browse_path(self):
        path = Path(self.path_var.get().strip() or self.root.parent).expanduser()
        if self.restore:
            value = filedialog.askopenfilename(
                title="选择备份清单", parent=self, initialdir=str(path if path.is_dir() else path.parent),
                filetypes=[("安装备份清单", "install-manifest.json"), ("JSON 文件", "*.json"),
                           ("所有文件", "*.*")])
        else:
            initial = next((p for p in (path, *path.parents) if p.is_dir()), self.root.parent)
            value = filedialog.askdirectory(title="选择游戏目录以外的备份位置", parent=self,
                                            initialdir=str(initial))
        if value:
            self.path_var.set(value)

    def _start(self):
        if self.job is not None:
            return
        value = self.path_var.get().strip()
        try:
            if not value:
                raise ValueError("请先选择备份清单。" if self.restore else "请先选择备份保存位置。")
            path = Path(value).expanduser()
            if not path.is_absolute():
                raise ValueError("请输入或浏览选择完整路径。")
            path = path.resolve()
            if self.restore and not path.is_file():
                raise ValueError("备份清单不存在。")
            if not self.restore and (path == self.root or self.root in path.parents):
                raise ValueError("请选择游戏目录以外的备份位置。")
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("备份路径无效", str(exc), parent=self)
            return
        self.operation_path = path
        self.job = BackendJob()
        self.path_var.set(str(path))
        self.path_entry.configure(state="readonly")
        self.browse_button.configure(state="disabled")
        self.start_button.configure(state="disabled")
        self.pause_button.configure(state="normal")
        self.cancel_button.configure(state="normal")
        self.close_button.configure(state="disabled")
        self.status_var.set(f"正在准备{self.action}…")
        self.progress.start(14)
        try:
            threading.Thread(target=self.job.run, args=(self.root, path, self.restore),
                             name="backend-installation", daemon=False).start()
        except RuntimeError as exc:
            self._finish("error", str(exc))
        else:
            self.after(45, self._poll)

    def _pause(self):
        if self.job is None or self.job.cancelled:
            return
        paused = not self.job.paused
        self.job.set_paused(paused)
        self.pause_button.configure(text="继续" if paused else "暂停")
        if paused:
            self.status_var.set("正在等待当前步骤到达可暂停点…")
            self.progress.stop()
        else:
            self.status_var.set("已继续…")
            self.progress.start(14)

    def _cancel(self):
        if self.job is None or self.job.cancelled:
            return
        self.job.cancel()
        self.status_var.set("正在取消；如已写入游戏，会先恢复文件。请勿关闭程序…")
        self.pause_button.configure(state="disabled")
        self.cancel_button.configure(state="disabled")
        self.progress.stop()
        self.progress.start(14)

    def _poll(self):
        for _ in range(100):
            try:
                event, payload = self.job.events.get_nowait()
            except queue.Empty:
                break
            if event == "progress":
                if not self.job.paused and not self.job.cancelled:
                    self.status_var.set(payload)
            elif event == "paused":
                if self.job.paused and not self.job.cancelled:
                    self.status_var.set("已暂停。可继续操作，或取消并回滚。")
            else:
                self._finish(event, payload)
                return
        self.after(45, self._poll)

    def _finish(self, event, payload):
        self.job = None
        self.progress.stop()
        self.pause_button.configure(text="暂停", state="disabled")
        self.cancel_button.configure(state="disabled")
        self.close_button.configure(state="normal")
        self.close_button.focus_set()
        if event == "done":
            if self.restore:
                note = "回滚完成。可以重新启动游戏。"
            elif payload is None:
                note = "后端已经是当前版本，未修改游戏文件。"
            else:
                note = "安装完成。请保留清单及同目录的备份文件，重新启动游戏后生效。"
                self.manifest_var.set(str(payload))
                self.manifest_row.grid()
                _save_settings(backendBackupParent=str(self.operation_path),
                               backendBackupManifest=str(payload))
        elif event == "cancelled":
            note = "操作已取消；如果已经写入游戏，文件已恢复到本次操作前。"
        else:
            note = f"{self.action}失败，请查看错误提示。"
        self.status_var.set(note)
        self.app.status_var.set(note)
        self.app.log_var.set(note)
        try:
            self.app._refresh_patch_status()
        except Exception as exc:  # noqa: BLE001 - status refresh must not hide the operation result
            self.app.log_var.set(f"{note}（无法刷新版本状态：{exc}）")
        if event == "error":
            self.path_entry.configure(state="normal")
            self.browse_button.configure(state="normal")
            self.start_button.configure(state="normal")
            messagebox.showerror(f"{self.action}失败", payload, parent=self)

    def _copy_manifest(self):
        self.clipboard_clear()
        self.clipboard_append(self.manifest_var.get())

    def _close(self):
        if self.job is not None:
            if not self.job.cancelled and messagebox.askyesno(
                    "取消当前操作？", "停止当前操作并恢复已改动的文件？", parent=self):
                self._cancel()
            return
        self.grab_release()
        self.app._backend_dialog = None
        self.destroy()


class AboutDialog(tk.Toplevel):
    """关于 / 授权 / 联系方式。"""

    def __init__(self, app: App):
        super().__init__(app)
        self.app = app
        self.title("关于 离线战局控制台")
        self.geometry("700x620")
        self.minsize(620, 500)
        self.resizable(True, True)
        self.status_var = tk.StringVar(value="")
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text="离线战局控制台", font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
        ttk.Label(body, text="Offline Match Console", foreground="#666666").pack(anchor="w", pady=(0, 8))
        ttk.Label(body, text=f"版本：{TOOL_VERSION}").pack(anchor="w")
        ttk.Label(body, text="适用：战争雷霆离线版 WOP 0.9.6").pack(anchor="w")
        ttk.Label(body, text="制作：Reka").pack(anchor="w", pady=(8, 0))

        qq_row = ttk.Frame(body)
        qq_row.pack(fill="x", pady=(2, 0))
        ttk.Label(qq_row, text="QQ：207791773").pack(side="left")
        ttk.Button(qq_row, text="复制", width=6,
                   command=lambda: self._copy_qq("207791773")).pack(side="left", padx=6)

        ttk.Label(body, text="本插件完全免费，禁止商用。", foreground="#b00020",
                  font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(10, 0))
        license_text = (
            "可自由转载、再开发，但必须保留原作者署名“Reka”和本「关于」页面/说明，"
            "并注明原项目来源；二次开发版本请标注“非官方修改版”。\n"
            "本工具与 Gaijin Entertainment 无关，不包含游戏本体或游戏资产；"
            "仅限离线模式使用，风险自负，使用前请备份 Save 存档。\n"
            "本工具不联网、不上传任何数据。"
        )
        ttk.Label(body, text=license_text, wraplength=640, justify="left",
                  foreground="#333333").pack(anchor="w", pady=(4, 8))

        ttk.Separator(body).pack(fill="x", pady=6)
        ttk.Label(body, text="第三方致谢", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        ttk.Label(body, text="空战AI增强 + 陆战AI增强 整合包：Angel").pack(anchor="w", pady=(2, 0))
        ttk.Label(body, text="WOP MergePack v1.2 / v1.6c17（空战AI v1.3 + 陆战AI v2.2）：Angel 的 AI 组件合并版",
                  foreground="#666666").pack(anchor="w")
        angel_row = ttk.Frame(body)
        angel_row.pack(fill="x", pady=(2, 0))
        ttk.Label(angel_row, text="QQ：3681020966").pack(side="left")
        ttk.Button(angel_row, text="复制", width=6,
                   command=lambda: self._copy_qq("3681020966")).pack(side="left", padx=6)
        ttk.Label(body, text="该整合包版权归原作者；本工具不包含其客户端文件，仅提供兼容层。",
                  foreground="#666666", wraplength=640).pack(anchor="w", pady=(2, 8))

        ttk.Separator(body).pack(fill="x", pady=6)
        ttk.Label(body, text="发布/更新", foreground="#666666",
                  wraplength=640).pack(anchor="w")
        ttk.Label(body, text="请到模组发布页获取最新版本；遇到问题请附版本、游戏版本、"
                             "是否安装空战AI增强整合包及截图/日志。",
                  foreground="#666666", wraplength=640).pack(anchor="w", pady=(2, 6))

        bottom = ttk.Frame(body)
        bottom.pack(fill="x", side="bottom")
        ttk.Label(bottom, textvariable=self.status_var, foreground="#1a7f37").pack(side="left")
        ttk.Button(bottom, text="关闭", command=self.destroy).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())

    def _copy_qq(self, qq: str):
        self.clipboard_clear()
        self.clipboard_append(qq)
        self.status_var.set(f"已复制 QQ：{qq}")
        self.after(1500, lambda: self.status_var.set(""))


class ConfigCheckDialog(tk.Toplevel):
    """只读检查：界面配置、游戏内地图、任务参数、重生点、补丁能力。"""

    def __init__(self, app: App, root: Path):
        super().__init__(app)
        self.app = app
        self.root = Path(root)
        self.title("检查配置 — 与游戏状态一致性")
        self.geometry("940x560")
        self.minsize(760, 420)
        self.queue: queue.Queue = queue.Queue()
        self._running = False
        self._build()
        self._start()

    def _build(self):
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text=f"游戏根目录：{self.root}", foreground="#555555").pack(side="left")
        self.status_var = tk.StringVar(value="正在检查…")
        ttk.Label(self, textvariable=self.status_var, padding=(12, 0)).pack(fill="x")

        columns = ("item", "state", "detail")
        frame = ttk.Frame(self, padding=(10, 4))
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="none")
        for col, label, width in (("item", "项目", 150), ("state", "状态", 120), ("detail", "说明", 610)):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, anchor="w")
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.tree.tag_configure("ok", foreground="#1a7f37")
        self.tree.tag_configure("warn", foreground="#a05000")
        self.tree.tag_configure("bad", foreground="#b00020")
        self.tree.tag_configure("muted", foreground="#666666")

        bottom = ttk.Frame(self, padding=(10, 8))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="打开配置目录", command=self._open_data_dir).pack(side="left")
        ttk.Button(bottom, text="关闭", command=self.destroy).pack(side="right")
        self.recheck_btn = ttk.Button(bottom, text="重新检查", command=self._start)
        self.recheck_btn.pack(side="right", padx=4)

    def _open_data_dir(self):
        try:
            os.startfile(str(self.root / "data"))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("无法打开", str(exc), parent=self)

    def _start(self):
        if self._running:
            return
        self._running = True
        self.recheck_btn.configure(state="disabled")
        self.status_var.set("正在检查（会读取游戏服务/存档状态，请稍候）…")
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", values=("…", "检查中", "请稍候"), tags=("muted",))
        try:
            current = normalise_config(self.app._collect())
        except Exception:
            current = None
        try:
            saved = load_config(self.root)
        except Exception:
            saved = None
        baseline = copy.deepcopy(getattr(self.app, "_baseline_config", None))
        map_choice = dict(self.app.map_choice)
        map_dirty = dict(self.app.map_choice_dirty)
        import threading
        threading.Thread(target=self._worker_safe,
                         args=(current, saved, baseline, map_choice, map_dirty),
                         daemon=True).start()
        self.after(120, self._poll)

    def _worker_safe(self, *args):
        try:
            self._worker(*args)
        except Exception as exc:  # noqa: BLE001
            self.queue.put([("检查配置", "失败", f"{type(exc).__name__}: {exc}", "bad")])

    def _worker(self, current, saved, baseline, map_choice, map_dirty):
        rows = []
        runtime = None
        try:
            runtime = service_api.discover_runtime(self.root)
        except Exception as exc:  # noqa: BLE001
            runtime = None
            game_detail = f"服务检测失败：{type(exc).__name__}: {exc}"
        else:
            game_detail = "游戏服务可用，可读取地图禁用状态" if runtime else "未检测到运行中的游戏服务"
        rows.append(("游戏服务", "可用" if runtime else "未运行",
                     game_detail, "ok" if runtime else "muted"))

        try:
            state = patch_state(self.root)
            compat_state = compat.compat_state(self.root)
        except Exception as exc:  # noqa: BLE001
            rows.append(("补丁", "检查失败", str(exc), "bad"))
            state = None
            compat_state = {"installed": False}
        if compat_state.get("installed"):
            rows.append(("补丁能力", "兼容模式",
                         "Phase 1：自定义载具列表/重生点/地图/任务参数/预设/存档优化可用；"
                         "类别权重/BR/空军出勤/核载具白名单仍由空战AI增强包控制",
                         "warn"))
            priority = bool(((current or {}).get("compatPriority") or {}).get("vehicleRatio"))
            rows.append(("载具比例优先", "已开启" if priority else "未开启",
                         ("本工具按类别权重/BR 重排 AI 地面/空战阵容，优先级高于 mod 的选车；"
                          if priority else
                          "当前由空战AI增强包控制载具比例；可在顶部勾选「载具选择比例优先」"),
                         "ok" if priority else "muted"))
        elif state:
            status = state.get("status")
            if status == "missing":
                rows.append(("补丁能力", "未安装", "请先安装补丁，配置不会生效", "bad"))
            elif state.get("missing_features"):
                rows.append(("补丁能力", "能力缺失",
                             "缺少：" + "、".join(state["missing_features"]), "bad"))
            else:
                rows.append(("补丁能力", "已安装",
                             f"补丁 v{state.get('version')}，全部能力可用", "ok"))

        if current is None:
            rows.append(("载具配置", "读取失败", "界面配置无法读取", "bad"))
        elif saved is None:
            rows.append(("载具配置", "读取失败", "data/ai-loadout-weights.json 无法读取", "bad"))
        elif current == saved:
            rows.append(("载具配置", "已保存", "界面与 data/ai-loadout-weights.json 一致", "ok"))
        elif baseline is not None and saved == baseline:
            rows.append(("载具配置", "未保存", "界面有修改，点「保存配置」写入下一局", "warn"))
        elif baseline is not None and current == baseline:
            rows.append(("载具配置", "外部修改", "文件已被其它程序修改；重新加载游戏目录可刷新", "warn"))
        else:
            rows.append(("载具配置", "不一致", "界面与文件都有变化，请确认保存", "warn"))

        mode_labels = {meta["id"]: f"{GROUPS[meta['group']]['label']} · {dict(MODES)[meta['difficulty']]}"
                       for meta in maps_view.MODE_IDS}
        for meta in maps_view.MODE_IDS:
            mode_id = meta["id"]
            label = mode_labels[mode_id]
            draft = map_choice.get(mode_id)
            dirty = bool(map_dirty.get(mode_id))
            if runtime is None:
                if draft is None:
                    rows.append((f"地图 · {label}", "无法校验", "游戏未运行；打开「战局设置」后读取", "muted"))
                else:
                    rows.append((f"地图 · {label}", "草稿/无法校验",
                                 f"工具内 {len(draft)} 张；游戏未运行，无法比对", "warn"))
                continue
            try:
                prefs = service_api.preferences(runtime, mode_id)
                actual = {str(row.get("id")) for row in (prefs or {}).get("maps", [])
                          if isinstance(row, dict) and row.get("id") and not row.get("banned")}
            except Exception as exc:  # noqa: BLE001
                rows.append((f"地图 · {label}", "读取失败", f"{type(exc).__name__}: {exc}", "bad"))
                continue
            if draft is None:
                rows.append((f"地图 · {label}", "未读取",
                             f"游戏内允许 {len(actual)} 张；打开「战局设置」后同步工具草稿", "muted"))
            elif dirty:
                rows.append((f"地图 · {label}", "有草稿",
                             f"工具内 {len(draft)} 张，游戏内 {len(actual)} 张；需要「应用到游戏」", "warn"))
            elif set(draft) == actual:
                rows.append((f"地图 · {label}", "已同步", f"{len(actual)} 张，与游戏一致", "ok"))
            else:
                rows.append((f"地图 · {label}", "不同步",
                             f"工具内 {len(draft)} 张，游戏内 {len(actual)} 张", "bad"))

        try:
            applied = []
            for meta in maps_view.MODE_IDS:
                if match_params.applied_entries(self.root, meta["id"]):
                    applied.append(mode_labels[meta["id"]])
        except Exception as exc:  # noqa: BLE001
            rows.append(("任务参数", "读取失败", str(exc), "bad"))
        else:
            if applied:
                rows.append(("任务参数", "已应用", "、".join(applied), "ok"))
            else:
                rows.append(("任务参数", "未应用", "所有模式使用原版环境/时长/票数", "muted"))

        try:
            override = load_respawn_override(self.root)
            default = default_respawn_override()
            if override == default:
                rows.append(("重生点", "默认值", "data/ai-loadout-respawn.json 无覆盖", "muted"))
            else:
                rows.append(("重生点", "已保存覆盖", "修改下一局生效；兼容模式下通过钩子生效", "ok"))
        except Exception as exc:  # noqa: BLE001
            rows.append(("重生点", "读取失败", str(exc), "bad"))

        self.queue.put(rows)

    def _poll(self):
        try:
            rows = self.queue.get_nowait()
        except queue.Empty:
            self.after(120, self._poll)
            return
        self._running = False
        self.recheck_btn.configure(state="normal")
        self.tree.delete(*self.tree.get_children())
        for item, status, detail, tag in rows:
            self.tree.insert("", "end", values=(item, status, detail), tags=(tag,))
        self.status_var.set("检查完成。此窗口只读，不会修改任何文件。")

class NavalAirPicker(UnitPickerBase):
    """Edit a single side without touching the ship roster or aviation weights."""

    def __init__(self, parent, index, mode, side, initial):
        side_label = dict(SIDES).get(side, side)
        super().__init__(parent, index, mode, "fleet", side,
                         title=f"海战航空兵 · {dict(MODES)[mode]} · {side_label}")
        self.ids = [uid for uid in initial if isinstance(uid, str)]
        self.geometry("1160x650")
        self.minsize(900, 500)
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        self.common_toolbar(body).pack(fill="x", pady=(0, 8))
        ttk.Label(
            body, text="固定翼飞机选择与其它选择器共用搜索、筛选、复制名称、双方交换和跨模式同步。"
                       "清空已选列表即自动选择；出击时仍按国家和挂载筛选。",
            foreground="#666666", wraplength=1080, justify="left").pack(anchor="w")
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(footer, text="确定", command=self._accept).pack(side="right")
        ttk.Button(footer, text="取消", command=self.destroy).pack(side="right", padx=6)
        ttk.Button(footer, text="清空（自动）", command=self._clear).pack(side="left")
        self.count = ttk.Label(footer)
        self.count.pack(side="left", padx=8)
        cols = ttk.Frame(body)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure((0, 2), weight=1, uniform="naval")
        cols.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(cols, text="可选固定翼飞机", padding=5)
        left.grid(row=0, column=0, sticky="nsew")
        self.pane = UnitPickerPane(
            left, index, mode, groups={"aviation"},
            kinds=GROUPS["aviation"]["kinds"][:3],
            classes={"exp_fighter", "exp_assault", "exp_bomber"},
            picked_provider=lambda: set(self.ids), on_activate=self._add_one)
        self.pane.pack(fill="both", expand=True)
        self.query = self.pane.query_var
        self.available = self.pane.tree

        actions = ttk.Frame(cols, padding=6)
        actions.grid(row=0, column=1)
        ttk.Button(actions, text="添加 →", command=self._add).pack(pady=4)
        ttk.Button(actions, text="← 移除", command=self._remove).pack(pady=4)
        ttk.Button(actions, text="全选目录", command=self.pane.select_all).pack(pady=4)

        right = ttk.LabelFrame(cols, text="已选机型", padding=5)
        right.grid(row=0, column=2, sticky="nsew")
        self.picked_tree = ttk.Treeview(
            right, columns=("name", "id", "country"), show="headings", selectmode="extended")
        for column, label, width in (("name", "名称", 180), ("id", "ID", 170),
                                     ("country", "国家", 100)):
            self.picked_tree.heading(column, text=label)
            self.picked_tree.column(column, width=width, anchor="w")
        yscroll = ttk.Scrollbar(right, orient="vertical", command=self.picked_tree.yview)
        self.picked_tree.configure(yscrollcommand=yscroll.set)
        self.picked_tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.picked_tree.bind("<Double-1>", lambda _e: self._remove())
        self.picked = self.picked_tree  # compatibility for existing callers
        self._render()
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()

    @property
    def matches(self):
        return self.pane.matches

    def _label(self, uid):
        item = self.index.by_id.get(uid, {})
        if not item:
            return f"[未知] {uid}", uid, ""
        return (item.get("name") or uid, uid, self.index.country_label(item.get("country", "")))

    def _render(self):
        self.picked_tree.delete(*self.picked_tree.get_children())
        for uid in self.ids:
            name, ident, country = self._label(uid)
            self.picked_tree.insert("", "end", iid=uid, values=(name, ident, country))
        self.count.configure(text=f"指定 {len(self.ids)} 种" if self.ids else "自动选择")

    def _add_one(self, uid):
        if uid not in self.ids:
            self.ids.append(uid)
        self._render()
        self.pane.refresh()

    def _add(self):
        for uid in self.pane.selected_ids():
            if uid not in self.ids:
                self.ids.append(uid)
        self._render()
        self.pane.refresh()

    def _remove(self):
        selected = set(self.picked_tree.selection())
        self.ids = [uid for uid in self.ids if uid not in selected]
        self._render()
        self.pane.refresh()

    def _clear(self):
        self.ids.clear()
        self._render()
        self.pane.refresh()

    def selected_unit_ids(self):
        selected = list(self.picked_tree.selection())
        return selected or self.pane.selected_ids()

    def swap_sides(self):
        other = "enemy" if self.side == "ally" else "ally"
        entry = self.app.data[self.mode]["fleet"]["navalAir"]
        other_ids = [uid for uid in (entry.get(other) or []) if isinstance(uid, str)]
        entry[self.side] = other_ids
        entry[other] = list(self.ids)
        self.ids = list(other_ids)
        self._render()
        self.pane.refresh()
        show = getattr(self.app, "_show_naval_air", None)
        if callable(show):
            show(self.mode, self.app.data[self.mode]["fleet"])

    def sync_from_mode(self, source_mode):
        source = self.app.data.get(source_mode, {}).get("fleet", {}).get("navalAir", {})
        ids = [uid for uid in (source.get(self.side) or []) if isinstance(uid, str)]
        self.app.data[self.mode]["fleet"]["navalAir"][self.side] = list(ids)
        self.ids = list(ids)
        self._render()
        self.pane.refresh()
        show = getattr(self.app, "_show_naval_air", None)
        if callable(show):
            show(self.mode, self.app.data[self.mode]["fleet"])

    def _accept(self):
        self.result = list(self.ids)
        self.destroy()


class PresenceQueueDialog(UnitPickerBase):
    """Ordered ship/aircraft target-presence queue for one fleet side."""

    AFTER_LABELS = (("指定载具兜底", "fallback"), ("暂不重生", "hold"))

    def __init__(self, parent, index, mode, side, initial, presence_field="presence"):
        self.presence_field = presence_field
        side_label = dict(SIDES).get(side, side)
        prefix = "EC 目标在场队列" if presence_field == "ecPresence" else "目标在场队列"
        super().__init__(parent, index, mode, "fleet", side,
                         title=f"{prefix} · {dict(MODES)[mode]} · {side_label}")
        self.initial = clean_fleet_presence({side: initial})[side]
        self.queue = [dict(item) for item in self.initial["queue"]]
        self.fallback = self.initial.get("fallback", "")
        self._focused_queue = None
        self._queue_labels = []
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        self.common_toolbar(body).pack(fill="x", pady=(0, 8))
        top = ttk.Frame(body)
        top.pack(fill="x")
        self.enabled_var = tk.BooleanVar(value=self.initial["enabled"])
        ttk.Checkbutton(top, text="启用目标在场队列（覆盖权重/首发模式）",
                        variable=self.enabled_var).pack(side="left")
        ttk.Label(top, text="每行第一个数是开局目标在场数，第二个数是本局总生成次数（含开局，0=无限）；队列越靠上越优先。",
                  foreground="#666666").pack(side="left", padx=12)
        after_row = ttk.Frame(body)
        after_row.pack(fill="x", pady=(8, 0))
        ttk.Label(after_row, text="目标生成次数用完后：").pack(side="left")
        self.after_var = tk.StringVar(value=dict((k, v) for v, k in self.AFTER_LABELS)[self.initial["after"]])
        after_box = ttk.Combobox(after_row, textvariable=self.after_var, state="readonly",
                                 values=[label for label, _ in self.AFTER_LABELS], width=18)
        after_box.pack(side="left", padx=6)
        ttk.Button(after_row, text="选择兜底载具…", command=self._choose_fallback).pack(side="left", padx=8)
        self.fallback_label = ttk.Label(after_row, foreground="#1a5379")
        self.fallback_label.pack(side="left", padx=6)
        option_row = ttk.Frame(body)
        option_row.pack(fill="x", pady=(4, 0))
        self.ignore_countries_var = tk.BooleanVar(
            value=bool(self.initial.get("ignoreRoomCountries", True)))
        ttk.Checkbutton(option_row, text="忽略房间国家限制（仅目标队列）",
                        variable=self.ignore_countries_var).pack(side="left")
        ttk.Label(option_row, text="关闭后，目标载具必须属于本局该阵营允许国家",
                  foreground="#666666").pack(side="left", padx=8)
        ttk.Label(body, text="左侧 BR/国家/类别只用于查找过滤，不会限制目标队列的显式目标；"
                            "关闭下方“忽略房间国家限制”时，目标载具所属国家必须属于本局该阵营。"
                             "兜底载具只在目标生成次数用完后使用；开局目标在场数不足时也会用它补齐。",
                  foreground="#666666", wraplength=980, justify="left").pack(anchor="w", pady=(4, 8))
        self.total_label = ttk.Label(body, text="", foreground="#1a5379")
        self.total_label.pack(anchor="w", pady=(0, 4))
        self.filter_host = ttk.Frame(body)
        self.filter_host.pack(fill="x", pady=(2, 6))
        # Reserve the bottom bars before packing the expanding two-column
        # body. Otherwise the added filter/option rows can push the footer
        # below the window edge and hide the confirm/cancel buttons.
        self.footer = ttk.Frame(body)
        self.footer.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(self.footer, text="确定", command=self._accept).pack(side="right")
        ttk.Button(self.footer, text="取消", command=self.destroy).pack(side="right", padx=6)
        self.actions = ttk.Frame(body)
        self.actions.pack(side="bottom", fill="x", pady=(6, 0))
        ttk.Button(self.actions, text="添加选中目标 →", command=self._add).pack(side="left")
        cols = ttk.Frame(body)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=3)
        cols.columnconfigure(1, weight=2)
        cols.rowconfigure(0, weight=1)
        left = ttk.LabelFrame(cols, text="可选舰艇 / 固定翼飞机", padding=5)
        left.grid(row=0, column=0, sticky="nsew")
        self.pane = UnitPickerPane(
            left, index, mode, groups={"ships", "boats", "aviation"},
            kinds=GROUPS["fleet"]["kinds"] + GROUPS["aviation"]["kinds"][:3],
            classes={"exp_fighter", "exp_assault", "exp_bomber"},
            picked_provider=lambda: {item["unit"] for item in self.queue},
            on_activate=self._add_one, filters_parent=self.filter_host)
        self.pane.pack(fill="both", expand=True)
        self.query = self.pane.query_var
        self.available = self.pane.tree
        right = ttk.LabelFrame(cols, text="目标队列（从上到下优先级）", padding=5)
        right.grid(row=0, column=1, sticky="nsew")
        header = ttk.Frame(right)
        header.pack(fill="x", pady=(0, 3))
        ttk.Label(header, text="载具（名称 / BR）", foreground="#666666").pack(side="left")
        ttk.Label(header, text="目标在场 / 总生成(0=无限) / 操作", foreground="#666666").pack(side="right")
        self.queue_canvas = tk.Canvas(right, highlightthickness=0, width=520, height=380)
        qscroll = ttk.Scrollbar(right, command=self.queue_canvas.yview)
        qscroll.pack(side="right", fill="y")
        self.queue_canvas.configure(yscrollcommand=qscroll.set)
        self.queue_canvas.pack(side="left", fill="both", expand=True)
        self.queue_rows = ttk.Frame(self.queue_canvas)
        self.queue_window = self.queue_canvas.create_window((0, 0), window=self.queue_rows, anchor="nw")
        self.queue_rows.bind("<Configure>", lambda _e: self.queue_canvas.configure(
            scrollregion=self.queue_canvas.bbox("all")))
        self.queue_canvas.bind("<Configure>", lambda e: self.queue_canvas.itemconfigure(
            self.queue_window, width=e.width))
        self.queue_target_vars = []
        self.queue_max_vars = []
        ttk.Button(self.actions, text="全选目录", command=self.pane.select_all).pack(side="left", padx=6)
        self._update_fallback_label()
        self._render()
        self.bind("<Escape>", lambda _: self.destroy())
        self.update_idletasks()
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        width = min(max(1240, self.winfo_reqwidth()), max(980, screen_width - 80))
        height = min(max(700, self.winfo_reqheight()), max(620, screen_height - 140))
        self.geometry(
            f"{width}x{height}+{max(0, (screen_width - width) // 2)}"
            f"+{max(0, (screen_height - height) // 2)}")
        self.minsize(1040, 620)
        self.maxsize(max(1040, screen_width - 40), max(620, screen_height - 80))
        self.resizable(True, True)
        self.grab_set()

    @property
    def matches(self):
        return self.pane.matches

    def _type_label(self, entry):
        if entry.get("shopGroup") in ("ships", "boats"):
            return "舰艇"
        if entry.get("shopGroup") == "aviation":
            return "飞机"
        return "单位"

    def _label(self, uid):
        entry = self.index.by_id.get(uid, {})
        if not entry:
            return f"[未知] {uid}"
        br_field = "brArcade" if self.mode == "arcade" else "brRealistic"
        br = entry.get(br_field)
        br_text = f"BR {br}" if br is not None else "BR ?"
        return (f"[{self._type_label(entry)}] {entry.get('name', uid)} [{uid}]  "
                f"{br_text}  "
                f"{self.index.country_label(entry.get('country', ''))}")

    def _render(self, selected=None):
        for child in self.queue_rows.winfo_children():
            child.destroy()
        self.queue_target_vars = []
        self.queue_max_vars = []
        self._queue_labels = []
        if selected is not None and 0 <= selected < len(self.queue):
            self._focused_queue = selected
        if self._focused_queue is not None and not 0 <= self._focused_queue < len(self.queue):
            self._focused_queue = None
        for index, item in enumerate(self.queue):
            row = ttk.Frame(self.queue_rows)
            row.pack(fill="x", padx=2, pady=3)
            row.columnconfigure(0, weight=1)
            label = ttk.Label(row, text=self._label(item["unit"]), wraplength=260,
                              justify="left")
            label.grid(row=0, column=0, sticky="w")
            label.bind("<Button-1>", lambda _e, i=index: self._focus_queue(i))
            self._queue_labels.append(label)
            var = tk.StringVar(value=str(item["target"]))
            self.queue_target_vars.append(var)
            var.trace_add("write", lambda *_a, i=index, v=var: self._row_target_changed(i, v))
            ttk.Spinbox(row, from_=1, to=NAVAL_PRESENCE_LIMIT, textvariable=var, width=3
                        ).grid(row=0, column=1, padx=(6, 2), sticky="w")
            max_var = tk.StringVar(value=str(item.get("maxSpawns", 0)))
            self.queue_max_vars.append(max_var)
            max_var.trace_add("write", lambda *_a, i=index, v=max_var: self._row_max_changed(i, v))
            ttk.Entry(row, textvariable=max_var, width=6).grid(row=0, column=2, padx=(2, 2), sticky="w")
            ttk.Button(row, text="↑", width=2,
                       command=lambda i=index: self._move(i, -1)
                       ).grid(row=0, column=3, padx=(8, 0))
            ttk.Button(row, text="↓", width=2,
                       command=lambda i=index: self._move(i, 1)
                       ).grid(row=0, column=4, padx=2)
            ttk.Button(row, text="×", width=2,
                       command=lambda i=index: self._remove(i)
                       ).grid(row=0, column=5)
        if self._focused_queue is not None:
            self._paint_queue_focus()
        self._update_total_label()
        self.queue_canvas.update_idletasks()
        self.queue_canvas.configure(scrollregion=self.queue_canvas.bbox("all"))

    def _paint_queue_focus(self):
        for index, label in enumerate(self._queue_labels):
            label.configure(foreground="#1a5379" if index == self._focused_queue else "")

    def _focus_queue(self, index):
        self._focused_queue = index
        self._paint_queue_focus()

    def _update_total_label(self):
        total = sum(int(item.get("target", 0)) for item in self.queue)
        quota = sum(int(item.get("maxSpawns", 0)) for item in self.queue)
        self.total_label.configure(
            text=f"目标在场合计：{total}（不限制总和）；总生成次数合计：{quota}",
            foreground="#1a5379")

    def _row_target_changed(self, index, var):
        text = var.get().strip()
        if text.isdigit() and 1 <= int(text) <= NAVAL_PRESENCE_LIMIT:
            if index < len(self.queue):
                self.queue[index]["target"] = int(text)
                self._update_total_label()

    def _row_max_changed(self, index, var):
        text = var.get().strip()
        if text.isdigit():
            if index < len(self.queue):
                self.queue[index]["maxSpawns"] = int(text)
                self._update_total_label()

    def _sync_targets(self):
        if len(self.queue_target_vars) != len(self.queue) or len(self.queue_max_vars) != len(self.queue):
            return
        for index, (var, max_var, item) in enumerate(
                zip(self.queue_target_vars, self.queue_max_vars, self.queue)):
            text = var.get().strip()
            if not text.isdigit() or not 1 <= int(text) <= NAVAL_PRESENCE_LIMIT:
                raise ValueError(
                    f"队列第 {index + 1} 项“{self._label(item['unit'])}”的目标在场数必须是 1–{NAVAL_PRESENCE_LIMIT} 的整数。")
            max_text = max_var.get().strip()
            if not max_text.isdigit():
                raise ValueError(
                    f"队列第 {index + 1} 项“{self._label(item['unit'])}”的总生成次数必须是非负整数。")
            item["target"] = int(text)
            item["maxSpawns"] = int(max_text)

    def _add_one(self, uid):
        if uid not in {item["unit"] for item in self.queue}:
            self.queue.append({"unit": uid, "target": 1, "maxSpawns": 0})
        self._render()
        self.pane.refresh()

    def _add(self):
        have = {item["unit"] for item in self.queue}
        for uid in self.pane.selected_ids():
            if uid not in have:
                self.queue.append({"unit": uid, "target": 1, "maxSpawns": 0})
                have.add(uid)
        self._render()
        self.pane.refresh()

    def _remove(self, index):
        try:
            self._sync_targets()
        except ValueError:
            pass
        if 0 <= index < len(self.queue):
            del self.queue[index]
        self._render()
        self.pane.refresh()

    def _move(self, index, delta):
        try:
            self._sync_targets()
        except ValueError:
            pass
        other = index + delta
        if not (0 <= index < len(self.queue) and 0 <= other < len(self.queue)):
            return
        self.queue[index], self.queue[other] = self.queue[other], self.queue[index]
        self._render(other)
        self.pane.refresh()

    def _update_fallback_label(self):
        self.fallback_label.configure(
            text=f"当前：{self._label(self.fallback)}" if self.fallback else "当前：未选择")

    def selected_unit_ids(self):
        ids = self.pane.selected_ids()
        if ids:
            return ids
        if self._focused_queue is not None and 0 <= self._focused_queue < len(self.queue):
            return [self.queue[self._focused_queue]["unit"]]
        return []

    def _choose_fallback(self):
        ids = self.selected_unit_ids()
        uid = ids[0] if ids else None
        if uid is None:
            messagebox.showinfo("兜底载具", "请先在左侧选择载具，或点击右侧队列项的名称。", parent=self)
            return
        if uid in {item["unit"] for item in self.queue}:
            messagebox.showerror("兜底载具", "兜底载具不能同时出现在目标队列中；请使用另一个载具。", parent=self)
            return
        self.fallback = uid
        self._update_fallback_label()

    def _after_key(self):
        return dict(self.AFTER_LABELS).get(self.after_var.get(), "hold")

    def _load_entry(self, entry):
        entry = clean_fleet_presence({self.side: entry})[self.side]
        self.initial = entry
        self.queue = [dict(item) for item in entry["queue"]]
        self.fallback = entry.get("fallback", "")
        self.enabled_var.set(bool(entry["enabled"]))
        self.after_var.set(dict((k, v) for v, k in self.AFTER_LABELS)[entry["after"]])
        self.ignore_countries_var.set(bool(entry.get("ignoreRoomCountries", True)))
        self._focused_queue = None
        self._update_fallback_label()
        self._render()
        self.pane.refresh()

    def _current_entry(self):
        return clean_fleet_presence({self.side: {
            "enabled": self.enabled_var.get(), "queue": self.queue,
            "after": self._after_key(), "fallback": self.fallback,
            "ignoreRoomCountries": bool(self.ignore_countries_var.get())}})[self.side]

    def swap_sides(self):
        other = "enemy" if self.side == "ally" else "ally"
        field = getattr(self, "presence_field", "presence")
        presence = self.app.data[self.mode]["fleet"].setdefault(field, clean_fleet_presence())
        presence = clean_fleet_presence(presence)
        current = self._current_entry()
        other_entry = presence.get(other) or clean_fleet_presence({other: {}})[other]
        presence[self.side] = other_entry
        presence[other] = current
        self.app.data[self.mode]["fleet"][field] = presence
        self._load_entry(other_entry)
        if field == "presence":
            for side in (self.side, other):
                update = getattr(self.app, "_update_presence_button", None)
                if callable(update):
                    update(self.mode, side)

    def sync_from_mode(self, source_mode):
        field = getattr(self, "presence_field", "presence")
        source = self.app.data.get(source_mode, {}).get("fleet", {}).get(field, {})
        entry = clean_fleet_presence(source).get(self.side)
        if entry is None:
            entry = clean_fleet_presence({self.side: {}})[self.side]
        self.app.data[self.mode]["fleet"].setdefault(field, clean_fleet_presence())[self.side] = entry
        self._load_entry(entry)
        if field == "presence":
            update = getattr(self.app, "_update_presence_button", None)
            if callable(update):
                update(self.mode, self.side)

    def _accept(self):
        try:
            self._sync_targets()
        except ValueError as exc:
            messagebox.showerror("目标数量无效", str(exc), parent=self)
            return
        if self.enabled_var.get() and not self.queue:
            messagebox.showerror("目标队列", "启用目标在场队列前，请先添加至少一个载具目标。", parent=self)
            return
        if self._after_key() == "fallback" and self.enabled_var.get() and not self.fallback:
            messagebox.showerror("目标队列", "选择“指定载具兜底”时必须先选择兜底载具。", parent=self)
            return
        if self.fallback and self.fallback in {item["unit"] for item in self.queue}:
            messagebox.showerror("目标队列", "兜底载具不能同时出现在目标队列中。", parent=self)
            return
        self.result = clean_fleet_presence({self.side: {
            "enabled": self.enabled_var.get(), "queue": self.queue,
            "after": self._after_key(), "fallback": self.fallback,
            "ignoreRoomCountries": bool(self.ignore_countries_var.get())}})[self.side]
        self.destroy()


class ECSettingsDialog(tk.Toplevel):
    """Editable Naval EC player SP policy and independent AI target queues."""

    def __init__(self, app, index, mode):
        super().__init__(app)
        self.app = app
        self.index = index
        self.mode = mode
        self.title(f"海战无间断 EC 设置 · {dict(MODES)[mode]}")
        self.transient(app)
        self.resizable(False, False)
        section = app.data[mode]["fleet"]
        sp = clean_ec_spawn_points(section.get("ecSpawnPoints"))
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="EC 玩家重生点与对局人数规则", foreground="#1a5379").pack(anchor="w")
        fields = ttk.Frame(body)
        fields.pack(fill="x", pady=(6, 10))
        self.sp_vars = {}
        labels = (
            ("initial", "初始重生点"),
            ("surfaceStep", "舰艇每 BR 档递增"),
            ("surfaceCap", "舰艇价格上限"),
            ("air", "飞机固定价格"),
            ("teamSize", "每边人数（含玩家）"),
        )
        for col, (key, label) in enumerate(labels):
            ttk.Label(fields, text=label).grid(row=0, column=col, sticky="w", padx=(0, 10))
            var = tk.StringVar(value=str(sp[key]))
            self.sp_vars[key] = var
            ttk.Spinbox(fields, from_=1 if key == "teamSize" else 0,
                        to=32 if key == "teamSize" else 100000,
                        increment=1 if key == "teamSize" else 10, width=7,
                        textvariable=var).grid(row=1, column=col, sticky="w", padx=(0, 10), pady=(3, 0))
        ttk.Label(
            body,
            text="最低 BR 的水面舰艇始终免费；纯飞机编队时最低 BR 的飞机免费；其余舰艇按 BR 档差乘以上面的递增，最后受上限限制。"
                 "默认值为 450 / 50 / 450 / 653；每边人数为 1–32（含本地玩家），32 即 32v32（共 64 名，AI 63 名）。",
            foreground="#666666", wraplength=650, justify="left").pack(anchor="w", pady=(0, 12))
        ttk.Label(body, text="EC AI 选择", foreground="#1a5379").pack(anchor="w")
        ttk.Label(
            body,
            text="启用独立 EC 目标队列后，EC 模式使用这里的目标舰艇/飞机；未启用时沿用当前"
                 "街机/历史的海战目标队列或权重 AI；目标列表里可分别设置目标在场数与总生成次数。",
            foreground="#666666", wraplength=650, justify="left").pack(anchor="w", pady=(2, 6))
        self.presence_labels = {}
        presence_row = ttk.Frame(body)
        presence_row.pack(fill="x", pady=(0, 8))
        for side, side_label in SIDES:
            ttk.Label(presence_row, text=f"{side_label}：").pack(side="left")
            status = ttk.Label(presence_row, foreground="#1a5379")
            status.pack(side="left", padx=(0, 8))
            self.presence_labels[side] = status
            ttk.Button(presence_row, text=f"{side_label} AI 目标队列…",
                       command=lambda s=side: self._edit_presence(s)
                       ).pack(side="left", padx=(0, 10))
        ttk.Label(
            body,
            text="打开目标队列后，可按载具类型、国家、BR 和类别筛选，并设置目标在场数与总生成次数（0=无限）；"
                 "目标载具仍需满足当前 EC 房间的合法性。",
            foreground="#666666", wraplength=650, justify="left").pack(anchor="w", pady=(0, 10))
        footer = ttk.Frame(body)
        footer.pack(fill="x", pady=(4, 0))
        ttk.Button(footer, text="确定", command=self._accept).pack(side="right")
        ttk.Button(footer, text="取消", command=self.destroy).pack(side="right", padx=6)
        self._refresh_presence()
        self.bind("<Escape>", lambda _: self.destroy())
        self.update_idletasks()
        self.geometry("690x360")
        self.grab_set()

    def _refresh_presence(self):
        presence = clean_fleet_presence(self.app.data[self.mode]["fleet"].get("ecPresence"))
        for side, _ in SIDES:
            entry = presence[side]
            total = sum(item["target"] for item in entry["queue"])
            if entry["enabled"]:
                text = f"已启用 · {len(entry['queue'])} 项 / 初始在场 {total}"
            elif entry["queue"]:
                text = f"未启用 · {len(entry['queue'])} 项 / 初始在场 {total}"
            else:
                text = "沿用普通 AI 选择"
            self.presence_labels[side].configure(text=text)

    def _edit_presence(self, side):
        section = self.app.data[self.mode]["fleet"]
        entry = clean_fleet_presence(section.get("ecPresence"))[side]
        dialog = PresenceQueueDialog(self.app, self.index, self.mode, side, entry,
                                     presence_field="ecPresence")
        self.wait_window(dialog)
        if getattr(dialog, "result", None) is None:
            self.grab_set()
            return
        section.setdefault("ecPresence", clean_fleet_presence())[side] = dialog.result
        self._refresh_presence()
        self.grab_set()

    def _accept(self):
        values = {}
        for key, var in self.sp_vars.items():
            try:
                value = int(var.get())
            except (TypeError, ValueError):
                messagebox.showerror("海战无间断设置", "重生点必须是非负整数。", parent=self)
                return
            if key == "teamSize":
                if not 1 <= value <= 32:
                    messagebox.showerror("海战无间断设置", "每边人数必须是 1–32（含玩家）。", parent=self)
                    return
            elif not 0 <= value <= 100000:
                messagebox.showerror("海战无间断设置", "重生点必须在 0–100000 之间。", parent=self)
                return
            values[key] = value
        section = self.app.data[self.mode]["fleet"]
        section["ecSpawnPoints"] = clean_ec_spawn_points(values)
        self.app._set_dirty()
        self.app._request_saved_indicators()
        self.destroy()


class VehicleEditor(UnitPickerBase):
    """单个（模式, 兵种, 阵营）的自定义载具列表编辑器。

    左侧为游戏单位目录（可按 ID/名称/国家/BR/类别筛选、排序），右侧为已选载具；
    权重会自动归一化到合计 PICKS_TOTAL（100），支持单行编辑、批量设置、按类别滑条整体缩放。
    """

    PICKS_TOTAL = 100

    def __init__(self, app: App, index: catalog_view.UnitIndex, mode: str, group: str, side: str):
        side_label = dict(SIDES)[side]
        group_label = GROUPS[group]["label"]
        mode_label = dict(MODES)[mode]
        super().__init__(app, index, mode, group, side,
                         title=f"载具列表 — {group_label} / {mode_label} / {side_label}")
        self.app = app
        self.index = index
        self.mode = mode
        self.group = group
        self.side = side
        self.minstate = None
        state_root = getattr(app, "vehicle_editor_state", None)
        if state_root is None:
            state_root = {}
            app.vehicle_editor_state = state_root
        self._state = state_root.setdefault((mode, group, side), {})
        picks = app.data[mode][group]["vehiclePicks"][side]
        self.units: dict[str, float] = dict(picks.get("units", {}))
        self.enabled_var = tk.BooleanVar(value=bool(picks.get("enabled")) and bool(self.units))
        self.allow_experimental_var = tk.BooleanVar(value=bool(picks.get("allowExperimental")))
        self._syncing = False
        self.left_sort = tuple(self._state.get("left_sort", ("id", False)))
        self.right_sort = tuple(self._state.get("right_sort", ("weight", True)))
        self.class_vars: dict[str, tk.DoubleVar] = {}
        self.class_labels: dict[str, ttk.Label] = {}
        self.class_scales: dict[str, ttk.Scale] = {}
        self.class_entry_vars: dict[str, tk.StringVar] = {}
        self.all_groups_var = tk.BooleanVar(
            value=bool(self._state.get("filters", {}).get("all_groups", False)))
        self.active_pool = "ground" if self.group == "army" else "all"
        self._build()
        self._restore_geometry()
        self._normalise_units()
        self._apply_filter_state(self._state.get("filters", {}))
        self._refresh_subtree_choices()
        self.refresh_left()
        self.refresh_right()

    # ── 界面 ────────────────────────────────────────────────────────────
    def _build(self):
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        tk.Checkbutton(top, text="启用此载具列表", variable=self.enabled_var,
                       fg="#b00020", activeforeground="#b00020").pack(side="left")
        hint = ("启用后按列表中的单舰权重抽取，不使用舰种比例。海战飞机请在主界面单独选择。" if self.group == "fleet" else
                "（勾选后 AI 只从本列表抽取，忽略全局类别权重与 BR 窗口；只影响 AI，不影响玩家自己的载具）")
        ttk.Label(top, text=hint,
                  foreground="#666666").pack(side="left", padx=(6, 0))
        ttk.Button(top, text="关闭", command=self.destroy).pack(side="right", padx=4)
        self.common_toolbar(self).pack(fill="x", padx=10, pady=(0, 2))

        flt = ttk.Frame(self, padding=(10, 2))
        flt.pack(fill="x")
        ttk.Label(flt, text="搜索(id/名称)：").pack(side="left")
        self.query_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.query_var, width=22).pack(side="left", padx=(0, 8))
        ttk.Label(flt, text="BR：").pack(side="left")
        self.br_min_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.br_min_var, width=5).pack(side="left")
        ttk.Label(flt, text="–").pack(side="left")
        self.br_max_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.br_max_var, width=5).pack(side="left", padx=(0, 8))
        ttk.Label(flt, text="国家：").pack(side="left")
        self.country_var = tk.StringVar(value="（全部国家）")
        self.country_box = ttk.Combobox(flt, textvariable=self.country_var, state="readonly",
                                        width=18, values=["（全部国家）"] +
                                        [self.index.country_label(k) for k in self.index.country_keys()])
        self.country_box.pack(side="left", padx=(0, 8))
        ttk.Label(flt, text="子树：").pack(side="left")
        self.subtree_var = tk.StringVar(value="（全部子树）")
        self.subtree_box = ttk.Combobox(flt, textvariable=self.subtree_var, state="readonly",
                                        width=14,
                                        values=["（全部子树）"] + self.index.subtree_keys())
        self.subtree_box.pack(side="left", padx=(0, 8))
        ttk.Label(flt, text="类别：").pack(side="left")
        self.kind_var = tk.StringVar(value="（全部类别）")
        self.kind_box = ttk.Combobox(flt, textvariable=self.kind_var, state="readonly", width=10,
                                     values=self._kind_filter_values())
        self.kind_box.pack(side="left", padx=(0, 8))
        self.only_unpicked_var = tk.BooleanVar(value=False)
        tk.Checkbutton(flt, text="只看未选", variable=self.only_unpicked_var).pack(side="left", padx=(0, 6))
        ttk.Button(flt, text="清空筛选", command=self._clear_filters).pack(side="left")
        for var in (self.query_var, self.br_min_var, self.br_max_var):
            var.trace_add("write", lambda *_a: self._filter_changed())
        self.country_var.trace_add("write", lambda *_a: self._country_changed())
        self.subtree_var.trace_add("write", lambda *_a: self._filter_changed())
        self.kind_var.trace_add("write", lambda *_a: self._filter_changed())
        self.only_unpicked_var.trace_add("write", lambda *_a: self._filter_changed())

        flt2 = ttk.Frame(self, padding=(10, 0))
        if self.group != "fleet":
            flt2.pack(fill="x")
        tk.Checkbutton(flt2, text="显示所有载具（陆战列表可加入飞机/直升机）",
                       variable=self.all_groups_var, fg="#b00020",
                       activeforeground="#b00020").pack(side="left")
        ttk.Label(flt2, text="陆战列表中的飞机只会用于 AI 空中槽位；国家限制仍生效",
                  foreground="#b00020").pack(side="left", padx=(6, 0))
        tk.Checkbutton(flt2, text="实验性：记录非标准兵种（当前引擎不支持生成，不会生效）",
                       variable=self.allow_experimental_var, fg="#c00000",
                       activeforeground="#c00000").pack(side="left", padx=(18, 0))
        self.all_groups_var.trace_add("write", lambda *_a: self._all_groups_changed())

        self._build_class_bar()

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=4)
        self.pool_notebook = ttk.Notebook(body)
        self.pool_frames = {}
        pool_defs = self._pool_defs() if self.group == "army" else (("all", "全部载具", ()),)
        for pool, pool_label, _kinds in pool_defs:
            frame = ttk.Frame(self.pool_notebook)
            self.pool_notebook.add(frame, text=pool_label)
            self.pool_frames[pool] = frame
        self.pool_notebook.bind("<<NotebookTabChanged>>", self._on_pool_tab_changed)
        # Each tab owns its own Treeview.  Reparenting one Treeview between
        # Notebook pages produced an empty catalog in some Tk builds.
        self.pool_trees = {}
        for pool, _pool_label, _kinds in pool_defs:
            tree = ttk.Treeview(self.pool_frames[pool],
                                columns=("id", "name", "country", "subtree", "br", "kind"),
                                show="headings", selectmode="extended")
            for col, label, width in (("id", "ID", 175), ("name", "名称", 200),
                                      ("country", "国家", 120), ("subtree", "子树", 90),
                                      ("br", "BR", 50), ("kind", "类别", 65)):
                tree.heading(col, text=label, command=lambda c=col: self._left_header(c))
                tree.column(col, width=width, anchor="w")
            self._attach_tree_scroll(self.pool_frames[pool], tree)
            tree.tag_configure("picked", foreground="#9aa0a6")
            tree.bind("<Double-1>", self._on_left_double)
            tree.bind("<Return>", self._on_left_double)
            self.pool_trees[pool] = tree
        self.left_tree = self.pool_trees[pool_defs[0][0]]
        body.add(self.pool_notebook, weight=3)

        right_frame = ttk.LabelFrame(body, text="已选载具（双击权重列改单行权重；双击名称列或 Delete 移除）", padding=4)
        self.weight_dirty_var = tk.StringVar(value="")
        right_header = ttk.Frame(right_frame)
        right_header.pack(fill="x", pady=(0, 3))
        self.dirty_label = ttk.Label(right_header, textvariable=self.weight_dirty_var,
                                     foreground="#b00020")
        self.dirty_label.pack(side="left")
        ttk.Button(right_header, text="保存", command=self._commit).pack(side="right", padx=2)
        self.right_tree = ttk.Treeview(right_frame, columns=("name", "weight", "percent"),
                                       show="headings", selectmode="extended")
        for col, label, width in (("name", "名称", 230), ("weight", "权重", 100), ("percent", "占比", 80)):
            self.right_tree.heading(col, text=label,
                                    command=lambda c=col: self._right_header(c))
            self.right_tree.column(col, width=width, anchor="w")
        self._attach_tree_scroll(right_frame, self.right_tree)
        self.right_tree.tag_configure("even", background="#f6f7f8")
        self.right_tree.bind("<Double-1>", self._on_right_double)
        self.right_tree.bind("<Delete>", lambda _e: self._remove_selected())
        body.add(right_frame, weight=2)

        actions = ttk.Frame(self, padding=(10, 2))
        actions.pack(fill="x")
        ttk.Button(actions, text="添加 →", command=self._add_selected).pack(side="left", padx=2)
        ttk.Button(actions, text="← 移除", command=self._remove_selected).pack(side="left", padx=2)
        ttk.Button(actions, text="清空列表", command=self._clear).pack(side="left", padx=2)
        ttk.Button(actions, text="均分选中", command=self._equalize_selected).pack(side="left", padx=(14, 2))
        ttk.Button(actions, text="均分全部", command=self._equalize_all).pack(side="left", padx=2)
        ttk.Button(actions, text="全选目录", command=self._select_all_left).pack(side="right", padx=2)
        ttk.Button(actions, text="反选目录", command=self._invert_left_selection).pack(side="right", padx=2)

        bottom = ttk.Frame(self, padding=(10, 6))
        bottom.pack(side="bottom", fill="x")
        ttk.Label(bottom, text="设置选中权重（自动归一化到 100）：").pack(side="left")
        self.weight_var = tk.StringVar(value="10")
        ttk.Entry(bottom, textvariable=self.weight_var, width=8).pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="应用", command=self._set_weight).pack(side="left")
        self.progress = ttk.Progressbar(bottom, maximum=self.PICKS_TOTAL, value=0, length=180)
        self.progress.pack(side="left", padx=(18, 8))
        self.count_label = ttk.Label(bottom, text="")
        self.count_label.pack(side="left")

    def _on_pool_tab_changed(self, _event=None):
        if not hasattr(self, "pool_notebook"):
            return
        current = self.pool_notebook.index("current")
        pool = list(self.pool_frames)[current]
        self.active_pool = pool
        self.left_tree = self.pool_trees[pool]
        self.refresh_left()
        self.refresh_right()

    def _attach_tree_scroll(self, parent, tree):
        xscroll = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        yscroll = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        tree.configure(xscrollcommand=xscroll.set, yscrollcommand=yscroll.set)
        tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        xscroll.pack(side="bottom", fill="x")

    def _restore_geometry(self):
        geometry = self._state.get("geometry")
        if geometry:
            try:
                self.geometry(geometry)
                return
            except tk.TclError:
                pass
        self.geometry("1240x780")

    # ── 类别权重滑条 ────────────────────────────────────────────────────
    def _pool_defs(self):
        """陆战列表把地面和空中分成两个独立权重池，各归一化到 100。"""
        if self.group == "army":
            return (("ground", "地面载具", GROUPS["army"]["kinds"]),
                    ("air", "空中载具", GROUPS["aviation"]["kinds"]))
        return (("all", "载具", GROUPS[self.group]["kinds"]),)

    def _pool_of(self, uid):
        if self.group != "army":
            return "all"
        group = self.index.group_of(uid)
        if group == "army":
            return "ground"
        if group == "aviation":
            return "air"
        return "all"

    def _all_kinds(self):
        return [kind for _pool, _label, kinds in self._pool_defs() for kind, _ in kinds]

    def _kind_label(self, kind):
        for _pool, _label, kinds in self._pool_defs():
            for key, label in kinds:
                if key == kind:
                    return label
        return "步兵武器" if kind == "human" else (kind or "其他")

    def _kind_filter_values(self):
        values = ["（全部类别）"] + [self._kind_label(kind) for kind in self._all_kinds()]
        if self.all_groups_var.get() and "步兵武器" not in values:
            values.append("步兵武器")
        return values

    def _all_groups_changed(self):
        if self.kind_var.get() not in self._kind_filter_values():
            self.kind_var.set("（全部类别）")
        self.kind_box.configure(values=self._kind_filter_values())
        self.refresh_left()
        self._remember_filter()

    def _kind_display(self, kind):
        return self._kind_label(kind)

    def _build_class_bar(self):
        fleet = self.group == "fleet"
        title = "按舰种调整已选舰艇权重（合计 100）" if fleet else "按载具类别调整权重（地面/空中各自归一化到 100）"
        box = ttk.LabelFrame(self, text=title,
                             padding=(8, 4))
        box.pack(fill="x", padx=10, pady=(4, 2))
        for _pool, pool_label, kinds in self._pool_defs():
            pool_row = ttk.Frame(box)
            pool_row.pack(fill="x", pady=(1, 0))
            if not fleet:
                ttk.Label(pool_row, text=pool_label, width=7).pack(side="left", padx=(0, 6))
            for idx, (kind, kind_label) in enumerate(kinds):
                cell = ttk.Frame(pool_row)
                if fleet:
                    cell.grid(row=idx // 3, column=idx % 3, sticky="w", padx=(0, 12), pady=1)
                else:
                    cell.pack(side="left", padx=(0, 8))
                ttk.Label(cell, text=kind_label, width=9 if fleet else 6).pack(side="left")
                var = tk.DoubleVar(value=0.0)
                scale = ttk.Scale(cell, from_=0, to=100, variable=var, length=72,
                                  state="disabled", command=lambda _v, k=kind: self._on_class_slider(k))
                scale.pack(side="left")
                entry_var = tk.StringVar(value="0.0")
                entry = ttk.Entry(cell, textvariable=entry_var, width=5, justify="right")
                entry.pack(side="left", padx=(3, 0))
                entry.bind("<Return>", lambda _e, k=kind: self._confirm_class_share(k))
                ttk.Button(cell, text="确认", width=4,
                           command=lambda k=kind: self._confirm_class_share(k)
                           ).pack(side="left", padx=(2, 0))
                self.class_vars[kind] = var
                self.class_entry_vars[kind] = entry_var
                self.class_labels[kind] = ttk.Label(cell, text="")
                self.class_scales[kind] = scale
        ttk.Button(box, text="按类别均分（各池）", command=self._equalize_classes).pack(side="right")

    def _sync_class_sliders(self):
        self._syncing = True
        try:
            for pool, _label, kinds in self._pool_defs():
                totals = {kind: 0.0 for kind, _ in kinds}
                for uid, weight in self.units.items():
                    if self._pool_of(uid) != pool:
                        continue
                    kind = self._kind_of(uid)
                    if kind in totals:
                        totals[kind] += float(weight)
                grand = sum(totals.values())
                for kind, _ in kinds:
                    share = totals[kind] * 100.0 / grand if grand > 0 else 0.0
                    self.class_vars[kind].set(round(share, 1))
                    entry = self.class_entry_vars.get(kind)
                    if entry is not None:
                        entry.set(f"{share:.1f}")
                    self.class_scales[kind].configure(state="normal" if totals[kind] > 0 else "disabled")
        finally:
            self._syncing = False

    def _confirm_class_share(self, kind):
        if kind not in self.class_vars:
            return
        text = str(self.class_entry_vars[kind].get()).strip().replace("%", "")
        try:
            value = float(text)
        except ValueError:
            value = None
        if value is None or value < 0 or value != value:
            self.class_entry_vars[kind].set(f"{self.class_vars[kind].get():.1f}")
            self.app.status_var.set("类别百分比输入无效：请输入 ≥0 的数字")
            return
        self._syncing = True
        try:
            self.class_vars[kind].set(value)
        finally:
            self._syncing = False
        self._apply_class_shares()
        self.app._set_dirty()
        self.app.status_var.set("已按输入百分比归一化到 100（未保存）")

    def _on_class_slider(self, _kind=None):
        if self._syncing or not self.units:
            return
        self._apply_class_shares()

    def _apply_class_shares(self):
        for pool, _label, kinds in self._pool_defs():
            classes = {}
            for uid in self.units:
                if self._pool_of(uid) != pool:
                    continue
                kind = self._kind_of(uid)
                if kind in self.class_vars:
                    classes.setdefault(kind, []).append(uid)
            if not classes:
                continue
            shares = {kind: max(0.0, float(self.class_vars[kind].get())) for kind in classes}
            total_share = sum(shares.values())
            if total_share <= 0:
                shares = {kind: 1.0 for kind in classes}
                total_share = float(len(classes))
            for kind, uids in classes.items():
                target = self.PICKS_TOTAL * shares[kind] / total_share
                current = sum(float(self.units[uid]) for uid in uids)
                if current <= 0:
                    for uid in uids:
                        self.units[uid] = target / len(uids)
                else:
                    for uid in uids:
                        self.units[uid] = float(self.units[uid]) * target / current
        self._normalise_units()
        self.refresh_right(sync_sliders=False)
        self._sync_class_sliders()
        self.app._set_dirty()

    def _equalize_classes(self):
        self._syncing = True
        try:
            for _pool, _label, kinds in self._pool_defs():
                present = [kind for kind, _ in kinds if self._kind_count(kind) > 0]
                share = 100.0 / len(present) if present else 0.0
                for kind, _ in kinds:
                    self.class_vars[kind].set(share if kind in present else 0.0)
        finally:
            self._syncing = False
        self._apply_class_shares()

    # ── 刷新/筛选 ───────────────────────────────────────────────────────
    def _kind_of(self, uid):
        return self.index.by_id.get(uid, {}).get("kind", "")

    def _kind_count(self, kind):
        return sum(1 for uid in self.units if self._kind_of(uid) == kind)

    def _current_country(self):
        label = self.country_var.get()
        if not label or label == "（全部国家）":
            return ""
        for key in self.index.country_keys():
            if self.index.country_label(key) == label:
                return key
        return ""

    def _current_subtree(self):
        label = self.subtree_var.get()
        if not label or label == "（全部子树）":
            return ""
        return label

    def _current_kind(self):
        label = self.kind_var.get()
        if not label or label == "（全部类别）":
            return ""
        if label == "步兵武器":
            return "human"
        return next((kind for kind in self._all_kinds() if self._kind_label(kind) == label), "")

    def _filter_changed(self):
        self.refresh_left()
        self._remember_filter()

    def _clear_filters(self):
        self._syncing = True
        try:
            self.query_var.set("")
            self.br_min_var.set("")
            self.br_max_var.set("")
            self.country_var.set("（全部国家）")
            self.subtree_var.set("（全部子树）")
            self.kind_var.set("（全部类别）")
            self.only_unpicked_var.set(False)
            self.all_groups_var.set(False)
        finally:
            self._syncing = False
        self.refresh_left()
        self._remember_filter()

    def _filter_state(self):
        return {"query": self.query_var.get(), "br_min": self.br_min_var.get(),
                "br_max": self.br_max_var.get(), "country": self.country_var.get(),
                "subtree": self.subtree_var.get(),
                "kind": self.kind_var.get(), "only_unpicked": bool(self.only_unpicked_var.get()),
                "all_groups": bool(self.all_groups_var.get())}

    def _apply_filter_state(self, state):
        if not isinstance(state, dict):
            return
        self.query_var.set(state.get("query", ""))
        self.br_min_var.set(state.get("br_min", ""))
        self.br_max_var.set(state.get("br_max", ""))
        if state.get("country"):
            self.country_var.set(state["country"])
        if state.get("subtree"):
            self.subtree_var.set(state["subtree"])
        if state.get("kind"):
            self.kind_var.set(state["kind"])
        self.only_unpicked_var.set(bool(state.get("only_unpicked", False)))
        self.all_groups_var.set(self.group != "fleet" and bool(state.get("all_groups", False)))

    def _remember_filter(self):
        self._state["filters"] = self._filter_state()
        self._state["left_sort"] = tuple(self.left_sort)
        self._state["right_sort"] = tuple(self.right_sort)

    def refresh_left(self):
        self.left_tree.delete(*self.left_tree.get_children())
        try:
            br_min = parse_br_text(self.br_min_var.get())
            br_max = parse_br_text(self.br_max_var.get())
        except ValueError:
            br_min = br_max = None
        if br_min is None and br_max is not None:
            br_min = 1.0
        if br_max is None and br_min is not None:
            br_max = 20.0
        all_groups = self.group != "fleet" and self.all_groups_var.get()
        if self.group == "army":
            group_filter = "" if all_groups else ("army" if self.active_pool == "ground" else "aviation")
        else:
            # Air/custom-battle lists must never fall back to the whole catalog:
            # the old "" filter showed ground SPAA/attackers inside the air list.
            group_filter = "aviation" if self.group in ("aviation", "helicopters") else self.group
        entries = self.index.search(query=self.query_var.get(), br_min=br_min, br_max=br_max,
                                    country=self._current_country(),
                                    subtree=self._current_subtree(),
                                    kind=self._current_kind(),
                                    mode=self.mode,
                                    group=group_filter,
                                    all_groups=all_groups)
        if self.only_unpicked_var.get():
            entries = [entry for entry in entries if entry["id"] not in self.units]
        key, reverse = self.left_sort
        br_field = "brArcade" if self.mode == "arcade" else "brRealistic"

        def sort_key(entry):
            if key == "name":
                return (entry.get("name", ""), entry["id"])
            if key == "country":
                return (entry.get("country", ""), entry["id"])
            if key == "subtree":
                return (entry.get("subtree", ""), entry["id"])
            if key == "br":
                value = entry.get(br_field)
                return (value is None, value or 0.0, entry["id"])
            if key == "kind":
                return (entry.get("kind", ""), entry["id"])
            return (entry["id"],)

        entries.sort(key=sort_key, reverse=reverse)
        for entry in entries:
            self.left_tree.insert(
                "", "end", iid=entry["id"],
                values=(entry["id"], entry["name"],
                        self.index.country_label(entry["country"]),
                        entry.get("subtree", "主科技树"),
                        entry.get(br_field) or "",
                        self._kind_display(entry.get("kind"))),
                tags=("picked",) if entry["id"] in self.units else ())
        self._update_count()

    def refresh_right(self, sync_sliders=True):
        if not self.weight_dirty_var.get():
            self._normalise_units()
        self.right_tree.delete(*self.right_tree.get_children())
        key, reverse = self.right_sort
        if key == "name":
            rows = sorted(self.units.items(),
                          key=lambda kv: (self.index.by_id.get(kv[0], {}).get("name", kv[0]), kv[0]),
                          reverse=reverse)
        elif key == "percent":
            rows = sorted(self.units.items(), key=lambda kv: (float(kv[1]), kv[0]), reverse=reverse)
        else:
            rows = sorted(self.units.items(), key=lambda kv: (float(kv[1]), kv[0]), reverse=reverse)
        for index, (uid, weight) in enumerate(rows):
            if self.group == "army" and self._pool_of(uid) != self.active_pool:
                continue
            entry = self.index.by_id.get(uid, {})
            pool_total = sum(float(v) for other, v in self.units.items()
                             if self._pool_of(other) == self._pool_of(uid))
            percent = float(weight) * 100.0 / pool_total if pool_total > 0 else 0.0
            name = entry.get("name", uid)
            subtree = entry.get("subtree") or "主科技树"
            if subtree != "主科技树":
                name = f"{name} [{subtree}]"
            if entry.get("kind") == "human":
                name = f"{name}（步兵武器）"
            self.right_tree.insert("", "end", iid=uid,
                                   values=(name, int(weight), f"{percent:.1f}%"),
                                   tags=("even",) if index % 2 else ())
        if sync_sliders:
            self._sync_class_sliders()
        self._update_count()

    def _update_count(self):
        if self.group == "army":
            ground = sum(float(v) for uid, v in self.units.items() if self._pool_of(uid) == "ground")
            air = sum(float(v) for uid, v in self.units.items() if self._pool_of(uid) == "air")
            self.count_label.configure(
                text=f"已选 {len(self.units)} 项 · 地面 {ground:.0f}/100 · 空中 {air:.0f}/100")
            self.progress.configure(value=ground)
        else:
            total = sum(float(value) for value in self.units.values()) if self.units else 0.0
            self.count_label.configure(
                text=f"已选 {len(self.units)} 辆 · 合计 {total:.0f}（自动归一化到 100）")
            self.progress.configure(value=total)

    def _left_header(self, column):
        current, reverse = self.left_sort
        self.left_sort = (column, not reverse) if current == column else (column, False)
        self.refresh_left()
        self._remember_filter()

    def _right_header(self, column):
        current, reverse = self.right_sort
        self.right_sort = (column, not reverse) if current == column else (column, False)
        self.refresh_right(sync_sliders=False)

    # ── 归一化 ──────────────────────────────────────────────────────────
    def _normalise_units(self):
        if not self.units:
            return
        def scale_pool(pool):
            values = {}
            for uid, value in self.units.items():
                if self._pool_of(uid) != pool:
                    continue
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                if number > 0:
                    values[uid] = number
            if not values:
                return
            total = sum(values.values())
            raw = {uid: number * self.PICKS_TOTAL / total for uid, number in values.items()}
            scaled = {uid: int(number) for uid, number in raw.items()}
            diff = self.PICKS_TOTAL - sum(scaled.values())
            if diff:
                order = sorted(raw, key=lambda uid: (raw[uid] - scaled[uid], uid), reverse=True)
                for index in range(diff):
                    scaled[order[index % len(order)]] += 1
            self.units.update(scaled)
        for pool, _label, _kinds in self._pool_defs():
            scale_pool(pool)

# ── 编辑操作 ────────────────────────────────────────────────────────
    def _parse_weight(self):
        try:
            value = float(self.weight_var.get().strip())
        except (TypeError, ValueError):
            raise ValueError(f"无效的权重数值：{self.weight_var.get()!r}")
        if value <= 0:
            raise ValueError("权重必须大于 0")
        return round(value, 1)

    def _on_left_double(self, _event=None):
        added = False
        try:
            weight = self._parse_weight()
        except ValueError:
            weight = 10.0
        for iid in self.left_tree.selection():
            if iid not in self.units:
                self.units[iid] = weight
                added = True
        if added:
            self.refresh_left()
            self.refresh_right()

    def _on_right_double(self, event=None):
        if event is not None:
            iid = self.right_tree.identify_row(event.y)
            column = self.right_tree.identify_column(event.x)
            if iid and column == "#2":
                self._edit_weight_cell(iid)
                return
        removed = False
        for iid in self.right_tree.selection():
            if iid in self.units:
                del self.units[iid]
                removed = True
        if removed:
            self.refresh_left()
            self.refresh_right()

    def _set_save_state(self, text, saved=False):
        self.weight_dirty_var.set(text)
        if hasattr(self, "dirty_label"):
            self.dirty_label.configure(foreground="#1b7f3a" if saved else "#b00020")

    def _update_right_row(self, uid):
        entry = self.index.by_id.get(uid, {})
        weight = float(self.units.get(uid, 0))
        pool_total = sum(float(v) for other, v in self.units.items()
                         if self._pool_of(other) == self._pool_of(uid))
        percent = weight * 100.0 / pool_total if pool_total > 0 else 0.0
        name = entry.get("name", uid)
        subtree = entry.get("subtree") or "主科技树"
        if subtree != "主科技树":
            name = f"{name} [{subtree}]"
        if entry.get("kind") == "human":
            name = f"{name}（步兵武器）"
        if self.right_tree.exists(uid):
            self.right_tree.item(uid, values=(name, int(weight), f"{percent:.1f}%"))
        self._update_count()

    def _refresh_subtree_choices(self):
        country = self._current_country()
        values = ["（全部子树）"] + self.index.subtree_keys(country)
        self.subtree_box.configure(values=values)
        if self.subtree_var.get() not in values:
            self.subtree_var.set("（全部子树）")

    def _country_changed(self):
        self._refresh_subtree_choices()
        self._filter_changed()

    def _edit_weight_cell(self, uid):
        if uid not in self.units:
            return
        bbox = self.right_tree.bbox(uid, "weight")
        if not bbox:
            return
        x, y, width, height = bbox
        entry = tk.Entry(self.right_tree, justify="center")
        entry.insert(0, str(self.units.get(uid, 10)))
        entry.place(x=x, y=y, width=width, height=height)
        entry.focus_set()
        entry.select_range(0, "end")

        def finish(save):
            if not entry.winfo_exists():
                return
            value = entry.get()
            entry.destroy()
            if not save:
                return
            try:
                number = float(value)
                if number <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("权重无效", "权重必须是大于 0 的数字", parent=self)
                return
            self.units[uid] = number
            self._set_save_state("权重修改未保存（点「保存」一次性保存）")
            for other in list(self.units):
                if self.right_tree.exists(other):
                    self._update_right_row(other)

        entry.bind("<Return>", lambda _e: finish(True))
        entry.bind("<Escape>", lambda _e: finish(False))
        entry.bind("<FocusOut>", lambda _e: finish(True))

    def _add_selected(self):
        try:
            weight = self._parse_weight()
        except ValueError as exc:
            messagebox.showerror("权重无效", str(exc), parent=self)
            return
        added = 0
        for uid in self.left_tree.selection():
            if uid not in self.units:
                self.units[uid] = weight
                added += 1
        if added:
            self.refresh_left()
            self.refresh_right()

    def _remove_selected(self):
        removed = False
        for uid in self.right_tree.selection():
            if uid in self.units:
                del self.units[uid]
                removed = True
        if removed:
            self.refresh_left()
            self.refresh_right()

    def _clear(self):
        if self.units and messagebox.askyesno("清空", "清空当前列表？", parent=self):
            self.units.clear()
            self.refresh_left()
            self.refresh_right()

    def _set_weight(self):
        try:
            weight = self._parse_weight()
        except ValueError as exc:
            messagebox.showerror("权重无效", str(exc), parent=self)
            return
        changed = False
        for uid in self.right_tree.selection():
            if uid in self.units:
                self.units[uid] = weight
                changed = True
        if changed:
            self.refresh_left()
            self.refresh_right()

    def _equalize_selected(self):
        selected = [uid for uid in self.right_tree.selection() if uid in self.units]
        if not selected:
            return
        total = sum(float(self.units[uid]) for uid in selected)
        share = total / len(selected) if total > 0 else self.PICKS_TOTAL / max(1, len(self.units))
        for uid in selected:
            self.units[uid] = share
        self.refresh_left()
        self.refresh_right()

    def _equalize_all(self):
        if not self.units:
            return
        share = self.PICKS_TOTAL / len(self.units)
        for uid in self.units:
            self.units[uid] = share
        self.refresh_left()
        self.refresh_right()

    def _swap_with_other(self):
        self._confirm_swap()

    def selected_unit_ids(self):
        selected = list(self.right_tree.selection())
        if selected:
            return selected
        if getattr(self, "left_tree", None) is not None:
            return list(self.left_tree.selection())
        return []

    def _current_picks(self):
        previous = self.app.data[self.mode][self.group]["vehiclePicks"].get(self.side) or {}
        return {
            "enabled": bool(self.enabled_var.get()) and bool(self.units),
            "units": {uid: float(weight) for uid, weight in self.units.items()},
            "allowExperimental": bool(self.allow_experimental_var.get()),
            "ignoreRoomCountries": bool(previous.get("ignoreRoomCountries")),
        }

    def _load_picks(self, picks):
        picks = picks if isinstance(picks, dict) else {}
        units = picks.get("units") if isinstance(picks.get("units"), dict) else {}
        self.units = {uid: float(weight) for uid, weight in units.items()
                      if isinstance(uid, str)}
        self.enabled_var.set(bool(picks.get("enabled")) and bool(self.units))
        self.allow_experimental_var.set(bool(picks.get("allowExperimental")))
        self._normalise_units()
        self.refresh_left()
        self.refresh_right()

    def _refresh_pick_ui(self, sides):
        for side in sides:
            picks = self.app.data[self.mode][self.group]["vehiclePicks"].get(side) or {}
            enable = self.app.pick_enable_vars.get((self.mode, self.group, side))
            if enable is not None:
                enable.set(bool(picks.get("enabled")))
            ignore = self.app.ignore_country_vars.get((self.mode, self.group, side))
            if ignore is not None:
                ignore.set(bool(picks.get("ignoreRoomCountries")))
            self.app._update_picks_button(self.mode, self.group, side)

    def swap_sides(self):
        other = "enemy" if self.side == "ally" else "ally"
        picks = self.app.data[self.mode][self.group]["vehiclePicks"]
        current = self._current_picks()
        other_picks = picks.get(other) or {}
        picks[self.side] = copy.deepcopy(other_picks)
        picks[other] = current
        self._load_picks(picks[self.side])
        self._refresh_pick_ui((self.side, other))

    def sync_from_mode(self, source_mode):
        source = (self.app.data.get(source_mode, {}).get(self.group, {})
                  .get("vehiclePicks", {}).get(self.side) or {})
        previous = self.app.data[self.mode][self.group]["vehiclePicks"].get(self.side) or {}
        units = source.get("units") if isinstance(source.get("units"), dict) else {}
        picks = {
            "enabled": bool(source.get("enabled")) and bool(units),
            "units": copy.deepcopy(units),
            "allowExperimental": bool(source.get("allowExperimental")),
            "ignoreRoomCountries": bool(previous.get("ignoreRoomCountries")),
        }
        self.app.data[self.mode][self.group]["vehiclePicks"][self.side] = picks
        self._load_picks(picks)
        self._refresh_pick_ui((self.side,))

    def _select_all_left(self):
        self.left_tree.selection_set(self.left_tree.get_children())

    def _invert_left_selection(self):
        selected = set(self.left_tree.selection())
        self.left_tree.selection_set([iid for iid in self.left_tree.get_children()
                                      if iid not in selected])

    def _commit(self):
        self._normalise_units()
        changed = False
        for kind, entry_var in self.class_entry_vars.items():
            text = str(entry_var.get()).strip().replace("%", "")
            try:
                value = float(text)
            except ValueError:
                continue
            if value >= 0 and value == value and abs(value - self.class_vars[kind].get()) > 1e-9:
                self.class_vars[kind].set(value)
                changed = True
        if changed:
            self._apply_class_shares()
        self._normalise_units()
        self._remember_filter()
        standard = set(self._all_kinds())
        nonstandard = [uid for uid in self.units if self._kind_of(uid) not in standard]
        allow_experimental = bool(self.allow_experimental_var.get())
        if nonstandard and allow_experimental:
            if not messagebox.askyesno(
                    "实验性非标准兵种",
                    f"列表中有 {len(nonstandard)} 个非标准兵种（如步兵武器）。\n"
                    "当前引擎不支持生成这些单位（会报 unsupported spawn vehicle class）。\n"
                    "勾选实验性只会保存配置，不会让 AI 实际使用。仍要保存吗？",
                    parent=self):
                return
        elif nonstandard and not messagebox.askyesno(
                "含非标准兵种",
                f"列表中有 {len(nonstandard)} 个非标准兵种（如步兵武器）。\n"
                "当前 AI 选车逻辑会过滤掉它们，实际对局可能不会出现。仍要保存吗？",
                parent=self):
            return
        enabled = self.enabled_var.get() and bool(self.units)
        previous = self.app.data[self.mode][self.group]["vehiclePicks"].get(self.side) or {}
        self.app.data[self.mode][self.group]["vehiclePicks"][self.side] = {
            "enabled": enabled, "units": dict(self.units),
            "allowExperimental": allow_experimental,
            "ignoreRoomCountries": bool(previous.get("ignoreRoomCountries"))}
        self.app._update_picks_button(self.mode, self.group, self.side)
        self.app._set_dirty()
        self._set_save_state("已保存", saved=True)
        # Keep the editor open so the saved normalized values remain visible.
        self.refresh_left()
        self.refresh_right()
        self.app.status_var.set("载具列表已保存（窗口保持打开）")

    def destroy(self):
        try:
            self._state["geometry"] = self.geometry()
            self._remember_filter()
        except Exception:  # noqa: BLE001
            pass
        super().destroy()


class MatchPresetSaveDialog(tk.Toplevel):
    """选择 6 个 (模式,兵种) 各自关联的载具预设文件名，然后保存对局预设。"""

    def __init__(self, app: App):
        super().__init__(app)
        self.app = app
        self.title("保存对局预设")
        self.geometry("760x560")
        self.minsize(680, 480)
        directory = presets_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.presets_dir = directory
        self.vars: dict[tuple[str, str], tk.StringVar] = {}
        self.boxes: dict[tuple[str, str], ttk.Combobox] = {}
        self._build()

    def _veh_options(self, mode, group):
        names = list_veh_presets(self.presets_dir, mode, group)
        return ["（不关联）"] + names

    def _build(self):
        info = ttk.Label(
            self, padding=(10, 8), wraplength=720,
            text="为每个 模式/兵种 选择要关联的载具预设（presets 目录）。留空不关联；"
                 "保存时可勾选同步覆盖所选载具预设。")
        info.pack(fill="x")
        body = ttk.Frame(self, padding=(10, 4))
        body.pack(fill="both", expand=True)
        for row, (mode, _) in enumerate(MODES):
            for col, (group, meta) in enumerate(GROUPS.items()):
                cell = ttk.Frame(body, padding=(4, 4))
                cell.grid(row=row, column=col, sticky="nsew")
                cell.columnconfigure(0, weight=1)
                ttk.Label(cell, text=f"{meta['label']} · {dict(MODES)[mode]}").grid(row=0, column=0, sticky="w")
                var = tk.StringVar(value="（不关联）")
                self.vars[(mode, group)] = var
                box = ttk.Combobox(cell, textvariable=var, state="readonly", width=24,
                                   values=self._veh_options(mode, group))
                box.grid(row=1, column=0, sticky="ew")
                self.boxes[(mode, group)] = box
                ttk.Button(cell, text="另存当前列表…",
                           command=lambda m=mode, g=group: self._save_new(m, g)
                           ).grid(row=2, column=0, sticky="w", pady=(4, 0))
        for index in range(3):
            body.columnconfigure(index, weight=1)
        self.sync_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(self, text="保存时把当前列表同步写入所选载具预设（覆盖前自动备份 .bak）",
                        variable=self.sync_var).pack(fill="x", padx=10, pady=(6, 0))
        bar = ttk.Frame(self, padding=(10, 8))
        bar.pack(fill="x")
        ttk.Button(bar, text="确定", command=self._commit).pack(side="right", padx=4)
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right", padx=4)
        for (mode, group), var in self.vars.items():
            remembered = self.app.veh_presets.get(mode, {}).get(group)
            if remembered and remembered in self._veh_options(mode, group):
                var.set(remembered)

    def _save_new(self, mode, group):
        mode_label = dict(MODES)[mode]
        group_label = GROUPS[group]["label"]
        default = f"{mode_label}-{group_label}.veh.json"
        path = filedialog.asksaveasfilename(
            title=f"保存载具预设（{group_label} · {mode_label}）",
            initialdir=str(self.presets_dir), initialfile=default,
            defaultextension=".veh.json",
            filetypes=[("载具预设", "*.veh.json"), ("JSON 预设", "*.json"), ("所有文件", "*.*")],
            parent=self)
        if not path:
            return
        try:
            saved = save_veh_preset_scoped(path, self.app.data, mode, group)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self.app.veh_presets[mode][group] = Path(saved).name
        self.boxes[(mode, group)].configure(values=self._veh_options(mode, group))
        self.vars[(mode, group)].set(Path(saved).name)

    def _commit(self):
        path = filedialog.asksaveasfilename(
            title="保存对局预设", initialdir=str(self.presets_dir),
            initialfile="我的对局.match.json", defaultextension=".match.json",
            filetypes=[("对局预设", "*.match.json"), ("JSON 预设", "*.json"), ("所有文件", "*.*")],
            parent=self)
        if not path:
            return
        veh = {}
        for mode, _ in MODES:
            veh[mode] = {}
            for group in GROUPS:
                choice = self.vars[(mode, group)].get()
                veh[mode][group] = None if choice == "（不关联）" else choice
        try:
            if self.sync_var.get():
                for mode, _ in MODES:
                    for group in GROUPS:
                        name = veh[mode][group]
                        if not name:
                            continue
                        target = self.presets_dir / name
                        if target.exists():
                            stamp = datetime_stamp()
                            target.replace(target.with_name(f"{target.name}.bak-{stamp}"))
                        save_veh_preset_scoped(target, self.app.data, mode, group)
            saved = save_match_preset(path, self.app.data, veh, self.app.match_bot_count,
                                      self.app.map_choice)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self.app.veh_presets = veh
        messagebox.showinfo("已保存", f"对局预设已写入：\n{saved}", parent=self)
        self.destroy()


def datetime_stamp() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y%m%d-%H%M%S")


class CruiseAltitudesDialog(tk.Toplevel):
    AIRCRAFT = (("fighter", "战斗机"), ("assault", "攻击机"), ("bomber", "轰炸机"))
    MIN_HEIGHT = 500
    MAX_HEIGHT = 10000

    @classmethod
    def _valid_range(cls, low, high):
        return cls.MIN_HEIGHT <= low <= high <= cls.MAX_HEIGHT

    @classmethod
    def read_config(cls, path: Path):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return {}, ""
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return {}, "现有高度配置格式无效；仅点「保存」才会替换它。"
        valid, invalid = {}, []
        for key, label in cls.AIRCRAFT:
            if key not in data:
                continue
            pair = data[key]
            if (isinstance(pair, list) and len(pair) == 2
                    and all(type(value) is int for value in pair) and cls._valid_range(*pair)):
                valid[key] = pair
            else:
                invalid.append(label)
        warning = (f"{'、'.join(invalid)}的已存范围无效，已留空；仅点「保存」才会改写文件。"
                   if invalid else "")
        return valid, warning

    @classmethod
    def parse_ranges(cls, fields):
        data = {}
        for key, label in cls.AIRCRAFT:
            low_text, high_text = (text.strip() for text in fields[key])
            if not low_text and not high_text:
                continue
            if not low_text or not high_text:
                raise ValueError(f"{label}：请同时填写最低和最高高度，或两项都留空。")
            try:
                low, high = int(low_text), int(high_text)
            except ValueError:
                raise ValueError(f"{label}：请输入整数米。") from None
            if not cls._valid_range(low, high):
                raise ValueError(f"{label}：两项须为 {cls.MIN_HEIGHT}–{cls.MAX_HEIGHT} 米，且最低不高于最高。")
            data[key] = [low, high]
        return data

    def __init__(self, app: App, config_path: Path, data, warning):
        super().__init__(app)
        self.config_path = config_path
        self.title("AI巡航高度")
        self.transient(app)
        self.resizable(False, False)
        self.bind("<Escape>", lambda _event: self.destroy())

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, justify="left", wraplength=440,
                  text="仅影响固定翼空战遭遇战中的 AI，不影响陆战历史中的飞机。\n"
                       f"高度以距地高度（AGL，米）计；每类填写 {self.MIN_HEIGHT}–{self.MAX_HEIGHT} 的整数，最低不高于最高。\n"
                       "同一类两项都留空时，使用后端默认值。点「保存」后，从下一局起生效。"
                  ).pack(anchor="w")

        grid = ttk.Frame(body)
        grid.pack(anchor="w", pady=10)
        ttk.Label(grid, text="机种").grid(row=0, column=0, sticky="w")
        ttk.Label(grid, text="最低（米）").grid(row=0, column=1, padx=8)
        ttk.Label(grid, text="最高（米）").grid(row=0, column=2, padx=8)
        self.fields = {}
        entries = []
        for row, (key, label) in enumerate(self.AIRCRAFT, start=1):
            ttk.Label(grid, text=label).grid(row=row, column=0, sticky="w", pady=3)
            variables = tuple(tk.StringVar(self, value=str(value)) for value in data.get(key, ("", "")))
            self.fields[key] = variables
            for column, var in enumerate(variables, start=1):
                entry = ttk.Entry(grid, textvariable=var, width=10)
                entry.grid(row=row, column=column, padx=8, pady=3)
                entries.append(entry)
        if warning:
            ttk.Label(body, text=warning, wraplength=440, foreground="#a05000"
                      ).pack(anchor="w", pady=(0, 8))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="保存", command=self._commit).pack(side="right")
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right", padx=8)
        self.wait_visibility()
        self.grab_set()
        entries[0].focus_set()

    def _commit(self):
        try:
            data = self.parse_ranges({key: (low.get(), high.get()) for key, (low, high) in self.fields.items()})
        except ValueError as exc:
            messagebox.showerror("输入无效", str(exc), parent=self)
            return
        try:
            payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
            release_install._save(self.config_path, payload)
        except OSError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        messagebox.showinfo("已保存", f"已写入：\n{self.config_path}\n\n从下一局起生效。", parent=self)
        self.destroy()


class RespawnSettingsDialog(tk.Toplevel):
    """玩家 / AI 出生点覆盖表 + AI 空军补贴（data/ai-loadout-respawn.json）。"""

    SIDES = (("both", "双方"), ("ally", "仅我方"), ("enemy", "仅敌方"))

    def __init__(self, app: App):
        super().__init__(app)
        self.app = app
        self.root_path = Path(app.path_var.get())
        self.title("重生点设置（玩家 / AI）")
        self.geometry("820x640")
        self.minsize(720, 520)
        self.data = load_respawn_override(self.root_path)
        self.vars: dict[str, tk.StringVar] = {}
        self._build()

    def _entry(self, parent, key, value, row, label):
        var = tk.StringVar(value="" if value is None else str(value))
        self.vars[key] = var
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2)
        ttk.Entry(parent, textvariable=var, width=9).grid(row=row, column=1, sticky="w",
                                                          padx=6, pady=2)

    def _build(self):
        ttk.Label(
            self, padding=(10, 8), wraplength=780,
            text="只对陆战历史的出生点系统生效，文件：data\\ai-loadout-respawn.json\n"
                 "留空 = 默认（初始点数 450、倍率 1.0）。倍率范围 0~10，数值越小越便宜；\n"
                 "初始点数在新一局开始时生效，倍率热更新后立即生效（无需重启游戏）。"
        ).pack(fill="x")

        player = ttk.LabelFrame(self, text="玩家", padding=8)
        player.pack(fill="x", padx=10, pady=4)
        self._entry(player, "player_initial", self.data["player"]["initialPoints"], 0,
                    "初始点数（空=450）")
        self._entry(player, "player_mul", self.data["player"]["costMultiplier"], 1,
                    "花费总倍率（空=1.0）")

        bot = ttk.LabelFrame(self, text="AI 机器人", padding=8)
        bot.pack(fill="x", padx=10, pady=4)
        self._entry(bot, "bot_initial", self.data["bot"]["initialPoints"], 0,
                    "初始点数（空=跟随玩家默认）")
        self._entry(bot, "bot_mul", self.data["bot"]["costMultiplier"], 1,
                    "花费总倍率（空=1.0）")
        self._entry(bot, "bot_air_mul", self.data["bot"]["airCostMultiplier"], 2,
                    "空军成本倍率（空=1.0，0.5=半价）")

        classes = ttk.LabelFrame(self, text="按车种倍率（玩家与 AI 同时生效，留空=1.0）", padding=8)
        classes.pack(fill="x", padx=10, pady=4)
        for index, (key, label) in enumerate(RESPAWN_CLASSES.items()):
            row, column = divmod(index, 2)
            stored = self.data["player"]["classMultipliers"].get(key, 1.0)
            var = tk.StringVar(value="" if stored == 1.0 else str(stored))
            self.vars[f"class_{key}"] = var
            ttk.Label(classes, text=label).grid(row=row, column=column * 2, sticky="w",
                                                padx=(0, 4), pady=2)
            ttk.Entry(classes, textvariable=var, width=8).grid(row=row, column=column * 2 + 1,
                                                               sticky="w", padx=(0, 18), pady=2)

        subsidy = ttk.LabelFrame(
            self, text="AI 空军补贴（阵亡时补出生点，帮助 AI 买得起飞机）", padding=8)
        subsidy.pack(fill="x", padx=10, pady=4)
        self.subsidy_var = tk.BooleanVar(value=bool(self.data["airSubsidy"]["enabled"]))
        ttk.Checkbutton(subsidy, text="启用阵亡补贴", variable=self.subsidy_var).grid(
            row=0, column=0, columnspan=2, sticky="w")
        self._entry(subsidy, "subsidy_points", self.data["airSubsidy"]["points"], 1,
                    "每次阵亡补贴点数（0~2000）")
        ttk.Label(subsidy, text="适用方").grid(row=2, column=0, sticky="w", pady=2)
        labels = {key: label for key, label in self.SIDES}
        self.side_var = tk.StringVar(value=labels.get(self.data["airSubsidy"]["side"], "双方"))
        ttk.Combobox(subsidy, textvariable=self.side_var, state="readonly", width=10,
                     values=[label for _, label in self.SIDES]).grid(row=2, column=1,
                                                                     sticky="w", padx=6)

        bar = ttk.Frame(self, padding=(10, 8))
        bar.pack(fill="x")
        self.status_var = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.status_var).pack(side="left")
        ttk.Button(bar, text="保存", command=self._commit).pack(side="right", padx=4)
        ttk.Button(bar, text="恢复默认", command=self._restore).pack(side="right", padx=4)
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right", padx=4)

    def _number(self, key, label, default=1.0):
        text = self.vars[key].get().strip()
        if not text:
            return default
        try:
            value = float(text)
        except ValueError:
            raise ValueError(f"{label}：请输入数字")
        if value < 0 or value > 10:
            raise ValueError(f"{label}：应在 0~10 之间")
        return round(value, 2)

    def _initial(self, key, label):
        text = self.vars[key].get().strip()
        if not text:
            return None
        try:
            value = int(round(float(text)))
        except ValueError:
            raise ValueError(f"{label}：请输入整数")
        if value < 10 or value > 5000:
            raise ValueError(f"{label}：应在 10~5000 之间")
        return value

    def _points(self, key, label):
        text = self.vars[key].get().strip()
        if not text:
            return 0
        try:
            value = int(round(float(text)))
        except ValueError:
            raise ValueError(f"{label}：请输入整数")
        if value < 0 or value > 2000:
            raise ValueError(f"{label}：应在 0~2000 之间")
        return value

    def _commit(self):
        try:
            class_values = {}
            for key in RESPAWN_CLASSES:
                value = self._number(f"class_{key}", f"{RESPAWN_CLASSES[key]}倍率")
                if value != 1.0:
                    class_values[key] = value
            side_labels = {label: key for key, label in self.SIDES}
            data = {
                "schemaVersion": 1,
                "player": {"initialPoints": self._initial("player_initial", "玩家初始点数"),
                           "costMultiplier": self._number("player_mul", "玩家花费总倍率"),
                           "classMultipliers": dict(class_values)},
                "bot": {"initialPoints": self._initial("bot_initial", "AI 初始点数"),
                        "costMultiplier": self._number("bot_mul", "AI 花费总倍率"),
                        "classMultipliers": dict(class_values),
                        "airCostMultiplier": self._number("bot_air_mul", "AI 空军成本倍率")},
                "airSubsidy": {"enabled": bool(self.subsidy_var.get()),
                               "points": self._points("subsidy_points", "阵亡补贴点数"),
                               "side": side_labels.get(self.side_var.get(), "both")},
            }
        except ValueError as exc:
            messagebox.showerror("输入无效", str(exc), parent=self)
            return
        try:
            path = save_respawn_override(self.root_path, data)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        messagebox.showinfo("已保存", f"已写入：\n{path}\n\n下一局生效（初始点数在新一局开始时生效）。",
                            parent=self)
        self.destroy()

    def _restore(self):
        self.vars["player_initial"].set("")
        self.vars["player_mul"].set("1.0")
        self.vars["bot_initial"].set("")
        self.vars["bot_mul"].set("1.0")
        self.vars["bot_air_mul"].set("1.0")
        for key in RESPAWN_CLASSES:
            self.vars[f"class_{key}"].set("")
        self.subsidy_var.set(False)
        self.vars["subsidy_points"].set("0")
        self.side_var.set("双方")
        self.status_var.set("已恢复默认（点「保存」后写入）")


class MapEditor(tk.Toplevel):
    """单个游戏模式的地图允许列表（勾选式：✔=该地图允许出现，只影响本模式）。

    读取/写入都在后台线程执行，界面不会卡住；服务不可用时用离线地图目录填充，
    仍可保存到对局预设。
    """

    def __init__(self, app: App, mode_id: str, score_only: bool = False):
        super().__init__(app)
        self.app = app
        self.mode_id = mode_id
        self.score_only = score_only
        self.meta = maps_view.MODE_BY_ID[mode_id]
        self.title(f"分数上限：{self.meta['label']}" if score_only else f"战局设置：{self.meta['label']}")
        self.geometry("560x300" if score_only else "940x840")
        self.minsize(480, 240) if score_only else self.minsize(820, 720)
        self.catalog = app.map_catalog()
        self.queue: queue.Queue = queue.Queue()
        self.runtime = None
        self.rows: list = []
        self.selected: set = set()
        self.busy = False
        self.offline = False
        self._after_id = None
        self._game_root = app.path_var.get()
        self.match_root = Path(self._game_root)
        self.analysis = None
        self.params_loaded = False
        self.task_busy = False
        self.env_var = tk.StringVar(value="不修改")
        self.weather_var = tk.StringVar(value="不修改")
        self.time_mult_var = tk.StringVar(value="1.0")
        self.ticket_mult_var = tk.StringVar(value="1.0")
        self.preview_var = tk.StringVar(value="正在读取任务参数…")
        self.warning_var = tk.StringVar(value="")
        self.task_status_var = tk.StringVar(value="")
        self._pending_warnings = []
        self._build()
        self._poll()
        self._start_load()

    # ── 界面 ────────────────────────────────────────────────────────────
    def _build(self):
        if self.score_only:
            return self._build_score_only()
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text=f"战局设置：{self.meta['label']}（地图勾选 + 任务参数，只影响该模式）",
                  font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        ttk.Button(top, text="关闭", command=self.destroy).pack(side="right")
        flt = ttk.Frame(self, padding=(10, 2))
        flt.pack(fill="x")
        ttk.Label(flt, text="搜索：").pack(side="left")
        self.query_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.query_var, width=28).pack(side="left", padx=(0, 8))
        self.query_var.trace_add("write", lambda *_a: self.refresh_rows())
        ttk.Button(flt, text="全选", command=self._select_all).pack(side="left", padx=2)
        ttk.Button(flt, text="全不选", command=self._clear).pack(side="left", padx=2)
        ttk.Button(flt, text="反选", command=self._invert).pack(side="left", padx=2)
        body = ttk.Frame(self, padding=(10, 4))
        body.pack(fill="both", expand=True)
        frame = ttk.LabelFrame(body, text="地图列表（单击一行切换勾选；勾选的地图才会出现在该模式）", padding=4)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("check", "name", "br", "level"),
                                 show="headings", selectmode="browse")
        for col, label, width in (("check", "允许", 46), ("name", "地图", 250),
                                  ("br", "BR 范围", 120), ("level", "level", 320)):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, anchor="w")
        self.tree.tag_configure("on", background="#e3f2e6")
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        bottom = ttk.Frame(self, padding=(10, 6))
        bottom.pack(fill="x")
        self.status_var = tk.StringVar(value="正在连接游戏服务…（界面不会卡住）")
        ttk.Label(bottom, textvariable=self.status_var).pack(side="left")
        self.apply_button = ttk.Button(bottom, text="应用到游戏（本模式）",
                                       command=self._apply_to_game, state="disabled")
        self.apply_button.pack(side="right", padx=4)
        ttk.Button(bottom, text="保存到预设", command=self._save_choice).pack(side="right", padx=4)
        self.redetect_button = ttk.Button(bottom, text="重新检测服务", command=self._redetect)
        self.redetect_button.pack(side="right", padx=4)
        self._build_task_panel()

    def _build_score_only(self):
        """Custom rooms own map/environment/duration; only the score cap is ours."""
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="自定义模式：地图 / 环境 / 持续时间由房间原生设置控制。",
                  font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        ttk.Button(top, text="关闭", command=self.destroy).pack(side="right")
        ttk.Label(self, text="只调整分数/票数上限倍率；1.0 = 原版。", padding=(10, 2)).pack(fill="x")
        row = ttk.Frame(self, padding=(10, 6))
        row.pack(fill="x")
        ttk.Label(row, text="票数/分数上限倍率：").pack(side="left")
        ttk.Spinbox(row, from_=match_params.TICKET_MULTIPLIER_RANGE[0],
                    to=match_params.TICKET_MULTIPLIER_RANGE[1], increment=0.1,
                    textvariable=self.ticket_mult_var, width=8).pack(side="left", padx=(0, 10))
        ttk.Label(self, textvariable=self.preview_var, justify="left",
                  padding=(10, 2)).pack(fill="x")
        ttk.Label(self, textvariable=self.warning_var, foreground="#b00020",
                  justify="left", padding=(10, 0)).pack(fill="x")
        actions = ttk.Frame(self, padding=(10, 6))
        actions.pack(fill="x")
        self.task_apply_button = ttk.Button(actions, text="应用分数上限", state="disabled",
                                            command=self._start_apply_params)
        self.task_apply_button.pack(side="left", padx=4)
        self.task_restore_button = ttk.Button(actions, text="恢复原版", state="disabled",
                                              command=self._start_restore_params)
        self.task_restore_button.pack(side="left", padx=4)
        ttk.Label(actions, textvariable=self.task_status_var,
                  foreground="#666666").pack(side="left", padx=8)
        self.ticket_mult_var.trace_add("write", lambda *_a: self._update_preview())

    # ── 后台管道 ────────────────────────────────────────────────────────
    def _poll(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if not self.winfo_exists():
                    return
                if kind == "progress":
                    self.status_var.set(payload)
                elif kind == "loaded":
                    self._on_loaded(payload)
                elif kind == "applied":
                    self._on_applied(payload)
                elif kind == "failed":
                    self._on_failed(payload)
                elif kind == "params":
                    self._on_params(payload)
                elif kind == "params_failed":
                    self._on_params_failed(payload)
                elif kind == "task_progress":
                    self.task_status_var.set(payload)
                elif kind == "task_applied":
                    self._on_task_applied(payload)
                elif kind == "task_restored":
                    self._on_task_restored(payload)
                elif kind == "task_failed":
                    self._on_task_failed(payload)
                elif kind == "task_analysis":
                    self._on_task_analysis(payload)
                elif kind == "task_analysis_failed":
                    self.task_status_var.set(payload)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        self._after_id = self.after(120, self._poll)

    def _run(self, worker):
        threading.Thread(target=worker, daemon=True).start()

    # ── 读取 ────────────────────────────────────────────────────────────
    def _start_load(self):
        if self.busy or self.offline:
            return
        self.busy = True
        self.runtime = None
        self._game_root = self.app.path_var.get()
        if self.score_only:
            self.task_status_var.set("正在读取分数上限…")
            self._run(self._load_score_worker)
            return
        self.status_var.set(f"正在读取「{self.meta['label']}」的地图…（界面不会卡住，请稍候）")
        self.redetect_button.configure(state="disabled")
        self.apply_button.configure(state="disabled")
        self._run(self._load_worker)

    def _redetect(self):
        self.offline = False
        self._start_load()

    def _load_score_worker(self):
        try:
            analysis = match_params.analyze(self.match_root, self.mode_id)
            params = match_params.mode_params(self.match_root, self.mode_id)
            applied = bool(match_params.applied_entries(self.match_root, self.mode_id))
            self.queue.put(("params", {"analysis": analysis, "params": params,
                                       "applied": applied}))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("params_failed", f"分数上限读取失败：{type(exc).__name__}: {exc}"))

    def _load_worker(self):
        try:
            analysis = match_params.analyze(self.match_root, self.mode_id)
            params = match_params.mode_params(self.match_root, self.mode_id)
            applied = bool(match_params.applied_entries(self.match_root, self.mode_id))
            self.queue.put(("params", {"analysis": analysis, "params": params,
                                       "applied": applied}))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("params_failed", f"任务参数读取失败：{type(exc).__name__}: {exc}"))
        try:
            runtime = service_api.discover_runtime(self._game_root)
            if runtime is None:
                self.queue.put(("failed", "未检测到运行中的游戏服务：请先启动游戏并进入机库，然后点「重新检测服务」。"))
                return
            prefs = service_api.preferences(runtime, self.mode_id)
            self.queue.put(("loaded", {"runtime": runtime, "prefs": prefs}))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("failed", f"读取失败：{type(exc).__name__}: {exc}"))

    def _on_loaded(self, payload):
        self.busy = False
        self.runtime = payload["runtime"]
        self.redetect_button.configure(state="normal")
        self._install_rows(payload["prefs"], server=True)
        self.apply_button.configure(state="normal")

    def _on_failed(self, message):
        self.busy = False
        self.redetect_button.configure(state="normal")
        self.apply_button.configure(state="disabled")
        if self.rows:
            self.status_var.set(message + "（已读取的列表仍可保存到预设）")
            return
        self.offline = True
        self._install_rows(None, server=False)
        self.status_var.set(message + "（已用离线地图目录填充，仅能保存到预设）")

    def _install_rows(self, prefs, server):
        names = maps_view.load_map_names()
        rows = []
        if server:
            for row in (prefs or {}).get("maps", []):
                if not isinstance(row.get("id"), str):
                    continue
                level = row["id"]
                rows.append({"id": level, "name": maps_view.map_label(level, names),
                             "minBR": row.get("minBR"), "maxBR": row.get("maxBR"),
                             "banned": bool(row.get("banned"))})
        else:
            for row in self.catalog.mode_maps(self.mode_id):
                rows.append({"id": row["id"], "name": row["name"],
                             "minBR": row.get("minBR"), "maxBR": row.get("maxBR"),
                             "banned": None})
        rows.sort(key=lambda item: item["name"])
        self.rows = rows
        dirty = bool(self.app.map_choice_dirty.get(self.mode_id))
        saved = self.app.map_choice.get(self.mode_id)
        if server and not dirty:
            # 没有未应用草稿时，游戏内实际禁用状态是唯一依据
            self.selected = {row["id"] for row in rows if not row.get("banned")}
            self.app.map_choice[self.mode_id] = sorted(self.selected)
            self.app.map_choice_dirty[self.mode_id] = False
            self._dirty = False
        elif saved:
            # 工具内草稿（载入预设/手动保存）优先，提示与游戏可能不同步
            self.selected = {row["id"] for row in rows if row["id"] in set(saved)}
            self._dirty = True
        else:
            self.selected = {row["id"] for row in rows}
            self._dirty = bool(dirty)
        self.app._update_map_button(self.meta["difficulty"], self.meta["group"])
        self.refresh_rows()

    # ── 勾选列表 ────────────────────────────────────────────────────────
    def refresh_rows(self):
        tree = self.tree
        tree.delete(*tree.get_children())
        query = self.query_var.get().strip().lower()
        shown = 0
        for row in self.rows:
            if query and query not in row["name"].lower() and query not in row["id"].lower():
                continue
            br = ""
            if row.get("minBR") is not None and row.get("maxBR") is not None:
                br = f"{row['minBR']:g} – {row['maxBR']:g}"
            checked = row["id"] in self.selected
            tree.insert("", "end", iid=row["id"],
                        values=("✔" if checked else "☐", row["name"], br, row["id"]),
                        tags=("on",) if checked else ())
            shown += 1
        if self.offline:
            self.status_var.set(f"离线目录：{self.meta['label']} 共 {len(self.rows)} 张地图，"
                                f"已勾选 {len(self.selected)} 张（仅能保存到预设）")
        else:
            if getattr(self, "_dirty", False):
                suffix = "工具内未应用改动，与游戏可能不同步"
            else:
                suffix = "已与游戏同步"
            self.status_var.set(f"{self.meta['label']}：共 {len(self.rows)} 张地图，"
                                f"已勾选 {len(self.selected)} 张（{suffix}；显示 {shown} 张）")

    def _on_click(self, event):
        if self.busy:
            return "break"
        iid = self.tree.identify_row(event.y)
        if iid:
            self._toggle_row(iid)
        return "break"

    def _toggle_row(self, iid):
        if iid in self.selected:
            self.selected.discard(iid)
        else:
            self.selected.add(iid)
        self.refresh_rows()

    def _select_all(self):
        self.selected = {row["id"] for row in self.rows}
        self.refresh_rows()

    def _clear(self):
        self.selected = set()
        self.refresh_rows()

    def _invert(self):
        self.selected = {row["id"] for row in self.rows if row["id"] not in self.selected}
        self.refresh_rows()

    # ── 保存/应用 ───────────────────────────────────────────────────────
    def _save_choice(self):
        self.app.map_choice[self.mode_id] = sorted(self.selected)
        self.app._update_map_button(self.meta["difficulty"], self.meta["group"])
        self.destroy()
        messagebox.showinfo("已保存", "地图选择已保存到界面（记得「对局预设：保存…」或「应用到游戏」）。",
                            parent=self.app)

    def _apply_to_game(self):
        if self.busy or not self.runtime:
            messagebox.showerror("无法应用", "未检测到运行中的游戏服务。\n请先启动游戏并进入机库，再点「重新检测服务」。",
                                 parent=self)
            return
        if self.rows and not getattr(self, "_dirty", True):
            actual = {row["id"] for row in self.rows if not row.get("banned")}
            if set(self.selected) == actual:
                messagebox.showinfo("无需应用", "当前地图选择已与游戏同步，无需重复应用。",
                                    parent=self)
                return
        self.busy = True
        self.apply_button.configure(state="disabled")
        self.redetect_button.configure(state="disabled")
        self.status_var.set(f"正在把「{self.meta['label']}」写入游戏…（界面不会卡住）")
        self._run(self._apply_worker)

    def _apply_worker(self):
        try:
            allowed = sorted(self.selected)

            def report(step, total, _map_id):
                self.queue.put(("progress", f"正在应用：{step}/{total}"))

            result = service_api.apply_map_selection(self.runtime, self.mode_id,
                                                     allowed, progress=report)
            self.queue.put(("applied", result))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("failed", f"应用失败：{type(exc).__name__}: {exc}"))

    def _on_applied(self, result):
        self.busy = False
        self.app.map_choice[self.mode_id] = sorted(self.selected)
        self.app._update_map_button(self.meta["difficulty"], self.meta["group"])
        self.apply_button.configure(state="normal")
        self.redetect_button.configure(state="normal")
        self.status_var.set("应用完成（下一局生效）")
        messagebox.showinfo("应用到游戏",
                            f"{self.meta['label']} 已写入（下一局生效）：\n"
                            f"禁用 {result['banned']} 张 / 启用 {result['unbanned']} 张",
                            parent=self)




    # ── 任务参数（环境/天气/时长/票数）────────────────────────────────────
    def _build_task_panel(self):
        panel = ttk.LabelFrame(
            self, text="任务参数（只影响本模式；原版任务 blk 只读不改，catalog 会先备份）",
            padding=6)
        panel.pack(side="bottom", fill="x", padx=10, pady=(0, 4))
        row = ttk.Frame(panel)
        row.pack(fill="x")
        ttk.Label(row, text="时间：").pack(side="left")
        ttk.Combobox(row, textvariable=self.env_var, state="readonly", width=8,
                     values=["不修改", *match_params.ENVIRONMENTS]).pack(side="left", padx=(0, 10))
        ttk.Label(row, text="天气：").pack(side="left")
        ttk.Combobox(row, textvariable=self.weather_var, state="readonly", width=8,
                     values=["不修改", *match_params.WEATHERS]).pack(side="left", padx=(0, 10))
        ttk.Label(row, text="时长倍率：").pack(side="left")
        ttk.Spinbox(row, from_=match_params.TIME_MULTIPLIER_RANGE[0],
                    to=match_params.TIME_MULTIPLIER_RANGE[1], increment=0.1,
                    textvariable=self.time_mult_var, width=6).pack(side="left", padx=(0, 10))
        ttk.Label(row, text="票数倍率：").pack(side="left")
        ttk.Spinbox(row, from_=match_params.TICKET_MULTIPLIER_RANGE[0],
                    to=match_params.TICKET_MULTIPLIER_RANGE[1], increment=0.1,
                    textvariable=self.ticket_mult_var, width=6).pack(side="left")
        ttk.Label(panel, textvariable=self.preview_var, justify="left").pack(fill="x", pady=(4, 0))
        self.warning_label = ttk.Label(panel, textvariable=self.warning_var,
                                       foreground="#b00020", justify="left")
        self.warning_label.pack(fill="x")
        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=(4, 0))
        self.task_apply_button = ttk.Button(actions, text="应用任务参数（本模式）",
                                            command=self._start_apply_params, state="disabled")
        self.task_apply_button.pack(side="left", padx=4)
        self.task_restore_button = ttk.Button(actions, text="恢复原版任务参数",
                                              command=self._start_restore_params, state="disabled")
        self.task_restore_button.pack(side="left", padx=4)
        ttk.Label(actions, textvariable=self.task_status_var,
                  foreground="#666666").pack(side="left", padx=8)
        self.time_mult_var.trace_add("write", lambda *_a: self._update_preview())
        self.ticket_mult_var.trace_add("write", lambda *_a: self._update_preview())

    def _read_params(self):
        try:
            time_mult = float(self.time_mult_var.get())
            ticket_mult = float(self.ticket_mult_var.get())
        except (TypeError, ValueError) as exc:
            raise match_params.MatchParamsError("时长/票数倍率必须是数字") from exc
        return match_params.clean_params({
            "environment": None if self.env_var.get() == "不修改" else self.env_var.get(),
            "weather": None if self.weather_var.get() == "不修改" else self.weather_var.get(),
            "timeMultiplier": time_mult, "ticketMultiplier": ticket_mult})

    def _update_preview(self):
        if self.analysis is None:
            return
        try:
            params = self._read_params()
        except Exception as exc:  # noqa: BLE001
            self.preview_var.set("")
            self.warning_var.set(f"⚠ {exc}")
            self._pending_warnings = [str(exc)]
            return
        time_text, ticket_text, warnings = match_params.format_preview(self.analysis, params)
        self.preview_var.set(f"{time_text}    |    {ticket_text}")
        self._pending_warnings = warnings
        self.warning_var.set("⚠ " + "；".join(warnings) if warnings else "")

    def _on_params(self, payload):
        self.analysis = payload["analysis"]
        params = payload.get("params") or {}
        self.env_var.set(params.get("environment") or "不修改")
        self.weather_var.set(params.get("weather") or "不修改")
        self.time_mult_var.set(f"{float(params.get('timeMultiplier', 1.0)):g}")
        self.ticket_mult_var.set(f"{float(params.get('ticketMultiplier', 1.0)):g}")
        self.params_loaded = True
        self.task_apply_button.configure(state="normal")
        self.task_restore_button.configure(
            state="normal" if payload.get("applied") else "disabled")
        self.task_status_var.set("已应用" if payload.get("applied") else "未应用")
        self._update_preview()

    def _on_params_failed(self, message):
        self.preview_var.set("")
        self.warning_var.set(f"⚠ {message}")
        self.task_status_var.set("不可用")

    def _start_apply_params(self):
        if self.task_busy or not self.params_loaded:
            return
        try:
            params = self._read_params()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("参数无效", str(exc), parent=self)
            return
        if match_params.neutral(params):
            if not messagebox.askyesno("恢复原版",
                                       "参数都是“不修改”：将恢复本模式的原版任务，继续？",
                                       parent=self):
                return
        elif self._pending_warnings:
            if not messagebox.askyesno(
                    "超出推荐范围",
                    "；".join(self._pending_warnings) +
                    "\n\n仍要应用吗？（应用后下一局生效）", parent=self):
                return
        elif not messagebox.askyesno(
                "应用任务参数",
                f"只影响「{self.meta['label']}」。\n"
                "原版 blk 不会被修改，catalog 会先备份；应用后下一局生效。继续？",
                parent=self):
            return
        self.task_busy = True
        self.task_apply_button.configure(state="disabled")
        self.task_restore_button.configure(state="disabled")
        self.task_status_var.set("正在应用任务参数…")
        self._run(lambda: self._apply_params_worker(params))

    def _apply_params_worker(self, params):
        try:
            report = match_params.apply(
                self.match_root, self.mode_id, params,
                progress=lambda text: self.queue.put(("task_progress", text)))
            self.queue.put(("task_applied", report))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("task_failed", f"应用失败：{type(exc).__name__}: {exc}"))

    def _on_task_applied(self, report):
        self.task_busy = False
        self.task_apply_button.configure(state="normal")
        self.task_restore_button.configure(state="normal")
        self.task_status_var.set("已应用（下一局生效）")
        self._refresh_task_analysis()
        preview = report.get("preview") or {}
        lines = [f"「{report.get('label', self.meta['label'])}」任务参数已应用（下一局生效）。",
                 f"生成变体 {report.get('variants', 0)} 个，未变化 {report.get('unchanged', 0)} 个。",
                 f"catalog 备份：{report.get('backup', '')}"]
        if preview:
            lines.append(f"换算时长：约 {preview.get('timeEffective', 0):.0f} 分钟；"
                         f"实际票数：{preview.get('ticketsMin', 0)}–{preview.get('ticketsMax', 0)}")
        messagebox.showinfo("任务参数已应用", "\n".join(lines), parent=self)

    def _start_restore_params(self):
        if self.task_busy or not self.params_loaded:
            return
        if not messagebox.askyesno(
                "恢复原版任务参数",
                f"将恢复「{self.meta['label']}」的原版任务并删除变体文件，继续？",
                parent=self):
            return
        self.task_busy = True
        self.task_apply_button.configure(state="disabled")
        self.task_restore_button.configure(state="disabled")
        self.task_status_var.set("正在恢复原版任务…")
        self._run(self._restore_params_worker)

    def _restore_params_worker(self):
        try:
            report = match_params.restore(self.match_root, self.mode_id,
                                          progress=lambda text: self.queue.put(("task_progress", text)))
            self.queue.put(("task_restored", report))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("task_failed", f"恢复失败：{type(exc).__name__}: {exc}"))

    def _on_task_restored(self, report):
        self.task_busy = False
        self.task_apply_button.configure(state="normal")
        self.task_restore_button.configure(state="disabled")
        self.task_status_var.set("已恢复原版")
        self.env_var.set("不修改")
        self.weather_var.set("不修改")
        self.time_mult_var.set("1.0")
        self.ticket_mult_var.set("1.0")
        self._refresh_task_analysis()
        messagebox.showinfo("已恢复", f"「{report.get('label', self.meta['label'])}」已恢复原版任务"
                                     f"（{report.get('restored', 0)} 个地图条目）。", parent=self)

    def _refresh_task_analysis(self):
        self.task_status_var.set("正在重新读取原生任务参数…")

        def worker():
            try:
                analysis = match_params.analyze(self.match_root, self.mode_id)
                self.queue.put(("task_analysis", analysis))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("task_analysis_failed",
                                f"重新读取任务参数失败：{type(exc).__name__}: {exc}"))

        self._run(worker)

    def _on_task_analysis(self, analysis):
        self.analysis = analysis
        self.task_status_var.set("已应用" if match_params.applied_entries(
            self.match_root, self.mode_id) else "未应用")
        self._update_preview()

    def _on_task_failed(self, message):
        self.task_busy = False
        self.task_apply_button.configure(state="normal")
        self.task_restore_button.configure(state="normal")
        self.task_status_var.set(message)
        messagebox.showerror("任务参数失败", message, parent=self)


class SaveOptimizerDialog(tk.Toplevel):
    """清理历史战报里的小队明细（battleHistory[].squads），缩小存档。

    所有读写都在后台线程执行；优化前要求游戏服务已退出，并自动备份
    profile.sqlite3 / profile.json。
    """

    def __init__(self, app: App, root):
        super().__init__(app)
        self.app = app
        self.root = Path(root)
        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.profiles = []
        self._after_id = None
        self.title("优化存档（清理历史战报小队明细）")
        self.geometry("760x480")
        self.minsize(680, 440)
        self.selection_var = tk.StringVar()
        self.keep_var = tk.StringVar(value=str(save_optimizer.DEFAULT_KEEP))
        self.clean_ops_var = tk.BooleanVar(value=True)
        self.vacuum_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="正在扫描存档…")
        self.info_var = tk.StringVar(value="")
        self._build()
        self._poll()
        self._start_scan()

    def _build(self):
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="存档：").pack(side="left")
        self.profile_box = ttk.Combobox(top, textvariable=self.selection_var,
                                        state="readonly", width=46)
        self.profile_box.pack(side="left", padx=(0, 6))
        self.profile_box.bind("<<ComboboxSelected>>", lambda _e: self._start_scan())
        ttk.Button(top, text="刷新", command=self._start_scan).pack(side="left")
        ttk.Label(self, textvariable=self.info_var, justify="left",
                  padding=(12, 4)).pack(fill="x")
        options = ttk.LabelFrame(self, text="优化选项", padding=8)
        options.pack(fill="x", padx=12, pady=6)
        row = ttk.Frame(options)
        row.pack(fill="x")
        ttk.Label(row, text="保留最近").pack(side="left")
        ttk.Spinbox(row, from_=0, to=200, textvariable=self.keep_var,
                    width=6).pack(side="left", padx=4)
        ttk.Label(row, text="场战报的小队明细（0=全部删除；建议 ≥1，最新一场结算界面会用到）").pack(side="left")
        ttk.Checkbutton(options, text="同时清理 operations 命令缓存",
                        variable=self.clean_ops_var).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(options, text="优化后 VACUUM 压缩数据库",
                        variable=self.vacuum_var).pack(anchor="w")
        ttk.Label(self, text="说明：只删除历史记录里的 squads 快照，不改动战绩/奖励/进度；"
                             "游戏必须完全退出后才能执行。",
                  foreground="#666666", padding=(12, 0)).pack(fill="x")
        bottom = ttk.Frame(self, padding=(10, 6))
        bottom.pack(side="bottom", fill="x")
        ttk.Label(bottom, textvariable=self.status_var).pack(side="left")
        self.start_button = ttk.Button(bottom, text="开始优化（需游戏已退出）",
                                       command=self._start_optimize, state="disabled")
        self.start_button.pack(side="right", padx=4)
        ttk.Button(bottom, text="关闭", command=self.destroy).pack(side="right", padx=4)

    def _poll(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if not self.winfo_exists():
                    return
                if kind == "status":
                    self.status_var.set(payload)
                elif kind == "profiles":
                    self._on_profiles(payload)
                elif kind == "scan":
                    self._on_scan(payload)
                elif kind == "done":
                    self._on_done(payload)
                elif kind == "error":
                    self._on_error(payload)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        self._after_id = self.after(120, self._poll)

    def _run(self, worker):
        threading.Thread(target=worker, daemon=True).start()

    def _selected_profile(self):
        index = self.profile_box.current()
        if 0 <= index < len(self.profiles):
            return self.profiles[index]
        return self.profiles[0] if self.profiles else None

    def _keep_value(self):
        try:
            return max(0, min(200, int(self.keep_var.get())))
        except (TypeError, ValueError):
            return save_optimizer.DEFAULT_KEEP

    def _start_scan(self):
        if self.busy:
            return
        self.busy = True
        self.start_button.configure(state="disabled")
        self.status_var.set("正在扫描存档…")
        profile = self._selected_profile()
        keep = self._keep_value()
        self._run(lambda: self._scan_worker(profile, keep))

    def _scan_worker(self, profile, keep):
        try:
            profiles = save_optimizer.find_profiles(self.root)
            self.queue.put(("profiles", profiles))
            if not profiles:
                self.queue.put(("error", "没有找到 Save\\*\\profile.sqlite3 存档。"))
                return
            target = profile or profiles[0]
            info = save_optimizer.scan(target["directory"], keep)
            self.queue.put(("scan", info))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("error", f"扫描失败：{type(exc).__name__}: {exc}"))

    def _on_profiles(self, profiles):
        current = self.profile_box.current()
        self.profiles = profiles
        self.profile_box.configure(values=[f"{item['name']}（DB "
                                           f"{save_optimizer.format_bytes(item['db_size'])}）"
                                           for item in profiles])
        if profiles and current < 0:
            self.profile_box.current(0)

    def _on_scan(self, info):
        self.busy = False
        self.start_button.configure(state="normal")
        self.info_var.set(
            f"存档：{info['directory']}\n"
            f"profile.json {save_optimizer.format_bytes(info['json_bytes'])} · "
            f"数据库 {save_optimizer.format_bytes(info['db_bytes'])} · revision {info['revision']}\n"
            f"战报 {info['history_count']} 场，可清理小队明细 "
            f"{save_optimizer.format_bytes(info['removable_bytes'])}（保留最近 {info['keep']} 场）"
            f"→ 预计 profile {save_optimizer.format_bytes(info['estimate_bytes'])}")
        self.status_var.set("扫描完成，可开始优化（请先完全退出游戏）")

    def _start_optimize(self):
        if self.busy:
            return
        profile = self._selected_profile()
        if profile is None:
            messagebox.showerror("没有存档", "请先选择存档。", parent=self)
            return
        try:
            keep = int(self.keep_var.get())
        except (TypeError, ValueError):
            messagebox.showerror("参数无效", "保留场数必须是整数。", parent=self)
            return
        if keep < 0 or keep > 200:
            messagebox.showerror("参数无效", "保留场数需在 0–200 之间。", parent=self)
            return
        if save_optimizer.service_running(self.root):
            messagebox.showerror("游戏仍在运行",
                                 "检测到游戏服务可连接：请先完全退出游戏（关闭启动器/回到桌面）后再优化。",
                                 parent=self)
            return
        if not messagebox.askyesno(
                "确认优化",
                f"将清理除最近 {keep} 场以外历史战报中的小队明细，并先备份到存档目录。\n"
                "优化时游戏必须已退出。继续？", parent=self):
            return
        self.busy = True
        self.start_button.configure(state="disabled")
        self.status_var.set("正在优化，请稍候…")
        directory = profile["directory"]
        clean_ops = bool(self.clean_ops_var.get())
        vacuum = bool(self.vacuum_var.get())
        self._run(lambda: self._optimize_worker(directory, keep, clean_ops, vacuum))

    def _optimize_worker(self, directory, keep, clean_ops, vacuum):
        try:
            report = save_optimizer.optimize(
                directory, keep,
                clean_operations=clean_ops,
                vacuum=vacuum,
                progress=lambda text: self.queue.put(("status", text)))
            self.queue.put(("done", report))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("error", f"优化失败：{type(exc).__name__}: {exc}"))

    def _on_done(self, report):
        self.busy = False
        self.start_button.configure(state="normal")
        self.status_var.set("优化完成")
        messagebox.showinfo(
            "优化完成",
            f"已清理 {report['removed_records']} 场战报的小队明细"
            f"（{save_optimizer.format_bytes(report['removed_bytes'])}）。\n"
            f"profile：{save_optimizer.format_bytes(report['json_before'])} → "
            f"{save_optimizer.format_bytes(report['json_after'])}\n"
            f"数据库：{save_optimizer.format_bytes(report['db_before'])} → "
            f"{save_optimizer.format_bytes(report['db_after'])}\n\n"
            f"备份目录：{report['backup']}", parent=self)
        self._start_scan()

    def _on_error(self, message):
        self.busy = False
        self.start_button.configure(state="normal")
        self.status_var.set(message)
        messagebox.showerror("优化失败", message, parent=self)


def main():
    if "--selftest" in sys.argv:
        config = normalise_config(default_config())
        for mode, _ in MODES:
            for group in GROUPS:
                for side, _ in SIDES:
                    total = sum(config[mode][group][side].values())
                    assert abs(total - 100.0) < 0.11, (mode, group, side, total)
                assert set(config[mode][group]["brRange"]) == {"ally", "enemy"}, (mode, group)
                assert set(config[mode][group]["airSortie"]) == {"ally", "enemy"}, (mode, group)
                assert set(config[mode][group]["vehiclePicks"]) == {"ally", "enemy"}, (mode, group)
        assert parse_br_text("") is None
        assert parse_air_text("") is None
        assert parse_air_text(" 60 ") == 60
        for bad in ("abc", "-1", "101"):
            try:
                parse_air_text(bad)
                raise AssertionError(f"should reject {bad!r}")
            except ValueError:
                pass
        assert parse_br_text(" 8.74 ") == 8.7
        for bad in ("abc", "0.5", "21", "-1"):
            try:
                parse_br_text(bad)
                raise AssertionError(f"should reject {bad!r}")
            except ValueError:
                pass
        assert len(maps_view.MODE_IDS) == 6
        print("selftest ok")
        return
    App().mainloop()


if __name__ == "__main__":
    main()

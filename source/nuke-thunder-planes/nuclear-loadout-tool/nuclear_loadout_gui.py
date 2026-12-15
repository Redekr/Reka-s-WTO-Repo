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
CONFIG_PATH = TOOL_DIR / "tool-config.json"
DEFAULT_GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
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


def load_config():
    try:
        if CONFIG_PATH.exists():
            return json.loads(CONFIG_PATH.read_text("utf-8"))
    except Exception:
        pass
    return {}


def save_config(cfg):
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def detect_game_root():
    try:
        for cand in [TOOL_DIR] + list(TOOL_DIR.parents):
            if (cand / "client" / "gui.vromfs.bin").exists():
                return str(cand)
    except Exception:
        pass
    return str(DEFAULT_GAME)


class App:
    def __init__(self, root: tk.Tk, game_root: str | None = None, check_only: bool = False):
        self.root = root
        self.cfg = load_config()
        self.game_root = Path(game_root or self.cfg.get("gameRoot") or detect_game_root())
        self.targets = []
        self.targets_filtered = []
        self.target = None
        self.analysis = None
        self.weapons = []
        self.weapon_cache = {}
        self.mounts = []
        self.plan = None
        self.last_out = ""
        self.check_only = check_only
        self._prebuild_running = False
        self._bg_result = None
        self.library_mounts = []
        self.library_loadouts = []
        self.lib_current_id = None
        self.lib_bindings = []
        self.lib_info = None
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
        self.root.title("核弹/武器挂载工具 v1.2.0 — WOP 0.9.6")
        self.root.geometry("1280x860")
        self.root.minsize(1080, 720)
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except Exception:
            pass

        top = ttk.Frame(self.root, padding=(8, 6))
        top.pack(fill="x")
        ttk.Label(top, text="游戏根目录:").pack(side="left")
        self.game_var = tk.StringVar(value=str(self.game_root))
        ttk.Entry(top, textvariable=self.game_var, width=58).pack(side="left", padx=(4, 4))
        ttk.Button(top, text="浏览...", command=self.browse_game).pack(side="left")
        ttk.Button(top, text="加载/刷新", command=self.initial_load).pack(side="left", padx=4)
        self.status_var = tk.StringVar(value="未加载")
        ttk.Label(top, textvariable=self.status_var, foreground="#555").pack(side="left", padx=10)

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.guide_tab = ttk.Frame(self.tabs)
        self.mount_tab = ttk.Frame(self.tabs)
        self.loadout_tab = ttk.Frame(self.tabs)
        self.tabs.add(self.guide_tab, text="  开始 / 使用说明  ")
        self.tabs.add(self.mount_tab, text="  ① 武器挂载库  ")
        self.tabs.add(self.loadout_tab, text="  ② 挂载方案  ")
        self._build_guide_tab()
        self._build_mount_tab()
        self._build_loadout_tab()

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
        ttk.Label(outer, text="先看这里：这个工具分两步用", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(outer, text="① 武器挂载库：创建/修改一个武器（例如把 KB1 30kt 改成 O27 35kt），并把它绑定到多个机型的多个槽位。\n"
                              "② 挂载方案：给某架飞机配一套多挂点装载（可以选用①里保存的本地武器），保存后生成/安装。\n"
                              "两块是独立的：你可以只创建武器挂载并“仅部署到自定义挂载”，不必创建挂载方案。",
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
5. 在“绑定机型与槽位”里点“添加绑定（多机型/多槽位）”：选一架飞机、按住 Ctrl 选一个或多个槽位，点“添加所选槽位”；再换另一架飞机继续加。这样同一个武器挂载就绑到了多个机型、多个槽位。
6. 点“保存到武器挂载库”。文件保存在工具目录 library\weapons\ 和 library\weapons\files\。
7. 退出游戏后，点“生成并安装（仅自定义挂载）”。工具会：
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
7. 退出游戏后，点“生成并安装”；工具会创建标准装载行 + 自定义挂载 + entitlement，并自动备份。

【路径 C：F-15EX / 新格式机型】
- F-15EX 是游戏里的新文本格式机型；本工具 v1.2.0 已支持分析、生成自定义挂载和标准装载补丁。
- F-15EX 原生已有 GBU-53（us_gbu_53 / bru_61_bomb_pylon_gbu_53_x4 等）；要做新变体或新组合时，在武器挂载库选 GBU-53 容器，绑定到 F-15EX 槽 6/8/10 等。
- 跨类别极端组合（例如二战机挂 AIM-9）：trigger 取武器模板，节点/发射器借用目标槽位 donor；可能在预览里看到警告，必要时在“高级配置”手动改 emitter/ShowNodes。游戏内发射/投放需要实机验证。

【安装 / 回滚 / 缓存】
- 生成补丁只读游戏；真正写入必须点“生成并安装”或“生成并安装（仅自定义挂载）”。
- 安装前必须完全退出游戏（aces.exe 关闭）；工具会自动备份到 nuclear-escalation-mode\\backups\\nuke-tool-*，失败会自动恢复，也可点“回滚最近备份”。
- 安装后必须重启游戏；新武器出现在“编辑挂载”/标准挂载里。
- 缓存位于工具目录 cache\\loadout-cache.sqlite；发布包已预热；安装/回滚后会自动失效并重建。底部“缓存信息/清理缓存/预建模板缓存”可查看或重建。

【最短对照表】
- 改一个武器的数据（当量等）并让多架飞机都能挂 → ① 武器挂载库 → 保存 → 生成并安装（仅自定义挂载）。
- 给一架飞机配 AIM-9 + B28 + 副油箱等多挂点 → ② 挂载方案 → 添加挂点 → 保存 → 生成并安装。
- 只是看/试，不确定 → 先点“生成补丁”不安装，输出在 nuke-thunder-planes\\tool-output\\。
"""
        guide.insert("1.0", text)
        guide.config(state="disabled")
        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="① 去武器挂载库", command=lambda: self.tabs.select(self.mount_tab)).pack(side="left")
        ttk.Button(btns, text="② 去挂载方案", command=lambda: self.tabs.select(self.loadout_tab)).pack(side="left", padx=6)
        ttk.Button(btns, text="打开工具说明", command=self.open_readme).pack(side="left", padx=6)
        ttk.Button(btns, text="回滚最近备份", command=self.do_rollback).pack(side="left", padx=6)
        ttk.Label(btns, text="安装/回滚前请先退出游戏", foreground="#a33").pack(side="right")

    def _build_mount_tab(self):
        ttk.Label(self.mount_tab, padding=(8, 6, 8, 0), foreground="#1a4a7a",
                  text="武器挂载库步骤：① 选基础武器  →  ② 改数据（变体）并命名  →  ③ 添加绑定（可多机型、多槽位）  →  ④ 保存  →  ⑤ 退出游戏后“生成并安装（仅自定义挂载）”或先在挂载方案里使用").pack(fill="x")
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
                        command=self.lib_variant_toggle).grid(row=0, column=0, columnspan=4, sticky="w")
        self.lib_vname_var = tk.StringVar()
        self.lib_vyield_var = tk.StringVar()
        self.lib_vmass_var = tk.StringVar()
        self.lib_vradius_var = tk.StringVar()
        self.lib_vtimeout_var = tk.StringVar()
        self.lib_vdamage_var = tk.StringVar()
        self.lib_vicon_var = tk.StringVar()
        self.lib_vimage_var = tk.StringVar()
        rows = [
            ("变体文件名（无 .blk）", self.lib_vname_var), ("新当量 (kt)", self.lib_vyield_var),
            ("质量 (kg)", self.lib_vmass_var), ("近炸半径", self.lib_vradius_var),
            ("引信时间", self.lib_vtimeout_var), ("weaponDamage", self.lib_vdamage_var),
            ("iconType", self.lib_vicon_var), ("image", self.lib_vimage_var),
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
        self.lib_install_btn = ttk.Button(ab, text="生成并安装（仅自定义挂载）", command=lambda: self.mount_tab_deploy(True))
        self.lib_install_btn.pack(side="left", padx=6)
        ttk.Button(ab, text="打开武器库目录", command=self.open_library_dir).pack(side="left", padx=6)
        ttk.Label(ab, text="安装前请先退出游戏；仅自定义挂载不会创建标准装载行", foreground="#a33").pack(side="right")

    def _build_loadout_tab(self):
        hint = ttk.Label(self.loadout_tab, padding=(8, 6, 8, 0), foreground="#1a4a7a",
                         text="挂载方案步骤：① 左侧搜索并选择机型  →  ② 点“添加挂点”选槽位/武器（可选“本地武器挂载”）  →  ③ 查看预览  →  ④ “保存方案”  →  ⑤ 退出游戏后“生成并安装”")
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
        self.target_list = tk.Listbox(lb_frame, width=34, height=22, exportselection=False)
        self.target_list.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(lb_frame, orient="vertical", command=self.target_list.yview)
        sb.pack(side="right", fill="y")
        self.target_list.config(yscrollcommand=sb.set)
        self.target_list.bind("<<ListboxSelect>>", self.on_target_select)
        self.target_info = ttk.Label(left, text="", wraplength=300, justify="left", foreground="#333")
        self.target_info.pack(anchor="w", pady=(4, 0))

        # Right: loadout editor
        right = ttk.Frame(body, padding=4)
        body.add(right, weight=1)
        head = ttk.Frame(right)
        head.pack(fill="x")
        ttk.Label(head, text="装载名:").grid(row=0, column=0, sticky="w")
        self.row_var = tk.StringVar()
        ttk.Entry(head, textvariable=self.row_var, width=42).grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(head, text="显示名:").grid(row=0, column=2, sticky="w")
        self.label_var = tk.StringVar()
        ttk.Entry(head, textvariable=self.label_var, width=32).grid(row=0, column=3, sticky="w", padx=(4, 0))
        self.row_var.trace_add("write", lambda *_: self.schedule_plan())
        self.label_var.trace_add("write", lambda *_: self.schedule_plan())

        toolbar = ttk.Frame(right)
        toolbar.pack(fill="x", pady=(6, 4))
        ttk.Button(toolbar, text="＋ 添加挂点", command=self.add_mount).pack(side="left")
        ttk.Button(toolbar, text="编辑挂点", command=self.edit_mount).pack(side="left", padx=4)
        ttk.Button(toolbar, text="删除挂点", command=self.remove_mount).pack(side="left")
        ttk.Button(toolbar, text="刷新预览", command=self.refresh_plan).pack(side="left", padx=(16, 0))
        ttk.Button(toolbar, text="保存方案", command=self.save_scheme).pack(side="left", padx=(16, 0))
        ttk.Button(toolbar, text="加载方案", command=self.load_scheme_dialog).pack(side="left", padx=4)
        self.build_btn = ttk.Button(toolbar, text="生成补丁", command=lambda: self.do_build(False))
        self.build_btn.pack(side="right")
        self.install_btn = ttk.Button(toolbar, text="生成并安装", command=lambda: self.do_build(True))
        self.install_btn.pack(side="right", padx=4)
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

    # ---------------- library / weapon mounts ----------------
    def refresh_library_mounts(self):
        r = self.core("weapon-mount-list")
        if r.get("ok"):
            self.library_mounts = r.get("mounts") or []
        return self.library_mounts

    def mount_tab_refresh(self, select_id=None):
        r = self.core("weapon-mount-list")
        if not r.get("ok"):
            self.log("读取武器挂载库失败: " + str(r.get("error")))
            return
        self.library_mounts = r.get("mounts") or []
        self.mount_list.delete(0, "end")
        for m in self.library_mounts:
            self.mount_list.insert("end", f"{m['name']}  [{m['id']}]  ({m['bindingCount']} 绑定)")
        self.mount_list_info.config(text=f"武器挂载 {len(self.library_mounts)} 个；目录: {r.get('dir', '')}\n绑定可跨多个机型和槽位；保存后可在“挂载方案”的本地武器挂载中使用。")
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
        self._lib_set_weapon(mount.get("baseWeapon", ""))
        var = mount.get("variant") or {}
        self.lib_variant_var.set(bool(var.get("enabled")))
        self.lib_vname_var.set(var.get("name", ""))
        self.lib_vyield_var.set(str(var.get("yield", "")) if var.get("yield") is not None else "")
        self.lib_vmass_var.set(str(var.get("mass", "")) if var.get("mass") is not None else "")
        self.lib_vradius_var.set(str(var.get("radius", "")) if var.get("radius") is not None else "")
        self.lib_vtimeout_var.set(str(var.get("timeOut", "")) if var.get("timeOut") is not None else "")
        self.lib_vdamage_var.set(str(var.get("weaponDamage", "")) if var.get("weaponDamage") is not None else "")
        self.lib_vicon_var.set(var.get("iconType", ""))
        self.lib_vimage_var.set(var.get("image", ""))
        self.lib_bindings = [dict(b) for b in (mount.get("bindings") or [])]
        self._lib_refresh_bindings()
        self._lib_refresh_variant_states()

    def mount_tab_new(self):
        self.lib_current_id = None
        self.lib_current_label.config(text="（新建）")
        self.lib_name_var.set("")
        self.lib_bindings = []
        self._lib_refresh_bindings()
        self.lib_variant_var.set(True)
        self.lib_vname_var.set(""); self.lib_vyield_var.set(""); self.lib_vmass_var.set("")
        self.lib_vradius_var.set(""); self.lib_vtimeout_var.set(""); self.lib_vdamage_var.set("")
        self.lib_vicon_var.set(""); self.lib_vimage_var.set("")
        self.lib_cat_var.set("全部"); self.lib_wsearch_var.set("")
        self.lib_weapon_var.set("")
        self.lib_info = None
        self.lib_info_var.set("先在“类别/搜索/武器模板”中选择一个游戏现有武器")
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
        r = self.core("weapon-info", extra=["--weapon", w["member"]])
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
        if self.lib_variant_var.get():
            self._lib_fill_defaults(force=True)
        self._lib_refresh_variant_states()

    def _lib_refresh_variant_states(self):
        on = bool(self.lib_variant_var.get())
        i = self.lib_info or {}
        has_yield = i.get("yield") is not None
        has_radius = i.get("radius") is not None
        states = [True, has_yield, True, has_radius, has_radius, True, True, True]
        for e, st in zip(self.lib_variant_entries, states):
            e.config(state="normal" if (on and st) else "disabled")
        if not has_yield:
            self.lib_vyield_var.set("")
        if not has_radius:
            self.lib_vradius_var.set("")
            self.lib_vtimeout_var.set("")

    def _lib_fill_defaults(self, force=False):
        i = self.lib_info or {}
        if force or not self.lib_vname_var.get().strip():
            self.lib_vname_var.set((i.get("stem") or "weapon") + "_variant")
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
        self._lib_refresh_variant_states()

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

    def _lib_collect(self):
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
            variant["label"] = name
        return {"id": self.lib_current_id or "", "name": name, "baseWeapon": w["member"],
                "variant": variant, "bindings": self.lib_bindings}

    def mount_tab_save(self, show=True):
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
        if show:
            messagebox.showinfo("已保存", f"已保存到武器挂载库：\n{m['id']}\n\n可在“挂载方案”的本地武器挂载里选用，或直接“生成并安装（仅自定义挂载）”。")
        return m["id"]

    def mount_tab_deploy(self, install):
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中，请稍后再部署")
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
        self.busy("正在生成并安装自定义武器挂载..." if install else "正在生成自定义武器挂载补丁...")
        self.lib_build_btn.config(state="disabled")
        self.lib_install_btn.config(state="disabled")
        try:
            r = self.core("weapon-deploy", payload={"mountId": mid, "install": bool(install)})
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
                messagebox.showinfo("安装完成", "已安装到自定义挂载并重建归档。\n请完全重启游戏后，在对应飞机的“编辑挂载”里测试。\n\n备份: " + str(ins.get("backup")))
            else:
                messagebox.showinfo("生成完成", "自定义挂载补丁已生成。\n\n" + self.last_out + "\n\n点击“生成并安装（仅自定义挂载）”才会写入游戏（需先退出游戏）。")
        finally:
            self.lib_build_btn.config(state="normal")
            self.lib_install_btn.config(state="normal")
            self.idle()

    def mount_tab_delete(self):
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
        self.mount_tab_new()
        self.mount_tab_refresh()

    def open_library_dir(self):
        r = self.core("library-info")
        d = r.get("dir") if r.get("ok") else str(TOOL_DIR / "library")
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))
        except Exception as e:
            messagebox.showinfo("武器库目录", f"{d}\n{e}")

    # ---------------- loadout schemes ----------------
    def save_scheme(self):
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
        r = self.core("loadout-save", payload=payload)
        if not r.get("ok"):
            messagebox.showerror("保存失败", str(r.get("error")))
            return
        self.current_scheme_id = r["loadout"]["id"]
        self.current_scheme_name = name
        self.log(f"已保存挂载方案: {name} ({self.current_scheme_id})；目录 {r.get('dir')}")
        messagebox.showinfo("已保存", f"挂载方案已保存：\n{self.current_scheme_id}\n\n以后点“加载方案”继续编辑。")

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
        self.mounts = [dict(m) for m in (loadout.get("mounts") or [])]
        self.row_var.set(loadout.get("row") or "")
        self.label_var.set(loadout.get("label") or "")
        self.current_scheme_id = loadout.get("id")
        self.current_scheme_name = loadout.get("name", "")
        self.refresh_plan()
        self.tabs.select(self.loadout_tab)
        self.log(f"已加载挂载方案: {loadout.get('name')} ({loadout.get('id')})，{len(self.mounts)} 个挂点")

    # ---------------- core calls ----------------
    def _runtime_python(self):
        p = Path(self.game_root) / "runtime" / "python" / "python.exe"
        return str(p)

    def _core_game(self, game, command, payload=None, extra=None):
        game = Path(game)
        core = CORE_PATH
        if not core.exists():
            return {"ok": False, "error": f"缺少核心脚本: {core}"}
        py = game / "runtime" / "python" / "python.exe"
        if not py.exists():
            return {"ok": False, "error": f"缺少游戏运行时 Python: {py}"}
        args = [str(py), "-X", "utf8", str(core), "--game-root", str(game), command] + (extra or [])
        try:
            p = subprocess.run(args, input=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=300, creationflags=CREATE_NO_WINDOW)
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
        game = self.game_var.get().strip()
        if not game:
            return
        self.game_root = Path(game)
        self.cfg["gameRoot"] = game
        save_config(self.cfg)
        self.busy("正在读取机型列表...")
        try:
            r = self.core("list-targets")
            if not r.get("ok"):
                self.idle("加载失败")
                messagebox.showerror("加载失败", r.get("error", "未知错误"))
                return
            self.targets = r["targets"]
            self.log(f"机型 {len(self.targets)} 个，游戏根: {game}")
            self.refresh_target_list()
            try:
                self.mount_tab_refresh()
            except Exception as e:
                self.log("武器挂载库刷新失败: " + str(e))
            st = self.core("status")
            if st.get("ok"):
                self.set_status("游戏运行中（安装前请退出）" if st.get("gameRunning") else "游戏已退出，可安装")
                c = st.get("cache") or {}
                self.log(f"缓存: {c.get('path')}  模板 {c.get('templates', 0)}  模型 {c.get('models', 0)}  扫描游标 {c.get('scanCursor', 0)}{' (完成)' if c.get('templatesComplete') else ''}")
            else:
                self.set_status("已加载")
        finally:
            self.idle()

    def do_check(self):
        r = self.core("status")
        p = TOOL_DIR / "tool-check.txt"
        p.write_text(json.dumps({"toolDir": str(TOOL_DIR), "gameRoot": str(self.game_root), "status": r,
                                 "core": str(CORE_PATH), "coreExists": CORE_PATH.exists()}, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        self.root.destroy()

    def on_close(self):
        self.cfg["gameRoot"] = self.game_var.get().strip()
        save_config(self.cfg)
        self.root.destroy()

    def browse_game(self):
        p = filedialog.askdirectory(initialdir=self.game_var.get() or str(self.game_root),
                                    title="选择 WarThunderOffline 根目录（含 client/data）")
        if p:
            self.game_var.set(p)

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
        if self.target and self.target["unit"] == t["unit"]:
            return
        self.target = t
        self.mounts = []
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
            self.log(f"分析 {t['name']}: {len(r['slots'])} 个可挂载槽位")
            self.set_preview(self.preview_text())
        finally:
            self.idle()

    # ---------------- mounts ----------------
    def add_mount(self):
        if not self.analysis:
            messagebox.showinfo("提示", "请先选择机型")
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
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if 0 <= idx < len(self.mounts):
            del self.mounts[idx]
            self.refresh_plan()

    def update_tree(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        if self.plan and self.plan.get("ok"):
            for i, m in enumerate(self.plan["mounts"]):
                self.tree.insert("", "end", iid=f"row{i}", values=(
                    m["slot"], Path(m["weapon"]).name, "是" if m.get("variant") else "",
                    m.get("donor") or "(无)", m["preset"], m["component"], m["count"]))
        else:
            for i, m in enumerate(self.mounts):
                w = Path(m.get("weapon", "")).name
                self.tree.insert("", "end", iid=f"row{i}", values=(
                    m.get("slot", ""), w, "是" if (m.get("variant") or {}).get("enabled") else "",
                    m.get("donor", "") or "(自动)", m.get("preset", "") or "(自动)", "", m.get("count", 1)))

    # ---------------- planning ----------------
    def make_spec(self):
        unit = self.target["unit"] if self.target else ""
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
        self._plan_job = self.root.after(250, self.refresh_plan)

    def refresh_plan(self):
        if not self.target:
            return
        self._plan_job = None
        if not self.mounts:
            self.plan = None
            self.update_tree()
            self.set_preview(self.preview_text())
            return
        self.busy("正在计算挂载...")
        try:
            r = self.core("plan", payload=self.make_spec())
            if r.get("ok"):
                self.plan = r
                self.update_tree()
                self.set_preview(self.preview_text())
                for w in r.get("warnings") or []:
                    self.log("警告: " + w)
            else:
                self.plan = None
                self.update_tree()
                self.set_preview(self.preview_text(error=r.get("error")))
                self.log("计划失败: " + str(r.get("error")))
        finally:
            self.idle()

    def preview_text(self, error=None):
        lines = []
        if self.target:
            lines.append(f"机型: {self.target['name']} ({self.target['unit']})")
        if error:
            lines.append("")
            lines.append("【错误】")
            lines.append(str(error))
            return "\n".join(lines)
        if not self.mounts:
            lines.append("尚未添加挂点。点击“添加挂点”选择槽位、武器，可勾选“生成新变体”修改当量等数据。")
            return "\n".join(lines)
        if not self.plan:
            lines.append("挂点已添加，等待计算预览...")
            return "\n".join(lines)
        p = self.plan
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
        if not self.target:
            messagebox.showinfo("提示", "请先选择机型")
            return
        if not self.mounts:
            messagebox.showinfo("提示", "请先添加至少一个挂点")
            return
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中；请等待完成后再生成/安装（避免同时读写 ACES）")
            return
        spec = self.make_spec()
        if install:
            if not messagebox.askyesno("确认安装", "将先备份 GUI/ACES/WOP 状态/entitlement，再启用补丁并重建归档。\n\n安装前必须完全退出游戏。继续？"):
                return
        self.busy("正在生成并安装补丁..." if install else "正在生成补丁...")
        self.build_btn.config(state="disabled")
        self.install_btn.config(state="disabled")
        try:
            cmd = "install" if install else "build"
            r = self.core(cmd, payload=spec)
            if not r.get("ok"):
                self.log("失败: " + str(r.get("error")))
                messagebox.showerror("失败", str(r.get("error", "未知错误")))
                return
            self.last_out = r.get("outDir", "")
            self.log(f"生成成功: {self.last_out}")
            self.log(f"  ACES: {r.get('acesPatch')}")
            self.log(f"  GUI : {r.get('guiPatch')}")
            self.log(f"  entitlement: {r.get('entitlement')}  sha={r.get('entitlementSHA256')}")
            if install:
                ins = r.get("install") or {}
                self.log(f"安装完成，备份: {ins.get('backup')}")
                messagebox.showinfo("安装完成", "已安装并重建归档。\n请完全重启游戏后测试。\n\n备份: " + str(ins.get("backup")))
            else:
                messagebox.showinfo("生成完成", "补丁已生成。\n\n" + self.last_out + "\n\n点击“生成并安装”才会写入游戏（需先退出游戏）。")
        finally:
            self.build_btn.config(state="normal")
            self.install_btn.config(state="normal")
            self.idle()

    def do_rollback(self):
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中，请等待完成后再回滚")
            return
        if not messagebox.askyesno("确认回滚", "将恢复最近一次 nuke-tool-* 备份中的 GUI/ACES/WOP 状态/entitlement。\n\n回滚前必须完全退出游戏。继续？"):
            return
        self.busy("正在回滚...")
        try:
            r = self.core("rollback")
            if not r.get("ok"):
                messagebox.showerror("回滚失败", r.get("error", "未知错误"))
                self.log("回滚失败: " + str(r.get("error")))
                return
            self.log(f"已回滚: {r.get('backup')} ({r.get('restored')} files)")
            messagebox.showinfo("回滚完成", f"已恢复 {r.get('restored')} 个文件。\n请重启游戏。")
        finally:
            self.idle()

    def open_out(self):
        if not self.last_out or not Path(self.last_out).exists():
            messagebox.showinfo("提示", "还没有生成过补丁")
            return
        os.startfile(self.last_out)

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
        if self._prebuild_running:
            messagebox.showinfo("提示", "模板缓存预建正在进行中")
            return
        if not messagebox.askyesno("预建模板缓存",
                                    "将扫描游戏全部机型，收集所有挂载的发射方式/节点模板并写入 SQLite 缓存。\n"
                                    "首次约需 1~3 分钟；之后不再重复读取。\n\n继续？"):
            return
        game = self.game_var.get().strip() or str(self.game_root)
        self._prebuild_running = True
        self._bg_result = None
        self.log("开始预建武器模板缓存（后台运行，可继续操作界面）...")
        self.set_status("后台预建模板缓存中...")

        def worker():
            try:
                r = self._core_game(game, "cache-build-templates")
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
                        command=self.on_variant_toggle).grid(row=0, column=0, columnspan=4, sticky="w")
        self.vname_var = tk.StringVar()
        self.vyield_var = tk.StringVar()
        self.vmass_var = tk.StringVar()
        self.vradius_var = tk.StringVar()
        self.vtimeout_var = tk.StringVar()
        self.vdamage_var = tk.StringVar()
        self.vicon_var = tk.StringVar()
        self.vimage_var = tk.StringVar()
        self.vlabel_var = tk.StringVar()
        rows = [
            ("变体文件名（无 .blk）", self.vname_var), ("新当量 (kt)", self.vyield_var),
            ("质量 (kg)", self.vmass_var), ("近炸半径", self.vradius_var), ("引信时间", self.vtimeout_var),
            ("weaponDamage", self.vdamage_var), ("iconType", self.vicon_var),
            ("image", self.vimage_var), ("显示名", self.vlabel_var),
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
            self._set_donor(raw.get("donor", ""))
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
            self._refresh_variant_states()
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
        # order: vname, vyield, vmass, vradius, vtimeout, vdamage, vicon, vimage, vlabel
        states = [True, has_yield, True, has_radius, has_radius, True, True, True, True]
        for e, st in zip(self.variant_entries, states):
            e.config(state="normal" if (on and st) else "disabled")
        if not has_yield:
            self.vyield_var.set("")
        if not has_radius:
            self.vradius_var.set("")
            self.vtimeout_var.set("")

    def _fill_variant_defaults(self, force=False):
        i = self.info or {}
        if force or not self.vname_var.get().strip():
            self.vname_var.set((i.get("stem") or "weapon") + "_variant")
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
        self.selected = t
        self.app.busy(f"正在分析 {t['name']} 槽位...")
        try:
            r = self.app.core("analyze", extra=["--unit", t["unit"]])
            if not r.get("ok"):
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
        self.nodes_var = tk.StringVar(value=" ".join(binding.get("nodes") or []))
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
            self.listbox.insert("end", f"{lo['name']}  [{lo['id']}]  {lo.get('unit','')}  {lo.get('mountCount',0)} 挂点")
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
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    try:
        root = tk.Tk()
        App(root, args.game_root or None, check_only=args.check)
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

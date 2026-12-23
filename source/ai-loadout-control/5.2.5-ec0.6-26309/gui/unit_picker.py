"""Shared unit-selection base and candidate pane for all picker dialogs."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from config_model import MODES, SIDES, parse_br_text


class UnitPickerBase(tk.Toplevel):
    """Common window shell and copy/swap/cross-mode actions for unit pickers."""

    feature_name = "载具"

    def __init__(self, parent, index, mode, group, side, *, title):
        super().__init__(parent)
        self.app = parent
        self.index = index
        self.mode = mode
        self.group = group
        self.side = side
        self.result = None
        self.title(title)
        self.transient(parent)

    # ── shared toolbar / common actions ────────────────────────────────
    def common_toolbar(self, parent):
        bar = ttk.Frame(parent)
        ttk.Button(bar, text="复制名称", command=self._copy_selected_names).pack(side="left", padx=2)
        ttk.Button(bar, text="交换双方载具", command=self._confirm_swap).pack(side="left", padx=2)
        mode_labels = dict(MODES)
        for source, _label in MODES:
            if source == self.mode:
                continue
            source_label = "自定义" if source == "custom" else mode_labels.get(source, source)
            ttk.Button(bar, text=f"从{source_label}模式同步列表",
                       command=lambda source=source: self._confirm_sync(source)
                       ).pack(side="left", padx=2)
        return bar

    def selected_unit_ids(self):
        raise NotImplementedError

    def swap_sides(self):
        raise NotImplementedError

    def sync_from_mode(self, source_mode):
        raise NotImplementedError

    def _copy_selected_names(self):
        ids = list(dict.fromkeys(self.selected_unit_ids()))
        if not ids:
            messagebox.showinfo("复制名称", "请先选择一个载具。", parent=self)
            return
        names = []
        for uid in ids:
            entry = self.index.by_id.get(uid, {})
            names.append(str(entry.get("name") or uid))
        text = "\n".join(names)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update_idletasks()
        self._set_status(f"已复制 {len(names)} 个载具名称到剪贴板")

    def _confirm_swap(self):
        other = "enemy" if self.side == "ally" else "ally"
        side_label = dict(SIDES).get(self.side, self.side)
        other_label = dict(SIDES).get(other, other)
        if messagebox.askyesno(
                "交换双方载具",
                f"把「{side_label}」和「{other_label}」的载具选择互换？\n"
                "（会同时修改当前窗口和另一阵营；保存配置后才会写入文件）", parent=self):
            self.swap_sides()
            self._common_changed(f"已交换「{side_label}」和「{other_label}」的载具选择")

    def _confirm_sync(self, source_mode):
        labels = dict(MODES)
        source_label = labels.get(source_mode, source_mode)
        current_label = labels.get(self.mode, self.mode)
        if messagebox.askyesno(
                "从其它模式同步",
                f"用「{source_label}」模式的对应载具选择覆盖当前「{current_label}」模式？\n"
                "（只覆盖当前阵营；保存配置后才会写入文件）", parent=self):
            self.sync_from_mode(source_mode)
            self._common_changed(f"已从「{source_label}」同步载具选择")

    def _side_entry(self, section, side):
        """Return a per-side mapping for the current selection feature."""
        value = section.get(side) if isinstance(section, dict) else None
        return value if isinstance(value, dict) else {}

    def _set_status(self, message):
        status = getattr(self.app, "status_var", None)
        if status is not None:
            try:
                status.set(message)
            except tk.TclError:
                pass

    def _notify_changed(self):
        for name in ("_set_dirty", "_request_saved_indicators"):
            method = getattr(self.app, name, None)
            if callable(method):
                try:
                    method()
                except tk.TclError:
                    pass

    def _common_changed(self, message):
        self._notify_changed()
        self._set_status(message)


class UnitPickerPane(ttk.Frame):
    """Searchable/filterable Treeview candidate list shared by pickers."""

    COLUMNS = (
        ("id", "ID", 175),
        ("name", "名称", 200),
        ("country", "国家", 120),
        ("subtree", "子树", 90),
        ("br", "BR", 50),
        ("kind", "类别", 65),
    )

    def __init__(self, parent, index, mode, *, groups, kinds, classes=None,
                 picked_provider=None, on_activate=None, on_change=None,
                 allow_helicopters=False, filters_parent=None):
        super().__init__(parent)
        self.index = index
        self.mode = mode
        self.groups = set(groups)
        self.kinds = list(kinds)
        self.classes = set(classes) if classes else None
        self.allow_helicopters = allow_helicopters
        self.picked_provider = picked_provider
        self.on_activate = on_activate
        self.on_change = on_change
        self.sort = ("id", False)
        self.matches = []
        self.br_field = "brArcade" if mode == "arcade" else "brRealistic"
        self.filters_parent = filters_parent
        self.query_var = tk.StringVar(self)
        self.br_min_var = tk.StringVar(self)
        self.br_max_var = tk.StringVar(self)
        self.country_var = tk.StringVar(self, value="（全部国家）")
        self.subtree_var = tk.StringVar(self, value="（全部子树）")
        self.kind_var = tk.StringVar(self, value="（全部类别）")
        self.only_unpicked_var = tk.BooleanVar(self, value=False)
        self._build()
        self.refresh()

    def _build(self):
        host = self.filters_parent or self
        first = ttk.Frame(host)
        first.pack(fill="x")
        ttk.Label(first, text="搜索：").pack(side="left")
        ttk.Entry(first, textvariable=self.query_var, width=22).pack(
            side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Label(first, text="BR：").pack(side="left")
        ttk.Entry(first, textvariable=self.br_min_var, width=5).pack(side="left")
        ttk.Label(first, text="–").pack(side="left")
        ttk.Entry(first, textvariable=self.br_max_var, width=5).pack(side="left", padx=(0, 8))
        if self.picked_provider is not None:
            tk.Checkbutton(first, text="只看未选", variable=self.only_unpicked_var).pack(
                side="left", padx=(0, 4))
        second = ttk.Frame(host)
        second.pack(fill="x", pady=(4, 0))
        ttk.Label(second, text="国家：").pack(side="left")
        ttk.Combobox(second, textvariable=self.country_var, state="readonly", width=18,
                     values=["（全部国家）"] + [self.index.country_label(k)
                                               for k in self.index.country_keys()]
                     ).pack(side="left", padx=(0, 8))
        ttk.Label(second, text="子树：").pack(side="left")
        ttk.Combobox(second, textvariable=self.subtree_var, state="readonly", width=14,
                     values=["（全部子树）"] + list(self.index.subtree_keys())
                     ).pack(side="left", padx=(0, 8))
        ttk.Label(second, text="类别：").pack(side="left")
        ttk.Combobox(second, textvariable=self.kind_var, state="readonly", width=12,
                     values=["（全部类别）"] + [label for _kind, label in self.kinds]
                     ).pack(side="left")

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, pady=(6, 0))
        self.tree = ttk.Treeview(frame, columns=[key for key, _label, _width in self.COLUMNS],
                                 show="headings", selectmode="extended")
        for key, label, width in self.COLUMNS:
            self.tree.heading(key, text=label,
                              command=lambda column=key: self._sort_by(column))
            self.tree.column(key, width=width, anchor="w")
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        xscroll.pack(side="bottom", fill="x")
        self.tree.tag_configure("picked", foreground="#9aa0a6")
        self.tree.bind("<Double-1>", self._activate)
        self.tree.bind("<Return>", self._activate)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.on_change and self.on_change())

        for var in (self.query_var, self.br_min_var, self.br_max_var, self.country_var,
                    self.subtree_var, self.kind_var, self.only_unpicked_var):
            var.trace_add("write", lambda *_a: self.refresh())

    def _allowed(self, entry):
        if not entry.get("inShop") or entry.get("shopGroup") not in self.groups:
            return False
        if entry.get("shopGroup") == "aviation":
            if not self.allow_helicopters and entry.get("class") == "exp_helicopter":
                return False
            if self.classes is not None and entry.get("class") not in self.classes:
                return False
        return True

    def _country(self):
        label = self.country_var.get()
        if not label or label == "（全部国家）":
            return ""
        return next((key for key in self.index.country_keys()
                     if self.index.country_label(key) == label), "")

    def _subtree(self):
        label = self.subtree_var.get()
        return "" if not label or label == "（全部子树）" else label

    def _kind(self):
        label = self.kind_var.get()
        if not label or label == "（全部类别）":
            return ""
        return next((kind for kind, value in self.kinds if value == label), "")

    def _kind_display(self, kind):
        return next((label for key, label in self.kinds if key == kind), kind or "")

    def _cell_value(self, entry, key):
        if key == "br":
            value = entry.get(self.br_field)
            return "" if value is None else value
        if key == "country":
            return self.index.country_label(entry.get("country", ""))
        if key == "subtree":
            return entry.get("subtree") or "主科技树"
        if key == "kind":
            return self._kind_display(entry.get("kind"))
        return entry.get(key, "")

    def _sort_by(self, column):
        key, reverse = self.sort
        self.sort = (column, not reverse if key == column else False)
        self.refresh()

    def _activate(self, _event=None):
        ids = self.selected_ids()
        if ids and self.on_activate:
            self.on_activate(ids[0])

    def refresh(self):
        try:
            br_min = parse_br_text(self.br_min_var.get())
            br_max = parse_br_text(self.br_max_var.get())
        except ValueError:
            br_min = br_max = None
        if br_min is None and br_max is not None:
            br_min = 1.0
        if br_max is None and br_min is not None:
            br_max = 20.0
        entries = self.index.search(
            query=self.query_var.get(), br_min=br_min, br_max=br_max,
            country=self._country(), subtree=self._subtree(), kind=self._kind(),
            mode=self.mode, group="", all_groups=True)
        picked = set(self.picked_provider() or ()) if self.picked_provider else set()
        entries = [entry for entry in entries if self._allowed(entry)]
        if self.only_unpicked_var.get():
            entries = [entry for entry in entries if entry["id"] not in picked]
        key, reverse = self.sort
        def sort_key(entry):
            if key == "id":
                value = entry.get("id", "")
            elif key == "name":
                value = entry.get("name", "")
            elif key == "country":
                value = entry.get("country", "")
            elif key == "subtree":
                value = entry.get("subtree", "")
            elif key == "kind":
                value = entry.get("kind", "")
            else:
                value = entry.get(self.br_field) if entry.get(self.br_field) is not None else 0
            return (value, entry.get("id", ""))

        entries.sort(key=sort_key, reverse=reverse)
        self.matches = [entry["id"] for entry in entries]
        self.tree.delete(*self.tree.get_children())
        for entry in entries:
            values = [self._cell_value(entry, key) for key, _label, _width in self.COLUMNS]
            self.tree.insert("", "end", iid=entry["id"], values=values,
                             tags=("picked",) if entry["id"] in picked else ())

    def selected_ids(self):
        return list(self.tree.selection())

    def select_all(self):
        self.tree.selection_set(self.tree.get_children())

    def invert_selection(self):
        selected = set(self.tree.selection())
        self.tree.selection_set([iid for iid in self.tree.get_children() if iid not in selected])

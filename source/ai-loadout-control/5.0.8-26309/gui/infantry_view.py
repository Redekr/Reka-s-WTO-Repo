"""步兵后端设置窗口。

把 InfantryScenarioLauncher / infantry-plugin 的 scenario.json 配置做成
本控制台熟悉的“地图列表 + 载具列表”形式：

    mapId / era / environment / weather
    driverVehicles / vehicleUses / timeLimitMinutes
    keepEraVehicles / useSavedLoadouts

本窗口只写：

    <game root>/redekr's fix/infantry-plugin/scenario.json

游戏文件本身不会被修改。实际应用仍由 InfantryScenarioLauncher 启动的
插件服务在 begin_battle 时完成。
"""
from __future__ import annotations

import base64
import copy
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

import service_hook
import profile_admin


MAPS = (
    ("almassa", "阿尔马萨（现代城区）"),
    ("kivu", "基伍（冷战非洲）"),
    ("granitograd", "格但斯克（二战欧洲）"),
)
MAP_LABELS = dict(MAPS)
MAP_DATA_DIRS = {
    "almassa": "infantry",
    "kivu": "coldwar-infantry",
    "granitograd": "ww2-infantry",
}
ERAS = (("modern", "现代"), ("coldwar", "冷战"), ("ww2", "二战"))
ENVIRONMENTS = (
    "Dawn", "Morning", "Noon", "Day", "Evening", "Dusk", "Night",
    "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18",
)
WEATHERS = (
    "clear", "good", "hazy", "mist", "thin_clouds", "cloudy_windy", "cloudy",
    "overcast", "poor", "blind", "rain", "thunder",
)
ARMY_CLASSES = ("exp_tank", "exp_heavy_tank", "exp_tank_destroyer", "exp_SPAA")
HELI_CLASSES = ("exp_helicopter",)
FIXED_WING_CLASSES = ("exp_fighter", "exp_assault", "exp_bomber")
MAX_VEHICLES = 24
MAX_USES = 99
MAX_TIME = 999
TEAM_SIZES = (8, 12, 16)
MAX_AI_VEHICLES = 12
MAX_INFANTRY_USES_BONUS = 20
MAX_FIXED_WING_USES = 99
MAX_TEAM_ANTI_TANK_TARGET = 16
PLUGIN_SERVICE_PORT = 43173


def _service_health(timeout=0.8):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PLUGIN_SERVICE_PORT}/health", timeout=timeout) as response:
            import json as _json
            value = _json.loads(response.read().decode("utf-8"))
            return value if isinstance(value, dict) else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def _post_shutdown(profile_dir, token):
    request = urllib.request.Request(
        f"http://127.0.0.1:{PLUGIN_SERVICE_PORT}/v1/shutdown", method="POST")
    request.add_header("X-WTOFFLINE-Token", token)
    with urllib.request.urlopen(request, timeout=2.0) as response:
        return response.status
# A few vehicles are missing from vehicle-presets.json (native parser gap),
# but their real native preset is known.  Keep these explicit so the plugin
# can still validate and apply them.  Keep in sync with
# bundled-plugin/wop_infantry_plugin/patcher.py VEHICLE_PRESET_FALLBACKS.
KNOWN_FALLBACK_PRESETS = {
    "ussr_btr_90_2004": ["tank_weapon_preset_default"],
}

DEFAULT_SCENARIO = {
    "enabled": False,
    "mapId": "almassa",
    "era": "modern",
    "environment": "Day",
    "weather": "clear",
    "driverVehicles": [],
    "playerInfantryUnits": None,
    "infantryPresets": {},
    "teamAntiTankTarget": None,
    "fixedWingUnits": None,
    "fixedWingUses": 3,
    "enemyVehicles": None,
    "aiQueues": {
        "ally": {"vehicles": None, "infantry": None},
        "enemy": {"vehicles": None, "infantry": None},
    },
    "vehicleUses": 3,
    "keepEraVehicles": False,
    "timeLimitMinutes": 25,
    "teamSize": 8,
    "playerOnlyVehicles": False,
    "maxAiVehicles": 0,
    "infantryUsesBonus": 0,
    "presets": {},
    "useSavedLoadouts": True,
}


def _default_scenario():
    return copy.deepcopy(DEFAULT_SCENARIO)


def _filter_ids(values, allowed):
    result = []
    for uid in values:
        if isinstance(uid, str) and uid in allowed and uid not in result:
            result.append(uid)
    return result


def _ai_queue_problem(queues, by_id, human_by_id, allowed_kinds):
    """Return a user-facing validation error for the AI queues, or None."""
    if not isinstance(queues, dict):
        return "AI 队列配置必须是对象。"
    for side, label in (("ally", "友方 AI"), ("enemy", "敌方 AI")):
        queue = queues.get(side)
        if not isinstance(queue, dict):
            queue = {}
        for category, label_text, source in (
                ("vehicles", "载具", by_id), ("infantry", "步兵", human_by_id)):
            values = queue.get(category)
            if values is None:
                continue
            if not isinstance(values, list):
                return f"{label} {label_text}队列必须是列表。"
            seen = set()
            for uid in values:
                if not isinstance(uid, str) or not uid or uid not in source:
                    return f"{label} {label_text}队列包含无效单位：{uid}"
                if uid in seen:
                    return f"{label} {label_text}队列包含重复单位：{uid}"
                seen.add(uid)
            if category == "infantry" and not values:
                return f"{label} 步兵队列不能为空；请取消自定义或至少选择一名步兵。"
            if category == "vehicles":
                allowed = allowed_kinds.get(side)
                if allowed is not None:
                    for uid in values:
                        kind = "helicopter" if by_id[uid].get("kind") == "直升机" else "tank"
                        if kind not in allowed:
                            return f"当前地图不支持 {label} 载具队列中的 {uid}。"
    return None


def _ai_queue_vehicle_ids(queues):
    """Return AI-queue vehicle IDs in a stable order (ally, then enemy)."""
    result = []
    if not isinstance(queues, dict):
        return result
    for side in ("ally", "enemy"):
        raw_side = queues.get(side)
        if not isinstance(raw_side, dict):
            continue
        vehicles = raw_side.get("vehicles")
        if not isinstance(vehicles, list):
            continue
        for uid in vehicles:
            if isinstance(uid, str) and uid and uid not in result:
                result.append(uid)
    return result


def _swap_ai_queue_sides(queues):
    """Return a copy of the AI queues with ally and enemy exchanged.

    Both categories (vehicles and infantry) and their None/custom state swap
    together; nothing outside ``aiQueues`` is touched.
    """
    source = queues if isinstance(queues, dict) else {}

    def side(name):
        raw = source.get(name)
        raw = raw if isinstance(raw, dict) else {}
        result = {}
        for category in ("vehicles", "infantry"):
            value = raw.get(category)
            result[category] = copy.deepcopy(value) if isinstance(value, list) else None
        return result

    return {"ally": side("enemy"), "enemy": side("ally")}


def plugin_dir(root: Path) -> Path:
    return Path(root) / "redekr's fix" / "infantry-plugin"


def scenario_path(root: Path) -> Path:
    return plugin_dir(root) / "scenario.json"


def _read_plugin_info(folder: Path) -> tuple[str, str]:
    version = "unknown"
    build = "unknown"
    try:
        text = (folder / "__init__.py").read_text(encoding="utf-8-sig", errors="replace")
        match = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", text)
        if match:
            version = match.group(1)
    except OSError:
        pass
    try:
        text = (folder / "patcher.py").read_text(encoding="utf-8-sig", errors="replace")
        match = re.search(r"PLUGIN_BUILD\s*=\s*['\"]([^'\"]+)", text)
        if match:
            build = match.group(1)
    except OSError:
        pass
    return version, build


def _installed_plugin_info(root: Path) -> tuple[str, str]:
    return _read_plugin_info(plugin_dir(root) / "wop_infantry_plugin")


def _installed_plugin_version(root: Path) -> str:
    return _installed_plugin_info(root)[0]


def _bundled_plugin_info() -> tuple[str, str]:
    source = _bundled_plugin_source()
    if source is None:
        return "未内置", "unknown"
    return _read_plugin_info(source / "wop_infantry_plugin")


def _bundled_plugin_source() -> Path | None:
    candidates = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "bundled-plugin")
    candidates.append(Path(__file__).resolve().parents[1] / "bundled-plugin")
    for candidate in candidates:
        if (candidate / "wop_infantry_plugin").is_dir():
            return candidate
    return None


def load_scenario(root: Path) -> dict:
    path = scenario_path(root)
    if not path.is_file():
        return _default_scenario()
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return _default_scenario()
    if not isinstance(doc, dict):
        return _default_scenario()
    config = _default_scenario()
    config.update({key: value for key, value in doc.items() if key in DEFAULT_SCENARIO})
    return config


def save_scenario(root: Path, config: dict) -> Path:
    path = scenario_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if path.is_file():
        shutil.copy2(path, path.with_name(f"scenario.json.bak-{stamp}"))
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(config, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _unit_catalog(root: Path) -> dict:
    try:
        raw = json.loads((Path(root) / "data" / "unit-catalog.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    units = raw.get("units") if isinstance(raw, dict) else raw
    return units if isinstance(units, dict) else {}


def _vehicle_presets(root: Path) -> dict:
    for path in (
        plugin_dir(root) / "vehicle-presets.json",
        Path(root) / "work" / "infantry-plugin" / "vehicle-presets.json",
    ):
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8-sig"))
                units = raw.get("units") if isinstance(raw, dict) else None
                if isinstance(units, dict):
                    return units
            except (OSError, ValueError):
                pass
    return {}


def _display_names(root: Path) -> dict:
    try:
        from catalog_view import load_unit_display_names
        names = load_unit_display_names(Path(root))
        if names:
            return names
    except Exception:
        pass
    names = {}
    for path in (
        Path(root) / "data" / "lang" / "units.csv",
        Path(root) / "data" / "units.csv",
    ):
        if not path.is_file():
            continue
        try:
            for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                parts = line.split(";")
                if len(parts) >= 2 and parts[0] and parts[1]:
                    names.setdefault(parts[0], parts[1])
        except OSError:
            pass
    return names


def _allowed_units(root: Path) -> list[dict]:
    units = _unit_catalog(root)
    presets = _vehicle_presets(root)
    names = _display_names(root)
    rows = []
    for uid, unit in units.items():
        if not isinstance(unit, dict) or not uid:
            continue
        group = unit.get("shopGroup")
        cls = unit.get("class")
        if group == "army" and cls in ARMY_CLASSES:
            kind = "坦克"
        elif group == "helicopters" and cls in HELI_CLASSES:
            kind = "直升机"
        else:
            continue
        rows.append({
            "id": uid,
            "name": names.get(uid, uid),
            "kind": kind,
            "country": unit.get("country", ""),
            "br": (unit.get("battleRatings") or {}).get(
                "realistic", unit.get("battleRating", 0)),
            "presets": list(presets.get(uid) or []),
        })
    rows.sort(key=lambda row: (row["kind"], row["country"], row["id"]))
    return rows


def _human_units(root: Path) -> list[dict]:
    """All human units from the catalog, across every era and country."""
    units = _unit_catalog(root)
    names = _display_names(root)
    rows = []
    for uid, unit in units.items():
        if not isinstance(unit, dict) or unit.get("class") != "exp_human":
            continue
        rows.append({
            "id": uid,
            "name": names.get(uid, uid),
            "country": unit.get("country", ""),
            "rank": unit.get("rank", 0),
            "br": (unit.get("battleRatings") or {}).get(
                "realistic", unit.get("battleRating", 0)),
            "kind": "枪械",
            "supported": True,
        })
    rows.sort(key=lambda row: (row["country"], row["rank"], row["id"]))
    return rows


HUMAN_DEPLOYMENT_FILES = (
    "data/infantry/deployment.json",
    "data/coldwar-infantry/deployment.json",
    "data/ww2-infantry/deployment.json",
)


def _saved_custom_presets(root: Path) -> dict:
    """Unit/vehicle -> custom preset block names found in local profiles."""
    block = re.compile(r"(?m)^(custom[A-Za-z0-9_]*)\s*\{")
    table = {}
    try:
        profiles = sorted((Path(root) / "Save").glob("*"))
    except OSError:
        return table
    for profile in profiles:
        folder = profile / "custom-loadouts"
        if not folder.is_dir():
            continue
        try:
            paths = sorted(folder.glob("*.blk"))
        except OSError:
            continue
        for path in paths:
            try:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            for name in block.findall(text):
                names = table.setdefault(path.stem, [])
                if name not in names:
                    names.append(name)
    return table


def _human_preset_options(root: Path, include_custom: bool = True) -> dict:
    """Human unit id -> native presets, anti-armor roles and custom presets."""
    options = {}
    for relative in HUMAN_DEPLOYMENT_FILES:
        try:
            raw = json.loads((Path(root) / relative).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        units = raw.get("units") if isinstance(raw, dict) else None
        if not isinstance(units, dict):
            continue
        for uid, entry in units.items():
            if not isinstance(entry, dict) or entry.get("kind") != "human":
                continue
            info = options.setdefault(uid, {"presets": [], "roles": {}, "custom": set()})
            for preset in entry.get("presets") or []:
                if isinstance(preset, str) and preset and preset not in info["presets"]:
                    info["presets"].append(preset)
            for preset, role in (entry.get("antiArmorPresets") or {}).items():
                if isinstance(preset, str) and isinstance(role, str):
                    info["roles"].setdefault(preset, role)
    if include_custom:
        for uid, presets in _saved_custom_presets(root).items():
            info = options.get(uid)
            if info is None:
                continue
            for preset in presets:
                if preset not in info["presets"]:
                    info["presets"].append(preset)
                info["custom"].add(preset)
    return options


def _fixed_wing_units(root: Path) -> list[dict]:
    """Fixed-wing aircraft are shown for filtering/future work, not selectable."""
    units = _unit_catalog(root)
    names = _display_names(root)
    rows = []
    for uid, unit in units.items():
        if not isinstance(unit, dict) or unit.get("class") not in FIXED_WING_CLASSES:
            continue
        rows.append({
            "id": uid,
            "name": names.get(uid, uid),
            "country": unit.get("country", ""),
            "rank": unit.get("rank", 0),
            "br": (unit.get("battleRatings") or {}).get(
                "realistic", unit.get("battleRating", 0)),
            "kind": "固定翼",
            "supported": True,
        })
    rows.sort(key=lambda row: (row["country"], row["rank"], row["id"]))
    return rows


class InfantryScenarioDialog(tk.Toplevel):
    def __init__(self, parent, root: Path):
        super().__init__(parent)
        try:
            self.transient(parent)
        except tk.TclError:
            pass
        self.title("步兵后端设置 · InfantryScenarioLauncher 配置（随统一后端自动加载）")
        self.geometry("1100x760")
        self.minsize(900, 620)
        self.root = Path(root)
        self.config_doc = load_scenario(self.root)
        self.rows = _allowed_units(self.root)
        self.by_id = {row["id"]: row for row in self.rows}
        self.human_rows = _human_units(self.root)
        self.fixed_rows = _fixed_wing_units(self.root)
        self.human_by_id = {row["id"]: row for row in self.human_rows}
        self.fixed_by_id = {row["id"]: row for row in self.fixed_rows}
        self.human_units: list[str] = []
        self.fixed_units: list[str] = []
        self.chosen: dict[str, str | None] = {}
        self.explicit_presets: dict[str, list[str]] = {}
        self.infantry_presets: dict[str, list[str]] = {}
        self.team_anti_tank_target: int | None = None
        self.ai_queues = {
            "ally": {"vehicles": None, "infantry": None},
            "enemy": {"vehicles": None, "infantry": None},
        }
        self._service_proc = None
        self._service_busy = False
        self._service_poll_job = None
        self._build()
        self._load_fields()
        try:
            self.lift()
            self.focus_force()
            self.attributes("-topmost", True)
            self.after(300, lambda: self.attributes("-topmost", False))
        except tk.TclError:
            pass

    # ── 插件服务控制 ────────────────────────────────────────────────────
    def _service_profile_dir(self, health):
        value = (health or {}).get("profileDir")
        return Path(value) if isinstance(value, str) and value else None

    def _service_runtime_token(self, health):
        profile = self._service_profile_dir(health)
        if profile is None:
            return None, None
        path = profile / "runtime.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return profile, None
        return profile, data.get("token") if isinstance(data, dict) else None

    def _apply_service_status(self, health, error=None):
        if error:
            self.service_state_var.set(f"检测失败：{error}")
            self.service_note_var.set("")
            return
        if not health:
            self.service_state_var.set("未运行（端口 43173 无响应）")
            self.service_note_var.set("启动后可点「启动游戏（插件模式）」")
            self.service_start_btn.configure(state="normal")
            self.service_stop_btn.configure(state="disabled")
            return
        pid = health.get("pid", "?")
        profile = self._service_profile_dir(health)
        self.service_state_var.set(f"运行中（pid={pid}）")
        self.service_note_var.set(f"数据目录：{profile}" if profile else "")
        self.service_start_btn.configure(state="disabled")
        self.service_stop_btn.configure(state="normal")

    def _refresh_service_status(self):
        if self._service_busy:
            return
        def worker():
            health = _service_health(1.0)
            try:
                self.after(0, lambda: self._apply_service_status(health))
            except tk.TclError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _schedule_service_poll(self):
        try:
            self._service_poll_job = self.after(3000, self._poll_service)
        except tk.TclError:
            self._service_poll_job = None

    def _poll_service(self):
        self._service_poll_job = None
        if self.winfo_exists():
            self._refresh_service_status()
            self._schedule_service_poll()

    def _is_game_running(self) -> bool:
        try:
            result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq aces.exe"],
                                    capture_output=True, text=True, timeout=3,
                                    creationflags=(0x08000000 if sys.platform == "win32" else 0))
            return "aces.exe" in (result.stdout or "").lower()
        except (OSError, subprocess.SubprocessError):
            return False

    def _ensure_plugin_service(self):
        health = _service_health(1.0)
        if health:
            return health
        plugin = plugin_dir(self.root)
        runner = plugin / "wop_infantry_plugin" / "runner.py"
        python = self.root / "runtime" / "python" / "python.exe"
        catalog = self.root / "data" / "unit-catalog.json"
        if not runner.is_file() or not python.is_file() or not catalog.is_file():
            raise RuntimeError("插件或游戏运行时文件不完整。")
        data_dir = self.root / "work" / ("infantry-control-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        data_dir.mkdir(parents=True, exist_ok=True)
        flags = 0x08000000 if sys.platform == "win32" else 0
        self._service_proc = subprocess.Popen(
            [str(python), str(runner), "--data", str(data_dir),
             "--catalog", str(catalog), "--port", str(PLUGIN_SERVICE_PORT)],
            cwd=str(self.root), creationflags=flags,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proc = self._service_proc
        deadline = time.time() + 15
        health = None
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            health = _service_health(0.8)
            if health and health.get("pid") == proc.pid:
                return health
            time.sleep(0.25)
        raise RuntimeError("插件服务未在 15 秒内就绪，请查看 infantry-plugin\\plugin.log")

    def _start_plugin_service(self):
        if self._service_busy:
            return
        self._service_busy = True
        self.service_start_btn.configure(state="disabled")
        self.service_note_var.set("正在启动插件服务…")

        def worker():
            health = None
            error = None
            try:
                health = self._ensure_plugin_service()
            except Exception as exc:  # noqa: BLE001
                error = exc

            def finish():
                self._service_busy = False
                if health is not None:
                    self._apply_service_status(health)
                    self.service_note_var.set("插件服务已启动；现在可点「启动游戏（插件模式）」")
                else:
                    self.service_state_var.set("启动失败")
                    self.service_note_var.set(str(error or "请查看 infantry-plugin\\plugin.log"))
                    self.service_start_btn.configure(state="normal")
                    self.service_stop_btn.configure(state="disabled")
            try:
                self.after(0, finish)
            except tk.TclError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _ps_quote(value) -> str:
        return "'" + str(value).replace("'", "''") + "'"

    def _launch_game(self):
        if self._service_busy:
            return
        if self._is_game_running():
            messagebox.showinfo("游戏已在运行", "检测到 aces.exe 正在运行。\n请先退出游戏/对局，再启动新的插件模式对局。",
                                parent=self)
            return
        start_script = self.root / "Start-Offline.ps1"
        if not start_script.is_file():
            messagebox.showerror("无法启动游戏", f"未找到：\n{start_script}", parent=self)
            return
        self._service_busy = True
        self.service_start_btn.configure(state="disabled")
        self.service_stop_btn.configure(state="disabled")
        self.service_note_var.set("正在准备插件服务并请求管理员权限…")

        def worker():
            health = None
            error = None
            try:
                health = self._ensure_plugin_service()
                if not health:
                    raise RuntimeError("插件服务未就绪")
                profile = self._service_profile_dir(health)
                if profile is None:
                    raise RuntimeError("插件服务没有返回 profileDir")
                # Pass the profile through -EncodedCommand: Start-Process
                # -ArgumentList mangles quoted paths in some Windows builds.
                inner = ("& " + self._ps_quote(start_script)
                         + " -DataDir " + self._ps_quote(profile))
                encoded = base64.b64encode(inner.encode("utf-16-le")).decode("ascii")
                outer = ("Start-Process -FilePath 'powershell.exe' -Verb RunAs "
                         "-ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass',"
                         "'-EncodedCommand','" + encoded + "')")
                subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                  "-Command", outer],
                                 cwd=str(self.root),
                                 creationflags=(0x08000000 if sys.platform == "win32" else 0))
            except Exception as exc:  # noqa: BLE001
                error = exc

            def finish():
                self._service_busy = False
                if error is None and health is not None:
                    self._apply_service_status(health)
                    self.service_note_var.set("已请求管理员权限启动游戏；请在 UAC 提示中允许。")
                else:
                    self.service_state_var.set("启动游戏失败")
                    self.service_note_var.set(str(error or "未知错误"))
                    self.service_start_btn.configure(state="normal")
                    self.service_stop_btn.configure(state="normal" if health else "disabled")
            try:
                self.after(0, finish)
            except tk.TclError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _stop_plugin_service(self):
        if self._service_busy:
            return
        health = _service_health(1.0)
        if not health:
            self._apply_service_status(None)
            return
        profile, token = self._service_runtime_token(health)
        if not token:
            messagebox.showerror(
                "无法停止插件服务",
                f"找不到服务令牌：\n{profile}\n\n请在任务管理器中手动结束该 Python 进程。",
                parent=self)
            return
        if not messagebox.askyesno(
                "停止插件服务",
                "停止后当前游戏/对局将无法继续使用步兵插件。\n\n继续吗？", parent=self):
            return
        self._service_busy = True
        self.service_stop_btn.configure(state="disabled")
        def worker():
            error = None
            try:
                _post_shutdown(profile, token)
            except Exception as exc:  # noqa: BLE001
                error = exc
            for _ in range(30):
                if not _service_health(0.5):
                    break
                time.sleep(0.1)
            def finish():
                self._service_busy = False
                if error is not None:
                    self.service_note_var.set(f"停止失败：{error}")
                else:
                    self._apply_service_status(None)
                    self.service_note_var.set("插件服务已停止")
            try:
                self.after(0, finish)
            except tk.TclError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def destroy(self):
        if self._service_poll_job is not None:
            try:
                self.after_cancel(self._service_poll_job)
            except tk.TclError:
                pass
            self._service_poll_job = None
        super().destroy()

    # ── UI ──────────────────────────────────────────────────────────────
    def _build(self) -> None:
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        self.enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="启用自定义步兵场景", variable=self.enabled_var).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

        form = ttk.Frame(top)
        form.grid(row=1, column=0, columnspan=2, sticky="we")
        ttk.Label(form, text="地图").grid(row=0, column=0, sticky="e", padx=4, pady=2)
        self.map_var = tk.StringVar()
        self.map_box = ttk.Combobox(form, textvariable=self.map_var, state="readonly", width=28)
        self.map_box["values"] = [label for _, label in MAPS]
        self.map_box.grid(row=0, column=1, sticky="w", padx=4, pady=2)
        self.map_box.bind("<<ComboboxSelected>>", lambda _e: self._refresh_map_support())

        ttk.Label(form, text="时代").grid(row=0, column=2, sticky="e", padx=4, pady=2)
        self.era_var = tk.StringVar()
        self.era_box = ttk.Combobox(form, textvariable=self.era_var, state="readonly", width=18)
        self.era_box["values"] = [label for _, label in ERAS]
        self.era_box.grid(row=0, column=3, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="时段").grid(row=1, column=0, sticky="e", padx=4, pady=2)
        self.env_var = tk.StringVar()
        self.env_box = ttk.Combobox(form, textvariable=self.env_var, state="readonly", width=18)
        self.env_box["values"] = ENVIRONMENTS
        self.env_box.grid(row=1, column=1, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="天气").grid(row=1, column=2, sticky="e", padx=4, pady=2)
        self.weather_var = tk.StringVar()
        self.weather_box = ttk.Combobox(form, textvariable=self.weather_var,
                                        state="readonly", width=18)
        self.weather_box["values"] = WEATHERS
        self.weather_box.grid(row=1, column=3, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="每台出击次数").grid(row=2, column=0, sticky="e", padx=4, pady=2)
        self.uses_var = tk.StringVar(value="3")
        ttk.Spinbox(form, from_=1, to=MAX_USES, textvariable=self.uses_var,
                    width=8).grid(row=2, column=1, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="对局时长（分钟）").grid(row=2, column=2, sticky="e", padx=4, pady=2)
        self.time_var = tk.StringVar(value="25")
        ttk.Spinbox(form, from_=1, to=MAX_TIME, textvariable=self.time_var,
                    width=8).grid(row=2, column=3, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="每队人数").grid(row=3, column=0, sticky="e", padx=4, pady=2)
        self.team_var = tk.StringVar(value="8v8")
        team_box = ttk.Combobox(
            form, textvariable=self.team_var, state="readonly", width=10,
            values=[f"{value}v{value}" for value in TEAM_SIZES])
        team_box.grid(row=3, column=1, sticky="w", padx=4, pady=2)
        self.team_total_var = tk.StringVar(value="总人数 16 · AI 15")
        ttk.Label(form, textvariable=self.team_total_var).grid(
            row=3, column=2, columnspan=2, sticky="w", padx=4, pady=2)
        self.team_var.trace_add("write", lambda *_a: self._update_team_total())

        self.keep_era_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(form, text="保留该时代原版 AI 载具", variable=self.keep_era_var).grid(
            row=4, column=1, sticky="w", padx=4, pady=2)
        self.saved_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(form, text="允许选择存档中的自定义挂载", variable=self.saved_var).grid(
            row=4, column=3, sticky="w", padx=4, pady=2)

        self.player_only_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(form, text="我加入的载具只对我可用（队友 AI 不使用）",
                        variable=self.player_only_var).grid(
            row=5, column=1, columnspan=3, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="AI 场上载具上限").grid(row=6, column=0, sticky="e", padx=4, pady=2)
        self.max_ai_var = tk.StringVar(value="0")
        ttk.Spinbox(form, from_=0, to=MAX_AI_VEHICLES, textvariable=self.max_ai_var,
                    width=8).grid(row=6, column=1, sticky="w", padx=4, pady=2)
        ttk.Label(form, text="0 = 不限").grid(row=6, column=2, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="步兵重生次数 +").grid(row=6, column=3, sticky="e", padx=4, pady=2)
        self.infantry_bonus_var = tk.StringVar(value="0")
        ttk.Spinbox(form, from_=0, to=MAX_INFANTRY_USES_BONUS,
                    textvariable=self.infantry_bonus_var, width=8).grid(
            row=6, column=4, sticky="w", padx=4, pady=2)

        ttk.Label(form, text="固定翼重生次数").grid(row=7, column=0, sticky="e", padx=4, pady=2)
        self.fixed_wing_uses_var = tk.StringVar(value="3")
        ttk.Spinbox(form, from_=1, to=MAX_FIXED_WING_USES,
                    textvariable=self.fixed_wing_uses_var, width=8).grid(
            row=7, column=1, sticky="w", padx=4, pady=2)
        ttk.Label(form, text="1~99").grid(row=7, column=2, sticky="w", padx=4, pady=2)

        self.map_warning_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.map_warning_var, padding=(12, 0),
                  foreground="#b00000", wraplength=1000, justify="left").pack(fill="x")

        self.status_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.status_var, padding=(12, 0),
                  foreground="#666666").pack(fill="x")
        self.plugin_version_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.plugin_version_var, padding=(12, 0),
                  foreground="#666666").pack(fill="x")

        profile_bar = ttk.Frame(self, padding=(10, 2))
        profile_bar.pack(fill="x")
        ttk.Label(profile_bar, text="存档操作（游戏必须完全关闭）").pack(side="left")
        ttk.Button(profile_bar, text="解锁所有枪械/配件",
                   command=lambda: self._profile_action("unlock_all")).pack(side="left", padx=4)
        ttk.Button(profile_bar, text="重置枪械/配件",
                   command=lambda: self._profile_action("reset")).pack(side="left", padx=4)
        self.profile_status_var = tk.StringVar()
        ttk.Label(profile_bar, textvariable=self.profile_status_var,
                  foreground="#666666").pack(side="left", padx=8)

        filters = ttk.Frame(self, padding=(10, 4))
        filters.pack(fill="x")
        ttk.Label(filters, text="搜索").pack(side="left")
        self.query_var = tk.StringVar()
        entry = ttk.Entry(filters, textvariable=self.query_var, width=20)
        entry.pack(side="left", padx=(4, 8))
        self.query_var.trace_add("write", lambda *_a: self._refresh_left())
        ttk.Label(filters, text="阵营").pack(side="left")
        self.country_var = tk.StringVar(value="全部")
        self.country_box = ttk.Combobox(filters, textvariable=self.country_var,
                                        state="readonly", width=15,
                                        values=("全部",))
        self.country_box.pack(side="left", padx=4)
        self.country_var.trace_add("write", lambda *_a: self._refresh_left())
        ttk.Label(filters, text="类型").pack(side="left")
        self.kind_var = tk.StringVar(value="全部")
        kind_box = ttk.Combobox(filters, textvariable=self.kind_var, state="readonly",
                                width=10, values=("全部", "坦克", "直升机", "固定翼", "枪械"))
        kind_box.pack(side="left", padx=4)
        self.kind_var.trace_add("write", lambda *_a: self._refresh_left())
        ttk.Label(filters, text="排序").pack(side="left")
        self.sort_var = tk.StringVar(value="名称")
        sort_box = ttk.Combobox(filters, textvariable=self.sort_var, state="readonly",
                                width=8, values=("名称", "国家", "类型", "BR"))
        sort_box.pack(side="left", padx=4)
        self.sort_var.trace_add("write", lambda *_a: self._refresh_left())
        self.sort_order_var = tk.StringVar(value="升序")
        order_box = ttk.Combobox(filters, textvariable=self.sort_order_var, state="readonly",
                                 width=6, values=("升序", "降序"))
        order_box.pack(side="left", padx=4)
        self.sort_order_var.trace_add("write", lambda *_a: self._refresh_left())
        ttk.Label(filters, text="双击左侧加入；右侧双击移除").pack(side="left", padx=8)
        self.count_var = tk.StringVar()
        ttk.Label(filters, textvariable=self.count_var).pack(side="right")

        orderbar = ttk.Frame(self, padding=(10, 0, 10, 4))
        orderbar.pack(fill="x")
        ttk.Label(orderbar, text="队列排序").pack(side="left")
        self.auto_sort_var = tk.StringVar(value="按国家+类型")
        ttk.Combobox(orderbar, textvariable=self.auto_sort_var, state="readonly", width=14,
                     values=("按国家", "按类型", "按国家+类型", "按BR")).pack(side="left", padx=4)
        self.auto_sort_desc_var = tk.StringVar(value="升序")
        ttk.Combobox(orderbar, textvariable=self.auto_sort_desc_var, state="readonly", width=6,
                     values=("升序", "降序")).pack(side="left", padx=4)
        ttk.Button(orderbar, text="自动排序", command=self._auto_sort_queue).pack(side="left", padx=4)
        ttk.Separator(orderbar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(orderbar, text="上移", command=lambda: self._move_selected(-1)).pack(side="left", padx=2)
        ttk.Button(orderbar, text="下移", command=lambda: self._move_selected(1)).pack(side="left", padx=2)
        ttk.Button(orderbar, text="置顶", command=lambda: self._move_selected(-9999)).pack(side="left", padx=2)
        ttk.Button(orderbar, text="置底", command=lambda: self._move_selected(9999)).pack(side="left", padx=2)
        ttk.Label(orderbar, text="手动排序只作用于载具；枪械固定排在后面",
                  foreground="#666666").pack(side="left", padx=12)

        # Pack the action/save bars before the expanding body.  Otherwise a
        # longer window content (for example the new AI equipment row) can
        # clip the last packed Save/Cancel bar off the bottom of the dialog.
        bottom = ttk.Frame(self, padding=(10, 8))
        bottom.pack(side="bottom", fill="x")
        ai_bar = ttk.Frame(self, padding=(10, 2))
        ai_bar.pack(side="bottom", fill="x")
        actions = ttk.Frame(self, padding=(10, 2))
        actions.pack(side="bottom", fill="x")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=4)

        left = ttk.LabelFrame(body, text="可用单位（坦克 / 直升机 / 固定翼预览 / 枪械）", padding=4)
        self.left_tree = ttk.Treeview(
            left, columns=("name", "id", "kind", "country", "br"), show="headings", selectmode="browse")
        for column, label, width in (
            ("name", "载具", 250), ("id", "内部 ID", 180), ("kind", "类型", 70),
            ("country", "国家", 130), ("br", "BR", 55),
        ):
            self.left_tree.heading(column, text=label)
            self.left_tree.column(column, width=width, anchor="w")
        yscroll = ttk.Scrollbar(left, orient="vertical", command=self.left_tree.yview)
        self.left_tree.configure(yscrollcommand=yscroll.set)
        self.left_tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.left_tree.bind("<Double-1>", lambda _e: self._add_selected())
        body.add(left, weight=3)

        right = ttk.LabelFrame(body, text="玩家编成（载具 + 枪械）", padding=4)
        self.right_tree = ttk.Treeview(
            right, columns=("name", "id", "kind", "country", "preset"), show="headings", selectmode="browse")
        for column, label, width in (
            ("name", "载具", 230), ("id", "内部 ID", 170), ("kind", "类型", 70),
            ("country", "国家", 120), ("preset", "武器预设", 220),
        ):
            self.right_tree.heading(column, text=label)
            self.right_tree.column(column, width=width, anchor="w")
        yscroll = ttk.Scrollbar(right, orient="vertical", command=self.right_tree.yview)
        self.right_tree.configure(yscrollcommand=yscroll.set)
        self.right_tree.tag_configure("invalid", foreground="#b00000")
        self.left_tree.tag_configure("unsupported", foreground="#888888")
        self.right_tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.right_tree.bind("<Double-1>", lambda _e: self._remove_selected())
        body.add(right, weight=3)

        ttk.Button(actions, text="加入所选", command=self._add_selected).pack(side="left", padx=2)
        ttk.Button(actions, text="移除所选", command=self._remove_selected).pack(side="left", padx=2)
        ttk.Button(actions, text="清理不兼容载具", command=self._remove_incompatible).pack(side="left", padx=2)
        self.human_count_var = tk.StringVar(value="玩家枪械：读取中")
        ttk.Button(actions, text="玩家枪械编成...",
                   command=self._open_human_picker).pack(side="left", padx=2)
        ttk.Label(actions, textvariable=self.human_count_var,
                  foreground="#666666").pack(side="left", padx=2)
        ttk.Label(actions, text="挂载由部署页选择；自动 = 原生 + 存档自定义",
                  foreground="#666666").pack(side="left", padx=(12, 2))

        ttk.Button(ai_bar, text="AI 枪械小队装备...",
                   command=self._open_ai_equipment).pack(side="left", padx=2)
        ttk.Button(ai_bar, text="AI 双方队列...",
                   command=self._open_ai_queues).pack(side="left", padx=2)
        self.ai_swap_button = ttk.Button(
            ai_bar, text="交换双方 AI 队列", command=self._swap_ai_queues)
        self.ai_swap_button.pack(side="left", padx=2)
        self.ai_equipment_var = tk.StringVar(value="AI 预设：读取中")
        ttk.Label(ai_bar, textvariable=self.ai_equipment_var,
                  foreground="#666666").pack(side="left", padx=8)
        self.ai_queue_var = tk.StringVar(value="AI 队列：读取中")
        ttk.Label(ai_bar, textvariable=self.ai_queue_var,
                  foreground="#666666").pack(side="left", padx=8)

        ttk.Button(bottom, text="保存并关闭", command=self._save).pack(side="right", padx=4)
        ttk.Button(bottom, text="取消", command=self.destroy).pack(side="right", padx=4)
        self._refresh_left()
        self._refresh_right()

    def _load_fields(self) -> None:
        doc = self.config_doc
        self.enabled_var.set(bool(doc.get("enabled")))
        self.map_var.set(MAP_LABELS.get(doc.get("mapId"), MAPS[0][1]))
        self.era_var.set(dict(ERAS).get(doc.get("era"), "现代"))
        self.env_var.set(str(doc.get("environment") or "Day"))
        self.weather_var.set(str(doc.get("weather") or "clear"))
        self.uses_var.set(str(doc.get("vehicleUses") or 3))
        self.time_var.set(str(doc.get("timeLimitMinutes") or 25))
        team = doc.get("teamSize", 8)
        if team not in TEAM_SIZES:
            team = 8
        self.team_var.set(f"{team}v{team}")
        self._update_team_total()
        self.keep_era_var.set(bool(doc.get("keepEraVehicles")))
        self.saved_var.set(bool(doc.get("useSavedLoadouts", True)))
        self.player_only_var.set(bool(doc.get("playerOnlyVehicles")))
        self.max_ai_var.set(str(doc.get("maxAiVehicles") or 0))
        self.infantry_bonus_var.set(str(doc.get("infantryUsesBonus") or 0))
        self.fixed_wing_uses_var.set(str(doc.get("fixedWingUses") or 3))
        all_human = [row["id"] for row in self.human_rows]
        picked = doc.get("playerInfantryUnits")
        if isinstance(picked, list):
            self.human_units = [uid for uid in picked if uid in set(all_human)]
        else:
            self.human_units = list(all_human)
        fixed = doc.get("fixedWingUnits")
        self.fixed_units = [uid for uid in fixed if uid in self.fixed_by_id] if isinstance(fixed, list) else []
        target = doc.get("teamAntiTankTarget")
        self.team_anti_tank_target = (
            target if type(target) is int and 0 <= target <= MAX_TEAM_ANTI_TANK_TARGET else None)
        self.infantry_presets = {}
        presets_doc = doc.get("infantryPresets")
        if isinstance(presets_doc, dict):
            for uid, names in presets_doc.items():
                if uid not in self.human_by_id or not isinstance(names, list):
                    continue
                clean = [name for name in names if isinstance(name, str) and name]
                if clean:
                    self.infantry_presets[uid] = clean
        self.ai_queues = {
            "ally": {"vehicles": None, "infantry": None},
            "enemy": {"vehicles": None, "infantry": None},
        }
        raw_queues = doc.get("aiQueues")
        if isinstance(raw_queues, dict):
            for side in ("ally", "enemy"):
                raw = raw_queues.get(side)
                if not isinstance(raw, dict):
                    continue
                vehicles = raw.get("vehicles")
                if isinstance(vehicles, list):
                    self.ai_queues[side]["vehicles"] = _filter_ids(vehicles, self.by_id)
                infantry = raw.get("infantry")
                if isinstance(infantry, list):
                    self.ai_queues[side]["infantry"] = _filter_ids(
                        infantry, self.human_by_id)
        countries = sorted({row.get("country", "") for row in self._all_rows() if row.get("country")})
        self.country_box["values"] = ("全部", *countries)
        self._refresh_human_count()
        self._refresh_ai_equipment_summary()
        self.chosen = {}
        self.explicit_presets = {}
        presets = doc.get("presets") if isinstance(doc.get("presets"), dict) else {}
        for name in doc.get("driverVehicles") or []:
            if not (isinstance(name, str) and name in self.by_id):
                continue
            row = self.by_id[name]
            native = row.get("presets") or []
            names = presets.get(name) if isinstance(presets.get(name), list) else None
            if names:
                # Older GUI builds wrote [native[0]] for every vehicle, which
                # hid all other native presets and saved custom loadouts.
                # Treat that exact shape as "auto" and migrate it on save.
                if not (native and list(names) == [native[0]]):
                    self.explicit_presets[name] = list(names)
            elif not native and name in KNOWN_FALLBACK_PRESETS:
                self.explicit_presets[name] = list(KNOWN_FALLBACK_PRESETS[name])
            self.chosen[name] = None
        self._refresh_map_support()
        status = self._plugin_status()
        self.status_var.set(status)
        self.plugin_version_var.set(self._plugin_version_text())
        self._refresh_right()

    def _plugin_version_text(self) -> str:
        installed_version, installed_build = _installed_plugin_info(self.root)
        bundled_version, bundled_build = _bundled_plugin_info()
        return (f"插件版本：v{installed_version} build={installed_build}；"
                f"控制器内置：v{bundled_version} build={bundled_build}")

    def _plugin_status(self) -> str:
        installed_version, installed_build = _installed_plugin_info(self.root)
        installed = installed_version if installed_version != "unknown" else ""
        if not installed:
            return "插件状态：未检测到步兵后端。请在主窗口使用「安装 / 更新后端…」。"
        status_path = plugin_dir(self.root) / "status.json"
        try:
            status = json.loads(status_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return f"插件状态：已安装 v{installed} build={installed_build}（未找到 status.json，请重启游戏/启动器）。"
        applied = status.get("applied", 0)
        error = status.get("lastError")
        if error:
            return f"插件状态：已安装 v{installed} build={installed_build}，applied={applied}，上次错误：{error}"
        return f"插件状态：已安装 v{installed} build={installed_build}，applied={applied}。"

    def _map_allowed_kinds(self, army: str = "1") -> set[str] | None:
        """Return tank/helicopter kinds supported by the selected map."""
        data_dir = MAP_DATA_DIRS.get(self._map_id())
        if not data_dir:
            return None
        try:
            deployment = json.loads(
                (self.root / "data" / data_dir / "deployment.json").read_text(encoding="utf-8-sig"))
            bases = deployment["bases"].get(army, {})
            return {entry.get("kind") for entry in bases.values() if entry.get("kind")}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _row_kind(self, uid: str) -> str:
        row = self.by_id.get(uid) or {}
        return "helicopter" if row.get("kind") == "直升机" else "tank"

    def _incompatible_selected(self) -> list[str]:
        allowed = self._map_allowed_kinds()
        if allowed is None:
            return []
        return [uid for uid in self.chosen if self._row_kind(uid) not in allowed]

    def _ai_queue_validation_error(self) -> str | None:
        return _ai_queue_problem(
            self.ai_queues, self.by_id, self.human_by_id,
            {"ally": self._map_allowed_kinds("1"),
             "enemy": self._map_allowed_kinds("2")})

    def _refresh_map_support(self) -> None:
        allowed = self._map_allowed_kinds()
        if allowed is None:
            self.map_warning_var.set("")
        else:
            bad = self._incompatible_selected()
            if bad:
                self.map_warning_var.set(
                    f"当前地图 {self.map_var.get()} 不支持以下载具，保存会被拒绝："
                    + "、".join(bad)
                    + "。请移除它们，或换到有对应出生点的地图。")
            elif self._ai_queue_validation_error():
                self.map_warning_var.set(self._ai_queue_validation_error())
            elif "helicopter" not in allowed:
                self.map_warning_var.set(
                    f"当前地图 {self.map_var.get()} 没有直升机坪，左侧列表已隐藏直升机。")
            else:
                self.map_warning_var.set("")
        self._refresh_left()
        self._refresh_right()

    def _remove_incompatible(self) -> None:
        bad = self._incompatible_selected()
        if not bad:
            messagebox.showinfo("无需清理", "当前选择的载具都支持这张地图。", parent=self)
            return
        for uid in bad:
            self.chosen.pop(uid, None)
            self.explicit_presets.pop(uid, None)
        self._refresh_map_support()
        messagebox.showinfo("已清理", "已移除不兼容载具：" + "、".join(bad), parent=self)

    def _map_id(self) -> str:
        label = self.map_var.get()
        for map_id, map_label in MAPS:
            if map_label == label:
                return map_id
        return MAPS[0][0]

    def _all_rows(self) -> list[dict]:
        return [*self.rows, *self.human_rows, *self.fixed_rows]

    def _filtered_rows(self) -> list[dict]:
        query = self.query_var.get().strip().lower()
        kind = self.kind_var.get()
        country = self.country_var.get()
        rows = []
        for row in self._all_rows():
            if kind != "全部" and row["kind"] != kind:
                continue
            if country != "全部" and row.get("country", "") != country:
                continue
            if query and query not in row["id"].lower() and query not in row["name"].lower():
                continue
            rows.append(row)
        key = self.sort_var.get()
        reverse = self.sort_order_var.get() == "降序"
        if key == "国家":
            rows.sort(key=lambda r: (str(r.get("country", "")), str(r.get("name", ""))), reverse=reverse)
        elif key == "类型":
            rows.sort(key=lambda r: (str(r.get("kind", "")), str(r.get("name", ""))), reverse=reverse)
        elif key == "BR":
            rows.sort(key=lambda r: (float(r.get("br") or 0), str(r.get("name", ""))), reverse=reverse)
        else:
            rows.sort(key=lambda r: str(r.get("name", "")), reverse=reverse)
        return rows

    def _refresh_left(self) -> None:
        if not hasattr(self, "left_tree"):
            return
        chosen = set(self.chosen) | set(self.human_units) | set(self.fixed_units)
        self.left_tree.delete(*self.left_tree.get_children())
        allowed = self._map_allowed_kinds()
        for row in self._filtered_rows():
            if row["id"] in chosen:
                continue
            if allowed is not None and row.get("supported", True) and row["kind"] in ("坦克", "直升机"):
                kind = "helicopter" if row["kind"] == "直升机" else "tank"
                if kind not in allowed:
                    continue
            br = row["br"]
            tags = ("unsupported",) if not row.get("supported", True) else ()
            self.left_tree.insert(
                "", "end", iid=row["id"],
                values=(row["name"], row["id"], row["kind"], row["country"],
                        "" if br is None else br), tags=tags)

    def _refresh_right(self) -> None:
        if not hasattr(self, "right_tree"):
            return
        self.right_tree.delete(*self.right_tree.get_children())
        for uid in self.human_units:
            row = self.human_by_id.get(uid)
            if row is None:
                continue
            self.right_tree.insert(
                "", "end", iid=uid,
                values=(row["name"], row["id"], "枪械", row["country"], "原生/custom0 预设"))
        for uid in self.fixed_units:
            row = self.fixed_by_id.get(uid)
            if row is None:
                continue
            self.right_tree.insert(
                "", "end", iid=uid,
                values=(row["name"], row["id"], "固定翼", row["country"], "默认预设（实验）"))
        for uid in self.chosen:
            row = self.by_id.get(uid)
            if row is None:
                continue
            explicit = self.explicit_presets.get(uid)
            preset_text = "、".join(explicit) if explicit else "自动（原生+存档）"
            bad = uid in self._incompatible_selected()
            self.right_tree.insert(
                "", "end", iid=uid,
                values=(row["name"], row["id"], row["kind"], row["country"], preset_text),
                tags=("invalid",) if bad else ())
        self.count_var.set(f"已选 {len(self.chosen)} 载具 / {len(self.fixed_units)} 固定翼 / {len(self.human_units)} 枪械")

    def _add_selected(self) -> None:
        selection = self.left_tree.selection()
        if not selection:
            return
        for uid in selection:
            if uid in self.fixed_by_id:
                if uid not in self.fixed_units:
                    self.fixed_units.append(uid)
                continue
            if uid in self.human_by_id:
                if uid not in self.human_units:
                    self.human_units.append(uid)
                continue
            if len(self.chosen) >= MAX_VEHICLES:
                messagebox.showwarning("数量超限", f"最多只能选择 {MAX_VEHICLES} 台载具。", parent=self)
                break
            if uid not in self.chosen:
                self.chosen[uid] = None
                fallback = KNOWN_FALLBACK_PRESETS.get(uid)
                if fallback:
                    self.explicit_presets[uid] = list(fallback)
                else:
                    self.explicit_presets.pop(uid, None)
        self._refresh_left()
        self._refresh_right()

    def _remove_selected(self) -> None:
        for uid in self.right_tree.selection():
            if uid in self.human_by_id:
                if uid in self.human_units:
                    self.human_units.remove(uid)
                continue
            if uid in self.fixed_by_id:
                if uid in self.fixed_units:
                    self.fixed_units.remove(uid)
                continue
            self.chosen.pop(uid, None)
            self.explicit_presets.pop(uid, None)
        self._refresh_left()
        self._refresh_right()

    def _move_selected(self, delta: int) -> None:
        selection = self.right_tree.selection()
        if len(selection) != 1:
            return
        uid = selection[0]
        if uid not in self.chosen:
            messagebox.showinfo("手动排序", "手动排序只作用于队列中的载具；枪械固定在载具之后。", parent=self)
            return
        order = list(self.chosen)
        index = order.index(uid)
        new_index = max(0, min(len(order) - 1, index + delta))
        if new_index == index:
            return
        order.insert(new_index, order.pop(index))
        self.chosen = {name: self.chosen[name] for name in order}
        self._refresh_right()
        if uid in self.right_tree.get_children():
            self.right_tree.selection_set(uid)
            self.right_tree.see(uid)

    def _auto_sort_queue(self) -> None:
        if not self.chosen:
            return
        mode = self.auto_sort_var.get()
        reverse = self.auto_sort_desc_var.get() == "降序"
        def key(uid: str):
            row = self.by_id.get(uid) or {}
            country = str(row.get("country", ""))
            kind = str(row.get("kind", ""))
            br = float(row.get("br") or 0)
            name = str(row.get("name", uid))
            if mode == "按国家":
                return (country, name)
            if mode == "按类型":
                return (kind, name)
            if mode == "按BR":
                return (br, name)
            return (country, kind, name)
        order = sorted(self.chosen, key=key, reverse=reverse)
        self.chosen = {name: self.chosen[name] for name in order}
        self._refresh_right()
        self.right_tree.selection_remove(self.right_tree.selection())

    def _refresh_human_count(self) -> None:
        if hasattr(self, "human_count_var"):
            self.human_count_var.set(f"玩家枪械：{len(self.human_units)} 种")

    def _refresh_ai_equipment_summary(self) -> None:
        if not hasattr(self, "ai_equipment_var"):
            return
        target = "自动" if self.team_anti_tank_target is None else str(self.team_anti_tank_target)
        self.ai_equipment_var.set(
            f"AI 预设限制：{len(self.infantry_presets)} 单位 · 反坦克目标：{target}")
        if hasattr(self, "ai_queue_var"):
            def summary(side: str) -> str:
                queue = self.ai_queues.get(side) or {}
                vehicles = queue.get("vehicles")
                infantry = queue.get("infantry")
                if vehicles is None and infantry is None:
                    return "默认"
                vehicle_text = "默认" if vehicles is None else f"{len(vehicles)}载"
                infantry_text = "默认" if infantry is None else f"{len(infantry)}步"
                return f"{vehicle_text}/{infantry_text}"
            self.ai_queue_var.set(
                f"AI 队列：友 {summary('ally')} · 敌 {summary('enemy')}")

    def _swap_ai_queues(self) -> None:
        self.ai_queues = _swap_ai_queue_sides(self.ai_queues)
        self._refresh_ai_equipment_summary()
        self._refresh_map_support()

    def _open_human_picker(self) -> None:
        if not self.human_rows:
            messagebox.showerror("没有枪械单位", "unit-catalog.json 中没有 exp_human 单位。", parent=self)
            return
        win = tk.Toplevel(self)
        win.title("玩家枪械编成")
        win.geometry("560x620")
        win.transient(self)
        win.grab_set()
        ttk.Label(win, text="勾选/多选玩家可带进步兵局的枪械单位（跨时代、跨阵营）",
                  padding=(10, 8)).pack(fill="x")
        frame = ttk.Frame(win, padding=(10, 0))
        frame.pack(fill="both", expand=True)
        listbox = tk.Listbox(frame, selectmode="extended")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=scroll.set)
        listbox.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        rows = self.human_rows
        picked = set(self.human_units)
        for idx, row in enumerate(rows):
            label = f"{row['country']} · {row['name']} · {row['id']}"
            listbox.insert("end", label)
            if row["id"] in picked:
                listbox.selection_set(idx)
        bar = ttk.Frame(win, padding=(10, 6))
        bar.pack(fill="x")
        def select_all() -> None:
            listbox.selection_set(0, "end")
        def clear_all() -> None:
            listbox.selection_clear(0, "end")
        ttk.Button(bar, text="全选", command=select_all).pack(side="left", padx=2)
        ttk.Button(bar, text="清空", command=clear_all).pack(side="left", padx=2)
        def confirm() -> None:
            selected = [rows[idx]["id"] for idx in listbox.curselection()]
            if not selected:
                messagebox.showerror("没有选择", "至少选择一个枪械单位。", parent=win)
                return
            self.human_units = selected
            self._refresh_human_count()
            win.destroy()
        ttk.Button(bar, text="确定", command=confirm).pack(side="right", padx=2)
        ttk.Button(bar, text="取消", command=win.destroy).pack(side="right", padx=2)

    def _open_ai_queues(self) -> None:
        AiQueueDialog(self, self)

    def _open_ai_equipment(self) -> None:
        options = _human_preset_options(self.root, include_custom=bool(self.saved_var.get()))
        rows = [row for row in self.human_rows
                if row["id"] in options and options[row["id"]].get("presets")]
        if not rows:
            messagebox.showerror("没有枪械数据", "未能读取枪械单位或预设数据。", parent=self)
            return
        allowed: dict[str, set[str]] = {}
        current = self.infantry_presets if isinstance(self.infantry_presets, dict) else {}
        for row in rows:
            uid = row["id"]
            names = list(options[uid]["presets"])
            spec = current.get(uid)
            if isinstance(spec, list):
                chosen = {name for name in names if name in spec}
                allowed[uid] = chosen if chosen else set(names)
            else:
                allowed[uid] = set(names)

        win = tk.Toplevel(self)
        win.title("AI 枪械小队装备")
        win.geometry("1060x720")
        win.minsize(900, 560)
        win.transient(self)
        win.grab_set()

        top = ttk.Frame(win, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="配置每个枪械单位在 AI 小队中可随机使用的预设；全部勾选 = 不限制。",
                  wraplength=1000, justify="left").pack(anchor="w")
        target_row = ttk.Frame(top)
        target_row.pack(fill="x", pady=(8, 0))
        auto_value = (self._team_size() + 3) // 4
        auto_var = tk.BooleanVar(value=self.team_anti_tank_target is None)
        target_var = tk.StringVar(
            value=str(self.team_anti_tank_target
                      if self.team_anti_tank_target is not None else auto_value))
        ttk.Label(target_row, text="每队目标反坦克小队数（0~16）：").pack(side="left")
        spin = ttk.Spinbox(target_row, from_=0, to=MAX_TEAM_ANTI_TANK_TARGET,
                           textvariable=target_var, width=5,
                           state="disabled" if auto_var.get() else "normal")
        spin.pack(side="left", padx=(0, 8))
        def toggle_auto() -> None:
            spin.configure(state="disabled" if auto_var.get() else "normal")
        ttk.Checkbutton(target_row, text=f"自动（按队伍人数 1/4 公式，当前约 {auto_value}）",
                        variable=auto_var, command=toggle_auto).pack(side="left")
        ttk.Label(top, text="目标按反坦克小队（launcher 角色）计数，不是士兵人数；每队上限 16 个 AI 小队；"
                            "FPV 仍按原生逻辑另计；实际数量受可用反坦克预设与阵容限制。",
                  foreground="#666666").pack(anchor="w", pady=(4, 0))
        ttk.Label(top, text="有原生反坦克发射器角色的单位，勾选的 custom 预设会加入反坦克角色候选，"
                            "并计入每队目标；FPV 角色仍按原生 FPV 预设。",
                  foreground="#666666", wraplength=1000, justify="left").pack(anchor="w", pady=(2, 0))

        bar = ttk.Frame(win, padding=(10, 6))
        bar.pack(side="bottom", fill="x")

        body = ttk.PanedWindow(win, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(8, 4))

        left = ttk.Frame(body)
        filter_row = ttk.Frame(left)
        filter_row.pack(fill="x", pady=(0, 4))
        ttk.Label(filter_row, text="筛选：").pack(side="left")
        query_var = tk.StringVar()
        ttk.Entry(filter_row, textvariable=query_var).pack(side="left", fill="x", expand=True)
        tree = ttk.Treeview(left, columns=("name", "id", "country", "status"),
                            show="headings", selectmode="browse")
        for column, label, width in (("name", "枪械", 180), ("id", "内部 ID", 150),
                                     ("country", "国家", 100), ("status", "AI 预设", 130)):
            tree.heading(column, text=label)
            tree.column(column, width=width, anchor="w")
        scroll = ttk.Scrollbar(left, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        body.add(left, weight=3)

        right = ttk.LabelFrame(body, text="枪械预设", padding=8)
        unit_var = tk.StringVar(value="请选择左侧单位")
        ttk.Label(right, textvariable=unit_var).pack(anchor="w")
        preset_frame = ttk.Frame(right)
        preset_frame.pack(fill="both", expand=True, pady=(6, 0))
        buttons = ttk.Frame(right)
        buttons.pack(fill="x", pady=(8, 0))
        body.add(right, weight=2)

        state = {"unit": None, "vars": {}}

        def full_set(uid: str) -> set[str]:
            return set(options[uid]["presets"])

        def status_text(uid: str) -> str:
            chosen = allowed[uid]
            total = len(options[uid]["presets"])
            if chosen == full_set(uid):
                return "默认（全部）"
            if not chosen:
                return "未选择"
            return f"限制 {len(chosen)}/{total}"

        def save_current() -> None:
            uid = state["unit"]
            if uid is not None and state["vars"]:
                allowed[uid] = {name for name, var in state["vars"].items() if var.get()}

        def draw_unit(uid: str | None) -> None:
            for child in preset_frame.winfo_children():
                child.destroy()
            state["unit"] = uid
            state["vars"] = {}
            if uid is None:
                unit_var.set("请选择左侧单位")
                return
            row = self.human_by_id.get(uid) or {}
            info = options[uid]
            unit_var.set(f"{row.get('name', uid)} · {uid} · {row.get('country', '')}")
            role_labels = {"launcher": "反坦克发射器", "fpv": "FPV"}
            for preset in info["presets"]:
                var = tk.BooleanVar(value=preset in allowed[uid])
                state["vars"][preset] = var
                label = preset
                role = info["roles"].get(preset)
                if role:
                    label += f"  [{role_labels.get(role, role)}]"
                if preset in info["custom"]:
                    native_roles = list(dict.fromkeys(info["roles"].values()))
                    if native_roles:
                        candidate = "launcher" if "launcher" in native_roles else native_roles[0]
                        label += f"  [自定义·{role_labels.get(candidate, candidate)}候选]"
                    else:
                        label += "  [自定义]"
                ttk.Checkbutton(preset_frame, text=label, variable=var,
                                command=lambda unit=uid: on_toggle(unit)).pack(anchor="w", pady=1)

        def select_unit(uid: str | None) -> None:
            save_current()
            draw_unit(uid)

        def on_toggle(uid: str) -> None:
            if state["unit"] != uid:
                return
            allowed[uid] = {name for name, var in state["vars"].items() if var.get()}
            if tree.exists(uid):
                tree.set(uid, "status", status_text(uid))

        def select_all_current() -> None:
            uid = state["unit"]
            if uid is None:
                return
            for var in state["vars"].values():
                var.set(True)
            on_toggle(uid)

        def clear_current() -> None:
            uid = state["unit"]
            if uid is None:
                return
            for var in state["vars"].values():
                var.set(False)
            on_toggle(uid)

        def reset_all() -> None:
            for row in rows:
                uid = row["id"]
                allowed[uid] = full_set(uid)
                if tree.exists(uid):
                    tree.set(uid, "status", status_text(uid))
            draw_unit(state["unit"])

        def refresh_tree() -> None:
            save_current()
            query = query_var.get().strip().lower()
            children = tree.get_children()
            if children:
                tree.delete(*children)
            for row in rows:
                uid = row["id"]
                if query and query not in uid.lower() and query not in str(row["name"]).lower():
                    continue
                tree.insert("", "end", iid=uid,
                            values=(row["name"], uid, row["country"], status_text(uid)))
            if state["unit"] and state["unit"] in tree.get_children():
                tree.selection_set(state["unit"])
            elif state["unit"] is not None:
                select_unit(None)

        def confirm() -> None:
            save_current()
            empty_units = [row["id"] for row in rows if not allowed[row["id"]]]
            if empty_units:
                messagebox.showerror(
                    "预设为空",
                    "以下枪械单位至少需要保留一个预设：\n" + "\n".join(empty_units[:12]),
                    parent=win)
                return
            if auto_var.get():
                target = None
            else:
                try:
                    target = int(target_var.get())
                except ValueError:
                    messagebox.showerror("参数错误", "每队目标反坦克小队数必须是整数。", parent=win)
                    return
                if not 0 <= target <= MAX_TEAM_ANTI_TANK_TARGET:
                    messagebox.showerror(
                        "参数错误",
                        f"每队目标反坦克小队数必须在 0~{MAX_TEAM_ANTI_TANK_TARGET} 之间。",
                        parent=win)
                    return
            result = {}
            for row in rows:
                uid = row["id"]
                if allowed[uid] != full_set(uid):
                    result[uid] = [name for name in options[uid]["presets"]
                                   if name in allowed[uid]]
            self.infantry_presets = result
            self.team_anti_tank_target = target
            self._refresh_ai_equipment_summary()
            win.destroy()

        ttk.Button(buttons, text="全选（默认）", command=select_all_current).pack(side="left", padx=2)
        ttk.Button(buttons, text="清空", command=clear_current).pack(side="left", padx=2)
        ttk.Button(buttons, text="全部恢复默认", command=reset_all).pack(side="left", padx=2)

        ttk.Label(bar, text=f"共 {len(rows)} 个枪械单位；未配置的单位使用原生预设 + 存档自定义。",
                  foreground="#666666").pack(side="left")
        ttk.Button(bar, text="确定", command=confirm).pack(side="right", padx=2)
        ttk.Button(bar, text="取消", command=win.destroy).pack(side="right", padx=2)

        tree.bind("<<TreeviewSelect>>", lambda _event: (
            select_unit(tree.selection()[0]) if tree.selection() else None))
        query_var.trace_add("write", lambda *_args: refresh_tree())
        refresh_tree()
        if rows:
            first = rows[0]["id"]
            tree.selection_set(first)
            if state["unit"] is None:
                select_unit(first)

    def _team_size(self) -> int:
        try:
            return int(str(self.team_var.get()).split("v", 1)[0])
        except (TypeError, ValueError):
            return 8

    def _update_team_total(self) -> None:
        team = self._team_size()
        self.team_total_var.set(f"总人数 {team * 2} · AI {team * 2 - 1}")

    def _save(self) -> None:
        try:
            uses = int(self.uses_var.get())
            minutes = int(self.time_var.get())
        except ValueError:
            messagebox.showerror("参数错误", "出击次数和时长必须是整数。", parent=self)
            return
        if not 1 <= uses <= MAX_USES:
            messagebox.showerror("参数错误", f"每台出击次数必须在 1~{MAX_USES} 之间。", parent=self)
            return
        if not 1 <= minutes <= MAX_TIME:
            messagebox.showerror("参数错误", f"时长必须在 1~{MAX_TIME} 分钟之间。", parent=self)
            return
        team = self._team_size()
        if team not in TEAM_SIZES:
            messagebox.showerror("参数错误", "每队人数必须是 8 / 12 / 16。", parent=self)
            return
        try:
            max_ai = int(self.max_ai_var.get())
            infantry_bonus = int(self.infantry_bonus_var.get())
            fixed_wing_uses = int(self.fixed_wing_uses_var.get())
        except ValueError:
            messagebox.showerror("参数错误", "AI 载具上限、步兵重生次数和固定翼重生次数必须是整数。", parent=self)
            return
        if not 0 <= max_ai <= MAX_AI_VEHICLES:
            messagebox.showerror("参数错误", f"AI 载具上限必须在 0~{MAX_AI_VEHICLES} 之间。", parent=self)
            return
        if not 0 <= infantry_bonus <= MAX_INFANTRY_USES_BONUS:
            messagebox.showerror("参数错误", f"步兵重生次数加成必须在 0~{MAX_INFANTRY_USES_BONUS} 之间。", parent=self)
            return
        if not 1 <= fixed_wing_uses <= MAX_FIXED_WING_USES:
            messagebox.showerror("参数错误", f"固定翼重生次数必须在 1~{MAX_FIXED_WING_USES} 之间。", parent=self)
            return
        if not self.chosen and not self.human_units and not self.fixed_units:
            messagebox.showerror("没有单位", "至少选择一台载具、固定翼或枪械单位。", parent=self)
            return
        bad = self._incompatible_selected()
        if bad:
            messagebox.showerror(
                "地图不支持所选载具",
                f"当前地图 {self.map_var.get()} 不支持：\n" + "\n".join(bad) +
                "\n\n请移除这些载具，或换到有对应出生点的地图。",
                parent=self)
            return
        has_ai_queues = any(
            self.ai_queues[side][category] is not None
            for side in ("ally", "enemy")
            for category in ("vehicles", "infantry"))
        queue_error = self._ai_queue_validation_error()
        if queue_error:
            messagebox.showerror("AI 队列配置无效", queue_error, parent=self)
            return
        if has_ai_queues:
            installed = _installed_plugin_info(self.root)
            bundled = _bundled_plugin_info()
            if installed != bundled:
                messagebox.showerror(
                    "AI 队列需要更新插件",
                    "AI 双方队列依赖新版步兵插件。\n\n"
                    f"游戏内：v{installed[0]} build={installed[1]}\n"
                    f"控制器内置：v{bundled[0]} build={bundled[1]}\n\n"
                    "请在主窗口使用「安装 / 更新后端…」并重启游戏，再保存。",
                    parent=self)
                return
        doc = dict(self.config_doc)
        doc["enabled"] = bool(self.enabled_var.get())
        doc["mapId"] = self._map_id()
        doc["era"] = dict((label, key) for key, label in ERAS).get(self.era_var.get(), "modern")
        doc["environment"] = self.env_var.get()
        doc["weather"] = self.weather_var.get()
        doc["driverVehicles"] = list(self.chosen)
        doc["vehicleUses"] = uses
        doc["timeLimitMinutes"] = minutes
        doc["teamSize"] = team
        doc["keepEraVehicles"] = bool(self.keep_era_var.get())
        doc["useSavedLoadouts"] = bool(self.saved_var.get())
        doc["playerOnlyVehicles"] = bool(self.player_only_var.get())
        doc["maxAiVehicles"] = max_ai
        doc["infantryUsesBonus"] = infantry_bonus
        doc["playerInfantryUnits"] = list(self.human_units)
        ai_presets = {}
        for uid, names in self.infantry_presets.items():
            if uid not in self.human_by_id:
                continue
            if not isinstance(names, list) or not names or any(
                    not isinstance(name, str) or not name for name in names):
                messagebox.showerror(
                    "参数错误", f"枪械单位 {uid} 的可用预设列表无效。", parent=self)
                return
            clean = []
            for name in names:
                if name not in clean:
                    clean.append(name)
            ai_presets[uid] = clean
        target = self.team_anti_tank_target
        if target is not None and (
                type(target) is not int or not 0 <= target <= MAX_TEAM_ANTI_TANK_TARGET):
            messagebox.showerror(
                "参数错误",
                f"每队目标反坦克小队数必须在 0~{MAX_TEAM_ANTI_TANK_TARGET} 之间。",
                parent=self)
            return
        doc["infantryPresets"] = ai_presets
        doc["teamAntiTankTarget"] = target
        doc["fixedWingUnits"] = list(self.fixed_units) if self.fixed_units else None
        doc["fixedWingUses"] = fixed_wing_uses
        if has_ai_queues:
            doc["aiQueues"] = copy.deepcopy(self.ai_queues)
        else:
            doc.pop("aiQueues", None)
        # A missing entry means "auto": the plugin merges the vehicle's native
        # presets and the player's saved custom loadouts.  Only explicit
        # restrictions (or vehicles with no native preset table entry, such as
        # BTR-90) are persisted.
        presets = {}
        missing = []
        for uid in self.chosen:
            explicit = self.explicit_presets.get(uid)
            if explicit:
                presets[uid] = list(explicit)
                continue
            known = self.by_id.get(uid, {}).get("presets") or []
            fallback = KNOWN_FALLBACK_PRESETS.get(uid)
            if fallback:
                presets[uid] = list(fallback)
            elif not known:
                missing.append(uid)
        # AI queue vehicles can also carry explicit presets or known native
        # fallback entries.  Persist them so an AI queue never depends on a
        # controller-only fallback that the game plugin cannot see.
        for uid in _ai_queue_vehicle_ids(self.ai_queues):
            if uid in presets:
                continue
            explicit = self.explicit_presets.get(uid)
            if explicit:
                presets[uid] = list(explicit)
            elif uid in KNOWN_FALLBACK_PRESETS:
                presets[uid] = list(KNOWN_FALLBACK_PRESETS[uid])
        if missing:
            messagebox.showerror(
                "缺少武器预设",
                "以下载具没有可解析的原生武器预设：\n" + "\n".join(missing[:12]) +
                "\n\n请先在 scenario.json 的 presets 中指定，或换一台载具。",
                parent=self)
            return
        doc["presets"] = presets
        try:
            path = save_scenario(self.root, doc)
            # The plugin gives this text file priority for older installs.
            # Keep it in sync with the controller UI so the UI value wins.
            (path.parent / "fixedWingUses.txt").write_text(str(fixed_wing_uses) + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        message = (
            f"步兵场景配置已写入：\n{path}\n\n"
            "下次正常启动游戏即可；步兵后端已随标准后端自动加载，"
            "插件会在下一局 begin_battle 时读取这份配置。\n"
            "本次保存只修改步兵配置文件。")
        installed = _installed_plugin_info(self.root)
        bundled = _bundled_plugin_info()
        if installed != bundled:
            warning = (
                f"\n\n⚠ 插件版本不一致：游戏内 v{installed[0]} build={installed[1]}，"
                f"控制器内置 v{bundled[0]} build={bundled[1]}。\n"
                "请回到主窗口点「安装 / 更新后端…」并重启游戏；"
                "旧插件会把新字段当作未知字段，导致自定义步兵配置回退。")
            messagebox.showwarning("已保存（插件需更新）", message + warning, parent=self)
        else:
            messagebox.showinfo("已保存", message, parent=self)
        self.config_doc = doc
        self._refresh_ai_equipment_summary()
        self.status_var.set(self._plugin_status())
        self.plugin_version_var.set(self._plugin_version_text())

    def _profile_action(self, mode: str) -> None:
        if mode == "reset":
            title = "重置枪械/配件"
            detail = ("将把所有枪械/配件设为未拥有，只保留：\n"
                      "  us_m1_carbine\n"
                      "  ussr_mosin_m91\n\n"
                      "所有 human modifications 清空；非 human 单位、载具、银币等不受影响。")
        else:
            title = "解锁所有枪械/配件"
            detail = ("将把所有 exp_human 单位加入 owned/unlocked，\n"
                      "并把所有 human modification 加入 owned。\n"
                      "不会自动全部 enabled；配件仍需玩家自己选择启用。")
        try:
            status = service_hook.status(self.root)
        except Exception as exc:
            messagebox.showerror(title, f"无法检查游戏状态：{exc}", parent=self)
            return
        if status.get("gameRunning"):
            messagebox.showerror(title, "请先完全关闭游戏和服务，再操作存档。", parent=self)
            return
        profile = profile_admin.active_profile(self.root)
        if profile is None:
            messagebox.showerror(title, "找不到 Save/*/profile.sqlite3。", parent=self)
            return
        if not messagebox.askyesno(title, f"存档：{profile.name}\n\n{detail}\n\n继续吗？", parent=self):
            return
        try:
            result = profile_admin.apply(self.root, mode)
        except Exception as exc:
            messagebox.showerror(title, f"操作失败：{exc}", parent=self)
            return
        self.profile_status_var.set(
            f"存档 {result['profile']} 已更新；备份：{result['backup']}")
        messagebox.showinfo(
            title,
            f"已完成：\n存档 {result['profile']}\nrevision {result['revision']}\n"
            f"owned {result['owned']} / unlocked {result['unlocked']}\n\n"
            f"备份：\n{result['backup']}",
            parent=self)

class AiQueueDialog(tk.Toplevel):
    """Edit ordered AI vehicle/infantry rosters for both armies."""

    SIDES = (("ally", "友方 AI"), ("enemy", "敌方 AI"))
    CATEGORIES = (("vehicles", "载具"), ("infantry", "步兵"))
    SIDE_LABELS = dict(SIDES)
    SIDE_KEYS = {label: key for key, label in SIDES}
    CATEGORY_LABELS = dict(CATEGORIES)
    CATEGORY_KEYS = {label: key for key, label in CATEGORIES}

    def __init__(self, parent, owner):
        super().__init__(parent)
        self.owner = owner
        self.title("友方/敌方 AI 队列")
        self.geometry("1120x780")
        self.minsize(920, 580)
        self.transient(parent)
        self.grab_set()
        self.lists: dict[str, dict[str, list[str]]] = {}
        self.enabled: dict[str, dict[str, bool]] = {}
        source = owner.ai_queues if isinstance(owner.ai_queues, dict) else {}
        for side, _ in self.SIDES:
            raw_side = source.get(side)
            raw_side = raw_side if isinstance(raw_side, dict) else {}
            self.lists[side] = {}
            self.enabled[side] = {}
            for category, _ in self.CATEGORIES:
                raw = raw_side.get(category)
                allowed = owner.by_id if category == "vehicles" else owner.human_by_id
                if isinstance(raw, list):
                    self.enabled[side][category] = True
                    self.lists[side][category] = _filter_ids(raw, allowed)
                else:
                    self.enabled[side][category] = False
                    self.lists[side][category] = []
        self._build()
        self._refresh()
        try:
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass

    def _side_key(self) -> str:
        return self.SIDE_KEYS.get(self.side_var.get(), "ally")

    def _category_key(self) -> str:
        return self.CATEGORY_KEYS.get(self.category_var.get(), "vehicles")

    def _current_list(self) -> list[str]:
        return self.lists[self._side_key()][self._category_key()]

    def _current_enabled(self) -> bool:
        return self.enabled[self._side_key()][self._category_key()]

    def _build(self) -> None:
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="阵营").pack(side="left")
        self.side_var = tk.StringVar(value=self.SIDES[0][1])
        self.side_box = ttk.Combobox(
            top, textvariable=self.side_var, state="readonly", width=12,
            values=[label for _key, label in self.SIDES])
        self.side_box.pack(side="left", padx=(4, 12))
        ttk.Label(top, text="类别").pack(side="left")
        self.category_var = tk.StringVar(value=self.CATEGORIES[0][1])
        self.category_box = ttk.Combobox(
            top, textvariable=self.category_var, state="readonly", width=10,
            values=[label for _key, label in self.CATEGORIES])
        self.category_box.pack(side="left", padx=(4, 12))
        self.custom_var = tk.BooleanVar(value=False)
        self.custom_check = ttk.Checkbutton(
            top, text="使用自定义队列（不勾选=沿用现有默认）",
            variable=self.custom_var, command=self._on_custom_toggle)
        self.custom_check.pack(side="left", padx=(4, 0))
        self.swap_button = ttk.Button(top, text="交换双方 AI 队列",
                                      command=self._swap_sides)
        self.swap_button.pack(side="left", padx=(12, 0))

        ttk.Label(
            self,
            text="这里只编辑友方/敌方 AI 的载具与步兵名单，不能改变玩家自己的载具/枪械队列。"
                 "AI 首波固定从步兵开始；载具只会在后续 AI 重生时按现有规则出现，"
                 "所以载具队列顺序不代表严格的每命出场顺序。顶部“交换双方 AI 队列”"
                 "会同时交换双方的载具与步兵队列。",
            padding=(10, 0), foreground="#666666", wraplength=1060,
            justify="left").pack(fill="x")
        self.info_var = tk.StringVar()
        ttk.Label(self, textvariable=self.info_var, padding=(10, 4),
                  wraplength=1060, justify="left").pack(fill="x")

        bottom = ttk.Frame(self, padding=(10, 6))
        bottom.pack(side="bottom", fill="x")
        ttk.Button(bottom, text="确定", command=self._confirm).pack(side="right", padx=2)
        ttk.Button(bottom, text="取消", command=self.destroy).pack(side="right", padx=2)
        self.remove_button = ttk.Button(bottom, text="移除所选", command=self._remove_selected)
        self.remove_button.pack(side="left", padx=2)
        self.clear_button = ttk.Button(bottom, text="清空", command=self._clear_selected)
        self.clear_button.pack(side="left", padx=2)
        self.top_button = ttk.Button(bottom, text="置顶", command=lambda: self._move_selected(-9999))
        self.top_button.pack(side="left", padx=2)
        self.bottom_button = ttk.Button(bottom, text="置底", command=lambda: self._move_selected(9999))
        self.bottom_button.pack(side="left", padx=2)
        self.down_button = ttk.Button(bottom, text="下移", command=lambda: self._move_selected(1))
        self.down_button.pack(side="left", padx=2)
        self.up_button = ttk.Button(bottom, text="上移", command=lambda: self._move_selected(-1))
        self.up_button.pack(side="left", padx=2)
        self.add_button = ttk.Button(bottom, text="加入所选", command=self._add_selected)
        self.add_button.pack(side="left", padx=2)

        filters = ttk.Frame(self, padding=(10, 2))
        filters.pack(fill="x")
        ttk.Label(filters, text="搜索").pack(side="left")
        self.query_var = tk.StringVar()
        ttk.Entry(filters, textvariable=self.query_var, width=26).pack(side="left", padx=(4, 12))
        ttk.Label(filters, text="国家").pack(side="left")
        self.country_var = tk.StringVar(value="全部")
        self.country_box = ttk.Combobox(
            filters, textvariable=self.country_var, state="readonly", width=16,
            values=("全部",))
        self.country_box.pack(side="left", padx=(4, 12))
        self.count_var = tk.StringVar()
        ttk.Label(filters, textvariable=self.count_var, foreground="#666666").pack(side="left")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(4, 2))

        left = ttk.LabelFrame(body, text="可加入（当前地图/阵营可用）", padding=4)
        self.left_tree = ttk.Treeview(
            left, columns=("name", "id", "kind", "country", "br"),
            show="headings", selectmode="extended")
        for column, label, width in (("name", "名称", 230), ("id", "内部 ID", 190),
                                     ("kind", "类型", 70), ("country", "国家", 100),
                                     ("br", "BR", 50)):
            self.left_tree.heading(column, text=label)
            self.left_tree.column(column, width=width, anchor="w")
        self.left_tree.pack(side="left", fill="both", expand=True)
        self.left_scroll = ttk.Scrollbar(left, orient="vertical", command=self.left_tree.yview)
        self.left_scroll.pack(side="right", fill="y")
        self.left_tree.configure(yscrollcommand=self.left_scroll.set)
        body.add(left, weight=3)

        right = ttk.LabelFrame(body, text="已选队列（顺序保留）", padding=4)
        self.right_tree = ttk.Treeview(
            right, columns=("order", "name", "id", "kind", "country"),
            show="headings", selectmode="browse")
        for column, label, width in (("order", "#", 45), ("name", "名称", 230),
                                     ("id", "内部 ID", 190), ("kind", "类型", 70),
                                     ("country", "国家", 100)):
            self.right_tree.heading(column, text=label)
            self.right_tree.column(column, width=width, anchor="w")
        self.right_tree.tag_configure("invalid", foreground="#b00000")
        self.right_tree.pack(side="left", fill="both", expand=True)
        self.right_scroll = ttk.Scrollbar(right, orient="vertical", command=self.right_tree.yview)
        self.right_scroll.pack(side="right", fill="y")
        self.right_tree.configure(yscrollcommand=self.right_scroll.set)
        body.add(right, weight=3)

        self.side_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh())
        self.category_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh())
        self.query_var.trace_add("write", lambda *_args: self._refresh_left())
        self.country_var.trace_add("write", lambda *_args: self._refresh_left())
        self.left_tree.bind("<Double-1>", lambda _event: self._add_selected())
        self.right_tree.bind("<Double-1>", lambda _event: self._remove_selected())
        self.right_tree.bind("<<TreeviewSelect>>", lambda _event: self._update_buttons())

    def _on_custom_toggle(self) -> None:
        self.enabled[self._side_key()][self._category_key()] = bool(self.custom_var.get())
        self._refresh()

    def _swap_sides(self) -> None:
        self.lists["ally"], self.lists["enemy"] = self.lists["enemy"], self.lists["ally"]
        self.enabled["ally"], self.enabled["enemy"] = self.enabled["enemy"], self.enabled["ally"]
        self._refresh()

    def _available_rows(self) -> list[dict]:
        category = self._category_key()
        side = self._side_key()
        if category == "vehicles":
            rows = list(self.owner.rows)
            allowed = self.owner._map_allowed_kinds("1" if side == "ally" else "2")
            if allowed is not None:
                rows = [row for row in rows
                        if ("helicopter" if row.get("kind") == "直升机" else "tank") in allowed]
            return rows
        return list(self.owner.human_rows)

    def _refresh_country_values(self) -> None:
        countries = sorted({str(row.get("country", "")) for row in self._available_rows()
                            if row.get("country")})
        values = ("全部", *countries)
        self.country_box.configure(values=values)
        if self.country_var.get() not in values:
            self.country_var.set("全部")

    def _refresh(self) -> None:
        self.custom_var.set(self._current_enabled())
        self._refresh_country_values()
        self._refresh_left()
        self._refresh_right()
        self._refresh_info()
        self._update_buttons()

    def _refresh_left(self) -> None:
        if not hasattr(self, "left_tree"):
            return
        category = self._category_key()
        side = self._side_key()
        query = self.query_var.get().strip().lower()
        country = self.country_var.get()
        selected = set(self._current_list()) if self._current_enabled() else set()
        self.left_tree.delete(*self.left_tree.get_children())
        shown = 0
        for row in self._available_rows():
            if row["id"] in selected:
                continue
            if country != "全部" and row.get("country", "") != country:
                continue
            if query and query not in row["id"].lower() and query not in str(row.get("name", "")).lower():
                continue
            br = row.get("br")
            self.left_tree.insert(
                "", "end", iid=row["id"],
                values=(row.get("name", row["id"]), row["id"], row.get("kind", ""),
                        row.get("country", ""), "" if br is None else br))
            shown += 1
        selected_count = len(self._current_list()) if self._current_enabled() else 0
        self.count_var.set(
            f"可加入 {shown} 项 · 当前{self.CATEGORY_LABELS[category]}队列 {selected_count} 项")

    def _refresh_right(self) -> None:
        if not hasattr(self, "right_tree"):
            return
        self.right_tree.delete(*self.right_tree.get_children())
        if not self._current_enabled():
            return
        side = self._side_key()
        category = self._category_key()
        source = self.owner.by_id if category == "vehicles" else self.owner.human_by_id
        allowed = None
        if category == "vehicles":
            allowed = self.owner._map_allowed_kinds("1" if side == "ally" else "2")
        for index, uid in enumerate(self._current_list(), 1):
            row = source.get(uid)
            if row is None:
                continue
            tags = ()
            if category == "vehicles" and allowed is not None:
                kind = "helicopter" if row.get("kind") == "直升机" else "tank"
                if kind not in allowed:
                    tags = ("invalid",)
            self.right_tree.insert(
                "", "end", iid=uid,
                values=(index, row.get("name", uid), uid, row.get("kind", ""),
                        row.get("country", "")), tags=tags)

    def _refresh_info(self) -> None:
        side = self._side_key()
        category = self._category_key()
        team = self.owner._team_size() if hasattr(self.owner, "_team_size") else 8
        ai_count = team - 1 if side == "ally" else team
        if self._current_enabled():
            state = f"使用自定义{self.CATEGORY_LABELS[category]}队列（完整替换原有名单）"
        else:
            state = "沿用现有默认（不修改 AI 的原有该类别名单）"
        hint = ("当前阵营 AI 人数约 " + str(ai_count) + "；" + state + "。")
        if category == "vehicles":
            hint += " 首波 AI 仍从步兵开始，载具只会在后续重生时出现。"
        else:
            hint += " 队列顺序决定 AI 步兵初始分配与轮换；载具队列另行设置。"
        self.info_var.set(hint)

    def _update_buttons(self) -> None:
        if not hasattr(self, "add_button"):
            return
        enabled = self._current_enabled()
        state = "normal" if enabled else "disabled"
        for widget in (self.add_button, self.remove_button, self.up_button,
                       self.down_button, self.top_button, self.bottom_button,
                       self.clear_button):
            widget.configure(state=state)

    def _add_selected(self) -> None:
        if not self._current_enabled():
            messagebox.showinfo("未启用自定义", "请先勾选“使用自定义队列”。", parent=self)
            return
        selected = list(self.left_tree.selection())
        if not selected:
            return
        current = self._current_list()
        category = self._category_key()
        if category == "vehicles" and len(current) + len(selected) > MAX_VEHICLES:
            messagebox.showwarning("数量超限", f"AI 载具队列最多 {MAX_VEHICLES} 项。", parent=self)
            return
        for uid in selected:
            if uid not in current:
                current.append(uid)
        self._refresh()

    def _remove_selected(self) -> None:
        if not self._current_enabled():
            return
        selected = set(self.right_tree.selection())
        if not selected:
            return
        current = self._current_list()
        current[:] = [uid for uid in current if uid not in selected]
        self._refresh()

    def _move_selected(self, delta: int) -> None:
        if not self._current_enabled():
            return
        selection = self.right_tree.selection()
        if len(selection) != 1:
            return
        uid = selection[0]
        current = self._current_list()
        if uid not in current:
            return
        index = current.index(uid)
        new_index = max(0, min(len(current) - 1, index + delta))
        if new_index == index:
            return
        current.insert(new_index, current.pop(index))
        self._refresh()
        if uid in self.right_tree.get_children():
            self.right_tree.selection_set(uid)
            self.right_tree.see(uid)

    def _clear_selected(self) -> None:
        if not self._current_enabled():
            return
        self._current_list().clear()
        self._refresh()

    def _confirm(self) -> None:
        result = {}
        for side, _ in self.SIDES:
            result[side] = {}
            for category, _ in self.CATEGORIES:
                result[side][category] = (
                    list(self.lists[side][category])
                    if self.enabled[side][category] else None)
        problem = _ai_queue_problem(
            result, self.owner.by_id, self.owner.human_by_id,
            {"ally": self.owner._map_allowed_kinds("1"),
             "enemy": self.owner._map_allowed_kinds("2")})
        if problem:
            messagebox.showerror("AI 队列配置无效", problem, parent=self)
            return
        self.owner.ai_queues = result
        self.owner._refresh_ai_equipment_summary()
        self.owner._refresh_map_support()
        self.destroy()


def open_infantry_dialog(parent, root) -> None:
    InfantryScenarioDialog(parent, Path(root))

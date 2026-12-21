"""Offline profile ownership helpers for the 4.4 firearm unlock/reset buttons.

These functions only touch ``Save/<profile>/profile.sqlite3`` and its JSON
snapshot.  They never touch work/ or game archives.  The caller must ensure the
game and backend service are closed before calling :func:`apply`.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

STARTER_FIREARMS = ("us_m1_carbine", "ussr_mosin_m91")


def _catalog(root: Path) -> dict:
    raw = json.loads((Path(root) / "data" / "unit-catalog.json").read_text(encoding="utf-8-sig"))
    return raw.get("units", raw)


def _mod_catalog(root: Path) -> dict:
    raw = json.loads((Path(root) / "data" / "modification-catalog.json").read_text(encoding="utf-8-sig"))
    return raw.get("units", {})


def human_units(root: Path) -> list[str]:
    return sorted(uid for uid, unit in _catalog(root).items()
                  if isinstance(unit, dict) and unit.get("class") == "exp_human")


def profiles(root: Path) -> list[Path]:
    save = Path(root) / "Save"
    if not save.is_dir():
        return []
    return sorted((p for p in save.iterdir() if (p / "profile.sqlite3").is_file()),
                  key=lambda p: (p / "profile.sqlite3").stat().st_mtime, reverse=True)


def active_profile(root: Path) -> Path | None:
    rows = profiles(root)
    for preferred in ("Redekr",):
        for row in rows:
            if row.name == preferred:
                return row
    return rows[0] if rows else None


def _read(db_path: Path) -> tuple[int, dict, dict]:
    con = sqlite3.connect(str(db_path))
    try:
        row = con.execute("SELECT revision,value FROM profile WHERE id=1").fetchone()
    finally:
        con.close()
    if not row:
        raise ValueError("profile.sqlite3 中没有 profile 行")
    revision, encoded = row[0], row[1]
    profile = json.loads(encoded)
    return int(revision), profile, {"schemaVersion": 1, "revision": int(revision), "profile": profile}


def _write(db_path: Path, profile: dict) -> int:
    revision = None
    con = sqlite3.connect(str(db_path))
    try:
        row = con.execute("SELECT revision FROM profile WHERE id=1").fetchone()
        if not row:
            raise ValueError("profile.sqlite3 中没有 profile 行")
        revision = int(row[0]) + 1
        value = json.dumps(profile, ensure_ascii=False, separators=(",", ":"))
        with con:
            con.execute("UPDATE profile SET revision=?, value=? WHERE id=1", (revision, value))
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        con.close()
    snapshot = {"schemaVersion": 1, "revision": revision, "profile": profile}
    db_path.with_name("profile.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return revision


def _backup(profile_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = profile_dir / "profile-backups" / stamp
    target.mkdir(parents=True, exist_ok=False)
    for name in ("profile.sqlite3", "profile.json", "profile.sqlite3-wal", "profile.sqlite3-shm"):
        source = profile_dir / name
        if source.is_file():
            shutil.copy2(source, target / name)
    return target


def _reset_entry() -> dict:
    return {
        "owned": [],
        "enabled": [],
        "research": {},
        "target": "",
        "excess": 0,
        "ammunition": {},
        "spaded": False,
        "needsResearchSelection": False,
        "fullGranted": False,
    }


def apply(root: Path, mode: str, *, profile_name: str | None = None,
          keep: tuple[str, ...] = STARTER_FIREARMS) -> dict:
    """Apply ``unlock_all`` or ``reset`` to one local profile.

    Returns a small summary.  The caller must verify the game is closed.
    """
    root = Path(root)
    profile_dir = active_profile(root) if not profile_name else Path(root) / "Save" / profile_name
    if profile_dir is None or not (profile_dir / "profile.sqlite3").is_file():
        raise ValueError("找不到离线存档 profile.sqlite3")
    humans = human_units(root)
    mods = _mod_catalog(root)
    keep_set = {u for u in keep if u in humans}
    _revision, profile, _snapshot = _read(profile_dir / "profile.sqlite3")
    backup = _backup(profile_dir)
    owned = list(profile.get("ownedUnits", []))
    unlocked = list(profile.get("unlockedUnits", []))
    modifications = profile.setdefault("modifications", {})

    # Equipment modules are global human loadout entries and are not repeated
    # in every unit's modification catalog.  Add them to every firearm too.
    global_equipment = set()
    for unit_data in mods.values():
        for module, props in (unit_data.get("modules") or {}).items():
            if props.get("modClass") in ("equipment_common", "equipment_grenade", "equipment_special"):
                global_equipment.add(module)

    if mode == "unlock_all":
        for uid in humans:
            if uid not in owned:
                owned.append(uid)
            if uid not in unlocked:
                unlocked.append(uid)
            entry = modifications.setdefault(uid, _reset_entry())
            modules = list((mods.get(uid) or {}).get("modules", {})) + sorted(global_equipment)
            current = list(entry.get("owned", []))
            for module in modules:
                if module not in current:
                    current.append(module)
            entry["owned"] = current
            entry.setdefault("enabled", [])
            entry.setdefault("research", {})
            entry.setdefault("target", "")
            entry.setdefault("spaded", False)
            entry.setdefault("fullGranted", False)
    elif mode == "reset":
        remove = set(humans) - keep_set
        owned = [u for u in owned if u not in remove]
        unlocked = [u for u in unlocked if u not in remove]
        for uid in remove:
            modifications.pop(uid, None)
        for uid in keep_set:
            if uid not in owned:
                owned.append(uid)
            if uid not in unlocked:
                unlocked.append(uid)
            modifications[uid] = _reset_entry()
    else:
        raise ValueError(f"unknown profile mode: {mode}")

    profile["ownedUnits"] = list(dict.fromkeys(owned))
    profile["unlockedUnits"] = list(dict.fromkeys(unlocked))
    # Never leave a removed firearm as the hangar/army selection.
    selected = profile.get("selectedUnit")
    if selected in humans and selected not in keep_set and mode == "reset":
        profile["selectedUnit"] = next((u for u in profile["ownedUnits"] if u not in humans), "us_m2a4")
    revision = _write(profile_dir / "profile.sqlite3", profile)
    return {
        "profile": profile_dir.name,
        "mode": mode,
        "revision": revision,
        "backup": str(backup),
        "humans": len(humans),
        "owned": len(profile["ownedUnits"]),
        "unlocked": len(profile["unlockedUnits"]),
    }

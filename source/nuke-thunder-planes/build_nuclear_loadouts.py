"""Add nuclear loadouts to F-16CM / F-16CM PoBIT (B61 5/30/400kt) and
F-105D / F-111F (B28 1.45Mt).  Independent ACES + GUI patch pair."""
from __future__ import annotations
import hashlib, json, os, re, sys
from datetime import datetime
from pathlib import Path

GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuke-thunder-planes"
WOP_DIR = GAME / "redekr's fix" / "WOP-PatchLoader"
VERSION = "2.61.0.11"
# Build bases are the pre-install archives (WOP baseline + prior patches).  They
# can be overridden to rebuild a clean replacement patch from backups.
LIVE_ACES = Path(os.environ.get("NUKE_ACES_BASE", str(GAME / "client" / "aces.vromfs.bin")))
LIVE_GUI = Path(os.environ.get("NUKE_GUI_BASE", str(GAME / "client" / "gui.vromfs.bin")))
GUI_VERSION = "1.0.2"
AI_LIVES_BATTLE = GAME / "redekr's fix" / "nuclear-escalation-mode" / "stage" / "ai-lives" / "gui" / "scripts" / "offline" / "battle.nut"

sys.path.insert(0, str(GAME / "redekr's fix" / "wop-work-b"))
sys.path.insert(0, str(GAME / "tools"))
import build_f16a_b61_existing as B

F16_TARGETS = ["f_16c_block_50", "f_16c_block_52_aesa"]
B28_TARGETS = ["f-105d", "f_111f"]

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def add_slot_presets(text: str, slot_idx: int, blocks: list[str], label: str) -> str:
    slots = B.slot_blocks(text)
    if slot_idx not in slots:
        raise ValueError(f"{label}: slot {slot_idx} missing")
    existing = B.preset_blocks(slots[slot_idx])
    for block in blocks:
        m = re.search(r'"name":t\s*=\s*"([^"]+)"', block)
        if not m:
            raise ValueError(f"{label}: preset block without name")
        if m.group(1) in existing:
            raise ValueError(f"{label}: slot {slot_idx} already has {m.group(1)}")
    return B.replace_once(text, slots[slot_idx], B.insert_children(slots[slot_idx], blocks, "WeaponPreset"))

def add_weapon_preset_entries(text: str, rows: dict[str, str], label: str) -> str:
    wp = B.find_block(text, "weapon_presets")
    if not wp:
        raise ValueError(f"{label}: weapon_presets missing")
    entries = [B.make_preset_entry(name, blk) for name, blk in rows.items()]
    for name in rows:
        if f'"name":t = "{name}"' in text:
            raise ValueError(f"{label}: native preset already has {name}")
    return B.replace_once(text, wp, B.insert_children(wp, entries, "preset"))

def add_ccip(text: str, label: str) -> str:
    if '"haveCCIPForBombs"' in text and '"haveCCRPForBombs"' in text:
        return text
    anchor = '"haveCCRPForGun":b = true'
    if anchor not in text:
        anchor = '"haveCCIPForGun":b = true'
    if anchor not in text:
        raise ValueError(f"{label}: CCIP anchor missing")
    return text.replace(anchor, anchor + '\n"haveCCIPForBombs":b = true\n"haveCCRPForBombs":b = true', 1)

def loadout_file(slot: int, preset: str) -> str:
    return f'"Weapon" {{\n  "slot":i = {slot}\n  "preset":t = "{preset}"\n}}\n'

def main():
    sys.path.insert(0, str(WOP_DIR))
    import wop_patch
    wop_patch.setup_vromfs(GAME)
    import extract_resources  # noqa: F401
    import community_archive as ca

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "base-fixes" / f"{stamp}-nuclear-loadouts-f16cm-f105d-f111f"
    out_dir.mkdir(parents=True, exist_ok=False)
    sources = out_dir / "sources"
    sources.mkdir()

    with ca.open_archive(GAME, LIVE_ACES, (2, 61, 0, 11)) as (arc, table):
        f16a_model = B.decode_member(arc, table, "gamedata/flightmodels/f_16a_block_15_adf.blk")
        f16c = {u: B.decode_member(arc, table, f"gamedata/flightmodels/{u}.blk") for u in F16_TARGETS}
        b28m = {u: B.decode_member(arc, table, f"gamedata/flightmodels/{u}.blk") for u in B28_TARGETS}
        f105k = B.decode_member(arc, table, "gamedata/flightmodels/f_105d_killstreak.blk")
        f111f = b28m["f_111f"]
        if f16a_model is None or f105k is None:
            raise ValueError("donor model missing")
        f16a_b61 = B.preset_blocks(B.slot_blocks(f16a_model)[5])
        if not all(k in f16a_b61 for k in ("b61_5kt", "b61_30kt", "b61_400kt")):
            raise ValueError("F-16A B61 slot presets missing")
        f105_b61 = B.preset_blocks(B.slot_blocks(f105k)[3])
        if "b61_5kt" not in f105_b61:
            raise ValueError("F-105D killstreak B61 slot preset missing")
        f111f_mk84 = B.preset_blocks(B.slot_blocks(f111f)[3]).get("us_mk84")
        if f111f_mk84 is None:
            raise ValueError("F-111F slot3 us_mk84 missing")

    b61_slot_blocks = []
    for key in ("5kt", "30kt", "400kt"):
        b = f16a_b61[f"b61_{key}"]
        b = B.replace_once(b, '"emitter":t = "us_500lb_mk_82_001"', '"emitter":t = "bomb_2000lb_001"')
        b61_slot_blocks.append(B.strip_reqmod(b))

    b28_f105 = B.strip_reqmod(f105_b61["b61_5kt"])
    b28_f105 = B.replace_once(b28_f105, '"name":t = "b61_5kt"', '"name":t = "b28"')
    b28_f105 = B.replace_once(b28_f105, '"iconType":t = "bombs_large_nuke"', '"iconType":t = "bombs_heavy_nuke"')
    b28_f105 = B.replace_once(b28_f105, 'gamedata/weapons/bombguns/us_b61_5kt.blk', 'gamedata/weapons/bombguns/us_b28.blk')

    b28_f111 = '''    "WeaponPreset" {
      "iconType":t = "bombs_heavy_nuke"
      "name":t = "b28"
      "ShowNodes" {
        "node":t = "pylon_pivot2_lapa"
        "node":t = "pylon_pivot2"
      }
      "Weapon" {
        "trigger":t = "bombs"
        "blk":t = "gamedata/weapons/bombguns/us_b28.blk"
        "emitter":t = "pylon_bru_3a_4"
        "bullets":i = 1
        "external":b = true
        "separate":b = true
        "machLimit":r = 1.1
      }
    }'''

    native_changes = {}
    meta = []
    for u in F16_TARGETS:
        t = f16c[u]
        t = add_slot_presets(t, 5, b61_slot_blocks, u)
        rows = {f"{u}_b61_{k}_nt": f"gamedata/flightmodels/weaponpresets/{u}_b61_{k}_nt.blk" for k in ("5kt", "30kt", "400kt")}
        t = add_weapon_preset_entries(t, rows, u)
        t = add_ccip(t, u)
        native_changes[u] = t
        meta.append({"unit": u, "slot": 5, "presets": ["b61_5kt", "b61_30kt", "b61_400kt"], "rows": list(rows)})
    for u in B28_TARGETS:
        t = b28m[u]
        block = b28_f105 if u == "f_105d" else b28_f111
        t = add_slot_presets(t, 3, [block], u)
        rows = {f"{u.replace('-', '_')}_b28_nt": f"gamedata/flightmodels/weaponpresets/{u.replace('-', '_')}_b28_nt.blk"}
        t = add_weapon_preset_entries(t, rows, u)
        t = add_ccip(t, u)
        native_changes[u] = t
        meta.append({"unit": u, "slot": 3, "presets": ["b28"], "rows": list(rows)})

    base_aces = wop_patch.read_archive(LIVE_ACES)
    aces_members = dict(base_aces.members)
    l2k = {n.lower(): n for n in aces_members}
    for u, text in native_changes.items():
        key = l2k.get(f"gamedata/flightmodels/{u}.blk".lower())
        if key is None:
            raise ValueError("live ACES missing model " + u)
        aces_members[key] = text.encode("utf-8")
    added = []
    for u in F16_TARGETS:
        for k in ("5kt", "30kt", "400kt"):
            member = f"gamedata/flightmodels/weaponpresets/{u}_b61_{k}_nt.blk"
            if member.lower() in l2k:
                raise ValueError("loadout member already exists: " + member)
            aces_members[member] = loadout_file(5, f"b61_{k}").encode("utf-8"); l2k[member.lower()] = member; added.append(member)
    for u in B28_TARGETS:
        base = u.replace("-", "_")
        member = f"gamedata/flightmodels/weaponpresets/{base}_b28_nt.blk"
        if member.lower() in l2k:
            raise ValueError("loadout member already exists: " + member)
        aces_members[member] = loadout_file(3, "b28").encode("utf-8"); l2k[member.lower()] = member; added.append(member)
    aces_target = out_dir / "aces.target.vromfs.bin"
    aces_target_img = wop_patch.pack_archive(base_aces, aces_members, aces_target, archive_name="aces")
    existing_rows = [f"gamedata/flightmodels/{u}.blk" for u in native_changes]
    aces_rows = existing_rows + added
    base_hashes = base_aces.hashes(); target_hashes = aces_target_img.hashes()
    pre = {m: base_hashes[m.lower()] for m in existing_rows}
    res = {m: target_hashes[m.lower()] for m in aces_rows}
    (out_dir / "aces-manifest.json").write_text(json.dumps({"targetSHA256": aces_target_img.sha256, "preimages": pre, "results": res, "added": added}, indent=2) + "\n", encoding="utf-8")
    (out_dir / "aces-additions.json").write_text(json.dumps(added, indent=2) + "\n", encoding="utf-8")
    (out_dir / "native-source").mkdir(exist_ok=True)
    for u, text in native_changes.items():
        (out_dir / "native-source" / f"{u}.blk").write_text(text, encoding="utf-8", newline="\n")
    print("ACES target", aces_target_img.sha256, "changed", len(aces_rows))

    base_gui = wop_patch.read_archive(LIVE_GUI)
    gui_members = dict(base_gui.members)
    bg = gui_members["scripts/offline/blkgetters.nut"].decode("utf-8")
    # Fix F-16A 400kt row from the prior patch: sum_weapons entries are DataBlock
    # parameters, so removeBlock() never removed the 30kt entry.  Keep the 400kt
    # row's sum_weapons exactly one nuclear component.
    old_f16a_remove = 'sum.removeBlock("bombguns_us_b61_30kt")'
    if bg.count(old_f16a_remove) != 1:
        raise ValueError("F-16A sum_weapons marker not unique")
    bg = bg.replace(old_f16a_remove, 'sum.removeParam("bombguns_us_b61_30kt")', 1)
    wv = gui_members["scripts/weaponry/weaponryvisual.nut"].decode("utf-8")
    sbw = gui_members["scripts/slotbar/slotbarwidget.nut"].decode("utf-8")
    bk = gui_members["scripts/offline/backups.nut"].decode("utf-8")
    battle = AI_LIVES_BATTLE.read_text("utf-8")
    # Player same-aircraft respawn: native "used crew" can pre-mark isSelectable
    # false; offline canSpawn is authoritative for the nuclear/custom lineup.
    sbw_old = ('    else if (offlineCombat.isActive() && isRespawnScreen())\n'
               '      data.isSelectable = data.isSelectable && offlineCombat.canSpawn(data.unit?.name ?? "")')
    sbw_new = ('    else if (offlineCombat.isActive() && isRespawnScreen())\n'
               '      data.isSelectable = offlineCombat.canSpawn(data.unit?.name ?? "")')
    if sbw.count(sbw_old) != 1:
        raise ValueError("slotbarwidget selectable marker not unique")
    sbw2 = sbw.replace(sbw_old, sbw_new, 1)
    # Nuclear same-aircraft respawn must not show the arcade-style spare-carrier
    # window. Custom rooms already bypass requiresSpare; nuclear mode uses the
    # TDM unlimited-respawn rules and should do the same.
    bk_old = ('    && active?.modeRules.infantryUnits == null && active?.customRoom == null\n'
              '    && !isFreeNavalReserve(unit, active.modeRules) && useCount(unit) == 1')
    bk_new = ('    && active?.modeRules.infantryUnits == null && active?.customRoom == null\n'
              '    && !(active?.modeRules.nuclearEscalation ?? false)\n'
              '    && !isFreeNavalReserve(unit, active.modeRules) && useCount(unit) == 1')
    if bk.count(bk_old) != 1:
        raise ValueError("backups.requiresSpare marker not unique")
    bk2 = bk.replace(bk_old, bk_new, 1)
    if 'addF16aB61Loadouts(blk)' not in bg:
        raise ValueError("base GUI lacks F-16A helper; expected current client with prior patches")
    marker = "function loadLocal(name, path) {"
    if bg.count(marker) != 1:
        raise ValueError("loadLocal marker not unique")
    helper = r'''// ---------- Nuclear loadouts: F-16CM / F-16CM PoBIT (B61) and F-105D / F-111F (B28) ----------
function addNukeCustomPresetSlot(weapons, slotIndex, key, component) {
  if (weapons == null)
    return
  local customPresets = weapons?["custom_presets"]
  if (customPresets == null)
    customPresets = weapons.addBlock("custom_presets")
  local slot = null
  for (local i = 0; i < customPresets.blockCount(); i++) {
    let candidate = customPresets.getBlock(i)
    if ((candidate?["index"] ?? -1) == slotIndex) {
      slot = candidate
      break
    }
  }
  if (slot == null) {
    slot = customPresets.addBlock("slot")
    slot["index"] = slotIndex
  }
  if (slot?[key] == null) {
    let preset = slot.addBlock(key)
    preset[component] = 1
  }
}

function addNukeB61Row(weapons, name, source, nukeYield, damage, componentName, is400) {
  let row = addF16aCloneWeapon(weapons, name, source, true)
  if (row == null)
    return
  row.totalNuclearYield = nukeYield
  row.weaponDamage = damage
  let sum = row?.sum_weapons
  if (sum != null && is400) {
    if (sum?["bombguns_us_b61_30kt"] != null)
        sum.removeParam("bombguns_us_b61_30kt")
    sum[componentName] = 1
  }
}

function addNukeB28Row(weapons, name, source) {
  let row = addF16aCloneWeapon(weapons, name, source, true)
  if (row == null)
    return
  row.image = "!#ui/gameuiskin#bomb_big_01.avif"
  row.weaponDamage = 58000000
  row.totalNuclearYield = 1450.0
  row.totalBombRocketMass = 1053
  row.totalBombCount = 1
  row.weaponmask = 10
  let sum = row?.sum_weapons
  if (sum != null) {
    if (sum?["bombguns_us_b61_5kt"] != null)
      sum.removeParam("bombguns_us_b61_5kt")
    sum["bombguns_us_b28"] = 1
  }
}

function addNuclearLoadouts4(blk) {
  let donor = blk?["f_105d_killstreak"]?.weapons
  if (donor == null)
    return
  let donorC5 = donor?["bombguns_us_b61_5kt"]
  let donorC30 = donor?["bombguns_us_b61_30kt"]
  let donorR5 = donor?["f_105d_killstreak_b61_5kt_nt"]
  let donorR30 = donor?["f_105d_killstreak_b61_30kt_nt"]
  if (donorC5 == null || donorC30 == null || donorR5 == null || donorR30 == null)
    return
  foreach (unitName in ["f_16c_block_50", "f_16c_block_52_aesa"]) {
    let weapons = blk?[unitName]?.weapons
    if (weapons == null)
      continue
    addF16aCloneWeapon(weapons, "bombguns_us_b61_5kt", donorC5, true)
    addF16aCloneWeapon(weapons, "bombguns_us_b61_30kt", donorC30, true)
    let c400 = addF16aCloneWeapon(weapons, "bombguns_us_b61_400kt", donorC30, true)
    if (c400 != null) {
      c400.totalNuclearYield = 400.0
      c400.weaponDamage = 16000000
    }
    addNukeB61Row(weapons, unitName + "_b61_5kt_nt", donorR5, 5.0, 200000, "bombguns_us_b61_5kt", false)
    addNukeB61Row(weapons, unitName + "_b61_30kt_nt", donorR30, 30.0, 1200000, "bombguns_us_b61_30kt", false)
    addNukeB61Row(weapons, unitName + "_b61_400kt_nt", donorR30, 400.0, 16000000, "bombguns_us_b61_400kt", true)
    addF16aB61CustomPresets(weapons)
  }
  let f105Weapons = blk?["f-105d"]?.weapons
  if (f105Weapons == null)
    return
  let cB28 = addF16aCloneWeapon(f105Weapons, "bombguns_us_b28", donorC5, true)
  if (cB28 != null) {
    cB28.totalBombRocketMass = 1053
    cB28.totalBombCount = 1
    cB28.totalNuclearYield = 1450.0
    cB28.weaponDamage = 58000000
    cB28.weaponmask = 8
  }
  foreach (unitName in ["f-105d", "f_111f"]) {
    let weapons = blk?[unitName]?.weapons
    if (weapons == null)
      continue
    if (unitName == "f_111f" && cB28 != null)
      addF16aCloneWeapon(weapons, "bombguns_us_b28", f105Weapons?["bombguns_us_b28"], true)
    addNukeB28Row(weapons, unitName.replace("-", "_") + "_b28_nt", donorR5)
    addNukeCustomPresetSlot(weapons, 3, "b28", "bombguns_us_b28")
  }
}

'''
    bg2 = bg.replace(marker, helper + marker, 1)
    old_call = '  if (name == "get_wpcost_blk")\n    addF16aB61Loadouts(blk)'
    if bg2.count(old_call) != 1:
        raise ValueError("get_wpcost_blk call block not unique")
    bg2 = bg2.replace(old_call, old_call + "\n    addNuclearLoadouts4(blk)", 1)
    if B.brace_balance(bg2) != 0:
        raise ValueError("blkgetters brace imbalance")

    label_anchor = '  else if (visualItem?.name == "f_16a_b61_400kt_nt")\n    res.nameText = "B61 400kt"'
    if wv.count(label_anchor) != 1:
        raise ValueError("weaponryvisual F-16A label anchor not unique")
    labels = ('\n  else if (visualItem?.name == "f_16c_block_50_b61_5kt_nt" || visualItem?.name == "f_16c_block_52_aesa_b61_5kt_nt")\n'
              '    res.nameText = "B61 5kt"\n'
              '  else if (visualItem?.name == "f_16c_block_50_b61_30kt_nt" || visualItem?.name == "f_16c_block_52_aesa_b61_30kt_nt")\n'
              '    res.nameText = "B61 30kt"\n'
              '  else if (visualItem?.name == "f_16c_block_50_b61_400kt_nt" || visualItem?.name == "f_16c_block_52_aesa_b61_400kt_nt")\n'
              '    res.nameText = "B61 400kt"\n'
              '  else if (visualItem?.name == "f_105d_b28_nt" || visualItem?.name == "f_111f_b28_nt")\n'
              '    res.nameText = "B28 1.45Mt"')
    wv2 = wv.replace(label_anchor, label_anchor + labels, 1)

    gui_members["scripts/offline/blkgetters.nut"] = bg2.encode("utf-8")
    gui_members["scripts/weaponry/weaponryvisual.nut"] = wv2.encode("utf-8")
    gui_members["scripts/offline/battle.nut"] = battle.encode("utf-8")
    gui_members["scripts/slotbar/slotbarwidget.nut"] = sbw2.encode("utf-8")
    gui_members["scripts/offline/backups.nut"] = bk2.encode("utf-8")
    (out_dir / "sources" / "blkgetters.nut").write_text(bg2, encoding="utf-8", newline="\n")
    (out_dir / "sources" / "weaponryvisual.nut").write_text(wv2, encoding="utf-8", newline="\n")
    (out_dir / "sources" / "battle.nut").write_text(battle, encoding="utf-8", newline="\n")
    (out_dir / "sources" / "slotbarwidget.nut").write_text(sbw2, encoding="utf-8", newline="\n")
    (out_dir / "sources" / "backups.nut").write_text(bk2, encoding="utf-8", newline="\n")
    gui_target = out_dir / "gui.target.vromfs.bin"
    gui_target_img = wop_patch.pack_archive(base_gui, gui_members, gui_target, archive_name="gui")
    gui_changed = ["scripts/offline/blkgetters.nut", "scripts/weaponry/weaponryvisual.nut", "scripts/offline/battle.nut", "scripts/slotbar/slotbarwidget.nut", "scripts/offline/backups.nut"]
    bg_hashes = base_gui.hashes(); gt_hashes = gui_target_img.hashes()
    gui_pre = {m: bg_hashes[m] for m in gui_changed}; gui_res = {m: gt_hashes[m] for m in gui_changed}
    (out_dir / "gui-manifest.json").write_text(json.dumps({"targetSHA256": gui_target_img.sha256, "preimages": gui_pre, "results": gui_res}, indent=2) + "\n", encoding="utf-8")
    print("GUI target", gui_target_img.sha256, "changed", len(gui_changed))

    aces_patch = out_dir / "nuclear-loadouts-f16cm-f105d-f111f-aces-1.0.0.woppatch"
    gui_patch = out_dir / f"nuclear-loadouts-f16cm-f105d-f111f-gui-{GUI_VERSION}.woppatch"
    aces_base_path = out_dir / "aces.base.vromfs.bin"
    gui_base_path = out_dir / "gui.base.vromfs.bin"
    aces_base_path.write_bytes(LIVE_ACES.read_bytes())
    gui_base_path.write_bytes(LIVE_GUI.read_bytes())
    aces_sha = sha(LIVE_ACES.read_bytes())
    gui_sha = sha(LIVE_GUI.read_bytes())
    readme = out_dir / "patch-README.md"
    readme.write_text(f"""核弹挂载：F-16CM / F-16CM PoBIT (B61) + F-105D / F-111F (B28)

适用：WOP 0.9.6 / 客户端 {VERSION}
独立补丁；不替换已有 F-16A B61 补丁。

ACES 补丁：
- F-16CM (f_16c_block_50)、F-16CM PoBIT (f_16c_block_52_aesa)：slot 5（机腹中线）
  增加 B61 5kt / 30kt / 400kt 预设；
- F-105D (f-105d)：slot 3（机腹中线）增加 B28 (1.45Mt) 预设；
- F-111F (f_111f)：slot 3（内侧翼下）增加 B28 (1.45Mt) 预设；
- 每个目标新增对应标准挂载预设 blk；复用现成 us_b61_5kt/30kt/400kt 与 us_b28 弹体。
- 基线 ACES：{aces_sha}
- 目标 ACES：{aces_target_img.sha256}

GUI 补丁：
- 在 get_wpcost_blk 叠加里为上述单位注入 B61/B28 组件、标准挂载行与 custom_presets
  （F-16CM/PoBIT slot 5；F-105D/F-111F slot 3）；
- weaponryvisual 显示 B61 5kt/30kt/400kt、B28 1.45Mt；
- 同时包含 battle.nut 的任务级 maxRespawns=-2（核战/自定义空战 AI 第 3 条命与
  AI 无限补位所需；玩家自定义重生限制仍由 WOP 校验）。
- 基线 GUI：{gui_sha}
- 目标 GUI：{gui_target_img.sha256}

依赖：现有 F-16A B61 补丁（提供 us_b61_400kt 弹体与 B61 400 预设基础）、
核战复活/nt_ 补丁、nuclear-ai-respawn-gui 1.0.0、后端 bots.py 的 AI 无限命数修改。
""", encoding="utf-8", newline="\n")
    wop_patch.build_patch(aces_base_path, aces_target, aces_patch,
        patch_id="nuclear-loadouts-f16cm-f105d-f111f-aces", name="核弹挂载：F-16CM/PoBIT B61 + F-105D/F-111F B28（ACES）",
        version="1.0.0", description="为 F-16CM/PoBIT 增加 B61 5/30/400kt，为 F-105D/F-111F 增加 B28 1.45Mt。",
        readme_path=readme, archive_name_override="aces")
    wop_patch.build_patch(gui_base_path, gui_target, gui_patch,
        patch_id="nuclear-loadouts-f16cm-f105d-f111f-gui", name="核弹挂载 + 空战 AI 命数（GUI）",
        version=GUI_VERSION, description="注入 F-16CM/PoBIT B61、F-105D/F-111F B28 挂载行与自定义挂载；任务级 maxRespawns=-2。",
        readme_path=readme, archive_name_override="gui")
    for pth in (aces_patch, gui_patch):
        s = sha(pth.read_bytes())
        (out_dir / (pth.name + ".sha256")).write_text(f"{s}  {pth.name}\n", encoding="ascii", newline="\n")
    info = {
        "folder": str(out_dir), "acesPatch": aces_patch.name, "guiPatch": gui_patch.name,
        "acesPatchSHA256": sha(aces_patch.read_bytes()), "guiPatchSHA256": sha(gui_patch.read_bytes()),
        "baseAcesSHA256": aces_sha, "targetAcesSHA256": aces_target_img.sha256,
        "baseGuiSHA256": gui_sha, "targetGuiSHA256": gui_target_img.sha256,
        "nativeTargets": meta, "acesAdded": added,
    }
    (out_dir / "patch-info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for f in (aces_target, gui_target, aces_base_path, gui_base_path):
        f.unlink(missing_ok=True)
    print(json.dumps(info, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()

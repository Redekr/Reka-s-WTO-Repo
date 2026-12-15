"""Build the GUI delta patch enabling unlimited lineup respawns in nuclear mode."""
from __future__ import annotations
import hashlib, json, sys
from datetime import datetime
from pathlib import Path
GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuclear-escalation-mode"
WOP_DIR = GAME / "redekr's fix" / "WOP-PatchLoader"
STAGE = ROOT / "stage" / "gui"
OUT = ROOT / "base-fixes"
PATCH_ID = "nuclear-escalation-respawn-gui"
VERSION = "1.0.0"
NAME = "核战冲突：无限复活/全队列出击（GUI）"
FILES = ["scripts/offline/combat.nut", "scripts/offline/profile.nut", "scripts/offline/modifications.nut"]

def main():
    sys.path.insert(0, str(WOP_DIR))
    import wop_patch
    wop_patch.setup_vromfs(GAME)
    base_path = GAME / "client" / "gui.vromfs.bin"
    base = wop_patch.read_archive(base_path)
    members = dict(base.members); changed = []
    for member in FILES:
        data = (STAGE / member).read_bytes()
        if data != members.get(member):
            members[member] = data; changed.append(member)
    if not changed: raise ValueError("no staged GUI files changed")
    target_path = ROOT / "tmp" / "gui.respawn.target.vromfs.bin"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target = wop_patch.pack_archive(base, members, target_path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = OUT / f"{stamp}-nuclear-escalation-respawn-gui"
    out_dir.mkdir(parents=True, exist_ok=False)
    for member in changed:
        rel = Path(member)
        (out_dir / (rel.name + ".before")).write_bytes(base.members[member])
        (out_dir / (rel.name + ".after")).write_bytes(members[member])
    readme = out_dir / "patch-README.md"
    patch_path = out_dir / f"{PATCH_ID}-{VERSION}.woppatch"
    readme.write_text(f"""核战冲突：无限复活 / 全队列出击（GUI 增量补丁）

补丁 id：{PATCH_ID}
版本：{VERSION}
适用归档：gui
适用客户端：2.61.0.11
基线：当前已安装 nuclear-escalation-offline 1.0.2 的 GUI（{base.sha256}）

作用：
- 核战模式（modeRules.nuclearEscalation=true）下，combat.canSpawn 不再套用
  空战历史“一条命、只能 usedUnits 为空时用单机”的限制。
- profile.getCrews 在核战模式把 modeRules.lineup 里尚未列入乘员组的飞机（nt_*
  活动借用核弹机）追加为本次战斗的临时 crew 行；不会写入 ownedUnits/crewGroups。
- combat.getCrewUnits 在核战模式返回完整 lineup，供复活/机队 UI 使用。
- modifications.weaponAvailable/available/tierAvailable 对核战 nt_* 借用机放行
  （不再要求 profile.isOwned），使核弹挂载在自定义/标准挂载菜单中可见可选。
- 玩家可以在当前国家的整个空中出击队列（all air crews in lineup）中任选
  飞机，并无限次复用；后端 modes.can_spawn 已同步放宽，后端 maxLives=0
  让 AI 也能不限次数复活。
- 普通空战历史（非核战）的一命/单机逻辑不变。

依赖：
- 后端改动（backend/modes.py）：核战 lineup 保留全部空中乘员组；can_spawn
  允许队列内任意载具无限次；modeRules.maxLives=0（AI/后备不限命）。
- 需重启游戏/后端，使后端新规则生效。

改动成员：
""" + "\n".join(f"- {m}  {hashlib.sha1(base.members[m]).hexdigest()} -> {hashlib.sha1(members[m]).hexdigest()}" for m in changed) + "\n", encoding="utf-8", newline="\n")
    manifest = wop_patch.build_patch(base_path, target_path, patch_path, patch_id=PATCH_ID, name=NAME, version=VERSION,
        description="核战模式允许玩家无限次使用出击队列内全部空中载具；AI 同时不限次数复活。",
        readme_path=readme, archive_name_override="gui")
    patch_sha = hashlib.sha256(patch_path.read_bytes()).hexdigest()
    (out_dir / (patch_path.name + ".sha256")).write_text(f"{patch_sha}  {patch_path.name}\n", encoding="ascii", newline="\n")
    info = {"patchFile": patch_path.name, "patchId": PATCH_ID, "patchVersion": VERSION, "patchSHA256": patch_sha,
            "baseGuiSHA256": base.sha256, "targetGuiSHA256": target.sha256, "changed": changed, "folder": str(out_dir)}
    (out_dir / "patch-info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    target_path.unlink(missing_ok=True)
    print(json.dumps(info, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()

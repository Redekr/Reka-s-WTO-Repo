"""Build GUI delta patch: keep native AI actor respawn counter unlimited."""
from __future__ import annotations
import hashlib, json, sys
from datetime import datetime
from pathlib import Path
GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuclear-escalation-mode"
WOP_DIR = GAME / "redekr's fix" / "WOP-PatchLoader"
STAGE = ROOT / "stage" / "ai-lives" / "gui"
OUT = ROOT / "base-fixes"
PATCH_ID = "air-ai-unlimited-lives-gui"
VERSION = "1.0.0"
NAME = "空战 AI 无限命数（任务级 maxRespawns）"
FILES = ["scripts/offline/battle.nut"]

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
    target_path = ROOT / "tmp" / "gui.ai-lives.target.vromfs.bin"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target = wop_patch.pack_archive(base, members, target_path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = OUT / f"{stamp}-air-ai-unlimited-lives-gui"
    out_dir.mkdir(parents=True, exist_ok=False)
    for member in changed:
        rel = Path(member)
        (out_dir / (rel.name + ".before")).write_bytes(base.members[member])
        (out_dir / (rel.name + ".after")).write_bytes(members[member])
    readme = out_dir / "patch-README.md"
    patch_path = out_dir / f"{PATCH_ID}-{VERSION}.woppatch"
    readme.write_text(f"""空战 AI 无限命数（任务级 maxRespawns）

补丁 id：{PATCH_ID}
版本：{VERSION}
适用归档：gui
基线（已装 AI 复活/核战复活补丁的 GUI）：{base.sha256}

作用：
- battle.nut：对核战模式、以及自定义空战（customSettings + group=aviation），在
  startNativeMission 前将任务级 `mission.maxRespawns` 设为 -2（无限）。
- 解决原生 AI 飞机 actor 第 3 条命时 changeUnit 被引擎忽略的问题；旧日志显示
  自定义历史空战/标准核战最多 2 条命，街机/步兵因任务级无限而可到 3+。
- 玩家重生限制仍由 WOP 自己的 combat.nut/backend 的 customSettings 校验，不受
  本补丁放松。

配合：
- 后端 bots.py：自定义空战 AI 无视玩家房间重生次数，无限复用自身 lineup。
- 任务包装器 nuclear_escalation_*.blk 也同步加入 maxRespawns=-2（双保险）。
""", encoding="utf-8", newline="\n")
    manifest = wop_patch.build_patch(base_path, target_path, patch_path, patch_id=PATCH_ID, name=NAME, version=VERSION,
        description="空战 AI 第 3 条命起被原生 changeUnit 拒绝：将任务级 maxRespawns 设为 -2。",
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

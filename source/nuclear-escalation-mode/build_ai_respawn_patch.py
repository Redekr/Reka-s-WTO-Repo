"""Build GUI delta patch fixing nuclear AI respawn/next-life handling."""
from __future__ import annotations
import hashlib, json, sys
from datetime import datetime
from pathlib import Path
GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuclear-escalation-mode"
WOP_DIR = GAME / "redekr's fix" / "WOP-PatchLoader"
STAGE = ROOT / "stage" / "ai-respawn" / "gui"
OUT = ROOT / "base-fixes"
PATCH_ID = "nuclear-ai-respawn-gui"
VERSION = "1.0.0"
NAME = "核战冲突：AI 无限复活补位（GUI）"
FILES = ["scripts/offline/combat.nut", "scripts/offline/aidirector.nut"]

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
    target_path = ROOT / "tmp" / "gui.ai-respawn.target.vromfs.bin"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target = wop_patch.pack_archive(base, members, target_path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = OUT / f"{stamp}-nuclear-ai-respawn-gui"
    out_dir.mkdir(parents=True, exist_ok=False)
    for member in changed:
        rel = Path(member)
        (out_dir / (rel.name + ".before")).write_bytes(base.members[member])
        (out_dir / (rel.name + ".after")).write_bytes(members[member])
    readme = out_dir / "patch-README.md"
    patch_path = out_dir / f"{PATCH_ID}-{VERSION}.woppatch"
    readme.write_text(f"""核战冲突：AI 无限复活补位（GUI 增量补丁）

补丁 id：{PATCH_ID}
版本：{VERSION}
适用归档：gui
基线（已装核战复活/nt_ 借用机的 GUI）：{base.sha256}

作用：
- combat.nut：阵亡处理时，botPlan 中已知的 WOP AI 飞机即使带 isWorldAI 也允许调用
  aiDirector.onDeath()；原版 TDM 导入的玩家编队仍跳过。
- aidirector.nut：核战模式下也输出 AI next life 诊断日志；watcher 兜底允许初始命
  （lifeIndex=0）在缺失 8 秒后补发 next-life 请求。
- 后端 bots.py 同步允许核战 AI 无限复用自身 lineup（空战历史 bot lineup 只有 1 架，
  原本第一次阵亡就因无可选机/无 NPC 后备而 departed）。

依赖：后端 bots.py 核战 AI 复用修复 + 当前已装 respawn/nt_ 补丁。
""", encoding="utf-8", newline="\n")
    manifest = wop_patch.build_patch(base_path, target_path, patch_path, patch_id=PATCH_ID, name=NAME, version=VERSION,
        description="修复核战 AI 阵亡后不补位：允许已知 WOP AI 进入 onDeath，并为核战初始命提供 next-life 兜底。",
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

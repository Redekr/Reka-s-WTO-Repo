"""Build the WOP GUI patch for the offline Nuclear Escalation mode entry."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuclear-escalation-mode"
WOP_DIR = GAME / "redekr's fix" / "WOP-PatchLoader"
STAGE = ROOT / "stage" / "gui"
OUT = ROOT / "base-fixes"
PATCH_ID = "nuclear-escalation-offline"
VERSION = "1.0.0"
NAME = "核战冲突离线模式"

FILES = [
    "scripts/mainmenu/secondgamemodespanel.nut",
    "scripts/mainmenu/instantactionhandler.nut",
    "scripts/offline/battle.nut",
    "scripts/offline/worldbuilder.nut",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def main() -> None:
    sys.path.insert(0, str(WOP_DIR))
    import wop_patch

    wop_patch.setup_vromfs(GAME)
    base_path = GAME / "client" / "gui.vromfs.bin"
    base = wop_patch.read_archive(base_path)
    members = dict(base.members)
    changed = []
    for member in FILES:
        p = STAGE / member
        if not p.is_file():
            raise FileNotFoundError(p)
        data = p.read_bytes()
        if data != members.get(member):
            members[member] = data
            changed.append(member)
    if not changed:
        raise ValueError("no staged GUI files changed")
    target_path = ROOT / "tmp" / "gui.nuclear-escalation.target.vromfs.bin"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target = wop_patch.pack_archive(base, members, target_path)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = OUT / f"{stamp}-{PATCH_ID}"
    out_dir.mkdir(parents=True, exist_ok=False)
    for member in changed:
        rel = Path(member)
        (out_dir / (rel.name + ".before")).write_bytes(base.members[member])
        (out_dir / (rel.name + ".after")).write_bytes(members[member])
    readme = out_dir / "patch-README.md"
    patch_path = out_dir / f"{PATCH_ID}-{VERSION}.woppatch"
    readme.write_text(f"""核战冲突离线模式补丁（WOP-PatchLoader .woppatch）

补丁 id：{PATCH_ID}
版本：{VERSION}
适用归档：gui
适用客户端：2.61.0.11

作用：
- 离线分支的“核战冲突”开关不再固定禁用，切换后持久化 profile 选项
  options.nuclearEscalation。
- 打开后 To Battle 仍走空战历史模式的常规离线开局流程，但会加载
  data/missions/nuclear_escalation_<map>.blk 包装模板，后者导入原版
  Nuclear Escalation TDM 任务（地面目标、触发器、核升级阶段和 HUD）。
- worldbuilder 在该模式下保留原版 TDM 的 mission_settings（阶段阈值、
  customHUD、scoreLimit/timeLimit、briefing），只借用原版空战地图的
  出生点/区域；玩家/AI 继续使用 WOP 的常规部署与 AI 流程。

需要同时安装：
- 后端改动（backend/modes.py、maps.py、service.py）：nuclearEscalation
  profile 选项、TDM 地图池过滤、modeRules.nuclearEscalation/era 标记。
- data/missions/nuclear_escalation_kamchatka.blk 与
  nuclear_escalation_south_eastern_city.blk（以及可选的 archipelago 包装）。
- 原版 TDM 任务本身来自 client/mis.vromfs.bin，不需要修改。

当前支持地图：
- levels/air_kamchatka.bin -> nuclear_escalation_kamchatka
- levels/air_south_eastern_city.bin -> nuclear_escalation_south_eastern_city
Archipelago 还没有对应的离线空战 mode-world，暂不在自动地图池内。

base GUI SHA256：{base.sha256}
target GUI SHA256：{target.sha256}
修改成员：
""" + "\n".join(f"- {m}  {sha1_bytes(base.members[m])} -> {sha1_bytes(members[m])}" for m in changed) + "\n", encoding="utf-8", newline="\n")

    manifest = wop_patch.build_patch(
        base_path,
        target_path,
        patch_path,
        patch_id=PATCH_ID,
        name=NAME,
        version=VERSION,
        description="把离线“核战冲突”入口接到原版 Nuclear Escalation TDM 内容上。",
        readme_path=readme,
        archive_name_override="gui",
    )
    patch_sha = sha256_bytes(patch_path.read_bytes())
    (out_dir / (patch_path.name + ".sha256")).write_text(
        f"{patch_sha}  {patch_path.name}\n", encoding="ascii", newline="\n"
    )
    info = {
        "patchFile": patch_path.name,
        "patchId": PATCH_ID,
        "patchVersion": VERSION,
        "patchSHA256": patch_sha,
        "baseGuiSHA256": base.sha256,
        "targetGuiSHA256": target.sha256,
        "changed": changed,
        "folder": str(out_dir),
    }
    (out_dir / "patch-info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    target_path.unlink(missing_ok=True)
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

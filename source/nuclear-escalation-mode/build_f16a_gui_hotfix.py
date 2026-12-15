"""Build a small GUI hotfix for the F-16A B61 GUI patch's cut-off function.

SUPERSEDED: F-16A GUI 1.0.1 now fixes the original patch/source directly.
Do NOT enable `f16a-blkgetters-syntax-hotfix` together with 1.0.1; its preimage
expects the broken 1.0.0 blkgetters.nut.  This script is kept only as an audit
trail for the emergency hotfix that was applied between 1.0.0 and 1.0.1.

The F16A blkgetters after-file lost the tail of finalizeShopResearchLinks:
    for (local i = 0; i < block.blockCount(); i++)
      finalizeShopResearchLinks(block.getBlock(i))
    }
which left the rest of the file nested and triggered a Squirrel compile error
at `return freeze(getters)`.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

GAME = Path(r"E:\WarThunderOffline\0.9.6\WarThunderOffline")
ROOT = GAME / "redekr's fix" / "nuclear-escalation-mode"
WOP_DIR = GAME / "redekr's fix" / "WOP-PatchLoader"
F16A_SRC = GAME / "redekr's fix" / "nuke-thunder-planes" / "base-fixes" / "20261215-115318-f16a-b61-loadouts" / "sources"
OUT = ROOT / "base-fixes"
PATCH_ID = "f16a-blkgetters-syntax-hotfix"
VERSION = "1.0.0"
NAME = "F-16A B61 GUI 脚本语法修复"
MEMBER = "scripts/offline/blkgetters.nut"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_corrected() -> bytes:
    raw = (F16A_SRC / "blkgetters.nut.after").read_text(encoding="utf-8-sig")
    lines = raw.splitlines(keepends=True)
    if not lines[54].lstrip().startswith("function addF16aCloneWeapon"):
        raise ValueError("unexpected blkgetters layout around line 55: " + lines[54][:80])
    restored = [
        "  for (local i = 0; i < block.blockCount(); i++)\n",
        "    finalizeShopResearchLinks(block.getBlock(i))\n",
        "}\n",
        "\n",
    ]
    fixed = "".join(lines[:54] + restored + lines[54:])
    if fixed.count("{") != fixed.count("}"):
        raise ValueError("corrected blkgetters is not brace-balanced")
    return fixed.encode("utf-8")


def main() -> None:
    sys.path.insert(0, str(WOP_DIR))
    import wop_patch

    wop_patch.setup_vromfs(GAME)
    current = wop_patch.read_archive(GAME / "client" / "gui.vromfs.bin")
    fixed = build_corrected()
    target_members = dict(current.members)
    target_members[MEMBER] = fixed
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = OUT / f"{stamp}-{PATCH_ID}"
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / "blkgetters.nut.fixed").write_bytes(fixed)
    (out_dir / "blkgetters.nut.before-current").write_bytes(current.members[MEMBER])
    target_path = ROOT / "tmp" / "gui.f16a-hotfix.target.vromfs.bin"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target = wop_patch.pack_archive(current, target_members, target_path)
    target_hash = target.sha256
    readme = out_dir / "README.md"
    readme.write_text(
        "F-16A B61 GUI 语法修复热修\n\n"
        "F-16A B61 GUI 补丁的 scripts/offline/blkgetters.nut 丢失了\n"
        "finalizeShopResearchLinks 的末尾 for 循环和右花括号，导致启动时：\n"
        "Squirrel compile error: scripts/offline/blkgetters.nut line = (166) column = (22)\n"
        ": ERROR: expected 'expression'，表现为启动黑屏。\n\n"
        "本热修补回该函数尾部，使新加的 addF16aCloneWeapon/addF16aB61Loadouts\n"
        "成为顶层函数。它只改这一个成员，必须排在 F-16A GUI 补丁之后。\n\n"
        f"base GUI SHA256: {current.sha256}\n"
        f"target GUI SHA256: {target_hash}\n",
        encoding="utf-8",
        newline="\n",
    )
    patch_path = out_dir / f"{PATCH_ID}-{VERSION}.woppatch"
    info = wop_patch.build_patch(
        GAME / "client" / "gui.vromfs.bin",
        target_path,
        patch_path,
        patch_id=PATCH_ID,
        name=NAME,
        version=VERSION,
        description="修复 F-16A B61 GUI 补丁造成的 blkgetters.nut 语法错误（启动黑屏）。",
        readme_path=readme,
        archive_name_override="gui",
    )
    target_path.unlink(missing_ok=True)
    result = {
        "patchFile": patch_path.name,
        "patchId": PATCH_ID,
        "patchVersion": VERSION,
        "patchSHA256": sha256(patch_path.read_bytes()),
        "baseGuiSHA256": current.sha256,
        "targetGuiSHA256": target_hash,
        "folder": str(out_dir),
        "manifest": info,
    }
    (out_dir / "patch-info.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in result.items() if k != "manifest"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

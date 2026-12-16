# 安装 Nuclear Escalation Offline

> 适用于 War Thunder Offline 0.9.6（客户端 2.61.0.11）。安装前必须完全退出游戏。

## 1. 准备 WOP

1. 把 `tools/WOP-PatchLoader/` 放到 `<游戏根目录>\redekr's fix\WOP-PatchLoader\`。如果已经安装 WOP，可以继续使用现有安装。
2. 运行 `WOP-PatchLoader.exe`，为 GUI 和 ACES 设置基线：
   - GUI 基线：`client/gui.vromfs.bin`
   - ACES 基线（0.9.5+ 布局）：`data/client-base/<客户端版本>/aces.vromfs.bin`
   - 如需要，也为 game/char/lang 设置基线。
3. 确认基线列表中有 gui/aces；关闭 WOP。

WOP 的详细说明见 `tools/WOP-PatchLoader/README.md`。基线归档来自游戏本体，本仓库不能分发。

## 2. 安装发布包

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\release\install.ps1 -GameRoot "<游戏根目录>"
```

- 安装器备份 GUI/ACES/WOP 状态/entitlement/后端/Mod 配置，然后安装：
  - `data/missions/nuclear_escalation_*.blk` 任务包装
  - `backend/{bots,maps,modes,service}.py`
  - `data/weapon-entitlements.json`
  - `Mod/*.zip` 核机 Mod（可用 `-SkipMods` 跳过）
  - WOP GUI/ACES/game 补丁并按顺序重建
- 只校验不改文件：`-VerifyOnly`
- 回滚：使用 `release/restore.ps1 -Backup "<备份目录>"`（备份目录会由安装器打印）。

## 3. 预期状态

安装后的参考值：

- GUI：`6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`
- ACES：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
- entitlement：`03949bbebb9f3af9d627fdec4b659dc50bbcc2710d55783e63b709719e07cb1d`
- WOP GUI 顺序：8 个补丁，ACES 顺序：2 个补丁（详见 `release/README.md`）。

如遇 `Installed client hash differs` 或 `base-aces` 不一致，先恢复一致备份，不要继续叠加安装。

## 4. 工具

安装完成后，NuclearLoadoutTool 位于：

`release/payload/tools/NuclearLoadoutTool/NuclearLoadoutTool.exe`

首次使用请先选择游戏根目录和 PatchLoader 目录，并先看工具内“开始 / 使用说明”标签。v1.3.10 已去除硬编码路径并使用相对路径清单；语言补丁/补丁原子写入/基线校验/编辑器并发和性能已修复，近炸保存已热修，新建 wm/lo 立即落库、LO 编辑器创建挂载同步保存到 wm 库，并修复旧 entitlement 工具行残留导致的标准行冲突；真实队列应用/后端更新仍需在稳定基线上复测。

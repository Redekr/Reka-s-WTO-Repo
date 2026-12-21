# Reka's WTO Repo

War Thunder Offline 0.9.6 的核战模式、工具和补丁协作仓库。

> 本仓库不包含游戏本体、游戏资源或 WOP 基线归档。最新工具面向 **WOP 0.9.6 / 客户端 2.63.0.9**；`release/` 下的旧版核战安装包属于 2.61.0.11 时代，保留用于历史版本。

## 最新工具（2026-12-21）

| 路径 | 内容 |
|---|---|
| [GitHub Release tools-5.0.8-26309](https://github.com/Redekr/Reka-s-WTO-Repo/releases/tag/tools-5.0.8-26309) 中的 `OfflineBattleControl-5.0.8-26309.zip` | 最新版离线战局控制器。已集成 BaseHit v2 战区收益修复、`mis` rank 归档、核战任务修复和原版/RC1 升级迁移；通过控制器统一安装、校验和回滚 `gui/game/mis` 与 `wto_native.dll` |
| `tools/WOP-PatchLoader/` | WOP PatchLoader 3.0.0-26309 运行文件及源码（**不包含**你的游戏基线和 `baselines.json`） |
| `tools/NuclearLoadoutTool/NuclearLoadoutTool-1.4.2-26309-portable.zip` | 最新版挂载工具便携包（1.4.2-26309） |
| `release/payload/tools/NuclearLoadoutTool/` | 旧版 2.61 发布包内遗留的挂载工具；最新版请使用 `tools/NuclearLoadoutTool/` |
| `source/ai-loadout-control/5.0.8-26309/` | 控制器 5.0.8 源码、脚本、测试和补丁配置；大型 `.vromfs.bin` 基线/成品不入库，见下方构建说明 |
| `source/WOP-PatchLoader/3.0.0-26309/` | PatchLoader 3.0.0 源码和文档 |
| `source/nuke-thunder-planes/nuclear-loadout-tool/` | 挂载工具 1.4.2 源码、字段目录和测试 |

## 安装（最新工具）

先完全退出游戏、离线启动器和 PatchLoader。

1. 解压 [GitHub Release tools-5.0.8-26309](https://github.com/Redekr/Reka-s-WTO-Repo/releases/tag/tools-5.0.8-26309) 中的 `OfflineBattleControl-5.0.8-26309.zip` 到可写目录，启动 `离线战局控制台.exe`。
2. 选择包含 `client`、`data`、`runtime`、`tools` 的 WOP 根目录，点击加载/刷新。
3. 控制器内置 PatchLoader 3.0.0-26309；如需单独管理补丁，可解压 `tools/WOP-PatchLoader/` 到 `<WOP 根>/redekr's fix/WOP-PatchLoader`。
4. 在控制器中执行安装；会自动备份原有文件。要恢复，使用控制器的恢复功能。
5. 挂载工具解压 `tools/NuclearLoadoutTool/NuclearLoadoutTool-1.4.2-26309-portable.zip` 后启动 `NuclearLoadoutTool.exe`，在工具中选择 WOP 根目录及 PatchLoader 目录。

### 5.0.8 重要变更

- 集成已实测有效的 BaseHit v2：战区伤害比例改用无浮点载荷的分段事件传递，保留战区伤害积分、摧毁奖励、战后收益和摧毁扣票。
- 控制器把 `bin/wto_native.dll` 与 GUI 补丁作为一个事务安装，支持从 5.0.7 原版或 BaseHit RC1 迁移，并在恢复时恢复运行库、归档和补丁状态。
- 不包含旧的 AI 数量上限方案；不会修改游戏资源、存档或官方副本。
- AI 地面车辆被摧毁时出现的另一类原生异常仍单独跟踪，未包含在本次战区收益修复中。

## 旧版核战发布包

`release/` 保留旧版 `install.ps1`、`restore.ps1`、`payload/`、`wrappers/` 和对应文档（面向 2.61.0.11）。如需使用旧版，请按其 README/INSTALL 操作；不要把旧版基线、补丁或配置直接覆盖到最新版。

## 开发

- 控制器源码位于 `source/ai-loadout-control/5.0.8-26309/`；完整构建需要 `release-assets/` 中的 WOP 归档快照、`build/` PyInstaller 配置及 `gui` 依赖。仓库不提交大体积的 `.vromfs.bin` 快照，可在对应发布包或干净 WOP 环境中重新生成。
- PatchLoader 源码位于 `source/WOP-PatchLoader/3.0.0-26309/`，工具目录含可运行 EXE/Python 文件。
- 挂载工具源码位于 `source/nuke-thunder-planes/nuclear-loadout-tool/`；便携包和已解压文件见 `tools/NuclearLoadoutTool/` 与 `release/payload/tools/NuclearLoadoutTool/`。
- 补丁依赖顺序规则：利用 WOP-PatchLoader 的补丁链；核战/步兵/核挂载补丁必须按控制器或旧版安装器要求的顺序启用。
- 不提交本机 `runtime/`、`library/`、`deployment.json`、`tool-config.json`、缓存、备份或存档。

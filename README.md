# Reka's WTO Repo

War Thunder Offline 0.9.6 的核战模式、工具和补丁协作仓库。

> 本仓库不包含游戏本体、游戏资源或 WOP 基线归档。最新工具面向 **WOP 0.9.6 / 客户端 2.63.0.9**；`release/` 下的旧版核战安装包属于 2.61.0.11 时代，保留用于历史版本。

## 最新工具（2026-12-22）

| 路径 | 内容 |
|---|---|
| [GitHub Release tools-5.0.15-26309](https://github.com/Redekr/Reka-s-WTO-Repo/releases/tag/tools-5.0.15-26309) 中的 `OfflineBattleControl-5.0.15-26309.zip` | 最新版离线战局控制器。新增海战 AI 目标在场队列与自定义房间回合清理，保留舰艇权重、航空兵、BaseHit v2、`mis` rank 归档和事务安装/回滚 |
| `tools/WOP-PatchLoader/` | WOP PatchLoader 3.0.0-26309 运行文件及源码（**不包含**你的游戏基线和 `baselines.json`） |
| `tools/NuclearLoadoutTool/NuclearLoadoutTool-1.4.7-26309-portable.zip` | 最新版挂载工具便携包（1.4.7-26309） |
| `release/payload/tools/NuclearLoadoutTool/` | 旧版 2.61 发布包内遗留的挂载工具；最新版请使用 `tools/NuclearLoadoutTool/` |
| `source/ai-loadout-control/5.0.15-26309/` | 控制器 5.0.15 源码、脚本、测试和补丁配置；大型 `.vromfs.bin` 基线/成品不入库，见下方构建说明 |
| `source/WOP-PatchLoader/3.0.0-26309/` | PatchLoader 3.0.0 源码和文档 |
| `source/nuke-thunder-planes/nuclear-loadout-tool/` | 挂载工具 1.4.2 源码、字段目录和测试 |

## 安装（最新工具）

先完全退出游戏、离线启动器和 PatchLoader。

1. 解压 [GitHub Release tools-5.0.15-26309](https://github.com/Redekr/Reka-s-WTO-Repo/releases/tag/tools-5.0.15-26309) 中的 `OfflineBattleControl-5.0.15-26309.zip` 到可写目录，启动 `离线战局控制台.exe`。
2. 选择包含 `client`、`data`、`runtime`、`tools` 的 WOP 根目录，点击加载/刷新。
3. 控制器内置 PatchLoader 3.0.0-26309；如需单独管理补丁，可解压 `tools/WOP-PatchLoader/` 到 `<WOP 根>/redekr's fix/WOP-PatchLoader`。
4. 在控制器中执行安装；会自动备份原有文件。要恢复，使用控制器的恢复功能。
5. 挂载工具解压 `tools/NuclearLoadoutTool/NuclearLoadoutTool-1.4.7-26309-portable.zip` 后启动 `NuclearLoadoutTool.exe`，在工具中选择 WOP 根目录及 PatchLoader 目录。

### 5.0.15 重要变更

- 海战 AI 新增“目标在场队列”：每个模式、我方/敌方分别配置有序的目标舰艇/固定翼飞机和 1–32 的在场数量；目标满足后可选指定载具兜底或暂不重生。
- 目标队列启用后替换该方旧舰艇权重、舰种兜底、指定舰艇列表与随机首发；目标为显式指定，不套用自动 AI 的 BR 范围。
- 队列每一项直接带数字框，支持原位修改数量和手动上移/下移。
- 自定义房间再次开始会清理残留回合；离场/结算会通知房间结束。保留旧活动战局的防丢保护。
- 继续包含 5.0.8 以来的 BaseHit v2、`mis` rank 归档、核战任务修复和原版/RC1 事务升级能力。

## 旧版核战发布包

`release/` 保留旧版 `install.ps1`、`restore.ps1`、`payload/`、`wrappers/` 和对应文档（面向 2.61.0.11）。如需使用旧版，请按其 README/INSTALL 操作；不要把旧版基线、补丁或配置直接覆盖到最新版。

## 开发

- 控制器源码位于 `source/ai-loadout-control/5.0.15-26309/`；完整构建需要 `release-assets/` 中的 WOP 归档快照、`build/` PyInstaller 配置及 `gui` 依赖。仓库不提交大体积的 `.vromfs.bin` 快照，可在对应发布包或干净 WOP 环境中重新生成。
- PatchLoader 源码位于 `source/WOP-PatchLoader/3.0.0-26309/`，工具目录含可运行 EXE/Python 文件。
- 挂载工具源码位于 `source/nuke-thunder-planes/nuclear-loadout-tool/`；便携包和已解压文件见 `tools/NuclearLoadoutTool/` 与 `release/payload/tools/NuclearLoadoutTool/`。
- 补丁依赖顺序规则：利用 WOP-PatchLoader 的补丁链；核战/步兵/核挂载补丁必须按控制器或旧版安装器要求的顺序启用。
- 不提交本机 `runtime/`、`library/`、`deployment.json`、`tool-config.json`、缓存、备份或存档。

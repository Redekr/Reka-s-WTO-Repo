# Reka's WTO Repo

War Thunder Offline **0.9.6** 的 Nuclear Escalation Offline（核战模式）安装包、后端/任务包装/本地 Mod、补丁，以及 NuclearLoadoutTool 和 WOP-PatchLoader 工具的协作仓库。

> 本仓库不包含游戏本体、游戏资源或 WOP 基线归档。需要自备 War Thunder Offline 0.9.6（客户端 2.61.0.11）。

## 目录

| 路径 | 内容 |
|---|---|
| `release/` | 可直接安装的核战模式发布包：`install.ps1`、`restore.ps1`、`payload/`（GUI/ACES WOP 补丁、后端 Python、任务包装 blk、Mod zip、entitlement、NuclearLoadoutTool）、文档和验证清单 |
| `tools/WOP-PatchLoader/` | WOP PatchLoader 2.0 运行文件（补丁管理器；**不包含**你的游戏基线和 `baselines.json`） |
| `source/nuclear-escalation-mode/` | 核战模式的 `src/`、任务/后端构建脚本、`base-fixes/` 原始修改记录与修复文档 |
| `source/nuke-thunder-planes/` | 核挂载构建脚本、`base-fixes/`、核机 Mod 源文件、`nuclear-loadout-tool/` 源码/示例库/说明 |
| `source/ai-loadout-control/patches-manual/` | 核战发布包依赖的步兵 GUI/game 补丁源文件 |
| `extras/combined-patches/` | 可选：当前合并版补丁（步兵单独，核战 GUI 合集依赖步兵先启用） |

## 安装（玩家）

先完整退出游戏（`aces.exe` 不能运行）。

1. 首次使用 WOP：把 `tools/WOP-PatchLoader/` 复制到
   `<游戏根目录>\redekr's fix\WOP-PatchLoader\`（如果已有 WOP 可保留现有安装）。
2. 打开 `WOP-PatchLoader.exe`，为需要的归档设置基线：
   - GUI：`client/gui.vromfs.bin`；
   - ACES（0.9.5+ 布局）：`data/client-base/<客户端版本>/aces.vromfs.bin`，**不要**用 `client/aces.vromfs.bin`；
   - game/char/lang：按需选择对应 `client/<archive>.vromfs.bin`。
   点“设为基线”。这一步需要游戏本体，仓库不附带基线文件。
3. 运行发布包安装器：

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\release\install.ps1 -GameRoot "<游戏根目录>"
   ```

   只校验、不改文件：

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\release\install.ps1 -GameRoot "<游戏根目录>" -VerifyOnly
   ```

4. 安装器会先备份，再安装任务包装、后端、entitlement、本地 Mod，启用 WOP 补丁并从基线重建 GUI/ACES。详细步骤和预期哈希见 `release/INSTALL.md`、`release/README.md`。
5. 回滚：

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\release\restore.ps1 -Backup "<备份目录>"
   ```

NuclearLoadoutTool 在 `release/payload/tools/NuclearLoadoutTool/NuclearLoadoutTool.exe`。首次使用先看工具里的“开始 / 使用说明”。

## 开发

- `source/nuclear-escalation-mode/` 的构建脚本可重新生成任务包装、后端和 WOP 补丁；`base-fixes/` 保留了成员级 `.before/.after` 与 `patch-info.json`。
- `source/nuke-thunder-planes/nuclear-loadout-tool/` 是 Python 源码；`build_tool.ps1` 可重新打包 exe/zip。完整说明见该目录的 `README.md`。
- 大体积的构建产物、备份、缓存、`tool-output/` 和游戏 VROMFS 快照没有提交；需要时用源文件重新生成。
- WOP 补丁必须按依赖顺序启用（例如步兵 GUI 补丁在核战 GUI 补丁之前）。发布包安装器会校验最终顺序。

## 已知限制（当前版本）

- 发布包的 `install.ps1` 目前仍按 `<游戏根目录>\redekr's fix\WOP-PatchLoader` 查找 WOP；尚未提供 `-PatchLoaderDir` 参数。后续会把游戏目录/PatchLoader 目录做成显式配置。
- NuclearLoadoutTool v1.2.0 仍有硬编码的默认游戏/WOP 路径；生成的部分 `tool-manifest.json` 字段会写绝对路径。目录选择、相对路径清单和 WOP 跨目录迁移是下一阶段的首要修复项。
- WOP `.woppatch` 只能对应一个归档（GUI/ACES/game 等）；后端、任务包装、Mod zip 和 entitlement 是单独的文件级 payload。
- 游戏内“编辑挂载”界面显示、F-15EX 新版文本 BLK 的实机表现和极端跨类别挂载发射仍需要实机验证。
- 本仓库没有附加许可证文件；转载/再分发前请先确认作者许可。

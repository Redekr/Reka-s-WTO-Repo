# 手动安装 / 前置条件 / 回滚

## 前置条件

1. 游戏完全退出（`aces.exe` 不在运行）。
2. 已安装 WOP 0.9.6，且 `redekr's fix\WOP-PatchLoader`（或版本子目录如 `2.2.0`）可用，GUI/ACES 基线已登记；
   WOP 目录默认为 `E:\WarThunderOffline\0.9.6\WarThunderOffline\redekr's fix\WOP-PatchLoader`。
3. 本发布包针对客户端 2.61.0.11；安装前建议先关掉启动器/游戏。
4. 首次安装建议先复制一份 `backups`；`install.ps1` 会自动备份所有触及文件。

## 一键安装

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

- 发布目录仍在 `redekr's fix\nuclear-escalation-mode\release` 时可自动定位游戏根目录。
- 移动过目录时加 `-GameRoot "<...\WarThunderOffline>"`。
- 不安装本地核机模组加 `-SkipMods`。
- 只检查、不改文件：`.\install.ps1 -VerifyOnly`。

脚本行为：备份 → 复制 `wrappers`/`backend`/`weapon-entitlements.json`/`Mod` →
按清单顺序 `enable` WOP 补丁 → `sync --archive aces --install`、`sync --archive gui --install`
→ 校验文件哈希与 WOP 顺序。

## 手动安装（等价步骤）

设 `$g = "E:\WarThunderOffline\0.9.6\WarThunderOffline"`，当前目录为本发布包。

1. 备份（至少）：`client\gui.vromfs.bin`、`client\aces.vromfs.bin`、
   `redekr's fix\WOP-PatchLoader\patches.json`、`data\missions\nuclear_escalation_*.blk`、
   `backend\{maps,modes,service,bots}.py`、`data\weapon-entitlements.json`、`Mod\config.json`。
2. 复制：
   ```powershell
   Copy-Item .\payload\wrappers\*.blk "$g\data\missions\" -Force
   Copy-Item .\payload\backend\*.py "$g\backend\" -Force
   Copy-Item .\payload\data\weapon-entitlements.json "$g\data\" -Force
   Copy-Item .\payload\mods\*.zip "$g\Mod\" -Force
   ```
   若不想覆盖其他模组，不要直接复制 `Mod\config.json`；在启动器“模组”里启用
   `a6e_nuclear`、`b52h_nuclear`、`su24m_nuclear`、`j10a_killstreak_nuclear` 即可。
   `M1 AGDS`、`ZBD100` 随客户端 `data/builtin-vehicles` 自带，无需模组。
3. 按顺序启用 WOP GUI 补丁（`payload\patches\gui\` 01→08）：
   ```powershell
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\01-nuclear-mod-card-images-1.0.0.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\02-wop-infantry-fix-gui-1.5.18-B.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\03-a6e-b61-standard-loadout-1.0.0.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\04-nuclear-escalation-offline-1.0.2.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\05-f16a-b61-loadouts-gui-1.0.4.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\06-nuclear-escalation-respawn-gui-1.0.0.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\07-nuclear-ai-respawn-gui-1.0.0.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive gui --patch .\payload\patches\gui\08-nuclear-loadouts-f16cm-f105d-f111f-gui-1.0.2.woppatch
   ```
4. 按顺序启用 ACES 补丁（`payload\patches\aces\` 01→02）：
   ```powershell
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive aces --patch .\payload\patches\aces\01-f16a-b61-loadouts-aces-1.0.1.woppatch
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" enable --archive aces --patch .\payload\patches\aces\02-nuclear-loadouts-f16cm-f105d-f111f-aces-1.0.0.woppatch
   ```
5. 从基线重建并安装：
   ```powershell
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" sync --archive aces --install --game-root "$g"
   & "$g\redekr's fix\WOP-PatchLoader\wop_patch.cmd" sync --archive gui  --install --game-root "$g"
   ```
   之后可核对 `patches.json` 的顺序与 `manifest.json` 的 `final` 哈希。

> 若你正在从旧发布版升级：先不要把旧的 `release` 目录当基线。当前发布包已把
> 旧的 `nuclear-loadouts...gui 1.0.0/1.0.1` 换成 1.0.2；`enable` 同 id 会替换条目，
> 旧 1.0.0 不应继续启用。若旧状态里有 1.0.0，先 `disable --archive gui --id nuclear-loadouts-f16cm-f105d-f111f-gui`，
> 再按上面第 3 步启用 1.0.2。

## 校验

```powershell
.\install.ps1 -VerifyOnly -GameRoot "$g"
```

或手动核对 `manifest.json`：

- GUI `client\gui.vromfs.bin`：`6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`
- ACES `client\aces.vromfs.bin`：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
- 任务包装器/后端/数据/模组 SHA256 见 `manifest.json`、`checksums.sha256`。

注意：WOP 重建 GUI 的整包 SHA 可能因元数据/重打包和补丁目标摘要不同；只要
`patches.json` 顺序正确、`install.ps1` 校验通过即可。ACES 通常与目标摘要一致。

## 回滚

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\restore.ps1 -Backup "<install.ps1 输出的备份目录>"
```

回滚会恢复 GUI、ACES、WOP 状态、包装器、后端、`weapon-entitlements.json` 与 `Mod\config.json`。
本地模组 ZIP 若之前已存在不会被删除；全新安装时脚本只新增它们。

## 常见问题

- **科技树/商店显示异常、出现 Squirrel `the index 'bombguns_us_b61_5kt' ... does not exist`**：
  这是旧 GUI 1.0.0 的 B28 行 bug；升级到 1.0.2 即可（本发布包已是 1.0.2）。
- **B28 不显示**：仅阶段 3 可用；确认已进入阶段 3，且 F-105D/F-111F 已拥有/在队列。
- **核战同机复活仍要求备用载具**：需 GUI 1.0.2（`backups.requiresSpare` 已排除核战）；重启生效。
- **F-16CM/PoBIT 没有 B61**：确认 GUI/ACES 均安装了 1.0.x 四机核挂载补丁，且 WOP 顺序正确。
- **AI 第 3 条命仍不补位**：先确认包装器 `maxRespawns=-2` 与 GUI 1.0.2 已装；保留最新日志。
- **64 人崩溃**：原版问题，使用 ≤31 bots。


## 16:44 entitlement 数据更新

本发布包内的 `payload/data/weapon-entitlements.json`（SHA256 `03949bbebb9f3af9d627fdec4b659dc50bbcc2710d55783e63b709719e07cb1d`）已包含
F-16A 自定义 B61、F-16CM/PoBIT B61、F-105D/F-111F B28 的后端校验项。
`install.ps1` 会覆盖到 `data/weapon-entitlements.json`；当前已安装并备份，重启游戏生效。



## 可选：核弹/武器挂载工具（v1.3.10）

发布包附带独立工具，不在 `install.ps1` 安装范围内：

1. 运行 `payload\tools\NuclearLoadoutTool\NuclearLoadoutTool.exe`。
2. 顶部手动选择“游戏根目录”和“PatchLoader 目录”；首次使用先看“开始 / 使用说明”。
3. 在“③ 补丁 / 后端”刷新状态，确认 GUI/ACES/game 与 WOP lastOutput 一致、后端/任务包装/Mod 正常；可在这里捕获队列基线、恢复基础补丁集、安装/修复后端和回滚。
4. 在“④ 待部署队列”选择最终生效的武器挂载/挂载方案；点“生成合并补丁”先验证，退出游戏后点“应用队列”安装（ACES 官方重建约 1~2 分钟）。
5. 备份位置在工具目录 `runtime\backups\nuke-tool-*`；旧版 `<PatchLoader 父目录>\nuclear-loadout-tool\backups` 和 `nuclear-escalation-mode\backups` 备份仍可在回滚时作为后备找到。
6. v1.3.10 的“生成合并补丁”使用内存合成并包含语言补丁；“应用队列”不再预打包最终归档，直接走 WOP；预览缓存/直接生成已优化；近炸半径与引信时间可同时保存；新建 wm/lo 会立即写入库并在左侧/方案库显示；在 LO 编辑器添加挂点时默认同时把该武器挂载保存到 wm 库；旧工具 entitlement 行/槽位会在捕获基线和队列合成前清理。真实队列应用/恢复基础补丁/后端更新路径仍需在稳定基线上复测；如遇 WOP 哈希/基线报错，先恢复一致状态，不要叠加。

### 旧版 v1.1.0 / v1.2.0 要点（仅历史参考）

- 默认 8 类武器、多挂点、变体、高级 trigger/节点/发射器覆盖；武器挂载可绑定多机型/多槽位；支持 F-15EX 新文本 BLK。
- v1.2.0 曾存在硬编码默认路径和绝对路径清单；v1.3.0 已修复。旧版备份路径为 `nuclear-escalation-mode\backups\nuke-tool-*`。

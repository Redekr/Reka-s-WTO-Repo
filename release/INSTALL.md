# 手动安装 / 前置条件 / 回滚

## 前置条件

1. 游戏完全退出（`aces.exe` 不在运行）。
2. 已安装 WOP 0.9.6，且 `redekr's fix\WOP-PatchLoader` 可用，GUI/ACES 基线已登记；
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


## 可选：核弹/武器挂载工具

发布包附带独立工具，不在 `install.ps1` 安装范围内：

1. 运行 `payload\tools\NuclearLoadoutTool\NuclearLoadoutTool.exe`。
2. 首次选择游戏根目录；工具会记住。
3. 选机型、添加挂点、可选“生成新变体”，生成补丁只读游戏。
4. 完全退出游戏后点“生成并安装”；工具会自动备份到 `nuclear-escalation-mode\backups\nuke-tool-*`；失败自动恢复。
5. 需撤销时退出游戏，点“回滚最近备份”。

安装游戏补丁本身仍以 `install.ps1` 为准；工具是可选的挂载编辑扩展。


### 工具 v1.1.0 补充

- 默认“全部”武器类别；支持 8 类约 2600 项挂载式武器、多挂点、变体、高级 trigger/节点/发射器覆盖。
- 缓存位于工具目录 `cache\loadout-cache.sqlite`；发布包已预热（当前 ACES/GUI 签名）；安装/回滚后自动失效并可“预建模板缓存”。
- 极端组合（如 P-47D 挂 AIM-9L）会在预览给出借用节点警告；发射/投放行为需实机验证。


### 工具 v1.2.0 使用要点

- 第一次用先看“开始 / 使用说明”标签；随后按需进入“① 武器挂载库”或“② 挂载方案”。
- 只想让某武器出现在游戏“编辑挂载”：武器挂载库 → 建变体 → 绑定机型/槽位（可多选）→ 保存 → 退出游戏 → 生成并安装（仅自定义挂载）→ 重启。
- 想配多挂点方案：挂载方案 → 选机型 → 添加挂点（可选本地武器挂载）→ 保存 → 退出游戏 → 生成并安装。
- 武器/方案文件在工具目录 `library\weapons`、`library\loadouts`；示例：`O27 35kt`、`F-15EX GBU-53 x4 自定义`、`Q-5A O27 示例方案`。
- 安装/回滚会同时备份恢复 `client-build.json`、`client-base` 底座与 `mod-runtime` 状态；请只使用 v1.2.0 生成的最新备份。

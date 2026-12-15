# Nuclear Escalation Offline — WOP 0.9.6 发布包（2026-12-15）

适用：War Thunder Offline **0.9.6**（客户端 2.61.0.11），WOP-PatchLoader 已配置 GUI/ACES 基线。

本发布包把当前已验证/已安装的核战离线功能、核弹挂载、AI 补位与玩家复活修复按顺序打包；不修改原版载具存档。

## 一键安装（推荐）

**先完全退出游戏**（`aces.exe` 不能运行），然后在本目录运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

发布目录仍在原路径时会自动识别游戏根目录；移动到别处时手动指定：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -GameRoot "E:\WarThunderOffline\0.9.6\WarThunderOffline"
```

- 自动备份到 `redekr's fix\nuclear-escalation-mode\backups\release-install-时间戳\`
- 复制任务包装器、后端、`weapon-entitlements.json` 与本地核机模组
- 按顺序启用 WOP 补丁并从基线重建 ACES/GUI
- 安装后校验文件哈希与 WOP 补丁顺序；失败时给出备份路径
- 只校验不改文件：`.\install.ps1 -VerifyOnly`
- 不装/不改本地模组：`.\install.ps1 -SkipMods`

回滚（同样先退出游戏）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\restore.ps1 -Backup "E:\WarThunderOffline\0.9.6\WarThunderOffline\redekr's fix\nuclear-escalation-mode\backups\release-install-时间戳"
```

手动安装步骤、前置条件和逐条命令见 [INSTALL.md](INSTALL.md)。

## 本版本包含

### 核战离线模式

- `nuclear-escalation-offline` 1.0.2：本地 TDM 任务接入、两场可选地图（焚风山谷/Kamchatka 镜像 TDM、东南城市/South Eastern City）；群岛/Archipelago 包装文件存在但未加入地图池。
- 玩家：核战无限复活、当前国家全部空中队列可用、美国/苏联 `nt_` 活动借用核机（B-52H/Tu-95M 等）。
- 玩家同一架飞机可重复使用；自定义房间自己的重生次数限制仍生效。
- AI：核战与自定义空战均可无限补位（第 3 条命起不再被原生 `changeUnit` 拒绝）；AI 仍不会主动投核弹。
- 64 人（bots=63）空战存在原有原生崩溃（`0xC0000005 at aces.exe+0x5f8f8f`），请使用 **≤31 bots**。

### 核弹挂载

| 飞机 | 挂载 | 挂点 |
|---|---|---|
| F-16A ADF / 意大利 / MLU | B61 5 / 30 / 400kt（已有补丁） | 中线 slot 5 |
| F-16CM（`f_16c_block_50`） | B61 5 / 30 / 400kt | 中线 slot 5 |
| F-16CM PoBIT（`f_16c_block_52_aesa`） | B61 5 / 30 / 400kt | 中线 slot 5 |
| F-105D（`f-105d`） | B28 1.45Mt | 中线 slot 3 |
| F-111F（`f_111f`） | B28 1.45Mt | 内侧翼下 slot 3 |

- B61 5kt 阶段 1；B61 30kt 阶段 2；B61 400kt / B28 1450kt 阶段 3。
- 标准挂载行只带核弹；需要自卫武器/副油箱时可在“编辑挂载”中自行添加。
- F-16A ADF 的炸弹 CCIP/CCRP 在 1.0.1 补齐；F-16CM/PoBIT/F-105D/F-111F 原生已有。
- **GUI 1.0.1 修复**：1.0.0 的 B28 行 `sum_weapons` 误用 `removeBlock`，导致 F-105D 加载 B28 时 Squirrel 报错并打断商店/科技树空军列表。1.0.1 改为 `removeParam`，并同步修复 F-16A 400kt 行的同类残留。
- **GUI 1.0.2 修复**：`backups.requiresSpare()` 未排除核战，导致核战同机复活弹备用载具窗口；1.0.2 已排除核战。当前发布包只含 1.0.2。

### 其他修复

- Kamchatka 用镜像 TDM 修正出生点阵营方向；东南城市保持非镜像。
- 核战/自定义空战 AI 第 3 条命、自定义空战 AI 无限补位、玩家同机复活说明见
  [docs/FIX-20261215-ai-third-life-and-player-respawn.md](payload/docs/FIX-20261215-ai-third-life-and-player-respawn.md)。
- 四机核弹挂载说明见
  [docs/FIX-20261215-nuclear-loadouts-f16cm-pobit-f105d-f111f.md](payload/docs/FIX-20261215-nuclear-loadouts-f16cm-pobit-f105d-f111f.md)。

## 当前校验值

- 安装后 GUI：`6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`
- 安装后 ACES：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
- WOP GUI 顺序：
  `nuclear-mod-card-images@1.0.0 → wop-infantry-fix-gui@1.5.18-B → a6e-b61-standard-loadout@1.0.0 → nuclear-escalation-offline@1.0.2 → f16a-b61-loadouts-gui@1.0.4 → nuclear-escalation-respawn-gui@1.0.0 → nuclear-ai-respawn-gui@1.0.0 → nuclear-loadouts-f16cm-f105d-f111f-gui@1.0.2`
- WOP ACES 顺序：
  `f16a-b61-loadouts-aces@1.0.1 → nuclear-loadouts-f16cm-f105d-f111f-aces@1.0.0`
- 任务包装器（含 `maxRespawns=-2`）：
  - Kamchatka `71730f84154991e801171e4f8bd405f06ca09448da921f1cb1809e0d7ff6d67a`
  - South Eastern City `28fe85a94b2d7ae6c8b576b41bc7d4441f51d948ce2cb295389b68262ddf17f2`
  - Archipelago `82a8ca5cff09940405998ba8c20910e9597e1b0b3f616e31b67a7082a60c196d`
- 完整文件清单与哈希见 [manifest.json](manifest.json)、[checksums.sha256](checksums.sha256)。
- 注：WOP 从基线重建 GUI 时整包 SHA 可能因元数据/重打包与补丁目标不同；`install.ps1` 以安装后的哈希和补丁顺序为准。

## 已知限制 / 待复测

- 16:19 GUI 1.0.0 F-105D B28 报错 → 1.0.1 修；16:40 实测 F-111F B28 被 entitlement 表拒绝、核战同机复活弹备用窗口 → 已补 entitlement 并出 GUI 1.0.2。**均待重启后实机确认**：科技树空军页、F-111F/F-105D B28、F-16CM/PoBIT B61、AI 第 3 条命/自定义空战补位、玩家同机复活。
- AI 仍不使用核弹机/核弹；`nt_` 借用机只对玩家开放。
- 核战仅 2 张可选地图；Archipelago 未接通离线地图布局与出生点。
- 64 人以上空战可能触发原版崩溃；建议 ≤31 bots。
- F-111F B28 使用 slot 3 内侧翼下；如需改挂其他挂点可在后续调整。
- 自定义空战玩家自己的重生总次数仍按房间 `maxRespawns`；AI 补位不受该限制。

## 目录

- `payload/patches/gui/`：8 个 GUI WOP 补丁，按文件名序号启用（08 为 1.0.2）
- `payload/patches/aces/`：2 个 ACES WOP 补丁
- `payload/wrappers/`：三个 `nuclear_escalation_*.blk`
- `payload/backend/`：`maps.py`、`modes.py`、`service.py`、`bots.py`
- `payload/data/weapon-entitlements.json`
- `payload/mods/`：4 个核机模组 ZIP + 推荐启用的 `config.json`
- `payload/docs/`：各修复记录
- `verification/VERIFICATION.md`：本次安装状态与验证清单
- `RELEASE-NOTES.md` / `CHANGELOG.md` / `INSTALL.md`


## 附加工具：核弹/武器挂载工具（NuclearLoadoutTool 1.2.0）

- 位置：`payload/tools/NuclearLoadoutTool/NuclearLoadoutTool.exe`；独立包在 `nuke-thunder-planes/nuclear-loadout-tool/dist/NuclearLoadoutTool-1.2.0.zip`。
- **三个标签**：`开始 / 使用说明`（默认打开，逐步操作指引）、`① 武器挂载库`、`② 挂载方案`。
- **武器挂载库**：从现有武器克隆改变体（如 KB1 30kt → O27 35kt），**一个武器挂载可绑定多个机型、多个槽位**；保存到工具目录 `library/weapons/`；可“仅部署到自定义挂载”（不建标准装载行）；在“添加挂点”的“本地武器挂载库”里可直接选用未安装的本地武器。
- **挂载方案**：多挂点（可混用本地武器/现有武器）；保存/加载到 `library/loadouts/`；生成标准装载行 + 自定义挂载。
- **F-15EX**：新增游戏新版文本 BLK 格式解析（F-15EX 16 槽可分析）；GBU-53（`us_gbu_53` / `bru_61_bomb_pylon_gbu_53_x4` 等）可克隆变体、自定义挂载/标准装载；已做生成/安装/回滚验证。
- **极端组合**：任意现有武器放任意槽位（如 P-47D 挂 AIM-9L：trigger 取武器模板 `aam`，节点/发射器借用目标槽位 donor）；可高级覆盖 trigger/emitter/ShowNodes/bullets/external/separate/machLimit。
- **缓存**：SQLite（机型/武器/槽位/1789 模板）；发布包附带预热缓存；ACES/GUI 变化自动失效。
- **回滚修复**：备份/回滚包含 `data/client-build.json`、`data/client-base/2.61.0.11/aces.vromfs.bin`、`work/mod-runtime/registry.json` 等；修复 v1.1.x 回滚后下一次安装被 WOP 官方重建拒绝的问题。
- 说明：`payload/docs/TOOL-nuclear-loadout-tool.md`。
- 验证：O27 多绑定（Q-5A 槽1 + P-47D 槽4）自定义挂载安装/回滚成功；F-15EX GBU-53 自定义挂载安装/回滚成功；F-15EX GBU-53 标准装载生成/WOP verify；本地武器用于挂载方案；方案保存/加载；回滚后 manifest/base-aces/归档全部恢复；**新增的“编辑挂载”界面显示、F-15EX 新格式实机表现与极端挂载发射需实机验证**。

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
- NuclearLoadoutTool v1.3.10 已去除硬编码游戏/WOP 路径、使用相对路径清单，并加入补丁/后端状态与待部署队列；v1.3.7 修复了语言补丁生命周期、基础 B61 显示名、补丁文件原子替换/备份、基线校验、编辑器另存/ShowNodes/并发、异步预览与直接生成性能，并支持 WOP 版本子目录工具补丁路径自动迁移；v1.3.8 热修了近炸半径与引信时间同时保存报错；v1.3.9 支持新建 wm/lo 立即落库并在左栏显示、在 LO 编辑器创建挂载时同步保存到 wm 库；v1.3.10 修复旧工具 entitlement 行残留导致的标准行冲突。真实 queue-apply 仍需在稳定基线上复测；历史 v1.3.5 已成功应用 lo_24m。`install.ps1` 会自动查找 WOP 根或版本子目录（如 2.2.0）。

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



## 附加工具：核弹/武器挂载工具（NuclearLoadoutTool 1.3.10）

- 位置：`payload/tools/NuclearLoadoutTool/NuclearLoadoutTool.exe`。
- **手动目录**：顶部选择游戏根目录和 PatchLoader 目录；不再写死路径。输出 manifest/README 使用相对路径（工具 `output/`），备份在工具目录 `runtime/backups/`。
- **5 个标签**：`开始 / 使用说明`（默认）、`① 武器挂载库`、`② 挂载方案`、`③ 补丁 / 后端`、`④ 待部署队列`。
- **③ 补丁 / 后端**：检测 WOP GUI/ACES/game 一致性、基础补丁顺序/文件哈希、后端/任务包装/Mod 状态；可捕获队列基线、恢复基础补丁集、安装/修复后端、回滚。内置 payload 含当前四个合并基础补丁（2 GUI + 1 ACES + 1 game）、4 个后端、3 个包装、4 个 Mod + config；Mod/config 合并保留额外 mod；entitlement 由队列管理。
- **④ 待部署队列**：选择最终生效的武器挂载和方案；每次改组成后，从基线重新生成 **一套 GUI 补丁 + 一套 ACES 补丁 + 一套 lang 语言补丁 + entitlement**。应用时移除旧工具层（固定 ID），所以可取消 A 只保留 B；无论队列多少项只做一次 ACES 官方重建（约 1~2 分钟）。
- 保留 v1.2.0 功能：多机型/多槽位武器挂载、本地武器挂载、F-15EX 新文本 BLK、标准/自定义挂载、预热缓存（1789 模板）、完整备份/回滚（含 client-build/base-aces）。
- 说明：`payload/docs/TOOL-nuclear-loadout-tool.md`。
- 验证：v1.3.5 已在真实 WOP 2.2.0 环境成功应用 `lo_24m`；v1.3.6 语言补丁通过 WOP verify/merge；v1.3.7 预览缓存/直接生成/直接部署生成和显示名语言补丁已离线验证；v1.3.8 近炸半径+引信时间同时保存已回归测试通过；v1.3.9 新建 wm/lo 草稿、LO 编辑器自动存 wm、方案库加载已通过 GUI 冒烟和单元测试；v1.3.10 旧 entitlement 清理与污染基线队列生成已通过单元测试和实测。真实 queue-apply、恢复基础补丁、后端更新和游戏内显示仍需在稳定基线上复测。

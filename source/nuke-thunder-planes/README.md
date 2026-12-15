# Nuke Thunder Planes

WorldofPlanes 离线版（0.9.6 / 客户端 2.61.0.11）的核弹机 Mod API 1 项目，于
2026-12-15 从 `redekr's fix/ai-loadout-control/` 迁移到这里。当前：

- B-52H / Su-24M：v1.0.2；
- A-6E TRAM：v1.0.4（B61 5kt/30kt 标准挂载）；
- 23 架批量试点：J-10A 狂飙一号核弹型 v1.0.0（见下文）；
- 现有飞机核挂载：F-16A B61 5/30/400kt（ACES 1.0.1 + GUI 1.0.4）；F-16CM / F-16CM PoBIT B61 5/30/400kt、F-105D / F-111F B28 1.45Mt（独立补丁，见下方新条目与 FIX 文档）。

## 2026-12-15 16:22 最新安装状态

- 当前 GUI SHA256：`6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`
- 当前 client ACES SHA256：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`；base-aces SHA256：`1af3899067c81bfbf4d807dbe56c41d2536030ea46b73a7bcd7020732b9db0ca`
- WOP GUI 顺序：图片修复 → 步兵 1.5.18 → A6 B61 5kt → 核战离线 1.0.2 →
  F-16A B61 GUI 1.0.4 → 核战复活/全队列/nt_ 借用机 1.0.0 → 核战 AI 复活 1.0.0 → 四机核挂载+AI命数 GUI 1.0.2；ACES：F-16A 1.0.1 → 四机核挂载 1.0.0
- WOP ACES：`f16a-b61-loadouts-aces` 1.0.1 → 四机核挂载 ACES 1.0.0
- F-16A 1.0.4（ACES 1.0.1）：标准/自定义挂载均含 B61 5/30/400kt；
  三个 F-16A 增加炸弹 CCIP/CCRP 命中计算。见
  [FIX-20261215-custom-loadout-ccip.md](base-fixes/20261215-143620-f16a-b61-loadouts/FIX-20261215-custom-loadout-ccip.md)
- 核战：玩家/AI 不限次数复活；玩家可无限使用当前国家全部空中出击队列；
  美国/苏联各追加原版 `nt_` 活动借用核弹机（B-52H/Tu-95M 等）；
  见 [FIX-20261215-respawn-lineup.md](../nuclear-escalation-mode/FIX-20261215-respawn-lineup.md)、
  [FIX-20261215-nt-loaners.md](../nuclear-escalation-mode/FIX-20261215-nt-loaners.md)；
  AI 复活见 [FIX-20261215-ai-respawn.md](../nuclear-escalation-mode/FIX-20261215-ai-respawn.md)
- 焚风山谷（Kamchatka）包装改用镜像 TDM，修正双方出生点与防空错位；
  东南城市保持非镜像；见
  [FIX-20261215-kamchatka-spawn-orientation.md](../nuclear-escalation-mode/FIX-20261215-kamchatka-spawn-orientation.md)
- 后端 `backend/modes.py`、`backend/service.py` 已更新；`weapon-entitlements.json`
  已含 F-16A B61、四机核挂载与 nt_ 原生核预设。
- 备份：`nuclear-escalation-mode/backups/20261215-162255-before-gui-101-hotfix/`、`20261215-155838-before-loadouts-ai3-install/`、`20261215-154311-before-ai-third-life/`、`20261215-151922-before-ai-respawn/`、`20261215-152027-before-ai-gui-sync/`、`20261215-145351-before-round2-install/`；
  WOP 自动备份 `backups/wop-patch-20261215-145539-523581/`（GUI）、
  `backups/wop-patch-aces-20261215-145437-049018/`（ACES）。
- 已装四机核挂载 + AI 命数 GUI **1.0.1**（16:22 修复 1.0.0 的 F-105D B28 `sum_weapons` Squirrel 异常；1.0.0 已标记 BROKEN）。
- 待实机验证：科技树空军页恢复；F-16CM/PoBIT B61 与 F-105D/F-111F B28；AI 第 3 条命/自定义空战补位；玩家同机复活；F-16A 自定义 B61 + CCIP；nt_ 借用机；焚风山谷出生点；AI 仍不投核弹；64 人崩溃请用 ≤31 bots。
- 发布包已整理：`nuclear-escalation-mode/release/`，压缩包 `nuclear-escalation-mode/WarThunderOffline-0.9.6-NuclearEscalation-Release-20261215.zip`；安装用 `release\install.ps1`，清单 `release\manifest.json`。

## v1.0.1 回归的修复（B-52H / Su-24M / A-6E）

v1.0.1 为了修科技树卡片，把 `base` 改成了可见原版 `b_52h` / `su_24m` / `a_6e_tram`。
这会丢掉核弹挂载：可见原版的挂载/改装表里没有核弹，核弹预设与
`totalNuclearYield` 只在核战型 `nt_b_52h` / `nt_su_24m` / `nt_a_6e_tram` 里。
结果是三架进去后挂载界面只剩“无挂载”。

v1.0.2 把 `base` 改回核战型，拿回核弹挂载；可见原版只保留为
`techTreeFolderWith` 的科技树折叠锚点。显式等级、BR、研发和银狮数据继续保留。
核战基型自带正确的原版飞机图片字段，但仍需要独立客户端 GUI 补丁来防止模组注册器
覆盖这些字段：
`nuclear-mod-card-images-1.0.0.woppatch`（见“配套 GUI 补丁”）。

## A-6E 的 B61 标准挂载（v1.0.3 → v1.0.4）

`nt_a_6e_tram` 基型里的 B61 5kt 只是一个 `isWeaponForCustomSlot` 的自定义挂载组件，
标准挂载列表会把它过滤掉；A6 v1.0.2 的 native 预设名是
`nt_a_6e_tram_b61_5kt`，而基型 `weapons` 里没有同名标准项，所以标准列表读不到它。

A6 v1.0.3 修改（5kt）：

- native 预设名改为基型已有的武器行键 `bombguns_us_b61_5kt`，仍引用
  `gamedata/flightModels/weaponPresets/nt_a_6e_tram_b61_5kt.blk`；
- 新增增量 GUI 补丁 `a6e-b61-standard-loadout-1.0.0.woppatch`，对
  `modId == "a6e_nuclear"` 把 `target.weapons["bombguns_us_b61_5kt"]` 的
  `isWeaponForCustomSlot` 设为 `false`。

A6 v1.0.4 补 30kt：

- 基型 `nt_a_6e_tram` 的 `WeaponSlots` 里只有 `b61_5kt`，没有 `b61_30kt`，30kt 也不是
  自定义组件；因此 v1.0.4 在 slot 3 新增 `b61_30kt` 槽位预设（引用 `us_b61_30kt.blk`）。
- 30kt 装载预设文件由游戏现有 A6 5kt 文件复制，并把 slot 3 的 `b61_5kt` 改为 `b61_30kt`；
  该文件通过 `mod.json` 的 `nativeFiles` 部署到
  `gamedata/weapons/mod_a6e_nuclear/nt_a_6e_tram_b61_30kt.blk`。
- native 的 `weapon_presets` 新增标准项 `bombguns_us_b61_30kt`。
- 新增增量 GUI 补丁 `a6e-b61-30kt-loadout-1.0.0.woppatch`，保留 5kt 标准行并新增 30kt
  标准武器行 `bombguns_us_b61_30kt`。

按用户反馈，5kt 补丁已使 5kt 进入标准挂载列表；30kt 还需要安装 A6 v1.0.4 ZIP +
`a6e-b61-30kt-loadout` 补丁后复测。

## 目录

| 目录 | 模组 id / 载具 id | 科技树折叠锚点（可见原版） | 挂载/改装基型（核战型） | 核弹挂载 | 最终包 |
|---|---|---|---|---|---|
| `b52h-nuclear-mod/` | `b52h_nuclear` / `mod_b52h_nuclear_b52h` | `b_52h` | `nt_b_52h` | `nt_b_52h_default`（B28，1450kt） | `b52h_nuclear_mod.zip` |
| `su24m-nuclear-mod/` | `su24m_nuclear` / `mod_su24m_nuclear_su24m` | `su_24m` | `nt_su_24m` | `nt_su_24m_rn_40`（RN-40，30kt） | `su24m_nuclear_mod.zip` |
| `a6e-nuclear-mod/` | `a6e_nuclear` / `mod_a6e_nuclear_a6e_tram` | `a_6e_tram` | `nt_a_6e_tram` | B61 5kt/30kt（A6 v1.0.4 标准挂载项） | `a6e_nuclear_mod.zip` |
| `j10a-killstreak-nuclear-mod/` | `j10a_killstreak_nuclear` / `mod_j10a_killstreak_nuclear_j10a` | `j_10a` | `j_10a_killstreak` | KB-1 1xkb1、5kt、30kt | `j10a_killstreak_nuclear_mod.zip` |

这些包都是独立可研发变体，不覆盖原版载具，也不覆盖核战型 `nt_*` / killstreak 载具。

## 当前载具配置

| 变体 | 版本 | 折叠组锚点 | 级别 | BR | 研发 | 银狮 |
|---|---|---|---|---|---|---|
| B-52H 核弹型 | 1.0.2 | `b_52h` | VI | 11.3 | 260,000 | 720,000 |
| Su-24M 核弹型 | 1.0.2 | `su_24m` | VII | 10.3 | 260,000 | 720,000 |
| A-6E TRAM 核弹型 | 1.0.4 | `a_6e_tram` | VII | 10.7 | 210,000 | 580,000 |
| J-10A 狂飙一号核弹型 | 1.0.0 | `j_10a` | VIII | 14.0 | 350,000 | 940,000 |

- 所有变体的 `base` 都是核战型/killstreak 基型，因此挂载/改装数据来自核战型；
  `techTreeFolderWith` 指向同级别的可见原版，共用科技树折叠组。
- A-6E TRAM 的原版是金币载具；Mod API 1 变体只能使用研发/银狮费用，不能设置金币价格。
- 因基型为核战型，升级/改装树也来自核战型；若需要保留可见原版全部性能改装，后续需合并
  `extraModules` 或改用通用武器行注入方案（本次优先恢复核弹挂载/标准 B61）。
- B-52H 为 VI 级、与原版 B-52H 同组。

## J-10A 狂飙一号试点

- 包：`j10a_killstreak_nuclear_mod.zip`
- 载具：J-10A 狂飙一号核弹型，rank VIII，BR 14.0，研发 350,000 / 银狮 940,000；
  折叠锚点 `j_10a`，挂载基型 `j_10a_killstreak`。
- 保留的核弹预设（来自 killstreak 基型）：
  - `j_10a_killstreak_1xkb1`（基础 KB-1，未显式写 yield）；
  - `j_10a_killstreak_kb1_5kt_nt`（5kt）；
  - `j_10a_killstreak_kb1_30kt_nt`（30kt）。
- 测试重点：J-10A 核弹型挂载列表应能读到 5kt/30kt KB-1 预设，并能正常选择/挂载；
  树卡片和资料卡大图依赖当前已应用的图片补丁。
- 该试点与原三架一样使用核战基型，因此改装树来自 killstreak 基型；若确认可行，
  23 批量需要再评估是否合并可见原版改装树。
- 已通过临时根 `mod_loader.compile_packages` 静态验证（loaded 仅 J-10A，errors={}）。

## 核弹机 / nt_ 扫描（2026-12-15）

详细清单见 [nuclear-aircraft-scan-20261215.md](nuclear-aircraft-scan-20261215.md)。

- 核弹航空器共 **66 架**：59 架 `*_killstreak` + 7 架 `nt_*`；普通可见飞机没有核弹挂载。
- 59 架 killstreak 核弹机全部有标准核弹行；A6E 的“自定义组件提升为标准行”补丁不需要
  扩到 23 架候选或这 59 架。
- `nt_*` 共 9 架，其中 7 架有核弹、2 架非核弹（`nt_su_25t`、`nt_a_10a_early`）。
  7 架里只有 `nt_a_6e_tram` 完全没有标准核弹行，所以 A6 补丁的条件目前是 A6E 专用。
- 其他 `nt_*` 的核弹覆盖：`nt_b_52h`（B28 1450kt）、`nt_tu_95m`（RDS-37 1600kt）、
  `nt_f_4e`（B61 5/30kt）、`nt_su_24m`（仅 RN-40 30kt）、`nt_mig_23mld`（仅 RN-28 5kt）、
  `nt_a_7e`（仅 B61 30kt）；A6E 的 30kt 属于基础数据缺失，已在 v1.0.4 另补。
- 若以后要把其他 `nt_*` 做成“全当量”模组，需要按机型另补缺失当量；A6E 的补丁不会自动
  让它们生效。

## F-16A 现有飞机 B61 5/30/400kt 试点

按上一轮评估的“现有飞机方案”实现：**不新增飞机**，直接给可见原版 F-16A 增加
B61 5kt / 30kt / 400kt 标准挂载。覆盖 23 架名单中的三型：

- `f_16a_block_15_adf`（US ADF）
- `f_16a_block_15_adf_italy`（Italy ADF）
- `f_16a_block_20_mlu`（China MLU）

需要同时安装两个补丁（目录
`base-fixes/20261215-115318-f16a-b61-loadouts/`）：

- [f16a-b61-loadouts-aces-1.0.0.woppatch](base-fixes/20261215-115318-f16a-b61-loadouts/f16a-b61-loadouts-aces-1.0.0.woppatch)
  - SHA256：`fec0cb20d1137748491977eabdb30bd5f30e04611dff9bc59659b5315ab4bbbd`
  - 归档 `aces`；在 base-aces 的可见 F-16A native 中，给 slot 5 增加
    `b61_5kt` / `b61_30kt` / `b61_400kt` 及 3 个 `weapon_presets` 条目；
    给 MLU 补 `ptb_slot6` / `aim_9l_wingtip` 槽位预设；
  - 新增 400kt 弹体 `us_b61_400kt.blk`（复制 B61 30kt，yield=400，
    proximityFuse.radius=80）和 3 个装载预设文件。
- [f16a-b61-loadouts-gui-1.0.3.woppatch](base-fixes/20261215-115318-f16a-b61-loadouts/f16a-b61-loadouts-gui-1.0.3.woppatch)
  - SHA256：`d4cefc2a30afaa4d8eb595cbf2f724a826f8a1f98b90e2b406f14ba77f0c683c`
  - 归档 `gui`；修改 `blkgetters.nut`，给可见 F-16A 注入 B61 5/30/400 标准行、
    B61 组件行（移除 `us_500lb_mk82` 解锁要求）以及 MLU 缺少的 AIM-9L 组件；
  - 修改 `weaponryvisual.nut`，在挂载列表显示为 `B61 5kt` / `B61 30kt` / `B61 400kt`。
  - **GUI 1.0.1 修复**：1.0.0 截断了 `finalizeShopResearchLinks` 的递归循环和结束花括号，
    启动时报 `Squirrel compile error: scripts/offline/blkgetters.nut:166 expected 'expression'`，表现为黑屏；
    1.0.1 恢复该函数尾部，并把 `addF16aCloneWeapon` / `addF16aB61Loadouts` 放回顶层。
  - **GUI 1.0.2 修复**：1.0.1 里 `aim9Source` 先 `let` 声明后又赋值，再报
    `blkgetters.nut:85 can't assign to binding 'aim9Source'`；1.0.2 改为 `local aim9Source`。
    核战补丁 1.0.1 同时修复了 `battle.nut` 中 `template` 的同类 `let` 重赋值。
    详见 [FIX-20261215-blkgetters-syntax.md](base-fixes/20261215-115318-f16a-b61-loadouts/FIX-20261215-blkgetters-syntax.md)。
  - **GUI 1.0.3 修复**：`addF16aCloneWeapon` 用 `weapons[name]` 读取缺失键会抛异常
    （`the index 'bombguns_us_b61_5kt' does not exist`），导致本地 profile 初始化失败、登录卡住；
    改为 `weapons?[name]`。

> 后端白名单：F-16A 的三个 B61 预设（`f_16a_b61_5kt_nt` / `30kt` / `400kt`）
> 是 ACES/GUI 运行时注入的，`char.vromfs.bin` 里没有，因此 `tools/build_weapon_entitlements.py`
> 增加了 `F16A_B61_PRESETS` 覆盖表，并重新生成 `data/weapon-entitlements.json`；
> 后端重启后，F-16A ADF/Italy/MLU 的 B61 核挂载才能通过初始部署校验。

关键点：

- 不创建 `mod_*` 载具，不写 `Mod/`，保留可见 F-16A 的完整升级/改装树、卡片、BR 和价格；
- 不改 hidden killstreak/nt_ 单位，也不改模型/炸弹基础资产；
- 400kt 的 `bomb.yield` 和 `wpcost.totalNuclearYield` 均为 400；核升级模式的阶段上限为
  10/100/10000 kt，所以 400kt 只能在阶段 3 或普通无阶段限制任务中使用；
- 现有 `a6e-b61-30kt-loadout` GUI 补丁与本 GUI 补丁改不同成员；1.0.0 时已测试两种安装顺序，
  合并后的 GUI 哈希均为 `8adb007b...`（1.0.1/1.0.2/1.0.3 只修 `blkgetters`，未改共享成员）；
  ACES 补丁当前独立于 GUI 补丁；
- WOP 校验、dry-run、临时 apply 均通过；**ACES 于 2026-12-15 12:11 安装成功**，
  **GUI 1.0.3 修复版于 13:47 重新同步**（当前 GUI 哈希 `cf0badc8...`）；
- 首次 ACES sync 因 Mod 准备状态过期失败：A6 v1.0.4 在 10:55 替换，而
  `work/mod-runtime/registry.json` 还是 10:50 的准备状态；重新执行模组准备后，
  ACES 官方重建成功；
- 当前只覆盖上述三型 F-16A；Block 5/10/OCU 及其他 F-16AM 型号不在本次范围。

详细安装说明：[安装说明.txt](base-fixes/20261215-115318-f16a-b61-loadouts/安装说明.txt)。
验证记录：[VERIFICATION.md](base-fixes/20261215-115318-f16a-b61-loadouts/VERIFICATION.md)、
[patch-info.json](base-fixes/20261215-115318-f16a-b61-loadouts/patch-info.json)；
黑屏修复记录：[FIX-20261215-blkgetters-syntax.md](base-fixes/20261215-115318-f16a-b61-loadouts/FIX-20261215-blkgetters-syntax.md)。

## 配套 GUI 补丁

### 图片修复（现有）

- 文件：`base-fixes/20261215-100613-nuclear-mod-card-images/nuclear-mod-card-images-1.0.0.woppatch`
- id：`nuclear-mod-card-images`，归档 `gui`
- SHA256：`7b441fd068cfeae08aba1d5050d7ebf34915680f7929d4f4a192356e45fd4916`
- 修改成员：`scripts/offline/modregistry.nut`
- 作用：基型自带 `customImage` 时保留；没有 `customTooltipImage` 时对 aviation/helicopters
  回退到 `!#ui/aircrafts/<modBase>.avif`。
- 当前客户端 GUI（SHA `1a226804043e223037ddf423db374b9ec4823c4837c349d5cac01cd4ed6088c0`）
  已包含该补丁、步兵 GUI 修复 1.5.18 和 A6 B61 5kt 标准挂载补丁。

### A-6E B61 5kt 标准挂载（增量，已应用）

- 文件：`base-fixes/20261215-102819-a6e-b61-standard-loadout/a6e-b61-standard-loadout-1.0.0.woppatch`
- id：`a6e-b61-standard-loadout`，归档 `gui`
- SHA256：`9e400ed9f0e96053bc13b29409861425298a7ad391d8061fca5926dc441b7f6f`
- 修改成员：`scripts/offline/modregistry.nut`
- 前置：A6 v1.0.3 ZIP；当前 GUI 已包含图片修复/步兵修复；preimage `modregistry.nut`
  SHA1 `0ffbf725...`。
- 作用：仅对 `entry.modId == "a6e_nuclear"` 清除 `bombguns_us_b61_5kt` 的
  `isWeaponForCustomSlot` 标记，使其进入标准挂载列表。
- 该补丁当前已应用（WOP-PatchLoader 已启用并同步），用户反馈 5kt 已能在标准挂载中看到。

### A-6E B61 30kt 标准挂载（增量，新增）

- 文件：`base-fixes/20261215-105733-a6e-b61-30kt-loadout/a6e-b61-30kt-loadout-1.0.0.woppatch`
- id：`a6e-b61-30kt-loadout`，归档 `gui`
- SHA256：`0a06ec6ba9117ca7d75f80d5bd48a29437fc2f5df4131f7b5d17576eec15e61e`
- 修改成员：`scripts/offline/modregistry.nut`
- 前置：A6 v1.0.4 ZIP + 当前 GUI（已含 5kt 补丁）；preimage `modregistry.nut` SHA1
  `3d9071bd...`；base GUI SHA `1a2268...`，target GUI SHA `5ad4ddc0...`。
- 作用：保留 5kt 处理；在 `target.weapons` 新增标准行 `bombguns_us_b61_30kt`
  （yield 30、damage 1,200,000、mass 350、count 1、weaponmask 8、非自定义组件）。
- 30kt 的 native 槽位/装载预设由 A6 v1.0.4 提供；只装补丁不装 v1.0.4 不会有 30kt 预设。
- 离线可用性由 `scripts/offline/modifications.nut` 的 `weaponAvailable` 基于
  `get_wpcost_blk()` 判断；新增行没有 `reqModification`，因此按当前离线逻辑应可直接选择。

应用命令（先完全退出游戏，在 `WOP-PatchLoader` 目录；当前 GUI 已含 5kt 补丁）：

```powershell
.\wop_patch.cmd apply `
  --base "..\..\client\gui.vromfs.bin" `
  --patch "..\..\redekr's fix\nuke-thunder-planes\base-fixes\20261215-105733-a6e-b61-30kt-loadout\a6e-b61-30kt-loadout-1.0.0.woppatch" `
  --install `
  --game-root "..\.."
```

当前 WOP-PatchLoader 的 GUI 启用顺序为：图片修复 → 步兵 1.5.18 → A6 B61 5kt，已同步到
当前 GUI；A6 30kt 补丁尚未加入该列表。若要在 WOP-PatchLoader 中统一管理，把 30kt 补丁
追加到启用列表末尾后再同步。从干净基线重建的顺序应为：图片修复 → 步兵修复 → A6 5kt →
A6 30kt；30kt 补丁不能直接套在没有 5kt 补丁的 GUI 上。当前 `patches.json` 不再指向缺失的
1.5.16-B 文件。

## 包 SHA256

```text
b52h_nuclear_mod.zip             2ead74a5dabeb75747a482dea32460fba0c9c7f00bfc1ecd55647fdd5a66ae5d
su24m_nuclear_mod.zip            719435be21bfcb793dc848e87bc16b425322a9f7913aaf4a025ec0eaff0d566e
a6e_nuclear_mod.zip              6afbd7dbceacc05b4c518438f89cba05f342be7379063559e7e1911322fc8262
j10a_killstreak_nuclear_mod.zip  1883c02b84de911511ae434080bbf72469170f12558f2b2b6f4c0029194f1c50
```

原生单位文件 SHA256：

```text
nt_b_52h.blk              ae348fc52716dac0b0ad6b433bceddbc3d7aef7f65428754e88641160896dff4
nt_su_24m.blk             a155f6806a40179e38f803ea12085a6b5e010932830630dbf0ccaa16b22028e8
nt_a_6e_tram.blk          9a25952f141c1c3efd8e612670219f419d869935c21a6ea567725a05a2086613
j_10a_killstreak.blk      e20bc5f3670b92f2c95463edd02ec4f9d8f3e760d848e7d04a963188650f0497
```

A6 v1.0.4 的 30kt 自定义装载预设（包内 `native/nt_a_6e_tram_b61_30kt.blk`）：

```text
nt_a_6e_tram_b61_30kt.blk  aca37487e799bbdbaa8bb6f43101e10f0a6aae7262266a10d1337e09d16aab40
```

## 项目内容

- `b52h-nuclear-mod/`：B-52H 源包、ZIP（v1.0.2）、安装说明、备份和验证目录。
- `su24m-nuclear-mod/`：Su-24M 源包、ZIP（v1.0.2）、安装说明。
- `a6e-nuclear-mod/`：A-6E 源包、ZIP（v1.0.4）、安装说明。
- `j10a-killstreak-nuclear-mod/`：J-10A 试点源包、ZIP（v1.0.0）、安装说明。
- `base-fixes/`：客户端 GUI/ACES 补丁、备份和补丁用配置文件。
- `base-fixes/20261215-115318-f16a-b61-loadouts/`：F-16A 现有飞机 B61 5/30/400kt
  的 ACES + GUI 补丁、安装说明、验证记录和源码快照。
- `nuclear-aircraft-scan-20261215.md`：核弹机与 `nt_*` 扫描报告。
- 构建脚本：`0.9.5/.../wop-work-b/` 的 B-52H 脚本，0.9.6 的
  `wop-work-b/build_nuclear_variants.py`（Su/A6）、
  `wop-work-b/build_j10a_killstreak_test.py`（J-10A 试点）、
  `wop-work-b/build_a6e_30kt_patch.py`（A6 30kt GUI 补丁）和
  `wop-work-b/build_f16a_b61_existing.py`（F-16A 现有飞机 ACES/GUI 补丁）。

## 当前安装状态（历史记录，最新见上方 14:55 段）

截至 14:00 检查（游戏未运行）：

- `Mod/` 中：B-52H v1.0.2、Su-24M v1.0.2、A-6E v1.0.4、J-10A v1.0.0，四者均已启用。
- 当前 GUI 哈希 `cf0badc82d704fa919970c32024a0efc32428ad3c39e7108c2a2739e4ed38f5e`；
  WOP GUI 启用列表：图片修复 → 步兵 1.5.18 → A6 B61 5kt → F-16A B61 GUI 1.0.3 →
  核战冲突离线入口（nuclear-escalation-offline 1.0.2）。
- 当前 client/aces 哈希 `41013dff...`；base-aces 哈希 `0c902486...`（F-16A ACES
  补丁目标）；WOP aces 启用列表为 `f16a-b61-loadouts-aces`，官方重建成功。
- F-16A 现有飞机方案已安装（ACES 1.0.0 + GUI 1.0.3）；GUI 1.0.0/1.0.1/1.0.2 的
  黑屏/登录错误（函数截断、`aim9Source`、缺失键读取）已修复；旧 GUI 1.0.0~1.0.2 移到 `broken/`；
  临时热修 `f16a-blkgetters-syntax-hotfix` 不在启用列表。当前未运行游戏，待进游戏复测三档 B61。
- A6 v1.0.4 ZIP 已安装；但 `a6e-b61-30kt-loadout` GUI 补丁仍未加入启用列表，
  所以 A6 目前仍只有 B61 5kt 标准行。
- J-10A 包已安装并启用；如需复测，进中国科技树 J-10A 折叠组。
- 与 A6 30kt 兼容性已测试：A6 30kt GUI 补丁与 F-16 GUI 补丁改不同文件，两种顺序合并
  结果一致；可一起安装。

下一步（安装 A6 30kt）：

1. 完全退出游戏。
2. A6 v1.0.4 ZIP 已安装；在 WOP-PatchLoader 中追加 `a6e-b61-30kt-loadout` 到 GUI 启用列表
   并同步即可（当前 GUI 已含 5kt 补丁）。
3. 重启游戏，检查 A6 标准挂载列表是否同时出现 B61 5kt 与 B61 30kt，并实际挂载/出击。
4. 若 30kt 项仍未出现，优先检查：A6 是否仍为 v1.0.4、30kt GUI 补丁是否启用并同步、
   ACES 重建日志中是否有 `gamedata/weapons/mod_a6e_nuclear/nt_a_6e_tram_b61_30kt.blk`
   加载失败。
5. 如果 30kt 行已出现、但选择后不生效，再检查 slot 3 的 `b61_30kt` 槽位预设和
   `us_b61_30kt.blk` 装备路径（本机静态加载已通过，实际战斗尚未复测）。

## 共用前提

- 本机 `backend/mod_loader.py` 已有航空器路径修复，否则飞机悬停在原生路径上会报
  `BLK not found`。
- 无社区会话的直装模式依赖 `work/mod-runtime/direct-native.enabled` 存在。
- 模组加载器、直装资源置入和 GUI 都不属于单个模组包；管理 GUI 在游戏根目录
  `WOP-ModManager.exe`。
- **替换 `Mod/` 里的模组 ZIP 后，必须重新执行模组准备（模组管理器里的准备/刷新步骤，或
  `tools/prepare_mods.py`），再同步 ACES 补丁。** 否则官方重建会用旧的
  `work/mod-runtime/registry.json` 指纹校验失败，报
  `Mods changed after preparation; restart preparation before building`。
  本次 A6 v1.0.4 替换后未重新准备，正是 F-16A ACES 首次同步失败的原因。

## 迁移记录

- 旧目录：`redekr's fix/ai-loadout-control/{b52h-nuclear-mod,su24m-nuclear-mod,a6e-nuclear-mod}`
  已整体移动，不再存在。
- 开发脚本路径已同步；新的 J-10A 试点生成脚本在 0.9.6 的 `wop-work-b/`。
- `ai-loadout-control/DEVLOG.md` 保留历史入口。
- 游戏 `Mod/` 目录、`Mod/config.json` 和已安装包没有被迁移操作修改。

- 16:44 补：F-111F/F-105D B28 出战被 entitlement 表拒绝；已补齐 `weapon-entitlements.json` 并写入/重启生效。
- 16:53 补：核战同机复活仍弹备用载具窗口；`backups.nut requiresSpare()` 排除核战，GUI 1.0.2 已装；重启生效。


## 核弹/武器挂载工具（2026-12-15 17:40）

- `nuclear-loadout-tool/`：便携 Tkinter + PyInstaller 工具；支持任意现有武器、多挂点组合、克隆生成新数据变体（如 B28→300kt）。
- 运行：`nuclear-loadout-tool/dist/NuclearLoadoutTool/NuclearLoadoutTool.exe`；说明：`nuclear-loadout-tool/README.md`。
- 生成 ACES/GUI/entitlement 补丁与备份/安装/回滚；安装需游戏退出；测试时游戏运行中，安装被拦截，未改动游戏。
- 当前 GUI/ACES/entitlement 仍为 `6a219089...` / `1e9c17c0...` / `03949bbe...`。


## 核弹/武器挂载工具 v1.1.0（2026-12-15 18:10）

- 全武器：8 类约 2600 个现有挂载式武器；多挂点；变体；极端组合（P-47D 挂 AIM-9L：trigger 取模板，节点/发射器借用 donor）；高级 trigger/emitter/ShowNodes/bullets/external/separate/machLimit 覆盖。
- SQLite 缓存：机型/武器/槽位/模板；预建模板缓存；ACES/GUI 变化自动失效；dist 已附带预热缓存。
- 真实安装/回滚验证：P-47D AIM-9L+B28 安装后回滚，GUI/ACES/entitlement 哈希完全恢复。
- 运行：`nuclear-loadout-tool/dist/NuclearLoadoutTool/NuclearLoadoutTool.exe`；独立包 `dist/NuclearLoadoutTool-1.1.0.zip`；说明 `nuclear-loadout-tool/README.md`。
- 待实机验证：极端挂载的发射/投放行为。


## 核弹/武器挂载工具 v1.2.0（2026-12-15 19:05）

- 界面拆分：开始/使用说明、① 武器挂载库、② 挂载方案；默认显示操作指引。
- 武器挂载可绑定多机型/多槽位，保存到 `library/weapons`；仅部署自定义挂载；挂载方案可保存/加载并选用本地武器。
- F-15EX 新文本 BLK 格式支持；GBU-53 自定义/标准挂载生成与安装回滚验证。
- 回滚修复：包含 client-build.json/base-aces/mod-runtime，修复后续安装 WOP 校验失败。
- 运行：`nuclear-loadout-tool/dist/NuclearLoadoutTool/NuclearLoadoutTool.exe`；便携包 `dist/NuclearLoadoutTool-1.2.0.zip`。
- 待实机：编辑挂载显示、F-15EX 新格式表现、极端挂载发射。

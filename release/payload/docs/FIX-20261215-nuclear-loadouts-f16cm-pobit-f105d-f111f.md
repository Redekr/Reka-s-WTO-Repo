# 2026-12-15 核弹挂载：F-16CM / F-16CM PoBIT（B61）+ F-105D / F-111F（B28）

## 需求

- F-16CM、F-16CM PoBIT：B61 三种当量 5kt / 30kt / 400kt；
- F-105D、F-111F：B28 1.45Mt（1450kt）；
- 独立补丁或并入 F-16 补丁；本次做成**独立补丁**，保留已有 F-16A B61 补丁。

## 机型 ID

| 机型 | 内部 ID | 挂点 |
|---|---|---|
| F-16CM (Block 50) | `f_16c_block_50` | slot 5（机腹中线） |
| F-16CM PoBIT (Block 52 AESA) | `f_16c_block_52_aesa` | slot 5（机腹中线） |
| F-105D | `f-105d` | slot 3（机腹中线） |
| F-111F | `f_111f` | slot 3（内侧翼下） |

## 实现

### ACES 补丁 `nuclear-loadouts-f16cm-f105d-f111f-aces-1.0.0`

- F-16CM / PoBIT：
  - slot 5 新增 `b61_5kt`、`b61_30kt`、`b61_400kt` 三个 WeaponPreset；
  - 复用现有 `us_b61_5kt/30kt/400kt` 弹体（400kt 由 F-16A B61 补丁提供）；
  - 使用 `pylon_gpu_5a` / `bomb_2000lb_001`（F-16C 模型自有节点）；
  - `weapon_presets` 新增 6 个标准挂载行：
    `f_16c_block_50_b61_{5,30,400}kt_nt`、`f_16c_block_52_aesa_b61_{5,30,400}kt_nt`。
- F-105D / F-111F：
  - slot 3 新增 `b28` WeaponPreset，复用现成
    `gamedata/weapons/bombguns/us_b28.blk`（`us_b28fi_y5_1_45mt_nuclear_bomb`，yield 1450）；
  - F-105D 用 `pylon_centr` / `pylon_centr_b_m118`；
  - F-111F 用 `pylon_pivot2_lapa`+`pylon_pivot2` / `pylon_bru_3a_4`；
  - `weapon_presets` 新增 `f_105d_b28_nt`、`f_111f_b28_nt`。
- 四机均确认已有 `haveCCIPForBombs` / `haveCCRPForBombs`（缺失则补上）。
- 未新增飞机/未改隐藏 killstreak/nt_ 单位，不覆盖 F-16A B61 补丁。

### GUI 补丁 `nuclear-loadouts-f16cm-f105d-f111f-gui-1.0.0`

- `blkgetters.nut` 新增 `addNuclearLoadouts4(blk)`，在 `get_wpcost_blk` overlay 时：
  - 为 F-16CM/PoBIT 注入 B61 组件（5/30/400kt）与 6 个标准行；400kt 组件
    `totalNuclearYield=400`、`weaponDamage=16000000`；
  - 为 F-105D/F-111F 注入 `bombguns_us_b28` 组件与 B28 标准行
    （`totalNuclearYield=1450`、`weaponDamage=58000000`、`totalBombRocketMass=1053`）；
  - 添加 custom_presets：F-16CM/PoBIT slot 5 的 `b61_5kt/30kt/400kt`；
    F-105D/F-111F slot 3 的 `b28`，让“编辑挂载”里能看到/选择；
  - 组件去掉 `reqModification`，不要求额外解锁。
- `weaponryvisual.nut` 显示 `B61 5kt`、`B61 30kt`、`B61 400kt`、`B28 1.45Mt`。
- 同一个 GUI 补丁还包含本次空战 AI 第 3 条命与玩家同机复活的
  `battle.nut` / `slotbarwidget.nut` 修改（见
  `nuclear-escalation-mode/FIX-20261215-ai-third-life-and-player-respawn.md`）。

## 1.0.1 紧急修复（2026-12-15 16:22）

- 1.0.0 的 B28 标准行在 `sum_weapons` 里对 `bombguns_us_b61_5kt` 使用了
  `sum.removeBlock(...)`；`sum_weapons` 条目是 DataBlock 参数而不是子块，因此没有删掉
  B61 键，而 F-105D/F-111F 只加了 B28 组件、没有 B61 组件。
- 游戏加载 `f-105d` 的 B28 挂载时在 `initUnitWeapons.nut:178 addReqParamsByContainers`
  抛 Squirrel 异常：`the index 'bombguns_us_b61_5kt' (type='string') does not exist`，
  导致商店/科技树空军列表中断（截图里空军页显示成地面载具）。不是存档损坏。
- 修复：全部改为 `removeParam`；同时修复 F-16A 400kt 行的同类残留问题。
- 旧 GUI 1.0.0 已从 WOP 启用列表移除并标记 BROKEN；当前安装 GUI 1.0.1。
- 启动后应不再出现该 Squirrel 异常，科技树空军页恢复。

## 当量与阶段

- B61 5kt：阶段 1 可用（≤10kt）；
- B61 30kt：阶段 2 可用（≤100kt）；
- B61 400kt、B28 1450kt：阶段 3 可用（B28 超过 100kt；与 B-52H 一致）。
- 标准挂载行只带核弹（不捆绑 AIM-9/副油箱），需要自卫武器可在“编辑挂载”里自行加。

## 补丁与安装状态（2026-12-15 16:00）

- 目录：`base-fixes/20261215-165231-nuclear-loadouts-f16cm-f105d-f111f/`
  - ACES：`nuclear-loadouts-f16cm-f105d-f111f-aces-1.0.0.woppatch`
    - SHA256 `a2f2af84eed024fbc64b34ec1586dac5bb4cdbbcad9147c0f3c7bc0fc1100397`
    - 基线 ACES `c8bb804a...`；目标 ACES `1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
  - GUI：`nuclear-loadouts-f16cm-f105d-f111f-gui-1.0.2.woppatch`
    - SHA256 `a7e5f127e06ebeed1ea8027cc4566c3684f51592b03c54ac65e859ea16fd0066`
    - 基线 GUI `f32a1186...`；目标 GUI `df9c1d90346b83bf9baf1b0812f77286dc7155a3910bd3ec6dada45d232856a5`
- 已安装；WOP 当前顺序：
  - ACES：F-16A B61 1.0.1 → 本 ACES 1.0.0
  - GUI：images → infantry → A6 → nuclear 1.0.2 → F16A 1.0.4 → respawn → AI respawn →
    本 GUI 1.0.2
- 当前 ACES `1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`；
  当前 GUI `6a2190895d60c40652fc7285970b689c97bf7be8431f97f2b1219f56de4dd08d`
  （WOP 重打包，4 个改动脚本逐字节核对一致）。
- 备份：`nuclear-escalation-mode/backups/20261215-155838-before-loadouts-ai3-install/`、`20261215-162255-before-gui-101-hotfix/`。
- 游戏当前未运行；启动生效。

## 待实机验证

1. 核战/自定义空战加载无黑屏、无 Squirrel 报错（`blkgetters.nut` 新函数）。
2. F-16CM/PoBIT 的 B61 5/30/400kt 在标准挂载与编辑挂载中出现，阶段 3 可挂 400kt。
3. F-105D/F-111F 的 B28 1.45Mt 出现，阶段 3 可挂；投掷后触发对应当量核爆。
4. 后端不拒绝上述挂载（`_validate_player_loadout` / 阶段权重检查）。
5. F-16A 原 B61 补丁及 nt_ 借用机仍正常。


## 16:44 修复：F-111F/F-105D 出战报「无效的载具挂载预设 / 无效的自定义挂载位置」

- 现象：F-111F 挂 B28 出战报 `无法出战：无效的自定义挂载位置。` / `无法出战：无效的载具挂载预设。`
- 原因：报错来自后端 `backend/weapon_entitlements.py`；新挂载只写入了 ACES/GUI，
  `data/weapon-entitlements.json` 的校验表缺少新条目：
  - 四机标准行不在 `units[unit].presets`；
  - F-16A/CM/PoBIT 的 B61 自定义 slot 5 与 F-105D/F-111F 的 B28 slot 3 不在 `units[unit].slots`。
- 修复：在 entitlements 中补齐：
  - F-16A ADF/意大利/MLU：slot 5 `b61_5kt/30kt/400kt`（修既有 F-16A 自定义 B61）；
  - F-16CM / PoBIT：`presets` 六个 B61 标准行 + slot 5 三种 B61；
  - F-105D / F-111F：`presets` 的 `f_105d_b28_nt` / `f_111f_b28_nt` + slot 3 `b28`。
- 已用 `weapon_entitlements.validate()` 对标准/自定义挂载逐项测试通过；
  新版 `weapon-entitlements.json` SHA256：`03949bbebb9f3af9d627fdec4b659dc50bbcc2710d55783e63b709719e07cb1d`。
- 已写入游戏 `data/weapon-entitlements.json`（备份 `backups/20261215-164553-before-entitlement-fix/`）。当前运行中的游戏进程仍使用启动时加载的旧表，需完全退出并重启后生效；重启后 F-111F/F-105D B28、F-16CM/PoBIT B61（标准/自定义）即可出战。


## 16:53 修复：核战同机复活仍弹「备用载具」窗口

- 16:40 日志：玩家 F-15EX 阵亡后，复活界面加载 `RespawnSpareWnd`，要求备用载具。
- 原因：`scripts/offline/backups.nut` 的 `requiresSpare()` 只排除 `customRoom`，未排除
  `nuclearEscalation`；`respawn.nut:3073` 只要 `requiresSpare` 为真就打开备用窗口。
  `eligible()` 虽已排除 `offline_aviation_realistic`，但该入口未检查 `eligible`。
- 修复：`requiresSpare()` 增加 `&& !(active?.modeRules.nuclearEscalation ?? false)`；
  GUI 1.0.2。核战不再弹备用载具窗口，同机可无限复活；自定义房间原本已排除，行为不变。
- 当前 GUI `6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`；
  GUI 补丁 1.0.2 SHA `a7e5f127e06ebeed1ea8027cc4566c3684f51592b03c54ac65e859ea16fd0066`。
- 该修复需重启游戏；与 entitlement 修复一起生效。

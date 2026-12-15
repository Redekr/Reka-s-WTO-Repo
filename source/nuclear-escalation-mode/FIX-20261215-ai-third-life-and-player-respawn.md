# 2026-12-15 空战 AI 第 3 条命 / 自定义空战 AI 无限补位 / 玩家重复使用同一架飞机

## 现象

1. 标准核战与自定义历史空战里，AI 阵亡两次后不再出现（计分板最多 2 次阵亡）。
2. 玩家也不能用同一架飞机复活两次；换另一架则可以。

## 日志证据（标准核战 15:22 局）

- `AI next life request`：life=0 共 27 次，life=1 共 15 次；
- `AI maxRespawns actor=... life=2 value=-2` 正常发出；
- 但 `AI life2 plan ... live=false` 共 63 次，全部没有活着的第 3 条命 actor；
- 第 2 条命替换有完整的 `changeUnitAsyncImpl → create_unit_entity → added named actor`；
- 第 3 条命替换只到 `native AI replacement loading`，**没有 `changeUnitAsyncImpl`**，
  说明原生 `changeUnit` 动作被引擎忽略，而不是后端或 `onDeath` 未触发。

## AI 第 3 条命根因

- 原生 AI actor 的 `changeUnit` 替换次数受**任务级 `maxRespawns`** 控制。自定义房间会
  把 `mission_settings.mission.maxRespawns` 设为房间值（无限时为 -2）；普通核战 TDM
  包装器没有这个字段，默认是有限次数，所以第 3 条命被拒。
- 空战历史 AI 的 `lineup` 只有 1 架，且 `npc_candidates` 对空战历史为空；自定义房间
  若房间重生次数有限，后端 `bots.py` 也会在 `next_life >= maxLives` 或
  `maxRespawns == -1` 时让 AI `departed`。
- 旧日志里“AI 活到 3~6 条命”实际来自**步兵模式**的 AI 飞机和**街机**空战，不是
  自定义历史空战；之前据此判断自定义空战可以第 3 条命是错的。

## 修改

### 1. 原生任务级 `maxRespawns=-2`

- 三个核战包装器 `data/missions/nuclear_escalation_*.blk` 的
  `mission_settings.mission` 加入 `"maxRespawns":i = -2`；
  `build_wrappers.py` 同步更新，后续重建不会丢。
- GUI `battle.nut`：核战模式，以及 `customSettings && group=="aviation"` 的自定义空战，
  在 `startNativeMission` 前强制 `mission.maxRespawns = -2`。
  - 玩家自定义房间的重生次数仍由 WOP `combat.canSpawn` / 后端 `modes.can_spawn`
    按 `customSettings.maxRespawns` 校验，不会因为原生字段放宽而破坏房间规则。

### 2. 后端自定义空战 AI 无限补位

`backend/bots.py` `_advance_actor()`：

- `custom_air_unlimited = custom is not None and mode.get('group') == 'aviation'`；
- 自定义空战 AI 的 `limit` 置 0，`choices` 为空时即使房间 `maxRespawns == -1`
  也允许复用自身 lineup；
- 核战原有“无限复用 lineup、跳过 NPC 后备消耗”逻辑保留；
- 非空战/普通空战历史行为不变。

### 3. 玩家同机重复复活

- GUI `scripts/slotbar/slotbarwidget.nut`：离线复活界面中
  `data.isSelectable` 原本为 `data.isSelectable && offlineCombat.canSpawn(...)`；
  原生“已使用乘员”会先把 `isSelectable` 置 false，导致同一架飞机永远不可选。
  现改为直接使用 `offlineCombat.canSpawn(...)` 作为离线复活界面的唯一选择依据。
- 任务级 `maxRespawns=-2` 同时解除原生的玩家重生次数限制。
- 后端 `_begin_life()` 已对核战（`is_nuclear_escalation`）和
  `active.customRoom` 排除同机 `needs_backup` 检查；玩家自定义房间总重生次数仍由
  `customSettings.maxRespawns` 控制。

## 补丁与安装状态（2026-12-15 16:00）

- 本次 GUI 改动并入新独立补丁：
  `nuke-thunder-planes/base-fixes/20261215-165231-nuclear-loadouts-f16cm-f105d-f111f/nuclear-loadouts-f16cm-f105d-f111f-gui-1.0.2.woppatch`
  - SHA256 `a7e5f127e06ebeed1ea8027cc4566c3684f51592b03c54ac65e859ea16fd0066`
  - 基线 GUI `f32a1186...`；目标 `df9c1d90346b83bf9baf1b0812f77286dc7155a3910bd3ec6dada45d232856a5`
  - 修改 `battle.nut`、`slotbarwidget.nut`、`blkgetters.nut`、`weaponryvisual.nut`
    （同时含四机核弹挂载）。独立 AI 命数补丁 `air-ai-unlimited-lives-gui` 未启用，
    由本补丁覆盖。
- 三个包装器已安装：
  - Kamchatka `71730f84154991e801171e4f8bd405f06ca09448da921f1cb1809e0d7ff6d67a`
  - South Eastern City `28fe85a94b2d7ae6c8b576b41bc7d4441f51d948ce2cb295389b68262ddf17f2`
  - Archipelago `82a8ca5cff09940405998ba8c20910e9597e1b0b3f616e31b67a7082a60c196d`
- 当前 GUI `6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`
  （WOP 重打包 hash 与补丁目标不同；已核对 4 个改动脚本逐字节一致）。
- 后端 `backend/bots.py` 已改；备份 `backups/20261215-154311-before-ai-third-life/`。
- 安装前备份：`backups/20261215-155838-before-loadouts-ai3-install/`；GUI 1.0.1 热修前备份：`20261215-162255-before-gui-101-hotfix/`；GUI 1.0.2 前：`20261215-165331-before-gui-102-spare/`。
- GUI 1.0.2 追加：`backups.nut requiresSpare()` 排除核战，修复同机复活的备用载具窗口。
- 游戏当前未运行；启动生效。

## 待实机验证

1. 核战：AI 第 3 次阵亡后约 8 秒补位（`AI next life request life=2` →
   `AI maxRespawns ... life=3` → `changeUnitAsyncImpl`）；可继续多次。
2. 自定义历史空战：AI 可反复补位，即使房间重生次数有限；玩家自己的重生次数仍按
   房间设置。
3. 核战/自定义空战：玩家同一架飞机死亡后可再次选择并部署。
4. 空战历史 AI 普通模式仍保持原有单命/有限逻辑。

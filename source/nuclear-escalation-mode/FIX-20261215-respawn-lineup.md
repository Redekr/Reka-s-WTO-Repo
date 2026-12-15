# 2026-12-15 核战冲突：玩家/AI 无限复活 + 全队列空中载具

## 需求

1. 核战冲突模式应允许玩家和 AI 复活；
2. 玩家应能**不限次数地使用出击队列里的所有空中载具**（不只是最初选择的那一架）。

## 在线版机制（查证）

- 2026-04 的 `[Event] Nuclear Thunder!`（本地 TDM 内容就是这一版：B-52H/Tu-95M、
  阶段 1/2/3 当量上限、32 个玩家位）明确写的是
  **“All without a limit on the number of respawns!”**（不限复活次数），
  阶段 3 才开放 B-52H / Tu-95M：
  [warthunder.com/en/news/9983-event-nuclear-thunder-en](https://warthunder.com/en/news/9983-event-nuclear-thunder-en)
- 后续 `Nuclear Escalation` 重做版仍是 **“all with unlimited respawns”**，并明确是
  **lineup-based**：玩家可在自己的出击队列里切换飞机，不能立刻回同一机场，
  但可以立刻换另一架飞机/另一个机场：
  [Nuclear Escalation Returns!](https://warthunder.com/en/news/10115-event-nuclear-escalation-returns-en)、
  [New Run of Nuclear Escalation!](https://warthunder.com/en/news/10139-event-en)

结论：这次按本地 TDM 对应的旧版规则实现 **不限次数复活**；玩家可以在当前国家的
全部空中乘员组（lineup）中任意选择、反复使用。新版“同一机场锁定、换机场立刻走”
是后来的在线版规则（本地 TDM 里保留有 `afterRespawnDelaySec=480` 字段，但 WOP 离线
部署流程不实现原生机场锁定）；按你“不限次数使用所有队列载具”的要求，离线不启用
机场锁定/全局等待。

## 原实现为什么不能复活

1. **后端** `backend/modes.py`：
   - `make_match()` 对 `offline_aviation_realistic` 写死了 `lineup = [selected]`；
   - `modes.can_spawn()` 对 `offline_aviation_realistic` 写死了
     `return not lives and unit == mode['unit']` → 死过一次后 `lives` 非空就永远拒绝。
2. **前端** `scripts/offline/combat.nut`（WOP GUI）：
   - `canSpawn()` 在 `offline_aviation_realistic` 分支写死了
     `usedUnits.len() == 0 && name == rules.unit`；
   - 前面的通用分支还会因为 `usedUnits.contains(name)` 直接 `return false`。
   所以即使后端放行，WOP 的复活界面也不会允许再次出击。

## 修改

### 后端 `backend/modes.py`

- `nuclearEscalation` 提前计算；核战时**不再把 lineup 收缩为单机**：
  ```python
  nuclear_escalation = (mode_id == 'offline_aviation_realistic'
                        and bool(profile.get('options', {}).get('nuclearEscalation', False)))
  if mode_id == 'offline_aviation_realistic' and not nuclear_escalation:
      lineup = [selected]
  ```
  `lineup` 原本就是当前国家、当前 `aviation` 乘员组里所有已拥有且在 catalog 中的
  飞机，因此现在核战的 `modeRules.lineup` 是该国全部空中乘员组。
- 核战时 `mode['maxLives'] = 0`：AI 后备/重生、`bots.py` 的 `next_life` 判断都按
  “不限命”处理（WOP AI 替换继续用现有 `AI replacement` 流程）。
- `can_spawn()` 核战分支改为：只要 `unit in mode['lineup']` 就允许（不再限制
  `unit == mode['unit']`，也不再要求 `not lives`）；普通空战历史仍保持
  `not lives and unit == mode['unit']`。
- 备份：`backups/20261215-143017-before-respawn/`（旧 `modes.py`、`service.py`）。

### 前端 `scripts/offline/combat.nut`（GUI 增量补丁）

在校验完 infantry / great_war 之后、`spawnPoints` / 通用 `usedUnits` 限制之前加：

```squirrel
if (rules?.nuclearEscalation ?? false) {
  // Online Nuclear Escalation is lineup-based and allows unlimited respawns.
  // Offline imports the legacy TDM event (unlimited respawns, B-52H/Tu-95M
  // stages). Let the player use every aircraft in the current air lineup,
  // any number of times: bypass usedUnits, backups and the air-RB one-life
  // branch below.
  if (!isActive() || !rules.lineup.contains(name))
    return false
  return true
}
```

- 这解决了 `usedUnits` 通用分支会先拒绝重复使用同一架飞机的问题；
- `respawn.nut` 的离线复活界面、`battle.nut` 的 `canSpawnNow` 都调用
  `offlineCombat.canSpawn()`，因此自动生效；`readyMask()` / 乘员选择也会放行队列中
  全部飞机；
- 普通空战历史（非核战）行为不变。

### AI

- 后端 `maxLives=0` → `bots.py` 的 AI 下一命/替换判断不再受 1 命限制；
- 本地 TDM 原生 AI 地面单位/导弹阵地继续走原版触发器重生；
- 本次日志里 WOP 的 `WTOFFLINE AI replacement ready` 已能看到 AI 替换流程正常。

## 补丁与安装

- 新增 GUI 增量补丁：
  - `base-fixes/20261215-145314-nuclear-escalation-respawn-gui/nuclear-escalation-respawn-gui-1.0.0.woppatch`
  - 补丁 SHA256：`414a02a4adc6a50ba34c14fdbc48f174f5d1ec3d8c437b29a238cdff202fcbed`
  - 基线（当前已装 nuclear 1.0.2 的 GUI）：`cf0badc82d704fa919970c32024a0efc32428ad3c39e7108c2a2739e4ed38f5e`
  - 目标：`92f5b2da07aadb38e4289362acd16e8d2cc02fab90bb23aa357435e42261602a`
  - 改 `scripts/offline/combat.nut`、`scripts/offline/profile.nut`、`scripts/offline/modifications.nut`。
- 后端直接改 `backend/modes.py`；重启游戏/后端后生效。
- 应用顺序：在现有 `nuclear-escalation-offline` 1.0.2 之后启用这个 GUI 增量补丁。
- **写入时游戏正在运行，尚未同步**；等游戏关闭后再 `enable` + `sync --archive gui --install`。

## 静态验证

- `py_compile backend/modes.py` 通过。
- 用真实 `data/unit-catalog.json` + 测试 profile 调 `modes.make_match()`：
  - 非核战：lineup `['f_16a_block_15_adf']`，maxLives=1，有 1 条 life 后 can_spawn=false；
  - 核战：lineup 展开为 `['f_16a_block_15_adf','f_111a','b_52h']`，maxLives=0，
    三架飞机在已有 life 时 can_spawn 全部 true。
- GUI 括号平衡、WOP `verify`/dry-run 通过（operations=3）。
- 待实机验证：
  - 核战里死亡后，WOP 复活界面可选择同一架/其他队列飞机并再次部署；
  - AI 无限替换；
  - 普通空战历史仍保持一命单机；
  - 不触发 64 人（bots=63）原生崩溃——试时请用 ≤31 bots。

## 相关文件

- `backend/modes.py`
- `scripts/offline/combat.nut`（stage：`stage/gui/scripts/offline/combat.nut`）
- `build_respawn_patch.py`
- `FIX-20261215-64-actor-air-crash.md`（与本问题独立的 64 人崩溃）


## 临时 WOP 状态 dry-run（2026-12-15 14:39）

使用备份状态临时把 ACES 换到 F-16A 1.0.1、GUI 换到 F-16A 1.0.4 并追加 respawn
增量补丁，然后执行 `sync --dry-run`：

- ACES：`ok=true`，applied `f16a-b61-loadouts-aces` 1.0.1；
- GUI：`ok=true`，applied 顺序为 images → infantry → A6 → nuclear 1.0.2 →
  F-16A 1.0.4 → respawn 1.0.0；
- 验证后已把 `patches.json` 恢复为当前已装状态，未改客户端。


## 最终安装状态（2026-12-15 14:55）

- 已安装：`nuclear-escalation-respawn-gui-1.0.0`（最终构建目录
  `base-fixes/20261215-145314-nuclear-escalation-respawn-gui/`，SHA256
  `414a02a4adc6a50ba34c14fdbc48f174f5d1ec3d8c437b29a238cdff202fcbed`）。
- 同时包含 nt_ 活动借用机：`profile.getCrews` 临时 crew 行、
  `combat.getCrewUnits` 返回完整 lineup、`modifications` 放行借用机挂载。
- 后端 `service._begin_life` 的 `needs_backup` 已排除核战，修复同一架飞机
  第二次使用时被 WOP 空战后备逻辑拒绝的问题。
- 当前 GUI `11685afa3ddb57d1918fc271c49afb6eab5904440158d23bd5f90b6f8aa938ce`；client ACES `c8bb804a54d2e5d935583d9ed7328a78b0255f06ee8c3b81c25de0e5e1b1988a`。备份见
  `backups/20261215-145351-before-round2-install/`。
- 早先 `143552`、`145203` 两个 respawn 中间构建已废弃，未启用。

# 目标指示与原生锁定（`unitSetIndication` / `unitSetProperties`）

本文记录海战 EC 测试中确认的“目标 HUD 标记”和“原生 Lock Target 目标选择”行为，以及用到的 daScript mission action、客户端查询函数和诊断坑点。

> 验证范围：本文的运行时行为在 **OpenWT 1.0.1 / War Thunder 2.63.0.32** 的离线海战 EC 测试中观察；任务字段和内置函数名同时对照了同版本的 `client/game.vromfs.bin`、`client/mis.vromfs.bin` 与客户端脚本。本 wiki 的自动提取快照仍是 **WOP 0.9.6 / 2.63.0.9**。这些字段可能随版本变化，移植前先确认目标构建中的字段、任务数据与 daScript 编译日志。

## 结论摘要

- `unitSetIndication` 只增加 HUD/地图目标标记，**不会**把目标加入舰艇的原生目标选择列表。
- 组合设置 `unitSetProperties` 的 `forceVisibleOnMap=true` 和 `forceLockTarget=true` 后，测试构建中的岸防炮、坦克/自行火炮才进入原生 `setNewTarget` 目标选择；只加 HUD 标记时，港口碉堡和车队没有进入。
- 同组 clone 可能完全重叠。只标记离点击点最近的一个 clone 时，游戏实际选中的可能是同组另一个 clone；应按 `missionName` 的 `_clone_*` 前缀标记整个同组。
- 机场防空单位（`exp_aaa`、`exp_SPAA`）在只加 HUD 标记时也可能被目标选择器选中，不能拿它们作为“普通地面目标已经可锁定”的证据。验证时应使用岸防炮/工事（`exp_fortification`）和坦克/车辆（`exp_tank`），不要只用机场防空。
- daScript 中需要 `require Mission` 才能调用 `call_mission_action`。测试构建的诊断探针在 Squirrel 全局和已加载模块中没有找到可直接调用的 `call_mission_action` 入口。
- `fcsState.IsTargetSelected` 对地面目标选择可能保持 `false`；应结合原生目标选择日志和游戏目标框判断，不要只看 FCS 状态。

## 1. daScript mission action

### 1.1 `call_mission_action`

签名（测试构建）：

```text
call_mission_action(actionName: string, data: DataBlock)
```

它是 daScript 的引擎入口，按动作名执行 mission action。**文件顶部必须有 `require Mission`**。

```das
require Mission
require DagorDataBlock

def mark_target(actorName : string)
  using() <| $(var blk : DataBlock)
    add(blk, "target", actorName)
    add(blk, "set", true)
    call_mission_action("unitSetIndication", blk)
```

注意事项：

- 缺少 `require Mission` 时，调用本身会编译失败：

  ```text
  error[30341]: no matching functions or generics: call_mission_action(string const, DagorDataBlock::DataBlock -const)
  ```

  这时应先查 `client/.game_logs/*.clog` 的 `failed to compile` 和 `error[...]`，不要先怀疑目标逻辑。
- 测试构建中，Squirrel 侧扫描全局函数和已加载模块未找到 `call_mission_action`（诊断探针记录为 `missionAction=missing`）；运行时 mission action 调用应放在 daScript 里。不要把该扫描结果当成所有未来版本的绝对保证。
- Squirrel 的 `missionbuilder.nut` 使用 DataBlock 构造 mission action 数据，属于“写任务数据”；它与运行时 daScript 的 `call_mission_action` 入口不是同一层。

### 1.2 `unitSetIndication`

用途：给 actor 增加或移除 HUD/地图目标标记。测试中可用的 DataBlock 字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `target` | string | 目标 actor 的 `unit__missionName`，不是 EID/UID。 |
| `set` | bool | `true` 设置，`false` 清除。 |
| `ignoreLineOfSight` | bool | 标记的可见性处理；设为 `true` 时测试中可在无直接视线时显示标记。 |
| `indicatorNotVisibleOpacity` | float | 目标不可见时的图标不透明度；测试中 0.5 和 1.0 均能显示。 |
| `expireDuration` | float | 标记到期时间，单位为秒；测试中使用 1.5–120 秒。 |
| `blinksCount` | int | 闪烁次数；测试中使用 0。 |

```das
using() <| $(var blk : DataBlock)
  add(blk, "target", actorName)
  add(blk, "set", true)
  add(blk, "ignoreLineOfSight", true)
  add(blk, "indicatorNotVisibleOpacity", 0.5)
  add(blk, "expireDuration", 120.0)
  add(blk, "blinksCount", 0)
  call_mission_action("unitSetIndication", blk)
```

仓库/引擎里的使用示例：

- `game/es/offline_air_spotting.das`：由飞机取得的目标刷新 HUD 标记，`expireDuration` 为 1.5 秒、`indicatorNotVisibleOpacity` 为 1.0。
- `game/es/unit_spawn_and_route.das`：AI 侦察标记使用相同动作，带 30/45 秒时效。
- `source/nuclear-escalation-mode/src/missionbuilder.nut`：在 Squirrel 任务数据中给 AI 添加 `unitSetIndication`，`set=false` 用于隐藏小目标指示。

**重要限制**：在测试中，`unitSetIndication` 的 `ignoreLineOfSight=true` 只带来标记显示，不足以让港口碉堡/车队进入原生目标选择列表；同一构建里机场高炮/SPAA 却能被选中。不要把它当作目标可锁定性的保证。

### 1.3 `unitSetProperties` 的目标标志

用途示例：

```das
using() <| $(var props : DataBlock)
  add(props, "object", actorName)
  add(props, "forceVisibleOnMap", true)
  add(props, "forceLockTarget", true)
  call_mission_action("unitSetProperties", props)
```

和 `unitSetIndication` 不同，`unitSetProperties` 用 **`object`** 指定目标。测试构建中与地面目标锁定相关的已见字段：

| 字段 | 类型 | 来源与观察 |
|---|---|---|
| `object` | string | 目标 actor 的 `unit__missionName`。 |
| `forceVisibleOnMap` | bool | 游戏训练任务的 `target_air01` / `target_tank01` 以及坦克足球的 `ball` 使用。测试中与 `forceLockTarget` 一起设置后，港口碉堡和坦克进入了原生 `setNewTarget`。 |
| `forceLockTarget` | bool | 训练任务在应可锁定的目标上设为 `true`，存在从 `false` 切到 `true` 的用法。与 `forceVisibleOnMap` 的组合在测试中生效；没有单独隔离这两个字段。 |
| `detectableFromCameraPos` | bool | PvE 车队任务（如 `africa_desert_convoy_pvet.blk`）的坦克小队使用。其具体对 HUD/目标选择的影响在本文写作时尚未单独验证。 |
| `calmDetection` | bool | 训练任务用来让训练靶保持平静；锁定验证中不是必需字段，不要在普通战斗单位上随意设置。 |
| `checkVisibilityTarget` | bool | 原版任务可见性/目标相关用法；不同任务有 0/1 两种取值，具体与玩家 Lock Target 的关系尚未隔离验证。 |
| `targetAir` / `targetGnd` | bool | 原版任务/AI 的武器目标类别设置，不等同于玩家 Lock Target 的“可锁定”。 |

原版任务中可见的引用（解包后的 `mis.vromfs.bin` 成员）：

- `gamedata/missions/training/modifications/aircraft_aam_arh.blk`：`target_air01` 设置 `forceVisibleOnMap`、`forceLockTarget`、`calmDetection`。
- `gamedata/missions/training/modifications/aircraft_atgm_ir_tft.blk`：`target_tank01` 有 `forceLockTarget` 从 0 到 1 的用法。
- `gamedata/missions/cta/events/tanks/football/template_tank_football.blk`：`ball` 设置 `forceVisibleOnMap`、`forceLockTarget`。
- `gamedata/missions/singlemissions/tutorial/tutorial_tank_action_arcade.blk`：`@player` 的 `forceLockTarget` 开关。
- `gamedata/missions/pve_missions/africa_desert_convoy_pvet.blk`：`ai_stage1_tank_sq` 等坦克小队设置 `detectableFromCameraPos`。

这些字段是 DataBlock 参数，不经过 daScript 编译期字段校验；拼错时不要指望编译报错。

不要把引擎二进制里的 `playerLockTarget` 字符串当作已经可直接调用的 DAS 函数。测试构建中，能查到的直接相关入口是 `call_mission_action("unitSetProperties", ...)`，而 `forceLockTarget` 是其中的目标字段。

### 1.4 `get_selectedTarget`

daScript binding，读取某个单位当前由引擎选择的目标。游戏脚本封装见 `gamecommon/utils/utils_common.das` 的 `get_unit_target`：

```das
def get_unit_target(unit : Unit?) : Unit?
  if unit == null
    return null
  var target = get_selectedTarget(unit)
  if target != null && target.isAlive && unit.weap != null
    return target
  return null
```

用途：

- 在 daScript 里读取玩家/AI 当前选择的目标，做日志或调试；
- 不要假设存在同名 setter；测试构建中未找到直接绑定到 DAS 的 `playerLockTarget`，而 `forceLockTarget` 是 `unitSetProperties` 字段；
- 雷达页面使用的 `switch_to_target` / `radar_switch_to_target` 是雷达目标切换路径，不等于通用的玩家锁定目标 API。

## 2. 原生目标选择与 HUD 标记的区别

### 2.1 只加 HUD 标记为什么仍可能锁不上

在只使用 `unitSetIndication` 的一轮测试中：

- HUD 可以显示标记，但多个 `port_05_bunker_*`、车队目标没有出现在原生 `setNewTarget` 日志中；
- 同一局里，机场 `us_90mm_m1`（`exp_aaa`）和 `us_m163_vulcan`（`exp_SPAA`）进入了 `setNewTarget`，至少有一个在自身被标记之前就被选中过；
- 测试操作中也表现为：只有部分原先就能被机场防空目标逻辑选中的单位可锁，港口工事/车队标记不行。

加入 `unitSetProperties` 的 `forceVisibleOnMap=true`、`forceLockTarget=true` 后，测试中 `port_01_bunker_01`、`port_01_bunker_03` 和 `us_at_m40`、`jp_st_a3` 地面车辆进入了 `setNewTarget`，测试中看到了目标框和火控解算。

因此：

- **HUD 标记**与**目标选择列表**是两个系统；
- 验证“地面目标是否可锁定”时，要选 `exp_fortification`、`exp_tank` 这类原先不可选的单位；
- 不要用机场高炮/SPAA 作为对照成功案例，它们本身就可能被原生目标选择器选中。

### 2.2 clone 组会重叠

测试中的 `lbt_battle_t2_art_01_clone_1..9`、`lbt_battle_t2_bunker_01_clone_*` 等单位共享相同或极近的坐标。仅按地图点击点取“最近的一个单位”时：

- 标记可能落在 `clone_2`、`clone_5` 或 `clone_6`；
- 原生 `setNewTarget` 却选择了 `clone_9`（uid 373）或 bunker 的 `clone_4`（uid 378）；
- 结果就是 HUD 上没有预期的标记，而目标选择器却能选中同组另一个成员。

若需要稳定标记，按 `missionName` 的 clone 组前缀处理：

```das
def mission_group_base(name : string) : string
  let separator = find(name, "_clone_")
  return separator >= 0 ? slice(name,0,separator) : name
```

对同组的每个存活敌方单位分别执行 `unitSetProperties` 和 `unitSetIndication`。这是针对本类任务命名约定的处理，不是所有命名都保证存在 `_clone_`。

### 2.3 多标记/多目标仍未完全解决

测试中多个 HUD 标记可以同时存在，但观察到“只有最新点击的目标可锁”。目前尚不能确定原因：

- 可能是 `forceLockTarget` 的状态只保留最新一个目标；
- 也可能是同组 clone 选择、当前瞄准方向或目标选择器的内部列表造成的。

所以不要在文档或脚本中假设“标记多少目标，就能同时独立锁定多少目标”。复现时需要分别测试旧标记和新标记，并记录 `setNewTarget`。

### 2.4 `fcsState` 与原生日志

`reactivegui/fcsstate.nut` 中的状态对象（测试构建）：

```text
IsTargetSelected        Watched(false)
IsTargetDataAvailable   Watched(false)
TargetType              Watched("")
TargetDistance          Watched(0.0)
TargetSpeed             Watched(0.0)
TargetLength            Watched(0.0)
TargetHeight            Watched(0.0)
```

读取时必须使用 `.get()`（测试构建中这些值是 `ScriptValueObservable` / Watched，而不是普通数字/字符串）：

```squirrel
let selected = fcsState.IsTargetSelected.get()
```

测试中：

- 对舰船/飞机的原生选中，`IsTargetSelected` 会变为 `true`；
- 对地面单位（如 `us_at_m40`、`jp_st_a3`）的原生选中，`IsTargetSelected` 仍可能保持 `false`，即使 `setNewTarget` 已有对应 uid，且测试中看到了目标框/火控解算；
- `TargetType` / `TargetDistance` 在这些测试中曾保持空/0，即使 `IsTargetDataAvailable` 为 `true`。

因此调试比较目标时应看：

1. 引擎日志中的 `setNewTarget targetId uid:<uid>`；
2. 该 uid 对应的实体/类型（用 `create_unit_entity` 或 `[UNIT ECS] begin unit creation` 日志映射）；
3. HUD/地图上的原生目标框；
4. 最后才是 `fcsState` 的字段。

## 3. 客户端函数与地图 API

### 3.1 `guiTacticalMap`

测试构建中核实过的用法：

| 函数 | 观察 |
|---|---|
| `getPlayerTargetPos()` | 返回 `Point2` 地图坐标；测试中即使没有设置 POI 也可能返回非 null 的当前目标位置。不要把它自动当作 POI 或点击位置。 |
| `isPointOfInterestSet()` | 只有通过真正的 POI 设置流程后才为 `true`。 |
| `isPointSettingMode()` | 表示当前是否处于设置 POI 的模式。 |
| `mapPosToWorldPos(pos)` | 把 `Point2` 地图坐标转换为 `Point3` 世界坐标；已用于把地图选点转换成目标点。 |
| `setPointSettingMode(bool)`、`resetPointOfInterest()` | 控制/清除 POI 状态。 |

在 2.63.0.32 的 OpenWT 海战 EC 测试里，普通地图左键被自定义战术 ping 消费，`isPointOfInterestSet()` 一直为 `false`；POI 模式则需要额外的 Target pointing 操作。若你的模式有自己的地图点击/战术 ping 逻辑，应监听那个事件，而不是假定左键就等于 POI。

### 3.2 位置函数参数

- `getPlayerWorldPos` / `getPlayerMapPos` 在测试构建中需要两个原生参数；无参调用会报参数数量错误。
- 不要根据函数名猜签名；先做零参/带参探测并检查 `client/.game_logs/*.clog` 的 Squirrel 错误。
- 与地图点击相关的坐标转换优先使用已经验证的 `getPlayerTargetPos` + `mapPosToWorldPos`，并记录返回类型。

### 3.3 Squirrel 侧的小坑

- 测试构建的 Squirrel 字符串没有 `.find()`；使用 `.indexof()`。
- 诊断模块可能在不同 Squirrel 环境加载多次。用共享根表标记阻止第二次加载，可能导致真正运行在任务环境的实例不再注册计时器；诊断探针曾因此只打印 `loaded` 而没有战斗采样。需要防重复时，先确认哪个实例/上下文真正运行时再设计守卫。
- 读取 `fcsState` / 其他 Watched 值时用 `.get()`，不要直接把对象拼进日志。

## 4. 验证清单

1. 先用 `client/.game_logs/*.clog` 检查 daScript 编译错误；mission action 文件尤其要确认 `require Mission`。
2. 用港口工事（`exp_fortification`）或地面车辆（`exp_tank`）测试锁定；不要只用机场 `exp_aaa` / `exp_SPAA`。
3. 记录 `setNewTarget targetId uid:<uid>`，并把 uid 映射回单位名称和 clone。
4. 如果要标记一个地图点附近的目标，按 clone 组或空间簇处理，不要只取最近的一个 clone。
5. 同时观察“HUD 标记”和“目标选择框”两个结果，不要把二者当成同一个状态。
6. 在 EC A/B 等会交换物理队伍的构建中，目标敌我判断使用当前控制单位的 `army`，不要硬编码 team 1。
7. 若单位筛选使用 `as_gm(unit) != null`，注意它在本测试中并未把陆地单位与水面单位完全隔离；需要陆地目标时加显式类名/组判断。

## 5. 仍未确认

- 多个已标记目标为何只有最新一个可被选中；`forceLockTarget` 状态是每目标、每 clone 组还是单槽位尚未确认。
- `detectableFromCameraPos`、`checkVisibilityTarget` 等字段对 HUD 坦克标记和玩家目标选择的独立效果。
- 水面舰艇 HUD 在无直接视线时如何显示/保留飞机 HUD 已生成的坦克标记；测试中观察到从水上飞机切回舰艇后标记短暂残留且可锁定，但机制尚未验证。
- `fcsState` 地面目标字段的准确语义和 `TargetType`/`TargetDistance` 为空的条件。

## 6. 参考位置（相对仓库/归档）

- 引擎/脚本：
  - `game/es/offline_air_spotting.das`
  - `game/es/unit_spawn_and_route.das`
  - `gamecommon/utils/utils_common.das`（`get_unit_target` / `get_selectedTarget`）
  - `reactivegui/fcsstate.nut`
  - `scripts/battle/tacticalmaplogic.nut`（POI 状态切换）
- 原版任务数据：
  - `gamedata/missions/training/modifications/aircraft_aam_arh.blk`
  - `gamedata/missions/training/modifications/aircraft_atgm_ir_tft.blk`
  - `gamedata/missions/cta/events/tanks/football/template_tank_football.blk`
  - `gamedata/missions/singlemissions/tutorial/tutorial_tank_action_arcade.blk`
  - `gamedata/missions/pve_missions/africa_desert_convoy_pvet.blk`
- 仓库内 WOP 任务构造示例：
  - `source/nuclear-escalation-mode/src/missionbuilder.nut`（`unitSetIndication` / `unitSetProperties`）

行号依赖具体 game 任务快照；本文只写文件路径，避免把 2.63.0.32 的行号套到 0.9.6 快照。

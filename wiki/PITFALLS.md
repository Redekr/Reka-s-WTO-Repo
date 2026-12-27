# WOP 已知坑点

本页只记录已经通过源码、编译器或实机日志确认的坑。查不到的内容先按 `wiki/SOURCES.md` 重新提取，不要凭印象补签名。

## 1. `is_in_area` 只接受 `(int, float2)`

当前 WOP 0.9.6 / 2.63.0.9 的构建中，编译器可用的重载是：

```text
Mission::is_in_area(arg0: int const, arg1: float2 const&) -> bool
```

`player.pos` 是 `float3`。正确做法是先用 `.xz` 取出水平坐标：

```das
let footprint = player.pos.xz
if !is_in_area(evt.areaId, footprint)
  return
```

错误写法：

```das
is_in_area(evt.areaId, player.pos)   // 传入 float3；0.3.0 日志中的 no matching (int&, float3&)
is_in_area(footprint, area)          // 传入 float3, string；0.3.1 日志中的 no matching (float3&, string&)
```

这个问题曾导致 `game/es/unit_spawn_and_route.das` 编译失败，进而让普通街机/海战开局无法生成玩家。修复记录见 [`game-api/is_in_area.md`](game-api/is_in_area.md)。

## 2. 先查 `def` 签名，不要查调用片段

`wtoffline_*` 函数大多是 daScript 事件处理函数。参数中的 `evt`、`act`、`var` 引用和 `float3`/`float2` 类型会直接影响编译。先运行：

```powershell
py -3 wiki/tools/query.py --exact wtoffline_ec_capture_control_es
```

或直接读 [`game-api/wtoffline-functions.md`](game-api/wtoffline-functions.md)。如果 wiki 和当前 game 归档的行号不一致，以本地 game 归档为准并重新生成。

## 3. WOP 函数有版本和补丁依赖

`wtoffline_*` 定义来自当前 game 归档，函数可能依赖某个控制器补丁或 EC game 补丁。不要把 wiki 中的签名直接复制到旧版本，也不要把不同版本的 `.das` 混用。先确认：

- game 补丁版本（如 EC game 补丁）
- `client/game.vromfs.bin` 的 SHA256 或当前安装状态
- 是否经过控制器/EC 补丁修改

## 4. 修改 daScript 后必须看 `.clog`

遇到“开局无法生成”“没有 HUD”“AI 不出现”，先查最新 `client/.game_logs/*.clog` 中的：

```text
failed to compile <game/...>
error[...]
```

`.clog` 是 XOR 加密文件；本机 WOP 工作区可使用 `clog-decrypter-reference.py` 的密钥解密。不要只看游戏是否崩溃。最近的 `is_in_area` 错误就是脚本编译失败，不是匹配或战斗逻辑错误。

可直接使用 [`wiki/tools/decode_clog.py`](tools/decode_clog.py)：

```powershell
py -3 wiki/tools/decode_clog.py --latest "client/.game_logs" --grep "failed to compile" --grep "error["
```

## 5. PatchLoader：一个进程绑定一个 root

`wop_patch.configure_root(root)` 会检查 WOP 版本并把整个进程绑定到一个 WOP root。调用顺序：

```python
import sys
from pathlib import Path
sys.path.insert(0, str(loader))
import wop_patch
wop_patch.configure_root(Path(wop_root))
wop_patch.setup_vromfs(Path(wop_root))
```

- 0.9.6 root 如果实际是 2.61.0.11，会被 `wop_profile` 拒绝；wiki 目标版本是 2.63.0.9。
- 不要在一个进程中切换多个 WOP root 再复用缓存。
- PatchLoader 的版本目录、补丁目录和 root 相对位置会影响路径解析。

## 6. PatchLoader：补丁路径和基线

`state_show()` 返回的 `path` 是相对于版本目录上级 `WOP-PatchLoader` 的路径，应该交给 `_resolve_patch_path()` 或使用加载器内部接口，不要直接当当前工作目录的相对路径。补丁前像必须来自同一版本、同一基线的成员；只修改版本号或 manifest 不会让旧 `.woppatch` 自动兼容。

## 7. PatchLoader：归档锁定与安装事务

- 安装/恢复前必须退出游戏和 Mod 管理器。
- 游戏运行时 `.vromfs.bin` 可能被锁定；安装失败先检查 `file_is_locked` 和锁文件。
- `sync` 默认只生成，`sync --install` 才安装；`restore-baselines` 不加 `--dry-run` 才执行恢复。
- 控制器/EC 安装器与 PatchLoader 的整链回滚不是同一个事务，不要在游戏运行中覆盖。

## 8. 原生函数不要按名字猜重载

同一个原生函数在不同构建可能只有部分重载。以编译器输出为准，参考 `is_in_area`。优先使用现有代码里已经出现过的参数类型组合；`.xz`、`float2`、`float3` 和 `string` 不能互换。

## 9. HUD 标记的昵称和机型不是同一个字段

空战街机、海战水面舰艇和 HUD 的潜航/飞机标记会分别显示昵称或机型；原因在 WOP 的 `scripts/offline/aidirector.nut`、`botidentity.nut` 以及原生 HUD 的单位类型标记路径，不是控制器里某个 HUD 开关。详见 [`game-api/hud-markers.md`](game-api/hud-markers.md)。

## 10. `unitSetIndication` 只画标记，不等于可锁定

以下行为已在 OpenWT 1.0.1 / War Thunder 2.63.0.32 的海战 EC 测试中确认；2.63.0.9 快照使用前请重新验证：

- 在测试中，`unitSetIndication` 的 `ignoreLineOfSight=true` 只带来 HUD/地图标记显示效果；它没有把目标加入舰艇的原生目标选择器。
- 只增加 HUD 标记时，测试中的港口工事和车队仍未进入引擎的 `setNewTarget`；同一局里机场防空单位（`exp_aaa` / `exp_SPAA`）却可以被选中，其中一个甚至在标记之前就被选中。
- 测试中先用 `unitSetProperties` 同时设置 `forceVisibleOnMap=true` 和 `forceLockTarget=true`，之后岸防炮和地面车辆才进入 `setNewTarget`。这两个字段没有被分别隔离验证，不要假定只有其中一个生效。
- 后来查到 CDK `unitSetProperties.scheme.nut` 对 `forceLockTarget` 的说明是 `force unit to be targeted for every player in game`。它是强制目标选择，不是普通的目标可锁定标记；测试中给多个 ping 目标设置后，后续 `setNewTarget` 只选中最新的目标。0.6.10 已移除它，正在验证地面目标是否仍能被 Lock Target。
- 验证地面锁定必须使用原先不可选的工事/坦克；不要只用机场高炮或 SPAA 作对照。

完整字段和用法见 [`game-api/target-locking.md`](game-api/target-locking.md)。

## 11. 同组 clone 重叠时不能只标记最近一个

海战 EC 中 `lbt_battle_t2_art_01_clone_*` 和 `lbt_battle_t2_bunker_01_clone_*` 等单位可以共享同一坐标。测试中只标记离地图点击最近的 clone 时：

- 标记落在 `art_01_clone_2/clone_5/clone_6` 等成员上；
- 引擎 `setNewTarget` 却选中了同组的 `clone_9`（uid 373）或 bunker `clone_4`（uid 378）；
- HUD 上看起来没有目标提示，但目标选择器实际已选中另一个 clone。

若目标命名包含 `_clone_<n>`，应去掉 clone 后缀得到组前缀，并给同组所有存活敌方目标加标记/属性。该规则依赖任务命名约定，不是引擎强制的通用 clone 分组。0.6.9 已实现该组标记逻辑，但尚未实机确认；不要把“同组全部标记”当成已经验证过的修复。

## 12. 地面目标锁定不要只看 `fcsState.IsTargetSelected`

- `reactivegui/fcsstate.nut` 的值是 `Watched` / `ScriptValueObservable`，读取时使用 `.get()`；直接把对象写入日志只会得到 `Observable (...)`。
- 测试中船/飞机的选中会让 `IsTargetSelected` 为 true；地面单位进入 `setNewTarget` 后它仍可能是 false。同时 `TargetType`/`TargetDistance` 也可能为空/0，即使 `IsTargetDataAvailable=true`。
- 验证地面锁定更可靠的证据是引擎日志的 `setNewTarget targetId uid:<uid>`、该 uid 对应的单位（用 `create_unit_entity` / `[UNIT ECS] begin unit creation` 映射）以及原生目标框。
- 不要在没有隔离验证的情况下把 `forceLockTarget` 理解为“每目标永久可锁”；CDK 的 tooltip 表明它是强制目标选择，多个 ping 目标只会让引擎选择最新那个。移除该字段后的行为仍待 0.6.10 实测。

## 13. 地图 `Target pointing` 与普通左键不是同一个事件

已在 2.63.0.32 的 OpenWT 海战 EC 测试中确认：

- `guiTacticalMap.getPlayerTargetPos()` 返回 `Point2`，但测试中即使没有 POI 也可能非 null，并随指针/目标位置变化；不要把它直接当作“玩家点击的点”。
- `isPointOfInterestSet()` 只有在真正的 POI 设置流程后才为 true；OpenWT 海战 EC 的普通地图左键会被战术 ping 消费，POI 保持 false。使用 Point-of-Interest 时要真正进入设置模式。
- `mapPosToWorldPos(Point2)` 可把地图坐标转成 `Point3`。
- `getPlayerWorldPos` / `getPlayerMapPos` 是两参数原生闭包；无参调用会报参数数量错误，不要按零参函数使用。

## 14. Squirrel/daScript 诊断小坑

- 测试构建的 Squirrel 字符串没有 `.find()`，用 `.indexof()`。
- `call_mission_action` 是 daScript 入口；测试构建的 Squirrel 全局/已加载模块里没有它，运行时调用应放在 daScript 中。缺少 `require Mission` 会导致 daScript 编译失败。
- 诊断模块可能在多个 Squirrel 环境加载。用共享根表标记阻止后续实例注册计时器，曾让任务环境探针没有启动；防重复前先确认实际运行实例。
- `as_gm(unit) != null` 不能单独作为“陆地单位”判断；测试中的粗略目标筛选仍包含了水面舰艇。需要陆地目标时加显式类名/组过滤。
- 在 EC 的物理队伍轮换中玩家不一定是 team 1；目标敌我关系应使用当前控制单位的 `army` 或事件里的队伍，不要硬编码 1/2。

## 15. 切换受控单位会清除原生锁定；恢复要用 `playerLockTarget`

海战 EC 中从舰艇切到水上飞机再切回舰艇时，日志会清除目标选择：有时出现 `setNewTarget targetId uid:-1`，有时只表现为 `fcsState.IsTargetSelected=false`，需要重新按 Lock Target。这是引擎切换受控单位的原生行为，不是 `forceLockTarget` 造成的。

原版教程中存在独立的 mission action `playerLockTarget`，DataBlock 只有 `target`（unit mission name）字段，用来直接指定玩家当前目标（例如 `tutorial_tank_basics_arcade.blk` 和 `aircraft_aam_sarh.blk`）。0.6.10 尝试在回到同一艘舰艇后延迟 0.25 秒调用它，以恢复切换前的目标：

```das
using() <| $(var blk : DataBlock)
  add(blk, "target", savedTargetName)
  call_mission_action("playerLockTarget", blk)
```

需要注意：

- `playerLockTarget` 不是 `get_selectedTarget` 的 DAS 函数重载，而是通过 `call_mission_action` 调用的 action；
- `get_selectedTarget` 对玩家舰艇是否返回 HUD 当前锁定目标尚未验证；
- 该恢复方案只会在回到舰艇后恢复目标，不会在上水上飞机期间保持舰艇锁定；
- 恢复实验尚未实机验证，日志关键字为 `OpenWT SHIP_LOCK hero/away/return/restore/lost`。

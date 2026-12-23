# Naval EC（无间断海战）个人实验分支

本目录记录基于离线战局控制器的海战无间断（Enduring Confrontation，EC）项目，用于后续开发和并入主线。

> 状态：**个人实验分支，不是控制器主线功能。** 目前最新测试版本为 `5.2.5-ec0.6-26309`；编译/补丁链/控制器回归测试通过，最终实机海战行为仍待验证。

## 代码位置

- `source/ai-loadout-control/5.2.5-ec0.6-26309/`（历史快照：`5.2.5-ec0.5-26309/`）
  - EC 集成后的控制器完整源码快照（基于控制器 `5.2.4-ec0.3-26309` / `5.2.5` 线）。
  - `ec-source-525/`：EC 修改的 10 个 GUI 脚本和 game daScript 明文源码。
  - `payload/backend/`、`payload/data/`、`release-assets/`：EC 后端逻辑、任务数据与补丁链。
  - `build_naval_ec_fixes_525_gui.py` / `build_naval_ec_fixes_525_game.py`：EC 0.5 GUI/game 补丁构建脚本。
  - `tests/test_naval_ec_ai_route.py`：EC 补丁链静态检查。
  - `CHANGELOG.md`、`使用说明.txt`、`海战首发说明.txt`：版本记录与当前已知状态。

## 与主线的关系

- 该分支基于主线 `origin/main` 创建；控制器主线在仓库中的版本可能早于快照的 `5.2.5` 线。
- 并入主线时不要直接把整份个人控制器快照覆盖到主线；应把 EC 相关的数据、后端逻辑、GUI/game 补丁和测试筛选后合入当前主线控制器底座。
- EC 补丁依赖控制器既有补丁链：
  - GUI 链 23 项（原始 22 项 + `wop-naval-ec-ship-route-fix-gui`）。
  - game 链 8 项（原始 7 项 + `wop-naval-ec-ship-route-fix-game`）。
  - mis 链 1 项。
- 大型 `.vromfs.bin` 基线和成品归档不入库；需要从对应 WOP/控制器发布包或干净 WOP 树提供后再构建。

## EC 相关组件

- 独立 EC 包特性：
  - `Naval EC 0.3` 任务/模式数据：`payload/data/missions/naval_ec_moresby*.blk`、`payload/data/mode-worlds/wop_ec_moresby*.blk`、`wop_ec_berths.json`。
  - EC 后端逻辑位于 `payload/backend/` 的 `maps.py`、`modes.py`、`bots.py`、`spawn_points.py`、`service.py` 等文件。
  - GUI 侧 EC 模块/集成：`ecnaval.nut`、`airtickets.nut`、`combat.nut`、`battle.nut`、`missionbuilder.nut`、`aidirector.nut`、`worldbuilder.nut`。
  - game 侧桥接：`unit_spawn_and_route.das`（占区事件、舰船/飞机重生、受限重生载荷）。
- 当前补丁：
  - `wop-naval-ec-moresby-gui-0.3.0-26309.woppatch`
  - `wop-naval-ec-moresby-game-0.3.2-26309.woppatch`
  - `wop-naval-ec-ai-route-gui-1.0.0-26309.woppatch`
  - `wop-naval-ec-ship-route-fix-gui-1.0.0-26309.woppatch`
  - `wop-naval-ec-ship-route-fix-game-0.3.3-26309.woppatch`

## 最近修复（5.2.5-ec0.6）

1. **EC 首发 AI 舰船也使用原版航线**：0.5 实测日志中首发全为 `route=none`，因为任务构建阶段 `full.wayPoints` 尚不可见，`missionbuilder.nut` 回退 `unitMoveTo`。0.6 在航线名非空时直接下发 `unitSetRoute`，与重生一致。
2. **世界 AI 单位（航母/舰船/地面单位等）击杀显示**：`combat.nut` / `killfeedpolicy.nut` 增加 `offlineVictimWorldAI`，离线击杀消息不再被过滤。
3. **世界 AI 大小写规范键**：`worldtargets.nut` / `profile.nut` 大小写不敏感查找并返回目录规范名；`combat.nut` 用于死亡、协助、严重损伤、暴击结算。修复 `jp_destroyer_yugumo_EC`、`uk_destroyer_tribal_EC`、`germ_sdKfz_222` 等目标导致 `record_action` 后端 400、顶部奖励/摧毁单位图标缺失。
4. **EC 对局人数设置**：EC 设置新增“每边人数（含玩家）”（1–32，默认 16），配置字段 `ecSpawnPoints.teamSize`；后端 `bot_count = 2×人数−1`，32 即 32v32（共 64 名，AI 63 名）。
5. 保留 5.2.5-ec0.5 及之前修复：`ecnaval.nut` `log` 导入、原版 `port_way_XX_YY` + `unitSetRoute`、东侧出生颜色、EC 机场 450 票扣票、game 0.3.3 白名单、`airtickets.nut` 的 `max`/`let amount` 编译修复。

## 验证状态与注意事项

- 已通过：补丁链从官方基线重合成、0.4→0.5→0.6 安装/升级/回滚测试、控制器回归测试、`ecnaval` 航线逻辑测试、`airtickets.nut` 独立 Quirrel 预编译、世界目标后端结算冒烟。
- **待实机验证**：`5.2.5-ec0.6-26309` 启动后首发 EC 舰船是否沿原生航线航行、世界 AI 击杀提示/顶部图标、EC 对局人数（尤其32v32）以及占区/AI 行为。
- 实机日志重点检索：
  - `WTOFFLINE air objective ticket rules ... baseA=450 baseB=450`
  - `WTOFFLINE NavalEC AI initial route ... route=port_way_XX_YY`
  - `WTOFFLINE NavalEC AI reinforcement route ... route=port_way_XX_YY`
  - `WTOFFLINE air objective tickets kind=base team=... amount=450`
  - 不应再出现 `airtickets.nut`、`combat.nut` 的 `Failed to compile` / `Failed to run script`。
- 这是一个个人实验分支；EC 目标、数值和路线行为在并入主线前仍需实机确认和主线代码适配。

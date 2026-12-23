# 离线战局控制台 5.2.5-ec0.6-26309（Naval EC 个人实验分支）

这是控制器 5.2.5 诊断线上的 EC 个人实验源码快照，基于 `5.2.5-ec0.5-26309` 更新。**控制器 5.2.5 本身没有新增非 EC 功能；版本后缀 `-ec0.6` 用于区分 EC 迭代。**

## 版本与目录

- GUI 补丁链：23 项（基础 22 项 + `wop-naval-ec-ship-route-fix-gui`，该补丁更新为 10 个成员）。
- game 补丁链：8 项（基础 7 项 + `wop-naval-ec-ship-route-fix-game`）。
- mis 补丁链：1 项。
- 大型 `.vromfs.bin` 未提交，需从发布包或本机 WOP 获取。
- `ec-source-525/scripts/offline/`：EC 修改后的 10 个 GUI 明文源文件：
  - `aidirector.nut`、`airtickets.nut`、`battle.nut`、`combat.nut`、`ecnaval.nut`、`killfeedpolicy.nut`、`missionbuilder.nut`、`profile.nut`、`worldtargets.nut`、`worldbuilder.nut`
- `ec-source-525/game/es/unit_spawn_and_route.das`：EC 相关 game daScript 明文源码。
- `payload/`：控制器后端 EC 修改（`payload/backend`、`payload/ai_loadout_compat.py`）、EC 任务/模式数据和嵌入插件。
- `release-assets/`：补丁链清单 `patch-chain.json`、`.woppatch` 和 `basehit-runtime` 等（不含大归档）。
- `tests/`：控制器回归、EC 静态检查和世界 AI 目标/人数设置测试。
- `build_naval_ec_fixes_525_gui.py` / `build_naval_ec_fixes_525_game.py`：从 5.2.4 最终 GUI/game 基线构建 EC 补丁。
- `build/离线战局控制台.spec`：PyInstaller 打包配置。

## 本版（5.2.5-ec0.6）变更

1. **EC 首发 AI 舰船航线**
   - 0.5 实测日志中首发全部为 `route=none`；原因是任务构建阶段 `full.wayPoints` 尚不可见，`missionbuilder.nut` 回退 `unitMoveTo`。
   - 0.6 去掉该判定：航线名有效时首发直接写 `unitSetRoute`，与第二生命/重生一致，目标仍为敌方港口并走原版 `port_way_XX_YY`。
2. **任务自带世界 AI 单位击杀显示/图标**
   - 离线击杀策略放行 `offlineVictimWorldAI`，右下角显示世界 AI 受害者死亡消息。
   - `worldtargets.nut` / `profile.nut` 增加大小写不敏感的规范名解析；`combat.nut` 对世界 AI 的死亡、协助、严重损伤、暴击结算使用规范目标键。
   - 修复 `jp_destroyer_yugumo_EC`、`uk_destroyer_tribal_EC`、`germ_sdKfz_222` 等因任务名为大写/混合大小写而命中不到目录，导致 `record_action` HTTP 400、顶部奖励/摧毁单位图标缺失的问题。
3. **EC 对局人数设置**
   - “海战无间断 EC 设置”新增“每边人数（含玩家）”，1–32，默认 16；配置字段 `ecSpawnPoints.teamSize`。
   - 后端 `naval_ec_team_size` 读取该字段；`service.py` 按 `bot_count = 2 × teamSize − 1` 创建 AI，`make_bot_plan` 拆分后为 N v N（含本地玩家）；32 即 32v32（共 64 名，AI 63 名）。
   - 旧配置/预设缺字段自动补 16，越界限制到 1–32。

## 构建与验证

```powershell
python build_naval_ec_fixes_525_gui.py --game-root <WOP根> --loader <WOP-PatchLoader/3.0.0-26309> --base <5.2.4最终gui.vromfs.bin> --out <输出目录>
python build_naval_ec_fixes_525_game.py --game-root <WOP根> --loader <WOP-PatchLoader/3.0.0-26309> --base <5.2.4最终game.vromfs.bin> --out <输出目录>
python -B tests/test_naval_ec_ai_route.py
```

## 状态与注意

- 0.6 已通过补丁链合并、0.5→0.6 安装/升级/回滚、控制器回归、10 个 Squirrel 文件语法检查、`airtickets.nut` 独立 Quirrel 编译、世界目标后端结算冒烟。
- **0.6 尚未实机验证**：首发舰船航线是否让所有 AI 向港口移动、世界 AI 击杀提示/顶部图标、EC 人数设置实际开局规模（尤其 32v32 占位和性能）需实机确认。
- 本分支基于仓库主线快照，但该 EC 快照使用控制器 5.2.5 线；并入主线前需对齐主线控制器底座后再合并 EC 改动。

# 离线战局控制台 5.2.5-ec0.5-26309（Naval EC 个人实验分支）

这是控制器 5.2.5 线上的 EC 个人实验源码快照，基于 `5.2.4-ec0.3-26309` / `5.2.5-ec0.4-26309` 的 EC 改动整理。**控制器 5.2.5 本身没有新增非 EC 功能，版本后缀 `-ec0.5` 用于区分 EC 迭代。**

## 版本链

- GUI 补丁链：23 项（基础 22 项 + `wop-naval-ec-ship-route-fix-gui`）。
- game 补丁链：8 项（基础 7 项 + `wop-naval-ec-ship-route-fix-game`）。
- mis 补丁链：1 项。
- 相对基线 5.2.4：
  - GUI 最终归档 `release-assets/gui.vromfs.bin` 由 22 项链 + EC 修复 GUI 补丁得到。
  - game 最终归档由 7 项链 + EC 修复 game 补丁得到。
  - 大型 `.vromfs.bin` 未提交，需从发布包或本机 WOP 获取。

## 目录说明

- `ec-source-525/scripts/offline/`：EC 修改后的 7 个 GUI 源码文件（明文，便于 review 和后续 rebase）：
  - `aidirector.nut`、`airtickets.nut`、`battle.nut`、`combat.nut`、`ecnaval.nut`、`missionbuilder.nut`、`worldbuilder.nut`
- `ec-source-525/game/es/unit_spawn_and_route.das`：EC 相关 game daScript 源码。
- `payload/`：控制器后端（`payload/backend`）、EC 任务/模式数据（`payload/data`）和嵌入式插件。
- `release-assets/`：补丁链清单 `patch-chain.json`、所有 `.woppatch` 和 `basehit-runtime` 等资源（不含大归档）。
- `tests/`：控制器回归与 EC static test；`tests/test_naval_ec_ai_route.py` 检查补丁链和成员变化。
- `build_naval_ec_fixes_525_gui.py` / `build_naval_ec_fixes_525_game.py`：从 5.2.4 最终 GUI/game 基线构建 EC 修复补丁。
- `build/离线战局控制台.spec`：PyInstaller 打包配置（构建目录默认被 `.gitignore` 忽略，只有 spec 作为源码提交）。

## 构建与验证

```powershell
# 构建 EC 修复 GUI 补丁（需要 5.2.4 最终 GUI 归档作为 base）
python build_naval_ec_fixes_525_gui.py `
  --game-root <WOP 根目录> `
  --loader <WOP-PatchLoader/3.0.0-26309> `
  --base <5.2.4 最终 release-assets/gui.vromfs.bin> `
  --out <输出目录>

# 构建 EC 修复 game 补丁（需要 5.2.4 最终 game 归档作为 base）
python build_naval_ec_fixes_525_game.py `
  --game-root <WOP 根目录> `
  --loader <WOP-PatchLoader/3.0.0-26309> `
  --base <5.2.4 最终 release-assets/game.vromfs.bin> `
  --out <输出目录>
```

运行 `python -B tests/test_naval_ec_ai_route.py` 验证补丁链登记与成员；完整控制器测试可按仓库根 README 的方式在干净 WOP 环境运行。

## 已知状态

- 0.5 已修复 0.3/0.4 的 GUI 编译错误（`Unknown variable [max]`、`can't assign to binding 'amount'`）。
- 已通过补丁链合并、0.4→0.5 升级/回滚、控制器回归测试；**尚未完成 0.5 实机海战验证**。
- 实机检查项与架构说明详见 `source/naval-ec/README.md`。

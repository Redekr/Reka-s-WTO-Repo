## 2026-12-16 19:00 — 工具 v1.3.5

- 运行数据回到工具目录 runtime，便携复制随工具移动；修复 WOP 2.2.0 嵌套目录与 GUI 元数据哈希误报，队列应用在真实环境验证成功。

## 2026-12-16 15:35 — 工具 v1.3.4

- 核战相关文件迁入 Reka's Nuke Thunder；工具运行数据迁入该目录下的 nuclear-loadout-tool。
- 过时修复/预览/旧备份/旧发版包归档到 _archive；当前四补丁基础集与队列功能保留。

## 2026-12-16 15:00 — 工具 v1.3.3

- 内置基础补丁参考集更新为四个合并补丁（2 GUI + 1 ACES + 1 game）。
- 状态/恢复基础补丁集按四件套处理；队列基线仍按捕获时状态，不要求固定搭配。

## 2026-12-16 14:40 — 工具 v1.3.2

- 修正状态页：未启用的工具自带基础补丁不再误报文件缺失/哈希不符；说明 payload 为可选恢复参考。
- ACES/GUI 变化时保留模板缓存；v1.3.1 的快速队列生成/异步进度继续保留。
- 重新打包 v1.3.2 exe/zip 与发布包。

## 2026-12-16 13:10 — 工具 v1.3.1

- 队列生成：内存覆盖合成，取消每项整包打包和缓存清空；2 项约 6 秒。
- GUI 异步进度显示；生成/应用不再卡死界面。
- WOP verify/merge 兼容性测试；缓存 1787 模板；重新打包 v1.3.1 exe/zip。

## 2026-12-15 22:45 — 工具 v1.3.0

- 手动选择游戏根目录/PatchLoader 目录；相对路径输出与便携备份。
- ③ 补丁/后端状态检测与维护（基础补丁、后端/包装/Mod、基线、entitlement 队列管理）。
- ④ 待部署队列：从基线重新生成单一 GUI+ACES 合并补丁；移除旧工具层；取消 A 保留 B。
- 保留 v1.2.0 多绑定/F-15EX/本地武器/缓存；构建 v1.3.0 exe/zip；当前真实游戏安装路径待实机验证。

## 2026-12-15 19:05 — 工具 v1.2.0

- 拆分武器挂载库/挂载方案；多机型多槽位绑定；本地武器挂载；自定义挂载单独部署；方案保存加载；默认操作指引与步骤条。
- F-15EX 新文本 BLK 解析；GBU-53 生成/安装/回滚验证。
- 回滚补齐 client-build.json/base-aces/mod-runtime；修复当量输入框禁用。
- 发布包带 O27/F-15EX 示例武器挂载、Q-5A 示例方案、预热缓存。

## 2026-12-15 18:10 — 工具 v1.1.0（全武器/极端组合/SQLite 缓存）

- 8 类武器目录（约 2600 项）；从现有 WeaponPreset 模板继承 trigger 等字段；目标槽位 donor 提供节点/发射器；支持无 donor 槽位与高级覆盖。
- SQLite 缓存（机型/武器/槽位/模板）与预建模板缓存；ACES/GUI 变化自动失效。
- P-47D AIM-9L+B28 安装/回滚端到端验证通过；F-15E 四类混装/变体生成与校验通过。
- 待实机验证极端挂载的发射/投放行为。

## 2026-12-15 17:40 — 新增核弹/武器挂载工具 1.0.0

- 便携 Tkinter 工具：任意现有武器 + 多挂点 + 新数据变体；生成 ACES/GUI/entitlement；备份安装回滚。
- 不改当前游戏安装哈希；安装/回滚端到端测试待游戏退出后补做。

## 2026-12-15 16:53 — GUI 1.0.2（核战同机复活不再要求备用载具）

- `scripts/offline/backups.nut requiresSpare()` 增加核战排除；修复 `RespawnSpareWnd`。
- 当前 GUI `6a219089...`；GUI 补丁 1.0.2。
- entitlement 修复仍为当前 `weapon-entitlements.json` `03949bbe...`。

# Changelog（按时间倒序）

## 2026-12-15 16:22 — GUI 1.0.1 紧急修复

- 修复 B28 行 `sum_weapons` 使用 `removeBlock` 导致的 Squirrel 异常
  （`bombguns_us_b61_5kt` 在 F-105D 上不存在，商店/科技树空军列表被打断）。
- 改用 `removeParam`；同步修复 F-16A 400kt 行 `sum_weapons` 残留 30kt 的问题。
- 旧 GUI 1.0.0 移除并标记 BROKEN；安装 GUI 1.0.1。
- 当前 GUI `11685afa...`；ACES 仍为 `1e9c17c0...`。

## 2026-12-15 16:00 — 四机核挂载 + AI 第 3 条命/玩家同机复活

- 新增独立 ACES/GUI 补丁：F-16CM / PoBIT B61 5/30/400kt；F-105D / F-111F B28 1.45Mt。
- 核战包装器与 `battle.nut` 增加任务级 `maxRespawns=-2`。
- 后端自定义空战 AI 无限复用 lineup；核战无限复用逻辑保留。
- `slotbarwidget.nut` 修复玩家同机复活选择；后端同机备份限制对核战/自定义房间放行。
- 三个包装器加入 `maxRespawns=-2`。

## 2026-12-15 15:20 — AI 复活补丁 1.0.0

- 修复标准核战 AI 首次阵亡不补位：
  - 后端核战 AI 无限复用 lineup、不消耗 NPC 后备；
  - `combat.nut` 对 botPlan 已知 AI 放行 `onDeath`；
  - `aidirector.nut` 增加核战诊断日志与初始命兜底。
- 当时 AI 仍只能到第 2 条命，后续在 16:00 修复至无限。

## 2026-12-15 14:55 — 核战复活/全队列/nt_ 借用机 + Kamchatka 方向

- 核战 lineup 扩展为当前国家全部空中乘员组，玩家可重复使用全部队列飞机；
- `nt_` 活动借用核机（美国/苏联）；后端贷款机校验与前端合成乘员行；
- Kamchatka 改用镜像 TDM 修正出生点；东南城市保持非镜像；
- 新增 `nuclear-escalation-respawn-gui@1.0.0`。

## 2026-12-15 14:36 — F-16A B61 5/30/400kt + 炸弹 CCIP/CCRP

- ACES 1.0.1：F-16A ADF/意大利/MLU 标准 + 自定义 B61 三种当量；补炸弹 CCIP/CCRP。
- GUI 1.0.4：标准行、组件、custom_presets、标签；修复黑屏/绑定/缺键问题。

## 2026-12-15 13:58 — nuclear-escalation-offline 1.0.2

- 本地 TDM 任务接入；补 `mission.name`；两场地图包装器。

## 更早

- 核弹图标、步兵 1.5.18-B、A6E B61 5kt、本地核机模组（B-52H/A-6E/Su-24M/J-10A）、
  M1 AGDS/ZBD100 内置载具等基础内容。


## 2026-12-15 16:44 — entitlement 表补齐

- 修复 F-111F/F-105D B28（以及 F-16CM/PoBIT B61）出战被后端拒绝：
  `weapon-entitlements.json` 增加标准 presets 与自定义 slots（F-16A 自定义 B61 也一并补上）。
- 已通过 `weapon_entitlements.validate()` 标准/自定义用例；新数据 SHA `03949bbebb9f3af9d627fdec4b659dc50bbcc2710d55783e63b709719e07cb1d`。

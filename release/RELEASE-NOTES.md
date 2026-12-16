# Release Notes — 2026-12-15

## 版本

- 名称：Nuclear Escalation Offline 发布包（WOP 0.9.6 / client 2.61.0.11）
- 发布日期：2026-12-15
- 当前安装基线：GUI `6a219089...`，ACES `1e9c17c0...`
- 当前 WOP GUI 最后补丁：`nuclear-loadouts-f16cm-f105d-f111f-gui@1.0.2`
- 当前 WOP ACES 最后补丁：`nuclear-loadouts-f16cm-f105d-f111f-aces@1.0.0`

## 本版重点

### 1. 新核弹挂载（独立补丁，不覆盖 F-16A 补丁）

- F-16CM（`f_16c_block_50`）、F-16CM PoBIT（`f_16c_block_52_aesa`）：
  B61 5kt / 30kt / 400kt，机腹中线 slot 5。
- F-105D（`f-105d`）：B28 1.45Mt，机腹中线 slot 3。
- F-111F（`f_111f`）：B28 1.45Mt，内侧翼下 slot 3。
- ACES 增加挂点预设与标准挂载文件；GUI 增加标准行、组件与 custom_presets。
- B28 复用现成 `us_b28` 弹体（1450kt）；B61 复用现有 5/30/400kt 弹体。
- 阶段：B61 5kt 阶段 1、30kt 阶段 2、400kt/B28 阶段 3。

### 2. AI 第 3 条命 / 自定义空战 AI 无限补位

- 原因：原生 `changeUnit` 受任务级 `maxRespawns` 限制；空战历史 AI lineup 只有 1 架，
  自定义房间有限重生数还会让后端提前 `departed`。
- 修复：核战包装器 + GUI `battle.nut` 强制任务级 `maxRespawns=-2`；后端自定义空战 AI
  无视房间重生次数、无限复用 lineup；核战逻辑保留。
- 玩家自定义房间的重生总次数仍由 WOP/`customSettings` 校验。

### 3. 玩家同一架飞机重复复活

- `slotbarwidget.nut` 离线复活界面改为以 `offlineCombat.canSpawn` 为准，不再被原生
  “已使用乘员”预置的 `isSelectable=false` 卡住。
- 任务级 `maxRespawns=-2` 同时解除原生玩家重生次数限制；后端对核战/自定义房间不再要求
  同机备份。
- 自定义房间玩家房间重生次数仍生效。

### 4. 紧急修复：GUI 1.0.0 → 1.0.1

- 16:19 实机测试发现：GUI 1.0.0 的 B28 行在 `sum_weapons` 用 `removeBlock` 删除
  `bombguns_us_b61_5kt`，但该键是 DataBlock **参数**，导致仍引用不存在的 B61 组件。
- `f-105d` 加载 B28 时在 `initUnitWeapons.nut:178` 抛 Squirrel 异常，商店/科技树空军
  页显示异常（截图显示成地面载具），游戏随后退出；不是存档损坏。
- 1.0.1：改为 `removeParam`；并修复 F-16A 400kt 行的同类残留。
- 旧 1.0.0 从 WOP 启用列表移除并标记 BROKEN；发布包只含 1.0.2。

## 验证状态

- 已做：静态/脚本校验、WOP dry-run、成员级对比、日志定位；GUI 1.0.1/1.0.2 已安装；最新为 1.0.2。
- **待实机复测**（16:19 测试因上述 bug 中断，尚未重新进入完整测试）：
  - 科技树空军页正常、无 Squirrel 异常；
  - F-16CM/PoBIT 的 B61 5/30/400kt、F-105D/F-111F 的 B28 可见可选；
  - 核战/自定义空战 AI 第 3 次阵亡补位与无限补位；
  - 玩家同一架飞机重复复活（核战不再弹备用载具窗口）；
  - 标准/编辑挂载均可实际起飞投放。
- 既有测试结论：AI 第 2 条命路径、核战基础、nt_ 借用机、Kamchatka 镜像已在前几轮验证；
  第 3 条命和玩家同机复活在 15:22 日志中确认尚未生效，修复后待测。

## 已知问题

- 64 人以上空战原生崩溃（`0xC0000005 at aces.exe+0x5f8f8f`）；建议 ≤31 bots。
- AI 不投核弹/不用核弹机；`nt_` 借用机只对玩家开放。
- 核战地图池仅 Kamchatka、South Eastern City；Archipelago 未开放。
- B28 仅阶段 3；标准挂载仅核弹（无 AIM-9/副油箱）。
- 自定义空战玩家重生限制仍按房间设置；AI 补位不受限制。

## 回滚

安装脚本自动备份到 `backups/release-install-<时间戳>/`；使用同目录 `restore.ps1` 恢复。


## 16:44 补充修复（entitlement 表）

- F-111F/F-105D 挂 B28 出战报「无效的载具挂载预设」/「无效的自定义挂载位置」：
  新挂载未加入 `weapon-entitlements.json`。已补 F-16A 自定义 B61、F-16CM/PoBIT B61、
  F-105D/F-111F B28 的 presets/slots；后端 `validate()` 测试全通过。
- 新版 `weapon-entitlements.json` SHA256 `03949bbebb9f3af9d627fdec4b659dc50bbcc2710d55783e63b709719e07cb1d`；已写入运行目录；需重启游戏生效。


## 16:53 GUI 1.0.2：核战备用载具窗口

- 16:40 日志：F-15EX 阵亡后复活界面加载 `RespawnSpareWnd`，要求备用载具。
- 原因：`backups.nut requiresSpare()` 只排除 `customRoom`，未排除 `nuclearEscalation`。
- 修复：`requiresSpare()` 排除核战；GUI 1.0.2。自定义房间行为不变。
- 当前 GUI `6a219089...`；补丁 `nuclear-loadouts-f16cm-f105d-f111f-gui@1.0.2`。
- 需重启游戏；与 entitlement 修复一起生效。


## 17:40 附加：核弹/武器挂载工具 1.0.0

- 新增便携 GUI 工具 `payload/tools/NuclearLoadoutTool/`，不是游戏补丁，不改变当前安装哈希。
- 支持任意现有武器模板（核弹/常规炸弹/火箭导弹/挂架容器/吊舱）、多挂点组合、克隆生成新武器变体（如 B28 → 300kt）。
- 自动生成 ACES/GUI 补丁与 entitlement 更新，支持备份/安装/回滚；安装时检测运行中的游戏。
- 工具说明：`payload/docs/TOOL-nuclear-loadout-tool.md`。
- 当前 GUI/ACES/entitlement 仍为 `6a219089...` / `1e9c17c0...` / `03949bbe...`；游戏运行中未执行安装测试。


## 18:10 工具更新：NuclearLoadoutTool 1.1.0

- 全武器目录：新增副油箱、助推器/挂载、鱼雷、水雷；共 8 类约 2600 个武器文件。
- 武器模板继承：目标预设 trigger/bullets/external/separate/machLimit 取现有武器模板；节点/发射器取目标槽位 donor；支持极端组合（P-47D 挂 AIM-9L）。
- 高级配置：每挂点可覆盖 trigger/emitter/ShowNodes/bullets/external/separate/machLimit；展开无 donor 槽位。
- SQLite 缓存：机型/武器/槽位/1789 模板；ACES/GUI 变化自动失效；预建缓存约 112s；发布包附带预热缓存。
- 验证：P-47D AIM-9L+B28 安装→回滚成功，哈希恢复；F-15E 四类混装与变体生成/校验通过；游戏内极端挂载发射行为待验证。


## 19:05 工具 v1.2.0：武器挂载/挂载方案拆分、多绑定、F-15EX、操作指引

- 界面拆成“开始/使用说明”“① 武器挂载库”“② 挂载方案”；默认打开使用说明，每页有步骤条；按钮区分保存/生成/仅自定义挂载安装。
- 武器挂载库：独立保存武器变体（library/weapons）；一个武器挂载可绑定多个机型/多个槽位；仅部署到自定义挂载不建标准行；挂载方案可直接选用未安装的本地武器；方案保存/加载（library/loadouts）。
- F-15EX 新版文本 BLK 格式支持；GBU-53 自定义/标准挂载生成与安装回滚验证；原生 GBU-53 数据已存在。
- 修复回滚：备份/恢复 client-build.json、base-aces、registry/rebuild-state；解决 v1.1.x 回滚后 WOP 安装报 Installed client hash differs / base-aces 不一致。
- v1.1.1 的“当量输入框禁用”修复已包含。
- 当前安装状态仍为基线 `6a219089...`/`1e9c17c0...`/`03949bbe...`；新格式/自定义挂载的实机显示与发射待验证。


## 22:45 工具 v1.3.0：手动目录、相对路径、补丁/后端状态、待部署队列

- NuclearLoadoutTool 顶部手动选择游戏根目录与 PatchLoader 目录；去掉硬编码 `E:\...` / `redekr's fix`；manifest/README 全部使用相对路径；备份移到 `<PatchLoader 父目录>\nuclear-loadout-tool\backups`（兼容旧备份路径）。
- 新增“③ 补丁 / 后端”：检测 WOP 一致性、基础补丁顺序/哈希、工具补丁、基线、后端/任务包装/Mod 状态；可捕获队列基线、恢复基础补丁集、安装/修复后端、回滚。工具 payload 内置 8 GUI + 2 ACES + 1 game 基础补丁、4 后端、3 包装、4 Mod + config。
- 新增“④ 待部署队列”：从捕获基线生成单一 GUI+ACES 合并补丁 + entitlement；应用时移除旧工具层，取消 A 保留 B；ACES 重建仍约 1~2 分钟。
- 测试：分离测试 WOP 目录验证双目录/基线捕获/队列三种组成/WOP state set；拼装环境验证后端检测/修复/配置合并/回滚；无绝对路径。真实游戏 queue-apply / patch-restore-base / backend-apply 与游戏内显示待实机验证。


## 13:10 工具 v1.3.1：队列生成性能与进度

- 队列生成改为内存成员覆盖层：不再逐项重新打包 ACES/GUI、不再生成并合并单项 WOP 补丁，也不清空 SQLite 模板缓存；同一基线下 2 项从约 178 秒降到约 6 秒。
- “生成合并补丁（不安装）”直接由内存成员差生成 WOP 补丁；WOP verify 与 merge_patches 测试通过。应用队列仍会做一次最终归档打包（用于实际安装/校验），随后走 WOP ACES 官方重建。
- GUI 队列生成/应用改为后台线程 + 进度文件轮询，实时显示读取基线、合成 i/n、打包最终归档、重建 ACES、完成等阶段，不再“未响应”。
- 构建缓存保留完整 1787 模板；v1.3.1 exe/zip 已重新打包。


## 14:40 工具 v1.3.2：状态显示澄清、模板缓存保留

- 状态页不再把“未启用的工具自带基础补丁”显示成“文件缺失/哈希不符”；未启用项显示为“工具自带备用，可忽略”。工具自带基础补丁/Mod 仅用于恢复/修复；队列按当前捕获基线工作，不依赖固定 8+2+1 补丁或四个 Mod zip。
- 当前 Mod 被主动卸载时，只要重新捕获基线，该基线即有效；后端 missing 仅表示相对 payload 缺少文件。
- ACES/GUI 变化时保留模板缓存（1789），只清武器/模型单项缓存；手动“清理缓存”仍可全清。


## 15:00 工具 v1.3.3：基础补丁参考集更新为四个合并补丁

- 工具 payload 自带基础补丁从旧 8 GUI + 2 ACES + 1 game 更新为当前四个合并补丁：
  - GUI：wop-infantry-fix-gui 1.5.18-B + nuclear-escalation-loadouts-gui 1.0.0
  - ACES：nuclear-escalation-loadouts-aces 1.0.0
  - game：wop-infantry-fix-game 1.11.1-B
- 状态检测和“恢复基础补丁集”按这四个处理；工具不再依赖 nuclear-combined-* 原目录。
- 队列不要求固定补丁搭配；当前 WOP 启用为四件套时，捕获基线后可直接用；若为空集/其他组合，也可捕获但之后变化需重新捕获。


## 15:35 工具 v1.3.4：核战目录整理

- 核战相关文件统一到 `redekr's fix/Reka's Nuke Thunder/`：nuclear-escalation-mode、nuke-thunder-planes、nuclear-combined-20261215-2012、nuclear-loadout-tool（工具运行数据）以及 experiments/_archive。
- 过时内容（修复副本、旧预览、旧补丁包、旧安装备份、旧工具发版包、旧 tool-output）移入 `_archive/`，可整体删除。
- 工具运行数据目录改为 `<PatchLoader 父目录>/Reka's Nuke Thunder/nuclear-loadout-tool`；WOP-PatchLoader 与 ai-loadout-control 等通用目录保持在根位置。
- 当前 WOP 启用列表为空、基线因此失效；先恢复四个合并基础补丁或重新捕获，再测试队列。


## 19:00 工具 v1.3.5：便携运行数据 + WOP 2.2.0 兼容

- 运行数据（base/patches/backups/queue-state）改回工具目录下的 `runtime\`，随工具文件夹移动，不再写进游戏或 WOP 目录。
- 支持 WOP 安装在版本子目录（如 `WOP-PatchLoader\2.2.0`）；WOP 2.2.0 的 GUI 元数据注入不再导致“哈希不一致”误报并回滚。
- 应用队列不再预打包最终归档，直接通过 WOP 应用，并使用 WOP `lastOutputSHA256` 校验。
- 已在真实 WOP 2.2.0 环境用 `lo_24m` 重试应用成功（目标 GUI 219d2783…，ACES 4d0bbb51…）。


## 19:30 工具 v1.3.6：自定义武器游戏内显示名

- 武器挂载库编辑器增加“游戏内显示名”；挂点编辑器原“显示名”也作为游戏内名称。
- 队列应用/自定义挂载安装会生成 WOP `lang` 补丁，写入 `lang/units_weaponry.csv` 的 `weapons/<变体>` 和 `weapons/<变体>/short`；游戏不再显示 `weapons/rdk_tsar/short` 路径。
- 备份/回滚包含 `client/lang.vromfs.bin`。
- 已生成并校验 locale 补丁（WOP verify/merge 通过）；由于当前游戏在运行，真实游戏应用待退出后重试。


## 2026-12-16 21:05 工具 v1.3.7：全量修复与性能优化

- 修复 v1.3.6 全量审查中的语言补丁生命周期、基础 B61 显示名、补丁固定文件名覆盖/备份不完整、方案另存、ShowNodes、GUI 并发与关闭、直接安装语言名、生成-only 语言补丁、WOP 绝对路径等问题。
- 修复基线校验、语言基线跨版本/官方键冲突、Squirrel 同名函数、空变体名 key、队列内容哈希/dirty/activeLang、备份 patchloader-status、回滚状态写入、Squirrel 字符串转义等中危项。
- 性能：计划预览二次调用约 1 秒（原约 12 秒）；直接生成约 6.6 秒（原约 78 秒）；自定义挂载生成约 10.6 秒；GUI 预览/直接生成/环境操作/回滚/部署全部后台执行。
- 验证：v1.3.7 exe 构建与 GUI `--check` 通过；直接生成输出补丁经 WOP `merge_patches` 对 ACES/GUI/lang 合并验证通过；语言补丁包含 `us_b61_400kt` 与 `rdk_tsar`；WOP 状态未被生成-only 测试改动。
- 当前真实 WOP 状态被外部改为仅步兵补丁（base 快照四补丁校验失败），游戏已退出；v1.3.7 真实 queue-apply/恢复基础补丁尚未在真实环境执行，需先恢复四补丁基线和/或重新捕获。


## 2026-12-16 22:10 工具 v1.3.8：近炸半径+引信时间保存热修

- 现象：在武器挂载库编辑变体，把近炸半径从 45 改为 400（同时保留引信时间）后保存，弹出 `replacement target not unique: count=0`。
- 原因：`apply_variant` 先用旧 `proximityFuse` 块替换 radius，再拿同一个旧块去替换 timeOut；radius 改变后旧块已不存在（count=0）。仅当 radius 未变化时第二次替换才碰巧成功。
- 修复：radius 替换后重新读取 `proximityFuse` 块；无该块时明确报错。新增 5 项回归测试，并重建 exe/zip/release/portable。


## 2026-12-16 22:20 工具 v1.3.9：新建即落库 + LO 编辑器存 wm

- 点“新建”生成 wm 草稿并立即在左栏显示；点“新建方案”生成 lo 草稿并显示在新增的挂载方案库列表。
- 在 LO 编辑器添加挂点时，默认把该槽位的武器挂载（基础武器、变体、绑定、高级字段）同时保存到 wm 库；选择已有 wm 不重复创建，可取消勾选。
- 修复新建 wm 后武器下拉为空的问题，并让新变体默认文件名自动避开已有 wm。
- 8 项单元测试通过；GUI 冒烟测试通过。


## 2026-12-17 06:25 工具 v1.3.10：修复 entitlement 标准行冲突

- 现象：队列 `[wm_new_1, lo_24m]` 应用时报 `entitlement 已存在标准行: su_24m_tool_nt`；只应用 `wm_new_1` 时正常。
- 原因：06:14 捕获的基线 entitlement 里残留了上一次 lo_24m 工具层写入的 `su_24m_tool_nt` 行和 slot 4 `rdk_tsar_nt`；自定义 wm 不检查标准行，lo 方案检查时冲突。
- 修复：捕获基线与队列合成前剥离旧工具 entitlement 条目；`*_tool_nt` 行允许覆盖；恢复基础补丁集也清理；已修复当前 base（备份并恢复为干净哈希）。
- 验证：11 项单元测试通过；`[wm_new_1, lo_24m]` 队列生成成功；WOP 状态未变。当前运行中的 v1.3.9 窗口在 base 已修复后可直接重试应用队列。

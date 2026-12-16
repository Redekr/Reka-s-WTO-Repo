# 验证记录 — 2026-12-15

## 当前安装状态

- 游戏根：`E:\WarThunderOffline\0.9.6\WarThunderOffline`
- 客户端：2.61.0.11 / WOP 0.9.6
- GUI SHA256：`6a2190894f89c6268456b7f92ccbb16d80cf532cbd59e2f257d63441166f6aff`
- ACES SHA256：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
- WOP GUI：`images@1.0.0 → infantry@1.5.18-B → a6e@1.0.0 → nuclear-offline@1.0.2 → f16a-gui@1.0.4 → respawn@1.0.0 → ai-respawn@1.0.0 → loadouts-gui@1.0.2`
- WOP ACES：`f16a-aces@1.0.1 → loadouts-aces@1.0.0`
- 包装器：Kamchatka `71730f84...`、South Eastern City `28fe85a9...`、Archipelago `82a8ca5c...`（均含 `maxRespawns=-2`）
- 后端：`bots.py d17e7672...`、`modes.py 7e2876f8...`、`service.py 2737f7fa...`、`maps.py 7b3f58a0...`
- 数据：`weapon-entitlements.json d8e94f7c...`

## 已确认的日志证据

### 15:22 标准核战（修复前）

- `AI next life request`：life=0 27 次、life=1 15 次；无 life=2 请求。
- `AI maxRespawns actor=... life=2 value=-2` 发出，但随后无 `changeUnitAsyncImpl`。
- `AI life2 plan ... live=false` 63 次 → 原生 actor 第 3 条命被拒。
- 玩家在该局只用了不同飞机（f_16a→f_117→fa_18e），未验证同机；slotbar 仍可能因原生
  已使用状态把同机置为不可选。
- 结论：需任务级 `maxRespawns=-2`、后端自定义空战 AI 无限复用、slotbar 选择修复。

### 16:19 测试（发现 GUI 1.0.0 回归）

- 日志：`work/logs/2026_12_15_16_19_16__1928.log`。
- 错误：`AN ERROR HAS OCCURRED [the index 'bombguns_us_b61_5kt' (type='string') does not exist]`
  at `scripts/unit/initUnitWeapons.nut:178 addReqParamsByContainers`，unitName `f-105d`。
- 原因：GUI 1.0.0 的 B28 行 `sum_weapons.removeBlock("bombguns_us_b61_5kt")` 未删除参数
  （应为 `removeParam`），F-105D 上无 B61 组件；商店/科技树空军列表加载中断，截图显示
  空军页混入地面载具。
- 处理：GUI 1.0.1 全部改 `removeParam`；同时修复 F-16A 400kt 行残留。安装后已核对
  归档内 `blkgetters.nut` 中该字符串为 2 处 `removeParam`、0 处 `removeBlock`。

## 16:22 后待实机复测（尚未完成）

1. 启动游戏，进入科技树/商店：空军页正常、无 Squirrel 报错。
2. F-16CM / F-16CM PoBIT 的 B61 5/30/400kt 出现在标准/编辑挂载，阶段 3 可挂 400kt。
3. F-105D / F-111F 的 B28 1.45Mt 出现，阶段 3 可挂；投掷产生核爆。
4. 核战 AI 第 3 次阵亡后补位；自定义空战 AI 反复补位；玩家自定义房间重生次数仍受限。
5. 玩家同一架飞机死亡后可再次选择并部署。
6. 既有功能不回归：F-16A B61、nt_ 借用机、Kamchatka 出生点、≤31 bots 对局。

## 静态校验已完成

- `py_compile backend/bots.py` 通过；合成测试显示核战/自定义空战 AI 可连续推进到 life=4
  且不 `departed`。
- WOP GUI/ACES dry-run 与 install 通过；安装成员与 `release-new` 源逐字节一致。
- ACES 目标哈希 `1e9c17c0...`；GUI 安装哈希 `6a219089...`（WOP 重打包）。
- `manifest.json` 与 `checksums.sha256` 覆盖全部 payload；`install.ps1` 在安装后按
  哈希与 WOP 顺序校验。

## 待补

- 本次 1.0.2 修复后的实机日志与截图；测试通过后在本文件补记。


## 16:44 F-111F B28 出战报错

- 报错：`无法出战：无效的自定义挂载位置。` / `无法出战：无效的载具挂载预设。`
- 来源：`backend/weapon_entitlements.py`；`weapon-entitlements.json` 缺少新条目。
- 已补齐并验证 9 个标准/自定义用例（F-111F/F-105D B28、F-16CM/PoBIT B61、F-16A 自定义 B61）。
- 新数据 SHA `03949bbebb9f3af9d627fdec4b659dc50bbcc2710d55783e63b709719e07cb1d`；已写入运行目录并备份；需重启游戏生效。


## 16:40 / 16:53 实测与修复

- 16:40 局（进程 3120，日志 `2026_12_15_16_40_07__3120.log`）：
  - 212.59s / 221.04s F-111F B28 被拒：`无效的自定义挂载位置。` / `无效的载具挂载预设。`
    → 已补 `weapon-entitlements.json` 并写入；重启生效。
  - 253s 玩家改用 F-15EX；580s 阵亡后加载 `RespawnSpareWnd`（要求备用载具）。
    → `backups.nut requiresSpare()` 未排除核战；GUI 1.0.2 已修。
- 当前 GUI `6a219089...`，ACES `1e9c17c0...`，entitlement `03949bbe...`；
  WOP GUI 末尾 `loadouts-gui@1.0.2`。
- 待重启后实机复测：F-111F/F-105D B28 出战；核战同机复活无备用窗口；
  AI 第 3 条命；F-16CM/PoBIT B61。


## 17:4x 核弹/武器挂载工具 1.0.0 验证

- 工具路径：`nuke-thunder-planes/nuclear-loadout-tool/`；发布包：`payload/tools/NuclearLoadoutTool/`。
- 核心测试：`list-targets` 1453 机型；`list-weapons` 2141 武器文件；F-111F/F-15E 槽位分析成功。
- 多挂点 + 变体：F-15E 槽 2 B28 300kt（克隆 `us_b28` → `us_b28_300kt`，yield 300/radius 90/icon nuke） + 槽 3 AIM-9L；生成 ACES（模型 + 装载 blk + 变体文件，ops=3）、GUI（wpcost 行/组件/自定义挂载/标签，ops=2）和 entitlement 更新；WOP verify 通过。
- entitlement：生成后的标准行/自定义槽位通过 `weapon_entitlements.validate()`。
- GUI：Tk 界面加载机型、分析槽位、生成计划、打开/取消挂点对话框冒烟通过；打包 exe `--check` 通过。
- 运行中游戏检测：游戏在运行时安装请求被正确拦截（`gui/ACES/entitlement` 哈希保持 `6a219089...` / `1e9c17c0...` / `03949bbe...`，未改动任何文件）。打包进程枚举受限时改用窗口标题 `War Thunder ...` 识别。
- 待做：游戏退出后的安装/回滚端到端测试与实际游戏内加载新变体/多挂点出战；测试时游戏仍在运行，因此未执行安装。


## 18:0x 工具 v1.1.0：全武器/极端组合/缓存/安装回滚验证

- 缓存：`list-targets` 1453 机型（首次 2.0s → 缓存 0.46s）；`list-weapons` 2600 项（炸弹477/火箭683/容器905/吊舱76/副油箱277/助推器53/鱼雷102/水雷27）；全量模板预建 1665/1669 模型、1789 模板、约 112s、约 6MB；缓存后 `weapon-info` 0.42s。
- 极端 P-47D-25：槽 4 AIM-9L（trigger=`aam`，模板 F-15E/`aim_9l_default`，节点/发射器借用 1000lbs donor `pylon_bomb1`/`bomb1`）+ 槽 7 B28（`bombs`）。预设/装载/entitlement 生成正确；WOP verify 通过。
- 多类别 F-15E：AIM-9L + B28 + 610gal 副油箱 + 狙击手吊舱；trigger 分别 `aam`/`bombs`/`fuel tanks`/`targetingPod`；吊舱保留 `hasTargetingPod`；entitlement 标准/自定义 validate 通过；WOP verify 通过。
- 变体 F-15E 300kt B28 + AIM-9L：生成/entitlement validate 通过（此前 1.0.0 已验）。
- **安装/回滚端到端**（游戏退出时）：安装 P-47D 极端装载 → 备份 `nuke-tool-20261215-180500` → WOP 重建 ACES/GUI → ACES 哈希变为 `e2bb4a97...`、GUI `6f20f34f...`、entitlement `3f7babfb...`，entitlement 写入 `p_47d_tool_aim9l_b28_nt` 与槽 4/7；缓存自动失效（模板 0）。回滚 → GUI/ACES/entitlement 恢复为 `6a219089...` / `1e9c17c0...` / `03949bbe...`。
- GUI：P-47D-25 搜索/分析（14 槽含无 donor 槽）、极端计划预览、挂点对话框全部类别/模板信息/高级 trigger 冒烟通过；v1.1.0 exe `--check` 通过（缓存 1789 模板，gameRunning 正确）。
- 待实机验证：P-47D 上 AIM-9L 能否正常发射/命中、B28 投放；F-15E 四类混装实战；如异常保留日志与 tool-output。


## 19:0x 工具 v1.2.0：拆分/多绑定/F-15EX/指引/回滚修复验证

- 界面：Notebook 3 标签（开始/说明、武器挂载库、挂载方案）；默认开始页；每页步骤条；挂载库列表/编辑/绑定/方案保存加载/本地武器选择冒烟通过。
- 多绑定：O27 35kt（KB1→35kt）绑定 Q-5A 槽1 + P-47D 槽4；`weapon-deploy` 生成并安装，entitlement 只写 custom slots（无标准 presets）；回滚 8 文件恢复；GUI 本地武器挂载在“添加挂点”带入变体与 donor。
- F-15EX：新文本 BLK 转换后可分析 16 槽；GBU-53 容器自定义挂载绑定槽8，生成/安装/回滚成功；GBU-53 标准装载生成，WOP verify 通过。
- 方案库：保存 Q-5A O27 方案、加载并生成计划；测试方案已清理。
- 回滚修复：发现 v1.1.x 回滚未恢复 client-build.json/base-aces，导致后续安装 WOP 官方重建报错；已补齐备份/恢复（client-build.json、client-base/2.61.0.11/aces.vromfs.bin、mod-runtime registry/rebuild-state），并修复当前 manifest/底座；重测安装/回滚成功。当前 GUI/ACES/entitlement 恢复 `6a219089...`/`1e9c17c0...`/`03949bbe...`，base-aces `62058ae9...`，client-build 一致。
- 缓存：schema 4 全量预建（1789 模板）；KB1 模板刷新为 j_10a_killstreak/kb1_30kt；GBU-53 模板 F-15E/us_gbu_53_slot5。
- 待实机：O27 在 Q-5A/P-47D 的“编辑挂载”显示；F-15EX 新格式补丁在游戏内显示/装备；极端挂载发射/投放。


## 22:45 工具 v1.3.0：路径/后端/队列（非安装验证）

- 目录：以与游戏根分离的测试 WOP 目录验证核心 init / base 捕获 / 队列生成 / WOP state set；GUI 顶部双目录配置与 5 标签无头测试通过。
- 队列：只挂载 O27、只方案 Q-5A O27、挂载+方案三种组成均生成合并补丁（不同目标哈希）；WOP verify 通过；manifest、补丁包内无盘符绝对路径。
- 后端：拼装测试环境验证 12 文件状态检测、缺失恢复、Mod/config 合并保留额外项、回滚恢复缺失文件。
- 构建：v1.3.0 exe/zip 已构建，`--check` 通过（tool-check 无绝对路径）；缓存 1789 模板已预热。
- 当前游戏/WOP 未在本次中修改；真实游戏队列应用、恢复基础补丁、后端更新和游戏内显示待实机验证。


### v1.3.0 实机队列应用尝试记录（2026-12-16 07:55）

- 真实环境已成功捕获基线（GUI 699efbaf... / ACES 1e9c17c0...）并生成 O27 合并补丁（不安装）。
- `queue-apply` 尝试安装时，WOP 因“游戏日志刚刚还在写入（0.9 秒前）”拒绝（游戏刚启动）；工具按设计恢复备份，没有留下队列补丁（GUI/ACES/WOP 状态/entitlement 恢复到 07:55 备份）。
- 之后游戏运行期间游戏侧资源重建使当前 ACES 变为 deed18b1...，并修改了 Mod 哈希，WOP lastOutput 仍是 1e9c17c0...；新工具会检测为 ACES 不一致/基线失效。需游戏退出后恢复一致状态再复测 `queue-apply`、`patch-restore-base`、`backend-apply`。


## 13:10 工具 v1.3.1：队列性能/进度验证

- 同一测试基线下，2 项队列生成从 178 秒降到 6.4 秒；单项/多项不再逐项整包打包；缓存保持 1787 模板。
- 生成的合并补丁通过 WOP verify；用 WOP `merge_patches` 验证 GUI/ACES 应用成功（不安装游戏）。
- GUI 无头测试：后台生成 + 进度文本更新；执行完成后无阻塞。
- 队列应用仍走 WOP ACES 官方重建（并在界面上显示阶段进度）；应用/恢复基础补丁后真实结果待游戏退出后再测。


## 14:40 工具 v1.3.2：状态文案与缓存验证

- 当前环境基线有效（14:23 捕获，Mod 只剩 config.json；四个 Mod zip 主动卸载不算错误）；WOP GUI/ACES/game 一致。
- 状态页修正：未启用的自带基础补丁显示“工具自带备用，可忽略”，不再误报缺失；当前“步兵 + 合集”启用项正常显示。
- 缓存：模板 1789 在 ACES/GUI 签名变化后仍保留；v1.3.2 exe --check 显示 templates=1789 complete=True。
- 本次未修改游戏/WOP 状态。


## 15:00 工具 v1.3.3：基础补丁集验证

- payload manifest 已改为四个合并补丁（GUI 2、ACES 1、game 1）；sha256 与综合包一致，工具内已内置文件。
- 当前 WOP 启用为空集，patch-status 将四个显示为“未启用（备用）”，不再报文件缺失；队列基线因 WOP 集合变化而失效，需重新捕获或先恢复四件套。


## 15:35 工具 v1.3.4：目录整理

- 当前 nuclear-escalation-mode、nuke-thunder-planes、nuclear-combined-20261215-2012、nuclear-loadout-tool 已迁到 `redekr's fix/Reka's Nuke Thunder/`；旧修复/预览/备份/发版包移入 `_archive/`。
- 工具 v1.3.4 的 workDir 已改为 `Reka's Nuke Thunder/nuclear-loadout-tool`；env-status 验证路径正确。
- WOP-PatchLoader 2.1 与 ai-loadout-control 等通用目录保持在根位置。当前 WOP 启用列表为空，基线失效；需恢复四补丁或重新捕获。


## 19:00 工具 v1.3.5：便携运行数据与 WOP 2.2.0 真实应用

- 新工具目录 `C:\Users\Lenovo\Desktop\NuclearLoadoutTool-1.3.5`，runtime 在工具目录内；base 18:38 捕获有效。
- WOP 2.2.0（嵌套于 WOP-PatchLoader\2.2.0）应用队列 `lo_24m` 成功；target GUI 219d278396af…，ACES 4d0bbb51b6db…；状态 active，dirty=false。
- WOP 2.2.0 GUI sync 会注入 metadata；旧预打包哈希比对会误报；v1.3.5 改用 lastOutputSHA256 校验后通过。


## 19:30 工具 v1.3.6：显示名语言补丁验证

- 生成 `nuclear-loadout-tool-active-lang` 补丁，WOP verify 通过；合并后可读出 `weapons/rdk_tsar` 与 `/short` 两行。
- 当前游戏运行中，未写入游戏；退出后用 v1.3.6 重新应用队列验证游戏内名称。
- v1.3.6 包含显示名字段与便携 runtime；WOP 2.2.0 的 GUI 元数据注入校验仍为 lastOutput 方式。


## 21:05 工具 v1.3.7：修复验证（离线/只读）

- exe 构建 v1.3.7 成功；`--check` 返回 ok=true，模板缓存 1789。
- 当前 WOP 状态：GUI 仅步兵补丁、ACES 空、game 步兵补丁；与 runtime base 四补丁快照不一致 → base 校验报 GUI 非工具补丁集合不同。游戏进程已退出，WOP GUI 仍打开。
- 离线生成：直接生成 q_5a（含变体）6.57 秒；二次计划 0.93–1.01 秒；queue-build 10.74 秒（含语言补丁）；直接部署生成 10.56 秒。生成前后 WOP `patches.json` SHA 未变化。
- 直接生成输出补丁经 WOP `merge_patches` 对当前 ACES/GUI 与 lang 基线合并成功；lang 补丁含 `weapons/us_b61_400kt`、`weapons/rdk_tsar` 及其 `/short` 行。
- v1.3.7 的 queue-apply/恢复基础补丁需在恢复四补丁基线后复测；当前未写入真实游戏/WOP。


## 22:10 工具 v1.3.8：近炸半径+引信时间保存热修

- 复现：以 `wm_o27_35kt`（radius 45 / timeOut 10）把 radius 改为 400 调用 `resolve_mount_weapon`，修复前报 `replacement target not unique: count=0`；修复后输出 radius 400 / timeOut 10。
- 回归：`tests/test_apply_variant.py` 5 项全部通过（双改、只改 radius、只改 timeOut、缺 proximityFuse 报错、当量修改）。
- v1.3.8 exe 重建、`--check` 通过；release manifest/checksums、release zip、portable zip 更新。


## 22:20 工具 v1.3.9：新建即落库与 LO 自动存 wm

- 单元测试 8 项通过（近炸 5 项 + 草稿 3 项）。
- GUI 冒烟（系统 Python/Tk，临时工具副本）：新建 wm 后左栏 2→3 且当前为 wm_new_1；新建 lo 生成 lo_new_1；方案库点击加载 lo_24m 成功；LO 编辑器自动存 wm 生成 wm_kb1_lo 并写入变体文件；草稿队列校验拒绝。
- 未修改真实游戏/WOP。


## 06:25 工具 v1.3.10：entitlement 标准行冲突修复

- 复现环境：base 06:14 含旧工具行 `su_24m_tool_nt` 与 slot 4 `rdk_tsar_nt`；队列 `[wm_new_1, lo_24m]` 报错。
- 修复：移除 base 旧工具行（备份 `runtime/base/weapon-entitlements.json.pre-tool-strip-20261217-0622`，hash 恢复 03949bbebb9f，base valid=true）；新代码对捕获/合成/恢复基础补丁集清理旧工具 entitlement。
- 验证：11 项测试通过；当前 v1.3.9 旧核心 + 修复后 base 生成 `[wm_new_1, lo_24m]` 成功；新核心对污染 base 生成成功；WOP state 未变化。真实 apply 由用户重试或后续验证。

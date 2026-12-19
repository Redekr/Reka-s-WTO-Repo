## 2026-12-19 21:35 — 工具 v1.3.18

- 整机挂载新增“新建整机预设（保留原预设）”模式（默认）：克隆基准整机预设结构到新 `weapon_presets` 条目 + 新 `weaponPresets/<name>.blk`，替换目标武器，新增 entitlement 行，GUI 显示名；原预设及其解锁要求保留。
- 保留“覆盖所选现有预设”模式；新预设名自动生成/可改；数量/发射器结构继承基准；仅本地 wm。
- 验证：I-153 RBS-82×8 → 新 `I153_R73_x8`、Tu-4 4×FAB-3000 → 新 `tu4_china_1xb41`，原预设保留，WOP verify 通过；覆盖模式回归通过。

## 2026-12-19 21:15 — 工具 v1.3.17

- 修复“武器挂载库”搜索/类别无结果：`self.weapons` 启动时未加载，`lib_filter_weapons()` 直接 return；现改为为空时先 `ensure_weapons()`；`mount_tab_refresh()` 也会预加载并填充模板下拉。
- 验证：自动加载 2608 模板；搜索 `73` → 12 个、`b61` → 4 个。

## 2026-12-19 06:10 — 工具 v1.3.16

- 修复 `database disk image is malformed`（SQLite 缓存损坏）：`_cache_connect` 打开时 `PRAGMA quick_check`，损坏时自动将 `cache/loadout-cache.sqlite` (+wal/shm) 改名为 `.corrupt-<时间>` 并重建缓存，写 `cache/recovery.log`；不再弹“加载失败”。
- 损坏缓存仅影响查询加速，wm/lo/基线/备份/游戏文件不受影响。
- 新便携包不复制 `cache` 目录，避免旧工具/SQLite 打开时拷贝造成 WAL 不一致。
- 验证：真实损坏 12.5MB 缓存自动恢复，`cache-info` 0.58s、`list-targets` 2.52s 成功；生成 `.corrupt-20261219-060550` 与 `recovery.log`。

## 2026-12-18 22:40 — 工具 v1.3.15

- 标准行冲突处理：`_strip_tool_entitlement` 自动清理残留的 `_tool_`/`_tool_nt` 行与 applied 记录行（修复 `q_5a_tool_o27_nt` 这类 entitlement 冲突）；真正冲突返回结构化 `conflict`。
- GUI 在队列应用/生成、方案生成/安装时弹出“标准行冲突”，允许手动强制覆盖；强制重试会覆盖 entitlement 行、模型 `weapon_presets` 同名行与 `weaponPresets/<row>.blk`，仍走备份/回滚；拒绝则不改游戏。支持 `forceStandardRow` CLI/队列参数。
- 验证：无 force 返回 conflict；force 构建/WOP verify 通过；15 项队列 apply 152s 成功并回滚；GUI 弹窗/重试冒烟；38 项测试通过。

## 2026-12-17 17:45 — 后端热修：陆战历史自定义挂载 Unknown custom spawn weapon

- `backend/ai_loadout_compat.py`：`install_spawn` 包装 `weapon_multiplier`，从 `weapon-entitlements.json` 读取该机型已登记的自定义武器组件，为 custom loadout 补最小合成定义与容量；未登记组件仍报 `Unknown custom spawn weapon`。修复 F/A-18E 等自制 B61 挂载在陆战历史无法重新出战（空战正常）；F-15EX 同样适用。
- 同步 live backend、`data/ai-loadout-compat.json` hash、控制器 4.11.20 `payload`/`release`/zip（备份 `.bak-custom-spawn-20261217`，sha256 更新）；新增 `tests/check_custom_spawn_weapons.py`。
- F-15EX 存档：`custom9` 名为 `B61` 实为 30kt；`custom10`（0.5kt）原“编组方案 #11”已改名为 `B-61 0.5kt`（备份 `f_15ex.blk.bak-name-b61-20261217`）。
- 详见 `HOTFIX-custom-spawn-20261217.md`；工具 1.3.14 本身无需重装，重启游戏/控制器后生效。

## 2026-12-17 13:55 — 工具 v1.3.14

- 挂载方案编辑器新增“整机挂载”：支持 Tu-4/B-29/B-17G/IL-28/nt_b_52h/tu_4_killstreak 等只靠模型 `weapon_presets` 定义挂载的机型；选择现有整机预设→目标武器→本地 wm，整体替换预设文件与模型 weaponConfig 中的对应武器，保留数量/原预设名，移除解锁要求并清空 entitlement 要求；方案可保存、复制、生成补丁、安装、入队。
- 修正对 B-52H 的说明：B-52H 的 2–4 号内置弹舱本身是 `WeaponSlot`（external:false），继续使用“添加挂点”。
- 新增“停止（无损）”：顶部与队列页按钮；覆盖队列生成/应用、方案生成/安装、自定义挂载部署/安装。生成阶段快速中止；应用阶段在当前 WOP 步骤结束后自动恢复备份，不保留半成品，队列保持待应用。CLI 支持 `--cancel-file`/`NUKE_TOOL_CANCEL_FILE`。
- 验证：Tu-4 China `tu-4_china_4xfab3000` ×4 替换 `wm_b41` 的整机队列生成/应用成功并回滚；预置取消与 ACES 重建中取消均验证游戏哈希/WOP 状态恢复；GUI 队列生成取消 1.1s 返回 cancelled。
- 新增 `tests/test_whole_and_cancel.py`（4 项）；全部 35 项测试通过。

## 2026-12-17 13:15 — 工具 v1.3.13

- 新增字段值目录（可搜索选择 + 手动兜底）：首批武器当量（yield）、炸药类型（explosiveType）、炸药装药量（explosiveMass）、引导方式（guidanceType）、爆炸效果（explosionEffect）、地面/水面碰撞爆炸效果（groundCollisionEffect/waterCollisionEffect）。
- 目录扫描当前 ACES 4,650 个武器 BLK，按字段域归并为 28 字段 / 1,398 值，缓存 `field-catalog.json`（~265KB）；后台刷新、签名过期提示。
- 收藏区目录字段带“选择”按钮（搜索/次数/示例武器）；变体区新增“选择当量…”；完整字段编辑支持“选择目录值…”；仍可手动输入。
- 新增 `VALUE_CATALOG_SPECS` 注册表作为后期扩充接口；默认收藏扩充并自动迁移旧列表格式。
- 新增 `tests/test_field_catalog.py`（3 项）；全部 31 项测试通过。

## 2026-12-17 12:45 — 工具 v1.3.12

- 新增“完整 BLK 字段编辑”：列表 + 输入框编辑变体所有标量字段（含嵌套块），支持搜索、修改、删除、在现有父块新增字段；存为 `fieldEdits` 并应用到 BLK 副本，不改基础武器。
- 新增“常用 BLK 字段收藏”：完整编辑里收藏字段后固定显示在主编辑器输入框；收藏存 `field-favorites.json`；默认预置 rocket/bomb 的 explosiveType/explosiveMass/warheadMass/explosionEffect。
- 新增 wm/lo 副本：武器挂载“复制”与挂载方案“复制方案”，自动生成新 ID / 变体文件名，原件不变。
- 字段编辑与核转换/常规变体字段兼容；fieldEdits 生效时按最终 BLK 解析 yield/nuclear/mass/icon，避免旧界面值覆盖。
- 新增 `tests/test_field_edits.py`（5 项）；全部 28 项测试通过。AIM-54C TNT 字段编辑（explosiveMass=5000、删 explosiveType、加 hitPowerMult=1）生成补丁并通过 WOP verify（未安装）。

## 2026-12-17 07:55 — 工具 v1.3.11

- 新增 wm/lo 资料库 ID 修改：自动补 `wm_`/`lo_` 前缀且不重复；同步方案 `libraryId`、队列与 applied 状态；保持 clean/dirty；失败回滚。
- 新增非核 → 核战斗部变体：支持炸弹/制导炸弹/火箭弹/空空/空地导弹；写入 yield、核图标、pressureDamage、核 hitPower 字段并移除常规 explosive 字段；炸弹自动补近炸块；当量自动换算 weaponDamage，质量不变。
- 修复挂点编辑器旧挂载 donor 读取 `raw` 未定义的 NameError。
- 新增 rename/conversion 测试共 11 项；全部 22 项通过；Kh-59M 转换补丁通过 WOP verify（未安装）。

## 2026-12-17 06:25 — 工具 v1.3.10

- 修复 `entitlement 已存在标准行: <row>`：当基线与/或当前 entitlement 残留上一次工具队列写入的标准行/槽位时，清掉旧工具行后再合成；允许覆盖 `*_tool_nt` 标准行。
- 捕获基线、队列合成、恢复基础补丁集均会清理工具写入的 entitlement 条目；当前污染基线已恢复为干净快照（移除 `su_24m_tool_nt` 与 slot 4 `rdk_tsar_nt`）。
- 新增 `tests/test_entitlement_cleanup.py`（3 项）；全部 11 项测试通过。修复版队列生成 `[wm_new_1, lo_24m]` 实测通过且未改 WOP 状态。

## 2026-12-16 22:20 — 工具 v1.3.9

- 新建 wm 立即写入 library/weapons 并显示在左栏（wm_new_N 草稿），选择基础武器并保存后转正；草稿不进入队列/方案。
- 新建 lo 立即写入 library/loadouts（lo_new_N 草稿），挂载方案页左栏新增方案库列表；需先选择机型；草稿不进队列。
- LO 编辑器添加/编辑挂点时默认同时保存到 wm 库（含变体文件、当前机型槽位绑定、高级字段）；选择已有本地挂载不重复创建，可取消勾选。
- 修复新建 wm 后基础武器下拉未刷新/列表为空的问题；变体默认文件名自动避开已有 wm。
- 新增 `tests/test_drafts.py`（3 项），全部 8 项纯函数测试通过；GUI 冒烟验证 wm/lo 新建、wm 保存、方案库加载、LO 自动存 wm。

## 2026-12-16 22:10 — 工具 v1.3.8

- 修复变体编辑器同时保存近炸半径（radius）和引信时间（timeOut）时报 `replacement target not unique: count=0` 的问题；第二次替换现在重新读取被第一次修改后的 proximityFuse 块。
- 武器没有 proximityFuse 块时明确报错，不再静默忽略。
- 新增纯函数回归测试 `tests/test_apply_variant.py`（5 项）。

## 2026-12-16 21:05 — 工具 v1.3.7

- 语言：基础合集 `us_b61_400kt` 显示名 `B61 400kt`；语言补丁只按当前队列/直接安装生成；保留官方已有语言键；空队列/替换/恢复基础补丁重建；基线按客户端版本刷新；备份/回滚包含 lang；捕获基线不再被工具语言补丁阻塞。
- 补丁与校验：生成-only 不再写固定 active 文件；应用/安装前备份 `runtime/patches`；补丁原子写入；失败回滚恢复 active patches、lang、WOP 状态与状态文件；基础快照哈希与 WOP 当前状态参与校验；捕获基线要求游戏退出；WOP 工具补丁旧路径自动迁移。
- 编辑器：新增“新建方案”，保存已加载方案可覆盖/另存；修复 ShowNodes 字符串拆字；分析失败可重试；绑定搜索清旧选中；删除库项同步移出队列；保存/删除刷新队列；未保存方案直接生成也带语言补丁。
- 并发与性能：预览、直接生成/安装、部署自定义挂载、捕获/恢复基线、回滚、预建缓存均后台执行；队列/预建/预览期间阻止冲突写操作；关闭窗口保护；预建线程不再读 Tk。ACES 成员/文本缓存 + 直接生成内存虚拟目标补丁；计划二次约 1 秒，直接生成约 6.6 秒（原约 12 秒/78 秒），自定义挂载生成约 10.6 秒。
- 发布：`install.ps1` 自动查找 WOP 根/版本子目录并备份实际状态；release manifest/payload 更新到 1.3.7。

## 2026-12-16 19:30 — 工具 v1.3.6

- 自定义武器显示名写入 lang 语言包；编辑器字段与游戏内名称对应；备份包含 lang。
- WOP 2.2.0 兼容和便携 runtime 保持。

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

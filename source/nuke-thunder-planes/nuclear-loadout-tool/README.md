# 核弹/武器挂载工具 v1.3.18

适用于 War Thunder Offline 0.9.6（客户端 2.61.0.11）的挂载编辑器：手动指定游戏根目录与 WOP-PatchLoader 目录，编辑/部署武器挂载与挂载方案，并在同一界面检测和维护 WOP 补丁与后端文件。

> 首次使用先看界面第一个标签“**开始 / 使用说明**”。

## v1.3.18：整机挂载支持“新建整机预设”（保留原预设）

### 之前的限制

- v1.3.14–v1.3.17 的“整机挂载”是**覆盖式**：只能选一个现有整机预设（如 I-153 的 `I153_m62_rockets_rbs`），把其中一类武器替换掉；原预设名保留，原武器内容被覆盖。
- 所以不能在不改动原预设的情况下新增一个整机挂载行。

### v1.3.18 新增：新建整机预设

- “整机挂载…”对话框默认改为 **“新建整机预设（保留所选预设）”**：
  - 选一个基准整机预设（如 `I153_m62_rockets_rbs`，8×RBS-82）；
  - 填“新整机预设名”（默认按基准预设+目标武器生成，可改，如 `I153_R73_x8`）；
  - 选目标武器 → 选本地 wm；
  - 确定后生成新 LO 方案；保存/生成/安装/入队均按新预设走。
- 生成内容：
  - 模型 `weapon_presets` **新增**一条 `preset`（克隆基准预设的武器数量/发射器/挂点/iconType/weaponConfig/tier 等结构，替换目标武器，移除解锁要求）；
  - 新增 `gamedata/flightModels/weaponPresets/<新预设>.blk`；
  - entitlement 新增该预设行（要求清空/继承基准）；**基准预设行、解锁要求、预设文件全部保留**；
  - GUI `weaponryvisual` 为新预设行设置显示名（用方案“显示名”）。
- 仍保留 **“覆盖所选现有预设”** 单选项（原行为）。
- 当前限制：
  - 新预设的武器数量/发射器结构克隆自基准预设，不能改数量；
  - 只能用本地 wm；新预设名会规范化为小写字母/数字/下划线；
  - 新预设行能否被游戏挂载界面正确列出/显示名是否完全生效，尚未在游戏内实测（补丁 WOP verify 通过；不与原预设冲突）。
- 实测样例：
  - I-153 China：基准 `I153_m62_rockets_rbs`（8×RBS-82）→ 新预设 `I153_R73_x8`（8×R73）；原 RBS-82 预设及 LaGG_ro-82 解锁要求保留；
  - Tu-4 China：基准 `tu-4_china_4xfab3000` → 新预设 `tu4_china_1xb41`（4×B28），原 4×FAB-3000 及 `bd-4_bc` 要求保留。
  - 两者 ACES 补丁均新增模型 preset 条目 + 新 preset 文件，WOP verify 通过；旧“覆盖”模式也重新验证通过。

## v1.3.17：武器挂载库搜索/类别无结果修复

### 现象

- 打开“① 武器挂载库”，在搜索框输入（如 `73`）或切换类别后，“武器模板”下拉为空，提示“先选类别”。
- 但此时武器库实际有 2608 个模板（如 `73` 应匹配 12 个，`b61` 应匹配 4 个）。

### 原因

- 启动时只刷新了左侧已保存武器挂载列表；`self.weapons` 武器模板列表要等到“选中一个已有挂载/新建/添加绑定”时才通过 `ensure_weapons()` 加载。
- 搜索框/类别变更触发 `lib_filter_weapons()` 时，`self.weapons` 为空，函数直接 `return`，所以下拉保持空白。
  - 不是搜索语法问题，也不是游戏武器数据缺失；点击任意已有挂载或“新建”后原本就能加载出来。

### 修复

- `lib_filter_weapons()` 在 `self.weapons` 为空时先调用 `ensure_weapons()` 再过滤；若加载失败则清空下拉并返回，不再静默空白。
- `mount_tab_refresh()` 刷新挂载库后预加载武器模板并立即填充下拉；进入“武器挂载库”不再需要先选挂载。
- 已验证：
  - 打开武器挂载库自动加载 2608 个模板，下拉立即有值；
  - 搜索 `73` → 12 个（`RS Plab 350m 73`、`AT 730 Aasm...` 等）；
  - 搜索 `b61` → 4 个（`B61`、`B61 30kt`、`B61 5kt`、`RDK Us b61 500t Variant`）。
- 搜索匹配范围：显示名 `name`、内部 `stem`、ACES 路径 `member`；不匹配中文类别名（类别请用上方下拉）。

## v1.3.16：SQLite 缓存损坏自动恢复

### “database disk image is malformed”是什么

- 这是 **SQLite 缓存数据库**损坏的报错，不是游戏、武器/挂载库或方案数据损坏。
- 文件位置：工具目录 `cache\loadout-cache.sqlite`（加速 ACES 模型/武器/模板查询的缓存）。
- 常见诱因：在旧工具运行、SQLite/WAL 尚未关闭时复制 `cache` 目录（如便携包打包/拷贝），或异常退出、断电、磁盘故障。
- 该缓存可以完全重建；你的 `library\`（wm/lo）、`deployment.json`、`runtime\`（基线/备份）、游戏文件不受影响。

### v1.3.16 修复

- `_cache_connect()` 增加 **打开时 `PRAGMA quick_check`**；如果损坏或查询报 `sqlite3.DatabaseError`：
  - 将损坏的 `loadout-cache.sqlite`（以及 `-wal`/`-shm`）改名为 `loadout-cache.sqlite.corrupt-<时间>` 备份；
  - 记录到 `cache\recovery.log`；
  - 自动新建空缓存，后续命令正常重建，不再弹“加载失败”。
- 你的旧损坏缓存不会被删除，会保留为 `.corrupt-*` 供排查（确认无用后可手动删除）。
- 新便携包不再复制 `cache` 目录（避免把未关闭的 SQLite/WAL 直接拷出）；首次启动会自动重建缓存（目标/武器列表约 2–3 秒，模板缓存按需重建）。

### 已验证

- 用真实损坏的 12.5MB `loadout-cache.sqlite` 复制测试：`cache-info` 0.58s 自动恢复并成功；`list-targets` 2.52s 成功；生成了 `.corrupt-20261219-060550` 与 `recovery.log`。
- 之前的 v1.3.15 标准行冲突、v1.3.14 整机挂载/无损停止、v1.3.13 字段目录等功能不变。

## v1.3.15：标准行冲突清理 + 手动强制覆盖

### 问题

- 应用队列时可能报：`entitlement 已存在标准行: q_5a_tool_o27_nt`（或 `标准挂载行已存在` / `装载预设文件已存在`）。
- 原因有两类：
  1. 旧工具行/旧队列行残留在基线 entitlement 中（例如名字含 `_tool_` 但不以 `_tool_nt` 结尾，旧清理规则漏掉）；
  2. 真正与模型 `weapon_presets` 的标准行或 `weaponPresets/<row>.blk` 冲突。

### 修复

1. **自动清理旧工具行**：`_strip_tool_entitlement()` 现在同时移除 `_tool_` 行、`_tool_nt` 行，以及 applied 记录中对应的 `unit/row`；`q_5a_tool_o27_nt` 这类残留会在合成队列时自动从沙盒 entitlement 清理，不再阻断队列应用。
2. **真正冲突时手动强制覆盖**：
   - 核心在 entitlement / 模型标准行 / 装载文件冲突时返回结构化 `conflict`（`type/unit/row`），不再只是普通错误；
   - GUI 在队列应用、队列生成、方案生成/安装收到 `conflict` 时弹出“**标准行冲突**”提示，说明机型/行名/冲突类型；
   - 点“是”会以 `forceStandardRow=true` 重试：
     - 覆盖 entitlement 中的该行与旧 slot 映射；
     - 替换模型 `weapon_presets` 中同名 `preset` 条目；
     - 覆盖/新增 `gamedata/flightmodels/weaponPresets/<row>.blk`；
     - 仍按正常流程创建备份，失败可回滚；
   - 点“否”则取消，不改游戏、不改队列；如果强制重试后仍冲突，显示原始错误，不会循环弹窗。
3. CLI 也支持：`build`/`install` 的 spec 可带 `"forceStandardRow": true` 或 `_options.forceOverwriteStandardRow`；`queue-build`/`queue-apply` payload 可带 `"forceStandardRow": true`。

### 验证

- 当前 `lo_q_5a_o27` / `q_5a_tool_o27_nt` 冲突：直接规划无 force 时返回 `conflict.type=entitlement_standard_row`；force 时规划/构建成功，补丁包含模型行、loadout 文件与 entitlement 更新，WOP verify 通过。
- 当前 15 项队列 `queue-apply`：自动清理旧 `q_5a_tool_o27_nt` 后成功（152.0s），随后已 `rollback` 恢复测试前哈希。
- 新增 `tests/test_conflict_force.py`（3 项）；全部 **38 项测试通过**。
- GUI 冒烟：冲突时弹窗、确认后以 `forceStandardRow` 重试、拒绝时不重试、已 force 后不循环弹窗。

## v1.3.14：挂载方案编辑器支持“整机挂载” + 应用补丁无损停止

### 1) 整机挂载（Tu-4 / B-29 / B-17G / IL-28 等内置弹舱机型）

- “② 挂载方案”工具栏新增 **“整机挂载…”**。它编辑的是模型 `weapon_presets` 里的**整机预设**，不是 `WeaponSlots` 槽位。
- 流程：选择机型 → “整机挂载…” → 选一个现有整机预设（如 `tu-4_china_4xfab3000`）→ 选要替换的武器类型 → 选一个本地武器挂载（`wm_*`）→ 确定 → 保存方案 / 生成补丁 / 生成并安装 / 加入队列。
- 补丁会同步修改：
  - 模型 `weaponConfig` 里的武器 `blk` 和 `iconType`；
  - `gamedata/flightModels/weaponPresets/<preset>.blk` 中的全部对应 `Weapon`；
  - 移除该预设的 `reqModification` 并把 entitlement 中该预设的要求清空；
  - 如需生成新变体，加入 `library\weapons\files\` 的变体 BLK；
  - GUI 里该预设的显示名（用方案的“显示名”）。
- 数量与预设名保留：例如 `4×FAB-3000` 的 4 枚炸弹会全部换成所选挂载的 4 枚；游戏里仍显示原预设名（`weaponryvisual` 改为你的显示名）。
- 与 B-52H 的区别：B-52H 的 2–4 号内置弹舱在模型里是 `WeaponSlot`（`external:false`），继续用“添加挂点”；只有 Tu-4/B-29/B-17G/IL-28/`nt_b_52h`/`tu_4_killstreak` 这类**只靠 `weapon_presets` 定义整机挂载**的机型才需要“整机挂载”。
- 当前限制：
  - 只能替换整机预设中某一类武器的**全部数量**，不能改数量或新增整机预设行；
  - 只能选**本地武器挂载**（要使用基础武器，可先建一个不变体的 wm）；
  - 预设文件里没有、只在 `weaponConfig` 中出现的备用武器不列为可替换；
  - 同一 `weaponPresets/*.blk` 若被多个整机预设共用，替换会同时影响它们。
- 已验证（未安装到你的游戏）：Tu-4 China `tu-4_china_4xfab3000` × 4 替换为 `wm_b41` 的 B-41 变体；ACES 补丁修改模型 + 预设文件 + 变体，GUI 补丁改显示名；`queue-build` 与 `queue-apply` 成功，随后已回滚恢复原状。

### 2) 应用补丁阶段“无损停止”

- 顶部新增全局 **“停止（无损）”**（队列页也有同名按钮）；在以下操作进行中可用：
  - 队列：生成合并补丁、应用队列；
  - 挂载方案：生成补丁、生成并安装；
  - 武器挂载库：生成/安装自定义挂载。
- 语义：
  - **生成/准备阶段**（尚未备份、尚未写游戏）：尽快中止，不产生备份、不修改游戏、队列/方案/库保持不变。
  - **写入/应用阶段**：停止信号在安全点生效；当前正在执行的 WOP 步骤会先结束（例如 ACES 重建约 1–2 分钟），随后**自动恢复应用前备份**（GUI/ACES/LANG、WOP 状态、entitlement、active patches），不保留半成品，队列保持“待应用”。
  - 停止过程中界面会显示“已请求停止：等待当前步骤结束，随后无损回滚…”。不是在 WOP 子进程中途强杀，因此不是即时中断；但不会留下半装状态。
- 实现：GUI 写入 `tool-cancel.flag` 并通过 `NUKE_TOOL_CANCEL_FILE` 传给核心；核心在 `_progress`、构建队列/合成、WOP 各步骤之间检查；CLI 也支持 `--cancel-file` 或同名环境变量。
- 验证：
  - 预置停止信号时 `queue-apply` 与 `install` 立即返回 `cancelled`，游戏文件哈希不变；
  - 在 `queue-apply` 的 ACES 重建阶段写入停止信号：155.9 秒后返回 `cancelled`，ACES/GUI/LANG/entitlement 及 WOP `patches.json` 全部恢复为操作前哈希；
  - GUI 在队列生成阶段停止：1.1 秒返回 `cancelled`，未改动游戏；
  - 回滚操作本身不允许停止（避免回滚一半）。
- 注意：停止期间若游戏崩溃/断电等外部故障仍可能造成未完成状态，之后可点“回滚最近备份”。

### 3) 测试

- 新增 `tests/test_whole_and_cancel.py`（整机方案存储/复制/校验、停止信号、整机 GUI 标签）；全部 **35 项测试通过**。

## v1.3.13：字段值目录（搜索选择）+ 后期可扩充

### 首批接入的字段（可搜索选择，也可手动填写）

| 类别 | 字段路径 | 目录值数量（示例） |
|---|---|---|
| 武器当量 | `rocket.yield` / `bomb.yield`（合并） | 12：0.5、5、10、30、35、100、400、1200、1450、1600、25000、50000 |
| 炸药类型 | `rocket.explosiveType` / `bomb.explosiveType` / `bullet.explosiveType` / `torpedo.explosiveType` | 火箭 55、炸弹 43、子弹 58、鱼雷 8 |
| 炸药装药量 | `rocket.explosiveMass` / `bomb.explosiveMass` / `bullet.explosiveMass` / `torpedo.explosiveMass` | 火箭 248、炸弹 218、子弹 541、鱼雷 56 |
| 引导方式 | `rocket.guidanceType` / `bomb.guidanceType` / `bullet.guidanceType` / `torpedo.guidanceType` | 火箭 6：ir/laser/optical/radar/saclos/sns；炸弹 3 |
| 爆炸效果 | `rocket.explosionEffect` / `bomb.explosionEffect` / `bullet.explosionEffect` / `torpedo.explosionEffect` | 火箭 12、炸弹 3、鱼雷 2（火箭/炸弹合并选择） |
| 地面碰撞/爆炸效果 | `*.groundCollisionEffect` | 火箭 23、炸弹 7、子弹 39、鱼雷 1 |
| 水面碰撞/爆炸效果 | `*.waterCollisionEffect` | 火箭 16、炸弹 7、子弹 21、鱼雷 1 |

- 目录从当前合并 ACES 的全部武器 BLK 扫描生成：4,650 个文件；按字段域归并后 **28 个字段 / 1,398 个值**，缓存为工具目录 `field-catalog.json`（约 265KB）。
- 生成一次约 2 分钟；已随包附带缓存。游戏/Mod 更新后可点“刷新字段值目录”后台重建；缓存过期会提示。
- 使用方式：
  - 主编辑器“常用 BLK 字段（收藏）”里，目录字段行带 **“选择”** 按钮（如 炸药类型 / 装药量 / 引导方式 / 爆炸效果 / 地面/水面效果），点开为**搜索 + 列表**，显示值、使用次数、示例武器；选中后填入。
  - 变体区新增 **“选择当量…”**：打开目录选择当量；常规武器选择后会自动勾选“转换为核战斗部”。
  - 完整 BLK 字段编辑里，选中目录字段后“选择目录值…”可用。
  - 所有选择都可手动覆盖；目录只是建议，不阻止自定义/新 Mod 值。
  - **爆炸效果相关**首批包含 `explosionEffect`、`groundCollisionEffect`、`waterCollisionEffect`；其他如 `ricochetEffect` 可在注册表里加一行后刷新。
- 默认收藏同步扩充：`rocket.yield/explosiveType/explosiveMass/guidanceType/explosionEffect/groundCollisionEffect/waterCollisionEffect` 与 `bomb.*` 对应项；旧 `field-favorites.json`（列表格式）会自动迁移并补齐新默认项（一次性）。
- **后期扩充接口**：核心 `VALUE_CATALOG_SPECS` 是唯一注册表；新增字段只需加一条 `{id,label,keys,kind,paths,mergePaths?,defaultFavorites?}`，再刷新目录（`field-catalog refresh` / GUI 按钮）并重启 GUI；完整字段编辑的“选择目录值”与收藏区的“选择”会自动支持该字段。
- **说明**：已转换的核 AAM 在转换时移除了 `explosiveType`/`explosiveMass`，收藏区默认不显示；若要做 TNT 实验，请新建 wm 选常规 AAM（不勾核转换）。`rocket.yield`/`bomb.yield` 合并目录只含游戏现有/常见核当量，自定义当量仍可手输。
- 测试：新增 `tests/test_field_catalog.py`（3 项）；全部 31 项测试通过。

## v1.3.12：完整 BLK 字段编辑 + 常用字段收藏 + wm/lo 副本

### 1) 完整 BLK 字段编辑（输入框，不是手改文本）

- “① 武器挂载库”的“武器变体”区新增 **“完整 BLK 字段编辑…”**。
- 打开后以列表 + 输入框显示当前变体的**所有标量字段**（含嵌套块，如 `rocket.explosiveMass`、`rocket.nested.radius`），可：
  - 按路径/值搜索；
  - 选中字段后在“值”输入框修改，点“更新选中字段”；
  - 删除字段；
  - 在现有父块下新增字段（字段名 + 类型 + 值；支持 `r / i / b / t / p2 / p3 / p4`）。
- 修改保存为 `variant.fieldEdits`（按路径记录 set/delete），在核转换和常规变体字段之后应用到 BLK 副本；**不改基础武器**。
- 字段编辑会参与 `plan` / 队列 / 直接生成 / WOP 补丁；变体 `.blk` 仍生成在 `library\weapons\files\`。
- 生效后变体按最终 BLK 解析（`yield`/`nuclear`/`mass`/`iconType` 等以 BLK 为准），避免旧界面值与 BLK 冲突。

### 2) 常用 BLK 字段收藏（快捷输入框）

- 在完整字段编辑里选中字段 → 点 **“☆ 收藏 / 取消收藏”**；应用后该字段会固定显示在“常用 BLK 字段（收藏）”区，直接输入修改，不必每次打开完整编辑。
- 收藏列表保存在工具目录 `field-favorites.json`，可跨 wm 使用；不同武器缺少该路径时自动跳过。
- 默认预置常用 TNT/爆炸字段：
  - `rocket.explosiveType`、`rocket.explosiveMass`、`rocket.warheadMass`、`rocket.explosionEffect`
  - `bomb.explosiveType`、`bomb.explosiveMass`、`bomb.warheadMass`、`bomb.explosionEffect`
- 收藏输入框与完整字段编辑共用同一份 `fieldEdits`；可直接取消收藏。

### 3) 生成副本（wm 与 lo）

- 武器挂载库新增 **“复制”**：复制当前 wm（基础武器、变体、`fieldEdits`、绑定、显示名），生成新的 wm ID 与不冲突的变体文件名；原件不变。
- 挂载方案库新增 **“复制方案”**：复制当前 lo（机型、挂点、武器/库引用、选项），生成新的 lo ID；原件不变；复制后自动切换到副本继续编辑。
- 仍支持修改 ID 与自动 `wm_`/`lo_` 前缀。

### 4) 关于“改 TNT 当量代替核爆”

- BLK 没有单独 `tntEquivalent` 字段；只有 `explosiveType`（如 `pbxn_104`、`hbx`）和 `explosiveMass`（kg）。实际 TNT 当量约为 `explosiveMass × strengthEquivalent`：
  - AIM-54C：31.8kg × 1.05 ≈ 33kg TNT
  - AIM-26B：8.7kg × 1.6 ≈ 14kg TNT
- 改大 `explosiveMass` 会变成大当量**常规 HE**，不会走核爆的冲击波/热辐射/蘑菇云逻辑；是否满意需实机测试（数值过大可能影响性能/平衡）。
- **蘑菇云**是引擎核爆效果（`nuclear_willson_cloud_fx` / `nuclear_volumetric_fx`）的一部分，武器 BLK 没有单独关闭蘑菇云又保留核冲击波的字段；只改武器 BLK 基本做不到。
- 想试 TNT 路线：**新建一个 wm，基础武器选常规 AAM（不要勾“转换为核战斗部”）**，在“常用 BLK 字段”里改 `rocket.explosiveMass`（建议保留 `explosiveType`）；如果直接在全 BLK 里删掉 `yield`，也会退出核爆路径。已转换的核 AAM 在转换时移除了 `explosiveType`/`explosiveMass`，收藏区默认不显示这两个字段，可在完整编辑里重新添加。
- 测试：AIM-54C 副本把 `rocket.explosiveMass` 改为 5000、删除 `rocket.explosiveType`、新增 `rocket.hitPowerMult=1`，生成补丁并通过 WOP verify（无 `yield`，质量不变）；未安装/未实机测试。

### 5) 测试

- 新增 `tests/test_field_edits.py`（BLK 解析/增删改/值校验/核转换后应用/lo 副本）；全部 28 项测试通过。

## v1.3.11：资料库 ID 改名 + 非核武器核战斗部转换

### 1) 修改 wm / lo 资料库 ID

- “① 武器挂载库”左栏新增“修改 ID”；“② 挂载方案”方案库标题旁新增“修改当前 ID”。
- 新 ID 只允许小写字母、数字、下划线；`wm_` / `lo_` 前缀由工具自动补齐，**已经带前缀时不会重复添加**（例如填 `kh59_nuke` → `wm_kh59_nuke`，填 `wm_kh59_nuke` 保持 `wm_kh59_nuke`）。
- 改名会同步更新：`library/weapons|loadouts/<id>.json` 文件名与 `id`；所有 LO 挂点的 `libraryId`；`deployment.json`；`runtime/queue-state.json` 的 applied `items` 和 `info.items`。
- 保持队列 clean/dirty 语义：原本 clean 且内容未变时改名后保持 clean（`contentHash` 随之更新）；原本 dirty 时保持 dirty，不会误清。
- 非法 ID、重复 ID、路径字符会被拒绝；失败时回滚库文件、方案引用、队列与 applied 状态。
- 变体 `.blk` 文件名不受 wm ID 改名影响；草稿 `wm_new_N` / `lo_new_N` 也可改名。新建/保存时从名称自动生成 ID 同样避免双重前缀。

### 2) 非核武器 → 核战斗部变体

- 支持类别：`bombguns`（炸弹、制导炸弹）与 `rocketguns`（空空导弹、空地导弹、火箭弹）。
- 在 wm 编辑器或挂点编辑器的“武器变体”区勾选“**转换为核战斗部**”，再填写当量（kt）；无需手动改 BLK。
- 工具按游戏官方核弹结构生成变体：
  - 在 `bomb` / `rocket` 弹体块写入 `"yield"`；
  - 移除常规 `explosiveType` / `explosiveMass` 与旧 `explosionEffect`；
  - `bulletType` 统一改为官方核弹使用的 `he_bomb`（飞行/制导仍由 `rocket` 块控制）；
  - 写入核 `iconType`（≤10kt `bombs_large_nuke`、≤100kt `bombs_heavy_middle_nuke`、>100kt `bombs_heavy_nuke`）；
  - 写入 `pressureDamage`、`hitPowerMult`、near/mid/far/endHitPower、near/mid/farArmorPower 等核爆/破片场字段；
  - 炸弹自动补 `hasProximityFuse` + `proximityFuse`（默认半径 20/45/80/125，引信时间 10/20 秒）；已有近炸块的导弹保留原引信并可继续调半径/时间；
  - **不自动改质量**；保留原飞行/制导/挂点字段。
- **伤害自动换算**（写入 `weaponDamage`，按当量档位）：≤10kt 200,000；≤100kt 1,200,000；≤500kt 16,000,000；>500kt 58,000,000。核战斗部变体的伤害由当量自动决定。
- 变体保存 `nuclearConversion: true`；`weapon_info` / `plan` / `totalNuclearYield` / 显示名 / 语言补丁按核武器处理，`totalNuclearYield` 计入方案总当量。
- 原有核武器（本身有 `yield`）仍按原方式编辑当量；没有 `yield` 且未勾选转换时仍会明确报“没有 yield 字段”。
- 导弹/火箭类没有官方核弹可对照，已按同一核弹字段结构写入 `yield`/压力/破片场；**是否被引擎按核爆触发需游戏内实机确认**（建议先用常规炸弹转换验证，再测试 Kh-59M 等导弹）。

### 3) 其他

- 修复挂点编辑器读取旧挂点 `donor` 时 `raw` 未定义导致的 `NameError`。
- 新增 `tests/test_library_rename.py`（6 项）与 `tests/test_nuclear_conversion.py`（5 项）；全部 22 项测试通过。
- 已生成 Kh-59M 核战斗部自定义挂载补丁并通过 WOP verify（含 `yield`/核图标/核爆字段、无 `explosiveType`、质量仍为 930kg）；WOP 当前状态未改。

## v1.3.10：修复“entitlement 已存在标准行”

- 原因：有人在 WOP 里手动移除了工具补丁但 entitlement 还留着旧工具行时捕获了基线，`runtime/base/weapon-entitlements.json` 会带着旧的 `*_tool_nt` 标准行和旧槽位。只应用自定义 wm 不检查标准行，所以能成功；再加入 lo 方案时就会报 `entitlement 已存在标准行: <row>`。
- 修复：捕获基线和队列合成前都会剥离工具写入的 entitlement 行/槽位（按上次应用记录 + `*_tool_nt` 兜底）；`_tool_nt` 行允许被新队列覆盖；恢复基础补丁集时也会清理 base entitlement。
- 已修复用户基线（移除旧 `su_24m_tool_nt` 与 slot 4 `rdk_tsar_nt`，备份 `runtime/base/weapon-entitlements.json.pre-tool-strip-20261217-0622`，hash 恢复为 18:54 干净值）。
- 新增 `tests/test_entitlement_cleanup.py`（3 项）；全部 11 项测试通过。

## v1.3.9：新建即落库 + LO 编辑时保存 wm

- **新建 wm 立即落库**：点“新建”就在 `library\weapons\` 生成 `wm_new_N` 草稿，左栏立即显示并选中；不会再出现“点了新建却没记录”。草稿在武器挂载库中标 `[草稿]`，选择基础武器并保存后转为正式 wm。
- **新建 lo 立即落库**：选好机型后点“新建方案”，立即在 `library\loadouts\` 生成 `lo_new_N` 草稿；挂载方案页左侧新增“挂载方案库”列表，立即显示并可点击加载。
- **编辑 lo 时创建挂载同步存 wm**：`添加挂点/编辑挂点` 弹窗中默认勾选“确认时存到 wm 库”；确认时把该槽位的武器、变体文件、绑定和高级字段保存为新的 wm，并自动关联 `libraryId`。不想要时取消勾选；选择已有“本地武器挂载”不会重复创建。
- **草稿保护**：草稿 wm 尚未配置基础武器、草稿 lo 还没有挂点，均不能加入待部署队列；队列来源列表也会过滤草稿。删除草稿 wm 时会清理孤立变体文件。
- 新增回归测试 `tests/test_drafts.py`（3 项：新建 wm/lo、草稿进队列拒绝），加上近炸热修共 8 项。

## v1.3.8 热修：近炸半径 + 引信时间同时保存报错

- 修复变体编辑器同时修改 `radius`（近炸半径）和 `timeOut`（引信时间）时，第二次替换仍匹配旧 `proximityFuse` 块导致 `replacement target not unique: count=0` 的问题。
- 武器没有 `proximityFuse` 块时，现在会明确提示“不能修改近炸半径/引信时间”，而不是静默忽略。
- 新增回归测试 `tests/test_apply_variant.py`（5 项，覆盖双改/单改/缺块/当量）。

## v1.3.7 全量修复与性能优化

- **自定义武器显示名完整化**：基础合集里的 `us_b61_400kt` 也有 `B61 400kt` 语言条目；自定义武器名只按当前队列/直接安装生成，不再把历史库项全部写进语言包；保留官方已有语言键不被覆盖。
- **语言补丁生命周期**：队列空/替换、恢复基础补丁集时重建语言补丁；保存基线时不再被工具语言补丁阻塞；语言基线按客户端版本刷新；备份/回滚包含 `client/lang.vromfs.bin`。
- **补丁安全**：生成-only 不再覆盖正在使用的固定 WOP 补丁文件；应用前备份 `runtime/patches`；补丁写入使用临时文件+原子替换；失败回滚同时恢复补丁、lang、WOP 状态与状态文件。
- **校验**：基础快照文件哈希和 WOP 当前状态会参与基线校验；捕获基线要求游戏完全退出；应用后状态写入失败也会回滚。
- **编辑器 GUI**：新增“新建方案”，保存已加载方案时可选覆盖或另存；修正 ShowNodes 字符串被拆成字符；分析失败后可重试；绑定搜索不再沿用旧选中项；删除库项会同步移出待部署队列；保存/删除后刷新队列；未保存方案直接生成也会带语言补丁。
- **并发/响应**：预览计划、直接生成/安装、捕获/恢复基线、部署自定义挂载、回滚都改为后台执行；队列/预建/预览期间会阻止冲突写操作；关闭窗口时不会在后台写游戏时直接退出；预建线程不再读取 Tk 变量。
- **性能**：缓存 ACES 成员表、解码后的模型/武器文本；计划预览二次调用约 0.9 秒（原约 12 秒）；直接生成改为内存虚拟目标补丁，约 6~7 秒（原约 78 秒）；直接自定义挂载生成约 10 秒。
- **WOP 路径**：工具搬迁后自动修复 WOP 状态中指向旧工具目录的工具补丁路径。

## v1.3.6 自定义武器显示名

- 编辑器的“游戏内显示名”现在会写入 `lang/units_weaponry.csv`：队列应用/自定义挂载安装时生成一个 `lang` WOP 补丁，添加 `weapons/<变体文件名>` 和 `weapons/<变体文件名>/short`，游戏不再显示 `weapons/rdk_tsar/short` 这种路径。
- 武器挂载库编辑器新增“游戏内显示名”；挂点编辑器的“显示名”也作为游戏内名称（留空时回退到武器挂载名或装载方案显示名）。
- 旧方案（包括 400kt B61）无需重建文件；在编辑器里填显示名后重新应用队列即可生成对应语言条目。
- v1.3.7 起基础合集的 400kt B61 也由工具的 base 语言层提供 `B61 400kt` 显示名。
- WOP 语言补丁会出现在 WOP 状态中（归档 `lang`）；工具备份/回滚已包含 `client/lang.vromfs.bin`。

## v1.3.5 WOP 2.2.0 兼容、便携运行数据

- **运行数据回到工具目录**：base、patches、backups、queue-state 现在存放在 `<工具目录>\runtime\`，不再写进游戏或 WOP 目录。复制整个工具文件夹到别处，基线和备份会一起移动；只需重新选择游戏/PatchLoader 目录即可。
- 支持 PatchLoader 安装在版本子目录（例如 `WOP-PatchLoader\2.2.0`），不再因此把运行数据放到错误位置。
- WOP 2.2.0 在 GUI sync 时会注入 `scripts/offline/installed_patches.nut` 等元数据，最终归档哈希必然不同于工具预打包的哈希。应用队列后的校验改为以 WOP 的 `lastOutputSHA256` 为准，不再误报“GUI 应用后哈希不一致”并回滚。
- 应用队列不再额外打包最终归档，直接让 WOP 按成员操作应用；速度更快，且不受 WOP 版本注入元数据影响。

## v1.3.4 目录整理

- 核战相关目录已统一到 `redekr's fix/Reka's Nuke Thunder/`：
  - `nuclear-escalation-mode/`（核战模式源码与发布包）
  - `nuke-thunder-planes/`（核挂载构建源码、Base fixes、工具）
  - `nuclear-combined-20261215-2012/`（四个合并基础补丁）
- （v1.3.4 历史位置）`nuclear-loadout-tool/`（工具运行数据：base、patches、backups；v1.3.5 起改回工具目录 `runtime/`）
  - `_archive/`（过时的修复副本、预览、旧包和旧备份）
- 工具的运行数据从 `<PatchLoader 父目录>/nuclear-loadout-tool` 迁到 `<PatchLoader 父目录>/Reka's Nuke Thunder/nuclear-loadout-tool`；捕获的基线和备份随之移动。

## v1.3.3 基础补丁集更新

- 工具 payload 自带的基础补丁改为当前合并后的四个补丁：
  - GUI：`wop-infantry-fix-gui` 1.5.18-B → `nuclear-escalation-loadouts-gui` 1.0.0
  - ACES：`nuclear-escalation-loadouts-aces` 1.0.0
  - game：`wop-infantry-fix-game` 1.11.1-B
- 不再是旧的 8 GUI + 2 ACES + 1 game 单项集；状态检测、“恢复基础补丁集”现在都以这四个为准。四个文件已内置到工具 `payload/patches/`，不需要依赖 `redekr's fix/nuclear-combined-*` 原目录。
- 队列基线仍然是“捕获时状态”：如果当前 WOP 启用的是这四个，捕获后有效；如果当前启用是空集/其他组合，也可以捕获，但之后 WOP 状态变化会导致基线失效，需要重新捕获。

## v1.3.2 状态显示澄清

- “WOP 补丁状态”里的“基础补丁(备用)”是工具 payload 自带的基础补丁参考集（当前为 2 GUI + 1 ACES + 1 game 合并集），只用于“恢复基础补丁集”；**队列不要求启用这套基础补丁，也不要求必须安装工具 payload 里的 Mod**。
- 未启用的工具自带基础补丁现在显示“未启用（工具自带备用，可忽略）”，不再显示“文件缺失/哈希不符”。
- 后端 `missing` 只表示当前目录没有 payload 中的文件；如果 Mod 是你主动卸载的，可以忽略，队列仍可使用当前捕获基线。恢复 Mod 后需要重新捕获基线（Mod 哈希会变）。
- 状态页仍会显示“工具自带基础补丁对比”的差异；这只是与自带参考集的差异，不影响当前队列基线有效性和队列生成。
- ACES/GUI 被 WOP 改动后只清武器/模型的单项缓存，保留 1789 个模板缓存，不再因为补丁变化重新扫描全部模板；需要彻底重建时可用“清理缓存”。

## v1.3.1 性能与进度修复

- 队列生成不再为每个项重新打包整个 ACES/GUI 归档，也不再清空 SQLite 模板缓存；改用内存成员覆盖层，最后只生成一次合并补丁。实测同一基线下 2 项从约 178 秒降到约 6 秒（“生成合并补丁（不安装）”）。
- 队列生成/应用改为后台线程 + 进度文件轮询：界面不再“未响应”，实时显示“正在读取基线归档 / 正在合成 i/n / 正在打包最终归档 / 正在重建 ACES / 完成”等阶段。
- “生成合并补丁（不安装）”直接由内存成员差生成 WOP 补丁，不再把最终归档完整打包；WOP 补丁的 `result.archiveSHA256` 是成员状态参考值，实际安装仍由 WOP 按成员操作应用；已用 WOP `verify` 和 `merge_patches` 验证。
- “应用队列”仍会打包一次最终归档用于实际安装/校验，随后走 WOP ACES 官方重建（约 1~2 分钟）；界面会显示该阶段进度。

## v1.3.0 主要变化

- **目录必须由用户指定**：顶部可分别选择“游戏根目录”和“PatchLoader 目录”；不再使用写死的游戏路径，也不假设 WOP 位于 `redekr's fix` 下。
- **成品不再写入绝对路径**：`tool-manifest.json`、patch README、队列输出等只使用相对路径；输出目录改为工具自身的 `output/`。
- **工具备份改到工具目录**：`<工具目录>/runtime/backups/nuke-tool-*`；回滚时也兼容旧版备份。
- **新增“③ 补丁 / 后端”页**：显示 WOP GUI/ACES/game 一致性、基础补丁顺序、工具补丁、队列基线、后端/任务包装/Mod 文件状态；可捕获队列基线、恢复基础补丁集、安装/修复后端、回滚。
- **新增“④ 待部署队列”页**：选择最终要生效的武器挂载和挂载方案；每次改组成后，工具从基线重新生成 **一套 GUI 补丁 + 一套 ACES 补丁 + entitlement**。应用时会移除旧工具层，只保留当前队列，实现“取消 A、保留 B”；ACES 官方重建仍约需 1~2 分钟，但无论队列里有多少项都只重建一次。
- **内置 payload**：`payload/` 含后端 Python（4 个）、任务包装（3 个）、Mod（4 个 zip + config.json）以及基础补丁（当前为 2 GUI + 1 ACES + 1 game 合并集）。后端由工具安装/修复，Mod/config.json 合并保留其它 mod 项；entitlement 由队列管理，后端更新不会覆盖它。
- 保留 v1.2.0 的功能：武器挂载库（改变体 + 多机型/多槽位绑定）、本地武器挂载在方案中选用、标准/自定义挂载、F-15EX 新文本 BLK 支持、SQLite 模板缓存。

## 首次使用

1. 顶部“游戏根目录”选择包含 `client/`、`data/`、`runtime/python/` 的目录。
2. “PatchLoader 目录”选择包含 `wop_patch.py`、`baselines/` 的目录。
3. 确保 WOP 已为 GUI/ACES 设置基线（0.9.5+ 的 ACES 基线是 `data/client-base/2.61.0.11/aces.vromfs.bin`，不是 `client/aces.vromfs.bin`）。
4. 点“加载/刷新”。可在“③ 补丁 / 后端”点“刷新状态”查看当前环境。
5. 退出游戏后才能执行任何安装/应用/恢复操作；安装后需重启游戏。

## ③ 补丁 / 后端

- **状态**：显示当前 GUI/ACES/game 与 WOP `lastOutputSHA256` 是否一致；基础补丁是否按当前 2 GUI → 1 ACES → game 的顺序启用、文件是否缺失；后端/任务包装/Mod 文件是 `ok`、`missing` 还是 `modified`。
- **捕获队列基线**：只在没有工具补丁、且当前 GUI/ACES 与 WOP lastOutput 一致时成功。它保存 `aces.vromfs.bin`、`gui.vromfs.bin`、`weapon-entitlements.json`、基础补丁顺序、Mod 哈希到 `<工具目录>/runtime/base/`。
- **恢复基础补丁集**：用 payload 的四个当前合并补丁重建 WOP 启用列表与归档；**会移除工具队列内容**，entitlement 恢复为捕获的基线（如果存在）。
- **安装/修复后端**：用 payload 覆盖/修复 backend、任务包装、Mod；`Mod/config.json` 按 enabled 项合并，保留其他 mod。后端更新不会改 entitlement；修改 Mod 后通常需要重新应用队列以重建 ACES。
- 后端与基础补丁来源为工具内 `payload/`；如果要更新它们，需要更新工具 payload 版本并重新发布。

## ④ 待部署队列

1. 先在“① 武器挂载库”保存武器挂载，在“② 挂载方案”保存方案。
2. 在“④ 待部署队列”左侧多选挂载/方案 →“加入队列”；右侧可上移/下移/移除/清空。队列保存的是最终生效集合。
3. “生成合并补丁（不安装）”只读游戏，生成一套 GUI/ACES 合并补丁到工具目录 `output/`，便于先检查。
4. “应用队列”会：
   - 从捕获的基线出发，按队列重新生成一套 GUI + ACES 合并补丁（固定 ID：`nuclear-loadout-tool-active-aces` / `-gui`）和 entitlement；
   - 备份当前 WOP 状态/归档/备份点/entitlement；
   - 从 WOP 启用列表中移除所有旧工具补丁，再启用这套合并补丁；
   - 同步 ACES（约 1~2 分钟）和 GUI；失败自动恢复。
5. **取消 A、保留 B**：把 A 从队列移除，再应用；不要只在 WOP 里禁用 A 而保留旧 B——旧 B 是从含 A 的状态生成的，preimage 会不匹配。
6. 队列应用会移除工具层并重建，所以不会出现“A 层叠 B 层无法单独卸掉”的问题。代价是每次应用都做一次 ACES 官方重建。
7. 基线之后如果装了非工具 WOP 补丁、或 Mod 文件变化，工具会检测到基线失效并要求重新捕获/恢复一致状态。

## 安装 / 回滚 / 缓存

- 生成补丁只读游戏；写入必须通过“应用队列”、环境页的后端/基础补丁操作，或旧的单部署按钮。
- 安装/回滚前必须完全退出游戏；备份位置：`<工具目录>/runtime/backups/nuke-tool-*`。
- 旧版 game-side 备份路径会作为后备搜索（优先工具目录 runtime）。
- WOP 的官方 ACES 重建约 1~2 分钟，耗时主要来自解包/打包 26,028 个 ACES 成员并全量校验，与启用补丁数量关系不大。
- 缓存：`cache/loadout-cache.sqlite`；ACES/GUI 变化或队列应用后自动失效；底部可查看/清理/预建模板缓存。

## 文件

- `nuclear_loadout_gui.py` / `nuclear_loadout_core.py`：GUI 与核心。
- `payload/`：后端/任务包装/Mod + 基础补丁 + manifest；随工具发布。
- `library/`：武器挂载和挂载方案。
- `cache/`：SQLite 缓存。
- `output/`：生成物（相对路径清单；可随工具移动）。
- 运行状态：`<工具目录>/runtime/`（base、patches、backups、queue-state.json）。
- `dist/`：打包产物（本地构建/发布用）。

## 验证状态

- 路径：已用测试 WOP 目录（与游戏目录分离）验证 base 捕获、队列生成、`state set`；输出 manifest 与补丁包内无盘符绝对路径。
- 队列：测试生成“只挂载”“只方案”“挂载+方案”三种组合，目标哈希随组成变化且均成功；WOP verify 通过。
- v1.3.1：同一测试基线下，2 项队列生成耗时约 6 秒，WOP verify 与 WOP `merge_patches` 通过；GUI 无头测试验证异步生成/进度文本更新；构建缓存保留完整 1787 模板。
- 后端：在拼装测试环境中验证 missing 检测、覆盖/修复、`Mod/config.json` 合并保留额外 mod、回滚恢复缺失文件；真实游戏后端当前均为 ok。
- GUI：无头模式验证 5 个标签、两个目录配置、环境刷新、队列加入/移除/保存、输出目录相对路径。
- 真实游戏 `queue-apply` 已尝试一次：WOP 在 ACES 同步前因“游戏日志刚刚还在写入”拒绝（当时游戏正在启动），工具按设计自动恢复了备份；`queue-apply` 的完整安装重建、`patch-restore-base`、`backend-apply` 的真实游戏路径仍需在游戏完全退出、日志不再写入后复测。
- 真实环境曾成功捕获基线并生成 O27 合并补丁（不安装）；随后游戏启动导致 ACES 被游戏侧资源重建、Mod 哈希变化，工具会标记基线失效，需要游戏退出后恢复一致状态并重新捕获。
- 实机仍需验证：O27/F-15EX 在“编辑挂载”中的显示与装备、极端跨类别挂载发射、F-15EX 新格式补丁兼容性。

## 已知限制

- WOP 一个 `.woppatch` 只能对应一个归档，所以“一个部署批次”仍是 GUI 一个补丁 + ACES 一个补丁；后端是独立文件 payload，不是 WOP 补丁。
- 队列基线必须是干净的工具-free 状态；捕获后若改了非工具补丁/Mod，需重新建立基线。
- 恢复基础补丁集会移除工具队列；空队列应用也会移除工具内容并重建 ACES。
- 后端更新不会自动同步 ACES；修改 Mod 后需重新应用队列/重新同步。
- “生成合并补丁（不安装）”不打包最终归档，WOP 补丁里的目标归档 SHA 是成员状态参考值；需要实际安装/校验时请走“应用队列”，它会打包并让 WOP 重建实际归档。
- 不新建飞机或武器模型；F-15EX 通过旧文本格式写回，游戏兼容性仍需实机验证。
- `Mod/config.json` 之外的后端/包装文件采用期望哈希覆盖；不覆盖 entitlement。

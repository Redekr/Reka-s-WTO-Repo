# 2026-12-15 启动黑屏/登录卡住修复记录（GUI 1.0.0 → 1.0.3）

## 现象

安装 F-16A B61 GUI 补丁后，启动先是黑屏；修掉编译错误后又能到登录界面，但在本地 profile
初始化时 Squirrel 抛异常，日志出现 `WTOFFLINE local profile startup failed` /
`load msgbox = offline_login_exit`，界面停在登录。按游戏 `.clog` 依次定位到：

1. GUI 1.0.0 编译错误：
   `Squirrel compile error: scripts/offline/blkgetters.nut line = (166) column = (22) : ERROR: expected 'expression'`
2. GUI 1.0.1 编译错误：
   `Squirrel compile error: scripts/offline/blkgetters.nut line = (85) column = (4) : ERROR: can't assign to binding 'aim9Source' (probably declaring using 'local' was intended, but 'let' was used)`
3. 核战离线补丁 1.0.0 编译错误：
   `battle.nut` 中 `let template = ...` 后在核战分支重新赋值 `template = "nuclear_escalation_*"`；
   核战补丁 1.0.1 改为 `local template`。
4. GUI 1.0.2 运行时异常（登录界面卡住）：
   `AN ERROR HAS OCCURRED [the index 'bombguns_us_b61_5kt' (type='string') does not exist]`
   `*FUNCTION [addF16aCloneWeapon()] scripts/offline/blkgetters.nut:64`
   `*FUNCTION [addF16aB61Loadouts()] scripts/offline/blkgetters.nut:95`
   `*FUNCTION [initAllUnits()] scripts/unit/initUnits.nut:31`
   Squirrel 的 DataBlock 字符串下标读取不存在的键会直接抛异常；`addF16aCloneWeapon` 里用
   `weapons[name]` 判断是否已有该行，而该行原本就不存在（正是要添加它），于是初始化单位时
   异常，`local profile startup failed` 后登录界面卡住。改为 `weapons?[name]`。

## 根因与修复

### 1. `finalizeShopResearchLinks` 尾部被截断（GUI 1.0.0 → 1.0.1）

`build_f16a_b61_existing.py` 构建 GUI 文本时，用 helper 函数替换了：

```squirrel
  for (local i = 0; i < block.blockCount(); i++)
    finalizeShopResearchLinks(block.getBlock(i))
}
```

导致 helper 被插进函数体内、函数尾部被删掉，文件多出一个未闭合花括号。修复：

- `GUI_BLKG_MARKER` 改为只定位 `function loadLocal(name, path) {`，helper 插入顶层；
- `GUI_HELPERS` 开头加入代码注释，说明 helper 必须在顶层；
- `brace_balance` 从忽略改为真正抛错；
- `sources/blkgetters.nut.after` 保留 helper 注释；旧损坏文本保存为
  `blkgetters.nut.after.broken-1.0.0`。

### 2. `aim9Source` 用 `let` 又二次赋值（GUI 1.0.1 → 1.0.2）

改为 `local aim9Source`，并在代码里留下注释：

```squirrel
  // Squirrel `let` bindings are immutable; aim9Source is reassigned below, so
  // it must be declared with `local` (1.0.1 used let and failed to compile).
  local aim9Source = visibleAdf?.weapons?["rocketguns_us_aim9l_sidewinder_default"]
```

### 3. 核战 `battle.nut` 的 `template` 重赋值（核战补丁 1.0.0 → 1.0.1）

```squirrel
  // `local` (not `let`): the nuclear wrapper selection below reassigns this.
  local template = profile?.activeBattle.modeRules.template ?? ...
```

### 4. `weapons[name]` 缺失键异常（GUI 1.0.2 → 1.0.3）

```squirrel
  // DataBlock string indexing throws when the key is absent; the row is normally
  // absent (that is what this helper adds), so use optional indexing.
  if (weapons == null || source == null || weapons?[name] != null)
    return null
```

## 当前补丁与安装状态

- F-16A GUI：`f16a-b61-loadouts-gui-1.0.3.woppatch`
  - SHA256：`d4cefc2a30afaa4d8eb595cbf2f724a826f8a1f98b90e2b406f14ba77f0c683c`
  - base GUI：`1a226804...`；单独 target：`306ba2c1...`
  - 旧 `1.0.0`、`1.0.1`、`1.0.2` 都移到 `broken/`。
- 核战离线入口：`nuclear-escalation-offline-1.0.1.woppatch`
  - SHA256：`3a93db90a6c348b0aa46f03b73011d93058d9406b3e03dbfe7e2d1e85384e106`
  - base GUI：`1a226804...`；单独 target：`0eae7dee...`
  - 旧 `1.0.0` 移到对应 `broken/`。
- 当前 WOP GUI 启用顺序：
  1. `nuclear-mod-card-images` 1.0.0
  2. `wop-infantry-fix-gui` 1.5.18-B
  3. `a6e-b61-standard-loadout` 1.0.0
  4. `f16a-b61-loadouts-gui` **1.0.3**
  5. `nuclear-escalation-offline` **1.0.1**
- 当前安装后的 GUI SHA256：
  `77c4b92411b1f68c528ba1637a21c951bf69462a501884742bfacce7ae202572`
- 安装后的 `blkgetters.nut` 已确认：
  - 花括号平衡为 0；
  - `finalizeShopResearchLinks` 的递归循环与结束花括号存在；
  - helper 为顶层函数，`aim9Source` 使用 `local`；
  - `addF16aCloneWeapon` 使用 `weapons?[name]` 并带注释。
- 安装后的 `battle.nut` 已确认包含 `local template`。
- 修复前的本地登录日志曾显示 `local-login` 已返回 200，随后在 `initAllUnits` →
  `addF16aB61Loadouts` → `addF16aCloneWeapon` 抛异常；1.0.3 已针对该异常修复。

## 备份与回滚

- F16A 修复前旧 1.0.0：`nuclear-escalation-mode/backups/20261215-123729-f16a-source-fix/`
- 1.0.1 同步前：`backups/20261215-123832-before-f16a-101-sync/`
- 1.0.2 修复前：`backups/20261215-134020-before-f16a-102/`
- 1.0.3 修复前：`backups/20261215-134709-before-f16a-103/`
- 1.0.3 同步前：`backups/20261215-134742-before-f16a-103-sync/`
- WOP 安装器自动备份（最近几次）：
  - `backups/wop-patch-20261215-134112-235084/`
  - `backups/wop-patch-20261215-134222-127562/`
  - `backups/wop-patch-20261215-134752-519916/`
- `f16a-blkgetters-syntax-hotfix` 只是 1.0.0 的临时覆盖件，**不在启用列表**；
  其 preimage 与 1.0.1/1.0.2/1.0.3 不匹配，不要一起启用。

## 尚待验证

- 本会话从命令行启动受 WOP 网络隔离权限限制，没有生成游戏进程/日志；需要正常启动器
  再次启动验证。1.0.3 修复的是登录日志里明确指出的运行时异常；若仍卡住，把最新
  `.clog` 发来，下一步可先临时停用 F16A GUI/ACES 隔离排查。
- 如果登录成功，再验证核战冲突入口和 F-16A 三档 B61 挂载。

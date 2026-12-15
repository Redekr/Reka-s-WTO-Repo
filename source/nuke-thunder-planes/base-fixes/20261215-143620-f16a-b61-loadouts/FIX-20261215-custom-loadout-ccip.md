# 2026-12-15 F-16A：编辑挂载显示 B61 + 炸弹 CCIP/CCRP

对应构建：`20261215-143620-f16a-b61-loadouts/`
目标：F-16A ADF（US）、F-16A ADF（Italy）、F-16A MLU（China）。

## 1. 为什么“编辑挂载”里看不到核弹

原生 ACES 补丁已经把 B61 的 `WeaponPreset` 放进 F-16A 的 **slot 5**，所以标准挂载
列表能显示（截图 1）。但 WOP 离线自定义挂载编辑器会过滤：

```squirrel
// scripts/weaponry/weaponrypresetswnd.nut:135-138
this.availableWeapons = ...filter(
  @(w) isWeaponModsPurchasedOrAvailableForFree(unitName, w)
    && (offlineMods == null || offlineMods.customSlotAvailable(unitName, w.slot, w.presetId))
)
```

而 `offlineMods.customSlotAvailable()`（`scripts/offline/modifications.nut:253`）：

```squirrel
function customSlotAvailable(unit, slot, preset) {
  let requirements = {}
  let weapons = get_wpcost_blk()?[unit].weapons
  return collectCustomSlotRequirements(weapons, slot, preset, requirements, {})
    && requirements.keys().findindex(@(name) !weaponRequirementOwned(unit, name)) == null
}
```

`collectCustomSlotRequirements()` 读的是 **`weapons.custom_presets`** 里 `slot.index`
对应的 preset 条目。F-16A 原版只有 slot 1 的自定义项：

```text
weapons.custom_presets.slot { index=1; aim_9l_wingtip; aim_120a_wingtip_slot1 }
```

我们之前只注入了 `weapons` 标准行和 B61 组件行，**没有往 `custom_presets` 加 slot 5**；
所以 `customSlotAvailable(unit, 5, "b61_5kt")` 返回 false，三个核弹预设被编辑器隐藏。

### 修复（GUI 1.0.4）

在 `scripts/offline/blkgetters.nut` 的 `addF16aB61Loadouts()` 里，为每个目标机调用
`addF16aB61CustomPresets(weapons)`：

- 找到/创建 `weapons.custom_presets` 中 `index=5` 的 `slot`；
- 加三个 preset 条目，每个指向对应 B61 组件（数量 1）：
  - `b61_5kt -> bombguns_us_b61_5kt: 1`
  - `b61_30kt -> bombguns_us_b61_30kt: 1`
  - `b61_400kt -> bombguns_us_b61_400kt: 1`
- 原 slot 1 的 AIM-9L / AIM-120A 自定义项保持不变。

这样编辑挂载中 slot 5 会出现 B61 5/30/400kt；B61 组件行已在之前的 GUI 修复里
去掉了 `us_500lb_mk82` 要求，`customSlotAvailable` 的 requirements 为空，因此通过。

## 2. 为什么 F-16A 没有炸弹命中计算

F-16A ADF/Italy/MLU 原生只有：

```text
"haveCCIPForGun":b = true
"haveCCRPForGun":b = true
```

没有 `haveCCIPForBombs` / `haveCCRPForBombs`。对比 F-111A/F/C、F-16C：
它们都带 `haveCCIPForBombs=true`、`haveCCRPForBombs=true`，所以投弹有 CCIP/CCRP。
F-16A 只有机炮命中计算，核弹只能目测投掷。

### 修复（ACES 1.0.1）

在 ACES 原生修改中为三个目标机加上：

```text
"haveCCIPForBombs":b = true
"haveCCRPForBombs":b = true
```

保留原有机炮 CCIP/CCRP；不改 HUD/飞控其它字段。这样 F-16A 使用 B61 时也有
炸弹 CCIP/CCRP 命中计算（具体 HUD 显示仍需实机确认）。

### 关于 F-111

- F-111A/F/C 原生确实已有 `haveCCIPForBombs=true` / `haveCCRPForBombs=true`；
- F-111F killstreak 的 ACES native 里也有隐藏 B61（slot 4：b61/b61_5kt/b61_30kt），
  但可见 F-111 没有；
- 本次先选择成本更小、直接作用于你正在用的 F-16A 的方案（补 CCIP/CCRP + 自定义
  挂载），没有新建 F-111 核挂载补丁。若仍希望 F-111 也带 B61，需要按 F-111F 的
  slot 4 单独做 ACES/GUI/后端白名单，属于后续独立补丁。

## 构建内容

- ACES 1.0.1：`f16a-b61-loadouts-aces-1.0.1.woppatch`
  - SHA256 `fa70c451ab319d5b12912ad96ac7f0456110832afb5697177169c461fe1d5679`
  - base = WOP ACES baseline `638bb1ed...`（不是已打补丁的 data/client-base）
  - target = `1af3899067c81bfbf4d807dbe56c41d2536030ea46b73a7bcd7020732b9db0ca`
- GUI 1.0.4：`f16a-b61-loadouts-gui-1.0.4.woppatch`
  - SHA256 `32744139abe7c2994c3e8a732dac94c521bb58c658f8265cc901ca3521493812`
  - base = WOP GUI baseline `ce25c489...`（不是当前客户端）
  - target = `12978c76c6febeb988f64be0bdf59bcbcc6915648567c273d1ef0505e1dffc2c`
- 构建脚本：`redekr's fix/wop-work-b/build_f16a_b61_existing.py`
- 无效的中间构建（GUI base 误用当前客户端，导致补丁会回退核战文件）已移到：
  `nuke-thunder-planes/base-fixes/broken/20261215-143405-f16a-b61-loadouts-invalid-gui-base/`

## 安装状态（2026-12-15 14:55 已安装）

- ACES 1.0.1 与 GUI 1.0.4 已同步；当前 GUI `11685afa3ddb57d1918fc271c49afb6eab5904440158d23bd5f90b6f8aa938ce`，client ACES `c8bb804a54d2e5d935583d9ed7328a78b0255f06ee8c3b81c25de0e5e1b1988a`，base-aces `1af3899067c81bfbf4d807dbe56c41d2536030ea46b73a7bcd7020732b9db0ca`。
- 已安装；WOP 顺序为 images → infantry → A6 → nuclear 1.0.2 → F16A 1.0.4 → respawn 1.0.0 → AI respawn 1.0.0。

- WOP ACES：用 1.0.1 替换 1.0.0；
- WOP GUI：用 1.0.4 替换 1.0.3（核战 1.0.2 和新的 respawn 增量补丁保持/追加）；
- 后端：`backend/weapon-entitlements.json` 已含 F-16A B61 预设，重启生效；
- 实机检查：
  1. F-16A ADF/Italy/MLU 的“编辑挂载”里能否看到 B61 5/30/400kt；
  2. 用 B61 时是否出现 CCIP/CCRP 命中计算；
  3. 核战里队列 F-16A/F-111/B-52/nt_ 借用机能否不限次数切换复活（与 respawn/loaner 补丁一起测）。


## 临时 WOP 状态 dry-run

- F-16A ACES 1.0.1 + GUI 1.0.4 + 核战 1.0.2 + respawn 增量，在临时启用的 WOP 状态
  下 `sync --dry-run` 均 `ok=true`；GUI 合成顺序 images → infantry → A6 →
  nuclear 1.0.2 → F-16A 1.0.4 → respawn 1.0.0。验证后已恢复原状态，未改客户端。

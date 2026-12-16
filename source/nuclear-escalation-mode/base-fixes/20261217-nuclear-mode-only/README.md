# Nuclear Escalation 模式-only 补丁包（2026-12-17）

本目录只提供新补丁文件，**没有自动写入游戏 / WOP**；请按下面步骤手动安装。

## 文件

| 文件 | 说明 |
|---|---|
| `nuclear-escalation-mode-gui-1.1.0.woppatch` | **新**：模式-only GUI 补丁，替代旧的 `nuclear-escalation-loadouts-gui` |
| `wop-offline-map-drag-1.4.0.woppatch` | 现有的模式相关 GUI 补丁，内容未改；建议保留（已在 WOP 里的话无需重复添加） |
| `patch-info.json` | 补丁哈希、base/target、保留/移除的子补丁清单 |
| `checksums.sha256` | 本目录文件 SHA256 |

**没有生成新的 ACES 补丁**：旧的 `nuclear-escalation-loadouts-aces` 全部是载具核挂载（F-16A/C、F-105D、F-111F、B61 400kt 等），没有任何模式相关操作。去掉载具配置后 ACES 没有剩余内容，无法构成有效补丁；请直接**禁用/移除**它，不要找 ACES 替代包。

## 保留 / 移除的内容

**保留的模式相关 GUI 子补丁（已合入新 `nuclear-escalation-mode-gui`）：**

- `nuclear-mod-card-images`（核弹模组卡片图片；不是核武器配置）
- `nuclear-escalation-offline`（离线“核战冲突”入口 / 任务接线）
- `nuclear-escalation-respawn-gui`（玩家/重生规则）
- `nuclear-ai-respawn-gui`（AI 重生规则）

**移除的载具核挂载 GUI 子补丁：**

- `a6e-b61-standard-loadout`（A-6E B61 标准挂载）
- `f16a-b61-loadouts-gui`（F-16A B61 挂载）

**移除的载具核挂载 GUI 子补丁（续）：**

- `nuclear-loadouts-f16cm-f105d-f111f-gui`（F-16CM/F-105D/F-111F 载具挂载）

**移除的载具核挂载 ACES 子补丁：**

- `f16a-b61-loadouts-aces`
- `nuclear-loadouts-f16cm-f105d-f111f-aces`
- 对应旧合集 `nuclear-escalation-loadouts-aces-1.0.0.woppatch` 整个禁用。

模式本身（关卡、阶段、重生、AI、HUD、任务包装、后端、`nt_` 核机借用机）不依赖上述载具挂载；模式任务里的 `nt_su_24m` 等借用机仍由现有核机 Mod zip 提供，本次不改。

## 依赖与顺序

新 GUI 补丁的 base 是 **WOP GUI 基线 + `wop-infantry-fix-gui 1.5.18-B`**，所以必须保留并先启用步兵 GUI 补丁。

推荐 GUI 启用顺序：

```text
wop-infantry-fix-gui (1.5.18-B)
  -> nuclear-escalation-mode-gui (1.1.0, 新)
  -> wop-offline-map-drag (1.4.0, 保留可选)
```

ACES 启用列表应为空（或只保留你另外自行验证过的非载具 ACES 补丁）。旧的 `nuclear-escalation-loadouts-aces` 不要再启用。

> 旧的工具层 `nuclear-loadout-tool-active-gui` / `nuclear-loadout-tool-active-aces` 也必须先禁用：它们是在“旧载具挂载合集”基础上打出的，换模式-only 后 preimage 会对不上。语言层 `nuclear-loadout-tool-active-lang` 可以保留，也可以一起禁用；队列重新应用时会重建。

## 手动安装步骤

### 0. 先退出游戏，备份

以管理员/普通 PowerShell 均可；路径按你的实际目录：

```powershell
$g = "E:\WarThunderOffline\0.9.6\WarThunderOffline"
$wopRoot = "$g\redekr's fix\WOP-PatchLoader\2.2.0"
$pkg = "$g\redekr's fix\Reka's Nuke Thunder\nuclear-mode-only-20261217"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item "$wopRoot\patches.json" "$wopRoot\patches.json.bak-$stamp"
Copy-Item "$g\client\gui.vromfs.bin" "$g\client\gui.vromfs.bin.bak-$stamp"
Copy-Item "$g\client\aces.vromfs.bin" "$g\client\aces.vromfs.bin.bak-$stamp"
Copy-Item "$g\data\weapon-entitlements.json" "$g\data\weapon-entitlements.json.bak-$stamp"
```

### 1. 禁用旧的核战载具挂载补丁和工具层

```powershell
$wop = "$wopRoot\wop_patch.cmd"

# GUI：移除旧载具挂载合集、工具 GUI 层；map-drag 先移除，稍后按顺序加回
& $wop disable --archive gui --id nuclear-escalation-loadouts-gui `
    --id nuclear-loadout-tool-active-gui --id wop-offline-map-drag

# ACES：移除旧载具挂载合集和工具 ACES 层；不再添加 ACES 补丁
& $wop disable --archive aces --id nuclear-escalation-loadouts-aces `
    --id nuclear-loadout-tool-active-aces
```

如果某个 `--id` 已经不存在，`disable` 会忽略它，不报错。

### 2. 启用新的模式-only GUI 补丁

确认 `wop-infantry-fix-gui` 仍启用（`wop state show --archive gui` 里应能看到）。

```powershell
& $wop enable --archive gui --patch "$pkg\nuclear-escalation-mode-gui-1.1.0.woppatch"
& $wop enable --archive gui --patch "$pkg\wop-offline-map-drag-1.4.0.woppatch"
```

可选：如果想让语言层也回到纯基线，可再执行：

```powershell
& $wop disable --archive lang --id nuclear-loadout-tool-active-lang
```

（不执行也可以；`queue-apply` 会重建语言补丁，工具捕获基线时忽略 lang。）

### 3. 重建归档

顺序建议 ACES → GUI：

```powershell
& $wop sync --archive aces --install --game-root "$g"
& $wop sync --archive gui  --install --game-root "$g"
```

- ACES 会从 WOP ACES 基线重建；不再包含 F-16A/C、F-105D、F-111F 的核挂载或 B61 400kt。
- GUI 会从 WOP GUI 基线 + 步兵补丁 + 新模式补丁（+ 可选 map-drag）重建；WOP 会注入 `installed_patches.nut` 元数据。

### 4. 检查启用列表

```powershell
& $wop state show --archive gui
& $wop state show --archive aces
```

期望：

- GUI：`wop-infantry-fix-gui`、`nuclear-escalation-mode-gui`、可选 `wop-offline-map-drag`；不要有旧 `nuclear-escalation-loadouts-gui`、`nuclear-loadout-tool-active-gui`。
- ACES：没有 `nuclear-escalation-loadouts-aces`、没有 `nuclear-loadout-tool-active-aces`。

### 5. 在工具里重新捕获基线，再应用队列

打开 `C:\Users\Lenovo\Desktop\NuclearLoadoutTool-1.3.10\NuclearLoadoutTool.exe`：

1. 确认游戏已退出。
2. “③ 补丁 / 后端” → **捕获队列基线**（不要点“恢复基础补丁集”：工具自带 payload 里的旧基础补丁仍包含核战载具挂载）。
3. 基线有效后，在“④ 待部署队列”按需要选择载具挂载/方案，再点“应用队列”。
4. 以后新增的载具核挂载都由工具队列管理。

> 如果工具在捕获前提示 WOP 当前状态与旧基线不一致，这是预期的：旧 baseline 还包含已移除的核战载具挂载，重新捕获即可。

## 验证记录

构建时已在临时归档上验证（未改真实游戏/WOP）：

- `nuclear-escalation-mode-gui-1.1.0.woppatch`：WOP `verify` 通过。
- `wop_patch.merge_patches` 依次合并 `infantry → mode-gui → map-drag` 成功；`infantry → map-drag → mode-gui` 也成功。
- 新 GUI 中以下文件保持 base+infantry 原样，未带入旧载具挂载：`scripts/offline/backups.nut`、`blkgetters.nut`、`slotbar/slotbarwidget.nut`、`weaponry/weaponryvisual.nut`。
- 模式文件结果为：`modregistry`（卡片图片）、`battle`（模式离线）、`combat/aidirector`（重生/AI）、`modifications/profile`、`instantactionhandler`、`secondgamemodespanel`、`worldbuilder`。
- 不启用步兵补丁时，新模式补丁按预期因 preimage 不匹配而失败（依赖步兵，和旧合集一致）。
- 未修改 `client/*.vromfs.bin`、`patches.json` 或工具运行时。

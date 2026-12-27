# HUD 友军/敌军标记：昵称与机型

本文记录 WOP 0.9.6 / 2.63.0.9 离线 HUD 中“友军/敌军标记只显示昵称或只显示机型”的行为来源。结论基于 `client/gui.vromfs.bin` 中的脚本；它属于 WOP 自定义 HUD，不是控制器目标队列或 EC game 补丁造成的。

## 现象

- 空战街机：标记显示玩家昵称，不显示机型。
- 海战街机水面舰艇：标记显示玩家昵称，不显示机型。
- 海战街机潜艇/飞机：标记显示机型/类别，不显示玩家昵称。

友军和敌军共用同一套标记注册逻辑，所以两边表现一致。

> 本文只讨论标记的“昵称/机型”文字来源。目标 HUD 标记是否存在、是否能被原生 Lock Target 选中，是另一套机制，见 [`target-locking.md`](target-locking.md)。

## 数据字段

昵称和机型并不是从同一个字符串里输出，而是由两套字段分别提供：

- **昵称**：`scripts/offline/botidentity.nut:44` 的 `markerName`，值为 `clanTag + bot.name`；2.63 基线的 `scripts/offline/missionbuilder.nut:297` 把它写入 actor 的 `uniqueName`（5.2.1 控制器中对应第 399 行）。
- **机型/角色**：`botidentity.nut:99-101` 把 `roleIndex` 写入 `wtofflineHudFlags` 的高位，同时写入 `wtofflineHudTitle` 和 `wtofflineHudEid`。`roleIndex` 来自 `getUnitBasicRole(unit)`，见 `botidentity.nut:79-84`。

`wtofflineHudFlags` 的脚本侧布局：

```text
bits 8+   roleIndex（机型/角色）
bit 0     airRb（航空模式标记路径）
bit 1     squadmate
bit 2     squadChanged
```

## 模式分支

`scripts/offline/aidirector.nut` 的 2.63 基线（746-753 行）：

```text
let airLabels = ["offline_aviation_arcade", "offline_aviation_realistic"]
  .contains(active.modeRules.id)

registerTitle(item.bot, item.eid, active.id,
  airLabels || active.modeRules.id == "offline_aviation_realistic",
  profile.getUnitGroup(item.bot.unit) == "army",
  !airLabels && active.modeRules.id != "offline_army_realistic",
  item.squadmate)
```

第三个实参是 `showVehicleType`：

- `offline_aviation_arcade` / `offline_aviation_realistic`：`airLabels=true`，`showVehicleType=false`。WOP 不注册通用机型/角色，保留原生空战标记路径，所以只出现昵称。
- 海战 `offline_fleet_arcade` / `offline_fleet_realistic`：`airLabels=false`，`showVehicleType=true`。WOP 会注册角色；但水面舰艇和潜航/飞机由原生 HUD 使用不同的标记类型。水面舰艇最终显示原生舰艇标记中的昵称，潜航/飞机走飞机或潜航的机型/角色文本路径，不把昵称拼进去。

注意：海战街机的水面舰艇、潜艇和飞机都使用同一个 fleet 模式的 flags；脚本没有为“水面舰艇”和“潜航/飞机”分别写条件。两者显示差异来自原生 HUD 的单位类型标记路径，而不是 `aidirector.nut` 里另有一条模式判断。

## 不是 HUD 选项按模式切换

- `scripts/options/optionsext.nut:2497-2515` 定义昵称、称号、机型和距离开关，但底层调用的是全局 `get_option_indicators_mode()` / `set_option_indicators_mode()`。
- `scripts/offline/preferences.nut:276` 把一个 `indicatorsMode` 保存到账号选项，`361` 恢复；本地 `Save/<账号>/native-options.blk` 只有一个 `indicatorsMode`。它不是按空战/海战分别保存两套昵称/机型开关。

因此，若两个 HUD 选项都已开启仍出现上述差异，应检查 WOP 自定义 HUD 和原生标记路径，而不是继续切换模式设置。

## 与控制器补丁的关系

- `botidentity.nut` 在 5.2.1 控制器 GUI 中与 2.63 基线哈希相同。
- `aidirector.nut` 可能被控制器/EC 补丁改动行号，但上述 HUD 分支在 2.63 基线中已经存在。
- 5.0.22–5.0.24 曾临时跳过敌方海战 AI 飞机的自定义 HUD 标记；5.1.0 已撤销该诊断改动。当前 5.2.1 的敌方海战 AI 飞机会重新走自定义标记路径。

## 如果要同时显示昵称和机型

只改控制器设置不够。需要修改 WOP 的 HUD 标记实现，让同一标记路径同时拼接：

1. `uniqueName` / `markerName`（昵称）；以及
2. `wtofflineHudFlags` 中的 `roleIndex`（机型/角色）。

先验证修改 `showVehicleType` / `airRb` 的组合是否能让原生路径同时渲染两项；如果原生层只允许二选一，就需要改 WOP 原生 HUD 的 marker 文本拼接。不要仅根据 `show_indicators_nick` / `show_indicators_aircraft` 选项推断所有单位都会同时显示两项。

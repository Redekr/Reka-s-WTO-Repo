# 2026-12-15 核战任务启动失败 & F-16A 核挂载被拒修复记录

这次试玩暴露两个互相独立的问题，日志与修复如下。

## 1. 核战冲突：`任务未能启动`（`offline_launch_failed`）

日志（2026_12_15_13_49_24__24092.clog，解码后）：

```text
WTOFFLINE starting native AI battle mode=air template=nuclear_escalation_south_eastern_city unit=f_16a_block_15_adf bots=31
AN ERROR HAS OCCURRED [the index 'name' (type='string') does not exist]
*FUNCTION [startNativeMission()] scripts/offline/battle.nut:1319
*FUNCTION [launch()] scripts/offline/battle.nut:1587
...
[mission] INSTANCE ...
```

WOP 的 `startNativeMission()` 第一行会执行：

```squirrel
states.currentCampaignMission.set(mission.name)
```

标准 `air_skirmish.blk` 的 `mission_settings.mission` 里有 `name:t = "WTOFFLINE_AirSkirmish"`；
原版 Nuclear Escalation TDM 任务没有这个字段，我们的包装模板直接复制了 TDM 的
`mission_settings.mission`，所以 `mission.name` 在这里抛异常，任务在调用
`select_mission_full()` **之前**就失败了，界面显示 `offline_launch_failed`
（“任务未能启动，请保留程序并报告本次错误。”）。

修复：

- `build_wrappers.py` 给每个 TDM 包装任务的 `mission_settings.mission` 增加
  `"name":t = "nuclear_escalation_<map>"`；已重新生成三个 `nuclear_escalation_*.blk`。
- `battle.nut` 的 `startNativeMission()` 改为防御性读取：
  ```squirrel
  // Imported custom missions (e.g. Nuclear Escalation TDM wrappers) might not
  // carry the native `name` field; use optional indexing with a locName fallback.
  states.currentCampaignMission.set(mission?["name"] ?? mission?["locName"] ?? "")
  ```
- 核战离线补丁 1.0.2 已重新打包并同步安装：
  - `nuclear-escalation-offline-1.0.2.woppatch`
  - SHA256：`5b781697778eaa9350d6087668bbc636a73662a622a1e8aedd83f9fd319cc620`
  - base GUI：`1a226804...`；target：`7a12aa47...`；当前 WOP GUI 已包含本补丁。

> 注意：日志里 `launchedWeapon = "f_16a_b61_400kt_nt"`，而核升级初始是阶段 1
> （当量上限 10kt）。进入核战模式时首次出击请先用 **B61 5kt**；30kt 需等阶段 2，
> 400kt 需等阶段 3（这是原版核升级规则，不是启动错误）。

## 2. F-16A ADF 核挂载：`无法出战：无效的载具挂载预设。`

日志（同一份）在 203–214 秒连续 4 次：

```text
SQRL WTOFFLINE initial deployment rejected unit=f_16a_block_15_adf reason=无效的载具挂载预设。
```

报错来自 `backend/weapon_entitlements.py:70`：

```python
presets = rules['presets']
required = presets.get(weapon)
if required is None:
    raise ValueError('无效的载具挂载预设。')
```

`data/weapon-entitlements.json` 是从 `client/char.vromfs.bin` 的经济表生成的；F-16A 的
B61 标准行是 **ACES/GUI 补丁运行时注入**的，char.vromfs 里没有，因此后端不认识
`f_16a_b61_5kt_nt` / `f_16a_b61_30kt_nt` / `f_16a_b61_400kt_nt` 这三个预设，初始部署被拒。

修复：

- 在 `tools/build_weapon_entitlements.py` 增加 `F16A_B61_PRESETS` 覆盖表，把三个预设
  加给 `f_16a_block_15_adf`、`f_16a_block_15_adf_italy`、`f_16a_block_20_mlu`，
  所需改装为空（B61 组件已由 GUI 补丁移除 `reqModification`，AIM-9L/AIM-120/副油箱
  组件本身无改装要求），并留下代码注释说明来源。
- 重新生成 `data/weapon-entitlements.json`：只新增上述 9 条 preset 映射，其余内容
  与旧文件完全一致（3471 台载具、economySHA256 不变）。
- 逐个用 `weapon_entitlements.validate({}, unit, {"weapon": preset})` 验证三个机型 ×
  三个预设全部通过。
- **后端在启动时加载这个 JSON，必须重启游戏/后端后生效。**
- 备份：`backups/20261215-135725-before-f16a-entitlements/`
  （旧 `weapon-entitlements.json` 与生成脚本）。

## 当前执行结果（已安装）

1. 游戏已退出；已用 WOP 把 `nuclear-escalation-offline` 从 1.0.1 换到 **1.0.2** 并同步安装 GUI：
   `cf0badc82d704fa919970c32024a0efc32428ad3c39e7108c2a2739e4ed38f5e`。
   `data/weapon-entitlements.json` 已替换，下一次启动游戏/后端时会加载。
2. 重新启动后：
   - 空战历史 F-16A ADF 选 B61 5/30/400kt 任一标准核挂载出击，初始部署应通过；
   - 核战冲突先用 **B61 5kt** 测试（阶段 1 上限 10kt），再按阶段验证 30kt / 400kt。
3. 如果核战任务在 `select_mission_full()` 之后的原生任务加载阶段仍失败，再看最新
   `.clog` 里具体的 native mission/import 报错；当前已修的是日志明确指出的
   `mission.name`。


## 附：13:58 崩溃记录

- 13:58:25 的 `aces` 退出码为 `-1073741819`（0xC0000005 / access violation）；
  最新崩溃报告：`client/.game_logs/reports/1f20080d-eb33-4173-90b2-e77dedcdba91.dmp`。
- 该次会话中核战任务只尝试到 13:58 之前的 158s/161s（失败于 `mission.name`），
  之后是普通空战（`WTOFFLINE_AirSkirmish`，customRoom，bots=63）；崩溃发生在这次
  64 人空战运行约 541 秒时，日志结尾仍在正常输出 AI 空中行为，没有 Squirrel
  异常或任务加载错误。
- 进一步对照旧崩溃：`e3fee502-...dmp`（2026-12-14 23:54，尚无今天补丁）也是
  `aces.exe+0x5f8f8f`、`r15=0xcd4`、同一故障指令；当时也是 `bots=63`、actual=64 的
  自定义空战（Normandy / A-10C）。两次共同点是 64 个原生角色；31 bots/32 角色的
  空战没有崩。详见 `FIX-20261215-64-actor-air-crash.md`。
- 结论：这是 64 人 WOP 空战触发的 aces.exe 原生访问违例，不是核战/F-16A 今天补丁。
  验证核战与 F-16A 时请先把 botCount 降到 31 或默认值。

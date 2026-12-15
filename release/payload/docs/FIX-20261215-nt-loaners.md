# 2026-12-15 玩家队列加入原版 nt_ 核弹机（活动借用机）

## 目标

把原版 Nuclear Thunder/核战活动自带的 `nt_` 载具加入核战模式的玩家可选出击队列，
让玩家不必先拥有/编入这些飞机也能使用它们的原生核挂载。

## 原版 nt_ 载具清单

来自 `data/unit-catalog.json` / `client/char.vromfs.bin`：

| 国家 | 载具 | 类别 | 核挂载（原生预设） |
|---|---|---|---|
| USA | `nt_f_4e` | 战斗机 | B61 5kt、B61 30kt |
| USA | `nt_a_7e` | 攻击机 | B61 30kt |
| USA | `nt_a_6e_tram` | 攻击机 | B61 5kt（仅自定义/组件行 `bombguns_us_b61_5kt`，无标准核预设） |
| USA | `nt_b_52h` | 战略轰炸机 | 1450kt（`nt_b_52h_default`） |
| USA | `nt_a_10a_early` | 攻击机 | 无核挂载（活动常规机） |
| USSR | `nt_mig_23mld` | 战斗机 | RN-28 5kt |
| USSR | `nt_su_24m` | 攻击机 | RN-40 30kt |
| USSR | `nt_su_25t` | 攻击机 | 无核挂载（活动常规机） |
| USSR | `nt_tu_95m` | 战略轰炸机 | 1600kt（`nt_tu_95m_default`） |

- 美国玩家队列加入 5 架美国 `nt_`；苏联玩家队列加入 4 架苏联 `nt_`。
- 这些载具的核预设原生就在 `char.vromfs` 中，`weapon_entitlements` 全部校验通过
  （含 B-52H 1450kt、Tu-95M 1600kt、F-4E B61、MiG-23 RN-28、Su-24 RN-40）。
- 它们是**本次核战战斗内的活动借用载具**：会出现在初始出击/复活选择的 crews 里，
  但不会写入 `ownedUnits` / `crewGroups` / `crewTraining`，也不会永久进入机库队列。
- 战略轰炸机的高当量受核升级阶段限制：阶段 1 ≤10kt、阶段 2 ≤100kt、阶段 3 ≤10000kt。
  因此 B-52H（1450kt）/Tu-95M（1600kt）应到阶段 3 再上；开局先用 F-4E 5kt、
  MiG-23 5kt、A-7E/Su-24 30kt 等。

## 后端修改

### 1. 队列与借用名单（`backend/modes.py`）

- 核战时在已拥有空中乘员组之后追加当前国家的全部 `nt_` 载具：
  - `lineup` 包含它们；`nuclearLoaners` 记录借用名单；`maxLives=0` 仍为不限命。
- 新增 `is_nuclear_escalation(mode)` / `is_nuclear_loaner(mode, unit)`。
- `can_spawn()` 的核战分支本来就允许 `lineup` 内任意载具，因此 `nt_` 自动可无限次使用。

### 2. 借出校验与重复使用（`backend/service.py`）

- `_battle_unit_allowed()`：对 `nuclearLoaners` 中的 `nt_` 放行，不再要求
  `profile.isOwned()` 或 `unit in profile.crewGroups`；仍要求国家/载具组匹配。
- `_validate_player_loadout()`：`nt_` 借用机先走
  `dynamic_battle_ratings.validate_loadout` 做结构校验，然后跳过
  `weapon_entitlements` / 弹药归属校验。原因：native `nt_` 的常规预设也引用了
  活动改装件，而玩家并未拥有这些改装件；不跳过的话，默认/常规挂载会被
  “该挂载需要先购买对应的改装件”拒绝。原生核预设本身已在 entitlements 中
  验证通过。
- 初始部署 `deploy_unit`：借用机不执行 `crew_replenish.prepare` /
  `modifications.prepare_ammunition` / `capture_auto_refill`（它们要求 owned）。
- **修复同机重复使用被后备拦截**：`_begin_life` 的 `needs_backup` 原本对所有
  非自定义空战重复使用都要求 `battle_backups.can_use`，而空战历史在
  `battle_backups.can_use` 中固定返回 False，会导致第二架次同机被拒。
  现在核战模式排除 `needs_backup`，同一架 `nt_` 或普通队列机都可无限重复使用。
- `capture_auto_refill` 在 `_begin_life` 也加了 `self._is_owned` 保护。

## GUI 修改（包含在 `nuclear-escalation-respawn-gui-1.0.0`）

这些改动和“无限复活/全队列”在同一个 GUI 增量补丁里：

1. `scripts/offline/profile.nut` `getCrews()`：
   - 核战时把 `modeRules.lineup` 中尚未出现在乘员组的飞机（即 `nt_` 借用机）
     追加为**临时 crew 行**（负 id `-12000-*`、`isUnitOverrided=true`、
     `offlineSupport=true`），只在当前战斗/选择界面出现；
   - 不写 `ownedUnits`/`crewGroups`/`crewTraining`，战斗结束即消失。
2. `scripts/offline/combat.nut` `getCrewUnits()`：
   - 核战时直接返回完整 `modeRules.lineup`，使 no-crews/readyMask 等判断包含借用机。
3. `scripts/offline/modifications.nut`：
   - `weaponAvailable()` / `available()` / `tierAvailable()` 对
     `nuclearLoaners` 放行，不再因 `!profile.isOwned(unit)` 隐藏 `nt_` 的挂载；
   - 只在 `activeBattle.modeRules.nuclearEscalation` 且载具在 `nuclearLoaners`
     时生效，普通模式不变。

## 当前安装状态（2026-12-15 14:55 已同步）

- 当前 GUI SHA256：`11685afa3ddb57d1918fc271c49afb6eab5904440158d23bd5f90b6f8aa938ce`
- 当前 client ACES SHA256：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
- base-aces SHA256：`1af3899067c81bfbf4d807dbe56c41d2536030ea46b73a7bcd7020732b9db0ca`
- WOP GUI：images → infantry → A6 B61 5kt → nuclear 1.0.2 → F-16A GUI 1.0.4 →
  **respawn/loaner 1.0.0**；
- WOP ACES：F-16A ACES 1.0.1。
- respawn/loaner 补丁：
  `nuclear-escalation-mode/base-fixes/20261215-145314-nuclear-escalation-respawn-gui/nuclear-escalation-respawn-gui-1.0.0.woppatch`
  SHA256 `414a02a4adc6a50ba34c14fdbc48f174f5d1ec3d8c437b29a238cdff202fcbed`；
  修改 `combat.nut` + `profile.nut` + `modifications.nut`。
- 备份：`backups/20261215-145351-before-round2-install/`、WOP 自动
  `backups/wop-patch-20261215-145539-523581/`、`wop-patch-aces-20261215-145437-049018/`。
- 较早的两个 respawn 补丁目录（`143552`、`145203`）是中间版本，已被 `145314` 取代，
  未启用。

## 验证

- `modes.make_match()`：美国核战 lineup 追加
  `nt_a_10a_early / nt_a_6e_tram / nt_a_7e / nt_b_52h / nt_f_4e`；
  苏联追加 `nt_mig_23mld / nt_su_24m / nt_su_25t / nt_tu_95m`；
  `nuclearLoaners`、`can_spawn`、`is_nuclear_loaner` 均符合预期。
- `_battle_unit_allowed()`：空 profile 下 `nt_b_52h`/`nt_f_4e` 允许，普通未拥有
  载具仍拒绝。
- 原生核预设 B-52H 1450kt、Tu-95M 1600kt、F-4E B61 5/30kt、MiG-23 RN-28、
  Su-24 RN-40 全部通过；`nt_a_6e_tram` 的 B61 组件也可校验；
  `nt_a_6e_tram_default` / `nt_a_10a_early_default` 等常规默认挂载在借用机路径下
  也不再因未拥有活动改装件被拒。
- 后端 `py_compile`、WOP dry-run 均通过；待实机验证：
  - 核战开局/复活列表是否出现这 9 架（按国家）nt_ 借用机；
  - 选择 F-4E 5kt 等能否部署并投核弹；
  - 同一架 nt_ 第二次使用是否不再报后备/命数错误；
  - 阶段 3 再切换到 B-52H/Tu-95M。
- AI 仍然不会使用核弹机/核弹：`missionbuilder.nut` 与 `bots.py` 的 AI 挂载选择
  都会跳过 `totalNuclearYield>0` 的武器；AI 只参与常规战斗与复活。nt_ 借用机目前
  仅对玩家开放。

# 核弹机与 `nt_` 核弹模式机扫描

扫描对象：WOP 离线版 0.9.6 / 客户端 2.61.0.11。

数据来源：
- `data/unit-catalog.json`
- `work/economy-source/char.vromfs.bin/config/wpcost.blk`
- `client/aces.vromfs.bin` 中相关单位/预设文件（抽查核对）

判定方式：`wpcost.weapons` 中出现以下任一情况即视为核弹相关：
- 数值型 `totalNuclearYield > 0`；
- 使用了真实核弹组件资产（B28/B61/KB-1/RDS-4/RDS-37/RN-28/RN-40/Mk6/Mk7 等）；
- 旧式核弹行（如 `b_29_1xmk6`、`b_57b_1xmark7`、`tu_4_1xrds4`）。

已排除的误报：Mk77 凝固汽油弹、军舰/小艇 Mk6 深水炸弹与迫击炮、KB-1 水雷、飞机型号名里的 Mk6/Mk7 字样。

## 结论

- 核弹航空器共 **66 架**：`*_killstreak` **59 架** + `nt_*` **7 架**；普通可见飞机未发现核弹挂载。
- 59 架 killstreak 核弹机**全部至少有一条标准核弹行**（`isWeaponForCustomSlot = false` 或对应标准预设）。没有“只有自定义核弹组件”的 killstreak 机。
- `nt_*` 总共 9 架，其中 7 架有核弹、2 架没有核弹（`nt_su_25t`、`nt_a_10a_early`）。
- 7 架有核弹的 `nt_*` 中，**只有 `nt_a_6e_tram` 完全没有标准核弹行**：它的 B61 5kt 只存在于 `isWeaponForCustomSlot` 自定义组件里。这就是 A6E 需要专用 GUI 补丁的原因；其他 `nt_*` 至少有 1 条标准核弹行。
- 因此“把自定义核弹组件提升为标准行”的现有补丁只需服务 A6E；它不会、也无需自动应用到 59 架 killstreak 机。
- A6E 基型里连 B61 30kt 都没有（既无标准行也无自定义组件行），所以 30kt 不是“取消过滤”能解决的；需要像 A6 v1.0.4 这样在 native 中补 `b61_30kt` 槽位预设、30kt 装载预设文件，再在 GUI 中新增 30kt 标准武器行。

## `nt_*`（9 架，7 架有核弹）

| 单位 | 标准核弹行（`totalNuclearYield`） | 自定义组件核弹行（`totalNuclearYield`） | 备注 |
|---|---|---|---|
| `nt_b_52h` | `nt_b_52h_default`（B28，1450kt） | 无 | 巨型当量，标准行正常 |
| `nt_tu_95m` | `nt_tu_95m_default`（RDS-37，1600kt） | 无 | 巨型当量，标准行正常 |
| `nt_f_4e` | `nt_f_4e_b61`（B61，5kt）、`nt_f_4e_b61_30kt`（30kt） | `bombguns_us_b61_5kt`、`bombguns_us_b61_30kt` | 5/30kt 标准行齐全 |
| `nt_su_24m` | `nt_su_24m_rn_40`（RN-40，30kt） | `bombguns_su_rn_40`（30kt） | 只有 30kt，缺 5kt |
| `nt_mig_23mld` | `nt_mig_23mld_rn_28`（RN-28，5kt） | `bombguns_su_rn_28_nt`（5kt） | 只有 5kt，缺 30kt |
| `nt_a_7e` | `nt_a_7e_b61_30kt`（B61，30kt） | `bombguns_us_b61_30kt`（30kt） | 只有 30kt，缺 5kt |
| `nt_a_6e_tram` | **无** | `bombguns_us_b61_5kt`（5kt） | 唯一没有标准核弹行的 `nt_*`；基型也没有 30kt |
| `nt_su_25t` | 无 | 无 | 非核弹单位 |
| `nt_a_10a_early` | 无 | 无 | 非核弹单位 |

说明：A6E 的 30kt 是 v1.0.4 与 `a6e-b61-30kt-loadout` 补丁新增的，游戏基础数据中不存在；上表是基础数据扫描结果。

## `*_killstreak` 核弹机（59 架）

按机型族统计（同一机型的不同国家/折叠变体合并）：

| 机型族 | 数量 |
|---|---:|
| F-16A Block 15 ADF | 6 |
| F-16D Block 40 Barak II | 1 |
| F-16A Block 20 MLU | 1 |
| J-10A | 1 |
| F-2A | 1 |
| F-105D | 2 |
| F-111F | 3 |
| Tornado IDS ASSTA1 | 5 |
| Tornado IDS IT Mod95 | 1 |
| Su-17M4 | 2 |
| Su-24M | 2 |
| Su-7BKL | 2 |
| MiG-29SMT | 1 |
| JH-7A | 1 |
| Jaguar A | 8 |
| IL-28 | 2 |
| Canberra B Mk6 | 8 |
| B-29 | 8 |
| B-57B | 2 |
| Tu-4 | 2 |
| **合计** | **59** |

这 59 架都至少有一条标准核弹行；B-29/B-57B/Canberra/Tu-4/IL-28 等旧式机的标准行使用旧式核弹资产且没有写 `totalNuclearYield`，但它们的行本身是标准行。

### 无核弹的 killstreak 单位（15 架）

- 8 架 `ucav_mq_1_predator_*_killstreak`、`ucav_orion_killstreak`、`ucav_wing_loong_i_killstreak`（共 10 架无人机）；
- 5 架直升机：`mi_28n_killstreak`、`mi_4av_killstreak`、`h_34_killstreak`、`mi_35m_killstreak`、`ah_64a_killstreak`。

## 对补丁范围的影响

1. 当前 `a6e-b61-standard-loadout` 补丁的代码条件是 `entry.modId == "a6e_nuclear"`，只作用于 A6E。
2. 从数据看，它属于 A6E 专用数据修复：59 架 killstreak 不需要；其他 6 架有核弹的 `nt_*` 也已有标准核弹行。
3. 30kt 对 A6E 需要额外数据（槽位 + 装载预设 + 标准武器行），也是 A6E 专用；其他 `nt_*` 缺的是别的当量组合（例如 `nt_su_24m` 缺 5kt、`nt_mig_23mld` 缺 30kt、`nt_a_7e` 缺 5kt），若以后要把它们也做成“全当量”模组，需要逐机型另补。

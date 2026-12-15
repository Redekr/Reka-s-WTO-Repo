# 2026-12-15 焚风山谷（Kamchatka）核战出生点反向修复

## 现象

核战冲突选“焚风山谷”（官方中文名，对应 `levels/air_kamchatka.bin`）时，双方出生点
与防空阵地对调：玩家/友军一出生就在敌方 SAM/SPAA 和机场附近，立刻被防空攻击。
原版 TDM 有两份任务：

```text
src/mis/air_kamchatka_nuclear_escalation_tdm.blk
src/mis/air_kamchatka_mirror_nuclear_escalation_tdm.blk
```

我们之前的包装模板固定导入非镜像版。

## 取证

### WOP 在 Kamchatka 的 t1/玩家出生点

`data/mode-worlds/air_kamchatka_bfd_norespawn_realistic_2.blk`：

```text
t1_air_spawn_top   tm ... [2837.2, 1500.0, 43711.6]   # 与日志中的玩家出生点一致
t2_air_spawn_top   tm ... [-36254.3, 1500.0, -46163.3]
```

日志（2026-12-15 14:04 核战 Kamchatka 1.0.2 会话）：

```text
WTOFFLINE player air respawn base registered target=player_air_spawn team=A
WTOFFLINE spawn base ... selected=Point3(2837.2, 19.6853, 43711.6)
```

### TDM 非镜像版在该位置的阵营

在非镜像 `air_kamchatka_nuclear_escalation_tdm.blk` 中，坐标 `(2837, 43711)` 附近是：

- `t2_airfield_01` (1431, 35980)
- `t2_long_sam_site_01` (8792, 52450)
- `t2_spaa_cover_foundation_07/08`
- `t2_longrange_radar_squad` 等

也就是说 WOP 的 **t1 玩家/友军出生点**落在 TDM 非镜像的 **t2 敌方**机场/防空圈里。

### 镜像版

`air_kamchatka_mirror_nuclear_escalation_tdm.blk` 把 t1/t2 的部署位置对调：

| 项目 | 非镜像 TDM | 镜像 TDM |
|---|---|---|
| `t1_airfield_main` | `-40420, -58975` | `52282, 52625` |
| `t2_airfield_main` | `52282, 52625` | `-40420, -58975` |
| `t1_airfield_04` | `-30743, -37110` | `17938, 46273` |
| `t2_airfield_04` | `17938, 46273` | `-30743, -37110` |
| 玩家出生点 `(2837,43711)` 附近 | `t2_*`（敌） | `t1_*`（友） |

因此 Kamchatka 必须使用 **mirror** TDM 任务；这样 WOP 的 t1 玩家/友军出生点
（2837,43711）与镜像 t1 机场/防空同侧，WOP t2 敌军出生点（-36254,-46163）与镜像
t2 设施同侧。

### 其他地图

- **South Eastern City（东南城市）**：WOP t1 出生点
  `air_southeastern_city_bfd_norespawn_realistic_2.blk` 的 `t1_air_spawn_top` 在
  `(-48989, -14098)`；非镜像 TDM 的 `t1_airfield_main` 在 `(-46987, -14205)`，
  **已经对齐**；镜像反而会搞反。所以东南城市保持非镜像。
- **Archipelago**：当前没有对应的离线空战 mode-world，不在
  `NUCLEAR_TDM_LEVELS` 地图池内，暂不改；若以后启用，需要按同样方式对照其
  WOP 出生点决定用非镜像还是镜像。

## 修改

`build_wrappers.py` 的 `TDM_MAPS`：

```python
"kamchatka": "air_kamchatka_mirror_nuclear_escalation_tdm.blk",
"south_eastern_city": "air_south_eastern_city_nuclear_escalation_tdm.blk",
"archipelago": "air_archipelago_nuclear_escalation_tdm.blk",
```

并在代码中留下上述原因注释。重新生成的包装：

- `data/missions/nuclear_escalation_kamchatka.blk` 的 import 从
  `air_kamchatka_nuclear_escalation_tdm.blk` 改为
  `air_kamchatka_mirror_nuclear_escalation_tdm.blk`；
- mission.name 仍是 `nuclear_escalation_kamchatka`；
- 东南城市/群岛包装不变。

生成（先写临时目录，未动正在运行的游戏）：

```text
tmp/wrappers-kamchatka-mirror/nuclear_escalation_kamchatka.blk
  -> import air_kamchatka_mirror_nuclear_escalation_tdm.blk
tmp/wrappers-kamchatka-mirror/nuclear_escalation_south_eastern_city.blk
  -> import air_south_eastern_city_nuclear_escalation_tdm.blk
```

备份：`backups/20261215-144332-before-kamchatka-mirror/`（旧 `build_wrappers.py`）。

## 安装状态（2026-12-15 14:55 已写入）

- 已备份并替换 `data/missions/nuclear_escalation_*.blk` 为镜像生成版；Kamchatka 导入 mirror TDM。
- 当前 GUI `11685afa3ddb57d1918fc271c49afb6eab5904440158d23bd5f90b6f8aa938ce`，ACES `c8bb804a54d2e5d935583d9ed7328a78b0255f06ee8c3b81c25de0e5e1b1988a`；备份 `backups/20261215-145351-before-round2-install/missions/`。

- 备份并替换 `data/missions/nuclear_escalation_*.blk` 为
  `tmp/wrappers-kamchatka-mirror/` 下的版本；
- 这是数据文件修复，不经过 WOP GUI/ACES 补丁；需要重新进入核战 Kamchatka 任务
  才会生效；
- 与 1.0.2 的 mission.name、复活/全队列补丁不冲突。

## 待实机验证

- 核战 Kamchatka 开局：玩家/友军出生点附近应是友军 `t1_*` 机场/防空，不再被
  敌方 SAM/SPAA 立刻攻击；
- 敌方 AI 位于镜像 t2 侧；
- 东南城市核战仍保持正确的非镜像方向；
- 不要用 63 bots（另有 64 人原生崩溃问题）。

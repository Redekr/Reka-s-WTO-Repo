# F-16A B61 5/30/400kt 补丁验证记录

日期：2026-12-15
客户端：2.61.0.11（WOP 0.9.6）
状态：**ACES 1.0.0 + GUI 1.0.3 已安装**（GUI 1.0.0~1.0.2 因黑屏/登录错误撤回）；官方 ACES 重建成功；游戏未运行，等待进游戏测试。

> 2026-12-15 13:42 追加：GUI 1.0.0 的 `blkgetters.nut` 丢失了 `finalizeShopResearchLinks`
> 的递归循环与结束花括号（`blkgetters.nut:166`），1.0.1 又因 `aim9Source` 用 `let` 后二次赋值
> 报 `blkgetters.nut:85 can't assign to binding 'aim9Source'`；两处均已修复，当前为 GUI 1.0.2。
> 核战补丁 1.0.1 同时修复了 `battle.nut` 中 `template` 的同类 `let` 重赋值。
> 2026-12-15 13:47 再追加：GUI 1.0.2 的 `addF16aCloneWeapon` 用 `weapons[name]` 读取缺失键抛异常
> （`the index 'bombguns_us_b61_5kt' does not exist`），导致本地 profile 初始化失败、登录卡住；
> GUI 1.0.3 改为 `weapons?[name]`。详细记录见 [FIX-20261215-blkgetters-syntax.md](FIX-20261215-blkgetters-syntax.md)。

## 补丁与目标哈希

| 补丁 | SHA256 | base | target |
|---|---|---|---|
| `f16a-b61-loadouts-aces-1.0.0.woppatch` | `fec0cb20d1137748491977eabdb30bd5f30e04611dff9bc59659b5315ab4bbbd` | base-aces `638bb1ed...` | `0c902486...` |
| `f16a-b61-loadouts-gui-1.0.3.woppatch` | `d4cefc2a30afaa4d8eb595cbf2f724a826f8a1f98b90e2b406f14ba77f0c683c` | GUI `1a226804...` | `306ba2c1...` |

ACES 补丁变更的成员：
- `gamedata/flightmodels/f_16a_block_15_adf.blk`
- `gamedata/flightmodels/f_16a_block_15_adf_italy.blk`
- `gamedata/flightmodels/f_16a_block_20_mlu.blk`

ACES 补丁新增的成员：
- `gamedata/weapons/bombguns/us_b61_400kt.blk`
- `gamedata/flightmodels/weaponpresets/f_16a_b61_5kt_nt.blk`
- `gamedata/flightmodels/weaponpresets/f_16a_b61_30kt_nt.blk`
- `gamedata/flightmodels/weaponpresets/f_16a_b61_400kt_nt.blk`

GUI 补丁变更的成员：
- `scripts/offline/blkgetters.nut`
- `scripts/weaponry/weaponryvisual.nut`

## 已执行校验

1. `wop_patch.cmd verify --patch <aces>`：ok（7 个 operations）。
2. `wop_patch.cmd verify --patch <gui>`：ok（2 个 operations）。
3. `wop_patch.cmd apply --dry-run` 对 base-aces：ok；对当前 GUI：ok。
4. 临时 apply ACES 补丁到 base-aces：输出 SHA256 与 target `0c902486...` 一致。
5. 临时 apply GUI 补丁到当前 GUI：输出 SHA256 与 target `ead7c9dd...` 一致。
6. 与 A6 B61 30kt 补丁的 GUI 兼容性：
   - 先 A6 30kt → 再 F-16 GUI：合并输出 SHA256 `8adb007b...`；
   - 先 F-16 GUI → 再 A6 30kt：合并输出 SHA256 `8adb007b...`；
   - 两个顺序结果一致，说明两个 GUI 补丁改不同成员、可共存。
7. 源文件检查：
   - 三个可见机 native 的 slot 5 均包含 `b61_5kt` / `b61_30kt` / `b61_400kt`；
   - 三个 `weapon_presets` 条目均为 `f_16a_b61_{5kt,30kt,400kt}_nt`；
   - MLU 额外包含 `ptb_slot6` / `aim_9l_wingtip`；
   - 添加的 B61 槽位块和组件不含 `reqModification`；
   - 400kt 弹体：`yield=400`、`proximityFuse.radius=80`、`iconType=bombs_heavy_nuke`、保留 B61 mesh。

## 安装结果与首次失败原因

首次通过 WOP GUI/CLI 执行 ACES sync 时失败，错误：

```text
官方 ACES 重建失败 (exit 1):
{"rebuilt": false, "overlaySHA256": null, "acesSHA256": null,
 "error": "Mods changed after preparation; restart preparation before building"}
```

根因：`work/mod-runtime/registry.json` 的准备时间是 10:50:42，而
`Mod/a6e_nuclear_mod.zip` 在 10:55:58 被替换为 v1.0.4；官方重建发现当前
Mods 指纹与准备文件不一致，因此在打包前中止。补丁前像/内容校验本身没有失败，
base-aces 也未被半写入。

处理：重新执行 `tools/prepare_mods.py`（得到指纹
`04aa8a1e882862acac4151850c7c0a76c35cc9f1f7a00bf449a9fae8f0441c69`），
把 ACES 补丁重新加入 aces 启用列表，再执行
`wop_patch.cmd sync --archive aces --install`。官方重建成功：

- base-aces：`0c902486...`（ACES 补丁目标）；
- client/aces：`41013dff...`；
- `overlayUsed=false`、`nativeGuiGamePreserved=true`；
- aces 启用：`f16a-b61-loadouts-aces`。

**以后替换 `Mod/` 中的 ZIP 后，先重新准备/刷新模组，再同步 ACES 补丁。**

## 已安装状态

- GUI：`cf0badc82d704fa919970c32024a0efc32428ad3c39e7108c2a2739e4ed38f5e`；
  启用 `nuclear-mod-card-images`、`wop-infantry-fix-gui`、`a6e-b61-standard-loadout`、
  `f16a-b61-loadouts-gui`（1.0.3）、`nuclear-escalation-offline`（1.0.2）。
- Game：`eeb7016daada77a27dd71a24b2ac53d1d49bf4034a7ad03e1fb345f96f6de4e6`；
  启用 `wop-infantry-fix-game`。
- client/aces：`41013dff0778e7e2c1f78aba9a149a49d1767e9c2f778e568689947878c54a20`；
  base-aces：`0c902486a75fbaf7ca370875a25f1e885fa211819dc08c886b05cc1642d22b84`。
- 已确认安装后的 client/aces 里存在 `us_b61_400kt.blk`、三个
  `f_16a_b61_*_nt.blk`，三个可见 F-16A native 均含 5/30/400kt B61 槽位；
  GUI 的 `blkgetters.nut` / `weaponryvisual.nut` 也包含注入代码与三档显示名。
- 当前 Mod/ 中 A6 已是 v1.0.4；A6 B61 30kt GUI 补丁尚未加入启用列表。

## 尚待游戏内确认

- 本补丁把可见机 native 从二进制 BLK 换成文本 BLK（现有 Mod 单位 native 也是文本，已由游戏加载）；
  这是原版可见机路径首次采用此方式，需进游戏确认加载无报错。
- 400kt 的爆炸范围、特效缩放和实际伤害需实机确认。
- 需确认三个 B61 档位都出现在 F-16A 原版挂载列表、可选择、可保存并正常出击。
- 核升级模式阶段上限 10 / 100 / 10000 kt，400kt 仅在阶段 3 或普通无阶段任务可用。
- 本次仅覆盖 US ADF / Italy ADF / China MLU 三型；其他 F-16A 型号未改。

## 当前待办

- F-16A 三档 B61 需进游戏验证挂载列表、实际挂载、存档与默认原版升级树；
- 400kt 的爆炸/特效/伤害需实机确认；
- A6 B61 30kt 的 GUI 补丁仍未启用/同步；
- 其他 F-16A 型号未改。


## 2026-12-15 14:55 最新安装

- 新补丁目录：`base-fixes/20261215-143620-f16a-b61-loadouts/`（ACES 1.0.1 / GUI 1.0.4）。
- 当前 GUI `e8df4a95d2d42214dff0a9755059534c9f5a086972a52389804dc6b1a8fe5470`；client ACES `c8bb804a54d2e5d935583d9ed7328a78b0255f06ee8c3b81c25de0e5e1b1988a`；base-aces `1af3899067c81bfbf4d807dbe56c41d2536030ea46b73a7bcd7020732b9db0ca`。
- 已安装，待实机验证自定义 B61 与 CCIP/CCRP；本文件前面章节是 1.0.3 及更早历史。

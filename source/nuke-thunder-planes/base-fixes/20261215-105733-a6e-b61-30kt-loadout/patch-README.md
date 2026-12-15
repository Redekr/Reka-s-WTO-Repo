A-6E B61 30kt 标准挂载补丁（WOP-PatchLoader .woppatch）

适用归档：gui
适用客户端：2.61.0.11
补丁 id：a6e-b61-30kt-loadout
版本：1.0.0

前置：
- A-6E TRAM 核弹型 v1.0.4 ZIP；
- 当前 GUI 已包含此前 A-6E B61 5kt 标准挂载补丁（a6e-b61-standard-loadout）；
- 本补丁的 modregistry.nut preimage 为 5kt 补丁后的版本，不能直接套在更早的 GUI 上。

背景：
nt_a_6e_tram 的 WeaponSlots 里只有 B61 5kt 槽位预设，没有 B61 30kt；A-6E
v1.0.4 已补 b61_30kt 槽位预设和 30kt 装载预设。本补丁为目标 A-6E 变体新增
标准武器行 bombguns_us_b61_30kt，使 30kt 与 5kt 一样出现在标准挂载列表。

修改：
scripts/offline/modregistry.nut
  当 entry.modId == "a6e_nuclear" 时：
  1. 保留 5kt 行并清除其 isWeaponForCustomSlot；
  2. 若 target.weapons 中没有 bombguns_us_b61_30kt，则新增该行，字段为：
     totalBombRocketMass=350，totalBombCount=1，totalNuclearYield=30.0，
     weaponDamage=1200000，weaponmask=8，isWeaponForCustomSlot=false。

效果：
A-6E TRAM 核弹型的挂载列表应同时显示 B61 5kt 与 B61 30kt 标准项；
30kt 项加载 native 文件内 bombguns_us_b61_30kt 预设 -> mod 命名空间的
nt_a_6e_tram_b61_30kt.blk -> slot 3 的 b61_30kt -> us_b61_30kt.blk。
B-52H / Su-24M / J-10A 不受影响。

base GUI SHA256：1a226804043e223037ddf423db374b9ec4823c4837c349d5cac01cd4ed6088c0
target GUI SHA256：5ad4ddc0fe22981f6ea389e652277a54e2cfc26d01d98bebe4d838c14f80bed9
modregistry.nut preimage SHA1：3d9071bd154e6c5565ce9fdcc47d6cdfee39be08
modregistry.nut result SHA1：1f922df67ca4dfe7c754247d009b8fd39f1b621d

安装（先退出游戏，在 WOP-PatchLoader 目录）：
  wop_patch.cmd apply --base "..\..\client\gui.vromfs.bin" ^
    --patch "..\..\redekr's fix\nuke-thunder-planes\base-fixes\20261215-105733-a6e-b61-30kt-loadout\a6e-b61-30kt-loadout-1.0.0.woppatch" ^
    --install --game-root "..\.."
也可以在 PatchLoader 中把本补丁加入启用列表后同步。

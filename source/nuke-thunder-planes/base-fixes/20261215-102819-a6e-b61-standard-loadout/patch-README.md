A-6E B61 标准挂载补丁（WOP-PatchLoader .woppatch）

适用归档：gui
适用客户端：2.61.0.11
前置：A-6E TRAM 核弹型 v1.0.3 ZIP，以及已安装的核弹模组图片修复补丁
（nuclear-mod-card-images）和当前 WOP 客户端基础补丁。

背景：
A-6E 的核战基型 nt_a_6e_tram 里，B61 5kt 是一个 isWeaponForCustomSlot 的
自定义挂载组件；标准挂载列表会把它过滤掉。A-6E v1.0.3 把单位里的 B61 预设
改名为基型已有的武器行键 bombguns_us_b61_5kt，本增量补丁再把这个武器行从
自定义挂载组件改成标准挂载项。

修改：
scripts/offline/modregistry.nut
  当 entry.modId == "a6e_nuclear" 时，把 target.weapons["bombguns_us_b61_5kt"]
  的 isWeaponForCustomSlot 设为 false。

效果：
A-6E TRAM 核弹型的挂载列表应直接显示 bombguns_us_b61_5kt 这一项，加载原生
B61 5kt 核弹预设 nt_a_6e_tram_b61_5kt.blk。B-52H / Su-24M 不受影响。

安装（先退出游戏）：
本补丁是建立在已安装 nuclear-mod-card-images 补丁后的 GUI 之上的增量补丁。
在 WOP-PatchLoader 目录运行：
  wop_patch.cmd apply --base "..\..\client\gui.vromfs.bin" ^
    --patch "<本补丁路径>" --install --game-root "..\.."
或在 PatchLoader 中把本补丁加入启用列表并同步。安装后重启游戏。
若需要从干净基线重建 GUI，启用顺序应为：nuclear-mod-card-images -> 步兵 GUI
补丁 -> 本补丁（以及你现有的其他补丁）；本补丁的 preimage 是带图片补丁的
modregistry.nut，不能直接应用到干净基线。

核弹模组卡片图片修复（WOP-PatchLoader 2.0 / wop-patch/1）

适用归档：gui
适用客户端：WOP 0.9.6（2.61.0.11）

问题：
模组单位注册逻辑在生成 wpcost 覆盖数据时，会把 customImage 强制改为模组单位 id，
并可能丢失基型自带的 customTooltipImage。航空模组变体因此找不到自己的飞机图片：
小缩略图或悬浮资料卡大图空白。配套的 v1.0.2 B-52H / Su-24M / A-6E 核弹型包已改回
核战基型（nt_b_52h / nt_su_24m / nt_a_6e_tram）作为 base，以恢复核弹挂载；
这些基型自带正确的原版飞机图片字段，但会被模组注册器覆盖，因此需要本补丁。

修改（scripts/offline/modregistry.nut）：
1. 仅当基型没有 customImage 时，才回退使用 entry.modBase；
   基型自带 customImage 时保留原值。
2. 当基型没有 customTooltipImage 时，为 aviation / helicopters 变体回退到
   !#ui/aircrafts/<entry.modBase>.avif。

效果：
- v1.0.2 核弹机变体保留基型的缩略图与资料卡大图路径；
- 将来继续使用可见原版作为 base 的航空模组也不会丢失大图；
- 不改变武器、挂载、改装、经济数据。

安装（先完全退出游戏）：
命令方式（在 WOP-PatchLoader 目录）：
  wop_patch.cmd apply --base "..\..\client\gui.vromfs.bin" ^
    --patch "<本补丁路径>" --install --game-root "..\.."
或在 WOP-PatchLoader 界面中导入本 .woppatch 并启用。安装后请重启游戏。
本补丁只修改 client/gui.vromfs.bin；v1.0.2 模组 ZIP 需要单独替换安装。

注：当前 WOP-PatchLoader 的 gui 状态下 wop-infantry-fix-gui 仍指向缺失的
1.5.16-B 源文件（目录里只有 1.5.17/1.5.18）。在修复该状态前，直接执行
sync --archive gui 可能失败；但本 .woppatch 可以单独 apply 到当前 GUI。

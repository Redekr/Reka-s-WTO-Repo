# 离线战局控制台 5.0.8-26309

适用于 WOP 0.9.6 / 客户端 2.63.0.9。

## 发布包

- [GitHub Release tools-5.0.8-26309](https://github.com/Redekr/Reka-s-WTO-Repo/releases/tag/tools-5.0.8-26309)
- `离线战局控制台-5.0.8-26309.zip.sha256`

从 Release 下载 ZIP 后解压，启动 `离线战局控制台.exe`，选择 WOP 根目录（包含 `client`、`data`、`runtime`、`tools`）。控制器会按其事务流程备份、安装和校验以下内容：

- `client/game.vromfs.bin`、`client/gui.vromfs.bin`、`client/mis.vromfs.bin`
- `bin/wto_native.dll`
- PatchLoader 补丁链和基线状态
- 已登记的后端与任务资源

不要单独启用或停用 BaseHit GUI 补丁；必须使用这个配套版本的整体安装/恢复流程。

## 5.0.8 修复

- 战区伤害比例改用 BaseHit v2 无浮点载荷事件传递，保留原计分公式、积分、银狮/研发收益与摧毁扣票。
- 支持从 5.0.7 原版或 BaseHit RC1 升级。
- 把原生运行库和 GUI 计分补丁纳入同一事务，安装失败或回滚时不会遗留半套版本。
- 保留核战 TDM rank 变体、自定义任务和此前补丁链。

## 源码

控制器源码位于仓库 `source/ai-loadout-control/5.0.8-26309/`。原生 BaseHit v2 修改为 `p1_hooks.cpp` 和 `basehit_v2.hpp`，GUI 接收端为 `combat.nut` 和 `receiver.nut`。

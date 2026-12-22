# 离线战局控制台 5.0.16-26309

适用于 WOP 0.9.6 / 客户端 2.63.0.9。

## 发布包

- [GitHub Release tools-5.0.16-26309](https://github.com/Redekr/Reka-s-WTO-Repo/releases/tag/tools-5.0.16-26309)
- `tools/OfflineBattleControl/OfflineBattleControl-5.0.16-26309.zip.sha256`

从 Release 下载 ZIP 后解压，启动 `离线战局控制台.exe`，选择 WOP 根目录（包含 `client`、`data`、`runtime`、`tools`）。控制器会按其事务流程备份、安装和校验以下内容：

- `client/game.vromfs.bin`、`client/gui.vromfs.bin`、`client/mis.vromfs.bin`
- `bin/wto_native.dll`
- PatchLoader 补丁链和基线状态
- 已登记的后端与任务资源

不要单独启用或停用 BaseHit GUI 补丁；必须使用这个配套版本的整体安装/恢复流程。
旧版已被识别时可直接覆盖升级；5.0.11 + 莫尔兹比 EC 0.2.0 安装会按标准版覆盖，EC 不再生效。

## 5.0.16 变更

- 载具列表、海战航空兵、目标在场队列共用选择器公共框架与搜索筛选树。
- 公共操作：复制选中载具名称、交换双方载具、从另外两个游戏模式同步对应载具列表。
- 新增海战 GUI 补丁关闭“任务目标闪烁”，修复 4 架或更多 AI 飞机的地图图标闪烁。
- 保留 5.0.15 目标在场队列、显式目标不受自动 AI BR 限制、自定义房间会话清理。
- 保留 5.0.8 的 BaseHit v2、核战任务修复、rank 归档和事务升级/回滚；保留 5.0.11 的海战航空兵与 BattleRecovery。

## 源码

控制器源码位于仓库 `source/ai-loadout-control/5.0.16-26309/`。原生 BaseHit v2 修改仍保留在 `source/ai-loadout-control/BaseHit-v2-26309/`。

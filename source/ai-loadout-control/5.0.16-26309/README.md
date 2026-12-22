# 离线战局控制台 5.0.16-26309 源码

此目录包含控制器源码、嵌入式后端载荷、PatchLoader 补丁配置、测试和发布资源清单。

## 5.0.16 变更

- 载具列表、海战航空兵、目标在场队列共用 `UnitPickerBase` 公共选择器框架；统一了搜索/筛选树和公共操作。
- 所有选择器加入“复制名称到剪贴板”“交换双方载具”“从另外两个游戏模式同步对应载具列表”。
- 目标队列保持逐行数字框，支持原位修改目标数量。
- 新增 `wop-fleet-marker-blink-gui` GUI 补丁：海战任务关闭 `hudMarkersBlink`，AI 飞机地图图标不再闪烁，即使只有 4 架飞机。
- 保留 5.0.15 的目标队列显式目标不受自动 AI BR 限制、自定义房间会话清理和全部旧功能。

## 构建说明

完整重建需要 `release-assets/` 中的 WOP 归档快照（仓库未提交 `.vromfs.bin`）、`build/` PyInstaller 配置及 `gui` 依赖。正式发布包可从 GitHub Release 下载，无需源码构建即可使用。

发布配置与哈希：`tools/OfflineBattleControl/`。

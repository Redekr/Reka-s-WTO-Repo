# WOP offline map drag fix

适用于 War Thunder Offline 0.9.5 / 客户端 2.61.0.11。

## 问题

空战/陆战离线战斗里，M 地图可以打开，但右键/拖动无法移动地图中心。

## 根因

`RespawnHandler` 是 `keepLoaded = true` 的地图 handler。部署完成后
`scripts/offline/battle.nut` 会明确执行 `setAllowMoveCenter(false)`；
之后再次打开地图时，如果 handler 走 `reinitScreen()` 复用路径，
不会重新触发 `onSceneActivate()`，因此 `setAllowMoveCenter` 一直保持关闭。

## 修复

只修改 `scripts/respawn/respawn.nut`：

- 新增 `armOfflineMapDrag()`；
- 在 `onSceneActivate(show)` 显示地图时调用；
- 在 `reinitScreen()` 后调用；
- 用 `defer` 等场景真正 active 后再设置，避免被初始化顺序覆盖；
- 地图处于 POI 设置模式时仍保持拖动关闭。

## 验证建议

1. 安装后进入 Air RB；
2. 第一次按 M 打开地图，试右键拖动；
3. 关闭地图，再按 M 打开，试第二次拖动；
4. 如果仍然不能拖动，请回报具体模式，并考虑 `reactivegui/offlinemapinput.nut` 的 `M:2` 热键冲突。

## 范围

只改一个成员：

```text
scripts/respawn/respawn.nut
```

不修改 game/char/aces，不改 `client-build.json` 之外的清单字段。

# 控制器重载测试修复

## 目标

缓解 `scripts/controls/controlsutils.nut` 中控制器弹窗修复导致的额外设备枚举，避免幽灵 HID 事件反复触发：

```text
controls.joystickConnected
→ fill_joysticks_desc
→ 设备配置变化
→ controls preset 重载
→ 输入/自由视角被重置
```

## 改动

只改 `scripts/controls/controlsutils.nut`：

- 战斗/非菜单环境下，`onJoystickConnected()` 直接返回，不再调用 `hasConnectedJoystick()`；
- 菜单里对 DirectInput 设备查询做 1 秒节流；
- `onJoystickDisconnected()` 只有在已确认真实控制器存在时才查询设备；
- 没有真实设备时，幽灵 add/disconnect 不会触发额外枚举。

## 不是正式修复

这是一个**测试补丁**，用于验证：

1. 控制预设重载是否明显减少；
2. 自由视角是否不再被重置；
3. 原控制器插入/断开弹窗是否仍可接受。

## 预期结果

- 当前 GUI base：`8f1fcfd610d7e44b…`（ui-fix 0.2.0 + team-hitmarks 2.16.5）
- 只应用本补丁：`d0a8ebff8096b627…`
- 从基线 `202174…` 同步三个补丁时，最终哈希还会包含启用列表元数据（`installed_patches.nut`），因此以加载器实际输出为准；用 `--dry-run` 或 GUI 的“检查兼容性/仅生成文件”先核对。

## 使用

- 先关闭游戏；
- 加载器基线仍是 `202174...`；
- 在现有启用列表末尾增加本补丁：
  - `wop095-ui-fix`
  - `wop-groundrb-team-hitmarks 2.16.5`
  - `wop-controls-reload-fix`
- 应用/安装；
- 进游戏测试 5–10 分钟。

如果问题仍然存在，需要重新抓日志看：

```text
got devnodes changed
isDeviceConfigChanged
LoadControls
```

如果这些数量仍很高，说明循环在原生 `fixDeviceMapping()`/HID 层，不是 GUI 的额外枚举；需要进一步改输入层路径。

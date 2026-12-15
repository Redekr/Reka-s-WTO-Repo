# WOP-095-UI-fix

适用于 War Thunder Offline 0.9.5（客户端 2.61.0.11）。

包含两个修复：

1. `scripts/controls/controlsutils.nut`
   - 过滤无关 HID/USB 变化触发的 `controls.joystickConnected` 假事件；
   - 只在真实控制器从“不存在”变为“存在”时弹一次提示。
2. `scripts/offline/profile.nut`
   - 为离线角色补充 `shop_get_unit_excess_exp` 适配器；
   - 改装修界面“可用研发点”不再总是 0。

补充说明：

- 这是成员级补丁，不是整包替换；
- 应用前需要设置目标归档基线；
- 同一成员被其他补丁修改时会报 preimage 冲突；
- 补丁包只包含上述两个成员，不修改其他文件。

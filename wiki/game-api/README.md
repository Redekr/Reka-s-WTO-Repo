# WOP game API

- [`wtoffline-functions.md`](wtoffline-functions.md)：从当前 WOP game 归档提取的 `wtoffline_*` 定义。每个条目包含完整签名、来源 `game.vromfs.bin::member` 和源码行号。
- [`is_in_area.md`](is_in_area.md)：当前构建的原生 `is_in_area` 重载和 EC 捕获脚本踩坑记录。
- [`hud-markers.md`](hud-markers.md)：友军/敌军 HUD 标记只显示昵称或只显示机型的 WOP 模式/单位类型分支。
- [`target-locking.md`](target-locking.md)：`unitSetIndication`、`unitSetProperties`、`call_mission_action`、`get_selectedTarget` 以及地图/POI API 的目标锁定用法与实测坑点。

这些是签名参考，不是游戏源码副本。函数行为仍以本地 WOP 归档为准；行号可能随补丁版本变化。

```powershell
py -3 wiki/tools/query.py --kind game capture
py -3 wiki/tools/query.py --exact wtoffline_ec_capture_control_es
```

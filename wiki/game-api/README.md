# WOP game API

- [`wtoffline-functions.md`](wtoffline-functions.md)：从当前 WOP game 归档提取的 `wtoffline_*` 定义。每个条目包含完整签名、来源 `game.vromfs.bin::member` 和源码行号。
- [`is_in_area.md`](is_in_area.md)：当前构建的原生 `is_in_area` 重载和 EC 捕获脚本踩坑记录。

这些是签名参考，不是游戏源码副本。函数行为仍以本地 WOP 归档为准；行号可能随补丁版本变化。

```powershell
py -3 wiki/tools/query.py --kind game capture
py -3 wiki/tools/query.py --exact wtoffline_ec_capture_control_es
```

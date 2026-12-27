# WOP Function Wiki

独立的 WOP 函数查询分支：`wiki/wop-functions`。

入口：

- [Wiki 首页](wiki/README.md)
- [函数索引](wiki/index.json)
- [已知坑点](wiki/PITFALLS.md)
- [.clog 解码工具](wiki/CLOG.md)
- [WOP 游戏函数](wiki/game-api/wtoffline-functions.md)
- [目标指示与原生锁定](wiki/game-api/target-locking.md)
- [PatchLoader API](wiki/patchloader/README.md)
- [数据来源与重建](wiki/SOURCES.md)

快速查询：

```powershell
py -3 wiki/tools/query.py is_in_area
py -3 wiki/tools/query.py --kind game capture
py -3 wiki/tools/query.py --exact configure_root
```

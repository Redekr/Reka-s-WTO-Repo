# WOP-PatchLoader API

这些文档由当前仓库的 `source/WOP-PatchLoader/3.0.0-26309` 源码生成：

- [`wop_patch.md`](wop_patch.md)：归档、补丁、状态、合并和安装函数
- [`wop_profile.md`](wop_profile.md)：WOP 版本/profile、归档路径和 ACES 重建函数

## 最小初始化

```python
import sys
from pathlib import Path

sys.path.insert(0, str(loader_dir))
import wop_patch

root = Path(wop_root)
wop_patch.configure_root(root)
wop_patch.setup_vromfs(root)
```

一个 Python 进程只绑定一个 WOP root。详细函数签名见生成页，查询：

```powershell
py -3 wiki/tools/query.py --kind patchloader --tag wop_patch
```

安装前退出游戏；不要把 `sync` 当作安装，除非明确传入 `--install`。

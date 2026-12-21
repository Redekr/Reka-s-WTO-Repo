# WOP-PatchLoader 3.0.0-26309

只用于客户端 **2.63.0.9**、`resourceBuild.schemaVersion=2`。不安装或启动游戏，不提供原生组件或签名处理功能。只使用可信来源的补丁和 WOP 运行时。归档合并与哈希验证不保证客户端会接受修改后的资源。

## 放置与迁移

1. 解压到含 `client`、`tools`、`runtime`、`data/client-build.json` 的 WOP 根目录（不是其 `War Thunder` 子目录）。默认路径：`redekr's fix/WOP-PatchLoader/3.0.0-26309`。请保持目录完整，不要只复制 EXE。
2. 也可以将文件夹放在外部。运行 `WOP-PatchLoader.exe`，用“项目目录”旁的浏览按钮选 WOP 根目录。程序使用该 WOP 自带的 Python。同盘选择相对版本目录保存在 `wop-root.txt`，无需注册表；跨盘只在本次会话有效。切换对象前请使用新的独立加载器目录，以免复用别处的基线。
3. 不复制旧版队列、旧版内置页、旧版基线。每个归档单独选择干净的 2.63.0.9 文件并点“设为基线”。GUI/game 等取 `client/<归档>.vromfs.bin`，ACES 自动指向 `data/client-base/2.63.0.9/aces.vromfs.bin`。
4. 添加 `.woppatch`、勾选并排序，依次校验、检查兼容性、仅生成文件。输出使用默认 `out/`。补丁应与加载器同盘；跨盘请先复制。移动时保持加载器、补丁与 WOP 之间的相对位置；相对位置改变后，重新选择项目和补丁。
5. 确认安装时退出游戏及 Mod 管理器，先备份存档和 Mod。GUI 安装/恢复操作要求以管理员身份重新启动工具；查看与生成不要求。安装前备份保留在 WOP 的 `backups/`。ACES 安装通过 WOP 自带的官方重建工具生成最终归档。多归档安装逐项执行，并非整体事务。需要撤销时可先预览，再用“全部恢复基线”。

## 命令行

在加载器目录运行。外置首次使用请先指定项目（将示例路径改成实际根目录）；跨盘时省略 `--remember`，每次传入 `--project-root`。

```powershell
.\wop_patch.cmd --project-root "..\..\.." profile --remember
.\wop_patch.cmd profile
.\wop_patch.cmd verify --patch "..\我的补丁.woppatch"
.\wop_patch.cmd baseline capture --archive gui --source "..\..\..\client\gui.vromfs.bin"
.\wop_patch.cmd state set --archive gui --patch "..\我的补丁.woppatch"
.\wop_patch.cmd sync --archive gui --dry-run
.\wop_patch.cmd sync --archive gui
.\wop_patch.cmd restore-baselines --dry-run
```

`state set` 保存启用顺序；`sync` 默认仅生成。`sync --install` 才安装。`restore-baselines` 去掉 `--dry-run` 将执行恢复。未选补丁时 `sync` 逐字节复制基线。路径相关错误优先通过浏览按钮重选目录，或显式传参重新保存。`profile` 的历史标识 `wop-095p` 表示资源构建布局，具体版本以 `clientVersion` 为准。

## Python 与构建

`wop_patch.py` 所在目录加入 `sys.path`，导入后调用 `configure_root(root)`、`setup_vromfs(root)`；一个进程绑定一套工具。`state_show(archive)['enabled']` 里的 `path` 相对于 **版本目录的上级** `WOP-PatchLoader`，用 `_resolve_patch_path()` 解析；基线表的 `file` 相对于版本目录，`source` 仅作来源记录。启用/禁用只更新本地队列，安装/恢复后才写入 WOP 状态。补丁沿用 `wop-patch/1`，需按该版本重做成员前像，不可只改版本号。

Windows .NET Framework 4.x 下用 `build_gui.ps1` 构建 GUI 和 Unicode 命令行入口；`WOP-PatchLoader.exe --smoke-gui` 在工具目录生成测试结果。发行内容见 `verification.json`；不包含游戏资源、补丁、备份、配置、Python 运行时。

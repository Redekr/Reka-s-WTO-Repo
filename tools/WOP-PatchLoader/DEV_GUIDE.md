# WOP-PatchLoader 开发与 Agent 规范

版本：**3.0.0-26309**  
目标：WOP 0.9.6 / 客户端 **2.63.0.9**（`resourceBuild.schemaVersion=2`）  
用户说明：[README.md](README.md)  
补丁格式：[PATCH_SPEC.md](PATCH_SPEC.md)  
当前验证记录：[verification.json](verification.json)

## 目标与边界

WOP-PatchLoader 对 VROMFS 归档做**成员级补丁合并**：从基线归档开始，按启用列表应用补丁、校验成员前像和结果、重建归档，并在安装前备份、更新 `client-build.json`。

它不启动游戏，不处理原生组件或签名，不提供运行时挂载。只能使用可信来源的补丁；哈希只能校验完整性，不是数字签名。

本目录是独立仓库中的 PatchLoader；上游 `WOP-project/WOP_Main` 的 `Development/tools` 只有 WOP_Main 资源构建脚本，不包含 PatchLoader 源码或发布包。

## 文件结构

```text
WOP-PatchLoader/
├── wop_patch.py              # 核心库、命令行和归档合并/安装逻辑
├── wop_profile.py            # 2.63.0.9 profile、归档路径和 ACES 官方重建
├── wop_patch.cmd             # 使用 WOP 运行时启动 CLI
├── WOP-CLI.exe               # Unicode 命令行包装器
├── WOP-PatchLoader.exe       # WinForms GUI
├── README.md                 # 放置、CLI、GUI 和发布说明
├── PATCH_SPEC.md             # wop-patch/1 数据格式
├── AGENTS.md                 # 日常操作底线
├── verification.json         # 本发行版的隔离测试记录
├── gui-build-info.json       # GUI 构建元数据
├── build_gui.ps1             # .NET Framework 4.x GUI/CLI 构建脚本
└── source/
    ├── WOP-PatchGUI.cs
    ├── WOP-CLI.cs
    └── WOP-PatchLoader.manifest
```

工具目录是生产目录，也包含用户运行时的状态文件。发布包**不包含**基线、补丁队列、备份、配置或 Python 运行时；这些文件由用户机器生成。

## 核心模型

1. `wop_profile.detect_profile(root)` 识别 WOP 2.63.0.9，并返回 profile（`wop-095p` 表示资源构建布局）。
2. 基线保存在 `baselines/` 和 `baselines.json`；基线是不可变输入，不应静默覆盖。
3. 归档的启用列表保存在 `patches.json`（schema `wop-state/1`）；顺序即应用顺序。
4. `merge_patches()` 从当前归档或基线读取成员，按每个 patch 的 `preimageSHA1` 校验，再根据 `base.mode`（`members`/`archive`）和 manifest 的 `operations` 得到结果成员，重建完整归档。
5. 安装时替换目标归档，更新 `client-build.json` 中对应哈希；失败时使用备份回滚。GUI/CLI 的安装与恢复应要求游戏和 Mod 管理器已退出。
6. `wop_profile` 负责 ACES 的特殊路径和官方资源重建。`client/aces.vromfs.bin` 不是 ACES 补丁的源输入；见 `PATCH_SPEC.md`。

一个 Python 进程只能绑定一个 WOP root；`configure_root()` 会检查版本和布局，`setup_vromfs()` 加载 WOP 根目录自带的 vromfs 工具。

## 补丁与状态

- 补丁 schema 固定为 `wop-patch/1`；当前详细字段、合并规则和限制见 [PATCH_SPEC.md](PATCH_SPEC.md)。
- 补丁只修改 manifest 声明的成员，不携带完整归档；`members` 模式允许不同成员补丁叠加。
- 同一成员按顺序叠加需要后一个补丁的前像等于前一个补丁的结果；不支持任意三方合并。
- 内置补丁可从 `builtin/` 发现，并在普通补丁之后应用；发布包不默认携带旧版 2.0 信息页。
- 启用/禁用只修改本地队列；`sync` 默认只生成，`sync --install` 才安装。`restore-baselines` 不加 `--dry-run` 才恢复。

## 命令行

入口为 `wop_patch.cmd` / `WOP-CLI.exe` / `wop_patch.py`。在加载器目录运行，外置目录先指定项目根：

```powershell
.\wop_patch.cmd --project-root "<WOP-root>" profile --remember
.\wop_patch.cmd profile
.\wop_patch.cmd verify --patch "<patch.woppatch>"
.\wop_patch.cmd baseline capture --archive gui --source "<WOP-root>\client\gui.vromfs.bin"
.\wop_patch.cmd state set --archive gui --patch "<patch.woppatch>"
.\wop_patch.cmd enable --patch "<patch.woppatch>"
.\wop_patch.cmd sync --archive gui --dry-run
.\wop_patch.cmd sync --archive gui --install
.\wop_patch.cmd restore-baselines --dry-run
```

可用子命令包括 `build`、`profile`、`inspect`、`verify`、`readme`、`baseline`、`state`、`enable`、`disable`、`sync`、`restore-baselines`、`adopt` 和 `apply`；参数以 `wop_patch.py --help` 为准。

## 测试与构建

应在隔离副本或 fake root 中测试，不要对真实游戏归档做实验。已有 `verification.json` 覆盖了 profile、GUI smoke、补丁生成/验证、dry-run、sync/install、GUI 恢复、ACES 路径重定向及 mock 重建失败回滚；它明确未覆盖游戏接受性、真实 ACES 官方重建和其他归档的 round-trip。

建议修改后执行：

```powershell
py -m py_compile wop_patch.py wop_profile.py
& "<WOP-root>\runtime\python\python.exe" -B -X utf8 wop_patch.py --help
.\wop_patch.cmd --project-root "<WOP-root>" profile
.\wop_patch.cmd verify --patch "<trusted.woppatch>"
.\wop_patch.cmd sync --archive gui --dry-run
.\WOP-PatchLoader.exe --smoke-gui
```

GUI/CLI 的 Windows 可执行文件使用 Windows .NET Framework 4.x 通过 `build_gui.ps1` 构建；Python 侧使用 WOP 自带运行时（不要假设系统 Python 有 `construct`/`zstandard` 依赖）。发布前根据实际构件更新 `gui-build-info.json`、`verification.json` 和 ZIP 校验值。

## 已知限制

- 当前详细验证集中在 GUI 归档和 ACES 路径/失败回滚；其他归档需要单独的 round-trip 验证。
- VROMFS 成员会被读入内存后重建；超大归档未做流式处理。
- 仅处理成员级 VROMFS，不处理 EXE/DLL、运行时 hook、存档或后端数据库。
- 不实现补丁签名/信任链；不要因为 verify 成功就信任未知来源的补丁。
- 一次 `apply` 针对一个归档；跨归档补丁需分别处理。
- ACES 的实际官方重建依赖 WOP 根目录的 `tools/rebuild_mod_resources.py`，本工具不重新实现该构建器。

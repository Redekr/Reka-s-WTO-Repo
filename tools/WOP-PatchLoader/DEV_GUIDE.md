# WOP-PatchLoader 开发与 Agent 规范

版本：2.1.0  
目标：War Thunder Offline 0.9.5 / 0.9.5+ / 0.9.6（客户端 2.61.0.11）  
用户说明：[README.md](README.md)  
补丁格式：[PATCH_SPEC.md](PATCH_SPEC.md)

---

## 0. 2.1 变更：手动加载顺序

- GUI 补丁列表新增“上移 / 下移”按钮（选中补丁后使用）。
- 同一归档内按列表顺序应用；`requires` 依赖仍需满足，顺序错误时兼容性检查会失败。
- 生成/安装时按列表顺序调用 `state set`，因此顺序会持久化到 `patches.json`，重新打开 GUI 可恢复。
- 不同归档继续按归档分组，各自使用独立基线。

---

## 1. 2.0 新增：0.9.5+ profile

2.0 必须同时支持两种布局：

### WOP 0.9.5（经典）

```text
client/gui.vromfs.bin
client/game.vromfs.bin
client/aces.vromfs.bin
client/char.vromfs.bin
client/lang.vromfs.bin
```

ACES 补丁直接以 `client/aces.vromfs.bin` 为 baseline/target。

### WOP 0.9.5+（资源构建）

`data/client-build.json` 包含（0.9.5+ `schemaVersion=1`，0.9.6 `schemaVersion=2`）：

```json
"resourceBuild": {
  "schemaVersion": 1,
  "clientVersion": "2.61.0.11",
  "baseAcesArchive": "data/client-base/2.61.0.11/aces.vromfs.bin",
  "baseAcesSHA256": "..."
}
```

此时：

- `gui/game/char/lang` 仍直接管理 `client/<archive>.vromfs.bin`；
- **ACES 的受管源文件是**：

```text
data/client-base/<clientVersion>/aces.vromfs.bin
```

不是 `client/aces.vromfs.bin`。

`client/aces.vromfs.bin` 是：

```text
base-aces + Mod/ 叠加层
→ tools/rebuild_mod_resources.py
```

的构建产物。直接改会在下一次重建时被洗掉。

### 2.0 ACES 安装流程

`wop_patch.py install_aces_base_plus()`：

1. 校验 `data/client-build.json` 的 `resourceBuild`；
2. 备份：
   - `data/client-base/.../aces.vromfs.bin`
   - `client/aces.vromfs.bin`
   - `data/client-build.json`
3. 写入新的 base-aces；
4. 更新 `resourceBuild.baseAcesSHA256`；
5. 把 `modsFingerprint` 设置为 `pending`；
6. 检查 `work/mod-runtime/resource-build.lock`；
7. 调用 `tools/rebuild_mod_resources.py`；
8. 校验：
   - `baseAcesSHA256` = 新 base；
   - `acesSHA256` = 实际 `client/aces.vromfs.bin`；
   - `modsFingerprint` 已更新；
9. 校验失败或重建失败：恢复以上三个文件。

### 关键模块

`wop_profile.py`：

- `detect_profile(game_root)` → `wop-095` / `wop-095p`；
- `archive_path()`：ACES 在 0.9.5+ 返回 base-aces；
- `update_manifest_archive()`：
  - ACES 0.9.5+ → 更新 `baseAcesSHA256` + 标记 `modsFingerprint=pending`；
  - 其它归档 → 更新 `guiSHA256/gameSHA256/charSHA256/langSHA256/acesSHA256`；
- `resource_lock_busy()`：用 `msvcrt.locking` 真正试锁，不能只看 lock 文件是否存在；
- `official_rebuild()`：调用游戏运行时和官方重建工具。

---

## 2. 目录结构

```text
WOP-PatchLoader/
├── WOP-PatchLoader.exe
├── wop_patch.py              # VROMFS 补丁核心
├── wop_profile.py            # 0.9.5 / 0.9.5+ profile + ACES 官方重建
├── wop_patch.cmd
├── baselines.json            # 运行时
├── baselines/                # 运行时
├── patches.json              # 运行时
├── backups/                  # 运行时
├── builtin/wop-patch-info.woppatch
├── examples/
├── source/WOP-PatchGUI.cs
├── source/WOP-PatchLoader.manifest
├── build_gui.ps1
├── Fix-GuiManifest.cmd/.ps1
├── README.md
├── DEV_GUIDE.md
├── PATCH_SPEC.md
├── AGENTS.md
├── work.md
└── verification.json
```

发行包不要包含运行时 `baselines/`、`patches.json`、`backups/`。

---

## 3. 核心概念

### Baseline

用户首次安装前捕获的不可变归档；按归档保存：

```text
baselines/<archive>/<sha256>.vromfs.bin
```

ACES 0.9.5+ 的 baseline 必须来自 base-aces，`capture_baseline()` 在源是 `client/aces.vromfs.bin` 时会自动改为 base-aces；显式给其它路径会拒绝。

### State

`patches.json`：

```json
{
  "archives": {
    "gui": {
      "baselineSHA256": "...",
      "enabled": [],
      "lastOutputSHA256": "...",
      "lastAppliedEnabled": [],
      "lastSyncedUTC": "..."
    }
  }
}
```

ACES 0.9.5+ 的 `lastOutputSHA256` 记录的是**最终 client/aces.vromfs.bin**，不是 base-aces 输出；状态页据此判断已应用/待应用。

### Patch

`.woppatch`：

```text
manifest.json
README.md
files/...
```

schema：`wop-patch/1`，成员级 preimage/result；规范见 PATCH_SPEC。

### Builtin

`builtin/*.woppatch` 自动发现；默认启用、不可移除、普通补丁之后应用。

2.0 内置页：

- base：WOP 0.9.5+ 当前 GUI `032b8c34...`；
- target：`93751ff5...`；
- 只适用于 0.9.5+ GUI；
- 旧 0.9.5 使用 1.1.1 发布包。

---

## 4. CLI

```powershell
.\wop_patch.cmd profile
.\wop_patch.cmd inspect --patch x.woppatch
.\wop_patch.cmd verify --patch x.woppatch
.\wop_patch.cmd build --base <base> --target <target> --out x.woppatch --id ... --name ...
.\wop_patch.cmd apply --base <archive> --patch x.woppatch --out <out> [--dry-run] [--install]
.\wop_patch.cmd baseline capture --archive gui --source <archive>
.\wop_patch.cmd baseline status --archive gui
.\wop_patch.cmd state show --archive gui
.\wop_patch.cmd state set --archive gui --patch x.woppatch
.\wop_patch.cmd enable --archive gui --patch x.woppatch
.\wop_patch.cmd disable --archive gui --id ...
.\wop_patch.cmd sync --archive gui --install --game-root <root>
.\wop_patch.cmd adopt --archive gui
```

### 0.9.5+ ACES 基线

```powershell
wop_patch.cmd baseline capture --archive aces `
  --source "data/client-base/2.61.0.11/aces.vromfs.bin"
```

不要使用 `client/aces.vromfs.bin`。

### profile 命令

```powershell
wop_patch.cmd profile
```

输出：

- `kind`：`wop-095` / `wop-095p`；
- `baseAcesPath`；
- `baseAcesSHA256`；
- `baseAcesHashOK`；
- `resourceLockBusy`；
- `archivePaths` / `installedPaths`。

---

## 5. GUI

GUI 2.0：

- 自动 load profile；
- 日志显示 0.9.5 / 0.9.5+；
- “设为基线”对 ACES 0.9.5+ 自动使用 base-aces；
- sync/install 由 Python 分支处理 ACES；
- 内置页保护逻辑保留。

构建：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build_gui.ps1
```

构建后更新 `gui-build-info.json`、`verification.json` 的 EXE 字节/哈希。

限制：GUI 仍使用单一“基准归档”输入框；多归档操作以已捕获 baseline 为准，ACES 由 profile 自动纠正。

基线按归档分别保存，不会只捕获 gui。GUI 在选中补丁时会按其 `archive` 自动切换基准框：gui→client/gui，aces（0.9.5+）→data/client-base/.../aces。没有选中补丁时也可手动浏览对应归档。
GUI 的“基线列表”按钮调用 `baseline list`，显示 archive、sha256、targetKind、members、source 和实际文件路径。

---

## 6. 测试矩阵

| 测试 | 状态/方法 |
|---|---|
| `py_compile wop_patch.py wop_profile.py` | 必须 |
| `profile` on 0.9.5+ | 已测：`wop-095p`，baseAces 638b |
| builtin apply → 9375 | 已测 |
| ACES installer mock | 已测成功/失败回滚 |
| ACES 官方重建 fake root | 已测 `rebuilt:true` |
| ACES full baseline→state→sync→rebuild | 已测 |
| ACES disable→rebuild | 已测 |
| GUI 编译 | 必须 |
| 真实游戏安装 | 需用户明确批准，未执行 |

测试使用 fake root，不写真实 `client/*.vromfs.bin`。

---

## 7. Agent 约束

修改前阅读：

- README.md
- DEV_GUIDE.md
- PATCH_SPEC.md
- AGENTS.md

必须：

1. 记录当前哈希：
   - `client/gui.vromfs.bin`
   - `client/game.vromfs.bin`
   - `client/aces.vromfs.bin`
   - `data/client-base/<版本>/aces.vromfs.bin`
   - `data/client-build.json`
2. 不删除/静默替换：
   - `baselines.json`、`patches.json`、`baselines/`、`backups/`
3. 未经明确批准，不写真实游戏归档；
4. 测试优先 fake root；
5. 修改后：
   - `py_compile`
   - `profile`
   - `verify`
   - fake root apply/sync
   - GUI 编译
   - 更新 `verification.json`
6. 汇报改了什么、测了什么、用户还需什么步骤。

---

## 8. 已知限制

- 2.0 只覆盖 VROMFS/ACES；`data/` 和 `backend/*.py` sidecar 暂未合并；
- ACES 官方重建依赖游戏自带 `tools/rebuild_mod_resources.py` 和 runtime；
- Mod 叠加层若覆盖同一 ACES 成员，最终 client/aces 以官方 rebuild 结果为准；
- 只有 `gui` 和 `aces`（0.9.5+）完整验证；其它归档先 round-trip；
- 当前不提供数字签名/发布者公钥；
- 跨归档不是单一事务。

---

## 9. 当前快照（2026-12-03）

```text
profile       = wop-095p
clientVersion = 2.61.0.11
gui           = 032b8c3440ad2e35ed8914464748247c910f50270a3758c698428d97cd8d1d7f
game          = 858d69352c932b64d5c8d1a4085bb2420ec3c43b6c88b65fd8ea8695f9e8f001
client aces   = 7ace12a49dd62af3ee9cebb730dbefe16b5d89b9c9cdcde747bd6b308716fa43
base aces     = 638bb1edd124f7c2dbb9d32f4c353936c55ec976768be4d0bb6bdef2fc04c097
builtin 2.0   = base 032b..., target 93751ff5...
```

注意：真实游戏没有被 2.0 安装测试修改；上述是当前只读快照。

---

## 10. 文件参考

- [README.md](README.md)：用户说明
- [PATCH_SPEC.md](PATCH_SPEC.md)：补丁格式
- [AGENTS.md](AGENTS.md)：Agent 速查
- [verification.json](verification.json)：测试记录
- `wop_patch.py`：VROMFS 核心
- `wop_profile.py`：0.9.5/0.9.5+ profile + ACES

---

## 11. 参考资料

2.0 的 0.9.5+ 适配思路参考了公开资料（仅参考架构与排坑结论，没有复制第三方源码）：

- TinMinL / wop-mods：`WOP 0.9.5 升级 0.9.5+（WtSynth）完整指南与常见 Bug 排雷手册`
  - `https://github.com/TinMinL/wop-mods/blob/main/docs/guides/WOP-0.9.5-升级0.9.5plus指南与常见Bug排雷手册.md`
- TinMinL / wop-mods：`WOP 模组管理器架构互鉴与排坑参考（ModCompat 与统一工坊实践）`
  - base-aces 防洗白、resource-build.lock 真锁探针、纯内存 VROMFS 重打包、平台防火墙
  - `https://github.com/TinMinL/wop-mods/blob/main/docs/guides/WOP模组管理器架构互鉴与排坑参考-ModCompat与统一工坊实践.md`
- TinMinL / wop-mods：`脚本模组跨版本与工具调用指南`
  - `https://github.com/TinMinL/wop-mods/blob/main/docs/guides/脚本模组跨版本与工具调用指南.md`

2.0 的 ACES 安装流程仍以本机游戏自带的 `data/client-build.json`、`data/client-base/`、`tools/rebuild_mod_resources.py` 为最终事实来源；第三方资料只用于确定边界和验证方向。

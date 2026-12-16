# WOP PatchLoader 2.1

**War Thunder Offline 0.9.5 / 0.9.5+ / 0.9.6 的 VROMFS 补丁管理器。**

2.1 新增：**手动调整补丁加载顺序**。在补丁列表选中补丁后，用“上移 / 下移”调整顺序；同一归档内越靠上越先应用。顺序会在生成/安装时写入 WOP 状态，重新打开 GUI 后保留。

2.0 的核心变化：自动识别 **WOP 0.9.5+ 资源构建布局**，正确处理 `base-aces` 与官方 ACES 重建，不再把 ACES 补丁直接写进会被洗掉的 `client/aces.vromfs.bin`。

---

## 2.1 加载顺序

WOP 按 GUI 补丁列表中的勾选顺序处理同一归档的补丁。存在依赖的补丁要手动排好：

- 例如：步兵 GUI 补丁必须排在依赖它的核战 GUI 合集之前；
- 选中补丁后点“上移”或“下移”，顺序会立即反映到列表；
- “检查兼容性”“仅生成文件”“生成并安装”都使用当前列表顺序；
- 成功生成/安装后，顺序会写入 WOP `patches.json`，下次打开 GUI 按该顺序恢复。

不同归档（GUI / ACES / game）仍然按归档分组、各自使用自己的基线；列表顺序只在同一归档组内有意义。

---

## 2.0 支持什么

| 能力 | WOP 0.9.5 | WOP 0.9.5+ / 0.9.6 |
|---|---|---|
| GUI 补丁 | ✅ | ✅ |
| game / char / lang 补丁 | ✅ | ✅ |
| ACES 补丁 | 直接安装 client/aces | ✅ 写 base-aces + 官方重建 |
| 基线/状态/回滚 | ✅ | ✅ |
| 动态补丁信息页 | 需旧版内置页 | ✅ 内置页 2.0 |
| data / backend sidecar | ❌ 本版不包含 | ❌ 本版不包含 |

当前完整验证范围：`gui`、`aces`（WOP 0.9.5+），以及 profile 检测、baseline、state、官方重建链路。

---

## 0.9.5+ 和 0.9.5 的区别

WOP 0.9.5+ 中：

```text
client/aces.vromfs.bin
```

不是可直接长期修改的归档，而是由：

```text
data/client-base/<clientVersion>/aces.vromfs.bin
+ Mod/ 叠加层
→ tools/rebuild_mod_resources.py
```

生成出来的构建产物。

如果直接把补丁写进 `client/aces.vromfs.bin`，下一次资源重建会把它洗回原样。

2.0 的处理方式：

1. 读取 `data/client-build.json` 的 `resourceBuild`；
2. ACES 补丁从 `data/client-base/<版本>/aces.vromfs.bin` 重建；
3. 写入新的 base-aces；
4. 更新 `resourceBuild.baseAcesSHA256`；
5. 将 `modsFingerprint` 置为待重建；
6. 调用游戏自带 `tools/rebuild_mod_resources.py`；
7. 校验最终的 `client/aces.vromfs.bin` 和 `client-build.json`。

上述任何一步失败，都会恢复 base-aces、client/aces 和 client-build.json。

---

## 快速开始

### 1. 放置

```text
WarThunderOffline\redekr's fix\WOP-PatchLoader
```

需要同目录下的：

```text
WOP-PatchLoader.exe
wop_patch.py
wop_profile.py
builtin\
source\
```

不要只复制 EXE。

### 2. 关闭游戏和 Mod 管理器

官方 ACES 重建期间不能有游戏进程占用资源文件。

### 3. 右键以管理员身份运行

```text
WOP-PatchLoader.exe
```

### 4. 确认项目目录

选择包含以下目录的游戏根目录：

```text
client\
data\
backend\
tools\
runtime\
Mod\
```

GUI 会自动检测：

- `WOP 0.9.5` 传统布局；
- `WOP 0.9.5+` 资源构建布局；
- ACES 受管路径。

### 5. 设置基线

每个归档第一次使用前：

- GUI 归档：基准选 `client/gui.vromfs.bin`；
- ACES（0.9.5+）：基准自动使用 `data/client-base/<版本>/aces.vromfs.bin`；
- 其它归档：选对应 `client/<archive>.vromfs.bin`。

点“设为基线”。

> 基线不是“全局只有一个 gui 文件”：每个归档分别保存——gui、game、aces、char、lang 都有各自的基线。
> GUI 只有一个“基准归档”输入框；选中某个补丁时会自动切到该补丁对应的归档。0.9.5+ 的 aces 会自动切到 `data/client-base/<版本>/aces.vromfs.bin`。
> 点“基线列表”可以查看当前已经捕获了哪些归档、每个归档的 SHA256、来源文件和 `targetKind`。

> 0.9.5+ 的 ACES 不要用 `client/aces.vromfs.bin` 当基准；它已经混入 Mod 重建结果。

### 6. 安装

```text
勾选补丁
→ 校验补丁包
→ 检查兼容性
→ 生成并安装到游戏
```

安装前必须关闭游戏；建议先备份 `Save/` 和 `Mod/`。

### 7. 补丁信息页

2.0 内置页适用于 WOP 0.9.5+：

```text
设置 → 离线版 → 补丁信息
```

页面数据由加载器写入：

```text
data/patchloader-status.json
```

支持“刷新”，不需要为了更新信息而重建 VROMFS。

---

## 升级到 2.0

从 1.1.x 升级时：

1. 备份当前 `patches.json`、`baselines.json`、`baselines/`；
2. 2.0 第一次运行会使用新的 profile 逻辑；
3. 0.9.5+ 的旧基线和 state 可能指向已迁移的 0.9.5 路径，建议重新捕获：
   - GUI：`client/gui.vromfs.bin`
   - game：`client/game.vromfs.bin`
   - ACES：`data/client-base/<版本>/aces.vromfs.bin`
4. 再重新勾选/安装补丁。

旧的启用列表不会自动迁移到新基线。

---

## 常见问题

### 页面打不开

检查：

```text
data/patchloader-status.json
```

不存在时会回退到归档内快照；页面仍应可打开。

### ACES 安装失败

检查：

- 游戏和 `aces.exe` 是否完全退出；
- `client\win64\aces.exe` 是否被占用；
- `work\mod-runtime\resource-build.lock` 是否被占用；
- `tools\rebuild_mod_resources.py` 是否存在；
- 日志中官方重建的 Python 错误。

### 安装后 ACES 又变回旧内容

说明补丁直接写了 `client/aces.vromfs.bin`，或者没有更新 `resourceBuild.baseAcesSHA256`。使用 2.0 的 ACES 流程，不要手动替换 client/aces。

### 0.9.5 旧版怎么办

0.9.5 传统布局仍可使用本代码；内置页 2.0 的 base 是 0.9.5+ GUI，不适用于旧 GUI 基线。旧 0.9.5 建议继续使用 1.1.1 发布包。

---

## 文件

```text
WOP-PatchLoader/
├── WOP-PatchLoader.exe
├── wop_patch.py
├── wop_profile.py
├── builtin/wop-patch-info.woppatch
├── source/
├── README.md
├── DEV_GUIDE.md
├── PATCH_SPEC.md
├── AGENTS.md
├── verification.json
└── ...
```

- 开发/Agent 文档：[DEV_GUIDE.md](DEV_GUIDE.md)
- 补丁格式：[PATCH_SPEC.md](PATCH_SPEC.md)
- Agent 约束：[AGENTS.md](AGENTS.md)

作者：Reka（207791773@qq.com）

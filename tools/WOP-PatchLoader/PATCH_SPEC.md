# WOP Patch 文件规范（wop-patch/1）

本文定义 `WOP-PatchLoader` 使用的补丁包格式。目标不是运行时 hook，而是把多个独立补丁**在构建阶段**合并成一个完整 VROMFS 归档，再一次性替换。

## 1. 设计目标

- 补丁只声明**成员级变更**，不绑定整个归档哈希；
- 能在已经安装 A 补丁的归档上应用 B 补丁，只要目标成员的 preimage 仍匹配；
- 改不同成员的补丁可以自动共存；
- 改同一成员的补丁只有在后一个补丁的 `preimageSHA1` 精确等于前一个补丁结果时才允许叠加，否则报冲突；
- 同一成员的叠加按启用列表顺序执行，每个补丁的 result 在应用后立即校验；
- 重建时保留 base 的版本号、压缩方式、trailer 和所有未修改成员；
- 所有变更可校验、可审计、可备份/回滚。

## 2. 补丁包容器

扩展名建议 `.woppatch`，实际是一个 ZIP：

```
mypatch.woppatch
├── manifest.json
├── README.md              # 可选：UTF-8 说明
└── files/
    └── scripts/controls/controlsutils.nut
    └── scripts/offline/profile.nut
```

- `manifest.json` 必须是 UTF-8 JSON；
- `files/` 下的路径与 VROMFS 成员路径完全一致；
- ZIP 中不允许 `..`、绝对路径、反斜杠或大小写非小写的成员路径；
- payload 路径固定以 `files/` 开头；
- 可选的 `README.md` 是文档，不是 VROMFS 成员，允许大写；
- 未在 manifest 引用的文件会被忽略（建议不要放）。

## 3. manifest.json

```json
{
  "schema": "wop-patch/1",
  "id": "wop095-ui-fix",
  "name": "WOP-095-UI-fix controller + RP",
  "version": "0.2.0",
  "description": "Phantom controller popup + module excess RP display",
  "readme": "README.md",
  "clientVersion": "2.61.0.11",
  "archive": "gui",
  "base": {
    "mode": "members",
    "archiveSHA256": ["152b24ee22e69ab58f8c3c2aa63d1122ae70d51fe6f1ca3c5e7dccaf134ea730"],
    "members": {
      "scripts/controls/controlsutils.nut": "de343ed9f227b23224931c90d9415b0f39789311",
      "scripts/offline/profile.nut": "6194754665a6235d1658e3edec1bcf060c7999f3"
    }
  },
  "operations": [
    {
      "op": "replace",
      "path": "scripts/controls/controlsutils.nut",
      "payload": "files/scripts/controls/controlsutils.nut",
      "sha256": "31739320a2023dd4ac43666e80bb2a7d6c46780b284ec0e2ec0e40701be6013f",
      "sha1": "9ac415f20932b562955cf8649cbf8e4c989fcdc2",
      "preimageSHA1": "de343ed9f227b23224931c90d9415b0f39789311"
    }
  ],
  "conflicts": {"ids": [], "members": []},
  "requires": [],
  "result": {
    "changed": ["scripts/controls/controlsutils.nut"],
    "members": {"scripts/controls/controlsutils.nut": "9ac415f20932b562955cf8649cbf8e4c989fcdc2"},
    "archiveSHA256": "2021746405472bad5f9b5575d9851cd02645192f88f04f58f88bb0bc6152eb00"
  },
  "createdUTC": "2026-11-21T17:48:55Z",
  "tool": {"name": "wop_patch", "version": "1.0.0"}
}
```

### 3.1 顶层字段

| 字段 | 必填 | 含义 |
|---|---|---|
| `schema` | 是 | 固定 `wop-patch/1` |
| `id` | 是 | 全局唯一补丁 id，建议小写短横线 |
| `name` | 是 | 显示名 |
| `version` | 是 | 补丁版本 |
| `clientVersion` | 是 | 目标客户端版本，如 `2.61.0.11`；不匹配拒绝应用 |
| `archive` | 是 | 目标归档名：`gui`、`char`、`game`、`aces` |
| `description` | 否 | 短说明 |
| `readme` | 否 | 包内 UTF-8 说明文件路径，构建当前固定为 `README.md`，最大 256 KiB |
| `builtin` | 否 | 是否为加载器内置补丁；内置补丁默认启用且不可从 GUI 移除 |
| `defaultEnabled` | 否 | 内置补丁首次出现时是否默认启用 |
| `removable` | 否 | 是否允许从 GUI/状态中移除；内置补丁应为 false |
| `base` | 是 | 兼容性/前像声明 |
| `operations` | 是 | 成员级操作列表 |
| `conflicts` | 否 | 显式冲突声明 |
| `requires` | 否 | 依赖补丁 id |
| `result` | 是 | 预期结果，用于应用后校验 |
| `createdUTC` | 否 | 构建时间 |
| `tool` | 否 | 生成工具版本 |

### 3.2 base

`base.mode` 有两种：

- `"members"`（默认，推荐）：不要求整个归档哈希完全一致，只要求每个 operation 的 `preimageSHA1` 匹配。这样 B 可以应用在 A 修改了**其他成员**的归档上。
- `"archive"`（严格）：要求 base 归档 SHA256 在 `base.archiveSHA256` 列表中，适合需要锁定完整基线的补丁。

`base.members` 记录被修改成员的前像 SHA1，便于审计；应用时以每个 operation 的 `preimageSHA1` 为准。

这里的 base **不是“官方发布原版”的同义词**，而是补丁构建/前像所针对的归档状态：它可以是官方原版，也可以是已经安装其他补丁、但目标成员尚未被改动的归档。`members` 模式只要求这些目标成员的前像匹配。

### 3.3 operations

支持三种：

```json
{"op": "replace", "path": "...", "payload": "files/...", "sha256": "...", "sha1": "...", "preimageSHA1": "..."}
{"op": "add",     "path": "...", "payload": "files/...", "sha256": "...", "sha1": "...", "preimageSHA1": null}
{"op": "delete",  "path": "...", "preimageSHA1": "..."}
```

- `path`：VROMFS 成员路径，必须小写、相对、正斜杠；
- `payload`：ZIP 内路径，固定 `files/<path>`；
- `sha256`：payload 内容 SHA256；
- `sha1`：payload 对应 VROMFS 成员 SHA1（与容器 digests 一致）；
- `preimageSHA1`：应用前该成员必须具有的 SHA1；`add` 必须不存在；`delete` 必须匹配。

`result.members` 记录应用后应有 SHA1；`result.changed` 是变化成员列表；`result.archiveSHA256` 是构建时 target 归档哈希，仅作参考（应用到不同基线时结果归档哈希会不同）。

### 3.4 readme

`readme` 是可选字段，指向补丁包内的说明文件：

- 路径不能是绝对路径、不能包含 `..`/反斜杠；
- 当前 `build --readme <file>` 固定把内容写成包内 `README.md`；
- 最大 256 KiB，必须是 UTF-8 文本（允许 BOM）；
- 它不参与 VROMFS 应用，`apply`/`sync` 不会把它写入归档；
- `verify` 会检查 manifest 指向的文件确实存在且能解码；
- `readme --patch <file>` 输出原文；GUI 的“查看说明”读取同一字段。

如果 `readme` 缺失或不是 UTF-8，补丁仍可能有有效 operations，但 `verify` 会报错，避免发布坏文档包。

## 4. 合并/冲突规则

应用一个或多个补丁时：

1. 校验 schema、客户端版本、目标归档名；
2. 校验每个补丁的 `requires` 都在本次应用集合中；
3. 校验显式 `conflicts.ids`；
4. 对每个 operation：
   - 当前成员哈希等于结果哈希：视为已应用，跳过；
   - 否则必须匹配 `preimageSHA1`，否则报 preimage 冲突；
   - 同一成员被两个补丁修改时，后一个补丁的 preimage 必须等于前一个补丁的结果；否则报冲突；
   - `add` 目标已存在：报冲突；
   - `delete` 前像不匹配：报冲突；
5. 全部通过后，在内存成员表上应用操作；
6. 按 base 的版本/压缩方式/trailer 重建完整 VROMFS；
7. 校验 `result.members` 和容器结构；
8. 可选安装：备份当前归档与 `client-build.json`，替换归档，更新对应 SHA256，失败回滚。

`--dry-run` 会在第 7 步之后停止：只校验 base、preimage、依赖和冲突，不打包、不写文件、不安装。

补充：

- `conflicts.members` 声明该补丁与其他补丁互斥的成员路径；如果同一批应用中另一个补丁也修改该路径，加载器直接报冲突。
- `requires` 当前要求依赖补丁出现在同一次 `apply` 的补丁列表中；加载器不维护持久化的“已安装补丁 id”数据库，是否已应用由成员结果哈希判断。

### 为什么 A+B 可以自动合并

A 修改 `settings.nut`，B 修改 `controlsutils.nut` 和 `profile.nut`：

- B 的 `base.mode = members`；
- B 的两个 `preimageSHA1` 在 A 归档中仍不变；
- 应用 B 时只替换这两个成员，A 的 `settings.nut` 原样保留；
- 因此 A+B 自动成立。

如果 A 也修改了 `controlsutils.nut`，B 的 preimage 不再匹配，加载器会拒绝。此时需要：
- A 的作者提供成员级 patch；
- 或基于 A 的成员内容做三方合并，生成新的 B 补丁；
- 不能靠“后装覆盖”实现。

> 从整包归档生成 `.woppatch` 时，`base` 必须是目标补丁的**真实构建基线**。如果拿当前已合并归档作为 base 去 diff 另一个整包，补丁会包含“把其他补丁改回去”的反向操作，应用后会丢失已有补丁。

## 5. 归档重建细节

- 版本：沿用 base 的 `BinFile.version`，不写死；
- 压缩：沿用 base 的 `compressed` 标志；
- 校验：沿用 base 的 `checked` 标志；
- trailer：沿用 base 最后 256 字节；
- 成员顺序：由 `VromfsFile.pack_into` 重新生成并校验；
- 清单元数据：`manifest.json` 之外的文件不参与；
- `gui` 归档会额外执行免费声明完整性校验（项目策略）。

## 6. 安全模型

- 补丁包含可执行的 Quirrel 脚本，**只能应用可信来源的补丁**；
- manifest 的 SHA256/SHA1 防止传输损坏，但**不是数字签名**；
- 建议后续增加 `signatures` 字段（Ed25519/OpenPGP），加载器在应用前验签；
- 加载器拒绝路径穿越、绝对路径、大小写异常和重复成员；
- `README.md` 只作为文本展示，不执行；其中的链接/命令仍需用户自行判断；
- `--install` 前检查目标归档是否被占用/最近日志，默认拒绝在游戏运行时安装；
- 失败时保留完整备份目录。

## 7. 版本与兼容

- `schema` 变更才需要升级加载器；新增可选字段应保持向后兼容；
- `clientVersion` 必须精确匹配；跨版本需要重建补丁；
- 补丁只保证 `archive` 类型正确；不同版本同名成员内容不同，preimage 会自然阻断。

## 8. 限制

- 只处理本框架能解包/重建的 VROMFS 容器；当前完整验证的是 `gui`，`char`/`game`/`aces` 等需按归档单独 round-trip 验证；
- 只处理 VROMFS 成员，不处理 exe/dll、运行时 hook、`config.blk`、存档或后端数据库；
- 有签名/反作弊校验的归档，加载器不负责重新签名；必须已有对应校验绕过；
- 不支持任意三方合并；同一成员只支持“后一个补丁基于前一个补丁结果”的顺序叠加，前像不匹配时人工重建；
- 一次 `apply` 只处理一个归档；跨归档补丁需要分别应用或扩展 bundle 规范；
- 当前实现把成员读入内存；超大归档需要流式重建；
- 大写成员名、重复成员、未知压缩/加密容器会被拒绝或无法处理；
- 不提供运行时挂载；游戏始终只读取一个最终归档；
- 未实现签名/信任链（当前依赖哈希和来源审查）；
- `--install` 使用覆盖复制；极端 ACL 环境仍需管理员权限。

## 9. 参考实现

`wop_patch.py` 实现了：

- `build`：从 base/target 归档生成 `.woppatch`，可用 `--readme <file>` 嵌入说明；
- `inspect` / `verify`：查看/校验补丁（verify 输出含 `description`/`readme`）；
- `readme`：输出包内 UTF-8 说明原文；
- `apply`：应用一个或多个补丁，重建归档；
- `--install`：备份、安装、更新 `client-build.json`；
- `--work-tree`：使用已解包目录树作为打包工作区（调试/受限环境）。

## 10. 本机基线

补丁包本身不携带目标机器的完整基线，只携带被修改成员的前像。加载器在机器本地维护可选的不可变基线：

```text
WOP-PatchLoader/
├── baselines.json
└── baselines/
    └── gui/
        └── <sha256>.vromfs.bin
```

- 首次使用前可把当前 `client/<archive>.vromfs.bin` 捕获为基线；
- 基线按归档独立保存，可以是官方原版，也可以是已经装过其他模组的归档；
- 捕获后按 SHA256 校验，不允许静默覆盖；
- `apply` 省略 `--base` 时优先使用该归档的基线，否则退回当前归档并警告；
- 如果当前归档已经包含想以后卸载的补丁，应改用安装前备份作为基线，而不是捕获当前归档。

## 11. 补丁栈

`patches.json` 记录每个归档的启用列表：

```json
{
  "schema": "wop-state/1",
  "archives": {
    "gui": {
      "baselineSHA256": "152b...",
      "enabled": [
        {
          "id": "A",
          "name": "A patch",
          "version": "1.0.0",
          "path": "D:/patches/A.woppatch",
          "sha256": "...",
          "archive": "gui"
        }
      ],
      "lastOutputSHA256": "...",
      "lastSyncedUTC": "..."
    }
  }
}
```

- `enable` / `disable` 修改启用列表，不立即重建；
- `sync` 从该归档基线开始，按列表顺序应用补丁，生成完整归档；
- 启用列表为空时，`sync` 直接把基线归档恢复为输出；
- `sync --install` 备份并安装，更新 `client-build.json`；
- `sync --dry-run` 只校验，不写状态/输出；
- 同一归档的启用列表顺序就是应用顺序；同一成员可按顺序叠加，后一个补丁必须以前一个补丁的结果为 preimage；
- 不同归档分别有独立的基线和启用列表，一次 `sync` 只处理一个归档。

## 12. 内置补丁与信息页

加载器可从 `builtin/` 目录发现内置补丁：

```text
builtin/
└── wop-patch-info.woppatch
```

manifest 字段：

```json
{
  "builtin": true,
  "defaultEnabled": true,
  "removable": false
}
```

规则：

- 首次发现且没有禁用记录时默认启用；
- 内置补丁在普通补丁之后应用，适合基于普通补丁产物（如 GUI B）做页面扩展；
- 不进入普通可移除补丁列表；GUI 固定显示，只能禁用；
- `patches.json` 使用 `builtinDisabled` 数组记录已禁用的内置补丁；
- 禁用后下次 `sync` 不再把该补丁加入结果，信息页随之移除；
- 重新启用只能通过外部 PatchLoader；
- 内置补丁文件缺失或哈希变化时加载器应报错，不能静默忽略。

内置信息页本身由 `wop-patch-info.woppatch` 提供：

- 修改 `scripts/options/optionslist.nut` 添加“补丁信息”页；
- 修改 `scripts/offline/optionswindow.nut` 处理 `patches` 页面；
- 新增 `scripts/offline/patchlist.nut`、`gui/offline/patchlist.tpl`；
- 优先读取加载器动态生成的 `data/patchloader-status.json`；该文件在启用/禁用/同步后更新，页面打开或点“刷新”时重新读取；
- 动态状态文件缺失或损坏时回退到 `sync` 生成的 `scripts/offline/installed_patches.nut`。

`sync` 生成元数据并作为保留成员注入重建归档；元数据只读，不参与游戏内 VROMFS 重建。`installed_patches.nut` 由加载器覆盖，不应由普通补丁修改。
### 动态状态文件

加载器在启用/禁用/同步后写入：

```text
data/patchloader-status.json
```

结构：

```json
{
  "schema": "wop-patchloader-status/1",
  "generatedUTC": "2026-11-25T11:00:00+00:00",
  "tool": {"name": "wop_patch", "version": "1.0.0"},
  "archives": {
    "gui": {
      "enabled": [
        {
          "id": "wop095-ui-fix",
          "name": "WOP-095-UI-fix controller + RP",
          "version": "0.2.0",
          "file": "wop095-ui-fix.woppatch",
          "sha256": "...",
          "archive": "gui",
          "builtin": false,
          "description": "..."
        }
      ],
      "lastOutputSHA256": "...",
      "currentArchiveSHA256": "...",
      "lastSyncedUTC": "...",
      "applied": true
    }
  }
}
```

规则：

- `applied=true` 仅在当前归档哈希等于 `lastOutputSHA256`，且当前启用列表等于 `lastAppliedEnabled` 时成立；
- 列表变化但未同步时，页面显示“已启用，待应用”；
- 信息页优先读取该文件；文件缺失或损坏时回退到 `installed_patches.nut`；
- 文件位于 `data/`，不参与 VROMFS 重建，不需要为了更新页面重建归档。
## 13. WOP 0.9.5+ 的 ACES 目标

补丁 manifest 仍然使用 `archive = "aces"`，但应用目标随 profile 变化：

- WOP 0.9.5：`client/aces.vromfs.bin`；
- WOP 0.9.5+：`data/client-base/<clientVersion>/aces.vromfs.bin`。

0.9.5+ 安装流程：

1. 从 base-aces 应用补丁；
2. 写入新的 base-aces；
3. 更新 `client-build.json.resourceBuild.baseAcesSHA256`；
4. 设置 `modsFingerprint = "pending"`；
5. 调用官方 `tools/rebuild_mod_resources.py`；
6. 校验 `client/aces.vromfs.bin` 和 `client-build.json`。

因此：

- 构建 ACES 补丁时，base/target 必须是 base-aces；
- 不能使用已经包含 Mod 重建结果的 `client/aces.vromfs.bin`；
- 补丁的 result 校验仍然按成员 SHA1 执行；
- 官方重建失败必须整包回滚。

## 14. 2.0 内置页

内置页 2.0 基于 WOP 0.9.5+ 当前 GUI：

```text
base   = 032b8c3440ad2e35ed8914464748247c910f50270a3758c698428d97cd8d1d7f
target = 93751ff5850e31944413acbdd6b148601103b505b9465c4df78c2e1842a8958e
```

页面读取 `data/patchloader-status.json`，将其作为动态状态源；旧 0.9.5 GUI 请使用 1.1.1 内置页。
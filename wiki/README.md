# WOP Function Wiki

本分支是独立的 **WOP 函数查询分支**，用于让 agent 在不猜签名的情况下查阅 WOP 游戏脚本、daScript 重载和 WOP-PatchLoader API。它不包含游戏归档、补丁二进制或运行配置，也不修改主分支的工具发布内容。

## 先查什么

优先使用机器索引：

```powershell
py -3 wiki/tools/query.py is_in_area
py -3 wiki/tools/query.py --kind game --tag capture
py -3 wiki/tools/query.py --kind patchloader --tag wop_patch
py -3 wiki/tools/query.py --exact configure_root
py -3 wiki/tools/query.py --json wtoffline_ec_capture_control
```

没有索引时直接搜索 `wiki/` 也能工作；`wiki/index.json` 是统一数据源。

## 目录

| 路径 | 内容 |
|---|---|
| [`index.json`](index.json) | 所有函数条目的机器可读索引（签名、来源、行号、标签、坑点） |
| [`game-api/wtoffline-functions.md`](game-api/wtoffline-functions.md) | 从当前 WOP `game.vromfs.bin` 提取的 `wtoffline_*` 函数签名 |
| [`game-api/is_in_area.md`](game-api/is_in_area.md) | 原生 `is_in_area` 重载与当前构建的正确调用 |
| [`game-api/hud-markers.md`](game-api/hud-markers.md) | HUD 昵称/机型标记的模式与单位类型差异 |
| [`game-api/target-locking.md`](game-api/target-locking.md) | 目标 HUD 指示、原生目标选择与 `unitSetProperties` / mission action / 地图 API 的实测记录 |
| [`patchloader/wop_patch.md`](patchloader/wop_patch.md) | `wop_patch.py` 公开/私有函数 API |
| [`patchloader/wop_profile.md`](patchloader/wop_profile.md) | `wop_profile.py` 函数 API |
| [`PITFALLS.md`](PITFALLS.md) | 已确认的调用、重载、版本和补丁坑点 |
| [`SOURCES.md`](SOURCES.md) | 数据来源、版本和重新生成命令 |
| [`CLOG.md`](CLOG.md) | `.clog` 解密与错误定位工具 |

## 给 agent 的规则

1. **先查索引，再写代码。** 不要根据函数名猜参数类型或重载。
2. 需要调用原生或 WOP 函数时，先用 `query.py` 查签名，再读对应的来源位置。
3. 本 wiki 的函数和行号对版本敏感；如果 WOP game 归档变了，重新运行 `extract_game_functions.py` 和 `build_index.py`。
4. 修改 WOP 代码后，如果遇到 daScript 编译错误，先查游戏 `.clog` 中的 `failed to compile` 和 `error[...]`，不要先怀疑游戏逻辑。
5. 不要在这个分支提交游戏 `.vromfs.bin`、`.woppatch`、存档、日志、基线或本机绝对路径。

## 最近一次已确认的坑

`is_in_area` 在当前 0.9.6 / 2.63.0.9 构建中只支持：

```text
is_in_area(areaId: int, point: float2) -> bool
```

不要使用 `is_in_area(evt.areaId, player.pos)`（`float3`），也不要使用 `is_in_area(footprint, area)`（`float3, string`）。EC 捕获脚本使用：

```text
let footprint = player.pos.xz
if !is_in_area(evt.areaId, footprint)
```

完整历史见 [`game-api/is_in_area.md`](game-api/is_in_area.md) 和 [`PITFALLS.md`](PITFALLS.md)。

另有一个相关但独立的坑：`unitSetIndication` 只画 HUD 标记，不保证目标能被原生 Lock Target 选中；还需要 `unitSetProperties` 的目标属性（测试中为 `forceVisibleOnMap` + `forceLockTarget`）。同组 clone 重叠时还会标记到错误成员。详见 [`game-api/target-locking.md`](game-api/target-locking.md) 和 `PITFALLS.md` 第 10–12 节。

## 数据快照

- 游戏版本：WOP 0.9.6 / client 2.63.0.9
- WOP game 归档来源：`client/game.vromfs.bin`（0.3.2 game 补丁快照）
- WOP-PatchLoader：`3.0.0-26309`
- 当前索引：141 个 `wtoffline_*` 游戏函数、84 个 PatchLoader 函数、10 个手工维护的原生条目（共 235 条）。

重新生成方式见 [`SOURCES.md`](SOURCES.md)。

# WOP 已知坑点

本页只记录已经通过源码、编译器或实机日志确认的坑。查不到的内容先按 `wiki/SOURCES.md` 重新提取，不要凭印象补签名。

## 1. `is_in_area` 只接受 `(int, float2)`

当前 WOP 0.9.6 / 2.63.0.9 的构建中，编译器可用的重载是：

```text
Mission::is_in_area(arg0: int const, arg1: float2 const&) -> bool
```

`player.pos` 是 `float3`。正确做法是先用 `.xz` 取出水平坐标：

```das
let footprint = player.pos.xz
if !is_in_area(evt.areaId, footprint)
  return
```

错误写法：

```das
is_in_area(evt.areaId, player.pos)   // 传入 float3；0.3.0 日志中的 no matching (int&, float3&)
is_in_area(footprint, area)          // 传入 float3, string；0.3.1 日志中的 no matching (float3&, string&)
```

这个问题曾导致 `game/es/unit_spawn_and_route.das` 编译失败，进而让普通街机/海战开局无法生成玩家。修复记录见 [`game-api/is_in_area.md`](game-api/is_in_area.md)。

## 2. 先查 `def` 签名，不要查调用片段

`wtoffline_*` 函数大多是 daScript 事件处理函数。参数中的 `evt`、`act`、`var` 引用和 `float3`/`float2` 类型会直接影响编译。先运行：

```powershell
py -3 wiki/tools/query.py --exact wtoffline_ec_capture_control_es
```

或直接读 [`game-api/wtoffline-functions.md`](game-api/wtoffline-functions.md)。如果 wiki 和当前 game 归档的行号不一致，以本地 game 归档为准并重新生成。

## 3. WOP 函数有版本和补丁依赖

`wtoffline_*` 定义来自当前 game 归档，函数可能依赖某个控制器补丁或 EC game 补丁。不要把 wiki 中的签名直接复制到旧版本，也不要把不同版本的 `.das` 混用。先确认：

- game 补丁版本（如 EC game 补丁）
- `client/game.vromfs.bin` 的 SHA256 或当前安装状态
- 是否经过控制器/EC 补丁修改

## 4. 修改 daScript 后必须看 `.clog`

遇到“开局无法生成”“没有 HUD”“AI 不出现”，先查最新 `client/.game_logs/*.clog` 中的：

```text
failed to compile <game/...>
error[...]
```

`.clog` 是 XOR 加密文件；本机 WOP 工作区可使用 `clog-decrypter-reference.py` 的密钥解密。不要只看游戏是否崩溃。最近的 `is_in_area` 错误就是脚本编译失败，不是匹配或战斗逻辑错误。

可直接使用 [`wiki/tools/decode_clog.py`](tools/decode_clog.py)：

```powershell
py -3 wiki/tools/decode_clog.py --latest "client/.game_logs" --grep "failed to compile" --grep "error["
```

## 5. PatchLoader：一个进程绑定一个 root

`wop_patch.configure_root(root)` 会检查 WOP 版本并把整个进程绑定到一个 WOP root。调用顺序：

```python
import sys
from pathlib import Path
sys.path.insert(0, str(loader))
import wop_patch
wop_patch.configure_root(Path(wop_root))
wop_patch.setup_vromfs(Path(wop_root))
```

- 0.9.6 root 如果实际是 2.61.0.11，会被 `wop_profile` 拒绝；wiki 目标版本是 2.63.0.9。
- 不要在一个进程中切换多个 WOP root 再复用缓存。
- PatchLoader 的版本目录、补丁目录和 root 相对位置会影响路径解析。

## 6. PatchLoader：补丁路径和基线

`state_show()` 返回的 `path` 是相对于版本目录上级 `WOP-PatchLoader` 的路径，应该交给 `_resolve_patch_path()` 或使用加载器内部接口，不要直接当当前工作目录的相对路径。补丁前像必须来自同一版本、同一基线的成员；只修改版本号或 manifest 不会让旧 `.woppatch` 自动兼容。

## 7. PatchLoader：归档锁定与安装事务

- 安装/恢复前必须退出游戏和 Mod 管理器。
- 游戏运行时 `.vromfs.bin` 可能被锁定；安装失败先检查 `file_is_locked` 和锁文件。
- `sync` 默认只生成，`sync --install` 才安装；`restore-baselines` 不加 `--dry-run` 才执行恢复。
- 控制器/EC 安装器与 PatchLoader 的整链回滚不是同一个事务，不要在游戏运行中覆盖。

## 8. 原生函数不要按名字猜重载

同一个原生函数在不同构建可能只有部分重载。以编译器输出为准，参考 `is_in_area`。优先使用现有代码里已经出现过的参数类型组合；`.xz`、`float2`、`float3` 和 `string` 不能互换。

## 9. HUD 标记的昵称和机型不是同一个字段

空战街机、海战水面舰艇和 HUD 的潜航/飞机标记会分别显示昵称或机型；原因在 WOP 的 `scripts/offline/aidirector.nut`、`botidentity.nut` 以及原生 HUD 的单位类型标记路径，不是控制器里某个 HUD 开关。详见 [`game-api/hud-markers.md`](game-api/hud-markers.md)。

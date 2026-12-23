# `is_in_area`

## 当前构建可用重载

WOP 0.9.6 / client 2.63.0.9 的编译器签名：

```text
Mission::is_in_area(arg0: int const, arg1: float2 const&) -> bool
```

`areaId` 是区域 id，不是区域名字符串。`point` 是水平坐标 `float2`；当前构建没有可直接接收 `float3` 或 `(float3, string)` 的重载。

## 正确写法

EC 捕获脚本 `wtoffline_ec_capture_control_es` 在 `game/es/unit_spawn_and_route.das` 中使用：

```das
let footprint = player.pos.xz
if !is_in_area(evt.areaId, footprint)
  return
```

`player.pos` 是 `float3`，通过 `.xz` 取水平坐标。脚本先用 `get_area_id(name)` 把区域名映射成 `evt.areaId`，已经拿到 id 时不要再传字符串 `area`。

## 错误写法与编译器结果

0.3.0 曾写：

```das
is_in_area(evt.areaId, footprint) // footprint 仍是 float3
```

编译器：

```text
error[30341]: no matching functions or generics: is_in_area(int&, float3&)
```

0.3.1 曾改成：

```das
is_in_area(footprint, area) // footprint 仍是 float3，area 是 string
```

编译器：

```text
error[30341]: no matching functions or generics: is_in_area(float3&, string&)
```

两次错误都会使 `game/es/unit_spawn_and_route.das` 编译失败；该脚本参与出生/路线事件，玩家可能表现为无法开局生成。EC game 0.3.2 已使用正确调用。

## 相关来源

- 调用点：`client/game.vromfs.bin::game/es/unit_spawn_and_route.das:5595`（0.3.2 快照）
- 函数定义入口：`wtoffline_ec_capture_control_es`，同文件 5568 行
- 调试记录：`wiki/PITFALLS.md` 第 1 节

## 查询

```powershell
py -3 wiki/tools/query.py is_in_area
```

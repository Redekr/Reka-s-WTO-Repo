# 补丁信息页（内置，WOP 0.9.5+）

这是 WOP-PatchLoader 2.0 自带的内置补丁，用于在游戏内显示当前已加载的补丁。

## 显示内容

设置 → 离线版 → 补丁信息：

- 补丁名称与版本；
- 文件名；
- 目标归档；
- SHA256 前 16 位；
- 已应用 / 已启用待应用；
- 短说明；
- 动态状态生成时间。

## 动态状态

页面优先读取：

```text
<游戏根目录>/data/patchloader-status.json
```

加载器在启用、禁用、同步、安装后更新该文件。页面打开或点“刷新”时读取，不需要为更新列表重建 VROMFS。文件不存在时回退到同步时生成的 `scripts/offline/installed_patches.nut` 快照。

## 基线关系

- base：WOP 0.9.5+ 当前 GUI `032b8c34...`；
- 普通补丁先应用，本内置补丁最后应用；
- 本包只适用于 WOP 0.9.5+ 的 GUI 基线；旧 0.9.5 请使用 1.1.1 发布包。

## WOP 0.9.5+

- ACES 补丁不会直接写 client/aces；加载器会写 `data/client-base/<版本>/aces.vromfs.bin`，然后调用官方 `tools/rebuild_mod_resources.py`；
- 安装前检查 `work/mod-runtime/resource-build.lock`；
- GUI 会自动识别 0.9.5 / 0.9.5+，并提示 ACES 的受管路径。

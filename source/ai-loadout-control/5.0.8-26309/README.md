# 离线战局控制台 5.0.8-26309 源码

此目录包含控制器源码、嵌入式后端载荷、PatchLoader 补丁配置、测试和发布资源清单。

## BaseHit v2

- `gui/release_install.py`：将 `bin/wto_native.dll` 与 GUI/归档纳入同一安装和恢复事务，并识别 5.0.7 原版或 RC1。
- `gui/backend_patches.py`：检查 BaseHit 运行库、GUI 归档和补丁链是否配套。
- `release-assets/patch-chain.json`：GUI 补丁链包含 `wop-basehit-v2-paired-gui`。
- `release-assets/basehit-runtime/wto_native.dll`：内置配套运行库。
- `release-assets/basehit-v2-paired-gui.woppatch`：配套 GUI 计分端补丁。

## 构建说明

完整重建需要目录结构中的 `release-assets/*.vromfs.bin` WOP 归档快照（仓库未提交），以及 PyInstaller。正式发布包 `tools/OfflineBattleControl/离线战局控制台-5.0.8-26309.zip` 已包含可直接运行的成品，无需源码构建即可使用。

原生 BaseHit v2 的 C++ 源码位于仓库 `source/ai-loadout-control/BaseHit-v2-26309/`，GUI 接收端源码在 `src/receiver.nut` 和 `src/combat.nut`。

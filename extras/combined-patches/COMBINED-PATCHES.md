# 核战 + 核挂载补丁合集（步兵补丁独立）

- WOP 一个 `.woppatch` 只能对应一个归档，无法同时改 GUI + ACES。
- `gui/wop-infantry-fix-gui-1.5.18-B.woppatch`：步兵 GUI 补丁，独立保留；
- `gui/nuclear-escalation-loadouts-gui-1.0.0.woppatch`：7 个核战/核挂载 GUI 补丁合并，base = WOP GUI 基线 + 步兵补丁；启用顺序必须是步兵先、核战后；
- `aces/nuclear-escalation-loadouts-aces-1.0.0.woppatch`：2 个 ACES 补丁合并；base 为 WOP ACES 基线 638bb1ed...，target 为 base-aces 62058ae9...（官方重建后客户端 ACES 为 1e9c17c0...）；
- `game/wop-infantry-fix-game-1.11.1-B.woppatch`：game 补丁。

## 安装顺序

WOP CLI/GUI 中按归档分组：
1. GUI：`wop-infantry-fix-gui` → `nuclear-escalation-loadouts-gui`（WOP GUI 列表中请把步兵补丁放在核战 GUI 之前）；
2. ACES：`nuclear-escalation-loadouts-aces`；
3. game：`wop-infantry-fix-game`。

注意：当前采用合并版补丁后，WOP 会在 GUI 归档里注入不同的 `installed_patches.nut` 元数据，最终 GUI 哈希会与旧 8 补丁时刻的 6a219089... 不同；以 WOP 状态/client-build.json 一致为准。

当前仓库还附带了旧的 GUI/ACES 原始补丁在 release/ 中；不要把合并版和旧 8+2 补丁同时启用。

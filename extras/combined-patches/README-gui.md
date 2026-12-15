核战 + 核挂载合集（GUI，需先启用步兵 GUI 修复）

本补丁的 base 是 WOP GUI 基线 + wop-infantry-fix-gui 1.5.18-B；target 是当前已安装 GUI 6a219089...。
它包含以下 7 个核战/核挂载 GUI 补丁（不含步兵补丁）：
1. nuclear-mod-card-images
2. a6e-b61-standard-loadout
3. nuclear-escalation-offline
4. f16a-b61-loadouts-gui
5. nuclear-escalation-respawn-gui
6. nuclear-ai-respawn-gui
7. nuclear-loadouts-f16cm-f105d-f111f-gui

启用顺序必须是：wop-infantry-fix-gui → nuclear-escalation-loadouts-gui。
步兵补丁单独保留；如果禁用步兵补丁，本核战合集不能单独应用（共享文件 preimage 会不匹配）。

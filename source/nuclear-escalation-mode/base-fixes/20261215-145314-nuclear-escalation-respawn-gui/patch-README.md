核战冲突：无限复活 / 全队列出击（GUI 增量补丁）

补丁 id：nuclear-escalation-respawn-gui
版本：1.0.0
适用归档：gui
适用客户端：2.61.0.11
基线：当前已安装 nuclear-escalation-offline 1.0.2 的 GUI（cf0badc82d704fa919970c32024a0efc32428ad3c39e7108c2a2739e4ed38f5e）

作用：
- 核战模式（modeRules.nuclearEscalation=true）下，combat.canSpawn 不再套用
  空战历史“一条命、只能 usedUnits 为空时用单机”的限制。
- profile.getCrews 在核战模式把 modeRules.lineup 里尚未列入乘员组的飞机（nt_*
  活动借用核弹机）追加为本次战斗的临时 crew 行；不会写入 ownedUnits/crewGroups。
- combat.getCrewUnits 在核战模式返回完整 lineup，供复活/机队 UI 使用。
- modifications.weaponAvailable/available/tierAvailable 对核战 nt_* 借用机放行
  （不再要求 profile.isOwned），使核弹挂载在自定义/标准挂载菜单中可见可选。
- 玩家可以在当前国家的整个空中出击队列（all air crews in lineup）中任选
  飞机，并无限次复用；后端 modes.can_spawn 已同步放宽，后端 maxLives=0
  让 AI 也能不限次数复活。
- 普通空战历史（非核战）的一命/单机逻辑不变。

依赖：
- 后端改动（backend/modes.py）：核战 lineup 保留全部空中乘员组；can_spawn
  允许队列内任意载具无限次；modeRules.maxLives=0（AI/后备不限命）。
- 需重启游戏/后端，使后端新规则生效。

改动成员：
- scripts/offline/combat.nut  c491449bee09424e9d1d37322072a1deb6a36f42 -> 3eb54b030ea6c398b628682144688cfbbb789467
- scripts/offline/profile.nut  667214ffda5392d2781bb6769a5381b1f51014bb -> 20a8d84c60d95e5f117ff729a319f878277883e8
- scripts/offline/modifications.nut  75a62ec77084e754286534a9483f818675d849b0 -> 09b3e396d530ff6990fba9bbea1fd0703edc4f9e

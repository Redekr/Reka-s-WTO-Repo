空战 AI 无限命数（任务级 maxRespawns）

补丁 id：air-ai-unlimited-lives-gui
版本：1.0.0
适用归档：gui
基线（已装 AI 复活/核战复活补丁的 GUI）：f32a11861ff00131665c802fce614ab62418be7d671880bfb5571d13a0b4d41d

作用：
- battle.nut：对核战模式、以及自定义空战（customSettings + group=aviation），在
  startNativeMission 前将任务级 `mission.maxRespawns` 设为 -2（无限）。
- 解决原生 AI 飞机 actor 第 3 条命时 changeUnit 被引擎忽略的问题；旧日志显示
  自定义历史空战/标准核战最多 2 条命，街机/步兵因任务级无限而可到 3+。
- 玩家重生限制仍由 WOP 自己的 combat.nut/backend 的 customSettings 校验，不受
  本补丁放松。

配合：
- 后端 bots.py：自定义空战 AI 无视玩家房间重生次数，无限复用自身 lineup。
- 任务包装器 nuclear_escalation_*.blk 也同步加入 maxRespawns=-2（双保险）。

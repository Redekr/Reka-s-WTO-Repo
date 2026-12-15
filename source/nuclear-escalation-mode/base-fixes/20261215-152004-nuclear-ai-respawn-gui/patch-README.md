核战冲突：AI 无限复活补位（GUI 增量补丁）

补丁 id：nuclear-ai-respawn-gui
版本：1.0.0
适用归档：gui
基线（已装核战复活/nt_ 借用机的 GUI）：e8df4a95d2d42214dff0a9755059534c9f5a086972a52389804dc6b1a8fe5470

作用：
- combat.nut：阵亡处理时，botPlan 中已知的 WOP AI 飞机即使带 isWorldAI 也允许调用
  aiDirector.onDeath()；原版 TDM 导入的玩家编队仍跳过。
- aidirector.nut：核战模式下也输出 AI next life 诊断日志；watcher 兜底允许初始命
  （lifeIndex=0）在缺失 8 秒后补发 next-life 请求。
- 后端 bots.py 同步允许核战 AI 无限复用自身 lineup（空战历史 bot lineup 只有 1 架，
  原本第一次阵亡就因无可选机/无 NPC 后备而 departed）。

依赖：后端 bots.py 核战 AI 复用修复 + 当前已装 respawn/nt_ 补丁。

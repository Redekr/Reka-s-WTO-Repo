核战冲突离线模式补丁（WOP-PatchLoader .woppatch）

补丁 id：nuclear-escalation-offline
版本：1.0.0
适用归档：gui
适用客户端：2.61.0.11

作用：
- 离线分支的“核战冲突”开关不再固定禁用，切换后持久化 profile 选项
  options.nuclearEscalation。
- 打开后 To Battle 仍走空战历史模式的常规离线开局流程，但会加载
  data/missions/nuclear_escalation_<map>.blk 包装模板，后者导入原版
  Nuclear Escalation TDM 任务（地面目标、触发器、核升级阶段和 HUD）。
- worldbuilder 在该模式下保留原版 TDM 的 mission_settings（阶段阈值、
  customHUD、scoreLimit/timeLimit、briefing），只借用原版空战地图的
  出生点/区域；玩家/AI 继续使用 WOP 的常规部署与 AI 流程。

需要同时安装：
- 后端改动（backend/modes.py、maps.py、service.py）：nuclearEscalation
  profile 选项、TDM 地图池过滤、modeRules.nuclearEscalation/era 标记。
- data/missions/nuclear_escalation_kamchatka.blk 与
  nuclear_escalation_south_eastern_city.blk（以及可选的 archipelago 包装）。
- 原版 TDM 任务本身来自 client/mis.vromfs.bin，不需要修改。

当前支持地图：
- levels/air_kamchatka.bin -> nuclear_escalation_kamchatka
- levels/air_south_eastern_city.bin -> nuclear_escalation_south_eastern_city
Archipelago 还没有对应的离线空战 mode-world，暂不在自动地图池内。

base GUI SHA256：1a226804043e223037ddf423db374b9ec4823c4837c349d5cac01cd4ed6088c0
target GUI SHA256：eb49ace1f7d110949a6e5479a1004be240a85fbdee559e1d88b47495daa2e55b
修改成员：
- scripts/mainmenu/secondgamemodespanel.nut  87b4f7ac606a589e17e002ff3165b054f05a2c16 -> a3c6a8051abd668ac18c5cf97541b740b46e9f93
- scripts/mainmenu/instantactionhandler.nut  0a1f7a7c6a4e3e52b0f3a8044573a0ed36feaae3 -> 4d3cbb87c4a2b5851403bd1407a6ea222de2e2de
- scripts/offline/battle.nut  22a31c02ec337af5f0e6065ff17b6d0b9f745a49 -> 782cc3810ac7cd806e2ffd012a00d633b0525d48
- scripts/offline/worldbuilder.nut  ea049c55b219877298da5317caece00162ce298a -> f0a60b1ca6a57b17146fa474472a95e53201dfd1

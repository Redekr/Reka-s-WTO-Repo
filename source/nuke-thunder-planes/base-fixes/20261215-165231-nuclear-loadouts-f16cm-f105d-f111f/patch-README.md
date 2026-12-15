核弹挂载：F-16CM / F-16CM PoBIT (B61) + F-105D / F-111F (B28)

适用：WOP 0.9.6 / 客户端 2.61.0.11
独立补丁；不替换已有 F-16A B61 补丁。

ACES 补丁：
- F-16CM (f_16c_block_50)、F-16CM PoBIT (f_16c_block_52_aesa)：slot 5（机腹中线）
  增加 B61 5kt / 30kt / 400kt 预设；
- F-105D (f-105d)：slot 3（机腹中线）增加 B28 (1.45Mt) 预设；
- F-111F (f_111f)：slot 3（内侧翼下）增加 B28 (1.45Mt) 预设；
- 每个目标新增对应标准挂载预设 blk；复用现成 us_b61_5kt/30kt/400kt 与 us_b28 弹体。
- 基线 ACES：c8bb804a54d2e5d935583d9ed7328a78b0255f06ee8c3b81c25de0e5e1b1988a
- 目标 ACES：1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8

GUI 补丁：
- 在 get_wpcost_blk 叠加里为上述单位注入 B61/B28 组件、标准挂载行与 custom_presets
  （F-16CM/PoBIT slot 5；F-105D/F-111F slot 3）；
- weaponryvisual 显示 B61 5kt/30kt/400kt、B28 1.45Mt；
- 同时包含 battle.nut 的任务级 maxRespawns=-2（核战/自定义空战 AI 第 3 条命与
  AI 无限补位所需；玩家自定义重生限制仍由 WOP 校验）。
- 基线 GUI：f32a11861ff00131665c802fce614ab62418be7d671880bfb5571d13a0b4d41d
- 目标 GUI：df9c1d90346b83bf9baf1b0812f77286dc7155a3910bd3ec6dada45d232856a5

依赖：现有 F-16A B61 补丁（提供 us_b61_400kt 弹体与 B61 400 预设基础）、
核战复活/nt_ 补丁、nuclear-ai-respawn-gui 1.0.0、后端 bots.py 的 AI 无限命数修改。

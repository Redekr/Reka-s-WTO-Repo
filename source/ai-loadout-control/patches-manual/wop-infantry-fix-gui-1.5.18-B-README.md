GUI 1.5.18-B

- 步兵模式固定翼使用自建机场出生点 `t1_airfield_spawn` 时，也执行与
  原生 `player_airfield_spawn` 相同的一次起落架兜底检查。
- 原生 `unitRespawn` / setupOnGround 完成后若起落架状态仍为 OFF，
  会在出生后 0.1 秒发送一次 `ID_GEAR`。
- 仅改 scripts/offline/battle.nut，其余与 GUI 1.5.17-B 相同。

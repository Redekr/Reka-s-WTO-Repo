# 2026-12-15 空战崩溃定位：64 人（bots=63）空战触发 aces.exe 原生崩溃

## 结论（先看这里）

崩溃不是今天 F-16A GUI/B61、核战入口补丁或 `battle.nut` 引起的。  
两次崩溃在**没有任何今天补丁**的 12 月 14 日就已经出现过一次，而且：

- 异常码相同：`0xC0000005`（access violation）
- 故障位置相同：`aces.exe+0x5f8f8f`
- 故障指令相同：`movss xmm1, dword ptr [r15 + 0x14]`
- 寄存器相同：`r15 = 0xcd4`（非法对象指针，读取 `0xce8` 时崩溃）
- 两次都发生在 **`bots=63`、实际 64 个角色的自定义空战**（`WTOFFLINE_AirSkirmish`）
- 两次都运行约 7～9 分钟后崩溃；而同一会话里 `bots=31`（32 个角色）的空战没有出现该崩溃

最可能触发条件：**WOP 离线空战使用 64 个原生 AI 角色（32v32）时，游戏原生 aces.exe 内部某个对象指针被破坏/失效**。  
这是游戏自身的访问违例，不是 Squirrel 报错，也不是某个 Mod 的脚本异常。故障位于
`aces.exe` 内部函数 `0x5f8e20–0x5f9513`；该函数做向量/距离类浮点运算，`r15` 本应是
有效对象指针，却变成了 `0xcd4`。

## 两次崩溃对照

### A. 2026-12-15 13:58:25（本次）

- dump：`client/.game_logs/reports/1f20080d-eb33-4173-90b2-e77dedcdba91.dmp`
- 日志：`client/.game_logs/2026_12_15_13_49_24__24092.clog`
- 退出码：`-1073741819` = `0xC0000005`
- `inspect_client_dump.py`：
  - exception `0xc0000005`
  - thread `25416`
  - fault `aces.exe+0x5f8f8f`
  - `r15=0xcd4`
  - fault function `0x5f8e20–0x5f9513`
- 战役：`355.76 mission roster built actual=64 expected=64 player=1`，
  `355.77 starting native AI battle mode=air template=air_skirmish unit=f_16a_block_15_adf bots=63`；
  地图 Egypt/Sinai，customRoom=true。
- 玩家后来实际驾驶的是 B-52 出击；F-16A 的核挂载在 374.43 被后端拒绝（与崩溃是两个问题）。
- 崩溃前日志最后仍是正常 AI 空战输出，没有 Squirrel/native mission 错误。

### B. 2026-12-14 23:54:28（同故障、无今天补丁）

- dump：`client/.game_logs/reports/e3fee502-8b54-4e65-902d-f7e710202312.dmp`
- 日志：`client/.game_logs/2026_12_14_23_47_15__10556.clog`
- 解码对照：`work/logs/old-2026_12_14_23_47_15.log`
- 同样：
  - exception `0xc0000005`
  - fault `aces.exe+0x5f8f8f`
  - `r15=0xcd4`
  - 故障函数范围相同
- 战役：`313.50 mission roster built actual=64 expected=64 player=1`，
  `313.51 starting native AI battle mode=air template=air_skirmish unit=a_10c bots=63`；
  地图 Normandy，customRoom=true；同样运行到约 432 秒时崩溃。
- 这次发生在 12 月 14 日，早于今天所有 F-16A/核战补丁，因此不是今天引入的回归。

### C. 对照：32 角色空战

同一会话中 177.24 秒启动的 `air_skirmish` 是 `bots=31`（actual=32），
持续到约 327 秒玩家退出任务，没有出现该崩溃。  
两次崩溃都是 `bots=63`（actual=64）这一新场景。

## 机理判断

- 故障指令 `movss xmm1, dword ptr [r15 + 0x14]` 在读取 `0xcd4 + 0x14 = 0xce8`
  时触发访问违例；`r15` 是进入函数后从某个容器/列表取出的对象指针。
- 相同函数、相同寄存器值、相同偏移，在**不同地图**（Normandy vs Egypt/Sinai）和
  **不同玩家载具**（A-10C vs B-52/F-16A 选择）下重复出现，说明不是某一架飞机、
  某张地图或某个 Mod 的单独问题，而是 64 角色空战这一规模触发的确定性引擎缺陷。
- 故障线程栈上的代码指针全部落在 `aces.exe` 内；没有第三方 DLL（Mod 都是数据包）。
- 本机没有 `cdb/windbg`，也没有 `aces.pdb`，因此无法把 `0x5f8f8f` 映射到具体函数名；
  要再往下定位，需要用带符号的调试器或 War Thunder 引擎侧源码/符号。

## 规避与后续

- **临时稳定方案**：空战 `botCount` 先不超过 **31**（总共 32 个角色）；核战入口当前
  是 `bots=31` 的 32 角色配置，属于这个稳定范围。  
  也就是说，试核战入口/F-16A 挂载时请先把自定义空战的 bot 数量降回 31 或默认值。
- 如果 B 模式最终必须做到 32v32（64 个原生角色），需要把“64 人空战崩溃”作为独立
  问题立项，从 WOP 的 AI/重生/原生 actor 生命周期或引擎上限入手，而不是继续当作
  F-16A 或核战补丁的问题。
- 该崩溃与随后要验证的两项修复无关：
  - 核战 `mission.name` 修复（核战补丁 1.0.2）；
  - F-16A B61 后端白名单修复（`weapon-entitlements.json`）。
  这两项已安装/写入，重启后可验证；验证时请用 ≤31 bots，避免再触发 64 人崩溃。

## 复现/取证命令

```powershell
# 解析最新崩溃 dump（故障地址、寄存器、故障函数、栈代码指针）
.\runtime\python\python.exe -X utf8 .\tools\inspect_client_dump.py

# 解码并对照 12/14 旧崩溃日志
# 旧日志已解码到 work/logs/old-2026_12_14_23_47_15.log
```

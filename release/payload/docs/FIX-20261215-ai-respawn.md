# 2026-12-15 核战 AI 不复活修复

## 现象

核战模式（焚风山谷/Kamchatka，第二场战斗）里玩家、P-51/nt_ 等仍能操作，但 AI 全部
阵亡一次后长期不补位；计分板上 23 个 AI 均为 1 次阵亡，直到玩家结束战斗也没有
第二次生命。日志中**没有任何 `AI next life` / `AI replacement` 请求**（核战标准模式
下 `diag` 日志原本只对 customSettings 打开，所以之前看不到）。

## 根因（两条，必须一起修）

### 1. 后端：核战 AI 第一次阵亡后没有可选下一架

`backend/bots.py`：

- 空战历史 `configure_bot` 强制 `lineup = pool[:1]`（`size = 1`），每个 AI 只有一架；
- `battle_backups.npc_candidates()` 对 `offline_aviation_realistic` 直接返回空
  （空战历史不能用 NPC 后备）；
- 普通核战没有 `customSettings`，于是 `_advance_actor()` 中：
  ```python
  choices = [n for n in bot['lineup'] if n not in used and legal_next_unit(n)]  # 空
  custom = mode.get('customSettings')                                            # None
  # 没有 custom maxRespawns 分支，也没有 npc 候选
  if (limit and next_life >= limit) or not choices:
      bot['departed'] = True
  ```
  第一次阵亡 `usedUnits` 已包含唯一飞机，`choices` 为空，`limit=0` 也无法救；
  AI 被标记 `departed=True`，不再出战。此前只有自定义房间（`maxRespawns`）能让
  AI 重复使用队列，所以 64 人自定义 battle 能看到 AI 补位，标准核战看不到。

### 2. 前端：初始命（lifeIndex=0）的 worldAI 死亡不会进入 next-life 流程

`scripts/offline/combat.nut` 阵亡处理：

```squirrel
if (!isSquadRoot && !(victim?.isWorldAI ?? false))
  aiDirector.onDeath(victim, ...)
```

核战中的 WOP AI 飞机若被标记为 `isWorldAI`，`onDeath` 会被直接跳过。
`aidirector.nut` 的缺失兜底（`AI actor missing -> next life request`）又有：

```squirrel
if (bot?.lanMemberId != null || (bot?.departed ?? false) || bot.lifeIndex < 1)
  continue
```

初始命 `lifeIndex=0` 被排除，于是第一波阵亡不会触发 `advance_bot`。
（即使只修前端，后端还会因根因 1 把 AI 标 departed；即使只修后端，前端不调用
onDeath 也发不出请求。）

## 修改

### 后端 `backend/bots.py`

- 引入 `modes.is_nuclear_escalation`。
- `_advance_actor()` 在 `choices` 为空时，核战模式允许**无限复用自身 lineup**：
  ```python
  nuclear_reuse = False
  if not choices and is_nuclear_escalation(mode):
      choices = sorted((n for n in bot['lineup'] if legal_next_unit(n)), key=used.count)
      nuclear_reuse = bool(choices)
  ```
- 核战复用不消耗 NPC 后备：`if custom is None and not nuclear_reuse: consume_npc(...)`。
- 空战历史 AI lineup 仍为 1 架，所以核战 AI 会以同一架飞机反复补位；普通空战历史/
  其它模式行为不变（仍 `departed=True`）。

### 前端 GUI 增量补丁 `nuclear-ai-respawn-gui-1.0.0`

改 `combat.nut` + `aidirector.nut`：

1. `combat.nut`：仅核战模式下，对 `botPlan` 中已知的 bot actor（actor+unit 匹配），
   即使 `isWorldAI` 也调用 `aiDirector.onDeath()`；原版 TDM 导入的编队不在 botPlan，
   仍保持跳过。
2. `aidirector.nut`：
   - `diag` 日志条件加入 `nuclearEscalation`，下次测试会看到
     `AI next life request / rejected / stopped` 等；
   - 缺失兜底允许核战初始命 `lifeIndex=0`（其它模式仍保持原有 `lifeIndex>=1` 限制）。

## 验证

- 后端合成测试（直接调用 `bots.advance`，bot lineup 仅 1 架）：
  - 核战：`lifeIndex 0 -> 1`，`unit` 保持同一架，`departed` 未设置，
    `usedUnits=['f_16a_block_15_adf','f_16a_block_15_adf']`；
  - 非核战：仍被标记 `departed=True`。
- `py_compile bots.py` 通过。
- WOP dry-run：GUI 顺序 images → infantry → A6 → nuclear 1.0.2 → F16A 1.0.4 →
  respawn 1.0.0 → **AI respawn 1.0.0**，`ok=true`；安装成功。
- 待实机验证：
  - 核战 AI 第一次阵亡后 8 秒左右补位（同一架飞机）；
  - 可无限反复补位，直到战斗结束；
  - 日志中应出现 `WTOFFLINE AI next life request`（以及正常时无 rejected）；
  - 普通空战历史 AI 仍维持原行为。
- AI 仍不会使用核弹机/核弹：`missionbuilder.nut` 与 `bots.py` 的 AI 挂载选择
  继续跳过 `totalNuclearYield>0`；本次只修 AI 复活。

## 当前安装状态（2026-12-15 15:20）

- 当前 GUI SHA256：`11685afa3ddb57d1918fc271c49afb6eab5904440158d23bd5f90b6f8aa938ce`
- 当前 client ACES SHA256：`1e9c17c055bccef41a854393c798d1a1250afc8f71136f77928cdf01879d87f8`
- WOP GUI：images → infantry → A6 B61 5kt → nuclear 1.0.2 → F16A 1.0.4 →
  respawn/全队列/nt_ 1.0.0 → **AI respawn 1.0.0**
- 补丁：`base-fixes/20261215-152020-nuclear-ai-respawn-gui/nuclear-ai-respawn-gui-1.0.0.woppatch`
  SHA256 `41dbb5dd5c270bd45f3faad6554d1a3d2762a5bf9a8f2dbeeb165aabfebc8257`
  （基线 `e8df4a95...`，目标 `fd00452d...`；修改 `combat.nut` + `aidirector.nut`）。
- 后端改动：`backend/bots.py`（核战复用 lineup）；之前 `modes.py`/`service.py` 的
  核战无限复活/nt_ 借用机逻辑保持。
- 备份：`backups/20261215-151922-before-ai-respawn/`（bots.py/service.py 旧版）、
  `backups/20261215-152027-before-ai-gui-sync/`（GUI/WOP 状态旧版）。
- 游戏当前未运行；正常启动后生效。

## 备注：工作目录

本次会话的默认 cwd 显示为 `E:\WarThunderOffline\0.9.5\WarThunderOffline\redekr's fix`，
但 `0.9.5` 只有旧的 `redekr's fix`，没有 `client`/`data`/启动日志；实际客户端、日志
和所有补丁同步都在 **0.9.6**，使用的是 0.9.6 绝对路径。最新日志
`work/logs/2026_12_15_14_59_56__15276.log` 即 0.9.6 的测试会话。

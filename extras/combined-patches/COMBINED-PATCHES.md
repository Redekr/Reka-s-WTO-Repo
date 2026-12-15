# 核战 + 核挂载补丁合集（步兵补丁独立）

- 生成时间：2026-12-15T20:13:06
- WOP 一个 `.woppatch` 只能对应一个归档，所以无法做成一个 woppatch 同时改 GUI + ACES。
- 为满足“步兵包单独启用”，当前结构：
  - `gui/wop-infantry-fix-gui-1.5.18-B.woppatch`：步兵 GUI 补丁，**独立保留**；
  - `gui/nuclear-escalation-loadouts-gui-1.0.0.woppatch`：7 个核战/核挂载 GUI 补丁合并；**必须以步兵补丁为前置**（base = WOP GUI 基线 + 步兵补丁）；
  - `aces/nuclear-escalation-loadouts-aces-1.0.0.woppatch`：2 个 ACES 补丁合并，独立；
  - `game/wop-infantry-fix-game-1.11.1-B.woppatch`：game 补丁，独立。

> 因此这不是“步兵随便开关都不影响核战”的方案：步兵是单独的补丁，核战 GUI 合集建立在步兵之上。如果禁用步兵，核战 GUI 合集也会因共享文件 preimage 不匹配而不能应用；真要让核战合集完全脱离步兵，需要重新生成核战补丁内容（把步兵改动从共享文件中拆出），风险更高。

## 校验

| 归档 | 补丁 | SHA256 | base → target | 重建结果 | 与当前安装一致 | WOP verify |
|---|---|---|---|---|---|---|
| gui | wop-infantry-fix-gui | `f9f780ab2eba05e234e652a48554831540e5a3597bfb056c315ac0fe0033f349` | 步兵补丁（WOP 基线 → 基线+步兵） | — | — | 通过 |
| gui | nuclear-escalation-loadouts-gui | `f18854d9289d9e779dce91c8a3ee6b87e33092845678223e1cd09eb0dfcd8874` | `7f15c1aa6110...` → `6a2190894f89...` | `6a2190894f89...` | 是 | 通过 |
| aces | nuclear-escalation-loadouts-aces | `56a5192061450434a0425ee21d41c10f25aafb6f1e6c69005e8065537b0e8154` | `638bb1edd124...` → `1e9c17c055bc...` | `1e9c17c055bc...` | 是 | 通过 |
| game | wop-infantry-fix-game | `df6d438f83f867898bc23a576c6edc9eef99fff95ace4e7f0e8e84e3cd089478` | — | — | 原样 | — |

**额外验证**：GUI 全栈 `wop-infantry-fix-gui → nuclear-escalation-loadouts-gui` 重建结果与当前 GUI 一致；单独应用核战 GUI 合集（不带步兵）会按预期失败，证明前置依赖。

## 手动使用（不要与旧补丁同时启用）

1. 关闭游戏，备份 `client/gui.vromfs.bin`、`client/aces.vromfs.bin`、`client/game.vromfs.bin`、`data/client-build.json`、`data/client-base/2.61.0.11/aces.vromfs.bin`、`redekr's fix/WOP-PatchLoader/patches.json`。
2. 在 WOP 中**移除/禁用**原来的 8 个 GUI 补丁和 2 个 ACES 补丁；只启用本文件夹的：
   - GUI：先启用 `wop-infantry-fix-gui`，再启用 `nuclear-escalation-loadouts-gui`；
   - ACES：`nuclear-escalation-loadouts-aces`；
   - game：`wop-infantry-fix-game`。
3. 按 **ACES → GUI → game** 顺序 `sync --install`。
4. 当前游戏已经是原 8+2+1 安装状态；本合集用于以后手动重装/迁移，**现在不需要安装，也不改游戏文件**。
5. 若 WOP 报 `Installed client hash differs`/`base-aces`，先恢复一致 manifest/base；不要强行叠加。

> 当前游戏未运行，且未安装本合集；本次只生成文件。

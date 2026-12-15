# SUPERSEDED — 临时热修（已停用）

这个热修曾在 F-16A GUI 补丁 1.0.0 出问题时临时补上缺失的
`finalizeShopResearchLinks` 尾部，以便先恢复启动。

现在 F-16A 的原始构建脚本和 `sources/blkgetters.nut.after` 已修正，
F-16A GUI 补丁已重新构建为 `f16a-b61-loadouts-gui-1.0.1.woppatch`。
**不要再启用 `f16a-blkgetters-syntax-hotfix`**：

- WOP 当前启用列表中没有它；
- 它的 preimage 期望的是 1.0.0 的损坏版 `blkgetters.nut`，与 1.0.1 不匹配；
- 如果同时启用，`sync` 会因 preimage 不匹配而失败。

相关记录：
- `nuke-thunder-planes/base-fixes/20261215-115318-f16a-b61-loadouts/FIX-20261215-blkgetters-syntax.md`
- `wop-work-b/build_f16a_b61_existing.py`（已修正，GUI 版本 1.0.1）

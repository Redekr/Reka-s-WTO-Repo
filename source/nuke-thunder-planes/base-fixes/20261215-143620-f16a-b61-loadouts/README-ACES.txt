F-16A B61 5/30/400kt 标准挂载（现有飞机方案）

适用客户端：2.61.0.11
目标原版飞机：f_16a_block_15_adf, f_16a_block_15_adf_italy, f_16a_block_20_mlu
新增挂载选项：B61 5kt / B61 30kt / B61 400kt（标准挂载列表，不新建飞机）

本方案直接修改现有 F-16A 的挂载数据，不新增 mod_* 载具、不需要研发/购买/训练新飞机，
并保留原版 F-16A 的完整升级与改装树。它需要同时安装两个 WOP-PatchLoader 补丁：

1. ACES 补丁  f16a-b61-loadouts-aces-1.0.1.woppatch
   - 补丁 SHA256 见同目录 .sha256 文件与 patch-info.json。
   - 修改原版 F-16A native：slot 5 增加 b61_5kt / b61_30kt / b61_400kt；
     新增 weapon_presets 条目；MLU 另补 ptb_slot6 / aim_9l_wingtip 槽位预设。
   - 1.0.1 为三个 F-16A 增加 haveCCIPForBombs / haveCCRPForBombs（原版只有
     haveCCIPForGun / haveCCRPForGun），核弹投掷时 HUD 提供 CCIP/CCRP 命中计算。
   - 新增 400kt B61 弹体 gamedata/weapons/bombguns/us_b61_400kt.blk；
   - 新增 3 个装载预设文件（f_16a_b61_5kt_nt / 30kt / 400kt）。
   - 400kt 新弹体复制 B61 30kt 的 B61 外壳，yield=400，proximityFuse.radius 调为 80。
2. GUI 补丁   f16a-b61-loadouts-gui-1.0.4.woppatch
   - 修改 scripts/offline/blkgetters.nut：在加载 wpcost 后，为可见 F-16A 注入
     B61 5/30/400 标准行、B61 组件行（去掉原来的 us_500lb_mk82 解锁要求）及
     MLU 缺少的 AIM-9L 组件；
   - 修改 scripts/weaponry/weaponryvisual.nut：将三个标准行显示为 B61 5kt / 30kt / 400kt。
   - 增加 wpcost weapons.custom_presets 的 slot 5 条目（b61_5kt/30kt/400kt），
     解决“编辑挂载”界面看不到核弹选项的问题；原有 slot 1 自定义项保持不变。
   - 仅对现有 F-16A 生效，不改 hidden killstreak/nt_ 单位。
   - GUI 1.0.1 修复 1.0.0 首次构建时截断 finalizeShopResearchLinks 末尾导致的启动黑屏
     （Squirrel compile error: blkgetters.nut:166 expected 'expression'）；挂载注入逻辑不变。
   - GUI 1.0.2 再修复 1.0.1 中 `aim9Source` 用 `let` 声明后又赋值导致的 Squirrel
     编译错误（blkgetters.nut:85 can't assign to binding 'aim9Source'）；
     改为 `local aim9Source`，并留下注释。
   - GUI 1.0.3 修复 DataBlock 读取缺失键抛异常（addF16aCloneWeapon 中
     `weapons[name]` → `weapons?[name]`），否则初始化单位时登录会卡住。
   - GUI 1.0.4 增加 B61 自定义挂载槽（custom_presets slot 5），解决编辑挂载
     界面没有核弹选项的问题；ACES 1.0.1 同时补上炸弹 CCIP/CCRP。
   - 本补丁的 GUI 基线是 WOP 的 GUI baseline（ce25c489...），而不是当前已装
     F-16A/核战补丁的客户端，保证替换安装时 preimage 正确。

安装（先完全退出游戏；ACES 补丁必须走 WOP-PatchLoader 的 ACES 流程，不能直接替换 client/aces）：
建议使用 WOP-PatchLoader 的 state/sync。以下命令在 WOP-PatchLoader 目录执行，
路径按你实际位置替换：

  .\wop_patch.cmd enable --archive aces --patch "<本目录>\f16a-b61-loadouts-aces-1.0.1.woppatch"
  .\wop_patch.cmd enable --archive gui  --patch "<本目录>\f16a-b61-loadouts-gui-1.0.4.woppatch"
  .\wop_patch.cmd sync --archive aces --install --game-root "..\.."
  .\wop_patch.cmd sync --archive gui  --install --game-root "..\.."

也可以把两个补丁加入 WOP-PatchLoader 的启用列表后分别同步。
ACES sync 会写 base-aces 并调用官方资源重建；GUI sync 只处理 GUI 归档。
如果同时要安装 A6 B61 30kt 补丁（改的是 modregistry.nut），本补丁改的是
blkgetters.nut / weaponryvisual.nut，二者可共存，不冲突。

当前状态：已于 2026-12-15 14:55 安装（ACES 1.0.1 + GUI 1.0.4）。当前 GUI `f32a11861ff00131665c802fce614ab62418be7d671880bfb5571d13a0b4d41d`，client ACES `c8bb804a54d2e5d935583d9ed7328a78b0255f06ee8c3b81c25de0e5e1b1988a`。待实机验证自定义 B61 与 CCIP/CCRP。
安装后请重启游戏，在 F-16A 原版的挂载列表检查 5kt / 30kt / 400kt 三项，
并测试实际挂载、存档恢复和默认原版升级树。

注意：
- 400kt 的当量字段与 wpcost totalNuclearYield 都是 400；核升级模式阶段上限为
  10 / 100 / 10000 kt，所以 400kt 只能在阶段 3 或普通无阶段限制任务使用。
- 400kt 弹体是通过复制 B61 30kt 并修改 yield/proximityFuse/icon 生成的；爆炸范围、
  特效缩放和伤害仍需实机确认。
- 移除 B61 的 us_500lb_mk82 要求是为了让可见 F-16A 能直接使用 B61（原版 F-16A 的
  改装表没有 us_500lb_mk82）。AIM-9L/AIM-120A 等组件的原有要求不变。
- 本次覆盖 23 架核弹机名单中的三型 F-16A：US ADF、Italy ADF、China MLU。其他
  F-16A 型号（Block 5/10/OCU 等）不在本次改动范围内。

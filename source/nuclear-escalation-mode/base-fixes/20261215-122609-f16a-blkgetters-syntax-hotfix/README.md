F-16A B61 GUI 语法修复热修

F-16A B61 GUI 补丁的 scripts/offline/blkgetters.nut 丢失了
finalizeShopResearchLinks 的末尾 for 循环和右花括号，导致启动时：
Squirrel compile error: scripts/offline/blkgetters.nut line = (166) column = (22)
: ERROR: expected 'expression'，表现为启动黑屏。

本热修补回该函数尾部，使新加的 addF16aCloneWeapon/addF16aB61Loadouts
成为顶层函数。它只改这一个成员，必须排在 F-16A GUI 补丁之后。

base GUI SHA256: e806774fb74370ed92ccf7e5475fd4e23043a2857fdc70421527ff27f0140c90
target GUI SHA256: 43d4e0683df280af3994fd3be0b5b42b6e831b02f71323260f8098902a4865a0

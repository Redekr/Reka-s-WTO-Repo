# Agent instructions — WOP-PatchLoader 2.0

完整开发/规范：[DEV_GUIDE.md](DEV_GUIDE.md)  
补丁格式：[PATCH_SPEC.md](PATCH_SPEC.md)  
用户说明：[README.md](README.md)

## 修改前

1. 阅读上述文档。
2. 记录：
   - `client/gui.vromfs.bin`
   - `client/game.vromfs.bin`
   - `client/aces.vromfs.bin`
   - `data/client-base/<版本>/aces.vromfs.bin`
   - `data/client-build.json`
3. 不删除/静默替换：
   - `baselines.json`、`patches.json`
   - `baselines/`、`backups/`
4. 未经用户明确批准，不写真实游戏归档。
5. 优先 fake root 测试。
6. 修改后：
   - `py_compile wop_patch.py wop_profile.py`
   - `wop_patch.py profile`
   - `verify`
   - fake root apply/sync
   - GUI 重新编译
   - 更新 `verification.json`
7. 汇报改了什么、测试了什么、用户还需什么步骤。

## 0.9.5+ 红线

- ACES 的受管文件是：

```text
data/client-base/<clientVersion>/aces.vromfs.bin
```

不是 `client/aces.vromfs.bin`。
- 改 base-aces 后必须更新 `resourceBuild.baseAcesSHA256`，把 `modsFingerprint` 置为 `pending`，再调用 `tools/rebuild_mod_resources.py`。
- 不要用文件是否存在判断 `resource-build.lock`，用 `msvcrt.locking` 试锁。
- 失败必须恢复 base-aces、client/aces、client-build.json。

## 当前快照（2026-12-03）

```text
profile       = wop-095p
clientVersion = 2.61.0.11
gui           = 032b8c3440ad2e35ed8914464748247c910f50270a3758c698428d97cd8d1d7f
game          = 858d69352c932b64d5c8d1a4085bb2420ec3c43b6c88b65fd8ea8695f9e8f001
client aces   = 7ace12a49dd62af3ee9cebb730dbefe16b5d89b9c9cdcde747bd6b308716fa43
base aces     = 638bb1edd124f7c2dbb9d32f4c353936c55ec976768be4d0bb6bdef2fc04c097
builtin 2.0   = base 032b..., target 93751ff5..., size 9914, sha256 b1a42c3e...
```

已测试：

- profile 检测；
- 2.0 内置页 apply → 9375；
- ACES 官方重建；
- baseline → state → sync → base-aces + official rebuild；
- ACES 禁用回滚；
- GUI 编译。

真实游戏未被安装测试修改。

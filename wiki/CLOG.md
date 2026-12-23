# Decoding `.clog`

`client/.game_logs/*.clog` 是 XOR 加密的。当前工具：

```powershell
py -3 wiki/tools/decode_clog.py --latest "client/.game_logs" --tail 80
py -3 wiki/tools/decode_clog.py --latest "client/.game_logs" ^
  --grep "failed to compile" --grep "error["
py -3 wiki/tools/decode_clog.py "client/.game_logs/2026_12_23_07_46_31__39036.clog"
```

- 不带 `--grep/--tail/--print`：在输入文件旁生成 `<name>.clog.decoded.txt`。
- `--grep`：按行输出包含任一词的行号；可重复。
- `--tail N`：输出最后 N 行。
- `--print`：输出完整解码文本。
- `--latest DIR`：自动选择该目录最新的 `.clog`。

密钥来自本地参考脚本 `clog-decrypter-reference.py` 的 `xor_key`（128 字节循环 XOR）。新版游戏如果改变日志格式，需要更新密钥；不要把密钥和游戏日志混为一谈。

本页不是游戏源码版权内容；解码结果只用于本地排障。

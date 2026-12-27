# WOP Wiki branch

This branch (`wiki/wop-functions`) is a documentation branch for WOP function references. It is not the controller release branch.

Before editing WOP code, query the index instead of guessing signatures:

```powershell
py -3 wiki/tools/query.py <function-or-keyword>
py -3 wiki/tools/query.py --kind game --tag spawn
py -3 wiki/tools/query.py --kind patchloader --tag wop_patch
py -3 wiki/tools/query.py --exact <function>
```

Start at [wiki/README.md](wiki/README.md). Read [wiki/PITFALLS.md](wiki/PITFALLS.md) before touching daScript/native calls.

Target indication, native Lock Target selection, mission-action fields and their pitfalls are documented in [wiki/game-api/target-locking.md](wiki/game-api/target-locking.md). In particular, `unitSetIndication` is visual only; `unitSetProperties` target flags and clone-group overlap matter for lockability.

Known current trap: `is_in_area` accepts `(int areaId, float2 xz)` in WOP 0.9.6 / 2.63.0.9. Use `is_in_area(evt.areaId, player.pos.xz)`, not a `float3` or `(float3, string)`.

Do not commit game archives, `.woppatch` files, logs, saves, or local absolute paths to this branch.

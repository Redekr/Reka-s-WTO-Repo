# Agent guide for the WOP wiki branch

This branch is documentation-only. Do not treat it as a release branch.

## Query workflow

Before writing WOP or daScript code, query the index:

```powershell
py -3 wiki/tools/query.py <function-or-keyword>
py -3 wiki/tools/query.py --kind game --tag spawn
py -3 wiki/tools/query.py --kind patchloader --tag wop_patch
py -3 wiki/tools/query.py --exact <function>
py -3 wiki/tools/query.py --json <keyword>
```

Read `wiki/PITFALLS.md` for known traps. For native APIs, verify overloads against the actual WOP build; do not infer from the function name.

HUD marker display rules are documented in `wiki/game-api/hud-markers.md`; the nickname and vehicle/role fields are not merged into one label.

Target indication vs native Lock Target behavior, the mission-action target flags (`forceVisibleOnMap` / `forceLockTarget`), and the clone-group/`setNewTarget` diagnostics are documented in `wiki/game-api/target-locking.md`. Do not treat `unitSetIndication` alone as making a hidden ground target lockable.

To inspect a recent game failure, decode the newest log:

```powershell
py -3 wiki/tools/decode_clog.py --latest "client/.game_logs" --grep "failed to compile" --grep "error["
```

## Current known trap

`is_in_area` in WOP 0.9.6 / 2.63.0.9 accepts `(int areaId, float2 xz)` only:

```das
let footprint = player.pos.xz
if !is_in_area(evt.areaId, footprint)
```

See `wiki/game-api/is_in_area.md`. This fixed a compile failure that prevented player spawn in the 5.2.0 game patch.

## Sources

- `wtoffline_*`: `wiki/game-api/wtoffline-functions.md` and `wiki/data/game-functions.json`
- PatchLoader: `wiki/patchloader/` and `source/WOP-PatchLoader/3.0.0-26309/`
- Regeneration: `wiki/SOURCES.md`

Do not commit game archives, `.woppatch` binaries, logs, saves or local absolute paths to this branch.

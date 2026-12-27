# Sources and regeneration

## Versions used

- WOP: 0.9.6 / client 2.63.0.9
- WOP-PatchLoader: 3.0.0-26309
- Game archive snapshot: `client/game.vromfs.bin` with the 0.3.2 EC game patch
- WOP game functions: 141 `wtoffline_*` definitions from that archive
- PatchLoader functions: 84 functions parsed from `wop_patch.py` and `wop_profile.py`
- Native entries: maintained manually. Currently `is_in_area`, `call_mission_action`, `unitSetIndication`, `unitSetProperties`, `playerLockTarget`, `get_selectedTarget`, `getPlayerTargetPos`, `isPointOfInterestSet`, `isPointSettingMode`, and `mapPosToWorldPos`.

The target-indication, Lock Target, and mission-action notes in
`wiki/game-api/target-locking.md` were observed in OpenWT 1.0.1 / War Thunder
2.63.0.32 tests while the automatic function snapshot above uses WOP
0.9.6 / 2.63.0.9. Revalidate those fields and bindings against the target
build before copying the calls.

The game archive itself is not committed here. Only signatures, source member paths, line numbers, tags and curated pitfalls are stored.

## Regenerate game function signatures

From the repository root, with a local WOP 0.9.6 / 2.63.0.9 root and the WOP-PatchLoader directory:

```powershell
python wiki/tools/extract_game_functions.py `
  --game-root "<WOP-root>" `
  --archive "<path-to-game.vromfs.bin>" `
  --archive-label "client/game.vromfs.bin" `
  --loader "tools/WOP-PatchLoader"
```

If `--archive` is omitted, the script reads `<game-root>/client/game.vromfs.bin`. The WOP-PatchLoader must be able to parse the archive and the target root must pass its profile check.

Then rebuild the index and generated markdown:

```powershell
python wiki/tools/build_index.py
```

The build script reads:

- `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py`
- `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py`
- `wiki/data/game-functions.json`
- `wiki/data/native-functions.json`

and writes:

- `wiki/index.json`
- `wiki/game-api/wtoffline-functions.md`
- `wiki/patchloader/wop_patch.md`
- `wiki/patchloader/wop_profile.md`

## Verify queries

```powershell
python wiki/tools/query.py is_in_area
python wiki/tools/query.py --kind game --tag capture
python wiki/tools/query.py --kind patchloader --exact build_patch
```

Line numbers are tied to the archive snapshot. Regenerate after changing game patches.

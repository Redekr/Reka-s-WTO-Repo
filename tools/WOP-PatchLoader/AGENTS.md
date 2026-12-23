# Agent instructions — WOP-PatchLoader 3.0.0

Target: **WOP 0.9.6 / client 2.63.0.9**, tool version **3.0.0-26309**.

Read before editing:

- [README.md](README.md) — placement, commands and release contents
- [PATCH_SPEC.md](PATCH_SPEC.md) — `wop-patch/1` package and state format
- [DEV_GUIDE.md](DEV_GUIDE.md) — architecture, checks and constraints

## Rules

1. **Never test against the live game installation.** Copy the WOP root or use
   a fake root with the required `data/client-build.json`, `tools/`, `work/`,
   and `runtime/python`.
2. Record hashes before changing tools or archives:
   `client/gui.vromfs.bin`, `client/game.vromfs.bin`,
   `data/client-build.json`, and for ACES
   `data/client-base/2.63.0.9/aces.vromfs.bin`.
3. Do not delete or silently replace generated or user state:
   `baselines.json`, `patches.json`, `baselines/`, `backups/`, and
   `wop-root.txt`.
4. One process binds to one WOP root through `configure_root(root)`.
   Use a fresh process/loader directory when switching roots.
5. Only use trusted `.woppatch` files. Manifest hashes are integrity checks,
   not signatures.
6. `merge_patches()` is member-based. A patch may stack if its target member
   preimage matches; it must not silently restore another controller's
   members. Build patches from a real baseline, not from an already merged
   archive.
7. ACES is the exception to direct client writing: the managed file is
   `data/client-base/2.63.0.9/aces.vromfs.bin`; update `resourceBuild` and
   let `tools/rebuild_mod_resources.py` rebuild `client/aces.vromfs.bin`.
8. Installation/restore requires the game and Mod manager to be closed.
   Preserve backups and update `client-build.json` only after a successful
   write; restore on failure.
9. Release files in this directory have expected hashes in
   `verification.json`. Do not change README / Python / EXE / ZIP contents
   without rebuilding the corresponding artifact and updating verification.

## Checks after an edit

```powershell
# Use the game's runtime Python when editing/testing against a WOP tree
& "<WOP-root>\runtime\python\python.exe" -B -X utf8 wop_patch.py --help
& "<WOP-root>\runtime\python\python.exe" -B -X utf8 -m py_compile wop_patch.py wop_profile.py
.\wop_patch.cmd --project-root "<WOP-root>" profile
.\wop_patch.cmd verify --patch "<trusted.woppatch>"
.\wop_patch.cmd sync --archive gui --dry-run
.\WOP-PatchLoader.exe --smoke-gui
```

For GUI changes, rebuild with `build_gui.ps1`, run `--smoke-gui`, and update
`verification.json` when the release content changes. The current
`verification.json` is an isolated-copy test record; it does not claim game
acceptance or a successful live ACES rebuild.

## WOP_Main relationship

`WOP-project/WOP_Main` branch `m263` does not contain WOP-PatchLoader. Its
`Development/tools` directory contains only WOP_Main resource-build helpers
(`finish_resources.py`, `rebuild.py`, `rebuild_client.py`). Those are not a
source for this tool and must not be mixed into the PatchLoader release.

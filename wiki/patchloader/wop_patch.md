# `wop_patch` API

由 `source/WOP-PatchLoader/3.0.0-26309` 源码自动生成。
签名和文档字符串来自源码；调用前仍应确认当前加载器版本的实现。

## `now_utc`

```python
now_utc()
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:61`
- visibility: `public`

## `sha256_bytes`

```python
sha256_bytes(data: bytes) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:65`
- visibility: `public`

## `sha1_bytes`

```python
sha1_bytes(data: bytes) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:69`
- visibility: `public`

## `sha256_file`

```python
sha256_file(path: Path) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:73`
- visibility: `public`

## `configure_root`

```python
configure_root(root: Path, persist=False) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:85`
- visibility: `public`

Bind this process to one WOP tree, independently of cwd or installation depth.

## `find_project_root`

```python
find_project_root(explicit: str | None=None) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:105`
- visibility: `public`

## `game_profile`

```python
game_profile(game_root: Path | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:121`
- visibility: `public`

Detect WOP 0.9.5 vs WOP 0.9.5+ and expose archive path policy.

## `target_archive_path`

```python
target_archive_path(game_root: Path, archive: str, profile: dict | None=None) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:130`
- visibility: `public`

Path a patch should be built/applied against (ACES base on 0.9.5+).

## `setup_vromfs`

```python
setup_vromfs(root: Path)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:138`
- visibility: `public`

## `read_archive`

```python
read_archive(path: Path) -> ArchiveImage
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:188`
- visibility: `public`

## `_empty_baseline_state`

```python
_empty_baseline_state() -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:218`
- visibility: `private`

## `load_baseline_state`

```python
load_baseline_state() -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:222`
- visibility: `public`

## `save_baseline_state`

```python
save_baseline_state(state: dict)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:236`
- visibility: `public`

## `_baseline_record_path`

```python
_baseline_record_path(record: dict) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:249`
- visibility: `private`

## `get_baseline`

```python
get_baseline(archive: str, state: dict | None=None) -> dict | None
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:261`
- visibility: `public`

## `capture_baseline`

```python
capture_baseline(source: Path, archive: str | None=None, force: bool=False, project_root: Path | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:286`
- visibility: `public`

## `baseline_status`

```python
baseline_status(archive: str | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:350`
- visibility: `public`

## `_empty_patch_state`

```python
_empty_patch_state() -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:392`
- visibility: `private`

## `load_patch_state`

```python
load_patch_state() -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:396`
- visibility: `public`

## `save_patch_state`

```python
save_patch_state(state: dict)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:410`
- visibility: `public`

## `_archive_state`

```python
_archive_state(state: dict, archive: str, create: bool=False) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:423`
- visibility: `private`

## `_portable_patch_path`

```python
_portable_patch_path(path: Path) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:438`
- visibility: `private`

The version directory's parent is the shared patch path anchor.

## `_resolve_patch_path`

```python
_resolve_patch_path(value) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:447`
- visibility: `private`

## `_patch_record`

```python
_patch_record(path: Path, manifest: dict) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:454`
- visibility: `private`

## `discover_builtins`

```python
discover_builtins(archive: str | None=None) -> list[dict]
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:470`
- visibility: `public`

## `_builtin_map`

```python
_builtin_map(archive: str) -> dict[str, dict]
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:485`
- visibility: `private`

## `_builtin_disabled`

```python
_builtin_disabled(entry: dict) -> list[str]
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:489`
- visibility: `private`

## `_ensure_builtins`

```python
_ensure_builtins(entry: dict, archive: str, *, selected: list[Path] | None=None) -> list[dict]
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:494`
- visibility: `private`

Return builtin records and update enabled/disabled flags for an archive.

## `state_set_patches`

```python
state_set_patches(archive: str, patch_paths: list[Path]) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:533`
- visibility: `public`

## `state_enable`

```python
state_enable(archive: str, patch_paths: list[Path]) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:571`
- visibility: `public`

## `state_disable`

```python
state_disable(archive: str, ids: list[str] | None=None, patch_paths: list[Path] | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:605`
- visibility: `public`

## `state_show`

```python
state_show(archive: str | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:634`
- visibility: `public`

## `_quirrel_string`

```python
_quirrel_string(value) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:670`
- visibility: `private`

## `build_patch_metadata`

```python
build_patch_metadata(records: list[dict]) -> bytes
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:677`
- visibility: `public`

## `write_patch_status`

```python
write_patch_status(project_root: Path | None=None) -> None
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:694`
- visibility: `public`

Write the dynamic status file read by the in-game patch-info page.

This file is intentionally outside VROMFS so enabling/disabling patches
updates the page without rebuilding any archive.

## `_check_output`

```python
_check_output(output, project_root, game_root=None)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:758`
- visibility: `private`

## `sync_archive`

```python
sync_archive(archive: str, output_path: Path | None=None, *, install: bool=False, game_root: Path | None=None, project_root: Path | None=None, force: bool=False, dry_run: bool=False, work_tree: Path | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:768`
- visibility: `public`

## `safe_member_path`

```python
safe_member_path(name: str) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:877`
- visibility: `public`

## `safe_package_path`

```python
safe_package_path(name: str) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:890`
- visibility: `public`

Validate a non-VROMFS ZIP entry such as README.md.

Package docs may use uppercase, unlike VROMFS member paths, but still
may not escape the archive root.

## `pack_archive`

```python
pack_archive(base: ArchiveImage, members: dict[str, bytes], output: Path, archive_name: str=DEFAULT_ARCHIVE, work_tree: Path | None=None) -> ArchiveImage
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:906`
- visibility: `public`

## `archive_name_from_path`

```python
archive_name_from_path(path: Path) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:962`
- visibility: `public`

## `load_manifest_from_zip`

```python
load_manifest_from_zip(package: Path) -> tuple[dict, zipfile.ZipFile]
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:969`
- visibility: `public`

## `validate_manifest`

```python
validate_manifest(manifest: dict)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:990`
- visibility: `public`

## `read_payload`

```python
read_payload(z: zipfile.ZipFile, op: dict) -> bytes
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1025`
- visibility: `public`

## `_read_readme_entry`

```python
_read_readme_entry(z: zipfile.ZipFile, manifest: dict) -> dict | None
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1040`
- visibility: `private`

## `verify_package`

```python
verify_package(package: Path) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1061`
- visibility: `public`

## `read_patch_readme`

```python
read_patch_readme(package: Path) -> str | None
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1074`
- visibility: `public`

## `build_patch`

```python
build_patch(base_path: Path, target_path: Path, out_path: Path, *, patch_id: str, name: str, version: str, description: str='', strict_archive: bool=False, archive_name_override: str | None=None, readme_path: Path | None=None, builtin: bool=False) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1084`
- visibility: `public`

## `merge_patches`

```python
merge_patches(base_path: Path, patch_paths: list[Path], output_path: Path | None, *, install: bool=False, game_root: Path | None=None, project_root: Path | None=None, force: bool=False, work_tree: Path | None=None, dry_run: bool=False, extra_members: dict[str, bytes] | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1218`
- visibility: `public`

## `_copy_replace`

```python
_copy_replace(source: Path, target: Path)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1384`
- visibility: `private`

Copy a file through a sibling temp and replace; handles read-only targets.

## `install_aces_base_plus`

```python
install_aces_base_plus(source: Path, game_root: Path, *, force: bool=False) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1407`
- visibility: `public`

Install a patched base-aces archive and run the official rebuild.

client/aces.vromfs.bin is a build product on WOP 0.9.5+.  Writing it
directly is undone by tools/rebuild_mod_resources.py; the durable target is
data/client-base/<version>/aces.vromfs.bin plus the client-build pin.

## `install_archive_file`

```python
install_archive_file(source: Path, archive_name: str, game_root: Path, *, force: bool=False) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1495`
- visibility: `public`

## `adopt_archive`

```python
adopt_archive(archive: str, game_root: Path, source: Path | None=None, project_root: Path | None=None) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1546`
- visibility: `public`

## `cmd_adopt`

```python
cmd_adopt(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1581`
- visibility: `public`

## `file_is_locked`

```python
file_is_locked(path: Path) -> bool
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1594`
- visibility: `public`

## `newest_log_age`

```python
newest_log_age(game_root: Path)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1619`
- visibility: `public`

## `update_client_manifest`

```python
update_client_manifest(path: Path, archive_name: str, new_hash: str, profile: dict | None=None)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1633`
- visibility: `public`

## `cmd_build`

```python
cmd_build(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1651`
- visibility: `public`

## `cmd_inspect`

```python
cmd_inspect(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1675`
- visibility: `public`

## `cmd_profile`

```python
cmd_profile(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1680`
- visibility: `public`

## `cmd_apply`

```python
cmd_apply(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1699`
- visibility: `public`

## `cmd_baseline`

```python
cmd_baseline(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1749`
- visibility: `public`

## `cmd_state`

```python
cmd_state(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1771`
- visibility: `public`

## `cmd_enable`

```python
cmd_enable(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1785`
- visibility: `public`

## `cmd_disable`

```python
cmd_disable(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1796`
- visibility: `public`

## `cmd_sync`

```python
cmd_sync(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1807`
- visibility: `public`

## `restore_all_baselines`

```python
restore_all_baselines(game_root: Path, *, project_root: Path | None=None, dry_run: bool=False) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1823`
- visibility: `public`

Clear every enabled patch and restore all captured baselines.

GUI and game are restored by copying their baseline archives.  On WOP
0.9.5+ ACES is restored through its base-aces baseline and the normal
official rebuild.  A snapshot of the current client archives, base-aces,
manifest and WOP state is kept so a failed multi-archive restore can be
rolled back as one operation.

## `cmd_restore_baselines`

```python
cmd_restore_baselines(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1940`
- visibility: `public`

## `cmd_verify`

```python
cmd_verify(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1952`
- visibility: `public`

## `cmd_readme`

```python
cmd_readme(args)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1966`
- visibility: `public`

## `main`

```python
main(argv=None)
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_patch.py:1973`
- visibility: `public`

# `wop_profile` API

由 `source/WOP-PatchLoader/3.0.0-26309` 源码自动生成。
签名和文档字符串来自源码；调用前仍应确认当前加载器版本的实现。

## `now_utc`

```python
now_utc() -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:42`
- visibility: `public`

## `sha256_file`

```python
sha256_file(path: Path) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:46`
- visibility: `public`

## `load_manifest`

```python
load_manifest(game_root: Path) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:55`
- visibility: `public`

## `save_manifest`

```python
save_manifest(game_root: Path, data: dict) -> None
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:68`
- visibility: `public`

## `_safe_base_path`

```python
_safe_base_path(game_root: Path, relative: str) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:81`
- visibility: `private`

## `detect_profile`

```python
detect_profile(game_root: Path) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:98`
- visibility: `public`

Accept only the 26309 resource-build layout; never fall back to client ACES.

## `archive_path`

```python
archive_path(game_root: Path, archive: str, profile: dict | None=None) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:144`
- visibility: `public`

Path a VROMFS patch should be built/applied against for an archive.

## `installed_path`

```python
installed_path(game_root: Path, archive: str) -> Path
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:154`
- visibility: `public`

Actually loaded client archive path.

## `manifest_key`

```python
manifest_key(archive: str) -> str
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:159`
- visibility: `public`

## `update_manifest_archive`

```python
update_manifest_archive(manifest: dict, archive: str, new_sha256: str) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:166`
- visibility: `public`

Update one archive field, preserving all other client-build data.

For ACES on 0.9.5+ this updates resourceBuild.baseAcesSHA256 (the source of
the official rebuild) rather than the installed acesSHA256.

## `verify_manifest_archive`

```python
verify_manifest_archive(manifest: dict, archive: str, expected_sha256: str) -> None
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:186`
- visibility: `public`

## `resource_lock_busy`

```python
resource_lock_busy(game_root: Path) -> bool
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:196`
- visibility: `public`

Probe the official rebuild lock without relying on file existence.

msvcrt.locking() leaves the 1-byte lock file behind after a process exits;
only a successful non-blocking lock proves that no rebuild is active.

## `official_rebuild`

```python
official_rebuild(game_root: Path, *, timeout: int=600) -> dict
```

- source: `source/WOP-PatchLoader/3.0.0-26309/wop_profile.py:219`
- visibility: `public`

Run the game's official ACES rebuild from the current base archive.

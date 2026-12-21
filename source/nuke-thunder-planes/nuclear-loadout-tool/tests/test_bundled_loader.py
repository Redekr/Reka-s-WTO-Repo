"""Regression tests for the bundled WOP-PatchLoader."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class BundledLoaderTests(unittest.TestCase):
    def test_bundled_loader_is_complete(self):
        for name in ("wop_patch.py", "wop_profile.py", "WOP-PatchLoader.exe",
                     "WOP-CLI.exe", "README.md"):
            self.assertTrue((core.BUNDLED_LOADER_DIR / name).is_file(), name)

    def test_state_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            default = core._state_dir(root)
            self.assertEqual(default, root / 'data' / 'WOP-PatchLoader' / core.LOADER_VERSION)
            self.assertFalse(list(root.iterdir()))
            old = root / 'old' / 'WOP-PatchLoader' / core.LOADER_VERSION
            old.mkdir(parents=True)
            (old / 'patches.json').write_bytes(b'{}')
            self.assertEqual(core._state_dir(root), old)
            self.assertFalse((old / 'wop_patch.py').exists())
            default.mkdir(parents=True)
            (default / 'baselines.json').write_bytes(b'{}')
            with self.assertRaises(ValueError):
                core._state_dir(root)
            self.assertEqual(core._state_dir(root, old), old)


if __name__ == "__main__":
    unittest.main()

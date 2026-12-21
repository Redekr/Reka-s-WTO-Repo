"""Library wm/lo id rename tests (no game/WOP needed)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class LibraryRenameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.saved = (
            core.LIB_DIR, core.LIB_WEAPONS_DIR, core.LIB_WEAPON_FILES,
            core.LIB_LOADOUTS_DIR, core.DEPLOYMENT_FILE, core.WORK_DIR,
        )
        core.LIB_DIR = root / "library"
        core.LIB_WEAPONS_DIR = core.LIB_DIR / "weapons"
        core.LIB_WEAPON_FILES = core.LIB_WEAPONS_DIR / "files"
        core.LIB_LOADOUTS_DIR = core.LIB_DIR / "loadouts"
        core.WORK_DIR = root / "runtime"
        core.DEPLOYMENT_FILE = root / "deployment.json"
        core._lib_dirs()
        self._write_initial()

    def tearDown(self):
        (
            core.LIB_DIR, core.LIB_WEAPONS_DIR, core.LIB_WEAPON_FILES,
            core.LIB_LOADOUTS_DIR, core.DEPLOYMENT_FILE, core.WORK_DIR,
        ) = self.saved
        self.tmp.cleanup()

    def _write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _write_initial(self):
        self.wm = {"id": "wm_old", "name": "旧挂载", "baseWeapon": "", "bindings": [], "variant": {"enabled": False}}
        self.lo = {
            "id": "lo_old", "name": "旧方案", "unit": "q_5a", "row": "q_5a_tool_nt",
            "mounts": [{"slot": 1, "weapon": "x.blk", "libraryId": "wm_old"}],
        }
        self._write(core.LIB_WEAPONS_DIR / "wm_old.json", self.wm)
        self._write(core.LIB_LOADOUTS_DIR / "lo_old.json", self.lo)
        items = [{"kind": "loadout", "id": "lo_old"}, {"kind": "mount", "id": "wm_old"}]
        self._write(core.DEPLOYMENT_FILE, {"schema": core.QUEUE_SCHEMA, "items": items})
        self.applied_path = core._queue_applied_path()
        applied = {
            "schema": "nuclear-loadout-queue-state/1",
            "items": [dict(x) for x in items],
            "contentHash": core._queue_content_hash(items),
            "info": {"items": [dict(x) for x in items]},
        }
        self._write(self.applied_path, applied)

    def _applied(self):
        return json.loads(self.applied_path.read_text("utf-8"))

    def test_rename_wm_updates_files_scoped_refs_and_clean_hash(self):
        r = core.library_rename("mount", "wm_old", "custom")
        self.assertEqual(r["newId"], "wm_custom")
        self.assertFalse((core.LIB_WEAPONS_DIR / "wm_old.json").exists())
        self.assertTrue((core.LIB_WEAPONS_DIR / "wm_custom.json").exists())
        wm = json.loads((core.LIB_WEAPONS_DIR / "wm_custom.json").read_text("utf-8"))
        self.assertEqual(wm["id"], "wm_custom")
        lo = json.loads((core.LIB_LOADOUTS_DIR / "lo_old.json").read_text("utf-8"))
        self.assertEqual(lo["mounts"][0]["libraryId"], "wm_custom")
        dep = json.loads(core.DEPLOYMENT_FILE.read_text("utf-8"))
        self.assertIn({"kind": "mount", "id": "wm_custom"}, dep["items"])
        applied = self._applied()
        self.assertIn({"kind": "mount", "id": "wm_custom"}, applied["items"])
        self.assertIn({"kind": "mount", "id": "wm_custom"}, applied["info"]["items"])
        self.assertEqual(applied["contentHash"], core._queue_content_hash(dep["items"]))
        self.assertTrue(r["appliedHashUpdated"])

    def test_rename_wm_updates_whole_loadout_library_refs(self):
        lo = dict(self.lo)
        lo["whole"] = {
            "preset": "q_5a_whole_tool_nt",
            "replacements": [{"targetWeapon": "x.blk", "libraryId": "wm_old"}],
        }
        self._write(core.LIB_LOADOUTS_DIR / "lo_old.json", lo)
        core.library_rename("mount", "wm_old", "custom")
        updated = json.loads((core.LIB_LOADOUTS_DIR / "lo_old.json").read_text("utf-8"))
        self.assertEqual(updated["whole"]["replacements"][0]["libraryId"], "wm_custom")

    def test_rename_lo_auto_prefix_and_queue(self):
        r = core.library_rename("loadout", "lo_old", "new")
        self.assertEqual(r["newId"], "lo_new")
        self.assertTrue((core.LIB_LOADOUTS_DIR / "lo_new.json").exists())
        dep = json.loads(core.DEPLOYMENT_FILE.read_text("utf-8"))
        self.assertIn({"kind": "loadout", "id": "lo_new"}, dep["items"])
        applied = self._applied()
        self.assertIn({"kind": "loadout", "id": "lo_new"}, applied["items"])
        self.assertEqual(applied["contentHash"], core._queue_content_hash(dep["items"]))

    def test_prefix_not_duplicated(self):
        r = core.library_rename("mount", "wm_old", "wm_new")
        self.assertEqual(r["newId"], "wm_new")
        r2 = core.library_rename("loadout", "lo_old", "lo_lo_x")
        self.assertEqual(r2["newId"], "lo_lo_x")

    def test_invalid_and_duplicate_ids_rejected(self):
        with self.assertRaisesRegex(ValueError, "只能"):
            core.library_rename("mount", "wm_old", "bad-id")
        with self.assertRaisesRegex(ValueError, "只能"):
            core.library_rename("mount", "wm_old", "wm_")
        self._write(core.LIB_WEAPONS_DIR / "wm_taken.json", {"id": "wm_taken"})
        with self.assertRaisesRegex(ValueError, "已存在"):
            core.library_rename("mount", "wm_old", "wm_taken")

    def test_dirty_hash_is_not_cleared(self):
        applied = self._applied()
        applied["contentHash"] = "stale"
        self._write(self.applied_path, applied)
        r = core.library_rename("mount", "wm_old", "wm_x")
        self.assertFalse(r["appliedHashUpdated"])
        self.assertEqual(self._applied()["contentHash"], "stale")

    def test_auto_ids_do_not_double_prefix(self):
        wm = core.weapon_mount_new({"name": "wm_my_mount"})["mount"]
        self.assertEqual(wm["id"], "wm_my_mount")
        lo = core.loadout_new({"name": "lo_my_scheme", "unit": "q_5a"})["loadout"]
        self.assertEqual(lo["id"], "lo_my_scheme")


if __name__ == "__main__":
    unittest.main()

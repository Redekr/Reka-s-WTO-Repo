"""Draft wm/lo creation and queue-guard regression tests (no game/WOP needed)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.saved = (
            core.LIB_DIR, core.LIB_WEAPONS_DIR, core.LIB_WEAPON_FILES,
            core.LIB_LOADOUTS_DIR, core.DEPLOYMENT_FILE,
        )
        core.LIB_DIR = root / "library"
        core.LIB_WEAPONS_DIR = core.LIB_DIR / "weapons"
        core.LIB_WEAPON_FILES = core.LIB_WEAPONS_DIR / "files"
        core.LIB_LOADOUTS_DIR = core.LIB_DIR / "loadouts"
        core.DEPLOYMENT_FILE = root / "deployment.json"
        core._lib_dirs()

    def tearDown(self):
        (
            core.LIB_DIR, core.LIB_WEAPONS_DIR, core.LIB_WEAPON_FILES,
            core.LIB_LOADOUTS_DIR, core.DEPLOYMENT_FILE,
        ) = self.saved
        self.tmp.cleanup()

    def test_new_weapon_mount_is_immediately_listed_as_draft(self):
        first = core.weapon_mount_new({})["mount"]
        second = core.weapon_mount_new({})["mount"]
        self.assertEqual(first["id"], "wm_new_1")
        self.assertEqual(first["name"], "新武器挂载 1")
        self.assertTrue(first["draft"])
        self.assertEqual(second["id"], "wm_new_2")
        rows = core.weapon_mount_list()["mounts"]
        self.assertEqual([r["id"] for r in rows], ["wm_new_1", "wm_new_2"])
        self.assertTrue(all(r["draft"] for r in rows))

    def test_new_loadout_draft_requires_and_keeps_unit(self):
        with self.assertRaisesRegex(ValueError, "请先选择机型"):
            core.loadout_new({})
        lo = core.loadout_new({"unit": "q_5a", "unitName": "强-5I"})["loadout"]
        self.assertEqual(lo["id"], "lo_new_1")
        self.assertEqual(lo["unit"], "q_5a")
        self.assertEqual(lo["row"], "q_5a_tool_nt")
        self.assertTrue(lo["draft"])
        rows = core.loadout_list()["loadouts"]
        self.assertTrue(rows[0]["draft"])

    def test_new_loadout_default_rows_are_unique(self):
        first = core.loadout_new({"unit": "q_5a", "unitName": "强-5I"})["loadout"]
        second = core.loadout_new({"unit": "q_5a", "unitName": "强-5I"})["loadout"]
        self.assertEqual(first["row"], "q_5a_tool_nt")
        self.assertEqual(second["row"], "q_5a_tool_2_nt")

    def test_saved_loadout_rows_are_normalized_and_unique(self):
        mounts = [{"slot": 1, "weapon": "x.blk"}]
        first = core.loadout_save({
            "name": "row-one", "unit": "q_5a", "row": "custom",
            "mounts": mounts,
        })["loadout"]
        second = core.loadout_save({
            "name": "row-two", "unit": "q_5a", "row": "custom",
            "mounts": mounts,
        })["loadout"]
        self.assertEqual(first["row"], "custom_nt")
        self.assertEqual(second["row"], "custom_2_nt")

    def test_queue_rejects_draft_mount_and_loadout(self):
        core.weapon_mount_new({})
        core.loadout_new({"unit": "q_5a"})
        with self.assertRaisesRegex(ValueError, "草稿武器挂载"):
            core.queue_save({"items": [{"kind": "mount", "id": "wm_new_1"}]})
        with self.assertRaisesRegex(ValueError, "草稿挂载方案"):
            core.queue_save({"items": [{"kind": "loadout", "id": "lo_new_1"}]})


if __name__ == "__main__":
    unittest.main()

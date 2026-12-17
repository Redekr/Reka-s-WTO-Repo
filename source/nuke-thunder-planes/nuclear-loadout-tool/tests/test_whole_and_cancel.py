"""Whole-aircraft loadout persistence and lossless-stop unit tests."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


WHOLE = {
    "preset": "tu-4_china_4xfab3000",
    "presetFile": "gamedata/flightModels/weaponPresets/tu-4_china_4xfab3000.blk",
    "replacements": [{
        "targetWeapon": "gamedata/weapons/bombguns/cn_gp_3000_2.blk",
        "weapon": "gamedata/weapons/bombguns/us_b28.blk",
        "variant": {"enabled": True, "name": "rdk_b41_variant", "yield": 25000.0},
        "libraryId": "wm_b41",
        "label": "B-41 25Mt",
    }],
}


class WholeLoadoutStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.saved = (core.LIB_DIR, core.LIB_WEAPONS_DIR, core.LIB_WEAPON_FILES,
                      core.LIB_LOADOUTS_DIR, core.DEPLOYMENT_FILE)
        core.LIB_DIR = root / "library"
        core.LIB_WEAPONS_DIR = core.LIB_DIR / "weapons"
        core.LIB_WEAPON_FILES = core.LIB_WEAPONS_DIR / "files"
        core.LIB_LOADOUTS_DIR = core.LIB_DIR / "loadouts"
        core.DEPLOYMENT_FILE = root / "deployment.json"
        core._lib_dirs()

    def tearDown(self):
        (core.LIB_DIR, core.LIB_WEAPONS_DIR, core.LIB_WEAPON_FILES,
         core.LIB_LOADOUTS_DIR, core.DEPLOYMENT_FILE) = self.saved
        self.tmp.cleanup()

    def test_save_whole_loadout_without_slot_mounts(self):
        lo = core.loadout_save({
            "name": "图-4 整机方案", "unit": "tu_4_china",
            "row": "tu-4_china_4xfab3000", "label": "图-4 4×B41",
            "mounts": [], "whole": WHOLE,
        })["loadout"]
        self.assertEqual(lo["mounts"], [])
        self.assertEqual(lo["whole"]["preset"], "tu-4_china_4xfab3000")
        self.assertEqual(lo["whole"]["replacements"][0]["libraryId"], "wm_b41")
        rows = core.loadout_list()["loadouts"]
        self.assertEqual(rows[0]["whole"], True)
        self.assertEqual(rows[0]["wholePreset"], "tu-4_china_4xfab3000")
        self.assertEqual(rows[0]["mountCount"], 1)
        copied = core.loadout_copy(lo["id"], "图-4 整机副本")["loadout"]
        self.assertNotEqual(copied["id"], lo["id"])
        self.assertEqual(copied["whole"]["preset"], "tu-4_china_4xfab3000")
        self.assertEqual(copied["mounts"], [])

    def test_reject_empty_or_mixed_scheme(self):
        with self.assertRaisesRegex(ValueError, "至少需要"):
            core.loadout_save({"name": "空", "unit": "tu_4_china", "mounts": []})
        with self.assertRaisesRegex(ValueError, "不能同时"):
            core.loadout_save({
                "name": "混合", "unit": "tu_4_china", "mounts": [
                    {"slot": 1, "weapon": "gamedata/weapons/bombguns/us_b28.blk"}
                ], "whole": WHOLE,
            })
        with self.assertRaisesRegex(ValueError, "至少需要一个武器替换项"):
            core.loadout_save({
                "name": "坏整机", "unit": "tu_4_china", "mounts": [],
                "whole": {"preset": "tu-4_china_4xfab3000", "replacements": []},
            })


class LosslessStopTests(unittest.TestCase):
    def test_check_cancel_uses_flag_file(self):
        old = core.CANCEL_FILE
        try:
            with tempfile.TemporaryDirectory() as td:
                flag = Path(td) / "cancel.flag"
                core.CANCEL_FILE = flag
                core.check_cancel()  # no flag: no exception
                flag.write_text("stop\n", encoding="utf-8")
                with self.assertRaises(core.Cancelled):
                    core.check_cancel()
                flag.unlink()
                core.check_cancel()
        finally:
            core.CANCEL_FILE = old

    def test_whole_gui_label_patch(self):
        base = {"scripts/weaponry/weaponryvisual.nut": (
            "function f() {\n"
            "  if (isBulletsWithoutTracer(unit, visualItem))\n"
            "    return\n"
            "}\n"
        ).encode("utf-8")}
        out = core._build_whole_gui_members(base, "tu-4_china_4xfab3000", "图-4 4×B41")
        self.assertIn('visualItem?.name == "tu-4_china_4xfab3000"', out)
        self.assertIn('res.nameText = "图-4 4×B41"', out)
        self.assertEqual(core.brace_balance(out), 0)


if __name__ == "__main__":
    unittest.main()

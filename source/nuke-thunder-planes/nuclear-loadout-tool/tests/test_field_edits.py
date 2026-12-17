"""Full BLK field parse/edit/validation tests (no game needed)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


ROCKET = '''"rocketGun":b = true
"rocket" {
  "mass":r = 100
  "explosiveType":t = "hbx"
  "explosiveMass":r = 8.7
  "iconType":t = "missile_air_to_air"
  "nested" {
    "radius":r = 5
  }
}
'''

BOMB = '''"bombGun":b = true
"bomb" {
  "mass":r = 240.9
  "explosiveType":t = "comp_h6"
  "explosiveMass":r = 100
  "bulletType":t = "he_bomb"
  "iconType":t = "bombs_middle"
}
'''


class FieldEditTests(unittest.TestCase):
    def test_parse_lists_all_fields_and_nested_paths(self):
        doc = core.parse_blk_fields(ROCKET)
        idents = [f["ident"] for f in doc["fields"]]
        self.assertEqual(idents, [
            "rocketGun", "rocket.mass", "rocket.explosiveType",
            "rocket.explosiveMass", "rocket.iconType", "rocket.nested.radius",
        ])
        em = next(f for f in doc["fields"] if f["ident"] == "rocket.explosiveMass")
        self.assertEqual((em["type"], em["value"]), ("r", "8.7"))
        blocks = {b["path"] for b in doc["blocks"]}
        self.assertIn(("rocket",), blocks)
        self.assertIn(("rocket", "nested"), blocks)

    def test_set_delete_add(self):
        edits = {
            "rocket.explosiveMass": {"action": "set", "type": "r", "value": "1000"},
            "rocket.explosiveType": {"action": "delete"},
            "rocket.nested.radius": {"action": "set", "type": "r", "value": "99"},
            "rocket.hitPowerMult": {"action": "set", "type": "r", "value": "1"},
            "rocket.nested.extra": {"action": "set", "type": "t", "value": "abc"},
        }
        text = core.apply_field_edits(ROCKET, edits)
        doc = core.parse_blk_fields(text)
        by = {f["ident"]: f for f in doc["fields"]}
        self.assertEqual(by["rocket.explosiveMass"]["value"], "1000")
        self.assertNotIn("rocket.explosiveType", by)
        self.assertEqual(by["rocket.nested.radius"]["value"], "99")
        self.assertEqual(by["rocket.hitPowerMult"]["value"], "1")
        self.assertEqual(by["rocket.nested.extra"]["value"], "abc")
        self.assertEqual(core.brace_balance(text), 0)

    def test_field_edits_apply_last_after_nuclear_conversion(self):
        text, applied = core.apply_variant(
            BOMB, "bombguns",
            {
                "enabled": True, "nuclearConversion": True, "yield": 30,
                "fieldEdits": {
                    "bomb.explosiveMass": {"action": "set", "type": "r", "value": "1000"},
                    "bomb.hitPowerMult": {"action": "set", "type": "r", "value": "2"},
                    "bomb.weaponDamage": {"action": "delete"},
                },
            },
        )
        self.assertEqual(applied["fieldEdits"], 3)
        doc = core.parse_blk_fields(text)
        by = {f["ident"]: f for f in doc["fields"]}
        self.assertEqual(by["bomb.yield"]["value"], "30")
        self.assertEqual(by["bomb.explosiveMass"]["value"], "1000")
        self.assertEqual(by["bomb.hitPowerMult"]["value"], "2")
        self.assertNotIn("bomb.explosiveType", by)

    def test_value_validation(self):
        self.assertEqual(core.validate_blk_field_value("b", "yes"), "true")
        self.assertEqual(core.validate_blk_field_value("p2", "1, 50"), "1, 50")
        self.assertEqual(core.validate_blk_field_value("t", "a b"), "a b")
        with self.assertRaisesRegex(ValueError, "布尔"):
            core.validate_blk_field_value("b", "maybe")
        with self.assertRaisesRegex(ValueError, "2 个"):
            core.validate_blk_field_value("p2", "1")
        with self.assertRaisesRegex(ValueError, "浮点"):
            core.validate_blk_field_value("r", "abc")

    def test_delete_then_readd_and_missing_blocks(self):
        edits = {"rocket.explosiveType": {"action": "delete"}}
        t1 = core.apply_field_edits(ROCKET, edits)
        self.assertNotIn('"explosiveType"', t1)
        t2 = core.apply_field_edits(t1, {
            "rocket.explosiveType": {"action": "set", "type": "t", "value": "octol"},
        })
        self.assertIn('"explosiveType":t = "octol"', t2)
        with self.assertRaisesRegex(ValueError, "父块不存在"):
            core.apply_field_edits(ROCKET, {
                "noSuchBlock.x": {"action": "set", "type": "r", "value": "1"},
            })


class LoadoutCopyTests(unittest.TestCase):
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

    def test_loadout_copy_gets_new_id_and_same_mounts(self):
        src = core.loadout_save({
            "name": "方案 A", "unit": "q_5a", "row": "q_5a_tool_nt",
            "mounts": [{"slot": 1, "weapon": "x.blk", "libraryId": "wm_x"}],
            "label": "方案 A", "_options": {"stripReqModification": True},
        })["loadout"]
        copied = core.loadout_copy(src["id"], "方案 A 副本")["loadout"]
        self.assertNotEqual(copied["id"], src["id"])
        self.assertEqual(copied["name"], "方案 A 副本")
        self.assertEqual(copied["mounts"], src["mounts"])
        self.assertEqual(copied["unit"], src["unit"])
        self.assertTrue((core.LIB_LOADOUTS_DIR / f"{copied['id']}.json").exists())
        # Copy again with the same name -> unique id.
        again = core.loadout_copy(src["id"], "方案 A 副本")["loadout"]
        self.assertNotEqual(again["id"], copied["id"])


if __name__ == "__main__":
    unittest.main()

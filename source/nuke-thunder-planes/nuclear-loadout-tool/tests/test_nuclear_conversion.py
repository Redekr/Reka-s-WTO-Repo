"""Conventional -> nuclear warhead conversion tests (pure BLK helpers)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


BOMB = '''"bombGun":b = true
"bomb" {
  "mass":r = 240.9
  "explosiveType":t = "comp_h6"
  "explosiveMass":r = 100
  "bulletType":t = "he_bomb"
  "iconType":t = "bombs_middle"
  "explosionEffect":t = "hit_bomb"
}
'''

ROCKET = '''"rocketGun":b = true
"rocket" {
  "mass":r = 930
  "explosiveType":t = "tgaf_5m"
  "explosiveMass":r = 119
  "bulletType":t = "rocket_tank"
  "iconType":t = "missile_air_to_uni_large"
  "explosionEffect":t = "explosion_midair_rocket_big"
}
'''


class NuclearConversionTests(unittest.TestCase):
    def test_bomb_conversion(self):
        text, applied = core.apply_variant(
            BOMB, "bombguns",
            {"enabled": True, "nuclearConversion": True, "yield": 30, "label": "Nuke"},
        )
        self.assertTrue(applied["nuclearConversion"])
        self.assertRegex(text, r'"yield":r\s*=\s*30\b')
        self.assertNotIn('"explosiveType"', text)
        self.assertNotIn('"explosiveMass"', text)
        self.assertNotIn('"explosionEffect"', text)
        self.assertRegex(text, r'"iconType":t\s*=\s*"bombs_heavy_middle_nuke"')
        self.assertIn('"proximityFuse" {', text)
        self.assertRegex(text, r'"hasProximityFuse":b\s*=\s*true')
        self.assertRegex(text, r'"nearHitPower":p2\s*=\s*1, 50')
        self.assertRegex(text, r'"mass":r\s*=\s*240\.9')
        self.assertEqual(core.brace_balance(text), 0)

    def test_rocket_conversion_keeps_mass_and_icon_scale(self):
        text, applied = core.apply_variant(
            ROCKET, "rocketguns",
            {"enabled": True, "nuclearConversion": True, "yield": 5, "label": "Nuke"},
        )
        self.assertTrue(applied["nuclearConversion"])
        self.assertRegex(text, r'"yield":r\s*=\s*5\b')
        self.assertNotIn('"explosiveType"', text)
        self.assertNotIn('"explosiveMass"', text)
        self.assertRegex(text, r'"iconType":t\s*=\s*"bombs_large_nuke"')
        self.assertRegex(text, r'"nearArmorPower":p2\s*=\s*50, 50')
        self.assertRegex(text, r'"mass":r\s*=\s*930')
        self.assertRegex(text, r'"bulletType":t\s*=\s*"he_bomb"')
        self.assertEqual(core.brace_balance(text), 0)

    def test_conversion_requires_yield_and_supported_folder(self):
        with self.assertRaisesRegex(ValueError, "必须填写当量"):
            core.apply_variant(BOMB, "bombguns", {"nuclearConversion": True})
        with self.assertRaisesRegex(ValueError, "仅支持"):
            core.apply_variant(BOMB, "containers", {"nuclearConversion": True, "yield": 30})
        with self.assertRaisesRegex(ValueError, "缺少 bomb"):
            core.apply_variant('"iconType":t = "x"\n', "bombguns", {"nuclearConversion": True, "yield": 30})

    def test_non_conversion_still_rejects_missing_yield_field(self):
        with self.assertRaisesRegex(ValueError, "没有 yield"):
            core.apply_variant(ROCKET, "rocketguns", {"yield": 30})

    def test_rocket_damage_scales_with_yield(self):
        self.assertEqual(core.default_damage(5, "rocketguns"), 200000)
        self.assertEqual(core.default_damage(30, "rocketguns"), 1200000)
        self.assertEqual(core.default_damage(400, "rocketguns"), 16000000)
        self.assertEqual(core.default_damage(1450, "rocketguns"), 58000000)
        self.assertEqual(core.nuclear_icon_for(5), "bombs_large_nuke")
        self.assertEqual(core.nuclear_icon_for(400), "bombs_heavy_nuke")


if __name__ == "__main__":
    unittest.main()

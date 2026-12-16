"""Regression tests for pure BLK editing helpers (no game/WOP needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class ApplyVariantTests(unittest.TestCase):
    BASE = (
        '"proximityFuse" {\n'
        '  "radius":r = 45\n'
        '  "timeOut":r = 10\n'
        '}\n'
        '"yield":r = 35\n'
    )

    def test_radius_and_timeout_can_both_change(self):
        text, applied = core.apply_variant(
            self.BASE, "bombguns", {"radius": 400, "timeOut": 5}
        )
        self.assertEqual(applied["radius"], 400.0)
        self.assertEqual(applied["timeOut"], 5.0)
        self.assertRegex(text, r'"radius":r\s*=\s*400\b')
        self.assertRegex(text, r'"timeOut":r\s*=\s*5\b')

    def test_timeout_only(self):
        text, applied = core.apply_variant(self.BASE, "bombguns", {"timeOut": 25})
        self.assertEqual(applied, {"timeOut": 25.0})
        self.assertRegex(text, r'"radius":r\s*=\s*45\b')
        self.assertRegex(text, r'"timeOut":r\s*=\s*25\b')

    def test_radius_only(self):
        text, applied = core.apply_variant(self.BASE, "bombguns", {"radius": 400})
        self.assertEqual(applied, {"radius": 400.0})
        self.assertRegex(text, r'"radius":r\s*=\s*400\b')
        self.assertRegex(text, r'"timeOut":r\s*=\s*10\b')

    def test_missing_proximity_fuse_is_reported(self):
        with self.assertRaisesRegex(ValueError, "没有 proximityFuse"):
            core.apply_variant('"yield":r = 35\n', "bombguns", {"radius": 400})

    def test_yield_change_still_works(self):
        text, applied = core.apply_variant(self.BASE, "bombguns", {"yield": 150})
        self.assertEqual(applied["yield"], 150.0)
        self.assertRegex(text, r'"yield":r\s*=\s*150\b')


if __name__ == "__main__":
    unittest.main()

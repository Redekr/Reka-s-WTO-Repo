"""Field-value catalog registry/cache tests (no game needed)."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class FieldCatalogTests(unittest.TestCase):
    def test_required_specs_exist(self):
        by_id = {s["id"]: s for s in core.VALUE_CATALOG_SPECS}
        for ident in ("yield", "explosiveType", "explosiveMass", "guidanceType",
                      "explosionEffect", "groundCollisionEffect", "waterCollisionEffect"):
            self.assertIn(ident, by_id)
            self.assertTrue(by_id[ident].get("keys"))
            self.assertTrue(by_id[ident].get("paths"))
            self.assertTrue(by_id[ident].get("label"))
        self.assertEqual(by_id["yield"]["kind"], "numeric")
        self.assertEqual(by_id["explosiveMass"]["kind"], "numeric")
        self.assertEqual(by_id["explosiveType"]["kind"], "text")
        self.assertTrue(by_id["yield"].get("mergePaths"))
        self.assertIn("rocket.guidanceType", by_id["guidanceType"]["paths"])

    def test_canonical_paths_collapse_nested_weapon_paths(self):
        c = core._catalog_canonical_path
        self.assertEqual(c("rocket.explosiveType"), "rocket.explosiveType")
        self.assertEqual(c("rocket.strikingPart.explosiveMass"), "rocket.explosiveMass")
        self.assertEqual(c("bullet.rocket.guidanceType"), "rocket.guidanceType")
        self.assertEqual(c("37mm_ussr_70K_naval_HE.bullet.explosiveType"), "bullet.explosiveType")
        self.assertEqual(c("bomb.yield"), "bomb.yield")
        self.assertEqual(c("torpedo.waterCollisionEffect"), "torpedo.waterCollisionEffect")
        self.assertEqual(c("explosiveType"), "explosiveType")

    def test_shipped_catalog_shape_if_present(self):
        path = core.TOOL_DIR / "field-catalog.json"
        if not path.is_file():
            self.skipTest("field-catalog.json not generated in this checkout")
        data = json.loads(path.read_text("utf-8"))
        self.assertEqual(data.get("schema"), 1)
        self.assertTrue(data.get("specs"))
        fields = data.get("fields") or {}
        self.assertIn("rocket.explosiveType", fields)
        self.assertIn("rocket.explosiveMass", fields)
        self.assertIn("rocket.guidanceType", fields)
        self.assertIn("rocket.explosionEffect", fields)
        # Clean 2.63.0.9 has no customized rocket.yield rows; the editor
        # merges the known bomb yields for this field instead.
        self.assertIn("bomb.yield", fields)
        self.assertIn("30", {row["value"] for row in fields["bomb.yield"]["values"]})
        values = fields["rocket.guidanceType"]["values"]
        self.assertIn("radar", {v["value"] for v in values})
        for row in fields["rocket.explosiveMass"]["values"]:
            self.assertIn("count", row)
            self.assertIn("examples", row)
            float(row["value"])


if __name__ == "__main__":
    unittest.main()

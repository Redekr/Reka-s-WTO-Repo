"""Regression tests for stripping old tool rows from base entitlements."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class EntitlementCleanupTests(unittest.TestCase):
    def setUp(self):
        self.ent = {
            "units": {
                "su_24m": {
                    "presets": {
                        "su_24m_default": [],
                        "su_24m_tool_nt": [],
                    },
                    "slots": {
                        "4": {
                            "rdk_tsar_nt": [{"bombguns_rdk_tsar": 1}, []],
                            "su_24m_default": [{"bombguns_su_fab500sh": 1}, []],
                        }
                    },
                }
            }
        }

    def test_strips_suffix_row_and_applied_slot(self):
        applied = {
            "info": {
                "mounts": [{"unit": "su_24m", "row": "su_24m_tool_nt", "slot": 4, "preset": "rdk_tsar_nt"}],
                "items": [],
            }
        }
        removed = core._strip_tool_entitlement(self.ent, applied)
        presets = self.ent["units"]["su_24m"]["presets"]
        slots = self.ent["units"]["su_24m"]["slots"]["4"]
        self.assertNotIn("su_24m_tool_nt", presets)
        self.assertIn("su_24m_default", presets)
        self.assertNotIn("rdk_tsar_nt", slots)
        self.assertIn("su_24m_default", slots)
        self.assertIn("su_24m:su_24m_tool_nt", removed)

    def test_custom_binding_slot_is_stripped(self):
        applied = {
            "info": {
                "bindings": [{"unit": "su_24m", "slot": 4, "preset": "rdk_tsar_nt"}],
                "items": [],
            }
        }
        core._strip_tool_entitlement(self.ent, applied)
        self.assertNotIn("rdk_tsar_nt", self.ent["units"]["su_24m"]["slots"]["4"])
        self.assertIn("su_24m_default", self.ent["units"]["su_24m"]["slots"]["4"])

    def test_official_nt_rows_are_kept(self):
        self.ent["units"]["f_16a_block_15_adf"] = {
            "presets": {"f_16a_b61_5kt_nt": []},
            "slots": {"1": {"rn_28_nt": [{}, []]}},
        }
        core._strip_tool_entitlement(self.ent, {})
        self.assertIn("f_16a_b61_5kt_nt", self.ent["units"]["f_16a_block_15_adf"]["presets"])
        self.assertIn("rn_28_nt", self.ent["units"]["f_16a_block_15_adf"]["slots"]["1"])


if __name__ == "__main__":
    unittest.main()

"""Standard-row conflict cleanup / force-overwrite plumbing tests."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nuclear_loadout_core as core


class ConflictForceTests(unittest.TestCase):
    def test_strip_tool_rows_removes_stale_tool_row(self):
        ent = {"units": {"q_5a": {
            "presets": {
                "q_5a_tool_o27_nt": [],
                "q_5a_default": ["some_mod"],
                "q_5a_customrow_tool_nt": [],
            },
            "slots": {},
        }}}
        removed = core._strip_tool_entitlement(ent)
        presets = ent["units"]["q_5a"]["presets"]
        self.assertNotIn("q_5a_tool_o27_nt", presets)
        self.assertNotIn("q_5a_customrow_tool_nt", presets)
        self.assertIn("q_5a_default", presets)
        self.assertTrue(any("q_5a_tool_o27_nt" in r for r in removed))

    def test_strip_tool_rows_removes_applied_info_row(self):
        ent = {"units": {"q_5a": {"presets": {"q_5a_custom_nt": []}, "slots": {}}}}
        applied = {"info": {"unit": "q_5a", "row": "q_5a_custom_nt", "items": []}}
        core._strip_tool_entitlement(ent, applied)
        self.assertNotIn("q_5a_custom_nt", ent["units"]["q_5a"]["presets"])


class QueueForcePlumbingTests(unittest.TestCase):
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

    def test_item_spec_receives_force_option(self):
        lo = core.loadout_save({
            "name": "冲突测试", "unit": "q_5a", "row": "q_5a_tool_o27_nt",
            "mounts": [{"slot": 1, "weapon": "gamedata/weapons/bombguns/cn_kb1_30kt.blk"}],
        })["loadout"]
        kind, iid, spec = core._item_spec({"kind": "loadout", "id": lo["id"]}, force_standard=True)
        self.assertEqual((kind, iid), ("loadout", lo["id"]))
        self.assertTrue(spec["_options"].get("forceOverwriteStandardRow"))
        _, _, normal = core._item_spec({"kind": "loadout", "id": lo["id"]})
        self.assertFalse(normal["_options"].get("forceOverwriteStandardRow"))


class CacheRecoveryTests(unittest.TestCase):
    def test_corrupt_sqlite_cache_is_moved_and_rebuilt(self):
        tmp = tempfile.TemporaryDirectory()
        saved = (core.CACHE_DIR, core.CACHE_DB, core._CACHE_CONN,
                 core._CACHE_SIG, core._CACHE_SIG_OVERRIDE)
        try:
            core.CACHE_DIR = Path(tmp.name)
            core.CACHE_DB = core.CACHE_DIR / "loadout-cache.sqlite"
            core.CACHE_DB.write_bytes(b"this is not a sqlite database" * 256)
            core._CACHE_CONN = None
            core._CACHE_SIG = None
            core._CACHE_SIG_OVERRIDE = "test-sig"
            db = core._cache_connect()
            db.execute("SELECT 1").fetchone()
            self.assertTrue(core.CACHE_DB.is_file())
            corrupt = list(core.CACHE_DIR.glob("loadout-cache.sqlite.corrupt-*"))
            self.assertTrue(corrupt, "corrupt cache should be kept as .corrupt-*")
            self.assertTrue((core.CACHE_DIR / "recovery.log").is_file())
            core.cache_meta_set("probe", "ok")
            self.assertEqual(core.cache_meta_get("probe"), "ok")
        finally:
            try:
                if core._CACHE_CONN is not None:
                    core._CACHE_CONN.close()
            except Exception:
                pass
            (core.CACHE_DIR, core.CACHE_DB, core._CACHE_CONN,
             core._CACHE_SIG, core._CACHE_SIG_OVERRIDE) = saved
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()

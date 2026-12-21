"""Offline regression checks for the 2.63.0.9 migration (no client needed)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import nuclear_loadout_core as core
import nuclear_loadout_gui as gui


class PortableTests(unittest.TestCase):
    def test_loader_resolution_and_config_roundtrip(self):
        with TemporaryDirectory() as d, patch.object(gui, 'TOOL_DIR', Path(d) / 'tools'):
            game = gui.tool_path("../中文 WOP's")
            self.assertIsNone(gui.loader_path(game, ""))
            external = gui.loader_path(game, "../外置 目录's")
            setting = gui.portable_setting(external)
            self.assertFalse(Path(setting).is_absolute())
            self.assertEqual(gui.tool_path(setting), external)

    def test_old_client_rejected_before_import(self):
        with TemporaryDirectory() as d, patch.object(core, 'GAME', None):
            root = Path(d)
            (root / 'data').mkdir()
            (root / 'data/client-build.json').write_text('{"clientVersion":"2.61.0.11"}', 'utf-8')
            with self.assertRaisesRegex(ValueError, r'2\.63\.0\.9'):
                core.init(root)

    def test_manifest_fallback_is_only_for_unconfigured_archive(self):
        with TemporaryDirectory() as d, patch.object(core, 'GAME', Path(d)):
            (core.GAME / 'data').mkdir()
            (core.GAME / 'data/client-build.json').write_text(json.dumps({'guiSHA256':'abc'}), 'utf-8')
            self.assertEqual(core._wop_archive_output({}, 'gui'), 'abc')
            state = {'archives':{'gui':{'enabled':[{'id':'other'}]}}}
            self.assertEqual(core._wop_archive_output(state, 'gui'), '')
            state['archives']['gui']['lastOutputSHA256'] = 'XYZ'
            self.assertEqual(core._wop_archive_output(state, 'gui'), 'xyz')

    def test_refuse_legacy_backup(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / 'backup.json').write_text('{"schema":"nuke-tool-backup/2"}', 'utf-8')
            with self.assertRaisesRegex(ValueError, '其他版本'):
                core.restore_backup(root)

    def test_no_legacy_payload_or_phantom_language_rows(self):
        self.assertFalse(hasattr(core, 'backend_apply'))
        self.assertFalse(hasattr(core, 'patch_restore_base'))
        self.assertEqual(core._base_localization_names(), {})

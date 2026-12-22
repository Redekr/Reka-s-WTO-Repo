"""Offline naval-air configuration tests. Never load a configured game path."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gui'))
import config_model as model


class NavalConfigTests(unittest.TestCase):
    def test_defaults_and_independence(self):
        config = model.normalise_config({})
        expected = {'enabled': True, 'maxPerTeam': 2, 'ally': [], 'enemy': [],
                    'startMode': {'ally': 'ship', 'enemy': 'ship'}}
        for mode, _ in model.MODES:
            self.assertEqual(config[mode]['fleet']['navalAir'], expected)
            self.assertNotIn('navalAir', config[mode]['aviation'])
        config['realistic']['fleet']['navalAir']['ally'].append('plane')
        config['realistic']['fleet']['navalAir']['startMode']['ally'] = 'airFirst'
        self.assertEqual(config['custom']['fleet']['navalAir'], expected)
        self.assertEqual(config['realistic']['fleet']['navalAir']['enemy'], [])

    def test_cleanup(self):
        self.assertEqual(model.clean_naval_air({'enabled': False, 'maxPerTeam': 20,
                         'ally': [' p ', '', None, 'p', 'b'], 'enemy': 'p'}),
                         {'enabled': False, 'maxPerTeam': 20, 'ally': ['p', 'b'], 'enemy': [],
                          'startMode': {'ally': 'ship', 'enemy': 'ship'}})
        self.assertEqual(model.clean_naval_air({'maxPerTeam': 0})['maxPerTeam'], 1)
        self.assertEqual(model.clean_naval_air({'maxPerTeam': 'invalid'})['maxPerTeam'], 2)
        self.assertEqual(model.clean_naval_air({'maxPerTeam': 99})['maxPerTeam'], 32)
        self.assertEqual(model.clean_naval_air({'maxPerTeam': '32'})['maxPerTeam'], 32)

    def test_legacy_and_invalid_start_modes(self):
        for old in (None, 'airOnly', {'ally': 'invalid', 'enemy': []}):
            result = model.clean_naval_air({'startMode': old})
            self.assertEqual(result['startMode'], {'ally': 'ship', 'enemy': 'ship'})
        result = model.clean_naval_air({'startMode': {'enemy': 'airOnly'}})
        self.assertEqual(result['startMode'], {'ally': 'ship', 'enemy': 'airOnly'})

    def test_game_config_and_match_preset(self):
        config = model.default_config()
        for i, (mode, _) in enumerate(model.MODES):
            config[mode]['fleet']['navalAir'].update(enabled=i != 0, maxPerTeam=(1, 17, 32)[i],
                                                   startMode={'ally': ('ship', 'airOnly', 'airFirst')[i],
                                                              'enemy': ('airOnly', 'airFirst', 'ship')[i]},
                                                   ally=[mode + '_a'], enemy=[mode + '_b'])
        with TemporaryDirectory() as d, patch.object(model, 'validate_root', return_value=(True, '')):
            path = model.save_config(d, config)
            raw = json.loads(path.read_text('utf-8'))
            loaded = model.load_config(d)
            preset = model.save_match_preset(Path(d) / 'naval.match.json', loaded, {}, {}, {})
            modes = model.load_match_preset(preset)['modes']
            for mode, _ in model.MODES:
                for result in (raw, loaded, modes):
                    self.assertEqual(result[mode]['fleet']['navalAir'], config[mode]['fleet']['navalAir'])

    def test_picker_and_sync(self):
        try:
            import app
        except ImportError as exc:
            self.skipTest(str(exc))
        with patch.object(app, 'detect_root', return_value=None), patch.object(app, '_load_settings', return_value={}):
            try:
                window = app.App()
            except app.tk.TclError as exc:
                if 'display' in str(exc):
                    self.skipTest(str(exc))
                raise
        self.addCleanup(window.destroy)
        window.withdraw()
        config = window.data
        config['realistic']['fleet']['navalAir'].update(enabled=False, maxPerTeam=5, enemy=['p'])
        window._apply(config)
        enabled, limit, buttons, starts = window.naval_air_controls['realistic']
        self.assertFalse(enabled.get())
        self.assertEqual(limit.get(), '5')
        for bad in ('', '0', '33', '2.5', 'x', '-1'):
            limit.set(bad)
            with self.assertRaisesRegex(ValueError, '1–32'):
                window._collect()
        with patch.object(app.messagebox, 'showerror') as error, patch.object(app, 'MatchPresetSaveDialog') as dialog:
            window._save_match_preset()
            error.assert_called_once()
            dialog.assert_not_called()
        for value in (1, 12, 32):
            limit.set(str(value))
            self.assertEqual(window._collect()['realistic']['fleet']['navalAir']['maxPerTeam'], value)
            self.assertEqual(config['realistic']['fleet']['navalAir']['maxPerTeam'], value)
        self.assertIn('自动', buttons['ally'].cget('text'))
        enabled.set(True)
        for side, value in [('ally', 'airFirst'), ('enemy', 'airOnly')]:
            starts[side].set(model.NAVAL_START_MODES[value])
            starts[side].event_generate('<<ComboboxSelected>>')
        expected = {'ally': 'airFirst', 'enemy': 'airOnly'}
        self.assertEqual(window._collect()['realistic']['fleet']['navalAir']['startMode'], expected)
        with patch.object(app.messagebox, 'askyesno', return_value=True):
            window._sync_from_other_mode('custom', 'fleet')
        config['realistic']['fleet']['navalAir']['enemy'].clear()
        config['realistic']['fleet']['navalAir']['startMode']['enemy'] = 'ship'
        self.assertEqual(window._collect()['custom']['fleet']['navalAir']['startMode'], expected)
        self.assertEqual(window._collect()['custom']['fleet']['navalAir']['maxPerTeam'], 32)
        self.assertEqual(window.naval_air_controls['custom'][3]['enemy'].get(), '仅用飞机')
        self.assertEqual(window._collect()['custom']['fleet']['navalAir']['enemy'], ['p'])
        index = app.catalog_view.UnitIndex.__new__(app.catalog_view.UnitIndex)
        index.entries = [dict(id=uid, name=uid, searchName=uid, shopGroup=group, country='', inShop=shop)
                         for uid, group, shop in [('p', 'aviation', True), ('h', 'helicopters', True),
                                                  ('b', 'aviation', True), ('x', 'aviation', False)]]
        for row in index.entries:
            row["class"] = "exp_fighter" if row["shopGroup"] == "aviation" else ""
        index.by_id = {row['id']: row for row in index.entries}
        index.country_keys = lambda: []
        index.subtree_keys = lambda country=None: []
        picker = app.NavalAirPicker(window, index, 'custom', 'ally', [])
        self.assertEqual(picker.matches, ['b', 'p'])
        picker.query.set('p')
        picker.available.selection_set('p')
        picker._add()
        picker._add()
        picker._accept()
        self.assertEqual(picker.result, ['p'])

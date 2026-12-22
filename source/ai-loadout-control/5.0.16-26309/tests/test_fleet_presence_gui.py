"""Fleet target-presence configuration and editor regression."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gui'))
import config_model as model


class FleetPresenceModel(unittest.TestCase):
    def test_clean_order_and_limits(self):
        clean = model.clean_fleet_presence({
            'ally': {'enabled': True, 'queue': [
                {'unit': 'a', 'target': 2}, {'unit': 'a', 'target': 5},
                {'unit': 'b', 'target': 0}, {'unit': 'c', 'target': 32},
                {'unit': '', 'target': 1}], 'after': 'fallback', 'fallback': 'a'},
            'enemy': {'enabled': True, 'queue': [], 'after': 'bad', 'fallback': 'x'},
        })
        self.assertEqual(clean['ally']['queue'], [
            {'unit': 'a', 'target': 2}, {'unit': 'c', 'target': 32}])
        self.assertEqual(clean['ally']['after'], 'fallback')
        self.assertEqual(clean['ally']['fallback'], '')
        self.assertFalse(clean['enemy']['enabled'])
        self.assertEqual(clean['enemy']['after'], 'hold')
        self.assertEqual(clean['enemy']['queue'], [])

    def test_config_and_match_preset_roundtrip(self):
        with TemporaryDirectory() as d, patch.object(model, 'validate_root', return_value=(True, '')):
            config = model.default_config()
            entry = {'enabled': True, 'queue': [
                {'unit': 'f6f-3', 'target': 2}, {'unit': 'us_destroyer_fletcher', 'target': 1}],
                'after': 'fallback', 'fallback': 'us_destroyer_farragut_1942'}
            config['custom']['fleet']['presence']['enemy'] = entry
            path = model.save_config(d, config)
            loaded = model.load_config(d)
            self.assertEqual(loaded['custom']['fleet']['presence']['enemy'], entry)
            preset = model.save_match_preset(Path(d) / 'fleet.match.json', loaded, {}, {}, {})
            modes = model.load_match_preset(preset)['modes']
            self.assertEqual(modes['custom']['fleet']['presence']['enemy'], entry)
            self.assertEqual(json.loads(path.read_text('utf8'))['custom']['fleet']['presence']['enemy'], entry)


class FleetPresenceDialog(unittest.TestCase):
    def setUp(self):
        try:
            import app
        except ImportError as exc:
            self.skipTest(str(exc))
        self.app = app
        try:
            self.root = app.tk.Tk()
        except app.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_add_reorder_target_fallback_accept(self):
        class Index:
            by_id = {
                'ship': {'id': 'ship', 'name': 'Ship', 'shopGroup': 'ships', 'class': 'exp_destroyer',
                         'country': 'country_usa', 'inShop': True},
                'boat': {'id': 'boat', 'name': 'Boat', 'shopGroup': 'boats', 'class': 'exp_gun_boat',
                         'country': 'country_usa', 'inShop': True},
                'plane': {'id': 'plane', 'name': 'Plane', 'shopGroup': 'aviation', 'class': 'exp_fighter',
                          'country': 'country_usa', 'inShop': True},
                'fallback': {'id': 'fallback', 'name': 'Fallback', 'shopGroup': 'ships',
                             'class': 'exp_destroyer', 'country': 'country_usa', 'inShop': True},
            }
            def search(self, **kwargs):
                return list(self.by_id.values())
            def country_label(self, key):
                return key
            def country_keys(self):
                return ['country_usa']
            def subtree_keys(self, country=None):
                return []
        dialog = self.app.PresenceQueueDialog(
            self.root, Index(), 'realistic', 'ally',
            {'enabled': False, 'queue': [], 'after': 'hold', 'fallback': ''})
        dialog.withdraw()
        dialog.available.selection_set('ship')
        dialog._add()
        dialog.available.selection_set('boat')
        dialog._add()
        self.assertEqual([item['unit'] for item in dialog.queue], ['ship', 'boat'])
        # Each row has its own editable target field; move boat above ship.
        dialog._move(1, -1)
        self.assertEqual([item['unit'] for item in dialog.queue], ['boat', 'ship'])
        # Editing the number beside a row updates that row directly.
        dialog.queue_target_vars[0].set('2')
        dialog.queue_target_vars[1].set('3')
        self.assertEqual(dialog.queue[0]['target'], 2)
        self.assertEqual(dialog.queue[1]['target'], 3)
        if dialog.available.selection():
            dialog.available.selection_remove(*dialog.available.selection())
        dialog.available.selection_set('fallback')
        dialog._choose_fallback()
        dialog.after_var.set('指定载具兜底')
        dialog.enabled_var.set(True)
        dialog._accept()
        self.assertIsNotNone(dialog.result)
        self.assertEqual(dialog.result['queue'], [
            {'unit': 'boat', 'target': 2}, {'unit': 'ship', 'target': 3}])
        self.assertEqual(dialog.result['after'], 'fallback')
        self.assertEqual(dialog.result['fallback'], 'fallback')


class FleetPresenceToggle(unittest.TestCase):
    def setUp(self):
        try:
            import app
        except ImportError as exc:
            self.skipTest(str(exc))
        self.app = app
        with patch.object(app, 'detect_root', return_value=None), \
                patch.object(app, '_load_settings', return_value={}):
            try:
                self.window = app.App()
            except app.tk.TclError as exc:
                if 'display' in str(exc):
                    self.skipTest(str(exc))
                raise
        self.window.withdraw()
        self.addCleanup(self.window.destroy)

    def test_enabled_queue_hides_legacy_weights_and_restores(self):
        w = self.window
        key = ('realistic', 'ally')
        entry = {'enabled': True, 'queue': [{'unit': 'f6f-3', 'target': 2}],
                 'after': 'hold', 'fallback': ''}
        w.data['realistic']['fleet']['presence']['ally'] = entry
        w._update_presence_button('realistic', 'ally')
        self.assertTrue(all(not widget.grid_info() for widget in w.fleet_weight_widgets[key]))
        self.assertTrue(w.fleet_override_notes[key].grid_info())
        w.data['realistic']['fleet']['presence']['ally']['enabled'] = False
        w._update_presence_button('realistic', 'ally')
        self.assertTrue(all(widget.grid_info() for widget in w.fleet_weight_widgets[key]))
        self.assertFalse(w.fleet_override_notes[key].grid_info())


if __name__ == '__main__':
    unittest.main(verbosity=2)

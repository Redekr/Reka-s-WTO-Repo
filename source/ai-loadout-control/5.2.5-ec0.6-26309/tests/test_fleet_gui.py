"""Fleet editor: isolated data fixtures, no configured game or profile writes."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gui'))
import config_model as model
import catalog_view


class FleetConfig(unittest.TestCase):
    def test_legacy_defaults_and_picks(self):
        old = {'destroyer': 10, 'cruiser': 20, 'torpedo_boat': 30, 'gun_boat': 40}
        new = {'submarine_chaser', 'torpedo_gun_boat', 'naval_ferry_barge', 'frigate', 'submarine'}
        with TemporaryDirectory() as d, patch.object(model, 'validate_root', return_value=(True, '')):
            path = Path(d) / model.WEIGHTS_FILE
            path.parent.mkdir()
            path.write_text(json.dumps({'custom': {'fleet': {'ally': old}}}), 'utf8')
            cfg = model.load_config(d)
            fleet = cfg['custom']['fleet']
            self.assertEqual(fleet['ally'], {**old, **dict.fromkeys(new, 0)})
            self.assertEqual(fleet['enemy'], model.DEFAULT_SECTION['fleet'])
            fleet['fallback'].update(ally='none', enemy='submarine')
            fleet['brRange']['enemy'] = {'min': 2.7, 'max': 5.3}
            fleet['vehiclePicks']['ally'].update(enabled=True, units={'us_sub_a': 100}, ignoreRoomCountries=True)
            model.save_config(d, cfg)
            self.assertEqual(model.load_config(d)['custom']['fleet'], fleet)

    def test_catalog_priority_and_classes(self):
        index = catalog_view.UnitIndex.__new__(catalog_view.UnitIndex)
        index._kinds = {'us_sub_a': 'destroyer', 'uk_frigate_b': 'gun_boat', 'chaser': 'gun_boat'}
        for kind, _ in model.GROUPS['fleet']['kinds']:
            self.assertEqual(index.kind_of('x', {'shopGroup': 'ships', 'class': 'exp_' + kind}), kind)
        for uid, cls, expected in [('us_sub_a', 'exp_destroyer', 'submarine'),
                                   ('uk_frigate_b', 'exp_gun_boat', 'frigate'),
                                   ('chaser', 'exp_submarine_chaser', 'submarine_chaser'),
                                   ('b', 'exp_battleship', 'cruiser')]:
            self.assertEqual(index.kind_of(uid, {'shopGroup': 'boats', 'class': cls}), expected)
        self.assertEqual(index.kind_of('plane_sub_a', {'shopGroup': 'aviation', 'class': 'exp_fighter'}), 'fighter')


class FleetGui(unittest.TestCase):
    def setUp(self):
        try:
            import app
        except ImportError as exc:
            self.skipTest(str(exc))
        self.app = app
        with patch.object(app, 'detect_root', return_value=None), patch.object(app, '_load_settings', return_value={}):
            try:
                self.window = app.App()
            except app.tk.TclError as exc:
                if 'display' in str(exc):
                    self.skipTest(str(exc))
                raise
        self.window.withdraw()
        self.addCleanup(self.window.destroy)

    def test_mode_sync_and_editor(self):
        w = self.window
        w.compat_priority_var.set(False)
        keys = ('realistic', 'fleet', 'enemy')
        for kind, _ in model.GROUPS['fleet']['kinds']:
            w.weight_entry_vars[keys + (kind,)].set('100' if kind == 'frigate' else '0')
        self.assertEqual(len(w._fallback_choices('fleet')), 11)
        w.fallback_vars[keys].set('指定：潜艇')
        w.br_vars[keys][0].set('3.7')
        with patch.object(self.app.messagebox, 'askyesno', return_value=True):
            w._sync_from_other_mode('custom', 'fleet')
        fleet = w._collect()['custom']['fleet']
        self.assertEqual(fleet['enemy']['frigate'], 100)
        self.assertEqual(fleet['ally']['frigate'], 0)
        self.assertEqual(fleet['fallback']['enemy'], 'submarine')
        self.assertEqual(fleet['brRange']['enemy']['min'], 3.7)
        index = catalog_view.UnitIndex.__new__(catalog_view.UnitIndex)
        index.countries = {}
        index.entries = [dict(id=uid, name=uid, searchName=uid, shopGroup=group, kind=kind,
                              country='', subtree='', brArcade=4, brRealistic=4, inShop=True)
                         for uid, group, kind in [('a', 'aviation', 'fighter'), ('f', 'boats', 'frigate'),
                                                  ('s', 'ships', 'submarine')]]
        index.by_id = {row['id']: row for row in index.entries}
        editor = self.app.VehicleEditor(w, index, *keys)
        editor.withdraw()
        self.assertEqual(set(editor.left_tree.get_children()), {'f', 's'})
        self.assertEqual(len(editor.class_vars), 9)
        editor.kind_var.set('潜艇')
        self.assertEqual(editor.left_tree.get_children(), ('s',))
        editor.units = {'s': 100}
        editor.enabled_var.set(True)
        editor.refresh_right()
        editor._commit()
        self.assertEqual(w._collect()['realistic']['fleet']['vehiclePicks']['enemy']['units'], {'s': 100})

    def test_sync_can_use_custom_mode_as_source(self):
        w = self.window
        keys = ('custom', 'fleet', 'enemy')
        for kind, _ in model.GROUPS['fleet']['kinds']:
            w.weight_entry_vars[keys + (kind,)].set('100' if kind == 'frigate' else '0')
        with patch.object(self.app.messagebox, 'askyesno', return_value=True):
            w._sync_from_other_mode('arcade', 'fleet', 'custom')
        fleet = w._collect()['arcade']['fleet']
        self.assertEqual(fleet['enemy']['frigate'], 100)
        self.assertEqual(fleet['ally']['frigate'], 0)

    def test_save_uses_unified_backend(self):
        app, w = self.app, self.window
        with TemporaryDirectory() as d, patch.object(app, 'validate_root', return_value=(True, '')), \
                patch.object(model, 'validate_root', return_value=(True, '')), \
                patch.object(app.backend_patches, 'sync_state', return_value={'matches': True, 'filesMatch': True,
                             'installedVersion': '5.0.11-26309'}) as sync, \
                patch.object(app.backend_patches, 'wop_state', return_value={'matches': True, 'status': '已同步', 'details': ''}), \
                patch.object(app, 'patch_state', side_effect=AssertionError('legacy probe')), \
                patch.object(app.messagebox, 'showinfo') as info:
            w.path_var.set(d)
            w._save()
            sync.assert_called_once_with(Path(d))
            self.assertIn('下一局', info.call_args.args[1])
            self.assertNotIn('未安装', info.call_args.args[1])
            self.assertIn('待同步', w._backend_save_note(d, {'matches': False, 'installedVersion': '5.0.11-26309'}))

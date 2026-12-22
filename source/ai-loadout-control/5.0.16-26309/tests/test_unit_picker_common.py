"""Shared picker actions: copy names, side swap and cross-mode sync."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gui'))
import app as app_module
import catalog_view


def make_index(rows):
    index = catalog_view.UnitIndex.__new__(catalog_view.UnitIndex)
    index.entries = rows
    index.by_id = {row['id']: row for row in rows}
    index.countries = {}
    return index


class PickerCommon(unittest.TestCase):
    def setUp(self):
        self.app = app_module
        with patch.object(app_module, 'detect_root', return_value=None), \
                patch.object(app_module, '_load_settings', return_value={}):
            try:
                self.window = app_module.App()
            except app_module.tk.TclError as exc:
                if 'display' in str(exc):
                    self.skipTest(str(exc))
                raise
        self.window.withdraw()
        self.addCleanup(self.window.destroy)

    def test_naval_copy_swap_sync(self):
        w = self.window
        rows = [
            dict(id='a', name='Alpha', searchName='alpha', shopGroup='aviation',
                 country='country_usa', inShop=True, **{'class': 'exp_fighter'}),
            dict(id='b', name='Bravo', searchName='bravo', shopGroup='aviation',
                 country='country_usa', inShop=True, **{'class': 'exp_fighter'}),
            dict(id='c', name='Charlie', searchName='charlie', shopGroup='aviation',
                 country='country_usa', inShop=True, **{'class': 'exp_fighter'}),
        ]
        index = make_index(rows)
        w.data['custom']['fleet']['navalAir'].update(ally=['a'], enemy=['b'])
        w.data['realistic']['fleet']['navalAir'].update(ally=['c'], enemy=[])
        w._apply(w.data)
        dialog = app_module.NavalAirPicker(w, index, 'custom', 'ally', ['a'])
        dialog.withdraw()
        dialog.available.selection_set('a')
        dialog._copy_selected_names()
        self.assertEqual(dialog.clipboard_get(), 'Alpha')
        dialog.swap_sides()
        self.assertEqual(w.data['custom']['fleet']['navalAir']['ally'], ['b'])
        self.assertEqual(w.data['custom']['fleet']['navalAir']['enemy'], ['a'])
        self.assertEqual(dialog.ids, ['b'])
        dialog.sync_from_mode('realistic')
        self.assertEqual(w.data['custom']['fleet']['navalAir']['ally'], ['c'])
        self.assertEqual(dialog.ids, ['c'])

    def test_presence_copy_swap_sync(self):
        w = self.window
        rows = [
            dict(id='ship', name='Ship', searchName='ship', shopGroup='ships',
                 country='country_usa', inShop=True, kind='destroyer',
                 **{'class': 'exp_destroyer'}),
            dict(id='fallback', name='Fallback', searchName='fallback', shopGroup='ships',
                 country='country_usa', inShop=True, kind='destroyer',
                 **{'class': 'exp_destroyer'}),
        ]
        index = make_index(rows)
        ally = {'enabled': True, 'queue': [{'unit': 'ship', 'target': 2}],
                'after': 'hold', 'fallback': ''}
        enemy = {'enabled': False, 'queue': [{'unit': 'ship', 'target': 4}],
                 'after': 'hold', 'fallback': ''}
        w.data['custom']['fleet']['presence'] = {
            'ally': ally, 'enemy': enemy}
        w.data['realistic']['fleet']['presence'] = {
            'ally': {'enabled': True, 'queue': [{'unit': 'ship', 'target': 1}],
                     'after': 'fallback', 'fallback': 'fallback'},
            'enemy': {'enabled': False, 'queue': [], 'after': 'hold', 'fallback': ''}}
        w._apply(w.data)
        dialog = app_module.PresenceQueueDialog(w, index, 'custom', 'ally', ally)
        dialog.withdraw()
        dialog.available.selection_set('fallback')
        dialog._copy_selected_names()
        self.assertEqual(dialog.clipboard_get(), 'Fallback')
        dialog.swap_sides()
        self.assertEqual(w.data['custom']['fleet']['presence']['ally']['queue'],
                         [{'unit': 'ship', 'target': 4}])
        self.assertEqual(dialog.queue, [{'unit': 'ship', 'target': 4}])
        dialog.sync_from_mode('realistic')
        self.assertEqual(w.data['custom']['fleet']['presence']['ally']['queue'],
                         [{'unit': 'ship', 'target': 1}])
        self.assertEqual(dialog.queue, [{'unit': 'ship', 'target': 1}])

    def test_vehicle_swap_sync(self):
        w = self.window
        rows = [
            dict(id='ship', name='Ship', searchName='ship', shopGroup='ships',
                 country='country_usa', inShop=True, kind='destroyer', **{'class': 'exp_destroyer'},
                 subtree='', brArcade=4.0, brRealistic=4.0),
            dict(id='other', name='Other', searchName='other', shopGroup='ships',
                 country='country_usa', inShop=True, kind='destroyer', **{'class': 'exp_destroyer'},
                 subtree='', brArcade=4.3, brRealistic=4.3),
        ]
        index = make_index(rows)
        w.data['custom']['fleet']['vehiclePicks'] = {
            'ally': {'enabled': True, 'units': {'ship': 100}, 'allowExperimental': False,
                     'ignoreRoomCountries': False},
            'enemy': {'enabled': False, 'units': {'ship': 100}, 'allowExperimental': False,
                      'ignoreRoomCountries': False},
        }
        w.data['realistic']['fleet']['vehiclePicks'] = {
            'ally': {'enabled': True, 'units': {'other': 100}, 'allowExperimental': False,
                     'ignoreRoomCountries': False},
            'enemy': {'enabled': False, 'units': {}, 'allowExperimental': False,
                      'ignoreRoomCountries': False},
        }
        w._apply(w.data)
        editor = app_module.VehicleEditor(w, index, 'custom', 'fleet', 'ally')
        editor.withdraw()
        editor.left_tree.selection_set('other')
        editor._copy_selected_names()
        self.assertEqual(editor.clipboard_get(), 'Other')
        editor.sync_from_mode('realistic')
        self.assertEqual(editor.units, {'other': 100.0})
        self.assertEqual(w.data['custom']['fleet']['vehiclePicks']['ally']['units'],
                         {'other': 100})
        editor.swap_sides()
        self.assertEqual(w.data['custom']['fleet']['vehiclePicks']['ally']['units'],
                         {'ship': 100})
        self.assertEqual(w.data['custom']['fleet']['vehiclePicks']['enemy']['units'],
                         {'other': 100})


if __name__ == '__main__':
    unittest.main(verbosity=2)

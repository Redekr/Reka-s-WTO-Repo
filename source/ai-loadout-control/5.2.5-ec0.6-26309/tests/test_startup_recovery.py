"""Run python -B tests/test_startup_recovery.py <WOP root>; real stores only in a temp tree."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


@unittest.skipUnless(__name__ == '__main__', 'Requires the WOP catalog path')
class StartupRecovery(unittest.TestCase):
    def setUp(self):
        self.folder = root / 'Save' / self._testMethodName
        self.store = self.open()
        self.addCleanup(lambda: self.store.close())

    def open(self):
        return service.ProfileStore.open_game_session(self.folder, catalog)

    def seed(self, battle):
        state = self.store.read()
        profile = state['profile']
        profile['activeBattle'] = battle
        with self.store.db:
            self.store.db.execute('UPDATE profile SET value=? WHERE id=1', (json.dumps(profile),))
        return state

    def test_normal_and_lan_snapshots_are_archived_once(self):
        for idx, extras in enumerate(({'deploymentPending': True}, {'customRoom':{'roomId':1,'matchId':'abc'}})):
            active = dict(id=f'old-game-{idx}', lives=[{'unit':'test'}], **extras)
            before = self.seed(active)
            self.store.close()
            self.store = self.open()
            after = self.store.read()
            self.assertEqual(after['revision'], before['revision']+1)
            self.assertIsNone(after['profile']['activeBattle'])
            self.assertEqual(after, json.loads((self.folder/'profile.json').read_bytes()))
            for key in ('battleCount','battleHistory','silver','gold','wins'):
                self.assertEqual(before['profile'][key], after['profile'][key])
            self.assertEqual(active, json.loads(self.store.db.execute(
                'SELECT snapshot FROM interrupted_battles WHERE id=?', (active['id'],)).fetchone()[0]))
            self.store.close()
            self.store = self.open()
            self.assertEqual(self.store.read()['revision'], after['revision'])

    def test_live_session_cannot_be_recovered_twice(self):
        active = {'id':'new-game-1','customRoom':{'roomId':5,'matchId':'running'}}
        self.seed(active)
        with self.assertRaises(OSError):
            self.open()
        self.store._archive_startup_battle()
        self.assertEqual(self.store.read()['profile']['activeBattle'], active)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM interrupted_battles').fetchone()[0], 0)

    def test_transaction_preserves_current_on_archive_error(self):
        active = {'id':'old-game-1'}
        before = self.seed(active)
        self.store.recoverable_battle_id = active['id']
        self.store.db.execute("CREATE TEMP TRIGGER reject BEFORE UPDATE ON profile BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store._archive_startup_battle()
        self.assertEqual(self.store.read(), before)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM interrupted_battles').fetchone()[0],0)

    def test_newer_battle_is_untouched(self):
        before = self.seed({'id':'new-game-2'})
        self.store.recoverable_battle_id = 'old-game-1'
        self.store._archive_startup_battle()
        self.assertEqual(self.store.read(), before)

    def test_custom_room_entry_only_unblocked_by_new_session(self):
        # Probe the actual begin_battle path through the point where it calls
        # the room rules; no live network room or client is required.
        state = self.seed({'id':'interrupted-111','deploymentPending':True})
        unit = state['profile']['selectedUnit']
        class EnteredRoom(Exception): pass
        class Rooms:
            @staticmethod
            def start_snapshot(room_id, match_id):
                return {'roomId':room_id, 'matchId':match_id}
        def attempt():
            self.store.custom_lan = Rooms()
            self.store.apply({'operationId':'custom-test-1', 'action':'begin_battle',
                              'revision':self.store.read()['revision'], 'payload':{
                                  'unit':unit,'customRoom':{'roomId':2,'matchId':'b'*32}}})
        with patch.object(service.custom_battle_rules, 'prepare', side_effect=EnteredRoom):
            with self.assertRaisesRegex(service.Conflict,'请先结算'):
                attempt()
            self.store.close()
            self.store = self.open()
            with self.assertRaises(EnteredRoom):
                attempt()
            with self.store.db:
                self.store.db.execute('INSERT INTO battles VALUES(?,?)', (
                    service.custom_battle_rules.round_id({'roomId':2,'matchId':'b'*32}), '{}'))
            with self.assertRaisesRegex(service.Conflict,'不能重复加入'):
                attempt()

    def test_inspecting_save_does_not_discard_match(self):
        active = {'id':'interrupted-222'}
        self.seed(active)
        self.store.close()
        self.store = service.ProfileStore(self.folder, catalog)
        self.assertEqual(self.store.read()['profile']['activeBattle'],active)

    def test_deferred_result_is_settled_once_alongside_interruption(self):
        def apply(action, payload):
            return self.store.apply({'operationId':'test-'+action, 'action':action, 'payload':payload,
                                     'revision':self.store.read()['revision']})['profile']
        profile = apply('begin_battle',{'unit':self.store.read()['profile']['selectedUnit'],'mission':'test'})
        bid = profile['activeBattle']['id']
        profile = apply('defer_battle',{'battleId':bid,'matchCompleted':False,'missionTime':120})
        self.assertIn(bid, profile['pendingBattles'])
        self.seed({'id':'stale-12345','deploymentPending':True})
        for _ in range(2):
            self.store.close()
            self.store = self.open()
            profile = self.store.read()['profile']
            self.assertIsNone(profile['activeBattle'])
            self.assertNotIn(bid, profile['pendingBattles'])
            self.assertEqual([b['id'] for b in profile['battleHistory']], [bid])

    def test_custom_room_finish_notification(self):
        class Manager:
            def __init__(self):
                self.calls = []
            def command(self, op, params):
                self.calls.append((op, params))
                return {}
        manager = Manager()
        self.store.custom_lan = manager
        self.store._finish_custom_room({'customRoom': {'roomId': 7, 'matchId': 'round'}})
        self.assertEqual(manager.calls, [('finish_match', {'roomId': 7, 'matchId': 'round'})])

    def test_cancel_deployment_finishes_custom_room(self):
        class Manager:
            def __init__(self):
                self.calls = []
            def command(self, op, params):
                self.calls.append((op, params))
                return {}
        active = {'id': 'custom-cancel-1', 'deploymentPending': True,
                  'customRoom': {'roomId': 8, 'matchId': 'round-cancel'}}
        self.seed(active)
        manager = Manager()
        self.store.custom_lan = manager
        result = self.store.apply({
            'operationId': 'cancel-custom-1', 'action': 'cancel_deployment',
            'revision': self.store.read()['revision'],
            'payload': {'battleId': active['id']}})
        self.assertIsNone(result['profile']['activeBattle'])
        self.assertEqual(manager.calls, [('finish_match', {
            'roomId': 8, 'matchId': 'round-cancel'})])


if __name__ == '__main__':
    source = Path(sys.argv.pop()).resolve(strict=True)
    with TemporaryDirectory() as td:
        root = Path(td)
        backend = root/'backend'
        backend.mkdir()
        for path in (source/'backend').glob('*.py'):
            shutil.copyfile(path, backend/path.name)
        # Test only the standalone service payload against existing WOP modules.
        shutil.copyfile(Path(__file__).resolve().parents[1]/'payload/backend/service.py', backend/'service.py')
        for name in ('hidden-vehicle-pool mission-catalog ownership-unlocks anime-pack-skins official-store-packs '
                     'ai-loadout-catalog ai-names air-bot-airframes air-fuel-presets air-weapon-seekers air-flight-controls '
                     'battle-award-rules battle-pass-season24 battle-time-awards crew-qualifications '
                     'dynamic-battle-ratings ground-player-ai modification-catalog profile-progression '
                     'offline-crate-rules offline-inventory-catalog offline-gold-crate-catalog offline-booster-catalog '
                     'market-catalog cosmetic-catalog store-catalog unit-catalog vehicle-camouflage-catalog '
                     'respawn-support-catalog respawn-support-policy scout-rules-263 '
                     'world-target-catalog research-rules crew-slot-costs squadron-vehicles radio-message-ids '
                     'weapon-entitlements action-reward-data mode-worlds/catalog infantry/deployment '
                     'ww2-infantry/deployment coldwar-infantry/deployment').split():
            dest = root/'data'/f'{name}.json'
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(source/'data'/f'{name}.json', dest)
        os.environ['AI_LOADOUT_COMPAT_ROOT'] = str(root)
        sys.path.insert(0, str(backend))
        (root/'data/squadron-directory.json').write_text('{"squadrons":[]}',encoding='utf-8')
        import service
        catalog = json.loads((root/'data/unit-catalog.json').read_bytes())['units']
        unittest.main(verbosity=2)

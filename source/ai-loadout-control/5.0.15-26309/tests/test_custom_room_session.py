"""Custom room session restart regression (no game files required)."""
import sys
from pathlib import Path
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'payload' / 'backend'))
import custom_battles


class CustomRoomSession(unittest.TestCase):
    def test_new_start_replaces_running_session(self):
        params = {
            'public': {'mission': {'name': 'test'}, 'players': 2},
            'size': 2,
        }
        room = custom_battles.Room(params, {'name': 'Host', 'friends': []})
        key = room.owner
        room.handle('set_ready_state', key, {'roomId': room.id, 'state': True})
        room.handle('start_session', key, {'roomId': room.id})
        first = room.match_id
        self.assertTrue(first)
        self.assertTrue(room.roster)
        # The native client can return to the room without first delivering
        # finish_match when a custom battle is interrupted.  A new start must
        # replace that stale running session instead of silently doing nothing.
        room.handle('start_session', key, {'roomId': room.id})
        self.assertTrue(room.match_id)
        self.assertNotEqual(room.match_id, first)
        self.assertEqual(room.last_match_id, first)
        self.assertEqual(len(room.roster), 1)
        self.assertFalse(room.finished)


if __name__ == '__main__':
    unittest.main(verbosity=2)

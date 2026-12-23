"""Static checks for the 5.2.4/5.2.5 EC AI route patches."""
import hashlib
import json
from pathlib import Path
import zipfile

import unittest

PROJECT = Path(__file__).resolve().parents[1]
ASSETS = PROJECT / 'release-assets'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NavalECAiRoute(unittest.TestCase):
    def test_patch_is_registered_and_changes_only_ec_route_scripts(self):
        chain = json.loads((ASSETS / 'patch-chain.json').read_text('utf8'))
        gui = chain['gui']
        self.assertEqual(len(gui['enabled']), 23)
        row = gui['enabled'][-2]
        self.assertEqual(row['id'], 'wop-naval-ec-ai-route-gui')
        self.assertEqual(sha(ASSETS / row['path']), row['sha256'])
        self.assertEqual(sha(ASSETS / 'gui.vromfs.bin'), gui['lastOutputSHA256'])
        with zipfile.ZipFile(ASSETS / row['path']) as archive:
            manifest = json.loads(archive.read('manifest.json'))
        self.assertEqual(set(manifest['result']['changed']),
                         {'scripts/offline/ecnaval.nut', 'scripts/offline/missionbuilder.nut'})

    def test_route_patch_is_last_after_previous_chain(self):
        chain = json.loads((ASSETS / 'patch-chain.json').read_text('utf8'))
        ids = [row['id'] for row in chain['gui']['enabled']]
        self.assertEqual(ids[-3:], ['wop-custom-score-cap-gui', 'wop-naval-ec-ai-route-gui',
                                    'wop-naval-ec-ship-route-fix-gui'])
        self.assertEqual([row['id'] for row in chain['game']['enabled']], [
            'wop-infantry-fix-game', 'wop-custom-air-ai-native-respawn-game',
            'wop-custom-air-b52-cruise', 'wop-nuclear-air-repair',
            'wop-nuclear-player-airfields-game', 'wop-naval-ec-moresby-game',
            'wop-decal-fix-game', 'wop-naval-ec-ship-route-fix-game'])

    def test_fix_patches_register_expected_members(self):
        chain = json.loads((ASSETS / 'patch-chain.json').read_text('utf8'))
        gui = chain['gui']['enabled'][-1]
        self.assertEqual(gui['id'], 'wop-naval-ec-ship-route-fix-gui')
        with zipfile.ZipFile(ASSETS / gui['path']) as archive:
            manifest = json.loads(archive.read('manifest.json'))
        self.assertEqual(set(manifest['result']['changed']), {
            'scripts/offline/aidirector.nut', 'scripts/offline/airtickets.nut',
            'scripts/offline/battle.nut', 'scripts/offline/combat.nut',
            'scripts/offline/ecnaval.nut', 'scripts/offline/killfeedpolicy.nut',
            'scripts/offline/missionbuilder.nut', 'scripts/offline/profile.nut',
            'scripts/offline/worldtargets.nut',
            'scripts/offline/worldbuilder.nut'})
        game = chain['game']['enabled'][-1]
        self.assertEqual(game['id'], 'wop-naval-ec-ship-route-fix-game')
        with zipfile.ZipFile(ASSETS / game['path']) as archive:
            manifest = json.loads(archive.read('manifest.json'))
        self.assertEqual(set(manifest['result']['changed']),
                         {'game/es/unit_spawn_and_route.das'})

    def test_ec_route_world_ai_and_team_size_sources(self):
        source = PROJECT / 'ec-source-525' / 'scripts' / 'offline'
        mission = (source / 'missionbuilder.nut').read_text('utf8')
        self.assertIn('let useRoute = ecFleet && route != ""', mission)
        self.assertNotIn('full.wayPoints?[route] != null', mission)
        combat = (source / 'combat.nut').read_text('utf8')
        self.assertIn('offlineVictimWorldAI = victim?.isWorldAI ?? false', combat)
        self.assertIn('canonicalTargetName(victim.aircraftName)', combat)
        policy = (source / 'killfeedpolicy.nut').read_text('utf8')
        self.assertIn('message?.offlineVictimWorldAI ?? false', policy)
        self.assertIn('canonicalUnitName', (source / 'profile.nut').read_text('utf8'))
        self.assertIn('keysLower', (source / 'worldtargets.nut').read_text('utf8'))
        service = (PROJECT / 'payload' / 'backend' / 'service.py').read_text('utf8')
        self.assertIn('elif modes.is_naval_ec(match):', service)
        self.assertIn('bot_count = 2 * team_size - 1', service)


if __name__ == '__main__':
    unittest.main(verbosity=2)

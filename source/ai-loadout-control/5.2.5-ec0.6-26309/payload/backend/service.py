"""Local-only profile and progression service for the offline client adapter.

The SQLite database is authoritative. A JSON snapshot provides synchronous
startup data for the game's original Quirrel GUI. This does not emulate Gaijin's
official character-service protocol and never sends requests to that service.
"""
from __future__ import annotations
import sys
from pathlib import Path
# The embedded runtime's ._pth contains the base installation backend. A private
# mod session must resolve its trusted backend modules next to this entry point.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import math
import crew_replenish
import battle_awards
import offline_scout
import battle_pass
import battle_participation
import profile_progression
import battle_squads
import squadrons
import argparse
import copy
import hashlib
import json
import logging
import mimetypes
import os
import re
import secrets
import sqlite3
import subprocess
import threading
import time
import uuid
from urllib.parse import urlsplit, unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from bots import INTERFACE as BOT_INTERFACE, plan as make_bot_plan
from commerce import build_store, claim_store_items
import market
import ownership
import rewards
import research_efficiency
import modifications
import local_chat
import bot_profiles
import modes
import dynamic_battle_ratings
import weapon_entitlements
import air_bots
import maps
import great_war
import infantry
# --- WOP-INFANTRY-SCENARIO-HOOK v1 features=map,era,time,weather,vehicles,uses ---
try:
    _wop_plugin_dir = Path(__file__).resolve().parents[1] / "redekr's fix" / "infantry-plugin"
    if _wop_plugin_dir.is_dir():
        if str(_wop_plugin_dir) not in sys.path:
            sys.path.insert(0, str(_wop_plugin_dir))
        from wop_infantry_plugin import patcher as _wop_patcher
        _wop_patcher.install(infantry)
except Exception:
    pass
# --- end WOP-INFANTRY-SCENARIO-HOOK ---
import spawn_layouts
import spawn_points
import support_control
import custom_battles
import crew_qualifications
import offline_inventory
import gold_crates
import inventory_recycling
import local_wagers
import local_boosters
import mod_loader
import schema_compat
import catalog_data
import battle_backups
import custom_battle_rules
import custom_lan_actors
from bots import advance as advance_bot
from bots import qualify_transition as qualify_bot_transition, cancel_transition as cancel_bot_transition


def _is_nuclear_loaner(mode_rules, unit):
    check = getattr(modes, "is_nuclear_loaner", None)
    return bool(check(mode_rules, unit)) if callable(check) else False


def _is_nuclear_escalation(mode_rules):
    check = getattr(modes, "is_nuclear_escalation", None)
    return bool(check(mode_rules)) if callable(check) else False


SCHEMA = 1
APP = "WarThunderOffline.local-profile"
LOGGER = logging.getLogger(__name__)
COMBAT_EVENT_ACTIONS = frozenset((
    'record_action', 'record_bot_action', 'record_bot_actions', 'record_squad_events', 'record_scout_progress',
    'record_great_war_infantry',
    'post_chat', 'record_air_crash', 'set_bot_squad', 'qualify_bot_transition',
    'cancel_bot_transition', 'begin_support_control', 'record_support_control',
    'record_nuclear_detonation', 'advance_bot',
))
STARTERS = ["us_m2a4", "us_lvt_a_1", "p-26a_34_m2", "bf2c_1", "us_pt6"]
CREW_GROUPS=('army','aviation','fleet','helicopters')
MATCH_SERVERS = ('SA', 'EU', 'RU', 'US')
def crew_group(definition):
    return {'army':'army','aviation':'aviation','helicopters':'helicopters','boats':'fleet','ships':'fleet'}.get(definition.get('shopGroup'))

def kill_counts(value,total,*,infantry_mode=False):
    keys=('air','ground','naval','human') if infantry_mode else ('air','ground','naval')
    if not isinstance(value,dict) or set(value)-set(keys):raise ValueError('Invalid kill categories')
    result={key:integer(value.get(key,0),'kill category',10000) for key in keys}
    if sum(result.values())>total:raise ValueError('Categorized kills exceed total kills')
    return result

def action_counters(value):
    if not isinstance(value,dict) or set(value)-{'assists','captures','score'}:
        raise ValueError('Invalid action counters')
    return {key:integer(value.get(key,0),key,10000000 if key=='score' else 10000)
            for key in ('assists','captures','score')}

def atomic_json(path: Path, value, *, encoded_profile=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        if encoded_profile is not None:
            metadata = {key: value[key] for key in ('schemaVersion', 'revision')}
            stream.write(json.dumps(metadata, separators=(',', ':'))[:-1])
            stream.write(',"profile":')
            stream.write(encoded_profile)
            stream.write('}')
        else:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)

def integer(value, name, maximum=1_000_000_000_000):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"{name} must be an integer between 0 and {maximum}")
    return value

class Conflict(ValueError):
    pass

class ProfileStore:
    @classmethod
    def open_game_session(cls, directory, catalog):
        """Only a game service, never a save inspector, owns session recovery."""
        directory.mkdir(parents=True, exist_ok=True)
        # A second service (another port or login process) must not mistake
        # an ongoing match for an interrupted one. Process exit releases this
        # byte-range lock even when the game crashes; the file can stay empty.
        lease = (directory / '.battle-session.lock').open('a+b')
        store = None
        try:
            if os.name == 'nt':
                import msvcrt
                lease.seek(0)
                msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            store = cls(directory, catalog)
            store._session_lease = lease
            store._archive_startup_battle()
            return store
        except BaseException:
            if store is not None:
                store.close()
            lease.close()
            raise

    def _archive_startup_battle(self):
        # __init__ has already delivered legitimate deferred settlements.
        # Archive only the exact interrupted battle read at account open.
        with self.lock:
            battle_id = self.recoverable_battle_id
            if not isinstance(battle_id, str) or not battle_id:
                return
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                revision, value = self._read_encoded()
                profile = json.loads(value)
                active = profile.get('activeBattle')
                if not active or active.get('id') != battle_id:
                    self.recoverable_battle_id = None
                    return
                # Never overwrite an earlier snapshot if a LAN round was
                # rejoined after an interruption and crashed a second time.
                key = battle_id
                if self.db.execute('SELECT 1 FROM interrupted_battles WHERE id=?', (key,)).fetchone():
                    key += ':' + uuid.uuid4().hex
                self.db.execute('INSERT INTO interrupted_battles VALUES(?,?,?)',
                                (key, time.time(), json.dumps(active, ensure_ascii=False)))
                self._finish_custom_room(active)
                profile['activeBattle'] = None
                self.db.execute('UPDATE profile SET revision=?,value=? WHERE id=1',
                                (revision + 1, json.dumps(profile, ensure_ascii=False, separators=(',', ':'))))
            self.recoverable_battle_id = None
            self._publish()

    def _finish_custom_room(self, active):
        """End the room-side round once the local sortie has been left/finished."""
        room = active.get('customRoom') if isinstance(active, dict) else None
        manager = getattr(self, 'custom_lan', None)
        if not isinstance(room, dict) or manager is None:
            return
        try:
            manager.command('finish_match', {
                'roomId': room.get('roomId'), 'matchId': room.get('matchId')})
        except Exception:
            # The native client may already have ended the round, or the room
            # may have closed; cleanup must never block leaving a battle.
            pass

    def __init__(self, directory: Path, catalog: dict):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory/'custom-loadouts').mkdir(exist_ok=True)
        self.catalog = catalog
        self.mod_policy = copy.deepcopy(mod_loader.ACTIVE_POLICY)
        root=Path(__file__).resolve().parents[1]
        data_dir = root / "data"
        self.crate_rules = catalog_data.crate_rules(data_dir)
        self.gold_crate_catalog = gold_crates.load_catalog(root/'data/offline-gold-crate-catalog.json')
        self.inventory_catalog = catalog_data.offline_inventory(data_dir)
        self.hidden_vehicle_pool = schema_compat.load_catalog_tolerant(
            data_dir / "hidden-vehicle-pool.json",
            name="hidden-vehicle-pool",
            required_types={"approvedUnits": list},
            known_top_keys={
                "schemaVersion", "excludedUnits", "crateExclusiveUnits", "status", "resourceAudit",
                "pendingResourceUnits", "note", "excludedRoleRules", "requiredHiddenVehicles",
            },
        )
        self.missions = schema_compat.load_catalog_tolerant(
            data_dir / "mission-catalog.json",
            name="mission-catalog",
            known_top_keys={"missions"},
            entry_container="missions",
            known_entry_keys={"level", "locName", "template"},
        )["missions"]
        self.store_items = build_store(catalog)
        fixture = self.directory / 'test-squadron-directory.json'
        self.squadron_directory_path = (fixture if self.directory.is_relative_to(root / 'work') and fixture.is_file()
                                        else squadrons.DATA / 'squadron-directory.json')
        self.squadron_directory = squadrons.load_directory(self.squadron_directory_path)
        self.squadron_vehicles = schema_compat.load_catalog_tolerant(
            squadrons.DATA / 'squadron-vehicles.json',
            name='squadron-vehicles',
        )
        for _unit_id, _entry in self.squadron_vehicles.items():
            if isinstance(_entry, dict):
                schema_compat.inspect_unknown_fields(
                    _entry, ('fullGE', 'minimumGE', 'rp'),
                    context='squadron-vehicles', scope='entries[]', sample=str(_unit_id),
                )
        self.squadron_lobby_since = time.monotonic()
        # Restoring a retired unit as a local offer does not remove an existing
        # silver-crate route for the same unit. Current official packs are
        # still excluded from the crate pool.
        packed_units={unit for item in self.store_items.values() if not item.get('legacyLocalOffer')
            for unit in item.get('units',[])}
        excluded_units = set(self.hidden_vehicle_pool.get('excludedUnits', []))
        self.hidden_vehicle_pool['approvedUnits']=[unit for unit in self.hidden_vehicle_pool['approvedUnits']
            if unit in catalog and unit not in excluded_units and unit != 'ju_88g_1_mistel' and unit not in packed_units
            and not catalog[unit].get('masterUnit')
            and not offline_inventory.is_temporary_nuclear_vehicle(unit,catalog[unit])]
        self.market_items = market.load_catalog(catalog, self.hidden_vehicle_pool.get('crateExclusiveUnits', ()))
        self.market_quote_key = secrets.token_bytes(32)
        self.crew_costs = catalog_data.crew_slots(data_dir)
        self.research_rules = schema_compat.load_catalog_tolerant(
            data_dir / "research-rules.json",
            name="research-rules",
            required_types={"researchPointsPerGoldenEagle": int},
            known_top_keys={"source"},
        )
        self.ownership_rules = schema_compat.load_catalog_tolerant(
            data_dir / "ownership-unlocks.json",
            name="ownership-unlocks",
            known_top_keys={"schemaVersion", "clientVersion", "source", "sourceSHA256", "rules"},
            entry_container="rules",
            known_entry_keys={"clanUnits", "country", "era", "num", "premium", "rankExactly", "type", "unitClass", "unlock"},
        )["rules"]
        self.pack_skins = schema_compat.load_catalog_tolerant(
            Path(__file__).resolve().parents[1] / 'data/anime-pack-skins.json',
            name='anime-pack-skins',
        )
        self.vehicle_camouflages = schema_compat.load_catalog_tolerant(
            root / 'data/vehicle-camouflage-catalog.json',
            name='vehicle-camouflage-catalog',
        )
        self.cosmetics = catalog_data.cosmetics(data_dir)
        shop_units = sorted((v for v in catalog.values() if v.get('inShop')), key=lambda v: v['shopOrder'])
        self.countries = list(dict.fromkeys(v['country'] for v in shop_units))
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.directory / "profile.sqlite3", check_same_thread=False)
        self.snapshot_dirty = False
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS profile(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, value TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, result TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS battles(id TEXT PRIMARY KEY, summary TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS battle_squad_events(battle_id TEXT PRIMARY KEY, events TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS interrupted_battles(id TEXT PRIMARY KEY, archived_at REAL NOT NULL, snapshot TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS pending_battles(id TEXT PRIMARY KEY, due REAL NOT NULL, snapshot TEXT NOT NULL)")
        if self.db.execute("SELECT id FROM profile WHERE id=1").fetchone() is None:
            missing = set(STARTERS) - set(catalog)
            if missing:
                raise ValueError("Starter vehicles missing from catalog: " + ",".join(sorted(missing)))
            seed = self._fresh_profile()
            if (self.directory/'.new-slot').is_file() and (self.directory/'account.json').is_file():
                # Only seed a newly created account; do not rename an imported player.
                local_name = json.loads((self.directory/'account.json').read_text(encoding='utf-8'))['username']
                seed['name'] = local_name
            self.db.execute("INSERT INTO profile VALUES(1,0,?)", (json.dumps(seed),))
            self.db.commit()
        # Add country state to existing local saves without discarding progress.
        stored = self.read()
        profile = stored['profile']
        # A previous process may have ended without settling its match. Only
        # that exact startup snapshot can be recovered by a hangar request;
        # a battle begun by this service must remain protected.
        self.recoverable_battle_id = (profile.get('activeBattle') or {}).get('id')
        changed = profile.get('availableCountries') != self.countries or 'countryCrews' not in profile
        for battle in profile.get('battleHistory',[]):
            definition=self.missions.get(battle.get('mission'))
            if definition and not battle.get('missionLocName'):
                battle['missionLocName']=definition['locName'];battle['level']=definition['level'];changed=True
        profile['availableCountries'] = self.countries
        profile.setdefault('countryCrews', {profile['country']: copy.deepcopy(profile['crewGroups'])})
        profile.setdefault('countrySelections', {profile['country']: {profile['group']: profile['selectedUnit']}})
        for country, selection in profile['countrySelections'].items():
            if isinstance(selection, str):
                definition = catalog.get(selection, {})
                group = {'army':'army', 'aviation':'aviation', 'boats':'fleet', 'ships':'fleet'}.get(definition.get('shopGroup'), profile['group'])
                profile['countrySelections'][country] = {group: selection}
                changed = True
        for field in ('researchTargets', 'researchExperience', 'crewTraining'):
            if field not in profile:
                profile[field] = {}
                changed = True
        for field,default in (('pendingResearchPurchases',{}),('showcases',{'current':'favorite_mode','favorite_mode':{},'battle_hardened':{},'favorite_unit':{}}),('modeStats',{}),('battleHistory',[])):
            if field not in profile:profile[field]=copy.deepcopy(default);changed=True
        profile.setdefault('crewSlotCounts',{})
        for country,groups in profile['countryCrews'].items():
            if country==profile['country']:groups=profile['crewGroups']
            count=max(3,profile['crewSlotCounts'].get(country,3),*(len(v) for v in groups.values()))
            if profile['crewSlotCounts'].get(country)!=count:
                profile['crewSlotCounts'][country]=count;changed=True
            for group in CREW_GROUPS:
                if group not in groups or len(groups[group])!=count:
                    groups[group]=groups.get(group,[])+['']*(count-len(groups.get(group,[])));changed=True
            profile['countryCrews'][country]=copy.deepcopy(groups)
            if country==profile['country']:profile['crewGroups']=copy.deepcopy(groups)
        for field, default in (('premiumUntil',0),('claimedProducts',[]),('storeReceipts',[]),('marketReceipts',[]),('gaijinCoins',0),('redeemedCodes',[]),('deaths',0),('background','profile_header_default'),('frame','')):
            if field not in profile:
                profile[field] = default
                changed = True
        if not isinstance(profile.get('pilotIcon'), str) or not profile['pilotIcon']:
            profile['pilotIcon'] = 'cardicon_default'
            changed = True
        changed = self._sync_linked_units(profile) or changed
        changed = self._sync_pack_skins(profile) or changed
        changed = self._init_lineup_presets(profile) or changed
        changed = self._remove_linked_launchers_from_crews(profile) or changed
        changed = self._restore_recorded_statistics(profile) or changed
        changed = self._sync_ownership_unlocks(profile) or changed
        changed = self._seed_research_targets(profile) or changed
        changed = modifications.sync(profile) or changed
        changed = dynamic_battle_ratings.sync_selection(profile) or changed
        changed = profile_progression.sync(profile) or changed
        changed = self._sync_crew_skill_snapshots(profile) or changed
        changed = squadrons.sync_membership(profile, self.squadron_directory) or changed
        changed = local_boosters.expire(profile, time.time()) or changed
        changed = battle_pass.sync(profile, self.catalog, time.time()) or changed
        if 'squadron' in profile and squadrons.period(time.time()) > profile['squadron']['day']:
            squadrons.settle(profile,time.time(),self.squadron_vehicles)
            changed = True
        with self.db:
            for battle in profile['battleHistory']:
                changed = self._archive_squad_events(battle) or changed
            if changed:
                self.db.execute('UPDATE profile SET value=? WHERE id=1',
                                (json.dumps(profile, ensure_ascii=False, separators=(',', ':')),))
        # Opening this account starts a new game session. Commit previous
        # departures before the client reads its bootstrap snapshot.
        self.rejoined_battles = {row[0] for row in self.db.execute('SELECT id FROM pending_battles ORDER BY due')}
        for battle_id, in self.db.execute('SELECT id FROM pending_battles ORDER BY due').fetchall():
            self.apply({'action': 'settle_pending_battle', 'operationId': 'finish-' + battle_id,
                        'revision': self._read_encoded()[0], 'payload': {'battleId': battle_id}})
        self._publish()

    def _archive_squad_events(self, battle):
        # The debriefing uses final squad membership and scores. The event
        # ledger contains a complete roster per event and belongs in SQLite,
        # outside the profile that every command loads and writes.
        squad = battle.get('squads')
        battle_id = battle.get('id')
        if not isinstance(squad, dict) or 'events' not in squad or not isinstance(battle_id, str) or not battle_id:
            return False
        events = squad['events']
        encoded = json.dumps(events, ensure_ascii=False, separators=(',', ':'))
        inserted = self.db.execute(
            'INSERT INTO battle_squad_events VALUES(?,?) ON CONFLICT(battle_id) DO NOTHING', (battle_id, encoded))
        if not inserted.rowcount:
            existing, = self.db.execute('SELECT events FROM battle_squad_events WHERE battle_id=?', (battle_id,)).fetchone()
            if json.loads(existing) != events:
                # Preserve both copies if a legacy save has conflicting IDs.
                return False
        del squad['events']
        return True

    def _fresh_profile(self):
        groups = {'army':['us_m2a4','us_lvt_a_1',''],
            'aviation':['p-26a_34_m2','bf2c_1',''], 'fleet':['us_pt6','',''], 'helicopters':['','','']}
        fresh = {
            'schemaVersion':SCHEMA, 'name':'离线玩家', 'userId':'1', 'pilotIcon':'cardicon_default',
            'background':'profile_header_default', 'frame':'',
            'country':'country_usa', 'group':'army', 'selectedUnit':'us_m2a4',
            'silver':10000, 'gold':0, 'experience':0, 'freeExperience':0,
            'ownedUnits':STARTERS[:], 'unlockedUnits':STARTERS[:], 'unitExperience':{},
            'crewGroups':groups, 'battleCount':0, 'kills':0, 'deaths':0, 'wins':0, 'activeBattle':None,
            'options':{'botDifficulty':'normal','botCount':15,'difficulty':'arcade','gameplayMode':'skirmish','rewardMultiplier':1,'airAiDifficulty':dict(air_bots.DEFAULT_DIFFICULTY),
                       'disableAiSpaa': False, 'nuclearEscalation': False, 'navalECArcade': False, 'navalECRealistic': False},
            'mapBans': {},
            'availableCountries':self.countries[:], 'countryCrews':{'country_usa':copy.deepcopy(groups)},
            'countrySelections':{'country_usa':{'army':'us_m2a4'}},
            'crewSlotCounts':{'country_usa':3},
            'researchTargets':{}, 'researchExperience':{}, 'crewTraining':{},
            'pendingResearchPurchases':{},'showcases':{'current':'favorite_mode','favorite_mode':{},'battle_hardened':{},'favorite_unit':{}},'modeStats':{},'battleHistory':[],'unitStats':{},'statisticsImportVersion':2,
            'premiumUntil':0, 'claimedProducts':[], 'storeReceipts':[], 'marketReceipts':[], 'gaijinCoins':0, 'redeemedCodes':[],
        }
        self._seed_research_targets(fresh)
        modifications.initialize_vehicle_stock(fresh, fresh['ownedUnits'])
        return fresh

    def _read_encoded(self):
        with self.lock:
            return self.db.execute("SELECT revision,value FROM profile WHERE id=1").fetchone()

    def read(self, *, known_revision=None):
        revision, value = self._read_encoded()
        if known_revision == str(revision):
            return {"schemaVersion": SCHEMA, "revision": revision, "profileUnchanged": True}
        return {"schemaVersion": SCHEMA, "revision": revision, "profile": json.loads(value)}

    def _publish(self, snapshot=None, *, encoded_profile=None):
        atomic_json(self.directory / "profile.json", self.read() if snapshot is None else snapshot,
                    encoded_profile=encoded_profile)
        self.snapshot_dirty = False

    @staticmethod
    def _profile_delta(previous, result, *, append_history=False):
        profile = result['profile']
        delta = {'schemaVersion': SCHEMA, 'revision': result['revision'],
                 'baseRevision': result['revision'] - 1,
                 'profileChanges': {key: value for key, value in profile.items()
                                    if not (append_history and key == 'battleHistory')
                                    and (key not in previous or previous[key] != value)},
                 'profileRemoved': sorted(previous.keys() - profile.keys())}
        if append_history:
            delta['battleHistoryAppend'] = profile['battleHistory'][-1]
        return delta

    def _unit(self, unit):
        if not isinstance(unit, str) or unit not in self.catalog:
            raise ValueError("Unknown vehicle")
        return self.catalog[unit]

    def _battle_unit_allowed(self, profile, active, unit):
        definition=self._unit(unit)
        if active.get('customRoom'):
            return self._is_owned(profile, unit) and modes.can_spawn(active, unit, self.catalog)
        if infantry.is_event(active.get('modeRules')) and 'infantryUnits' in active['modeRules']:
            return infantry.can_spawn(active, unit)
        if great_war.is_event(active.get('modeRules')) or infantry.is_event(active.get('modeRules')):
            return modes.can_spawn(active, unit, self.catalog)
        if spawn_points.enabled(active) and any(v['unit']==unit for v in spawn_points.support_offers(active)):
            return not active.get('deploymentPending') and not any(life['unit']==unit for life in active.get('lives',[]))
        country=active.get('country',self._unit(active['unit'])['country'])
        group=active.get('crewGroup',profile['group'])
        allowed={'army':{'army'},'aviation':{'aviation'},'helicopters':{'helicopters'},'fleet':{'boats','ships'}}.get(group,set())
        if group=='army' and active.get('difficulty') in ('realistic','simulator'):
            allowed=allowed|{'aviation','helicopters'}
        if active.get('modeRules'):
            allowed=modes.allowed_groups(active['modeRules'])
        loaner = _is_nuclear_loaner(active.get('modeRules'), unit)
        return ((modes.can_spawn(active,unit,self.catalog) or battle_backups.can_use(profile,active,unit,self.catalog)) and (self._is_owned(profile,unit) or loaner) and definition['country']==country
                and definition.get('shopGroup') in allowed
                and (unit in profile['crewGroups'].get(group,[]) or loaner))

    def _sync_ownership_unlocks(self,profile):
        values={name:ownership.evaluate(profile,self.catalog,self.ownership_rules,name) for name in self.ownership_rules}
        changed=profile.get('ownershipUnlocks')!=values
        profile['ownershipUnlocks']=values
        return changed

    def _ownership_requirement_met(self,profile,definition):
        name=definition.get('requiredUnlock','')
        # Other native requirements are handled by their own adapters; this module
        # evaluates only the extracted ownership gates, not unrelated achievements.
        return not name or name not in self.ownership_rules or ownership.evaluate(profile,self.catalog,self.ownership_rules,name)

    def _is_owned(self, profile, unit):
        master=self.catalog[unit].get('masterUnit')
        return ((unit in profile['ownedUnits'] and (not master or master in profile['ownedUnits']))
                or profile.get('battlePass', {}).get('rentals', {}).get(unit, 0) > time.time())

    def _sync_linked_units(self, profile):
        changed=False
        for name in profile['ownedUnits'][:]:
            for slave in self.catalog[name].get('slaveUnits',[]):
                for field in ('ownedUnits','unlockedUnits'):
                    if slave not in profile[field]:
                        profile[field].append(slave)
                        changed=True
        return changed

    def _remove_linked_launchers_from_crews(self, profile):
        # The launcher is owned with its radar vehicle, but cannot occupy a
        # separate crew slot. Clean up assignments from older offline saves.
        launchers = {unit for unit, definition in self.catalog.items() if definition.get('masterUnit')}
        lineups = [*profile['crewGroups'].values()]
        lineups.extend(units for groups in profile['countryCrews'].values() for units in groups.values())
        lineups.extend(preset['units'] for presets in profile['lineupPresets'].values() for preset in presets)
        changed = False
        for units in lineups:
            for index, unit in enumerate(units):
                if unit in launchers:
                    units[index] = ''
                    changed = True
        if profile['selectedUnit'] in launchers:
            profile['selectedUnit'] = next((unit for unit in profile['crewGroups'][profile['group']] if unit), '')
            changed = True
        for selections in profile['countrySelections'].values():
            for group, unit in selections.items():
                if unit in launchers:
                    selections[group] = ''
                    changed = True
        return changed

    def _sync_crew_skill_snapshots(self, profile):
        snapshots={}
        for country_index,country in enumerate(self.countries):
            for slot in range(profile.get('crewSlotCounts',{}).get(country,0)):
                snapshots[f'{country}:{slot}']=profile_progression.crew_snapshot(profile,country_index*100+slot+1)
        changed=profile.get('crewSkillSnapshots')!=snapshots
        profile['crewSkillSnapshots']=snapshots
        return changed

    def _seed_country(self, profile, country):
        if country not in self.countries:
            raise ValueError('Unknown country')
        if country in profile['countryCrews']:
            return
        count=profile.setdefault('crewSlotCounts',{}).setdefault(country,3)
        groups = {group:[] for group in CREW_GROUPS}
        candidates = sorted(((name, v) for name, v in self.catalog.items()
            if v.get('country') == country and v.get('starter')),
            key=lambda item: (item[1].get('shopGroup') == 'ships', item[1]['shopOrder']))
        for name, definition in candidates:
            group = crew_group(definition)
            if group and len(groups[group]) < 2:
                groups[group].append(name)
                for field in ('ownedUnits', 'unlockedUnits'):
                    if name not in profile[field]:
                        profile[field].append(name)
        profile['countryCrews'][country] = {group: values + [''] * (count-len(values)) for group, values in groups.items()}
        self._seed_research_targets(profile)

    def _sync_pack_skins(self,profile):
        changed='ownedSkins' not in profile or 'selectedSkins' not in profile
        owned=profile.setdefault('ownedSkins',[]);selected=profile.setdefault('selectedSkins',{})
        for pack in self.pack_skins.values():
            for unit,skins in pack['includedSkins'].items():
                if unit not in profile['ownedUnits']:continue
                for skin in skins:
                    if skin not in owned:owned.append(skin);changed=True
                if unit not in selected:selected[unit]=skins[0].split('/',1)[1];changed=True
        return changed

    def _init_lineup_presets(self,profile):
        changed=False
        defaults={'army':'陆战','aviation':'空战','fleet':'海战'}
        # Slot groups are storage for lineups, not a matchmaking preference.
        # Freeze the old inferred mode once for saves that predate explicit selection.
        if not profile.get('options',{}).get('modeId'):
            group=profile.get('group','army');difficulty=profile['options'].get('difficulty','arcade')
            inferred='offline_army_realistic' if group=='helicopters' else f'offline_{group}_{difficulty}'
            profile['options']['modeId']=inferred if inferred in modes.MODES else 'offline_army_arcade'
            changed=True
        presets=profile.setdefault('lineupPresets',{})
        active=profile.setdefault('activeLineupPresets',{})
        migrate_titles=profile.get('lineupTitleVersion')!=1
        for country,stored in profile['countryCrews'].items():
            groups=profile['crewGroups'] if country==profile['country'] else stored
            if country not in presets:
                presets[country]=[{'id':group,'title':title,'group':group,'units':groups[group][:],'defaultTitleSymbol':group}
                    for group,title in defaults.items()]
                active[country]=profile['group'] if country==profile['country'] and profile['group']!='helicopters' else 'army'
                changed=True
            if migrate_titles:
                for p in presets[country]:
                    p.setdefault('defaultTitleSymbol',p['id'] if defaults.get(p['id'])==p['title'] else None)
        if migrate_titles:
            profile['lineupTitleVersion']=1
            changed=True
        return changed

    def _restore_recorded_statistics(self,profile):
        if profile.get('statisticsImportVersion')==2:return False
        known={r['id'] for r in profile.get('battleHistory',[])}
        starts={}
        for (raw,) in self.db.execute('SELECT result FROM operations'):
            receipt=json.loads(raw)
            saved=receipt.get('profile',{})
            active=receipt.get('battleContext') or saved.get('activeBattle')
            if active:
                active=copy.deepcopy(active)
                active.setdefault('difficulty',saved.get('options',{}).get('difficulty','arcade'))
                starts[active['id']]=active
        for record in profile.get('battleHistory',[]):
            start=starts.get(record['id'])
            if start:
                record.setdefault('startedAt',start.get('startedAt'))
                record.setdefault('mission',start.get('mission',''))
        for battle_id,raw in self.db.execute('SELECT id,summary FROM battles'):
            if battle_id in known or battle_id not in starts:continue
            result=json.loads(raw)
            # Old summaries contain pre-premium inputs, not authoritative paid totals.
            if result.get('paidSummaryVersion')!=1:
                result['silver']=None;result['experience']=None
            self._accumulate_battle_stats(profile,starts[battle_id],result,None)
        profile['battleHistory'].sort(key=lambda r:r.get('startedAt') or r.get('endedAt') or 0)
        profile['statisticsImportVersion']=2
        return True

    def _accumulate_battle_stats(self,profile,active,result,ended_at):
        lives=active.get('lives') or [{'unit':active['unit'],'startKills':0}]
        # Returning control to the same tank creates an accounting segment,
        # not another physical flyout. Validate that alias by full native EID.
        physical={}
        for index,life in enumerate(lives):
            original=index
            if life.get('resumedSupport') is True:
                original=life.get('resumedFromLifeIndex');eid=life.get('nativeEid')
                if type(original) is not int or not 0<=original<index \
                        or type(eid) is not int or not 0<eid<=0xffffffff:
                    physical[index]=None;continue
                source=lives[original];identity=f'eid:{eid}'
                if source.get('unit')!=life.get('unit') or source.get('nativeEid')!=eid \
                        or source.get('physicalLifeId')!=identity or life.get('physicalLifeId')!=identity \
                        or source.get('suspendedSupport') is not True or source.get('resumedSupport') is True:
                    physical[index]=None;continue
            physical[index]=original
        physical_origins={index for index in physical.values() if index is not None}
        support_segments=any(life.get('temporarySupport') is True
            or life.get('suspendedSupport') is True or life.get('resumedSupport') is True for life in lives)
        # Aggregate deaths alone cannot identify which suspended body died.
        # Only an accepted native action with exact life/EID can assign a unit.
        dead_physical=set()
        native_stats={}
        for event in active.get('actionRewards',{}).values():
            index=event.get('lifeIndex');eid=event.get('nativeEid')
            if type(index) is not int or not 0<=index<len(lives) \
                    or type(eid) is not int or not 0<eid<=0xffffffff:
                continue
            life=lives[index]
            if event.get('unit')!=life.get('unit') or eid!=life.get('nativeEid') or physical[index] is None:
                continue
            if event.get('kind')=='death':
                dead_physical.add(physical[index])
            if support_segments:
                source=native_stats.setdefault(physical[index],{})
                source['score']=source.get('score',0)+event.get('score',0)
                if event.get('kind')=='kill' and event.get('targetIsWorldAI') is not True:
                    source['kills']=source.get('kills',0)+1
                    group=self.catalog.get(event.get('target'),{}).get('shopGroup')
                    category={'army':'ground','aviation':'air','helicopters':'air','boats':'naval','ships':'naval'}.get(group)
                    if category:
                        source[category+'_kills']=source.get(category+'_kills',0)+1
                elif event.get('kind') in ('assist','capture') and event.get('targetIsWorldAI') is not True:
                    key={'assist':'assists','capture':'captures'}[event['kind']]
                    source[key]=source.get(key,0)+1
        definition=self.catalog[lives[0]['unit']]
        kind={'army':'tank','aviation':'air','boats':'test_ship','ships':'test_ship','helicopters':'helicopter'}.get(definition['shopGroup'],'other')
        diff=active.get('difficulty','arcade');mode=kind+'_'+('simulation' if diff=='simulator' else diff)
        kills=result.get('kills',0);deaths=result.get('deaths',0);won=int(result.get('won',False))
        stats=profile.setdefault('modeStats',{}).setdefault(mode,{'each_player_session':0,'each_player_victories':0,'flyouts':0,'kills_player_or_bot':0,'kills_ai':0,'score':0})
        stats['each_player_session']+=1;stats['each_player_victories']+=won;stats['flyouts']+=len(physical_origins)
        stats['kills_player_or_bot']+=kills;stats['score']+=result.get('score',0)
        ai_counts=rewards.mission_kill_counts(active,self.catalog)
        stats['kills_ai']=stats.get('kills_ai',0)+sum(ai_counts.values())
        actions=action_counters(result.get('actionCounters',{}))
        for key in ('assists','captures'):stats[key]=stats.get(key,0)+actions[key]
        mission_info=active.get('modeRules',{}).get('map') or self.missions.get(active.get('mission'),{})
        profile.setdefault('battleHistory',[]).append({'id':active['id'],'unit':active['unit'],'mission':active.get('mission',''),'missionLocName':mission_info.get('locName',''),'level':mission_info.get('level',''),'mode':mode,'kills':kills,'killCounts':result.get('killCounts',{}),'deaths':deaths,'assists':actions['assists'],'captures':actions['captures'],'won':bool(won),'silver':result.get('silver',0),'experience':result.get('experience',0),'score':result.get('score',0),'startedAt':active.get('startedAt'),'endedAt':ended_at})
        profile['battleHistory'][-1]['aiKillCounts']=ai_counts
        difficulty={'realistic':'historical','simulator':'simulation'}.get(diff,diff)
        table=profile.setdefault('unitStats',{}).setdefault(difficulty,{})
        counted=set()
        for index,life in enumerate(lives):
            unit=life['unit']
            entry=table.setdefault(unit,{'name':unit,'sessions':0,'victories':0,'flyouts':0,'kills':0,'deaths':0,'air_kills':0,'ground_kills':0,'naval_kills':0})
            if unit not in counted:entry['sessions']+=1;entry['victories']+=won;counted.add(unit)
            entry['flyouts']+=int(index in physical_origins)
            entry['deaths']+=int(index in dead_physical)
            if support_segments:
                # A bomb may kill after control returned to the tank. Its
                # actual source ledger, not the current segment's time, owns it.
                source=native_stats.get(index,{})
                for key in ('kills','air_kills','ground_kills','naval_kills','assists','captures','score'):
                    entry[key]=entry.get(key,0)+source.get(key,0)
                continue
            entry['kills']+=max(0,life.get('endKills',kills)-life.get('startKills',0))
            end=life.get('endKillCounts',result.get('killCounts',{}));start=life.get('startKillCounts',{})
            for category in ('air','ground','naval'):
                entry[category+'_kills']+=max(0,end.get(category,0)-start.get(category,0))
            if 'human' in end:
                entry['human_kills']=entry.get('human_kills',0)+max(0,end['human']-start.get('human',0))
            end_actions=life.get('endActionCounters',actions);start_actions=life.get('startActionCounters',{})
            for key in ('assists','captures','score'):
                entry[key]=entry.get(key,0)+max(0,end_actions.get(key,0)-start_actions.get(key,0))
        # Aggregate once per source model, including projectiles that impact
        # after a control handoff. Repeated lives must not duplicate AI kills.
        for unit in counted:
            entry=table[unit]
            ai_counts=rewards.mission_kill_counts(active,self.catalog,source_unit=unit)
            entry['ai_kills']=entry.get('ai_kills',0)+sum(ai_counts.values())
            for category,amount in ai_counts.items():
                key='ai_'+category+'_kills'
                entry[key]=entry.get(key,0)+amount

    def _save_active_lineup(self,profile):
        self._init_lineup_presets(profile)
        country=profile['country']
        preset=next((p for p in profile['lineupPresets'][country] if p['id']==profile['activeLineupPresets'][country]),None)
        if preset and preset['group']==profile['group']:
            preset['units']=profile['crewGroups'][profile['group']][:]

    def _select_lineup(self,profile,preset):
        count=profile['crewSlotCounts'][profile['country']]
        profile['group']=preset['group']
        profile['crewGroups'][preset['group']]=(preset['units']+['']*count)[:count]
        values=profile['crewGroups'][preset['group']]
        profile['selectedUnit']=profile['selectedUnit'] if profile['selectedUnit'] in values else next((u for u in values if u),'')
        profile['activeLineupPresets'][profile['country']]=preset['id']

    def _switch_country(self, profile, country):
        self._seed_country(profile, country)
        previous = profile['country']
        profile['countryCrews'][previous] = copy.deepcopy(profile['crewGroups'])
        profile['countrySelections'].setdefault(previous, {})[profile['group']] = profile['selectedUnit']
        profile['country'] = country
        profile['crewGroups'] = copy.deepcopy(profile['countryCrews'][country])
        selected_id=profile.get('activeLineupPresets',{}).get(country)
        preset=next((p for p in profile.get('lineupPresets',{}).get(country,[]) if p['id']==selected_id),None)
        if preset:
            self._select_lineup(profile,preset)
        active = profile['crewGroups'][profile['group']]
        remembered = profile['countrySelections'].get(country, {}).get(profile['group'])
        profile['selectedUnit'] = remembered if remembered in active else next((u for u in active if u), '')

    def _rank_available(self, profile, definition):
        required = definition.get('previousRankRequired', 0)
        if required == 0:
            return True
        return sum(1 for name in profile['ownedUnits']
            if (candidate := self.catalog[name]).get('country') == definition.get('country')
            and candidate.get('rankType') == definition.get('rankType')
            and candidate.get('rank') == definition.get('rank', 1)-1) >= required

    def _can_research(self, profile, unit):
        definition = self._unit(unit)
        previous = definition.get('previousUnit')
        return (unit not in self.squadron_vehicles and definition.get('inShop', False) and definition.get('normalResearch', True) and not definition.get('gold') and not definition.get('gift')
            and self._ownership_requirement_met(profile,definition)
            and not definition.get('event') and not definition.get('marketplaceItemdefId') and not definition.get('masterUnit')
            and unit not in profile['ownedUnits'] and self._rank_available(profile, definition)
            and (not previous or previous in profile['ownedUnits']))

    def _award_research(self, profile, played_unit, amount):
        definition = self.catalog[played_unit]
        key = definition['country'] + ':' + definition['shopGroup']
        target = profile['researchTargets'].get(key)
        added=0
        if target and self._can_research(profile, target):
            previous=profile['researchExperience'].get(target,0)
            added=min(amount,max(0,self.catalog[target].get('research',0)-previous))
            value=previous+added
            profile['researchExperience'][target] = value
            if value >= self.catalog[target].get('research', 0) and target not in profile['unlockedUnits']:
                self._complete_research(profile,target)
        if amount>added:
            reserve=profile.setdefault('researchOverflow',{})
            reserve[key]=reserve.get(key,0)+amount-added

    def _seed_research_targets(self, profile):
        """Fill only missing branch targets; never replace a player's choice."""
        targets = profile.setdefault('researchTargets', {})
        pending = profile.setdefault('pendingResearchPurchases', {})
        changed = False
        unlocked = set(profile['unlockedUnits'])
        # A catalog correction can lower the threshold below RP already earned.
        # Finish only ordinary, still-eligible research at the current threshold.
        for name, amount in profile.get('researchExperience', {}).items():
            definition = self.catalog.get(name, {})
            required = definition.get('research', 0)
            if name in unlocked or not 0 < required <= amount or not self._can_research(profile, name):
                continue
            profile['unlockedUnits'].append(name)
            branch = definition['country'] + ':' + definition['shopGroup']
            if targets.get(branch) == name and not pending.get(branch):
                pending[branch] = name
            changed = True
        # Retire invalid old automatic targets without deleting earned RP or
        # owned vehicles. A completed branch retains its unspent RP reserve.
        for key, target in list(targets.items()):
            if target and (target not in self.catalog or not self.catalog[target].get('normalResearch', True)):
                targets[key] = ''
                changed = True
        for key, target in list(pending.items()):
            if target and (target not in self.catalog or not self.catalog[target].get('normalResearch', True)):
                pending.pop(key, None)
                changed = True
        branches = sorted({(v['country'], v['shopGroup']) for v in self.catalog.values()
                           if v.get('inShop') and v.get('research', 0) > 0})
        for country, group in branches:
            key = country + ':' + group
            if targets.get(key) or pending.get(key):
                continue
            candidates = [(name, value) for name, value in self.catalog.items()
                          if value['country'] == country and value['shopGroup'] == group
                          and name not in profile['unlockedUnits']
                          and value.get('research', 0) > 0 and self._can_research(profile, name)]
            if not candidates:
                continue
            candidates.sort(key=lambda item: (item[1].get('rank', 99),
                item[1].get('shopOrder', 999999), item[1].get('research', 0), item[0]))
            targets[key] = candidates[0][0]
            changed = True
        return changed

    def _apply_research_overflow(self,profile,unit):
        definition=self.catalog[unit]
        key=definition['country']+':'+definition['shopGroup']
        amount=profile.setdefault('researchOverflow',{}).pop(key,0)
        if amount:self._award_research(profile,unit,amount)

    def _complete_research(self,profile,unit):
        if unit not in profile['unlockedUnits']:profile['unlockedUnits'].append(unit)
        definition=self.catalog[unit]
        profile.setdefault('pendingResearchPurchases',{})[definition['country']+':'+definition['shopGroup']]=unit

    def _advance_research_after_purchase(self,profile,unit):
        definition=self.catalog[unit];key=definition['country']+':'+definition['shopGroup']
        if profile.get('pendingResearchPurchases',{}).get(key)!=unit:return
        candidates=[(name,d) for name,d in self.catalog.items() if d['country']==definition['country'] and d['shopGroup']==definition['shopGroup']
            and name not in profile['unlockedUnits'] and self._can_research(profile,name)]
        candidates.sort(key=lambda pair:(pair[1].get('previousUnit')!=unit,pair[1].get('shopOrder',999999)))
        profile['researchTargets'][key]=candidates[0][0] if candidates else ''
        profile['pendingResearchPurchases'].pop(key,None)

    def _validate_player_loadout(self, profile, active, unit, loadout, event):
        dynamic_battle_ratings.validate_loadout(active, unit, loadout)
        if event:
            return
        if _is_nuclear_loaner(active.get('modeRules'), unit):
            # nt_ event loaners are not in ownedUnits and their native presets
            # (nuclear or conventional) reference event modifications the player
            # does not own. dynamic_battle_ratings.validate_loadout() above still
            # checks the loadout shape; skip modification/ammunition ownership.
            return
        offered = next((offer for offer in spawn_points.support_offers(active) if offer['unit'] == unit), None)
        if offered is not None:
            weapon_entitlements.validate_fixed(loadout, offered['weapon'])
        else:
            weapon_entitlements.validate(profile, unit, loadout)
            modifications.validate_ammunition_selection(profile, unit, (loadout or {}).get('bullets', []))

    def _begin_life(self, profile, payload, operation):
        active = profile.get('activeBattle')
        if not active or active['id'] != payload.get('battleId'):
            raise Conflict('Battle is not the active local sortie')
        if active.get('deploymentPending'):raise Conflict('Deploy before respawning')
        if active.get('supportControl',{}).get('phase') in ('reserved','controlled'):
            raise Conflict('Complete the native support-control handoff before deploying another vehicle')
        unit = payload.get('unit')
        event = great_war.is_event(active.get('modeRules')) or infantry.is_event(active.get('modeRules'))
        if not self._battle_unit_allowed(profile,active,unit):
            if event:
                raise ValueError('只能使用当前阵营尚未出战的活动载具重生。')
            raise ValueError('Respawn vehicle must be an owned crew vehicle for this battle')
        self._validate_player_loadout(profile, active, unit, payload.get('loadout'), event)
        lives = active.setdefault('lives',[{'unit':active['unit'],'startKills':0}])
        repeated=any(life['unit']==unit for life in lives)
        needs_backup=repeated and not modes.is_naval_ec(active.get('modeRules')) and not active.get('customRoom') and 'infantryUnits' not in active.get('modeRules',{}) and not modes.is_free_naval_reserve(active.get('modeRules',{}),unit,self.catalog) and not _is_nuclear_escalation(active.get('modeRules',{}))
        if (not active.get('modeRules') and len(lives) >= 3) or needs_backup and not battle_backups.can_use(profile,active,unit,self.catalog):
            raise ValueError('No unused respawn remains for this vehicle')
        backup=None
        if needs_backup:
            backup=battle_backups.consume(profile,active,unit,payload.get('spareUid'),self.catalog,operation)
        spawn_points.spend(active,unit,f'life:{len(lives)}',payload.get('loadout'))
        if not event and self._is_owned(profile,unit):
            crew_replenish.prepare(profile,payload,self.catalog)
        if not event and self._is_owned(profile,unit):
            modifications.prepare_ammunition(profile,unit,payload.get('ammunition',[]))
        kills = integer(payload.get('kills',0), 'current kills',10000)
        if kills < lives[-1]['startKills']:
            raise ValueError('Cumulative kills cannot decrease between lives')
        categories=kill_counts(payload.get('killCounts',{}),kills,infantry_mode='infantryUnits' in active.get('modeRules',{}))
        if any(categories[k]<lives[-1].get('startKillCounts',{}).get(k,0) for k in categories):raise ValueError('Kill categories cannot decrease between lives')
        actions=action_counters(payload.get('actionCounters',{}))
        if any(actions[k]<lives[-1].get('startActionCounters',{}).get(k,0) for k in actions):raise ValueError('Action counters cannot decrease between lives')
        lives[-1]['endKills'] = kills
        lives[-1]['endKillCounts']=categories
        lives[-1]['endActionCounters']=actions
        lives.append({'unit':unit,'startKills':kills,'startKillCounts':categories,'startActionCounters':actions,
            'crewAssignment':None if event else profile_progression.crew_assignment(profile,unit,self.catalog,active['crewGroup'])})
        if backup is not None:
            lives[-1]['backupDeployment']=backup
        if not event and self._is_owned(profile, unit):
            crew_replenish.capture_auto_refill(profile,payload,len(lives)-1)
        rewards.capture_talismans(profile,active)
        spawn_points.refresh_quotes(active)

    def _ground_respawn(self, profile, action, payload, operation):
        active = profile.get('activeBattle')
        if not active or active['id'] != payload.get('battleId'):
            raise Conflict('对局状态已更新，请重试。')
        mode = active.get('modeRules') or {}
        if mode.get('id') != 'offline_army_realistic' or mode.get('eventId') or mode.get('cooperative'):
            raise ValueError('此出战流程仅适用于普通陆战历史模式。')
        token = payload.get('spawnToken')
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', token):
            raise ValueError('无效的出战请求编号。')
        pending = active.get('groundRespawn')
        finished = active.get('groundRespawnLast') or {}
        if finished.get('token') == token:
            return
        if action == 'reserve_ground_respawn':
            if pending:
                if pending['token'] == token:
                    return
                raise Conflict('已有陆战出战请求正在处理。')
            if self._unit(payload.get('unit')).get('shopGroup') != 'army':
                raise ValueError('此出战流程仅适用于地面载具。')
            # Validate spending, backup choice and loadout against the same code
            # as a confirmed life. All prospective mutations stay in this copy.
            self._begin_life(copy.deepcopy(profile), payload, operation)
            active['groundRespawn'] = {'token': token, 'payload': payload, 'operation': operation}
            return
        if not pending or pending['token'] != token:
            if action == 'cancel_ground_respawn':
                return
            raise Conflict('未找到对应的陆战出战请求。')
        if action == 'confirm_ground_respawn':
            self._begin_life(profile, pending['payload'], pending['operation'])
        active['groundRespawnLast'] = {'token': token, 'confirmed': action == 'confirm_ground_respawn'}
        del active['groundRespawn']

    def _infantry_spawn(self, profile, action, payload, operation):
        active = profile.get('activeBattle')
        if not active or active['id'] != payload.get('battleId') or 'infantryUnits' not in active.get('modeRules', {}):
            raise Conflict('步兵部署请求不属于当前对局。')
        token = payload.get('spawnToken')
        if not isinstance(token, str) or not re.fullmatch(r'inf-[0-9]{1,20}-[0-9]{1,20}', token):
            raise ValueError('无效的步兵部署请求编号。')
        pending = active.get('infantrySpawn')
        last = active.get('lastInfantrySpawn', {})
        if action == 'reserve_infantry_spawn':
            entry_mode = payload.get('entryMode')
            if entry_mode is not None and (entry_mode != 'mission_start' or not active['deploymentPending'] or active['lives']):
                raise ValueError('首发任务不能用于战斗中的重生。')
            if active['deploymentPending'] and entry_mode is None:
                # Every staging wing is a live human, even when the next card
                # is a vehicle. Reject before the old GUI submits changeUnit.
                raise ValueError('当前步兵界面使用旧的首发方式。请安装步兵首次部署修正版 GUI 后重新进入活动。')
            if last.get('token') == token:
                raise Conflict('此部署请求已结束。')
            if pending:
                if pending['token'] == token and pending['payload'] == payload:
                    return
                raise Conflict('已有部署正在进行。')
            if type(payload.get('lifeIndex')) is not int or payload['lifeIndex'] != len(active['lives']):
                raise Conflict('步兵出战次数已更新。')
            selected = infantry.selection(active, payload)
            if not active['deploymentPending']:
                self._begin_life(copy.deepcopy(profile), payload, operation)
            active['infantrySpawn'] = dict(token=token, payload=payload, selected=selected)
            return
        confirmed = action == 'confirm_infantry_spawn'
        if last.get('token') == token and last.get('confirmed') == confirmed:
            if confirmed and last['unit'] != payload.get('unit'):
                raise Conflict('出生回执与已确认的部署单位不一致。')
            if (confirmed and 'entryEid' in last and
                    (type(payload.get('entryEid')) is not int or last['entryEid'] != payload['entryEid'])):
                raise Conflict('出生回执与已确认的玩家实体不一致。')
            return
        if not pending or pending['token'] != token:
            raise Conflict('此部署请求已失效。')
        receipt = dict(token=token, confirmed=confirmed, unit=pending['payload']['unit'])
        if confirmed:
            request = pending['payload']
            if payload.get('unit') != request['unit']:
                raise Conflict('实际出生单位与部署选择不一致。')
            if active['deploymentPending'] and request.get('entryMode') != 'mission_start':
                raise Conflict('旧的首发预订不能确认出生，请重新进入活动。')
            if request.get('entryMode') == 'mission_start' or request.get('requireControlledEid') is True:
                eid = payload.get('entryEid')
                if type(eid) is not int or not 0 < eid < 0xffffffff:
                    raise ValueError('未观察到所选单位的原生控制回执。')
                receipt['entryEid'] = eid
            if active['deploymentPending']:
                active['unit'] = request['unit']
                active['lives'] = [dict(unit=request['unit'], startKills=0,
                                        startKillCounts=kill_counts({}, 0), crewAssignment=None)]
                active['deploymentPending'] = False
            else:
                self._begin_life(profile, request, operation)
            active['lives'][-1].update(pending['selected'])
            if 'entryEid' in receipt:
                # Combat/reward source EIDs are bound separately by record_action.
                active['lives'][-1]['entryEid'] = receipt['entryEid']
                active['lives'][-1]['spawnToken'] = token
        active['lastInfantrySpawn'] = receipt
        del active['infantrySpawn']

    @staticmethod
    def _battle_result_facts(active, payload):
        kills = integer(payload.get('kills', 0), 'kills', 10000)
        categories = kill_counts(payload.get('killCounts', {}), kills,
                                infantry_mode='infantryUnits' in active.get('modeRules', {}))
        actions = action_counters(payload.get('actionCounters', {}))
        last = active['lives'][-1]
        if kills < last['startKills'] or any(categories[k] < last.get('startKillCounts', {}).get(k, 0) for k in categories):
            raise ValueError('Final kill counters cannot decrease')
        if any(actions[k] < last.get('startActionCounters', {}).get(k, 0) for k in actions):
            raise ValueError('Final action counters cannot decrease')
        score = integer(payload.get('score', 0), 'score', 10000000)
        if actions['score'] > score:
            raise ValueError('Action score cannot exceed final score')
        if active.get('modeRules', {}).get('group') == 'fleet':
            integer(payload.get('nativeNavalDamage', 0), 'native naval damage', 0x7fffffff)
        return (kills, categories, actions, integer(payload.get('deaths', 0), 'deaths', 10000),
                integer(payload.get('silver', 0), 'silver reward', 10000000),
                integer(payload.get('experience', 0), 'experience reward', 10000000), score,
                battle_participation.samples(active, payload))

    def apply(self, command: dict, *, combat_delta=False, profile_delta=False, settlement_delta=False):
        if not isinstance(command, dict):
            raise ValueError("Expected a command object")
        operation = command.get("operationId")
        if not isinstance(operation, str) or not 8 <= len(operation) <= 100:
            raise ValueError("An operationId between 8 and 100 characters is required")
        action = command.get("action")
        if not isinstance(action, str):
            raise ValueError("Unknown offline action")
        payload = command.get("payload", {})
        if not isinstance(payload, dict):
            raise ValueError("Expected an action payload object")
        with self.lock:
            compact_settlement = settlement_delta and action in ('record_battle', 'settle_pending_battle')
            receipt_fields = 'result' if compact_settlement else '1'
            old = self.db.execute(f"SELECT {receipt_fields} FROM operations WHERE id=?", (operation,)).fetchone()
            if old:
                if self.snapshot_dirty and action not in COMBAT_EVENT_ACTIONS:
                    self._publish()
                if compact_settlement:
                    current_revision = self.db.execute("SELECT revision FROM profile WHERE id=1").fetchone()[0]
                    delta = json.loads(old[0]).get('settlementDelta')
                    if (delta and delta['revision'] == current_revision
                            and delta['baseRevision'] == command.get('revision')
                            and delta['battleHistoryAppend']['id'] == payload.get('battleId')):
                        return delta
                # A retry must not make the GUI revert to an older snapshot.
                return self.read()
            current_revision, previous_encoded = self._read_encoded()
            if command.get("revision") != current_revision:
                raise Conflict("Profile changed; refresh before editing")
            # Rejected commands discard this private copy without modifying the save.
            profile = json.loads(previous_encoded)
            if action == 'record_battle' and payload.get('matchCompleted') is False and not (profile.get('activeBattle') or {}).get('nuclearDetonation'):
                action = 'defer_battle'
                compact_settlement = False
            owned_before = len(profile['ownedUnits'])
            supply_candidates = []
            battle_record = None
            interrupted_record = None
            pending_record = None
            if action == 'activate_wager' and payload.get('interruptedBattleId') is not None:
                previous=profile.get('activeBattle')
                if previous is None or payload['interruptedBattleId']!=previous['id']:
                    raise Conflict('对局状态已更新，请重试。')
                interrupted_record=(previous['id'],time.time(),json.dumps(previous))
                self._finish_custom_room(previous)
                profile['activeBattle']=None
                payload={key:value for key,value in payload.items() if key!='interruptedBattleId'}
            resetting = action == 'reset_profile'
            if resetting:
                if (type(payload.get('confirmations')) is not int or payload['confirmations'] != 2
                    or payload.get('confirmation') != 'RESET_LOCAL_PROFILE'):
                    raise ValueError('Two confirmations are required to reset this local profile')
                if type(payload.get('expectedRevision')) is not int or payload['expectedRevision'] != current_revision:
                    raise Conflict('Profile changed during confirmation; confirm the reset again')
                profile = self._fresh_profile()
                battle_pass.sync(profile, self.catalog, time.time())
            elif action.startswith('pass_'):
                battle_pass.command(self, profile, action, payload, operation, time.time())
            elif action == "grant_currency":
                currency = payload.get("currency")
                if currency != "gold":
                    raise ValueError("Silver Lions must be purchased with Golden Eagles in the store")
                amount = integer(payload.get("amount"), "amount", 1_000_000_000)
                profile[currency] = integer(profile[currency] + amount, currency)
            elif action in ('join_squadron','leave_squadron','select_squadron_research','buy_squadron_vehicle','squadron_lobby','acknowledge_squadron_research'):
                previous = profile.get('activeBattle')
                recovery_id = payload.get('interruptedBattleId')
                if previous:
                    if recovery_id != previous['id'] or recovery_id != self.recoverable_battle_id:
                        raise Conflict('请返回机库后操作。')
                    interrupted_record = (previous['id'], time.time(), json.dumps(previous))
                    self._finish_custom_room(previous)
                    profile['activeBattle'] = None
                elif recovery_id is not None:
                    raise Conflict('对局状态已更新，请重试。')
                now = time.time()
                if action == 'join_squadron':
                    squadrons.join(profile,payload.get('id'),self.squadron_directory,now,self.squadron_vehicles)
                    self.squadron_lobby_since = time.monotonic()
                elif action == 'leave_squadron':
                    squadrons.leave(profile,now,self.squadron_vehicles)
                elif action == 'select_squadron_research':
                    squadrons.select_research(profile,payload.get('unit'),self.squadron_vehicles,now)
                elif action == 'buy_squadron_vehicle':
                    squadrons.buy(profile,payload.get('unit'),self.squadron_vehicles)
                elif action == 'acknowledge_squadron_research':
                    state = squadrons.settle(profile,now,self.squadron_vehicles)
                    if payload.get('unit') and state.get('completedUnit') == payload['unit']:
                        state.pop('completedUnit')
                        state.pop('completionAward',None)
                else:
                    membership = profile.get('squadron',{})
                    elapsed = time.monotonic() - self.squadron_lobby_since
                    if interrupted_record is None and (not membership.get('id') or (membership.get('day') == squadrons.period(now) and elapsed < 900)):
                        if profile_delta:
                            return {'schemaVersion': SCHEMA, 'revision': current_revision, 'profileUnchanged': True}
                        return {'schemaVersion': SCHEMA, 'revision': current_revision, 'profile': profile}
                    squadrons.settle(profile,now,self.squadron_vehicles)
                    if elapsed >= 900:
                        squadrons.add_activity(profile,now,self.squadron_vehicles)
                        self.squadron_lobby_since = time.monotonic()
            elif action == 'claim_store_item':
                claim_store_items(profile,self.store_items,payload,operation,int(time.time()))
            elif action == 'purchase_market_item':
                product_id=payload.get('product')
                if not isinstance(product_id,str):
                    raise ValueError('Unknown local market item')
                product=self.market_items.get(product_id)
                if product is None:
                    raise ValueError('Unknown local market item')
                price=market.validate_quote(payload.get('quote'),product_id,self.market_quote_key,generation=profile['battleCount'])
                unit=product['unit']
                if unit in profile['ownedUnits']:
                    raise ValueError('This vehicle is already owned')
                if price>profile['gaijinCoins']:
                    raise ValueError('Not enough Gaijin Coins')
                profile['gaijinCoins']-=price
                for field in ('ownedUnits','unlockedUnits'):
                    if unit not in profile[field]:profile[field].append(unit)
                profile['marketReceipts'].append({'id':operation,'product':product_id,'title':product['title'],
                    'gaijinCostCents':price,'purchasedAt':int(time.time()),'units':[unit],'image':product['image']})
            elif action == 'set_showcase':
                name=payload.get('name');settings=payload.get('settings',{})
                allowed={'favorite_mode':{'mode'},'battle_hardened':{'h_mode'},'favorite_unit':{'unit','difficulty'},'unit_collector':{'units'}}
                if name not in allowed or not isinstance(settings,dict) or set(settings)-allowed[name]:raise ValueError('Unsupported profile showcase settings')
                for field,value in settings.items():
                    if field=='units':
                        if len(profile['ownedUnits'])<500:raise ValueError('Vehicle collector requires 500 owned vehicles')
                        if not isinstance(value,list) or len(value)>3 or any(not isinstance(u,str) or (u and u not in profile['ownedUnits']) for u in value):raise ValueError('Invalid collector vehicles')
                        continue
                    if not isinstance(value,str) or len(value)>80:raise ValueError('Invalid showcase value')
                    if field=='unit' and value not in profile['ownedUnits']:raise ValueError('Showcase vehicle is not owned')
                    if field=='difficulty' and value not in ('arcade','historical','simulation'):raise ValueError('Invalid showcase difficulty')
                    if field in ('mode','h_mode') and value not in ('air_arcade','air_realistic','air_simulation','tank_arcade','tank_realistic','tank_simulation','test_ship_arcade','test_ship_realistic'):raise ValueError('Invalid showcase mode')
                profile.setdefault('showcases',{})['current']=name
                profile['showcases'][name]=copy.deepcopy(settings)
            elif action == 'set_skin':
                unit=payload.get('unit');self._unit(unit);skin=payload.get('skin')
                if not self._is_owned(profile,unit) or 'skin' not in payload:
                    raise ValueError('A skin selection requires an owned vehicle')
                if skin is not None and (not isinstance(skin,str) or (skin != 'default'
                        and skin not in self.vehicle_camouflages.get(unit, ())
                        and f'{unit}/{skin}' not in profile.get('ownedSkins', []))):
                    raise ValueError('Unknown camouflage for this vehicle')
                profile['selectedSkins'][unit]=skin
            elif action == 'set_appearance':
                if not payload or set(payload) - set(self.cosmetics):
                    raise ValueError('Unknown profile appearance field')
                for field, value in payload.items():
                    if not isinstance(value, str) or not isinstance(self.cosmetics[field], list) or value not in self.cosmetics[field]:
                        raise ValueError('Profile image does not exist in this client')
                    profile[field] = value
            elif action == "edit_profile":
                if set(payload) - {"name", "silver", "gold", "gaijinCoins", "experience", "freeExperience", "playerLevel"}:
                    raise ValueError("Unsupported profile field")
                for key, value in payload.items():
                    if key == 'playerLevel':
                        profile_progression.set_player_level(profile,value)
                        continue
                    if key == "name":
                        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 32:
                            raise ValueError("Name must contain 1 to 32 characters")
                        value = value.strip()
                    else:
                        value = integer(value, key)
                    profile[key] = value
            elif action == 'redeem_code':
                code=payload.get('code','')
                if not isinstance(code,str) or len(code)>64:
                    raise ValueError('Invalid bonus code')
                code=code.strip().upper()
                codes = schema_compat.load_catalog_tolerant(
                    Path(__file__).resolve().parents[1] / 'data/bonus-codes.json',
                    name='bonus-codes',
                )
                reward=codes.get(code)
                if reward is None:
                    raise ValueError('Bonus code not found')
                if code in profile['redeemedCodes']:
                    raise ValueError('Bonus code already activated')
                # Codes never create GE/GJN; those currencies belong to the editor.
                days=integer(reward.get('premiumDays',0),'bonus premium days',365)
                if days:
                    profile['premiumUntil']=max(int(time.time()),profile['premiumUntil'])+days*86400
                profile['redeemedCodes'].append(code)
            elif action == 'select_country':
                self._switch_country(profile, payload.get('country'))
            elif action == 'set_research':
                unit = payload.get('unit')
                definition = self._unit(unit)
                if not self._can_research(profile, unit) or unit in profile['unlockedUnits']:
                    raise ValueError('Vehicle is not available for research')
                profile['researchTargets'][definition['country']+':'+definition['shopGroup']] = unit
                profile.get('pendingResearchPurchases',{}).pop(definition['country']+':'+definition['shopGroup'],None)
                self._apply_research_overflow(profile,unit)
            elif action in ('create_lineup','rename_lineup','delete_lineup','move_lineup','select_lineup'):
                if profile['activeBattle']:raise ValueError('Cannot change presets during a battle')
                self._save_active_lineup(profile)
                country=profile['country'];presets=profile['lineupPresets'][country]
                preset=next((p for p in presets if p['id']==payload.get('id')),None)
                if action=='create_lineup':
                    if len(presets)>=25:raise ValueError('Maximum 25 lineup presets reached')
                    title=payload.get('title','编组')
                    if not isinstance(title,str) or not 1<=len(title.strip())<=32:raise ValueError('Invalid preset name')
                    source=preset or {'group':profile['group'],'units':profile['crewGroups'][profile['group']][:]}
                    item=copy.deepcopy(source);item.update(id=uuid.uuid4().hex,title=title.strip(),defaultTitleSymbol=None)
                    presets.append(item)
                else:
                    if preset is None:raise ValueError('Unknown lineup preset')
                    if action=='select_lineup':self._select_lineup(profile,preset)
                    elif action=='rename_lineup':
                        title=payload.get('title')
                        if not isinstance(title,str) or not 1<=len(title.strip())<=32:raise ValueError('Invalid preset name')
                        preset['title']=title.strip()
                        preset['defaultTitleSymbol']=None
                    elif action=='delete_lineup':
                        if len(presets)<=1:raise ValueError('Keep at least one lineup preset')
                        presets.remove(preset)
                        if profile['activeLineupPresets'][country]==preset['id']:self._select_lineup(profile,presets[0])
                    else:
                        offset=payload.get('offset')
                        if not isinstance(offset,int) or abs(offset)>25:raise ValueError('Invalid preset offset')
                        index=presets.index(preset);presets.pop(index);presets.insert(max(0,min(len(presets),index+offset)),preset)
            elif action == 'reorder_crew_slots':
                if profile.get('activeBattle'):
                    raise ValueError('Cannot rearrange crew slots during a battle')
                country = profile['country']
                preset_id = profile['activeLineupPresets'][country]
                if payload.get('country') != country or payload.get('id') != preset_id:
                    raise Conflict('The active crew preset changed')
                count = profile['crewSlotCounts'][country]
                first_id = self.countries.index(country) * 100 + 1
                expected = set(range(first_id, first_id + count))
                order = payload.get('crewIds')
                if not isinstance(order, list) or len(order) != count \
                        or any(type(crew_id) is not int for crew_id in order) or set(order) != expected:
                    raise ValueError('Crew order must include each current slot exactly once')
                preset = next(p for p in profile['lineupPresets'][country] if p['id'] == preset_id)
                preset['crewOrder'] = order[:]
            elif action == 'purchase_crew_slot':
                country=payload.get('country',profile['country'])
                if country not in self.countries:raise ValueError('Unknown country')
                self._seed_country(profile,country)
                count=profile['crewSlotCounts'][country]
                if count>=self.crew_costs['maximum']:raise ValueError('Maximum crew slots reached')
                cost=self.crew_costs['slots'][count]
                if profile['silver']<cost['cost'] or profile['gold']<cost['costGold']:
                    raise ValueError('Insufficient currency for crew slot')
                profile['silver']-=cost['cost'];profile['gold']-=cost['costGold']
                groups=profile['crewGroups'] if country==profile['country'] else profile['countryCrews'][country]
                for group in CREW_GROUPS:groups[group].append('')
                profile['crewSlotCounts'][country]=count+1
                profile['countryCrews'][country]=copy.deepcopy(groups)
            elif action == 'convert_research':
                unit=payload.get('unit');definition=self._unit(unit)
                if not self._can_research(profile,unit) or unit in profile['unlockedUnits']:
                    raise ValueError('Vehicle is not available for research')
                amount=integer(payload.get('amount'),'research amount')
                remaining=max(0,definition['research']-profile['researchExperience'].get(unit,0))
                if not 0<amount<=remaining:raise ValueError('Invalid research amount')
                rate=self.research_rules['researchPointsPerGoldenEagle']
                gold=(amount+rate-1)//rate
                if profile['freeExperience']<amount:raise ValueError('Insufficient convertible research points')
                if profile['gold']<gold:raise ValueError('Insufficient gold')
                profile['freeExperience']-=amount;profile['gold']-=gold
                profile['researchExperience'][unit]=definition['research']-remaining+amount
                if amount==remaining:self._complete_research(profile,unit)
            elif action == 'train_crew_skills':
                profile_progression.train_crew(profile,payload)
                self._sync_crew_skill_snapshots(profile)
            elif action == 'purchase_crew_points':
                profile_progression.purchase_crew_points(profile,payload)
                self._sync_crew_skill_snapshots(profile)
            elif action == 'purchase_full_crew':
                if profile.get('activeBattle'):
                    raise Conflict('请返回机库后训练乘员。')
                profile_progression.purchase_full_crew(profile,payload)
                self._sync_crew_skill_snapshots(profile)
            elif action == 'purchase_crew_type_max':
                if profile.get('activeBattle'):
                    raise Conflict('请返回机库后训练乘员。')
                profile_progression.purchase_crew_type_max(profile,payload)
                self._sync_crew_skill_snapshots(profile)
            elif action == 'assign_crews':
                assignments = payload.get('assignments')
                if not isinstance(assignments, list) or not 1 <= len(assignments) <= self.crew_costs['maximum']:
                    raise ValueError('Invalid number of crew assignments')
                for assignment in assignments:
                    if not isinstance(assignment, dict):
                        raise ValueError('Invalid crew assignment')
                    crew_id = integer(assignment.get('crewId'), 'crew identifier', 10000)
                    country_index, slot = divmod(crew_id-1, 100)
                    if country_index < 0 or country_index >= len(self.countries):
                        raise ValueError('Unknown crew slot')
                    country = self.countries[country_index]
                    self._seed_country(profile,country)
                    if slot>=profile['crewSlotCounts'][country]:raise ValueError('Unknown crew slot')
                    unit = assignment.get('unit')
                    if unit == '':
                        group = assignment.get('group', profile['group'])
                        if group not in CREW_GROUPS:
                            raise ValueError('Unknown crew group')
                        self._seed_country(profile, country)
                        groups = profile['crewGroups'] if country == profile['country'] else profile['countryCrews'][country]
                        removed = groups[group][slot]
                        groups[group][slot] = ''
                        if country == profile['country'] and profile['selectedUnit'] == removed:
                            profile['selectedUnit'] = next((name for name in groups[group] if name), '')
                        continue
                    definition = self._unit(unit)
                    if definition.get('masterUnit'):
                        raise ValueError('分体防空发射车随雷达车使用，不能单独编入乘员组。')
                    unit_group = crew_group(definition)
                    group = assignment.get('group',profile['group'])
                    if not self._is_owned(profile,unit) or definition['country'] != country or unit_group is None or group not in CREW_GROUPS:
                        raise ValueError('Vehicle does not belong to this crew country or is not owned')
                    self._seed_country(profile, country)
                    groups = profile['crewGroups'] if country == profile['country'] else profile['countryCrews'][country]
                    training = profile['crewTraining'].setdefault(f'{country}:{group}:{slot}', [])
                    for other_group in CREW_GROUPS:
                        for name in profile['crewTraining'].get(f'{country}:{other_group}:{slot}',[]):
                            if name not in training:training.append(name)
                    cost = 0 if unit in training or groups[group][slot] == unit else definition.get('trainingSilver', 0)
                    if cost > profile['silver']:
                        raise ValueError('Insufficient Silver Lions for crew training')
                    profile['silver'] -= cost
                    if unit not in training:
                        training.append(unit)
                    groups[group] = ['' if old == unit else old for old in groups[group]]
                    groups[group][slot] = unit
                    if country == profile['country'] and group == profile['group']:
                        profile['selectedUnit'] = unit
            elif action in ("unlock_unit", "grant_unit", "purchase_unit", "select_unit"):
                unit = payload.get('unit')
                definition = self._unit(unit)
                if definition.get('masterUnit') and definition['masterUnit'] not in profile['ownedUnits']:
                    raise ValueError('Unlock and purchase the radar vehicle before using its launcher')
                if action in ("unlock_unit", "grant_unit") and unit not in profile["unlockedUnits"]:
                    profile["unlockedUnits"].append(unit)
                if action == "purchase_unit":
                    if not self._ownership_requirement_met(profile,definition):
                        raise ValueError('Own a qualifying vehicle from this country before purchasing this helicopter')
                    if definition.get('event') or definition.get('marketplaceItemdefId'):
                        raise ValueError('Event vehicles are only available in the local Gaijin market')
                    if definition.get('masterUnit'):
                        raise ValueError('This launcher is supplied with its radar vehicle')
                    premium = bool(definition.get('gold'))
                    if not definition.get('inShop') or definition.get('gift'):
                        raise ValueError('Use the local pack store for this vehicle')
                    if not premium and unit not in profile["unlockedUnits"] and definition.get("research", 0) > 0:
                        raise ValueError("Research this vehicle before buying it")
                    if unit in profile["ownedUnits"]:
                        raise ValueError("Vehicle is already owned")
                    currency = 'gold' if premium else 'silver'
                    price = integer(definition.get(currency, 0), "vehicle price")
                    if price > profile[currency]:
                        raise ValueError('Insufficient ' + currency)
                    profile[currency] -= price
                    profile["ownedUnits"].append(unit)
                    if unit not in profile['unlockedUnits']:
                        profile['unlockedUnits'].append(unit)
                    self._advance_research_after_purchase(profile,unit)
                elif action == "grant_unit" and unit not in profile["ownedUnits"]:
                    profile["ownedUnits"].append(unit)
                elif action == "select_unit":
                    if not self._is_owned(profile,unit):
                        raise ValueError("Vehicle is not owned")
                    country = definition.get("country", "usa")
                    country = country if country.startswith("country_") else "country_" + country
                    if profile['country'] != country:
                        self._switch_country(profile, country)
                    profile["selectedUnit"] = unit
            elif action == 'set_map_banned':
                maps.set_banned(profile, payload)
            elif action == "set_options":
                allowed = {"botDifficulty": {"rookie", "normal", "veteran", "ace"},
                    "difficulty": {"arcade", "realistic", "simulator"},
                    "gameplayMode": {'skirmish','domination'}}
                if set(payload) - {"botDifficulty", "difficulty", "botCount", "group", "gameplayMode", "modeId",
                                   "randomFactions", "allowCivilWar", "civilWarChance", "rewardMultiplier",
                                   "airAiDifficulty", "groundAiDifficulty", "disableAiSpaa", "nuclearEscalation",
                                   "navalECArcade", "navalECRealistic"}:
                    raise ValueError("Unsupported offline option")
                for key, value in payload.items():
                    if key == 'modeId' and value not in modes.MODES:
                        raise ValueError('Unknown game mode')
                    if key in ('randomFactions','allowCivilWar','nuclearEscalation','navalECArcade','navalECRealistic') and type(value) is not bool:
                        raise ValueError('Boolean option must be boolean')
                    if key == 'disableAiSpaa' and type(value) is not bool:
                        raise ValueError('AI 防空载具选项必须是布尔值。')
                    if key == 'civilWarChance':value=integer(value,key,100)
                    if key == 'airAiDifficulty':value=air_bots.validate_difficulty(value)
                    if key == 'groundAiDifficulty':
                        from ground_ai_difficulty import validate
                        value = validate(value)
                    if key == 'rewardMultiplier':
                        value=integer(value,key,100)
                        if value < 1:raise ValueError('收益倍率必须为 1～100 的整数')
                    if key in allowed and value not in allowed[key]:
                        raise ValueError("Invalid option: " + key)
                    if key == "botCount":
                        value = integer(value, key, 63)
                    if key == "group":
                        if value not in profile["crewGroups"]:
                            raise ValueError("Unknown vehicle group")
                        choices = profile['countrySelections'].setdefault(profile['country'], {})
                        choices[profile['group']] = profile['selectedUnit']
                        profile["group"] = value
                        active = profile['crewGroups'][value]
                        remembered = choices.get(value)
                        profile["selectedUnit"] = remembered if remembered in active else next((u for u in active if u), "")
                    else:
                        profile["options"][key] = value
                if profile['options'].get('allowCivilWar'):
                    profile['options']['randomFactions']=True
                if 'modeId' in payload:
                    mode=modes.MODES[payload['modeId']]
                    profile['options']['difficulty']=mode['difficulty']
            elif action == "set_battle_rating":
                previous = profile.get('activeBattle')
                recovery_id = payload.get('interruptedBattleId')
                if previous:
                    if recovery_id != previous['id'] or recovery_id != self.recoverable_battle_id:
                        raise Conflict('请返回机库后调整载具权重。')
                    interrupted_record = (previous['id'], time.time(), json.dumps(previous))
                    self._finish_custom_room(previous)
                    profile['activeBattle'] = None
                elif recovery_id is not None:
                    raise Conflict('对局状态已更新，请重试。')
                dynamic_battle_ratings.set_selection(profile, payload)
            elif action == "begin_battle":
                previous = profile.get('activeBattle')
                custom_room = None
                if 'customRoom' in payload:
                    request = payload['customRoom']
                    if not isinstance(request, dict) or set(request) != {'roomId', 'matchId'}:
                        raise ValueError("Invalid custom room identity")
                    manager = getattr(self, 'custom_lan', None)
                    if manager is None:
                        raise ValueError("自定义战斗大厅尚未就绪。")
                    custom_room = manager.start_snapshot(request['roomId'], request['matchId'])
                    custom_id = custom_battle_rules.round_id(custom_room)
                    if previous or custom_id in profile.get('pendingBattles', {}) or self.db.execute(
                            'SELECT 1 FROM battles WHERE id=?', (custom_id,)).fetchone():
                        raise Conflict("请先结算当前对局，已结算的房间回合不能重复加入。")
                    if payload.get('eventId') or payload.get('matchRegion') or payload.get('diagnosticBotCount') is not None:
                        raise ValueError("此请求同时包含其他战斗模式。")
                    payload = {**payload, 'initialDeployment': True, 'actionRewards': True}
                if previous:
                    if payload.get('interruptedBattleId') != previous['id']:
                        raise Conflict('An unfinished battle must be preserved before starting another')
                    interrupted_record = (previous['id'], time.time(), json.dumps(previous))
                battle_backups.claim(profile,time.time())
                event_id = payload.get('eventId')
                if event_id not in (None, great_war.EVENT_ID, infantry.EVENT_ID):
                    raise ValueError('Unknown offline battle event')
                event = event_id in (great_war.EVENT_ID, infantry.EVENT_ID)
                if event_id == great_war.EVENT_ID:
                    match = great_war.make_match(payload.get('side'), self.catalog)
                elif event_id == infantry.EVENT_ID:
                    version = payload.get('infantryDeploymentVersion', 0)
                    if type(version) is not int or version not in (0, 1, 2):
                        raise ValueError('步兵部署界面版本不兼容。')
                    match = (infantry.make_match(payload.get('side'), self.catalog,
                                                 payload.get('difficulty', 'arcade'),
                                                 payload.get('era', 'modern'))
                             if version else infantry.legacy_match(payload.get('side'), self.catalog))
                    if version == 2:
                        match['squadSorties'] = True
                else:
                    match = None
                unit = match['unit'] if event else payload.get('unit')
                definition = self._unit(unit)
                if definition.get('masterUnit'):
                    raise ValueError('分体防空发射车须由雷达车进入战斗。')
                if not event and not self._is_owned(profile,unit):
                    raise ValueError("Vehicle is not owned")
                if not event and ('modeId' in payload or custom_room):
                    rentals = [name for name, end in profile.get('battlePass', {}).get('rentals', {}).items()
                               if end > time.time()]
                    lineup_profile = {**profile, 'ownedUnits': [*profile['ownedUnits'], *rentals]} if rentals else profile
                    if custom_room:
                        match, custom_bots = custom_battle_rules.prepare(custom_room, lineup_profile, self.catalog, unit)
                        # prepare() may choose a ground start unit when the
                        # hangar had an aircraft selected; bind activeBattle to
                        # that unit so native deployment is a ground screen.
                        unit = match.get("unit", unit)
                    else:
                        match = modes.make_match(lineup_profile, self.catalog, payload['modeId'], unit)
                cooperative = bool(match and match.get('cooperative'))
                diagnostic = payload.get('diagnosticBotCount')
                match_region = payload.get('matchRegion')
                if 'matchRegion' in payload or 'matchServer' in payload:
                    if match_region not in ('auto', *MATCH_SERVERS):
                        raise ValueError('未知的匹配服务器。')
                    if match is None or event or cooperative or diagnostic is not None:
                        raise ValueError('只有普通对战可以选择匹配服务器。')
                    if 'matchServer' in payload:
                        match_server = payload['matchServer']
                        if match_server not in MATCH_SERVERS or match_region not in ('auto', match_server):
                            raise ValueError('匹配服务器与所选区域不符。')
                    else:
                        match_server = secrets.choice(MATCH_SERVERS) if match_region == 'auto' else match_region
                    match['matchRegion'] = match_region
                    match['matchServer'] = match_server
                if match:
                    unit=match['unit']
                    if not custom_room and payload.get('nativeWorlds') is True and not cooperative and not event:
                        match['map']=maps.choose(profile,match,catalog_units=self.catalog)
                        if modes.is_naval_ec(match):
                            unit = modes.prepare_naval_ec(match, self.catalog)
                            payload = {**payload, 'initialDeployment': True, 'actionRewards': True}
                if custom_room:
                    bot_count, size_name = custom_bots, 'custom'
                elif cooperative:
                    bot_count, size_name = 7, 'defense'
                elif diagnostic is not None:
                    if not self.directory.is_relative_to(Path(__file__).resolve().parents[1]/'work'):
                        raise ValueError('Diagnostic team sizes require a separate work profile')
                    bot_count=integer(diagnostic,'diagnostic bot count',63)
                    size_name='diagnostic'
                elif event:
                    # --- WOP-INFANTRY-TEAMSIZE-HOOK v1 ---
                    if event_id == infantry.EVENT_ID and 'infantryUnits' in match and hasattr(infantry, 'scenario_bot_count'):
                        bot_count, size_name = infantry.scenario_bot_count()
                    else:
                        bot_count, size_name = (31, 'large') if event_id == great_war.EVENT_ID else (15, 'small')
                    # --- end WOP-INFANTRY-TEAMSIZE-HOOK ---
                elif modes.is_naval_ec(match):
                    import ai_loadout_compat
                    team_size = ai_loadout_compat.naval_ec_team_size(match)
                    bot_count = 2 * team_size - 1
                    size_name = 'small' if team_size <= 12 else 'large'
                elif match_region is not None:
                    participants_per_team = 12 + secrets.randbelow(5)
                    bot_count = 2 * participants_per_team - 1
                    size_name = 'small' if participants_per_team == 12 else 'large'
                else:
                    bot_count=23 if secrets.randbelow(100)<20 else 31
                    size_name='small' if bot_count==23 else 'large'
                infantry_deployment = event_id == infantry.EVENT_ID and 'infantryUnits' in match
                bot_plan = (custom_lan_actors.room_plan(custom_room, {**profile, 'selectedUnit':unit},
                                 self.catalog, bot_count, match) if custom_room
                                 else make_bot_plan({**profile, 'selectedUnit':unit}, self.catalog,bot_count,match))
                participant_count = sum(len(team.get('players', ())) for team in bot_plan.get('teams', ())) + 1
                if previous:
                    self._finish_custom_room(previous)
                profile["activeBattle"] = {"id": custom_id if custom_room else str(uuid.uuid4()), "unit": unit,
                    "deploymentPending": event_id == great_war.EVENT_ID or infantry_deployment or
                        (not event and payload.get('initialDeployment') is True and not cooperative),
                    "useActionRewards":event or payload.get('actionRewards') is True,
                    "premiumAtStart":profile['premiumUntil']>time.time(),"actionRewards":{},
                    "participantCount":participant_count,"matchSize":size_name,
                    "modRules":copy.deepcopy(self.mod_policy),
                    "rewardMultiplier":profile['options'].get('rewardMultiplier',1),
                    "crewGroup":match['crewGroup'] if match else profile['group'],"country":self._unit(unit)['country'],
                    "difficulty":match['difficulty'] if match else profile['options']['difficulty'],
                    "mission":match['mission'] if match else str(payload.get("mission", ""))[:100], "startedAt": time.time(),
                    "lives":[] if infantry_deployment else
                        [{"unit":unit,"startKills":0,"startKillCounts":{'air':0,'ground':0,'naval':0}}],
                    "botPlan": bot_plan}
                if match:
                    profile['activeBattle']['modeRules']=match
                    if custom_room:
                        profile['activeBattle']['customRoom'] = dict(payload['customRoom'])
                        custom_lan_actors.apply(profile['activeBattle'], custom_room, self.catalog)
                    if not event and not custom_room:
                        battle_backups.initialize_npcs(profile,profile['activeBattle'],time.time())
                    battle_squads.initialize(profile['activeBattle'],payload.get('autoSquad',False))
                    if diagnostic is None:
                        spawn_layouts.place_ground_squads(profile['activeBattle'])
                    squadrons.assign(profile['activeBattle'],self.squadron_directory,profile.get('squadron',{}).get('id'),profile['name'])
                    if modes.is_naval_ec(match):
                        spawn_points.initialize_naval_ec(profile['activeBattle'], self.catalog)
                    elif not custom_room and not event and payload.get('spawnPoints') is True:
                        spawn_points.initialize(profile['activeBattle'])
                    elif custom_room and profile['activeBattle']['lanHost'] and match['id'] == 'offline_army_realistic':
                        spawn_points.initialize(profile['activeBattle'], bots_only=True)
                local_boosters.capture(profile,profile['activeBattle'],profile['activeBattle']['startedAt'])
                battle_pass.begin(profile, profile['activeBattle'], self.catalog)
                if profile['activeBattle']['useActionRewards']:
                    rewards.capture_talismans(profile,profile['activeBattle'])
                    profile['activeBattle']['hudRewardQuotes']=rewards.hud_quotes(profile['activeBattle'],self.catalog)
                if profile['activeBattle']['lives']:
                    initial_life=profile['activeBattle']['lives'][0]
                    initial_life['crewAssignment']=None if event else profile_progression.crew_assignment(profile,unit,self.catalog,
                        profile['activeBattle']['crewGroup'])
                local_wagers.capture_context(profile,profile['activeBattle'],self.catalog)
            elif action in ('set_mod_research','purchase_modification','purchase_all_modifications','equip_modifications'):
                module_progress=modifications.apply(profile,action,payload)
                for item in module_progress or []:
                    if bonus:=item.get('tierBonus'):
                        self._award_research(profile,item['unit'],bonus)
                supply_candidates.append(payload.get('unit'))
            elif action == 'save_decal_layout':
                unit, skin, layout = (payload.get(k) for k in ('unit', 'skin', 'layout'))
                self._unit(unit)
                if not self._is_owned(profile, unit) or profile.get('activeBattle'):
                    raise ValueError('只能在机库保存已拥有载具的贴花。')
                if not isinstance(skin, str) or not skin or len(skin) > 160:
                    raise ValueError('无效的涂装标识。')
                if not isinstance(layout, str) or len(layout.encode('utf-8')) > 32768 or '\x00' in layout:
                    raise ValueError('无效的贴花布局。')
                if re.search(r'(?i)\b(?:include|import)\b', layout):
                    raise ValueError('贴花布局不能包含外部文件。')
                skins = profile.setdefault('decalLayouts', {}).setdefault(unit, {})
                if layout.strip():
                    skins[skin] = layout
                else:
                    skins.pop(skin, None)
                    if not skins:
                        del profile['decalLayouts'][unit]
            elif action == 'replenish_ammunition':
                modifications.prepare_ammunition(profile,payload.get('unit'),payload.get('ammunition'))
            elif action == 'refill_ammunition_stock':
                modifications.refill_ammunition_stock(profile,payload)
            elif action == 'set_supply_auto_refill':
                crew_replenish.set_auto_refill(profile,payload,self.catalog)
                supply_candidates.append(payload.get('unit',profile.get('selectedUnit')))
            elif action == 'refill_unlocked_stock':
                units = payload.get('units')
                if profile.get('activeBattle'):
                    raise Conflict('请返回机库后补充库存。')
                if not isinstance(units,list) or not units or any(type(unit) is not str or
                        unit not in profile['ownedUnits'] for unit in units):
                    raise ValueError('补给清单只能包含已拥有的载具。')
                supply_candidates.extend(units)
            elif action == 'purchase_crew_qualification':
                crew_qualifications.purchase(profile,payload,self.catalog)
            elif action == 'train_crew_unit':
                crew_qualifications.basic_train(profile,payload,self.catalog)
            elif action == 'open_gold_crate':
                previous = profile.get('activeBattle')
                recovery_id = payload.get('interruptedBattleId')
                if previous:
                    if recovery_id != previous['id'] or recovery_id != self.recoverable_battle_id:
                        raise Conflict('请返回机库后开启作战物资。')
                    interrupted_record = (previous['id'], time.time(), json.dumps(previous))
                    self._finish_custom_room(previous)
                    profile['activeBattle'] = None
                elif recovery_id is not None:
                    raise Conflict('对局状态已更新，请重试。')
                gold_crates.open_crate(profile, {key: value for key, value in payload.items()
                    if key != 'interruptedBattleId'}, operation, self.gold_crate_catalog,
                    self.inventory_catalog, self.catalog, self.crate_rules)
            elif action == 'open_silver_crates':
                if set(payload)-{'quantity','interruptedBattleId'}:
                    raise ValueError('Crate requests accept only a quantity and interrupted battle identity')
                previous=profile.get('activeBattle')
                if previous:
                    if payload.get('interruptedBattleId')!=previous['id']:
                        raise Conflict('请返回机库后开启补给箱。')
                    interrupted_record=(previous['id'],time.time(),json.dumps(previous))
                    self._finish_custom_room(previous)
                    profile['activeBattle']=None
                elif payload.get('interruptedBattleId') is not None:
                    raise Conflict('对局状态已更新，请重试。')
                offline_inventory.open_crates(profile,{'quantity':payload.get('quantity',1)},operation,self.crate_rules,
                    self.inventory_catalog,self.hidden_vehicle_pool['approvedUnits'],self.catalog)
            elif action == 'buy_crate_vehicle':
                unit = payload.get('unit')
                if profile.get('activeBattle'):
                    raise Conflict('请返回机库后购买载具。')
                if set(payload) != {'unit'} or unit not in self.hidden_vehicle_pool['approvedUnits']:
                    raise ValueError('该载具不在补给箱奖池内。')
                if unit in profile['ownedUnits']:
                    raise ValueError('已拥有该载具。')
                price = self.crate_rules['directVehiclePriceGE']
                if profile['gold'] < price:
                    raise ValueError('金鹰不足。')
                offline_inventory._grant_vehicle(profile, unit, self.catalog, self.crate_rules)
                profile['gold'] -= price
            elif action == 'activate_vehicle_coupon':
                if profile.get('activeBattle'):raise Conflict('Activate vehicle coupons in the hangar')
                offline_inventory.activate_vehicle_coupon(profile,payload,operation,self.catalog,self.crate_rules)
            elif action == 'activate_wager':
                if profile.get('activeBattle'):raise Conflict('请返回机库后激活合同')
                local_wagers.activate(profile,payload,operation,self.inventory_catalog)
            elif action == 'buy_booster':
                local_boosters.buy(profile,payload,operation,time.time())
            elif action == 'activate_booster':
                local_boosters.activate(profile,payload,operation,time.time())
            elif action == 'claim_daily_backups':
                if payload:raise ValueError('Daily backup claim accepts no clock or amount')
                day=offline_inventory.backup_calendar_day(int(time.time()),self.crate_rules)
                offline_inventory.grant_daily_backups(profile,operation,day,self.crate_rules)
            elif action in ('recycle_items','craft_recycled_items'):
                if profile.get('activeBattle'):raise Conflict('请返回机库后融炼道具')
                handler=inventory_recycling.recycle if action=='recycle_items' else inventory_recycling.craft
                handler(profile,payload,operation,self.inventory_catalog)
            elif action == 'set_auto_buy_modifications':
                modifications.apply(profile,action,payload)
            elif action == 'post_chat':
                local_chat.post(profile,payload)
            elif action == 'record_air_crash':
                active=profile.get('activeBattle')
                if not active or active.get('id')!=payload.get('battleId'):
                    raise Conflict('Aircraft crash belongs to another battle')
                if payload.get('nativePhysicalCrash') is not True:
                    raise ValueError('A native physical-crash reason is required')
                local_chat.air_crash_reactions(profile,payload.get('eventId'),payload.get('army'),
                    payload.get('time'),payload.get('liveBotIds'),payload.get('victimBotId'))
            elif action == 'consume_crew_replenishment':
                crew_replenish.consume(profile,payload,self.catalog)
            elif action == 'set_bot_squad':
                local_chat.set_squad(profile,payload)
                battle_squads.sync_manual_membership(profile['activeBattle'])
            elif action == 'record_squad_events':
                active=profile.get('activeBattle')
                if not active or active.get('id')!=payload.get('battleId') or active.get('deploymentPending'):
                    raise Conflict('Squad combat belongs to another deployed battle')
                events=payload.get('events')
                if not isinstance(events,list) or not 1<=len(events)<=64:
                    raise ValueError('Invalid squad combat batch')
                for event in events:
                    battle_squads.record(active,event,self.catalog)
            elif action == 'advance_bot':
                advance_bot(profile,payload,self.catalog)
            elif action == 'qualify_bot_transition':
                qualify_bot_transition(profile,payload,self.catalog)
            elif action == 'cancel_bot_transition':
                cancel_bot_transition(profile,payload)
            elif action == 'begin_support_control':
                support_control.begin_support_control(profile,payload,self.catalog)
            elif action == 'record_support_control':
                support_control.record_support_control(profile,payload,self.catalog)
            elif action == 'record_nuclear_detonation':
                active=profile.get('activeBattle')
                if not active or active.get('id')!=payload.get('battleId') or active.get('deploymentPending'):
                    raise Conflict('No deployed nuclear battle is active')
                army=payload.get('army');stamp=payload.get('time')
                if type(army) is not int or army not in (1,2) or type(stamp) not in (int,float) or not math.isfinite(stamp) or not 0<=stamp<=86400:
                    raise ValueError('Invalid native nuclear detonation')
                if 'nuclearDetonation' in active and active['nuclearDetonation']['army']!=army:
                    raise Conflict('A nuclear result is already decided')
                owner=payload.get('ownerEid')
                if owner is not None and (type(owner) is not int or not 0<owner<=0xffffffff):
                    raise ValueError('Invalid native nuclear projectile owner')
                previous=active.get('nuclearDetonation')
                if previous and owner is not None and previous.get('ownerEid') not in (None,owner):
                    raise Conflict('A different nuclear projectile owner is already recorded')
                active.setdefault('nuclearDetonation',{'army':army,'time':stamp})
                if owner is not None:
                    active['nuclearDetonation'].setdefault('ownerEid',owner)
                battle_awards.record_nuclear_success(active,self.catalog)
            elif action == 'record_scout_progress':
                active=profile.get('activeBattle')
                if not active or active['id']!=payload.get('battleId') or active.get('deploymentPending') or not active.get('useActionRewards') or active.get('modeRules',{}).get('group')!='army':
                    raise Conflict('No deployed ground battle is active')
                idx=integer(payload.get('lifeIndex'),'scouting life',len(active['lives'])-1)
                life=active['lives'][idx];unit=life['unit']
                if unit!=payload.get('unit') or self.catalog[unit]['shopGroup']!='army':
                    raise ValueError('Scouting source does not match a deployed ground vehicle')
                eid=integer(payload.get('nativeEid'),'scouting entity',0xffffffff)
                if not eid or life.get('nativeEid',eid)!=eid:raise Conflict('Stale scouting entity')
                scores=payload.get('scores')
                kinds=('scout','scout_critical','scout_kill','scout_kill_unknown')
                if not isinstance(scores,dict) or set(scores)!=set(kinds):raise ValueError('Invalid native scouting scores')
                kills=integer(payload.get('kills'),'native scouting assists',1000)
                stamp = payload.get('time')
                if type(stamp) not in (int, float) or not 0 <= stamp <= 86400:
                    raise ValueError('Invalid combat event time')
                progress=active.setdefault('scoutProgress',{'scores':{},'kills':0})
                for kind in kinds:
                    total=integer(scores[kind],'native scouting event score',100000)
                    previous=progress['scores'].get(kind,0)
                    if total<=previous:continue
                    key=f"scout:{kind}:{total}"
                    entry=rewards.quote(active,{'kind':kind,'unit':unit,'score':total-previous,'lifeIndex':idx,'nativeEid':eid,'time':stamp},self.catalog)
                    active['actionRewards'][key]=entry
                    spawn_points.earn(active,key,entry['score'])
                    progress['scores'][kind]=total
                if kills>progress['kills']:
                    if spawn_points.enabled(active):
                        has_airstrike='airstrike' in profile.get('modifications',{}).get(unit,{}).get('enabled',[])
                        spawn_points.discount_after_scout_kill(active,has_airstrike,count=kills-progress['kills'])
                    progress['kills']=kills
                life.setdefault('nativeEid',eid)
            elif action == 'record_great_war_infantry':
                active = profile.get('activeBattle')
                if not active or active['id'] != payload.get('battleId'):
                    raise Conflict('Infantry credit belongs to another battle')
                great_war.record_infantry(active, payload)
            elif action == 'record_action':
                active=profile.get('activeBattle')
                if not active or active['id']!=payload.get('battleId') or not active.get('useActionRewards') or active.get('deploymentPending'):
                    raise Conflict('No deployed action-reward battle is active')
                event_id=payload.get('eventId')
                if not isinstance(event_id,str) or not 8<=len(event_id)<=160:raise ValueError('Invalid combat event identity')
                entry=rewards.quote(active,payload,self.catalog)
                if entry['kind'] == 'kill' and not entry.get('targetIsWorldAI') and active.get('passTasks'):
                    evidence = payload.get('passFacts', {})
                    if isinstance(evidence, dict):
                        entry['passFacts'] = {key: True for key in ('light','moving','stealth','gun35')
                                              if evidence.get(key) is True}
                ledger=active.setdefault('actionRewards',{})
                if active.get('boosters') and 'time' not in entry:
                    entry['time']=local_boosters.elapsed(active,None,time.time())
                kind=entry['kind']
                if 'offlineScout' in payload:
                    offline_scout.validate(active, payload, entry, self.catalog)
                elif kind.startswith('scout'):
                    fact=payload.get('nativeScout')
                    if (kind not in ('scout','scout_kill') or active.get('modeRules',{}).get('id')!='offline_army_realistic'
                            or not isinstance(fact,dict) or type(fact.get('uav')) is not bool or 'nativeEid' not in entry
                            or self.catalog[entry['unit']]['shopGroup']!='army'
                            or self.catalog.get(entry['target'],{}).get('shopGroup')!='army'):
                        raise ValueError('Scouting requires a native ground-battle record')
                    target_eid=integer(fact.get('targetEid'),'scouting target',0xffffffff)
                    started=integer(fact.get('startMs'),'scouting timestamp',0x7fffffff)
                    kill_rate=integer(fact.get('killPermille'),'scouting kill multiplier',1000)
                    identity=f"{entry['nativeEid']}:{target_eid}:{started}"
                    if not target_eid or target_eid==entry['nativeEid'] or event_id!=f"{active['id']}:{kind}:{identity}":
                        raise ValueError('Scouting event does not match the native record')
                    entry['nativeScout']={'targetEid':target_eid,'startMs':started,'uav':fact['uav'],'killPermille':kill_rate}
                    if kind=='scout_kill':
                        mark=ledger.get(f"{active['id']}:scout:{identity}")
                        if mark is None or any(entry[key]!=mark[key] for key in ('unit','target','lifeIndex','nativeScout')):
                            raise Conflict('Scouting assist has no matching detection')
                if event_id in ledger:
                    comparable=lambda value:{key:item for key,item in value.items()
                                             if key not in ('time','boosterSilver','boosterExperience')}
                    if comparable(ledger[event_id])!=comparable(entry):raise Conflict('Combat event already recorded with different values')
                else:
                    if active.get('boosters'):
                        entry['boosterSilver'],entry['boosterExperience']=local_boosters.reward_bonus(active,entry)
                    ledger[event_id]=entry
                    if 'lifeIndex' in entry:
                        active['lives'][entry['lifeIndex']].setdefault('nativeEid',entry['nativeEid'])
                    spawn_points.earn(active,event_id,entry['score'])
                    if kind=='scout_kill':
                        enabled=profile.get('modifications',{}).get(entry['unit'],{}).get('enabled',[])
                        spawn_points.discount_after_scout_kill(active,'airstrike' in enabled,(entry.get('offlineScout') or entry['nativeScout'])['uav'])
                    if 'time' in payload and kind not in ('damage_zone','destroy_zone','scout'):
                        battle_awards.record_action(active,payload,self.catalog)
            elif action in ('record_bot_action','record_bot_actions'):
                active=profile.get('activeBattle')
                if not active or active['id']!=payload.get('battleId') or not spawn_points.bots_enabled(active) or active.get('deploymentPending'):
                    raise Conflict('No deployed spawn-point battle is active')
                entries=[payload] if action=='record_bot_action' else payload.get('events')
                if not isinstance(entries,list) or not 1<=len(entries)<=128:
                    raise ValueError('Invalid AI action batch')
                for entry in entries:
                    if not isinstance(entry,dict) or entry.get('battleId')!=active['id']:
                        raise Conflict('AI action belongs to another battle')
                    event_id=entry.get('eventId')
                    if not isinstance(event_id,str) or not 8<=len(event_id)<=160:raise ValueError('Invalid AI action identity')
                    amount=integer(entry.get('score'),'AI action score',10000)
                    bot=next((bot for team in active['botPlan']['teams'] for bot in team['players']
                              if bot['id']==entry.get('botId')),None)
                    if action=='record_bot_actions' and bot is not None and type(entry.get('lifeIndex')) is int \
                            and 0<=entry['lifeIndex']<bot['lifeIndex']:
                        # A late member must not roll back unrelated current-life
                        # credits sharing this transport batch. Keep the original
                        # single-action stale-life rejection and do not award it.
                        skipped=active['spawnPoints'].setdefault('lastSkippedBotCredits',[])
                        if event_id not in skipped:
                            skipped.append(event_id)
                            del skipped[:-64]
                        continue
                    if bot is None or not bot.get('spawnPoints') or bot.get('departed') or bot['lifeIndex']!=entry.get('lifeIndex'):
                        raise Conflict('AI combat action belongs to another life')
                    spawn_points.earn(active,event_id,amount,bot['spawnPoints'])
            elif action in ('reserve_infantry_spawn', 'confirm_infantry_spawn', 'cancel_infantry_spawn'):
                self._infantry_spawn(profile, action, payload, operation)
            elif action in ('deploy_unit','cancel_deployment'):
                active=profile.get('activeBattle')
                if not active or active['id']!=payload.get('battleId') or not active.get('deploymentPending'):
                    raise Conflict('Initial deployment is not pending')
                if action=='cancel_deployment':
                    self._finish_custom_room(active)
                    profile['activeBattle']=None
                else:
                    unit=payload.get('unit')
                    if 'infantryUnits' in active.get('modeRules', {}):
                        raise Conflict('请通过步兵部署界面出战。')
                    event = great_war.is_event(active.get('modeRules')) or infantry.is_event(active.get('modeRules'))
                    if not self._battle_unit_allowed(profile,active,unit):
                        if event:
                            raise ValueError('只能部署当前阵营的活动载具。')
                        raise ValueError('Initial deployment requires an owned vehicle in this crew group')
                    self._validate_player_loadout(profile, active, unit, payload.get('loadout'), event)
                    spawn_points.spend(active,unit,'life:0',payload.get('loadout'))
                    owned_unit = self._is_owned(profile, unit)
                    if not event and owned_unit:
                        crew_replenish.prepare(profile,payload,self.catalog)
                        modifications.prepare_ammunition(profile,unit,payload.get('ammunition',[]))
                    active['unit']=unit
                    active['lives']=[{'unit':unit,'startKills':0,'startKillCounts':{'air':0,'ground':0,'naval':0},
                        'crewAssignment':None if event else profile_progression.crew_assignment(profile,unit,self.catalog,active['crewGroup'])}]
                    if not event and owned_unit:
                        crew_replenish.capture_auto_refill(profile,payload,0)
                    rewards.capture_talismans(profile,active)
                    active['deploymentPending']=False
                    if spawn_points.bots_enabled(active):
                        for team in active['botPlan']['teams']:
                            for bot in team['players']:
                                if bot.get('spawnPoints'):
                                    spawn_points.spend(active,bot['unit'],'life:0',account=bot['spawnPoints'])
                        spawn_points.refresh_quotes(active)
            elif action == 'begin_life':
                if 'infantryUnits' in (profile.get('activeBattle') or {}).get('modeRules', {}):
                    raise Conflict('请通过步兵部署界面重生。')
                if (profile.get('activeBattle') or {}).get('groundRespawn'):
                    raise Conflict('已有陆战出战请求正在处理。')
                self._begin_life(profile, payload, operation)
            elif action in ('reserve_ground_respawn', 'confirm_ground_respawn', 'cancel_ground_respawn'):
                self._ground_respawn(profile, action, payload, operation)
            elif action == 'ack_battle_results':
                ids = payload.get('battleIds')
                if not isinstance(ids, list) or any(not isinstance(key, str) for key in ids):
                    raise ValueError('Invalid battle result notifications')
                profile['battleResultNotices'] = [key for key in profile.get('battleResultNotices', []) if key not in ids]
            elif action == 'defer_battle':
                active = profile.get('activeBattle')
                if not active or active['id'] != payload.get('battleId') or active.get('deploymentPending'):
                    raise Conflict('The departed battle is no longer active')
                if active.get('nuclearDetonation') or payload.get('matchCompleted') is not False:
                    raise Conflict('A finished battle must be settled immediately')
                self._battle_result_facts(active, payload)
                participants = payload.get('participants') or []
                if not isinstance(participants, list):
                    raise ValueError('Invalid participant roster')
                if active.get('customRoom'):
                    # A departed LAN client may never hear the host's result.
                    # Pay its observed actions, without drawing a synthetic victory.
                    odds, won = None, False
                else:
                    odds, won = battle_participation.pending_outcome(active, participants)
                left = time.time()
                # Quirrel represents JSON decimals as 32-bit floats. A Unix
                # timestamp must be an integer on the wire (roughly 128 s per
                # float step at current dates).
                due = min(math.floor(left + 300), math.ceil(left + 180 + secrets.randbelow(121)))
                battle_id = active['id']
                world = active.get('modeRules', {}).get('map') or self.missions.get(active.get('mission'), {})
                summary = dict(id=battle_id, unit=active['unit'], mission=active['mission'], missionLocName=world.get('locName',''),
                               startedAt=active['startedAt'], leftAt=int(left), dueAt=due, pending=True)
                profile.setdefault('pendingBattles', {})[battle_id] = summary
                if active.get('boosters'):
                    duration = local_boosters.elapsed(active, payload.get('missionTime'), left, strict=False)
                    active['spentBoosters'] = local_boosters.consume(profile, active, duration)
                # No bank balance, research, win, loss or battle count is
                # committed until delivery. Keep the full ledger outside GUI snapshots.
                frozen = {'active': active, 'result': {**payload, 'won': won, 'matchCompleted': True},
                          'odds': odds, 'leftAt': left}
                pending_record = (battle_id, due, json.dumps(frozen, separators=(',', ':')))
                profile['activeBattle'] = None
                self._finish_custom_room(active)
                if not great_war.is_event(active.get('modeRules')):
                    supply_candidates.extend(life['unit'] for life in active['lives'])
            elif action in ("record_battle", "settle_pending_battle"):
                battle_id = payload.get("battleId")
                if not isinstance(battle_id, str) or not 8 <= len(battle_id) <= 100:
                    raise ValueError("Invalid battle identifier")
                if self.db.execute("SELECT 1 FROM battles WHERE id=?", (battle_id,)).fetchone():
                    raise Conflict("Battle reward already recorded")
                deferred = action == 'settle_pending_battle'
                ended_at = time.time()
                if deferred:
                    pending = self.db.execute('SELECT due,snapshot FROM pending_battles WHERE id=?', (battle_id,)).fetchone()
                    if not pending or (pending[0] > ended_at and battle_id not in self.rejoined_battles):
                        raise Conflict('Battle result is not due')
                    frozen = json.loads(pending[1])
                    active, payload = frozen['active'], frozen['result']
                else:
                    active = profile.get("activeBattle")
                if not active or active["id"] != battle_id:
                    raise Conflict("Battle is not the active local sortie")
                if active.get('deploymentPending'):
                    raise Conflict('An undeployed sortie cannot receive battle rewards')
                kills, categories, actions, deaths, silver, experience, score, participation = self._battle_result_facts(active, payload)
                if active.get('nuclearDetonation'):
                    payload={**payload,'won':active['nuclearDetonation']['army']==1}
                breakdown=None
                booster_bonus=None
                participation_end = frozen['leftAt'] if deferred else ended_at
                booster_time=(local_boosters.elapsed(active,payload.get('missionTime'),participation_end,strict=False)
                              if active.get('boosters') else None)
                if active.get('useActionRewards'):
                    naval_damage=0
                    if active.get('modeRules',{}).get('group')=='fleet':
                        naval_damage=integer(payload.get('nativeNavalDamage',0),'native naval damage',0x7fffffff)
                    silver,experience,breakdown=rewards.totals(active,payload.get('won',False),naval_damage,participation,booster_time or payload.get('missionTime',0))
                    booster_bonus=breakdown.get('boosterBonus')
                else:
                    scale=active.get('rewardMultiplier',1)
                    base_silver,base_experience=silver*scale,experience*scale
                    if active.get('premiumAtStart', profile['premiumUntil'] > participation_end):
                        scale *= 2
                    silver *= scale
                    experience *= scale
                    if booster_time is not None:
                        sl,rp=local_boosters.session_bonus(active,booster_time,base_silver,base_experience)
                        silver+=sl
                        experience+=rp
                        booster_bonus={'silver':sl,'experience':rp}
                if type(payload.get("won", False)) is not bool:
                    raise ValueError("won must be boolean")
                battle_squads.finalize(active,payload.get('participants'))
                air_bots.record_results(profile,active,payload.get('participants'),payload.get('won',False))
                battle_awards.finalize(active,payload.get('participants'),self.catalog,
                    nuclear_finish=payload.get('nativeNuclearFinish') if payload.get('matchCompleted') is True else None)
                wager_progress=local_wagers.settle(profile,active,payload,self.inventory_catalog)
                award_totals=battle_awards.totals(active)
                battle_pass.record(self, profile, active, dict(payload, score=score, killCounts=categories,
                                   actionCounters=actions), int(participation_end))
                silver+=award_totals['silver']
                experience+=award_totals['experience']
                profile['gold']=integer(profile['gold']+award_totals['gold'],'gold')
                if breakdown is not None:
                    breakdown['battleAwards']=award_totals['awards']
                if booster_bonus is not None:
                    booster_bonus['cards']=(active['spentBoosters'] if 'spentBoosters' in active
                                            else local_boosters.consume(profile,active,booster_time))
                local_boosters.expire(profile,time.time())
                profile["battleCount"] += 1
                profile["kills"] += kills
                profile['deaths'] += deaths
                profile["wins"] += int(payload.get("won", False))
                profile["silver"] = integer(profile["silver"] + silver, "silver")
                profile["experience"] = integer(profile["experience"] + experience, "experience")
                profile_progression.award_player_experience(profile,experience)
                lives = active.get('lives') or [{'unit':active['unit'],'startKills':0}]
                self._accumulate_battle_stats(profile,active,{**payload,'killCounts':categories,'actionCounters':actions,'score':score,'silver':silver,'experience':experience},int(ended_at))
                if active.get('customRoom'):
                    profile['battleHistory'][-1]['customRoom'] = dict(active['customRoom'])
                    self._finish_custom_room(active)
                if deferred:
                    profile['battleHistory'][-1]['leftAt'] = frozen['leftAt']
                    if active.get('customRoom'):
                        profile['battleHistory'][-1]['outcomeStatus'] = 'leftBeforeResult'
                    else:
                        profile['battleHistory'][-1]['survivorOdds'] = frozen['odds']
                    profile['pendingBattles'].pop(battle_id)
                    profile.setdefault('battleResultNotices', []).append(battle_id)
                event = great_war.is_event(active.get('modeRules'))
                infantry_event = infantry.is_event(active.get('modeRules'))
                if event:
                    profile['battleHistory'][-1].update(eventId=great_war.EVENT_ID,
                        eventSide=active['modeRules']['side'], infantryScore=great_war.infantry_score(active))
                elif infantry_event:
                    profile['battleHistory'][-1].update(eventId=infantry.EVENT_ID,
                        eventSide=active['modeRules']['side'])
                profile['battleHistory'][-1]['battleAwards']=award_totals['awards']
                if booster_bonus is not None and breakdown is None:
                    profile['battleHistory'][-1]['boosterBonus']=booster_bonus
                if wager_progress is not None:
                    profile['battleHistory'][-1]['wagerProgress']=wager_progress
                if 'battleSquadState' in active:
                    profile['battleHistory'][-1]['squads']=dict(active['battleSquadState'])
                if breakdown is not None:
                    profile['battleHistory'][-1]['rewardBreakdown']=breakdown
                if kills < lives[-1]['startKills']:
                    raise ValueError('Final cumulative kills cannot decrease')
                weights = [1 + 4 * max(0, life.get('endKills',kills)-life['startKills']) for life in lives]
                timed_rp = [0] * len(lives)
                for row in (breakdown or {}).get('participation', {}).get('lives', []):
                    timed_rp[row['lifeIndex']] = row['experience']
                other_experience = experience - sum(timed_rp)
                support_allocations=None
                if active.get('supportFlights'):
                    # Returning to the same tank creates an accounting cut,
                    # not another physical sortie or another baseline RP weight.
                    # Delayed bomb rewards stay with their exact source plane.
                    support_allocations=[0 for _life in lives]
                    physical={}
                    for index,life in enumerate(lives):
                        origin=life.get('resumedFromLifeIndex',index)
                        physical.setdefault(origin,index)
                    for entry in breakdown['actions'] if breakdown is not None else active.get('actionRewards',{}).values():
                        index=entry.get('lifeIndex')
                        if type(index) is int and 0<=index<len(lives) \
                                and entry.get('unit')==lives[index]['unit'] \
                                and entry.get('nativeEid')==lives[index].get('nativeEid'):
                            support_allocations[index]+=entry['experience']
                    remaining=other_experience-sum(support_allocations)
                    if remaining<0:raise ValueError('Source research exceeds the settled total')
                    # Only non-action RP (e.g. an award) needs the existing
                    # local allocation policy. Apply it once per physical life.
                    origins=list(physical)
                    origin_weights=[1+4*sum(1 for e in active.get('actionRewards',{}).values()
                        if e.get('kind')=='kill' and type(e.get('lifeIndex')) is int
                        and 0<=e['lifeIndex']<len(lives)
                        and lives[e['lifeIndex']].get('resumedFromLifeIndex',e['lifeIndex'])==origin)
                        for origin in origins]
                    extra=0
                    for position,origin in enumerate(origins):
                        amount=remaining-extra if position==len(origins)-1 else remaining*origin_weights[position]//sum(origin_weights)
                        support_allocations[physical[origin]]+=amount
                        extra+=amount
                vehicle_allocations = support_allocations
                if vehicle_allocations is None and breakdown is not None and len(lives) > 1:
                    vehicle_allocations = research_efficiency.allocate_vehicle_sources(lives, weights, other_experience, breakdown['actions'])
                allocated = 0
                vehicle_research_totals = {}
                previous_research=profile['researchExperience'].copy()
                module_progress=[]
                research_allocations=[]
                crew_progress=[]
                for index, (life, weight) in enumerate(zip(lives,weights)):
                    amount = support_allocations[index] if support_allocations is not None else \
                        other_experience-allocated if index == len(lives)-1 else other_experience*weight//sum(weights)
                    allocated += amount
                    amount += timed_rp[index]
                    unit = life['unit']
                    definition = self.catalog[unit]
                    branch = definition['country'] + ':' + definition['shopGroup']
                    target = profile['researchTargets'].get(branch)
                    if not target or not self._can_research(profile, target):
                        target = ''
                    premium_vehicle = definition.get('gold', 0) > 0
                    efficiency = research_efficiency.percentage(unit, definition.get('rank'), self.catalog[target],
                        active['difficulty'], premium_vehicle) if target else 100
                    vehicle_base = amount if vehicle_allocations is None else vehicle_allocations[index] + timed_rp[index]
                    # Round once per source vehicle across its lives. Completed
                    # targets stay selected until the next manual research choice.
                    previous_vehicle_base = vehicle_research_totals.get(unit, 0)
                    vehicle_research_totals[unit] = previous_vehicle_base + vehicle_base
                    vehicle_amount = research_efficiency.scale(previous_vehicle_base + vehicle_base, efficiency) \
                        - research_efficiency.scale(previous_vehicle_base, efficiency)
                    profile['unitExperience'][unit] = integer(profile['unitExperience'].get(unit,0)+amount,'unit experience')
                    source_research_before=profile['researchExperience'].copy()
                    source_overflow_before=profile.get('researchOverflow',{}).copy()
                    self._award_research(profile, unit, vehicle_amount)
                    source_modules=[]
                    # Mission-provided support aircraft use their full native
                    # equipment without creating permanent inventory rights.
                    if not event and self._is_owned(profile,unit):
                        source_modules=modifications.award(profile,unit,amount)
                        module_progress.extend(source_modules)
                    tier_bonus=sum(item.get('tierBonus',0) for item in source_modules)
                    if tier_bonus:
                        self._award_research(profile,unit,tier_bonus)
                    crew=life.get('crewAssignment')
                    if not event and crew is not None and self._is_owned(profile,unit):
                        crew_progress.append({'sourceUnit':unit,'lifeIndex':index,
                            **profile_progression.award_crew_experience(profile,crew['country'],crew['slot'],amount,active['difficulty'])})
                        crew_qualifications.award_ace_experience(profile,crew['country'],crew['slot'],unit,amount,self.catalog)
                    research_allocations.append({'sourceUnit':unit,'lifeIndex':index,'experience':amount,
                        'vehicleResearchBase':vehicle_base,'vehicleResearchEfficiency':efficiency,
                        'vehicleResearchExperience':vehicle_amount,'vehicleResearchTarget':target,
                        'modificationTierBonus':tier_bonus,
                        'researchProgress':[{'unit':name,'added':value-source_research_before.get(name,0)}
                            for name,value in profile['researchExperience'].items() if value>source_research_before.get(name,0)],
                        'researchOverflowAdded':{key:value-source_overflow_before.get(key,0)
                            for key,value in profile.get('researchOverflow',{}).items() if value>source_overflow_before.get(key,0)},
                        'moduleProgress':source_modules})
                progress=[{'unit':unit,'before':previous_research.get(unit,0),'after':value,
                           'added':value-previous_research.get(unit,0),'required':self.catalog[unit]['research']}
                          for unit,value in profile['researchExperience'].items() if value>previous_research.get(unit,0)]
                profile['battleHistory'][-1]['researchProgress']=progress
                profile['battleHistory'][-1]['moduleProgress']=module_progress
                profile['battleHistory'][-1]['researchAllocations']=research_allocations
                profile['battleHistory'][-1]['crewProgress']=crew_progress
                self._sync_crew_skill_snapshots(profile)
                profile['lastBattleBotContext']={key:copy.deepcopy(active[key]) for key in
                    ('id','unit','difficulty','botPlan') if key in active}
                if rules := active.get('modeRules'):
                    profile['lastBattleBotContext']['modeRules'] = {
                        key: rules[key] for key in ('group', 'battleRating') if key in rules}
                if not deferred:
                    profile["activeBattle"] = None
                    if not event:
                        supply_candidates.extend(life['unit'] for life in lives)
                if profile.get('squadron',{}).get('id'):
                    squadrons.add_activity(profile,time.time(),self.squadron_vehicles,battle_id)
                self.squadron_lobby_since = time.monotonic()
                battle_record = (battle_id, json.dumps({**payload,'researchProgress':progress,'moduleProgress':module_progress,'researchAllocations':research_allocations,'crewProgress':crew_progress} if breakdown is None else {**payload,'silver':silver,'experience':experience,'rewardBreakdown':breakdown,'researchProgress':progress,'moduleProgress':module_progress,'researchAllocations':research_allocations,'crewProgress':crew_progress,'paidSummaryVersion':1}))
            else:
                raise ValueError("Unknown offline action")
            combat_event = action in COMBAT_EVENT_ACTIONS
            if not combat_event and action != 'set_map_banned':
                ownership_changed = resetting or len(profile['ownedUnits']) != owned_before
                if ownership_changed:
                    self._sync_linked_units(profile)
                    self._sync_pack_skins(profile)
                    self._sync_ownership_unlocks(profile)
                acquired_units = profile['ownedUnits'][owned_before:]
                if resetting:
                    modifications.sync_units(profile, profile['ownedUnits'])
                elif acquired_units or supply_candidates:
                    modifications.sync_units(profile, [*acquired_units, *supply_candidates])
                if acquired_units:
                    modifications.initialize_vehicle_stock(profile, acquired_units)
                if profile.get('activeBattle') is None and supply_candidates:
                    modifications.refill_unlocked_stock(profile,supply_candidates)
                profile_progression.sync(profile)
                expected_crews={f'{country}:{slot}' for country,count in profile.get('crewSlotCounts',{}).items()
                                for slot in range(count)}
                if action in ('purchase_crew_slot','select_country','set_options','assign_crews','reset_profile') \
                        or set(profile.get('crewSkillSnapshots',{})) != expected_crews:
                    self._sync_crew_skill_snapshots(profile)
                if ownership_changed:
                    self._seed_research_targets(profile)
                    battle_pass.sync(profile, self.catalog, time.time())
                self._save_active_lineup(profile)
                profile['countryCrews'][profile['country']] = copy.deepcopy(profile['crewGroups'])
                profile['countrySelections'].setdefault(profile['country'], {})[profile['group']] = profile['selectedUnit']
            result = {"schemaVersion": SCHEMA, "revision": current_revision + 1, "profile": profile}
            settlement_receipt = None
            with self.db:
                if battle_record is not None:
                    self._archive_squad_events(profile['battleHistory'][-1])
                if compact_settlement:
                    settlement_receipt = self._profile_delta(json.loads(previous_encoded), result, append_history=True)
                # Replays read the authoritative state. The legacy statistics
                # import completes before accepting new commands.
                receipt = result
                if profile.get('statisticsImportVersion') == 2:
                    receipt = {'schemaVersion': SCHEMA, 'revision': result['revision'], 'action': action}
                    if combat_event:
                        receipt['battleId'] = payload['battleId']
                    elif active := profile.get('activeBattle'):
                        context = {key: active[key] for key in ('id', 'unit', 'lives', 'difficulty',
                                   'mission', 'startedAt', 'actionRewards') if key in active}
                        if world := active.get('modeRules', {}).get('map'):
                            context['modeRules'] = {'map': {key: world[key] for key in ('locName', 'level') if key in world}}
                        receipt['battleContext'] = context
                if settlement_receipt is not None:
                    receipt = {**receipt, 'settlementDelta': settlement_receipt}
                encoded_profile = json.dumps(profile, ensure_ascii=False, separators=(',', ':'))
                if resetting:
                    self.db.execute('DELETE FROM operations')
                    self.db.execute('DELETE FROM battles')
                    self.db.execute('DELETE FROM battle_squad_events')
                    self.db.execute('DELETE FROM interrupted_battles')
                    self.db.execute('DELETE FROM pending_battles')
                self.db.execute("UPDATE profile SET revision=?,value=? WHERE id=1",
                                (result['revision'], encoded_profile))
                self.db.execute("INSERT INTO operations VALUES(?,?)", (operation, json.dumps(receipt)))
                if battle_record:
                    self.db.execute("INSERT INTO battles VALUES(?,?)", battle_record)
                    if action == 'settle_pending_battle':
                        self.db.execute('DELETE FROM pending_battles WHERE id=?', (battle_record[0],))
                if pending_record:
                    self.db.execute('INSERT INTO pending_battles VALUES(?,?,?)', pending_record)
                if interrupted_record:
                    self.db.execute("INSERT INTO interrupted_battles VALUES(?,?,?)", interrupted_record)
            self.snapshot_dirty = True
            if action == 'settle_pending_battle':
                self.rejoined_battles.discard(battle_record[0])
            # Delta clients read live revisions from SQLite. Refresh their
            # bootstrap mirror at startup and on the next non-combat command.
            if not (combat_event and (combat_delta == 2 or settlement_delta)):
                self._publish(result, encoded_profile=encoded_profile)
            if settlement_receipt is not None:
                return settlement_receipt
            if combat_event and combat_delta:
                delta = {'schemaVersion': SCHEMA, 'revision': result['revision'],
                         'baseRevision': current_revision, 'activeBattle': profile['activeBattle']}
                if combat_delta == 2:
                    # These fields are created at begin_battle and never changed
                    # by COMBAT_EVENT_ACTIONS. The GUI already holds this revision.
                    delta['activeBattle'] = {key: value for key, value in profile['activeBattle'].items()
                                             if key not in ('modeRules', 'hudRewardQuotes')}
                    delta['retainBattleSetup'] = True
                # AI spare consumption persists beyond the current battle.
                if action == 'advance_bot':
                    delta['npcDailyBackups'] = profile.get('npcDailyBackups', {})
                return delta
            if profile_delta and not resetting:
                return self._profile_delta(json.loads(previous_encoded), result)
            return result

    def close(self):
        with self.lock:
            self.db.close()
            lease = getattr(self, '_session_lease', None)
            if lease is not None:
                lease.close()

def local_account_request(project: Path, request: dict):
    if not isinstance(request, dict) or request.get("action") not in ("state", "register", "login", "auto"):
        raise ValueError("未知的登录操作。")
    for key in ("name", "password"):
        if not isinstance(request.get(key, ""), str) or len(request.get(key, "")) > 128:
            raise ValueError("账号或密码格式不正确。")
    for key in ("rememberName", "rememberPassword", "automatic"):
        if type(request.get(key, False)) is not bool:
            raise ValueError("登录选项无效。")
    response = subprocess.run([str(project/"bin"/"LocalAccountBridge.exe")],
        input=json.dumps(request).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=45)
    result = json.loads(response.stdout)
    if result.get("error"):
        raise ValueError(result["error"])
    return result

def serve(directory: Path, catalog_path: Path, port: int, native_login=False, account_root: Path | None = None):
    project = Path(__file__).resolve().parents[1]
    # Login preferences and player saves belong to the installation even when
    # the session uses a private data/client tree assembled from community mods.
    accounts = account_root.resolve(strict=True) if account_root is not None else project
    catalog_document = schema_compat.load_catalog_tolerant(
        catalog_path,
        name="unit-catalog",
        required_keys=("units",),
        known_top_keys=(
            "battleRatingSource", "clientVersion", "portedUnits", "portedUnitsSourceVersion",
            "additionalVehicleSource", "shopSHA256", "sourceSHA256", "sources", "units",
        ),
        entry_container="units",
        known_entry_keys=(
            "battleRating", "battleRatings", "battleRatingsByMode", "bundleGroup", "class",
            "country", "event", "gift", "gold", "inShop", "marketplaceItemdefId", "masterUnit",
            "navalReserve", "normalResearch", "offlinePackResearch", "previousRankRequired", "previousUnit", "rank",
            "rankType", "requiredUnlock", "research", "shopGroup", "shopOrder", "silver",
            "slaveUnits", "starter", "trainingSilver",
        ),
        logger=LOGGER,
    )
    mod_loader.install(project, catalog_document['units'])
    # Compatibility with pre-deployment infantry histories; new events use
    # the canonical stock catalog entries and their original reward factors.
    infantry.augment_catalog(catalog_document['units'])
    infantry.augment_rewards(rewards.DATA)
    store = None
    rooms = custom_battles.CustomBattles()
    login_lock = threading.Lock()
    token = secrets.token_hex(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def reply(self, status, value):
            started = getattr(self, 'command_started_at', None)
            if started is not None and self.headers.get('X-WTOFFLINE-Combat-Delta') == '2':
                value = {**value, 'serverMs': round((time.perf_counter() - started) * 1000, 3)}
            data = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if started is not None:
                self.send_header('X-WTOFFLINE-Server-Ms',
                                 str(round((time.perf_counter() - started) * 1000, 3)))
            try:
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # The peer can time out before receiving a committed receipt.
                # Retrying with the same operation ID reads that receipt.
                pass
        def authorized(self):
            origin = self.headers.get('Origin')
            local_origin = f'http://127.0.0.1:{self.server.server_port}'
            if self.headers.get("X-WTOFFLINE-Token") != token or (origin and origin != local_origin):
                self.reply(403, {"error": "Local session authorization required"})
                return False
            return True
        def do_GET(self):
            if self.path.startswith('/shop/'):
                root = Path(__file__).resolve().parents[1]/'data/shop'
                relative = unquote(urlsplit(self.path).path[len('/shop/'):]) or 'index.html'
                asset = (root/relative).resolve()
                if not asset.is_relative_to(root.resolve()) or not asset.is_file() or asset.suffix not in ('.html','.css','.js','.jpg','.png','.avif','.svg'):
                    return self.reply(404, {'error':'Unknown shop asset'})
                data = asset.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type',mimetypes.guess_type(asset.name)[0] or 'application/octet-stream')
                self.send_header('Content-Length',str(len(data)))
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'self'")
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path == "/health":
                return self.reply(200, {"app": APP, "schemaVersion": SCHEMA, "pid": os.getpid(),
                                        "profileDir": str(directory.resolve()),
                                        "schemaWarningsCount": len(schema_compat.get_warnings())})
            if self.path.startswith('/public-configs/'):
                return self.reply(404, {'error':'Use bundled offline configuration'})
            if not self.authorized():
                return
            if self.path == '/v1/mods':
                try:
                    return self.reply(200, mod_loader.status(project))
                except (ValueError, OSError) as exc:
                    return self.reply(400, {'error': str(exc)})
            if store is None:
                return self.reply(409, {"error": "请先登录本地账号。"})
            if self.path == "/v1/profile":
                self.command_started_at = time.perf_counter()
                return self.reply(200, store.read(known_revision=self.headers.get('X-WTOFFLINE-Profile-Revision')))
            if self.path.startswith('/v1/map-preferences/'):
                mode_id = self.path.removeprefix('/v1/map-preferences/')
                try:
                    return self.reply(200, maps.preferences(store.read()['profile'], mode_id))
                except ValueError as error:
                    return self.reply(400, {'error': str(error)})
            if self.path == '/v1/store':
                return self.reply(200, {'items':store.store_items})
            if self.path == '/v1/inventory':
                saved=store.read()['profile']
                day=offline_inventory.backup_calendar_day(int(time.time()),store.crate_rules)
                return self.reply(200, {'inventory':saved.get('offlineInventory',{'schemaVersion':1,'items':{}}),
                    'dailyBackups':offline_inventory.daily_backup_status(saved,day,store.crate_rules)})
            if self.path == '/v1/silver-crate':
                odds=offline_inventory.probabilities(store.crate_rules)
                return self.reply(200, {'crateId':store.crate_rules['crateId'],
                    'silverPerDraw':store.crate_rules['silverPerDraw'],
                    'maximumQuantity':store.crate_rules['maxDrawsPerPurchase'],
                    'singlePrizePerDraw':True,'available':bool(store.hidden_vehicle_pool['approvedUnits']),
                    'poolStatus':store.hidden_vehicle_pool['status'],
                    'probabilities':{key:{'numerator':p.numerator,'denominator':p.denominator} for key,p in odds.items()}})
            if self.path == '/v1/market':
                generation=store.read()['profile']['battleCount']
                return self.reply(200, {'currency':'GJN','generation':generation,'items':{key:{**item,'quote':market.quote(key,item,store.market_quote_key,generation=generation)}
                    for key,item in store.market_items.items()}})
            if self.path == "/v1/bots/interface":
                return self.reply(200, BOT_INTERFACE)
            if self.path.startswith('/v1/bots/profile/'):
                bot_id = self.path.rsplit('/',1)[-1]
                if bot_id.startswith('roster-'):
                    try:
                        return self.reply(200, bot_profiles.squadron_member(store.squadron_directory, bot_id, store.catalog))
                    except ValueError as error:
                        return self.reply(404, {'error':str(error)})
                saved=store.read()['profile']
                active=saved.get('activeBattle') or saved.get('lastBattleBotContext')
                if not active:return self.reply(404,{'error':'No local battle roster'})
                try:
                    return self.reply(200,bot_profiles.build(active,bot_id,store.catalog,saved.get('airBotStats',{}).get(bot_id)))
                except ValueError as error:
                    return self.reply(404,{'error':str(error)})
            self.reply(404, {"error": "Unknown local endpoint"})
        def do_POST(self):
            nonlocal store
            self.command_started_at = time.perf_counter()
            if not self.authorized():
                return
            if self.path == '/v1/shutdown':
                self.reply(200, {'pid': os.getpid()})
                self.server.shutdown()
                return
            if native_login and self.path == "/v1/local-login":
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 8192:
                        raise ValueError("无效的登录请求。")
                    request = json.loads(self.rfile.read(size))
                    with login_lock:
                        if store is not None:
                            return self.reply(200, {"directory": store.directory.as_posix()})
                        result = local_account_request(accounts, request)
                        if request["action"] == "state":
                            return self.reply(200, result)
                        path = (accounts / "Save" / result["folder"]).resolve(strict=True)
                        if path.parent != accounts/"Save" or not (path/"account.json").is_file():
                            raise ValueError("本地账号的存档目录无效。")
                        opened = ProfileStore.open_game_session(path, catalog_document["units"])
                        try:
                            selected = {"directory": path.as_posix()}
                            atomic_json(path/"runtime.json", {**runtime, "squadronDirectory":opened.squadron_directory_path.as_posix()})
                            (path/".new-slot").unlink(missing_ok=True)
                            for root in dict.fromkeys((accounts, project)):
                                pointer = root/"data"/"active-save.txt"
                                tmp = pointer.with_suffix(".tmp")
                                tmp.write_text(path.name,encoding="utf-8")
                                os.replace(tmp,pointer)
                            atomic_json(directory/"selected.json", selected)
                        except Exception:
                            opened.close()
                            raise
                        opened.custom_lan = rooms
                        store = opened
                        return self.reply(200, selected)
                except (ValueError, UnicodeError) as error:
                    return self.reply(400, {"error": str(error)})
                except (OSError, subprocess.SubprocessError, sqlite3.Error):
                    return self.reply(503, {"error": "无法打开本地账号存档，请重试。"})
            if self.path == '/v1/mods/config':
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 < size <= 4096:
                        raise ValueError('模组设置请求大小无效')
                    request = json.loads(self.rfile.read(size))
                    return self.reply(200, mod_loader.set_enabled(project, request.get('id'), request.get('enabled')))
                except (ValueError, OSError, AttributeError) as exc:
                    return self.reply(400, {'error':str(exc)})
            if store is None:
                return self.reply(409, {"error": "请先登录本地账号。"})
            if self.path == "/v1/custom-battles":
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if not 0 < length <= custom_battles.MAX_MESSAGE:
                        raise ValueError("房间请求大小无效。")
                    request = custom_battles.table(json.loads(self.rfile.read(length)))
                    validate_start = None
                    if request["op"] == "start_session":
                        # Read before taking the room lock: begin_battle validates the
                        # match from inside the profile transaction in the other order.
                        saved = store.read()["profile"]
                        def validate_start(room):
                            return custom_lan_actors.validated_snapshot(room, saved, store.catalog)
                    result = rooms.command(request["op"], custom_battles.table(request.get("params") or {}),
                                           request.get("identity"), validate_start=validate_start)
                    return self.reply(200, {"error": 0, **result})
                except (ValueError, TypeError, KeyError, OSError, RecursionError) as error:
                    return self.reply(200, {"error": 1, "error_id": getattr(error, "code", "CUSTOM_ROOM_ERROR"),
                                            "error_message": str(error)})
            if self.path == "/v1/bots/plan":
                return self.reply(200, make_bot_plan(store.read()["profile"], store.catalog))
            if self.path != "/v1/command":
                return self.reply(404, {"error": "Unknown local endpoint"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 131072:
                    raise ValueError("Invalid local command size")
                version = self.headers.get('X-WTOFFLINE-Combat-Delta')
                result = store.apply(json.loads(self.rfile.read(length)),
                                     combat_delta=2 if version == '2' else version == '1',
                                     profile_delta=self.headers.get('X-WTOFFLINE-Profile-Delta') == '1',
                                     settlement_delta=self.headers.get('X-WTOFFLINE-Settlement-Delta') == '1')
                self.reply(200, result)
            except Conflict as error:
                self.reply(409, {"error": str(error), "current": store.read()})
            except (ValueError, UnicodeError) as error:
                self.reply(400, {"error": str(error)})
            except sqlite3.OperationalError as error:
                code = getattr(error, 'sqlite_errorcode', 0)
                LOGGER.warning("Local profile transaction failed (SQLite code %s)", code)
                if (code & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    self.reply(503, {"error": "本地存档正在忙，请稍后重试。"})
                else:
                    self.reply(500, {"error": "本地存档暂时无法写入。"})
            except OSError as error:
                LOGGER.warning("Local profile snapshot publication failed (errno %s)", error.errno)
                self.reply(503, {"error": "本地存档快照暂时无法更新，请稍后重试。"})
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    # Finish accepted local transactions before closing the last WAL connection.
    server.daemon_threads = False
    if not native_login:
        try:
            store = ProfileStore.open_game_session(directory, catalog_document["units"])
            store.custom_lan = rooms
        except BaseException:
            server.server_close()
            rooms.close()
            raise
    # The picker marks only a deliberately created, empty slot. Once initialized,
    # a removed database must never make this folder look like a new save again.
    if store is not None:
        (store.directory / '.new-slot').unlink(missing_ok=True)
    runtime = {"app": APP, "schemaVersion": SCHEMA,
        "baseUrl": f"http://127.0.0.1:{server.server_port}", "token": token, "pid": os.getpid(),
        "squadronDirectory": (store.squadron_directory_path if store else project/"data/squadron-directory.json").as_posix()}
    atomic_json(directory / "runtime.json", runtime)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        rooms.close()
        if store is not None:
            store.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--port", type=int, default=43173)
    parser.add_argument("--native-login", action="store_true")
    parser.add_argument("--account-root", type=Path)
    args = parser.parse_args()
    serve(args.data, args.catalog, args.port, args.native_login, args.account_root)

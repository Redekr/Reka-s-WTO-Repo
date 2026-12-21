"""LAN discovery and transient custom-battle rooms. No profile API is exposed on LAN."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hmac
import http.client
import ipaddress
import json
import secrets
import socket
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


PROTOCOL = "WTO-custom-room/1"
DISCOVERY_PORT = 43219
MAX_MESSAGE = 131072
HOST_LOSS_TIMEOUT = 15


def _debug(message):
    try:
        path = Path(__file__).resolve().parents[1] / "data" / "custom-battle-debug.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S") + " " + message + "\n")
    except Exception:
        pass


class RoomError(ValueError):
    def __init__(self, message, code="CUSTOM_ROOM_ERROR"):
        super().__init__(message)
        self.code = code


def packet(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def table(value):
    if not isinstance(value, dict):
        raise RoomError("房间数据格式无效。")
    return value


def player_name(value):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 64:
        raise RoomError("玩家昵称无效。")
    return value.strip()


def lan_address(value):
    ip = ipaddress.ip_address(value)
    return ip.version == 4 and not ip.is_multicast and not ip.is_unspecified and (
        ip.is_link_local or ip.is_loopback or ip.is_private)


def capacity(settings, fallback):
    size = settings.get("players") or fallback
    if type(size) is not int or not 1 <= size <= 128:
        raise RoomError("房间人数上限无效。")
    return size


def digest_matches(room, filters):
    for path, rule in filters.items():
        val = room
        for part in path.split("/"):
            val = val.get(part) if isinstance(val, dict) else None
        if rule.get("test") == "eq" and val != rule.get("value"):
            return False
        if rule.get("test") == "in" and val not in rule.get("value", []):
            return False
    return True


class Room:
    def __init__(self, params, identity):
        self.lock = threading.RLock()
        self.id = secrets.randbelow(2 ** 30) + 1
        self.settings = copy.deepcopy(table(params.get("public")))
        table(self.settings.get("mission"))
        self.size = capacity(self.settings, params.get("size"))
        self.password = str(params.get("password") or "")
        self.friends = set(identity.get("friends") or [])
        self.owner = secrets.token_hex(32)
        self.members = {}
        self.next_member = 1
        self.closed = False
        self.match_id = None
        self.last_match_id = None
        self.roster = {}
        self.npcs = None
        self.frames = None
        self.finished = set()
        self.chat = []
        self.chat_seq = 0
        self._add(self.owner, identity["name"], True)

    def _add(self, key, name, operator):
        idx = self.next_member
        self.next_member += 1
        self.members[key] = {"id": idx, "name": player_name(name), "seen": time.monotonic(),
                             "public": {"operator": operator, "ready": False}}

    def _expire(self):
        interval = 180 if self.match_id else 70
        cutoff = time.monotonic() - interval
        for key in list(self.members):
            if key != self.owner and self.members[key]["seen"] < cutoff:
                self._remove(key)

    def _remove(self, key):
        member = self.members.pop(key, None)
        if member:
            self.finished.discard(member["id"])
            if self.frames and member["id"] in self.roster:
                self.frames.depart(member["id"])
        if key == self.owner:
            if self.frames is not None:
                self.frames.abort()
            self.closed = True
        self._maybe_finish()

    def _maybe_finish(self):
        remaining = self.roster.keys() & {m["id"] for m in self.members.values()}
        if self.match_id and remaining <= self.finished:
            self.last_match_id = self.match_id
            self.match_id = self.frames = None
            self.roster.clear()
            self.npcs = None
            self.finished.clear()
            for m in self.members.values():
                m["public"]["ready"] = False

    def _public(self):
        settings = copy.deepcopy(self.settings)
        settings.update(players=self.size, hasPassword=bool(self.password), hasSession=self.match_id is not None,
                        creator=self.members[self.owner]["name"])
        settings["mission"]["maxPlayers"] = self.size
        return settings

    def digest(self, compact=False):
        with self.lock:
            self._expire()
            if self.closed or self.settings.get("hidden"):
                return None
            public = self._public()
            # Broadcast only the room identifier. The browser reads the options over TCP.
            public.pop("chatPassword", None)
            if compact:
                return {"roomId": self.id}
            return {"roomId": self.id, "public": public, "membersCnt": len(self.members),
                    "size": self.size, "hasPassword": bool(self.password),
                    "phase": "running" if self.match_id else "lobby"}

    def snapshot(self, key):
        members = [{"memberId": m["id"], "userId": m["id"], "name": m["name"],
                    "public": copy.deepcopy(m["public"]), "private": {}} for m in self.members.values()]
        return {"roomId": self.id, "public": self._public(), "members": members, "size": self.size,
                "membersCnt": len(members), "localMemberId": self.members[key]["id"],
                "phase": "running" if self.match_id else "lobby", "matchId": self.match_id,
                "participants": list(self.roster), "participant": self.members[key]["id"] in self.roster,
                "localFinished": self.members[key]["id"] in self.finished, "chat": list(self.chat)}

    def handle(self, op, key, params, name=None, validate_start=None):
        with self.lock:
            self._expire()
            if self.closed or int(params.get("roomId", self.id)) != self.id:
                raise RoomError("房间已关闭。", "ROOM_GONE")
            if op == "join_room" and key not in self.members:
                if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
                    raise RoomError("房间身份无效。")
                if not hmac.compare_digest(str(params.get("password") or "").encode(), self.password.encode()):
                    raise RoomError("房间密码不正确。", "SERVER_ERROR_ROOM_PASSWORD_MISMATCH")
                if self.settings.get("friendOnly") and name not in self.friends:
                    raise RoomError("该房间仅限房主的好友加入。")
                if self.match_id and not self.settings.get("allowJIP"):
                    raise RoomError("本局已经开始，请等待下一局。")
                if len(self.members) >= self.size:
                    raise RoomError("房间已满。")
                self._add(key, name, False)
            if key not in self.members:
                raise RoomError("已离开房间。", "ROOM_GONE")
            member = self.members[key]
            member["seen"] = time.monotonic()
            if op in ("destroy_room", "set_attributes", "set_password", "kick_from_room", "start_session"):
                if key != self.owner:
                    raise RoomError("此操作需要房主权限。")

            if op == "battle_roster":
                if self.match_id != params.get("matchId") or member["id"] not in self.roster:
                    raise RoomError("你未加入本场对局。")
                room = self.snapshot(key)
                room.update(members=copy.deepcopy(list(self.roster.values())), membersCnt=len(self.roster))
                if self.npcs is not None:
                    room["npcPlan"] = self.npcs["host" if key == self.owner else "guest"]
                return room
            if op in ("join_room", "state"):
                pass
            elif op in ("leave_room", "destroy_room"):
                self._remove(key)
                return {}
            elif op == "set_attributes":
                if self.match_id:
                    raise RoomError("对局进行中，请在回到房间后更改设置。")
                if params.get("private"):
                    raise RoomError("此联机方式要求各端使用已安装的任务。")
                settings = table(params.get("public"))
                updated = {**self.settings, **copy.deepcopy(settings)}
                table(updated["mission"])
                new_size = capacity(updated, self.size)
                if new_size < len(self.members):
                    raise RoomError("人数上限低于房间当前人数。")
                self.settings, self.size = updated, new_size
            elif op == "set_password":
                self.password = str(params.get("password") or "")
            elif op == "set_member_attributes":
                attrs = table(params.get("public") or {})
                for k, v in attrs.items():
                    if k in ("operator", "host", "connect_ready", "ready"):
                        continue
                    if v is None:
                        member["public"].pop(k, None)
                    else:
                        member["public"][k] = copy.deepcopy(v)
            elif op == "set_ready_state":
                member["public"]["ready"] = params.get("state") is True
                if isinstance(params.get("unit"), str):
                    member["public"]["unit"] = params["unit"]
                if type(params.get("mrankDelta")) is int:
                    member["public"]["mrankDelta"] = params["mrankDelta"]
            elif op == "post_chat":
                message = params.get("text")
                if not isinstance(message, str) or not 0 < len(message.strip()) <= 256:
                    raise RoomError("房间消息需为 1 至 256 个字符。")
                self.chat_seq += 1
                self.chat.append({"id": self.chat_seq, "memberId": member["id"],
                                  "name": member["name"], "text": message.strip()})
                self.chat = self.chat[-100:]
            elif op == "kick_from_room":
                target = next((k for k, m in self.members.items() if m["id"] == params.get("memberId")), None)
                if target == self.owner or target is None:
                    raise RoomError("无法移除此房间成员。")
                self._remove(target)
            elif op == "start_session":
                if not self.match_id:
                    if not self.settings["mission"].get("name"):
                        raise RoomError("请选择任务。")
                    if member["public"].get("spectator"):
                        raise RoomError("房主需选择参战载具才能启动本地战场。")
                    if any(not m["public"].get("ready") and not m["public"].get("spectator")
                           for k, m in self.members.items() if k != self.owner):
                        raise RoomError("仍有玩家未准备。")
                    _debug("start_session members=" + repr([
                        (m.get("name"), (m.get("public") or {}).get("team"),
                         (m.get("public") or {}).get("unit"))
                        for m in self.members.values()
                    ]) + " country_allies=" + repr(self.settings.get("country_allies"))
                       + " country_axis=" + repr(self.settings.get("country_axis")))
                    match_id = secrets.token_hex(16)
                    roster = self.snapshot(key)
                    players = [m for m in roster["members"] if not m["public"].get("spectator")]
                    roster.update(matchId=match_id, phase="running", members=players, membersCnt=len(players))
                    npcs = validate_start(roster) if validate_start else None
                    if len(players) > 1:
                        from custom_lan_frames import CustomLanFrames
                        self.frames = CustomLanFrames(roster["members"])
                    self.match_id = match_id
                    self.npcs = npcs
                    self.roster = {m["memberId"]: m for m in players}
            elif op in ("finish_match", "frame"):
                if op == "finish_match" and self.last_match_id and params.get("matchId") == self.last_match_id:
                    return {}
                if not self.match_id or params.get("matchId") != self.match_id:
                    raise RoomError("本场对局已结束。")
                if member["id"] not in self.roster:
                    raise RoomError("你未加入本场对局。")
                if op == "frame":
                    if self.frames is None or member["id"] in self.finished:
                        raise RoomError("本场没有启用多人同步。")
                    return self.frames.exchange(member["id"], params)
                if member["id"] in self.finished:
                    return {}
                if self.frames and "stats" in params:
                    self.frames.final_score(member["id"], params["stats"])
                if self.frames and key == self.owner:
                    if params.get("winnerTeam") in (0, 1, 2):
                        self.frames.finish(params["winnerTeam"])
                    else:
                        self.frames.abort()
                if self.frames:
                    self.frames.depart(member["id"])
                self.finished.add(member["id"])
                self._maybe_finish()
            else:
                raise RoomError("房间不支持此操作。")
            room = self.snapshot(key)
            if op == "state":
                return {"room": room, "phase": room["phase"], "matchId": room["matchId"]}
            return room


class LanHost:
    def __init__(self, room, discovery_port):
        self.room = room
        self.stopping = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(handler):
                try:
                    if not lan_address(handler.client_address[0]) or handler.path != "/custom-room/v1":
                        handler.send_error(404)
                        return
                    length = int(handler.headers.get("Content-Length", 0))
                    if not 0 < length <= MAX_MESSAGE or handler.headers.get("Origin"):
                        handler.send_error(400)
                        return
                    handler.connection.settimeout(4)
                    req = table(json.loads(handler.rfile.read(length)))
                    params = table(req["params"])
                    if req["op"] == "digest" and params.get("roomId") == room.id:
                        result = {"room": room.digest()}
                    else:
                        result = room.handle(req["op"], str(req["key"]), params, req.get("name"))
                    data = packet({"error": 0, **result})
                except (ValueError, KeyError, TypeError, RecursionError, OSError) as exc:
                    data = packet({"error": 1, "error_id": getattr(exc, "code", "CUSTOM_ROOM_ERROR"),
                                   "error_message": str(exc)})
                handler.send_response(200)
                handler.send_header("Content-Type", "application/json")
                handler.send_header("Content-Length", str(len(data)))
                handler.end_headers()
                handler.wfile.write(data)

        self.http = ThreadingHTTPServer(("", 0), Handler)
        self.port = self.http.server_port
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp.bind(("", discovery_port))
            self.udp.settimeout(.3)
        except OSError:
            self.udp.close()
            self.http.server_close()
            raise
        self.listener = threading.Thread(target=self._listen, daemon=True)
        self.web = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": .1}, daemon=True)
        self.listener.start()
        self.web.start()

    def _listen(self):
        while not self.stopping.is_set():
            try:
                data, sender = self.udp.recvfrom(256)
                if not lan_address(sender[0]):
                    continue
                query = table(json.loads(data))
                if query.get("protocol") != PROTOCOL or len(str(query.get("nonce", ""))) != 24:
                    continue
                digest = self.room.digest(compact=True)
                if digest:
                    response = packet({**query, "port": self.port, "room": digest})
                    if len(response) <= 8192:
                        self.udp.sendto(response, sender)
            except (OSError, ValueError, TypeError):
                continue

    def close(self):
        self.stopping.set()
        self.http.shutdown()
        self.http.server_close()
        self.listener.join(1)
        self.udp.close()


class CustomBattles:
    def __init__(self, discovery_port=DISCOVERY_PORT):
        self.discovery_port = discovery_port
        self.lock = threading.RLock()
        self.host = self.endpoint = self.key = self.room_id = None
        self.native_uid = 1
        self.contact_lost_at = None
        self.known = {}
        self.pending_join = {}

    def _discover(self, filters):
        observed = {}
        nonce = secrets.token_hex(12)
        query = packet({"protocol": PROTOCOL, "nonce": nonce})
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("", 0))
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for addr in ("255.255.255.255", "127.0.0.1"):
                try:
                    sock.sendto(query, (addr, self.discovery_port))
                except OSError:
                    pass
            deadline = time.monotonic() + .45
            while len(observed) < 100:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                sock.settimeout(remaining)
                try:
                    data, sender = sock.recvfrom(8192)
                except (TimeoutError, OSError):
                    break
                try:
                    reply = table(json.loads(data))
                    if reply.get("protocol") != PROTOCOL or reply.get("nonce") != nonce or not lan_address(sender[0]):
                        continue
                    room, port = table(reply["room"]), reply["port"]
                    if type(port) is not int or not 1024 <= port <= 65535 or type(room["roomId"]) is not int:
                        continue
                    observed[room["roomId"]] = (sender[0], port)
                except (ValueError, KeyError, TypeError, RecursionError):
                    continue
        def read_digest(entry):
            room_id, endpoint = entry
            try:
                room = self._send(endpoint, "digest", "", {"roomId": room_id}, timeout=.8).get("room")
                if room and room.get("roomId") == room_id and digest_matches(room, filters):
                    return room
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                pass
            return None

        # The UDP advert fits in one packet even when the native room settings
        # contain long vehicle lists. Fetch the settings for the left details pane.
        with ThreadPoolExecutor(max_workers=8) as pool:
            rooms = [room for room in pool.map(read_digest, observed.items()) if room]
        with self.lock:
            self.known = {room["roomId"]: observed[room["roomId"]] for room in rooms}
        return {"digest": rooms}

    @staticmethod
    def _send(endpoint, op, key, params, name=None, timeout=2.5):
        conn = http.client.HTTPConnection(*endpoint, timeout=timeout)
        try:
            conn.request("POST", "/custom-room/v1",
                         body=packet({"op": op, "key": key, "params": params, "name": name}),
                         headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            body = response.read(MAX_MESSAGE + 1)
            if response.status != 200 or len(body) > MAX_MESSAGE:
                raise RoomError("房主的响应无效。")
            result = table(json.loads(body))
            if result.pop("error", 1):
                raise RoomError(str(result.get("error_message", "房间请求失败。")), result.get("error_id"))
            return result
        finally:
            conn.close()

    def _map_members(self, value):
        room = value.get("room") or value
        for member in room.get("members", []):
            idx = member["memberId"]
            # Each offline client can have UID 1. Only its own room member
            # should compare equal to the UID used by the native UI.
            remote_uid = 1000000000 + idx
            member["userId"] = self.native_uid if idx == room["localMemberId"] else (
                remote_uid + 1000000000 if remote_uid == self.native_uid else remote_uid)
        return value

    def close(self):
        with self.lock:
            if self.host:
                self.host.close()
            self.host = self.endpoint = self.key = self.room_id = None
            self.contact_lost_at = None
            self.pending_join.clear()

    def command(self, op, params, identity=None, validate_start=None):
        if op == "fetch_rooms_digest2":
            return self._discover(table(params.get("filter") or {}))
        with self.lock:
            if op in ("create_room", "join_room"):
                identity = table(identity)
                name = player_name(identity.get("name"))
                uid = int(identity["userId"])
                if self.room_id is not None:
                    if (op == "create_room" and self.host) or params.get("roomId") == self.room_id:
                        return self.command("state", {})["room"]
                    raise RoomError("请先退出当前房间。")
                if op == "create_room":
                    room = Room(params, identity)
                    self.host = LanHost(room, self.discovery_port)
                    self.key, self.room_id = room.owner, room.id
                    self.native_uid = uid
                    return self._map_members(room.snapshot(self.key))
                room_id = int(params["roomId"])
                endpoint = self.known.get(room_id)
                if not endpoint:
                    raise RoomError("房间已离开列表，请刷新。")
                key = self.pending_join.setdefault(room_id, secrets.token_hex(32))
                room = self._send(endpoint, op, key, params, name)
                self.endpoint, self.key, self.room_id, self.native_uid = endpoint, key, room_id, uid
                self.pending_join.clear()
                return self._map_members(room)
            if self.room_id is None:
                if op in ("state", "leave_room", "destroy_room"):
                    return {"room": None, "phase": "lobby", "matchId": None}
                raise RoomError("请先加入房间。")
            try:
                if self.host:
                    result = self.host.room.handle(op, self.key, params, validate_start=validate_start)
                else:
                    result = self._send(self.endpoint, op, self.key, {"roomId": self.room_id, **params})
                    self.contact_lost_at = None
            except RoomError as exc:
                if exc.code == "ROOM_GONE":
                    self.close()
                    if op in ("state", "leave_room"):
                        return {"room": None, "phase": "lobby", "matchId": None}
                raise
            except (OSError, http.client.HTTPException):
                if op == "leave_room":
                    self.close()
                    return {}
                if self.contact_lost_at is None:
                    self.contact_lost_at = time.monotonic()
                elif op == "state" and time.monotonic() - self.contact_lost_at >= HOST_LOSS_TIMEOUT:
                    self.close()
                    return {"room": None, "phase": "lobby", "matchId": None}
                raise RoomError("暂时无法联系房主。")
            if op in ("leave_room", "destroy_room"):
                self.close()
            return self._map_members(result)

    def start_snapshot(self, room_id, match_id):
        room = self.command("battle_roster", {"roomId": room_id, "matchId": match_id})
        if not room or room["roomId"] != room_id or room["phase"] != "running" or room["matchId"] != match_id:
            raise RoomError("这场局域网对局尚未启动或已结束。")
        return room

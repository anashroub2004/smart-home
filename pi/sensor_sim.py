"""
Sensor simulation on the REAL mockup: you choose what a room's sensors say (dark, someone inside, 30 °C) for a
while, and the whole house (rules, AI, app) acts on it with the real lights and fans. The model is small and you
sit next to it: its radar always sees you and the room's own light reaches its light sensor, so "someone walks
in at night" can only be tested this way. Values are marked as simulated and the AI never learns from them.

The node does it (firmware/room_node, pi/fake_nodes.py): it sends the chosen value instead of its sensor's on
the same topics (home/<room>/<kind>), so nothing else in the house needs to know. It must be the node: a value
sent by the Pi alone would be overwritten by the next real reading a few seconds later.

    home/<node>/sim        Pi -> node, not retained   {"room":"living","lux":20,"presence":1,"ttl_s":900}
    home/<node>/sim/state  node -> Pi, retained       {"living":{"set":{"lux":20,"mmwave":1,"pir":1},
                                                                  "real":{"lux":90,"mmwave":1,"pir":0},
                                                                  "left_s":840}}   ({} = none)
In /sim: a kind with a number = send this; with null = back to the real sensor; missing = unchanged.
"presence" = mmwave and pir of that room together. ttl_s (default 900, at most 3600) counts from now for the
room, and when it ends the room is back to its real sensors by itself (Pi off, Wi-Fi gone: still ends).
{"room":"living","clear":true} ends one room, {"clear":true} every room of the node. A node that restarts
forgets every simulation (it sends {} as its state).

This file holds the rules both sides use (the firmware does the same in C++). Standard library only.
"""
import time

KINDS = ("temp", "hum", "lux", "mmwave", "pir")
PRESENCE = ("mmwave", "pir")
DEFAULT_TTL_S = 900
MAX_TTL_S = 3600
STATE_EVERY_S = 30        # while a simulation runs the node repeats its state (left_s goes down)


def clamp_ttl(value):
    try:
        ttl = int(value)
    except (TypeError, ValueError):
        return DEFAULT_TTL_S
    return max(1, min(MAX_TTL_S, ttl))


def value_for(kind, v):
    """A number the node may send for this kind, or None (not a number)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return (1 if v >= 0.5 else 0) if kind in PRESENCE else float(v)


def apply(sims, body, room_kinds, now=None):
    """One home/<node>/sim message. sims = {room: {"set": {kind: value}, "until": t}} (changed in place),
    room_kinds = {room: kinds that room really has}. -> the rooms that changed."""
    now = time.time() if now is None else now
    if not isinstance(body, dict):
        return []
    rid = body.get("room")
    if body.get("clear"):
        rooms = [rid] if rid else list(sims)
        return [r for r in rooms if sims.pop(r, None) is not None]
    if rid not in room_kinds:
        return []
    kinds = room_kinds[rid]
    sim = sims.get(rid) or {"set": {}, "until": 0}
    asked = dict(body)
    if "presence" in asked:
        for k in PRESENCE:
            asked.setdefault(k, asked["presence"])
    for kind in KINDS:
        if kind not in asked or kind not in kinds:
            continue
        if asked[kind] is None:
            sim["set"].pop(kind, None)
        else:
            v = value_for(kind, asked[kind])
            if v is not None:
                sim["set"][kind] = v
    if not sim["set"]:
        return [rid] if sims.pop(rid, None) is not None else []
    sim["until"] = now + clamp_ttl(body.get("ttl_s", DEFAULT_TTL_S))
    sims[rid] = sim
    return [rid]


def expire(sims, now=None):
    """Rooms whose time is up are back to their real sensors. -> those rooms."""
    now = time.time() if now is None else now
    done = [r for r, s in sims.items() if now >= s["until"]]
    for r in done:
        del sims[r]
    return done


def state(sims, real, now=None):
    """The node's home/<node>/sim/state body. real = {room: {kind: the real reading}}."""
    now = time.time() if now is None else now
    return {r: {"set": dict(s["set"]),
                "real": {k: v for k, v in (real.get(r) or {}).items() if k in s["set"]},
                "left_s": max(0, int(s["until"] - now))}
            for r, s in sims.items()}


def simulated(state_body):
    """-> (keys, rooms) from a sim/state body: the SQLite keys ("living/lux") that carry a chosen value, and the
    rooms with any simulation. A simulated presence also makes the room's occ chosen."""
    keys, rooms = set(), set()
    for rid, s in (state_body or {}).items():
        chosen = (s or {}).get("set") or {}
        if not chosen:
            continue
        rooms.add(rid)
        keys.update(f"{rid}/{k}" for k in chosen)
        if any(k in PRESENCE for k in chosen):
            keys.add(f"{rid}/occ")
    return keys, rooms

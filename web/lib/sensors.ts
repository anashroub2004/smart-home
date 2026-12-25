// The room sensors a node can read. Each has a fixed place on the board, once per node (firmware/WIRING.md).
// The `hw` words matter: the node and the hub read them (firmware/room_node, pi/house_state.py), so they match docs/seed.json.

import type { HomeConfig, HomeState, NodeStatus, RoomConfig, RoomState } from "./contract";
import { nodeUi, sortedRooms } from "./view";
import { rowsWiring, type Wiring } from "./wiring";

export type SensorId = "climate" | "bh1750" | "ldr" | "radar" | "motion" | "doorway";

export interface Sensor {
  id: SensorId;
  label: string;
  part: string;
  keys: string[];
  hw: string;
  match: RegExp;
  /** can't be together in one room */
  not: SensorId[];
  /** what to do to see that it really works */
  test: string;
  /** what to look at when no reading comes */
  tip: string;
}

export const SENSORS: Sensor[] = [
  {
    id: "climate", label: "Temperature & humidity", part: "DHT11", keys: ["temp", "hum"], hw: "DHT11", match: /dht11/i, not: [],
    test: "Breathe on it: the humidity should rise.", tip: "Its signal wire goes to GPIO 4, and VCC to 3V3.",
  },
  {
    id: "bh1750", label: "Light level", part: "BH1750", keys: ["lux"], hw: "BH1750", match: /bh1750/i, not: ["ldr"],
    test: "Cover it with your hand: the number should drop.", tip: "SDA goes to GPIO 21 and SCL to GPIO 22. The board looks for it only when it starts, so switch the board off and on.",
  },
  {
    id: "ldr", label: "Light level (estimate)", part: "MH LDR module, cheaper", keys: ["lux"], hw: "MH LDR (AO GPIO35)", match: /\bldr\b/i, not: ["bh1750"],
    test: "Cover it with your hand: the number should drop. If it doesn't, check its wires.", tip: "Use its AO pin, not DO, on GPIO 35.",
  },
  {
    id: "radar", label: "Presence, even when still", part: "LD2410C radar", keys: ["occ"], hw: "LD2410C mmWave", match: /mmwave/i, not: ["doorway"],
    test: "Leave the room: it should change to empty.", tip: "TX and RX cross over: the radar's TX goes to GPIO 16 and its RX to GPIO 17.",
  },
  {
    id: "motion", label: "Motion in the room", part: "FC-51", keys: ["occ"], hw: "FC-51 motion", match: /fc-51(?!.*doorway)/i, not: ["doorway"],
    test: "Move your hand in front of it.", tip: "Turn the small screw on it until its light comes on only when something is in front.",
  },
  {
    id: "doorway", label: "Counting at the door", part: "FC-51 at the door", keys: ["occ"], hw: "FC-51 motion (doorway)", match: /fc-51.*doorway/i, not: ["motion", "radar"],
    test: "Walk through the door once.", tip: "Turn the small screw on it until its light comes on only when something is in front.",
  },
];

export const RESERVED_PINS = [4, 16, 17, 18, 21, 22, 34, 35]; // the sensors' places on every room board
export const NODE_MAX_ROOMS = 4; // MAX_ROOMS in firmware/room_node

export const sensorsOf = (room?: RoomConfig): Sensor[] =>
  SENSORS.filter((s) => (room?.hardware ?? []).some((h) => s.match.test(h)));

/** Pick or drop one; what can't be with it goes. */
export function toggleSensor(picked: SensorId[], id: SensorId): SensorId[] {
  if (picked.includes(id)) return picked.filter((x) => x !== id);
  const not = SENSORS.find((s) => s.id === id)!.not;
  return [...picked.filter((x) => !not.includes(x)), id];
}

/** The wires a sensor needs. An FC-51 has its own place next to a radar. */
function place(id: SensorId, together: SensorId[]): string {
  if (id === "bh1750" || id === "ldr") return "light";
  if (id === "motion" || id === "doorway") return together.includes("radar") ? "gpio18" : "gpio34";
  return id;
}

/** Which other room of this board already uses this sensor's place? */
export function takenBy(config: HomeConfig, node: string, id: SensorId, picked: SensorId[], self?: string): string | null {
  const mine = place(id, picked);
  for (const [rid, r] of sortedRooms(config, true)) {
    if (rid === self || r.node !== node) continue;
    const theirs = sensorsOf(r).map((s) => s.id);
    if (theirs.some((t) => place(t, theirs) === mine)) return r.name;
  }
  return null;
}

/** The room's `sensors` and `hardware` with this choice; other hardware (INA226…) stays. */
export function withSensors(room: RoomConfig, picked: SensorId[]): RoomConfig {
  const chosen = SENSORS.filter((s) => picked.includes(s.id));
  const had = sensorsOf(room);
  const kept = (room.hardware ?? []).filter((h) => !SENSORS.some((s) => s.match.test(h)));
  const same = (s: Sensor) => had.some((h) => h.id === s.id) && (room.hardware ?? []).find((h) => s.match.test(h));
  return {
    ...room,
    sensors: [...new Set(chosen.flatMap((s) => s.keys))],
    hardware: [...chosen.map((s) => same(s) || s.hw), ...kept],
  };
}

export function sensorWiring(picked: SensorId[]): Wiring {
  const V3 = "3V3", GND = "GND";
  const rows: Record<SensorId, [name: string, wires: [terminal: string, from: string][]]> = {
    climate: ["DHT11", [["Signal", "GPIO 4"], ["VCC", V3], ["GND", GND]]],
    bh1750: ["BH1750 light sensor", [["SDA", "GPIO 21"], ["SCL", "GPIO 22"], ["VCC", V3], ["GND", GND]]],
    ldr: ["MH LDR module", [["AO", "GPIO 35"], ["VCC", V3], ["GND", GND]]],
    radar: ["LD2410C radar", [["TX", "GPIO 16"], ["RX", "GPIO 17"], ["VCC", "5V rail"], ["GND", GND]]],
    motion: ["FC-51 motion", [["OUT", picked.includes("radar") ? "GPIO 18" : "GPIO 34"], ["VCC", V3], ["GND", GND]]],
    doorway: ["FC-51 at the door", [["OUT", "GPIO 34"], ["VCC", V3], ["GND", GND]]],
  };
  return rowsWiring(SENSORS.filter((s) => picked.includes(s.id)).map((s) => rows[s.id]));
}

/** Real proof that a sensor is there, or null. An FC-51 sends "nothing" even when it is not connected: only a detection counts. */
export function readingOf(s: Sensor, rs?: RoomState): string | null {
  if (!rs) return null;
  if (s.id === "climate") return rs.temp === undefined ? null : `${rs.temp.toFixed(1)}°C${rs.hum === undefined ? "" : ` · ${rs.hum}%`}`;
  if (s.id === "bh1750" || s.id === "ldr") return rs.lux === undefined ? null : `${rs.lux} lx`;
  if (s.id === "radar") return rs.mmwave === undefined ? null : rs.mmwave ? "Someone here" : "Empty";
  return rs.pir ? "Something is there" : rs.occ_since ? "Seen before, quiet now" : null;
}

/**
 * Is the room real yet? Home shows only "ready" rooms.
 *  board    its board never connected
 *  reading  the board is there, no sensor has said anything
 *  device   no sensors: waiting for its first device
 */
export type RoomStatus = "ready" | "board" | "reading" | "device";
export function roomStatus(id: string, room: RoomConfig, home: HomeState | null, nodes: Record<string, NodeStatus> | null): RoomStatus {
  if (Object.keys(room.devices ?? {}).length || !home || !nodes) return "ready"; // still loading: hide nothing
  if (nodeUi(nodes, room.node) === "never") return "board";
  const sensors = sensorsOf(room);
  if (!sensors.length) return "device";
  return sensors.some((s) => readingOf(s, home.rooms?.[id])) ? "ready" : "reading";
}

export const ROOM_STATUS_TEXT: Record<Exclude<RoomStatus, "ready">, string> = {
  board: "Waiting for its board",
  reading: "Waiting for the first reading",
  device: "Waiting for its first device",
};

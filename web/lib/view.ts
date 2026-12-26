// Turns contract data into the words and colours the design uses. No Firebase here.

import type { AiDecision, Alert, DeviceConfig, DeviceState, EventGroup, HomeConfig, HomeState, NodeStatus, RoomConfig, RoomState } from "./contract";
import { dayKey, HOME_TZ, homeDate, timeAgo } from "./format";

// ---------------------------------------------------------------- capabilities

export const canSwitch = (cfg: DeviceConfig) => cfg.caps.power === "write" || !!cfg.caps.lock;
/** Can the person tap it in the app? (monitor-only devices and app:false devices can't) */
export const appControllable = (cfg: DeviceConfig) => canSwitch(cfg) && cfg.control.app;
export const isMonitorOnly = (cfg: DeviceConfig) => !cfg.caps.lock && cfg.caps.power !== "write";
export const isLock = (cfg: DeviceConfig) => !!cfg.caps.lock;

/** Label for a level value, using the device's own steps ("Medium", "Bright", "50%"). */
export function levelLabel(cfg: DeviceConfig, value?: number): string | null {
  const lv = cfg.caps.level;
  if (!lv) return null;
  const v = value ?? lv.steps[Math.floor(lv.steps.length / 2)];
  let best = 0;
  lv.steps.forEach((s, i) => {
    if (Math.abs(s - v) < Math.abs(lv.steps[best] - v)) best = i;
  });
  return lv.labels[best] ?? `${v}%`;
}

export const defaultLevel = (cfg: DeviceConfig) => {
  const s = cfg.caps.level?.steps;
  return s ? s[Math.floor(s.length / 2)] : undefined;
};

export function deviceWatts(cfg: DeviceConfig, st?: DeviceState): number {
  if (!st?.v) return 0;
  if (st.watts !== undefined) return st.watts;
  return cfg.caps.level ? (cfg.watts * (st.level ?? 70)) / 100 : cfg.watts;
}

/** "0.06 W", "1.7 W", "0 W" — the mockup's LEDs draw far below 0.1 W, one digit would round them away. */
const small = (x: number, unit: string) => `${x < 0.005 ? "0" : x < 1 ? x.toFixed(2) : x.toFixed(1)} ${unit}`;
export const wattsText = (w?: number) => small(w ?? 0, "W");
export const whText = (wh?: number) => small(wh ?? 0, "Wh");

/** Text under the device name on a tile — same wording as the prototype. */
export function tileState(cfg: DeviceConfig, st: DeviceState | undefined, offline: boolean, pending: boolean): string {
  if (offline) return "Not connected";
  if (pending) return "Updating…";
  if (isLock(cfg)) return st?.v ? "Unlocked" : "Locked";
  if (!st?.v) return "Off";
  const w = cfg.caps.energy === "none" ? "" : ` · ${wattsText(deviceWatts(cfg, st))}`;
  if (cfg.caps.level) return `${levelLabel(cfg, st.level)}${w}`;
  if (cfg.caps.mode && st.mode) return `${st.mode}${w}`;
  if (cfg.caps.status) return `${st.status ?? "Running"}${w}`;
  return `On${w}`;
}

/** "App · Switch · Rules · AI" or "Monitor only" */
export function controlSummary(cfg: DeviceConfig): string {
  if (isMonitorOnly(cfg)) return "Monitor only";
  const c = cfg.control;
  const parts = [c.app && "App", c.button && "Switch", c.rules && "Rules", c.ai && "AI"].filter(Boolean);
  return parts.length ? parts.join(" · ") : "No one";
}

// ---------------------------------------------------------------- lookup

export interface DeviceRef {
  id: string;
  cfg: DeviceConfig;
  roomId: string;
  room: RoomConfig;
  node: string;
  /** "Living room fan", "Washer" */
  label: string;
}

export function deviceLabel(cfg: DeviceConfig, room: RoomConfig): string {
  if (cfg.icon === "washer" || cfg.icon === "lock" || cfg.name.toLowerCase().startsWith(room.name.toLowerCase())) return cfg.name;
  const n = cfg.name === cfg.name.toUpperCase() ? cfg.name : cfg.name.toLowerCase(); // keep "TV", "AC"
  return `${room.name} ${n}`;
}

export function findDevice(config: HomeConfig | null, id: string): DeviceRef | null {
  for (const [roomId, room] of Object.entries(config?.rooms ?? {})) {
    const cfg = room.devices?.[id];
    if (cfg) return { id, cfg, roomId, room, node: room.node, label: deviceLabel(cfg, room) };
  }
  return null;
}

export function allDevices(config: HomeConfig | null): DeviceRef[] {
  const out: DeviceRef[] = [];
  for (const [roomId, room] of sortedRooms(config, true)) {
    for (const [id, cfg] of Object.entries(room.devices ?? {})) {
      out.push({ id, cfg, roomId, room, node: room.node, label: deviceLabel(cfg, room) });
    }
  }
  return out;
}

/** Rooms in display order. Hidden rooms (the entrance) are left out unless asked for. */
export function sortedRooms(config: HomeConfig | null, includeHidden = false): [string, RoomConfig][] {
  return Object.entries(config?.rooms ?? {})
    .filter(([, r]) => includeHidden || !r.hidden)
    .sort(([, a], [, b]) => a.order - b.order);
}

export const hasClimate = (r: RoomConfig) => (r.sensors ?? []).includes("temp");

/** The device with a lock (the front door), whatever its id is. */
export const findLock = (config: HomeConfig | null) => allDevices(config).find((d) => isLock(d.cfg)) ?? null;

// ---------------------------------------------------------------- is the hardware there?

/** The nodes repeat their readings every 60 s, so a hub silent for this long is not running (or has no internet). */
export const HUB_SILENT_MS = 3 * 60_000;
export const hubSilent = (state: HomeState | null, now = Date.now()) => !!state && now - (state.updated_at ?? 0) > HUB_SILENT_MS;

/** "offline" = this phone has no connection · "silent" = the hub stopped reporting · "never" = no hub has reported yet */
export interface Hub {
  link: "loading" | "live" | "offline" | "silent" | "never";
  at?: number; // the hub's last report
}
/** Nothing on the screen is live, and nothing can be switched. */
export const hubDown = (hub: Hub) => hub.link === "silent" || hub.link === "never";
export function hubText(hub: Hub): string | null {
  if (hub.link === "offline") return "No connection. This may be out of date, and nothing can be switched until it is back.";
  if (hub.link === "silent") return `The hub stopped reporting · last update ${timeAgo(hub.at)}`;
  return hub.link === "never" ? "The hub has not reported yet. Turn it on and check its internet." : null;
}

/** "never" = in /config but it has not connected once (the door node until its parts arrive). */
export type NodeUi = "online" | "offline" | "never";
export function nodeUi(nodes: Record<string, NodeStatus> | null, id: string): NodeUi {
  if (!nodes) return "online"; // still loading: don't flash "offline"
  if (!nodes[id]) return "never";
  return nodes[id].online ? "online" : "offline";
}

// ---------------------------------------------------------------- presence and light (same rules as pi/house_state.py)

/**
 * How the hub knows someone is in the room:
 *  radar    a mmWave radar, sees you sitting still
 *  doorway  an FC-51 at the door, the hub counts who passes
 *  motion   an FC-51 in the room, occupied for a while after the last motion
 */
export function presenceKind(room: RoomConfig): "radar" | "doorway" | "motion" | null {
  if (!(room.sensors ?? []).includes("occ")) return null;
  const hw = (room.hardware ?? []).join(" ").toLowerCase();
  if (hw.includes("mmwave")) return "radar";
  return hw.includes("fc-51") && hw.includes("doorway") ? "doorway" : "motion";
}

/** One line under "Someone here" / "Empty". */
export function presenceText(room: RoomConfig, rs: RoomState | undefined, config: HomeConfig): string {
  const kind = presenceKind(room);
  if (!kind) return "This room has no presence sensor.";
  const since = rs?.occ_since ? minutesText(Date.now() - rs.occ_since) : null;
  if (kind === "radar")
    return rs?.occ
      ? rs.mmwave === 0 ? "Seen moving by the motion sensor" : "Seen by the radar · works even when you sit still"
      : `The radar sees nobody${since ? ` for ${since}` : ""}`;
  if (kind === "doorway")
    return rs?.occ
      ? `Came in through the door${since ? ` ${since} ago` : ""} · the hub counts who passes`
      : `Nobody inside${since ? ` for ${since}` : ""} · the hub counts who passes the door`;
  const hold = Math.round((room.pir_hold_s ?? config.thresholds.pir_hold_s ?? 300) / 60);
  return rs?.occ ? `Motion seen · stays occupied for ${hold} min after the last motion` : `No motion${since ? `, empty for ${since}` : ""}`;
}

/** Where a room without its own light sensor gets "dark" from; null when it has one or no device needs it
 *  (`needed` = a device that will need it is being added). */
export function lightNote(config: HomeConfig, roomId: string, needed = false): string | null {
  const room = config.rooms[roomId];
  if ((room?.sensors ?? []).includes("lux")) return null;
  if (!needed && !Object.values(room?.devices ?? {}).some((d) => d.rules?.on_when_dark)) return null;
  if (room.windowless) return "No window, so it always counts as dark.";
  const from = sortedRooms(config, true)
    .filter(([id, r]) => id !== roomId && (r.sensors ?? []).includes("lux"))
    .sort(([, a], [, b]) => Number(a.node !== room.node) - Number(b.node !== room.node))[0];
  return from ? `Light level comes from the ${from[1].name.toLowerCase()} sensor.` : null;
}

/** A photoresistor gives an estimate, a BH1750 a real measurement. */
export const luxIsEstimate = (room: RoomConfig) => (room.hardware ?? []).some((h) => /\bldr\b/i.test(h));

/** "kitchen_light", "kitchen_light_2", … */
export function slugId(base: string, taken: (id: string) => boolean): string {
  const clean = base.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "device";
  let id = clean;
  for (let n = 2; taken(id); n++) id = `${clean}_${n}`;
  return id;
}

// ---------------------------------------------------------------- colours (prototype values)

export const GROUP_COLOR: Record<EventGroup, string> = {
  manual: "#8FB8FF",
  ai: "#C9A7FF",
  rule: "#5FD3C4",
  door: "#FFB020",
  system: "#C5CAD1",
};
export const GROUP_BG: Record<EventGroup, string> = {
  manual: "#1A2436",
  ai: "#241C33",
  rule: "#13292A",
  door: "#2A2310",
  system: "#1F2227",
};
export const ALERT_COLOR: Record<Alert["level"], string> = {
  critical: "#FF5A52",
  warning: "#FFB020",
  info: "#8FB8FF",
  good: "#34C759",
};

export const C = {
  good: "#34C759",
  warn: "#FFB020",
  bad: "#FF5A52",
  accent: "#8FB8FF",
  muted: "#9BA1AA",
  dim: "#6E747D",
};

// ---------------------------------------------------------------- time words

/** The AI's plan is made every 15 minutes: an item whose time came since then is due "Now" (also across midnight). */
export function planItems(schedule: Record<string, AiDecision> | null | undefined) {
  const min = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
  const d = homeDate();
  const now = d.getHours() * 60 + d.getMinutes();
  return Object.values(schedule ?? {})
    .filter((p) => (p.action === "schedule_on" || p.action === "keep_on") && p.title && p.time)
    .map((p) => ({ ...p, left: ((min(p.time!) - now + 720 + 1440) % 1440) - 720 }))
    .sort((a, b) => a.left - b.left)
    .map((p) => ({ ...p, time: p.left <= 0 ? "Now" : p.time }));
}

export function greeting(d = new Date()): string {
  const h = homeDate(d).getHours();
  return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function dateLine(d = new Date()): string {
  return d.toLocaleDateString("en-GB", { timeZone: HOME_TZ, weekday: "long", day: "numeric", month: "long" });
}

export function isToday(ms: number): boolean {
  return dayKey(new Date(ms)) === dayKey();
}

export function minutesText(ms: number): string {
  const m = Math.max(0, Math.round(ms / 60_000));
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return `${h} h ${m % 60} m`;
}

// ---------------------------------------------------------------- AI words

/** Feature groups from the model's explanations -> words for people. */
export const DRIVER_LABEL: Record<string, string> = {
  time: "Time of day",
  habit: "Your habit",
  presence: "Someone there",
  temperature: "Temperature",
  light: "Daylight",
  humidity: "Humidity",
  "other devices": "Other devices",
  other: "Other",
};

/** Top drivers as [label, percent], biggest first. */
export function topDrivers(importance?: Record<string, number>, n = 3): [string, number][] {
  return Object.entries(importance ?? {})
    .sort(([, a], [, b]) => b - a)
    .slice(0, n)
    .map(([k, v]) => [DRIVER_LABEL[k] ?? k, Math.round(v * 100)]);
}

export function aiStatusText(status?: string, days?: number): { text: string; color: string } {
  if (status === "ready") return { text: "Ready", color: C.good };
  if (status === "relearning") return { text: "Relearning", color: C.warn };
  return { text: `Learning · ${days ?? 0} of 21 days`, color: C.muted };
}

/** The trust ladder (ai/trust.py): what the AI may do without asking, and what moves it up. */
export const TRUST_LEVEL = [
  { label: "Asks first", color: C.muted, next: (yes: number) => `${yes} of 3 yes answers in a row` },
  { label: "Does it and tells you", color: "#C9A7FF", next: (_: number, ok: number) => `${ok} of 5 times without an undo` },
  { label: "Does it by itself", color: C.good, next: () => "Undo it once and it tells you again" },
];

export const WASTE_CAUSE: Record<string, { label: string; hint: string; color: string }> = {
  forgotten: { label: "Left on in an empty room", hint: "Nothing was going to switch it off", color: C.bad },
  rule_delay: { label: "Waiting for auto-off", hint: "The minutes before an empty room switches it off", color: C.warn },
  ai: { label: "AI guessed wrong", hint: "Switched on for you, but nobody came", color: "#8FB8FF" },
  standby: { label: "Standby", hint: "Drawing power while off", color: C.muted },
};

export const pct = (x?: number | null) => (x === undefined || x === null ? "—" : `${Math.round(x * 100)}%`);

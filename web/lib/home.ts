"use client";

// The ONLY file that knows Firebase paths. Screens import hooks from here, never `firebase/database`.
// When the data source changes (simulator → Pi → real ESP32) nothing in this file changes.

import {
  increment,
  limitToLast,
  onValue,
  orderByChild,
  query,
  ref,
  serverTimestamp,
  set,
  update,
  type Query,
} from "firebase/database";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fbAuth, fbDb } from "./firebase";
import type {
  AccessEntry,
  AiDecision,
  AiInsights,
  CameraLive,
  DoorPhoto,
  Alert,
  Command,
  DeviceConfig,
  EnergyDay,
  EnergyWasteDay,
  HomeConfig,
  HomeEvent,
  HomeState,
  BoardType,
  NodeConfig,
  NodeStatus,
  RoomConfig,
  SceneValue,
  Suggestion,
  Summary,
  Thresholds,
} from "./contract";
import { hubDown, hubSilent, type Hub } from "./view";

const OFFLINE_AFTER_MS = 4_000;

export const PATHS = {
  config: "config",
  homeState: "home_state",
  nodes: "nodes",
  command: (device: string) => `commands/${device}`,
  events: "events",
  summaries: (room: string, day: string) => `summaries/${room}/${day}`,
  energyDaily: "energy_daily",
  energyWaste: "energy_waste",
  aiSchedule: "ai_schedule",
  aiInsights: "ai_insights",
  aiPause: (device: string) => `ai_pause/${device}`,
  suggestions: "suggestions",
  suggestion: (id: string) => `suggestions/${id}`,
  accessLog: "access_log",
  alerts: "alerts",
  alertAck: (id: string) => `alerts/${id}/ack`,
  doorPhoto: (id: string) => `door_photos/${id}`,
  cameraLive: (uid: string) => `camera_live/${uid}`,
} as const;

// ---------------------------------------------------------------- generic subscription

export interface Live<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

function useQuery<T>(make: (() => Query) | null, deps: unknown[]): Live<T> {
  const [state, setState] = useState<Live<T>>({ data: null, loading: true, error: null });
  useEffect(() => {
    if (!make) return;
    return onValue(
      make(),
      (snap) => setState({ data: snap.val() as T | null, loading: false, error: null }),
      (err) => setState({ data: null, loading: false, error: err.message }),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

export function useValue<T>(path: string | null): Live<T> {
  return useQuery<T>(path ? () => ref(fbDb(), path) : null, [path]);
}

/** Firebase object of push-keys → newest-first array with `id`. */
function toList<T extends { at: number }>(obj: Record<string, T> | null): (T & { id: string })[] {
  if (!obj) return [];
  return Object.entries(obj)
    .map(([id, v]) => ({ ...v, id }))
    .sort((a, b) => b.at - a.at);
}

function useLatest<T extends { at: number }>(path: string, limit: number) {
  const live = useQuery<Record<string, T>>(
    () => query(ref(fbDb(), path), orderByChild("at"), limitToLast(limit)),
    [path, limit],
  );
  return { ...live, list: toList(live.data) };
}

// ---------------------------------------------------------------- typed hooks

export const useConfig = () => useValue<HomeConfig>(PATHS.config);
export const useHomeState = () => useValue<HomeState>(PATHS.homeState);
let wasOffline = false; // so the next page doesn't start from "live" again

/** Is the hub there? Compared with Firebase's clock, so a phone with a wrong clock still gets it right. */
export function useHub(): Hub {
  const { data: state, loading } = useHomeState();
  const connected = useConnected();
  const { data: offset } = useValue<number>(".info/serverTimeOffset");
  const [offline, setOffline] = useState(wasOffline);
  const [, tick] = useState(0);
  useEffect(() => {
    const now = (v: boolean) => setOffline((wasOffline = v));
    if (connected) return now(false);
    const t = setTimeout(() => now(true), OFFLINE_AFTER_MS); // opening the app takes a moment
    return () => clearTimeout(t);
  }, [connected]);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 15_000);
    return () => clearInterval(t);
  }, []);
  const at = state?.updated_at;
  if (offline) return { link: "offline", at };
  if (loading) return { link: "loading" };
  if (!at) return { link: "never" };
  return { link: hubSilent(state, Date.now() + (offset ?? 0)) ? "silent" : "live", at };
}

/** While the hub is silent nobody updates /nodes: a board it left "online" is not known to be online. */
export function useNodes(): Live<Record<string, NodeStatus>> {
  const live = useValue<Record<string, NodeStatus>>(PATHS.nodes);
  const down = hubDown(useHub());
  const data = useMemo(() => {
    if (live.loading || live.error) return null;
    const nodes = live.data ?? {}; // no board has ever connected
    return down ? Object.fromEntries(Object.entries(nodes).map(([id, n]) => [id, { ...n, online: false }])) : nodes;
  }, [live, down]);
  return { ...live, data };
}
export const useEnergyDaily = () => useValue<Record<string, EnergyDay>>(PATHS.energyDaily);
/** Wasted Wh per device and cause for one day ("YYYY-MM-DD"). */
export const useEnergyWaste = (day: string) => useValue<EnergyWasteDay>(`${PATHS.energyWaste}/${day}`);
export const useAiSchedule = () => useValue<Record<string, AiDecision>>(PATHS.aiSchedule);
export const useAiInsights = () => useValue<AiInsights>(PATHS.aiInsights);
/** One room's per-minute summaries for one day ("YYYY-MM-DD"), keyed "HH:MM". */
export const useSummaries = (room: string | null, day: string) =>
  useValue<Record<string, Summary>>(room ? PATHS.summaries(room, day) : null);
/** ms timestamp until which automation (AI + rules) leaves this device alone; null = not paused. */
export const useAiPause = (device: string) => useValue<number>(PATHS.aiPause(device));

export const useEvents = (limit = 100) => useLatest<HomeEvent>(PATHS.events, limit);
export const useAccessLog = (limit = 30) => useLatest<AccessEntry>(PATHS.accessLog, limit);
export const useAlerts = (limit = 30) => useLatest<Alert>(PATHS.alerts, limit);

export const useDoorPhoto = (id: string) => useValue<DoorPhoto>(PATHS.doorPhoto(id));
export const useCameraLive = () => useValue<CameraLive>(PATHS.cameraLive(uid()));

export function useSuggestions() {
  const live = useValue<Record<string, Suggestion>>(PATHS.suggestions);
  return { ...live, list: toList(live.data) };
}

/** true while the browser is connected to Firebase. */
export function useConnected(): boolean {
  const { data } = useValue<boolean>(".info/connected");
  return data === true;
}

// ---------------------------------------------------------------- writes

const uid = () => fbAuth().currentUser?.uid ?? "unknown";

export interface CommandOpts {
  level?: number;
  mode?: string;
}

/** Without a connection Firebase keeps a write and sends it later: a light, or the door, would switch minutes after the tap. */
async function mustBeConnected() {
  const ok = await new Promise<boolean>((done) => onValue(ref(fbDb(), ".info/connected"), (s) => done(s.val() === true), { onlyOnce: true }));
  if (!ok) throw new Error("No connection");
}

export async function sendCommand(
  device: string,
  v: 0 | 1,
  opts: CommandOpts = {},
  extra?: Pick<Command, "scene" | "via" | "confidence">,
) {
  await mustBeConnected();
  const cmd: Command = { v, by: uid(), at: serverTimestamp(), status: "pending" };
  if (opts.level !== undefined) cmd.level = opts.level; // Firebase rejects `undefined`
  if (opts.mode !== undefined) cmd.mode = opts.mode;
  if (extra?.scene) cmd.scene = extra.scene;
  if (extra?.via) cmd.via = extra.via;
  if (extra?.confidence !== undefined) cmd.confidence = extra.confidence;
  await set(ref(fbDb(), PATHS.command(device)), cmd);
}

export async function applyScene(sceneId: string, setMap: Record<string, SceneValue> = {}) { // Firebase drops an empty `set`
  await Promise.all(
    Object.entries(setMap).map(([device, val]) =>
      typeof val === "number"
        ? sendCommand(device, val as 0 | 1, {}, { scene: sceneId })
        : sendCommand(device, val.v as 0 | 1, { level: val.level, mode: val.mode }, { scene: sceneId }),
    ),
  );
}

/** The tapped scene is shown at once as `waiting`; it counts as on only when the hub reports it. The last tap wins. */
export function useScene(current: string | undefined, onFail: () => void) {
  const [waiting, setWaiting] = useState<string | null>(null);
  const failCb = useRef(onFail);
  failCb.current = onFail;
  useEffect(() => {
    if (!waiting) return;
    if (waiting === current) return setWaiting(null);
    const t = setTimeout(() => {
      setWaiting(null);
      failCb.current();
    }, TIMEOUT_MS);
    return () => clearTimeout(t);
  }, [waiting, current]);
  const apply = async (id: string, setMap?: Record<string, SceneValue>) => {
    setWaiting(id);
    try {
      await applyScene(id, setMap);
    } catch {
      setWaiting((w) => (w === id ? null : w));
      failCb.current();
    }
  };
  return { waiting, apply };
}

/** Returns false when the suggestion was already withdrawn by the hub (expired or the room changed). Throws without a connection. */
export async function answerSuggestion(id: string, s: Suggestion, accept: boolean): Promise<boolean> {
  await mustBeConnected();
  try {
    await update(ref(fbDb(), PATHS.suggestion(id)), { response: accept ? "accept" : "dismiss" });
  } catch {
    return false; // the rules only allow answering a suggestion that still exists
  }
  if (accept) {
    await sendCommand(s.device, s.action === "on" ? 1 : 0, {}, {
      via: "suggestion",
      confidence: s.confidence,
    });
  }
  return true;
}

/** minutes = null resumes automation now. */
export async function setAiPause(device: string, minutes: number | null) {
  await set(ref(fbDb(), PATHS.aiPause(device)), minutes ? Date.now() + minutes * 60_000 : null);
}

/** The hub answers in `reply` with the same `ask`. */
export async function askForCamera(ask: string) {
  await mustBeConnected();
  await update(ref(fbDb(), PATHS.cameraLive(uid())), { ask, asked_at: serverTimestamp() });
}

export async function ackAlert(id: string) {
  await set(ref(fbDb(), PATHS.alertAck(id)), true);
}

/** Every config change bumps `version`; nodes confirm it in /nodes/{node}/config_version. */
export async function saveConfig(config: HomeConfig): Promise<number> {
  const version = config.version + 1;
  await set(ref(fbDb(), PATHS.config), { ...config, version });
  return version;
}

/** Multi-path update so quick taps on a stepper never overwrite each other. */
export async function setThreshold(key: keyof Thresholds, value: number) {
  await update(ref(fbDb(), PATHS.config), { [`thresholds/${key}`]: value, version: increment(1) });
}

export async function addDevice(config: HomeConfig, room: string, id: string, device: DeviceConfig) {
  const r = config.rooms[room];
  return saveConfig({
    ...config,
    rooms: { ...config.rooms, [room]: { ...r, devices: { ...(r.devices ?? {}), [id]: device } } },
  });
}

/** `board` = the room comes with a new ESP32, registered under the room's node name. */
export async function addRoom(config: HomeConfig, id: string, room: RoomConfig, board?: NodeConfig) {
  return saveConfig({
    ...config,
    nodes: board ? { ...config.nodes, [room.node]: board } : config.nodes,
    rooms: { ...config.rooms, [id]: room },
  });
}

export async function updateRoom(config: HomeConfig, id: string, room: RoomConfig) {
  return saveConfig({ ...config, rooms: { ...config.rooms, [id]: room } });
}

/** Scenes must not keep sending commands to devices that are gone. */
function withoutDevices(scenes: HomeConfig["scenes"], gone: string[]): HomeConfig["scenes"] {
  return scenes && Object.fromEntries(Object.entries(scenes).map(([id, s]) =>
    [id, { ...s, set: Object.fromEntries(Object.entries(s.set ?? {}).filter(([d]) => !gone.includes(d))) }]));
}

const withScenes = (config: HomeConfig, gone: string[]) => (config.scenes ? { scenes: withoutDevices(config.scenes, gone) } : {});

/** The board that goes with a room: this is its last room, and it doesn't carry the main meter. */
export function boardGoesWith(config: HomeConfig, id: string): string | null {
  const node = config.rooms[id]?.node;
  if (!node || !config.nodes[node] || config.nodes[node].i2c?.includes("0x44")) return null;
  return Object.entries(config.rooms).some(([rid, r]) => rid !== id && r.node === node) ? null : node;
}

export async function removeRoom(config: HomeConfig, id: string) {
  const rooms: HomeConfig["rooms"] = {};
  for (const [rid, r] of Object.entries(config.rooms)) {
    if (rid === id) continue;
    const { confirm_with, ...rest } = r;
    rooms[rid] = confirm_with && confirm_with !== id ? r : rest; // no other room may wait for this one's radar
  }
  const board = boardGoesWith(config, id);
  const nodes = Object.fromEntries(Object.entries(config.nodes).filter(([n]) => n !== board));
  return saveConfig({ ...config, ...withScenes(config, Object.keys(config.rooms[id]?.devices ?? {})), nodes, rooms });
}

export async function setBoard(config: HomeConfig, id: string, board: BoardType) {
  return saveConfig({ ...config, nodes: { ...config.nodes, [id]: { ...config.nodes[id], board } } });
}

/** Only for a board without rooms. */
export async function removeNode(config: HomeConfig, id: string) {
  const { [id]: _gone, ...nodes } = config.nodes;
  return saveConfig({ ...config, nodes });
}

export async function updateDevice(config: HomeConfig, room: string, id: string, device: DeviceConfig) {
  return addDevice(config, room, id, device);
}

export async function removeDevice(config: HomeConfig, room: string, id: string) {
  const r = config.rooms[room];
  const devices = { ...(r.devices ?? {}) };
  delete devices[id];
  return saveConfig({ ...config, ...withScenes(config, [id]), rooms: { ...config.rooms, [room]: { ...r, devices } } });
}

// ---------------------------------------------------------------- command lifecycle for one control

export type CmdUi = "idle" | "pending" | "done" | "failed" | "timeout";
const TIMEOUT_MS = 10_000;
const STATE_AFTER_MS = 4_000; // the hub writes states every 2 s

export function useDeviceCommand(device: string, onFail?: (why: CmdUi, error?: string) => void) {
  const [ui, setUi] = useState<CmdUi>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const waiting = useRef(false);
  const failCb = useRef(onFail);
  failCb.current = onFail;
  const { data } = useValue<Command>(PATHS.command(device));
  const { data: stateAt } = useValue<number>(`${PATHS.homeState}/devices/${device}/at`);
  const before = useRef<number | null>(null);
  const latestAt = useRef(stateAt);
  latestAt.current = stateAt;

  // "done" can arrive a moment before the new state: stay pending until it is there, else the old state flashes
  useEffect(() => {
    if (ui !== "done") return;
    const t = setTimeout(() => setUi("idle"), stateAt !== before.current ? 0 : STATE_AFTER_MS);
    return () => clearTimeout(t);
  }, [ui, stateAt]);

  useEffect(() => {
    if (!waiting.current || !data) return;
    if (data.status === "done" || data.status === "failed") {
      waiting.current = false;
      if (timer.current) clearTimeout(timer.current);
      setUi(data.status);
      if (data.status === "done") return;
      failCb.current?.("failed", data.error);
      const t = setTimeout(() => setUi("idle"), 2500);
      return () => clearTimeout(t);
    }
  }, [data]);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  const send = useCallback(
    async (v: 0 | 1, opts: CommandOpts = {}) => {
      waiting.current = true;
      before.current = latestAt.current;
      setUi("pending");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        if (waiting.current) {
          waiting.current = false;
          setUi("timeout");
          failCb.current?.("timeout");
          setTimeout(() => setUi("idle"), 2500);
        }
      }, TIMEOUT_MS);
      try {
        await sendCommand(device, v, opts).catch(async () => {
          // right after a password check the database may still hold the old sign-in for a moment
          await new Promise((r) => setTimeout(r, 1000));
          await sendCommand(device, v, opts);
        });
      } catch {
        waiting.current = false;
        setUi("failed");
        failCb.current?.("failed");
      }
    },
    [device],
  );

  return { ui, busy: ui === "pending" || ui === "done", error: data?.error, send };
}

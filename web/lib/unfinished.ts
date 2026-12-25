// What was started in Settings and not finished: kept in this browser only, so nothing half-done goes to Firebase.

import type { Answers } from "./templates";

export type SetupStep = "hub" | "program" | "connect" | "check";
interface Unfinished {
  rooms: Record<string, { flow: SetupStep[]; at: SetupStep }>;
  devices: Record<string, { room: string; tpl: string; picked: Answers }>;
}
const KEY = "smart-home.unfinished";

export function unfinished(): Unfinished {
  try {
    return { rooms: {}, devices: {}, ...JSON.parse(localStorage.getItem(KEY) ?? "{}") };
  } catch {
    return { rooms: {}, devices: {} }; // no storage (private mode): only "continue later" is lost
  }
}

export function setUnfinished<K extends keyof Unfinished>(kind: K, id: string, value: Unfinished[K][string] | null) {
  const all = unfinished();
  if (value) (all[kind] as Record<string, unknown>)[id] = value;
  else delete all[kind][id];
  try {
    localStorage.setItem(KEY, JSON.stringify(all));
  } catch { /* see above */ }
}

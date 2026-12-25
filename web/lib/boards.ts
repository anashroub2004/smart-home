// The two ESP32 boards the room program runs on, pin by pin as they look: antenna on top, USB at the bottom.
// 38 pins: ESP32-DevKitC V4 (Espressif's own table). 30 pins: DevKit V1, as in firmware/wiring/draw.py.
// Same chip, same GPIO numbers; only the places differ. The number printed on the real board always wins.

import type { BoardType, HomeConfig } from "./contract";
import { sensorsOf, sensorWiring } from "./sensors";
import { sortedRooms } from "./view";

/** [what is printed, its GPIO] */
export type Pad = [label: string, gpio?: number];
export interface Board { name: string; perSide: number; left: Pad[]; right: Pad[] }

export const BOARDS: Record<BoardType, Board> = {
  "esp32-30": {
    name: "30 pins", perSide: 15,
    left: [["EN"], ["VP", 36], ["VN", 39], ["D34", 34], ["D35", 35], ["D32", 32], ["D33", 33], ["D25", 25], ["D26", 26], ["D27", 27], ["D14", 14], ["D12", 12], ["D13", 13], ["GND"], ["VIN"]],
    right: [["D23", 23], ["D22", 22], ["TX0", 1], ["RX0", 3], ["D21", 21], ["D19", 19], ["D18", 18], ["D5", 5], ["TX2", 17], ["RX2", 16], ["D4", 4], ["D2", 2], ["D15", 15], ["GND"], ["3V3"]],
  },
  "esp32-38": {
    name: "38 pins", perSide: 19,
    left: [["3V3"], ["EN"], ["VP", 36], ["VN", 39], ["34", 34], ["35", 35], ["32", 32], ["33", 33], ["25", 25], ["26", 26], ["27", 27], ["14", 14], ["12", 12], ["GND"], ["13", 13], ["D2", 9], ["D3", 10], ["CMD", 11], ["5V"]],
    right: [["GND"], ["23", 23], ["22", 22], ["TX", 1], ["RX", 3], ["21", 21], ["GND"], ["19", 19], ["18", 18], ["5", 5], ["17", 17], ["16", 16], ["4", 4], ["0", 0], ["2", 2], ["15", 15], ["D1", 8], ["D0", 7], ["CLK", 6]],
  },
};
export const BOARD_TYPES = Object.keys(BOARDS) as BoardType[];

/** The board of a node. A new board is asked about once, in Add room; the ones from before that are all 30 pins. */
export const boardOf = (config: HomeConfig, node: string): BoardType => {
  const b = config.nodes[node]?.board;
  return b && BOARDS[b] ? b : "esp32-30";
};

/** "Left side, 5th from the top · printed D35" */
export function whereIs(type: BoardType, gpio: number): string {
  const b = BOARDS[type];
  for (const [side, pads] of [["Left", b.left], ["Right", b.right]] as const) {
    const i = pads.findIndex((p) => p[1] === gpio);
    if (i < 0) continue;
    const n = i + 1;
    const th = n > 3 && n < 21 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th";
    return `${side} side, ${n}${th} from the top · printed ${pads[i][0]}`;
  }
  return "";
}

/** Pins a device or a wall switch can use on a room board, in the order they are given out. */
export const DEVICE_PINS = [4, 5, 13, 14, 18, 19, 23, 25, 26, 27, 32, 33];

const WHY_NOT: Record<number, string> = {
  0: "The board needs it to start", 2: "The board needs it to start", 12: "The board needs it to start", 15: "The board needs it to start",
  34: "Input only, for a sensor", 35: "Input only, for a sensor",
  1: "Used by USB", 3: "Used by USB", 36: "Input only, not used by this system", 39: "Input only, not used by this system",
  6: "The board's own memory", 7: "The board's own memory", 8: "The board's own memory", 9: "The board's own memory", 10: "The board's own memory", 11: "The board's own memory",
};

export type PinState = "free" | "used" | "kept" | "no";
export interface PinUse { state: PinState; who: string }

/** What every GPIO of a node does, from /config. A wire nobody told the app about can't be seen here. */
export function pinUses(config: HomeConfig, node: string): Record<number, PinUse> {
  const who: Record<number, string[]> = {};
  const add = (pin: number | undefined, name: string) => { if (pin !== undefined) (who[pin] ??= []).push(name); };
  const cfg = config.nodes[node];
  if (cfg?.i2c?.includes("0x44")) { add(21, "Main meter"); add(22, "Main meter"); }
  for (const [, r] of sortedRooms(config, true)) {
    if (r.node !== node) continue;
    for (const part of sensorWiring(sensorsOf(r).map((s) => s.id)).parts)
      for (const w of part.left) {
        const m = w.from.match(/^GPIO (\d+)$/);
        if (m) add(Number(m[1]), `${r.name}: ${part.name}`);
      }
    for (const d of Object.values(r.devices ?? {})) {
      add(d.hw.pin, `${r.name}: ${d.name}`);
      add(d.hw.button, `${r.name}: wall switch of ${d.name}`);
      if (d.hw.ina) { add(21, `${r.name}: power sensor of ${d.name}`); add(22, `${r.name}: power sensor of ${d.name}`); }
    }
  }
  const kept = new Set(cfg?.reserved_pins ?? []);
  const uses: Record<number, PinUse> = {};
  for (let p = 0; p < 40; p++)
    uses[p] = who[p] ? { state: "used", who: who[p].join(" · ") }
      : kept.has(p) ? { state: "kept", who: "Kept for a sensor" }
      : DEVICE_PINS.includes(p) ? { state: "free", who: "Free for a device or a wall switch" }
      : { state: "no", who: WHY_NOT[p] ?? "Not used by this system" };
  return uses;
}

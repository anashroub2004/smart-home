// How a new device is wired: the parts, their terminals and one instruction per wire.
// Matches firmware/WIRING.md. components/WiringDiagram.tsx draws it.

import { kindOf, type Answers, type DeviceTemplate, type DriveKind, type Wires } from "./templates";

const K = { sig: "#F5A524", v5: "#FF5A52", gnd: "#B08968", v3: "#C9A7FF", sda: "#4C8DFF", scl: "#34C759", sw: "#5FD3C4" };

/** A wire from the node or a power rail (left) to a terminal of a part. */
export interface LeftWire { terminal: string; from: string; color: string; step: number }
export interface Part { name: string; left: LeftWire[]; right: string[] }
/** A wire between the right sides of two parts. */
export interface Link { from: [part: number, row: number]; to: [part: number, row: number]; color: string; step: number }
export interface Wiring { parts: Part[]; links: Link[]; steps: { color: string; text: string }[] }

type T = [terminal: string, from: string, color: string, text: string];

/** INA226 address pads (A1, A0). 0x44 is kept for the main meter. */
export const INA_PADS: Record<string, string> = {
  "0x40": "leave A0 and A1 open",
  "0x41": "join A0 to VCC",
  "0x42": "join A0 to SDA",
  "0x43": "join A0 to SCL",
  "0x45": "join A0 and A1 to VCC",
};

export function wiringFor(t: DeviceTemplate, a: Answers, w: Wires): Wiring {
  const parts: Part[] = [], links: Link[] = [], steps: Wiring["steps"] = [];
  const pin = `GPIO ${w.pin ?? "?"}`;
  const kind = kindOf(a);
  const push = (color: string, text: string) => steps.push({ color, text }) - 1;
  const part = (name: string, left: T[], right: string[] = []) =>
    parts.push({ name, right, left: left.map(([terminal, from, color, text]) => ({ terminal, from, color, step: push(color, text) })) }) - 1;
  const link = (from: Link["from"], to: Link["to"], text: string) => links.push({ from, to, color: K.v5, step: push(K.v5, text) });

  const meter = w.ina
    ? part(`INA226 power sensor (${w.ina})`, [
        ["IN+", "5V rail", K.v5, "5V rail to IN+"],
        ["VCC", "3V3", K.v3, "3V3 to VCC"],
        ["GND", "GND", K.gnd, "GND to GND"],
        ["SDA", "GPIO 21", K.sda, "GPIO 21 to SDA"],
        ["SCL", "GPIO 22", K.scl, "GPIO 22 to SCL"],
      ], ["IN−"])
    : null;
  /** 5V for a part: through the power sensor, or straight from the rail */
  const feed = (name: string, left: T[], plus: string, plusText: string, right: string[] = []) => {
    if (meter === null) return part(name, [...left, [plus, "5V rail", K.v5, `5V rail to ${plusText}`]], ["", ...right]);
    const p = part(name, left, [plus, ...right]);
    link([meter, 0], [p, 0], `IN− on the power sensor to ${plusText}, and VBUS to IN−`);
    return p;
  };

  if (kind === "led" || kind === "dim") {
    part("LED + 220 Ω resistor", [
      ["Resistor, then long leg", pin, K.sig, `${pin} to the resistor, the resistor to the LED's long leg`],
      ["Short leg", "GND", K.gnd, "GND to the LED's short leg"],
    ]);
  } else if (kind === "servo") {
    feed(`${t.label} servo`, [
      ["Orange wire", pin, K.sig, `${pin} to the orange wire (signal)`],
      ["Brown wire", "GND", K.gnd, "GND to the brown wire"],
    ], "Red wire", "the red wire");
  } else if (kind === "mosfet") {
    const m = feed("MOSFET module", [
      ["Signal", pin, K.sig, `${pin} to the signal input`],
      ["V−", "GND", K.gnd, "GND to V−"],
    ], "V+", "V+", ["OUT"]);
    const d = part(t.id === "custom" ? "Your device" : `${t.label} motor`, [], ["Two wires"]);
    link([m, 1], [d, 0], "OUT+ and OUT− on the module to the device's two wires");
  } else if (kind === "relay") {
    const own = t.id === "light"; // a lamp keeps its own supply, the relay only cuts its + wire
    const coil: T[] = [
      ["IN", pin, K.sig, `${pin} to IN`],
      ["VCC", "5V rail", K.v5, "5V rail to VCC"],
      ["GND", "GND", K.gnd, "GND to GND"],
    ];
    const r = own
      ? part("Relay module", [...coil, ["COM", "Supply +", K.v5, "The lamp supply's + to COM"]], ["", "NO"])
      : feed("Relay module", coil, "COM", "COM on the relay", ["NO"]);
    const d = part(t.id === "custom" ? "Your device" : t.label, [
      ["− wire", own ? "Supply −" : "GND", K.gnd, `${own ? "The lamp supply's −" : "GND"} to the device's − wire`],
    ], ["+ wire"]);
    link([r, 1], [d, 0], "NO on the relay to the device's + wire");
  } else {
    feed(t.id === "custom" ? "Your device" : t.label, [["− wire", "GND", K.gnd, "GND to its − wire"]], "+ wire", "its + wire");
  }

  if (w.button !== undefined) {
    part("Wall switch", [
      ["One side", `GPIO ${w.button}`, K.sw, `GPIO ${w.button} to one side of the switch`],
      ["Other side", "GND", K.gnd, "GND to the other side"],
    ]);
  }
  return { parts, links, steps };
}

/** Parts that only have wires from the board, e.g. the sensors of a room. */
export function rowsWiring(list: [name: string, wires: [terminal: string, from: string][]][]): Wiring {
  const color: Record<string, string> = { "3V3": K.v3, "5V rail": K.v5, GND: K.gnd, "GPIO 21": K.sda, "GPIO 22": K.scl };
  const steps: Wiring["steps"] = [];
  const parts = list.map(([name, wires]) => ({
    name,
    right: [],
    left: wires.map(([terminal, from]) => {
      const c = color[from] ?? K.sig;
      return { terminal, from, color: c, step: steps.push({ color: c, text: `${from} to ${terminal} on the ${name}` }) - 1 };
    }),
  }));
  return { parts, links: [], steps };
}

/** What to look at when it doesn't react. */
export function checksFor(kind: DriveKind, w: Wires): string[] {
  const pin = `The signal wire is in GPIO ${w.pin}, not in the hole beside it`;
  const LED = ["The LED is the right way round: long leg to the resistor", "The resistor and the LED leg are in the same row", pin];
  const map: Record<DriveKind, string[]> = {
    led: LED,
    dim: LED,
    servo: ["The red wire gets 5V from the rail, not from the ESP32", pin, "The supply, the ESP32 and the servo share GND"],
    relay: [
      "Does the relay's small light turn on? If it does, check COM and NO",
      "On when it should be off? The node needs a relay that switches on a high signal (H on its jumper)",
      pin,
    ],
    mosfet: [pin, "V+ gets 5V, and V− goes to GND", "The module and the ESP32 share GND"],
    monitor: ["The device itself is switched on", "The current goes in at IN+ and out at IN−", "VBUS is joined to IN−"],
  };
  return map[kind];
}

export const switchChecks = (w: Wires) => [
  `One side of the switch goes to GPIO ${w.button}`,
  "The other side goes to GND, not to 5V",
  "The two wires are not in holes that are already joined",
];

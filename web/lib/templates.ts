// Device templates for "Add device". A template says which questions to ask, what the home can do with the device
// and how it is wired (lib/wiring.ts draws it). Adding a new template here needs no other code change;
// anything without one goes through "Something else".

import type { DeviceConfig, DeviceHw, DeviceIconName, DeviceRules, RoomConfig, Thresholds } from "./contract";

/** How the node drives the device. "monitor" = not driven, only measured. */
export type DriveKind = "led" | "dim" | "relay" | "servo" | "mosfet" | "monitor";
export type Answers = Record<string, string>;

export interface Question {
  id: string;
  q: string;
  sub?: string;
  options: [value: string, label: string, sub: string][];
  def: string;
  when?: (a: Answers) => boolean;
}

export interface DeviceTemplate {
  id: string;
  label: string;
  icon: DeviceIconName;
  watts: number;
  ask: Question[];
  /** answers that are not asked: this device has only one way */
  fixed?: Answers;
  /** steps used when it is driven by a servo or a MOSFET, or dimmed */
  level?: { steps: number[]; labels: string[] };
  status?: boolean;
  /** what the home may do by itself; the value = switched on by default */
  can?: { dark?: boolean; temp?: boolean; empty?: boolean; ai?: boolean };
  aiText?: string;
  /** a fact shown with the suggestions */
  note?: string;
  /** shown only after "More devices" */
  more?: boolean;
  /** can't be added yet, and why */
  soon?: string;
}

const SPEED = { steps: [40, 70, 100], labels: ["Low", "Medium", "High"] };
const DIM = { steps: [30, 60, 100], labels: ["Dim", "Medium", "Bright"] };

const SWITCH: Question = {
  id: "sw", q: "Will it have a wall switch?", def: "no",
  options: [["yes", "Yes", "Works even without internet"], ["no", "No", "Only from the app"]],
};
const measure = (sub: string): Question => ({
  id: "ina", q: "Do you want its power measured?", sub, def: "yes",
  options: [["yes", "Yes, measure it", "Needs one INA226 sensor"], ["no", "No, estimate it", "Nothing extra to connect"]],
});
const WATCH: Answers = { kind: "monitor", ina: "yes" };
const NEVER = "It never starts by itself. Only you can start it.";

export const TEMPLATES: DeviceTemplate[] = [
  {
    id: "light", label: "Light", icon: "light", watts: 0.06, level: DIM,
    ask: [
      {
        id: "kind", q: "What kind of light is it?", def: "led",
        options: [
          ["led", "Small LED", "Like the lights in the model"],
          ["dim", "Small LED, dimmable", "Dim, medium or bright"],
          ["relay", "Lamp with its own supply", "Switched by a relay"],
        ],
      },
      SWITCH,
    ],
    can: { dark: true, empty: true, ai: true },
  },
  {
    id: "fan", label: "Fan", icon: "fan", watts: 1, level: SPEED,
    ask: [
      {
        id: "kind", q: "What turns it?", def: "servo",
        options: [["servo", "Turning servo", "FS90R, like the other fans"], ["mosfet", "DC motor", "Through a MOSFET module"]],
      },
      SWITCH,
      measure("Lets the home notice when the fan gets weak or blocked."),
    ],
    can: { temp: true, empty: true, ai: true }, aiText: "Cools the room before you usually need it",
  },
  {
    id: "washer", label: "Washer", icon: "washer", watts: 1.2, status: true, fixed: { kind: "servo" },
    ask: [measure("Shows how much each wash uses.")], note: NEVER,
  },
  {
    id: "heater", label: "Water heater", icon: "heater", watts: 5, fixed: { kind: "relay" },
    ask: [SWITCH, measure("Heaters use the most energy, so measuring is worth it.")],
    can: { empty: false, ai: true }, aiText: "Warms up before your usual time",
  },
  {
    id: "pump", label: "Water pump", icon: "pump", watts: 3, fixed: { kind: "relay" },
    ask: [SWITCH, measure("Shows if the pump runs dry or gets stuck.")], note: NEVER,
  },
  {
    id: "tv", label: "TV", icon: "tv", watts: 3, fixed: WATCH, ask: [],
    note: "When it is on, the AI takes it as a sign that someone is in the room.",
  },
  {
    id: "fridge", label: "Fridge", icon: "fridge", watts: 2, fixed: { ...WATCH, always: "yes" }, ask: [],
    note: "It should always run, so its energy is never counted as wasted.",
  },
  {
    id: "ac", label: "Air conditioner", icon: "ac", watts: 900, ask: [],
    soon: "It needs an infrared remote, and the room nodes can't send that yet.",
  },
  {
    id: "hood", label: "Kitchen hood", icon: "hood", watts: 2, more: true, fixed: { kind: "relay" },
    ask: [SWITCH, measure("Shows when it was left running.")],
    can: { empty: true, ai: true }, aiText: "Starts when you usually cook",
  },
  {
    id: "vent", label: "Exhaust fan", icon: "vent", watts: 1.5, more: true, fixed: { kind: "relay" },
    ask: [SWITCH, measure("Shows when it was left running.")],
    can: { empty: true, ai: true }, aiText: "Starts when you usually need it",
  },
  {
    id: "kettle", label: "Kettle", icon: "kettle", watts: 4, more: true, fixed: WATCH, ask: [],
    note: "When it is on, the AI takes it as a sign that someone is in the room.",
  },
  {
    id: "custom", label: "Something else", icon: "generic", watts: 2, level: { steps: [25, 50, 75, 100], labels: ["25%", "50%", "75%", "100%"] },
    ask: [
      {
        id: "use", q: "What do you want to do with it?", def: "control",
        options: [["control", "Turn it on and off", "From the app"], ["watch", "Only see if it is on", "It keeps its own switch"]],
      },
      {
        id: "kind", q: "How does it run?", def: "relay", when: (a) => a.use === "control",
        options: [["relay", "Just on and off", "Lamp, pump, buzzer…"], ["mosfet", "At different levels", "Motor, LED strip…"]],
      },
      {
        id: "auto", q: "May the home run it by itself?", def: "no", when: (a) => a.use === "control",
        options: [["no", "No, only me", "Safest for anything that could cause harm"], ["yes", "Yes, when it makes sense", "You choose how at the end"]],
      },
      { ...SWITCH, when: (a) => a.use === "control" },
      { ...measure("Otherwise the home uses a rough estimate."), when: (a) => a.use === "control" },
      {
        id: "always", q: "Should it always be running?", def: "no", when: (a) => a.use === "watch",
        options: [["yes", "Yes", "Like a fridge or a router"], ["no", "No", "It goes on and off"]],
      },
    ],
    can: { empty: false, ai: false },
  },
];

export const templateById = (id?: string) => TEMPLATES.find((t) => t.id === id);

/** The questions that apply now, and every answer (picked, default or fixed). */
export function answersFor(t: DeviceTemplate, picked: Answers): { questions: Question[]; answers: Answers } {
  const answers: Answers = { ...t.fixed };
  const questions = t.ask.filter((q) => {
    if (q.when && !q.when(answers)) return false;
    answers[q.id] = picked[q.id] ?? q.def;
    return true;
  });
  if (answers.use === "watch") Object.assign(answers, WATCH);
  return { questions, answers };
}

export const kindOf = (a: Answers) => a.kind as DriveKind;

export interface Wires { pin?: number; button?: number; ina?: string }

const OUT: Record<DriveKind, NonNullable<DeviceHw["out"]>> = {
  led: "relay", dim: "pwm", relay: "relay", servo: "servo", mosfet: "pwm", monitor: "none",
};

/** The /config entry. No automation yet: that is chosen after the device was tried (withSuggestions). */
export function buildDevice(t: DeviceTemplate, a: Answers, wires: Wires, name: string, watts: number): DeviceConfig {
  const kind = kindOf(a);
  const monitor = kind === "monitor";
  const leveled = !!t.level && (kind === "dim" || kind === "mosfet" || (kind === "servo" && !t.status));
  const hw: DeviceHw = { out: OUT[kind] };
  if (wires.pin !== undefined) hw.pin = wires.pin;
  if (wires.button !== undefined) hw.button = wires.button;
  if (wires.ina) hw.ina = wires.ina;
  if (monitor) hw.on_above_w = Math.max(0.2, Math.round(watts * 0.15 * 10) / 10);
  return {
    name: name.trim(),
    icon: t.icon,
    template: t.id,
    caps: {
      power: monitor ? "read" : "write",
      ...(leveled ? { level: t.level } : {}),
      ...(t.status ? { status: true } : {}),
      energy: wires.ina ? "ina" : "estimate",
    },
    control: { app: !monitor, button: hw.button !== undefined, rules: false, ai: false },
    rules: a.always === "yes" ? { alert_if_off_min: 10 } : {},
    hw,
    watts,
    added_at: Date.now(),
  };
}

export interface SuggestionRow { id: "dark" | "temp" | "empty" | "ai"; title: string; sub: string; on: boolean; possible: boolean }

/** What the home can do with it in this room. Only things the hub really does. */
export function suggestionsFor(t: DeviceTemplate, a: Answers, room: RoomConfig, th: Thresholds, dark: string | null): SuggestionRow[] {
  const can = t.can;
  if (!can || kindOf(a) === "monitor" || a.auto === "no") return [];
  const has = (s: string) => (room.sensors ?? []).includes(s);
  const lower = room.name.toLowerCase();
  const rows: SuggestionRow[] = [];
  const add = (id: SuggestionRow["id"], def: boolean | undefined, title: string, sub: string, missing?: string) => {
    if (def !== undefined) rows.push({ id, title, sub: missing ? `Not possible: the ${lower} has no ${missing}` : sub, on: def && !missing, possible: !missing });
  };
  add("dark", can.dark, "Turn on when you walk in and it is dark", dark ?? `Below ${th.light_on_lux} lx on this room's light sensor`,
    has("occ") ? undefined : "presence sensor");
  add("temp", can.temp, "Follow the room temperature", `On above ${th.fan_on_temp}°C, off below ${th.fan_off_temp}°C`,
    has("temp") ? undefined : "temperature sensor");
  add("empty", can.empty, "Turn off when the room is empty", `${th.empty_room_off_min} minutes after everyone left`,
    has("occ") ? undefined : "presence sensor");
  add("ai", can.ai, "Learn my habits", `${t.aiText ?? "Does it for you at your usual times"}. Ready after about 3 weeks of use`);
  return rows;
}

/** The device with the chosen automation. */
export function withSuggestions(device: DeviceConfig, on: Set<string>): DeviceConfig {
  const rules: DeviceRules = { ...device.rules };
  if (on.has("dark")) rules.on_when_dark = true;
  if (on.has("temp")) rules.follow_temp = true;
  if (on.has("empty")) rules.off_when_empty = true;
  return {
    ...device,
    rules,
    control: { ...device.control, rules: on.has("dark") || on.has("temp") || on.has("empty"), ai: on.has("ai") },
  };
}

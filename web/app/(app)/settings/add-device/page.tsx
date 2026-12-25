"use client";

// Add ANY device in five steps: choose it, answer the questions that matter for it, connect it from a drawing,
// try it, then pick what the home may do by itself. Pins and the power sensor's address are chosen for you
// ("Advanced" changes them). Nothing is saved before "try it"; automation starts only after the last step.

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { DeviceIcon } from "@/components/DeviceIcon";
import { IBack, ICheck } from "@/components/Icons";
import { useToast } from "@/components/Toast";
import { TryDevice } from "@/components/TryDevice";
import { WiringDiagram } from "@/components/WiringDiagram";
import type { DeviceConfig, HomeConfig } from "@/lib/contract";
import { removeDevice, saveConfig, updateDevice, useConfig, useNodes } from "@/lib/home";
import { answersFor, buildDevice, kindOf, suggestionsFor, templateById, TEMPLATES, withSuggestions, type Answers, type Wires } from "@/lib/templates";
import { lightNote, nodeUi, slugId, sortedRooms } from "@/lib/view";
import { checksFor, INA_PADS, switchChecks, wiringFor } from "@/lib/wiring";

const PINS = [4, 5, 13, 14, 18, 19, 23, 25, 26, 27, 32, 33];
const MAIN_METER = "0x44"; // measures the whole home on the node that lists it (docs/contract.md, home/hub/power)
const INAS = ["0x40", "0x41", "0x42", "0x43", MAIN_METER, "0x45"];
const NODE_MAX_DEVICES = 8; // MAX_DEV in firmware/room_node
const CONFIRM_MS = 50_000; // the hub reads /config every 30 s, then the node answers
const STEPS = ["Choose", "A few questions", "Connect", "Try it", "Suggestions"];

type Saved = { id: string; room: string; device: DeviceConfig };
type Link_ = "waiting" | "silent" | "ready"; // step "Try it": is the node ready?

/** What is still free on a room's node. `own` = the device being added, once it is saved. */
function freeOn(config: HomeConfig, node: string, own?: string) {
  const pins = new Set<number>(config.nodes?.[node]?.reserved_pins ?? []);
  const inas = new Set<string>((config.nodes?.[node]?.i2c ?? []).filter((a) => a === MAIN_METER));
  let devices = 0;
  for (const r of Object.values(config.rooms)) {
    if (r.node !== node) continue;
    for (const [id, d] of Object.entries(r.devices ?? {})) {
      if (id === own) continue;
      devices++;
      if (d.hw?.pin !== undefined) pins.add(d.hw.pin);
      if (d.hw?.button !== undefined) pins.add(d.hw.button);
      if (d.hw?.ina) inas.add(d.hw.ina);
    }
  }
  return { pins: PINS.filter((p) => !pins.has(p)), inas: INAS.filter((a) => !inas.has(a)), devices: NODE_MAX_DEVICES - devices };
}

const sameDevice = (a: DeviceConfig, b: DeviceConfig) => JSON.stringify({ ...a, added_at: 0 }) === JSON.stringify({ ...b, added_at: 0 });

export default function AddDevicePage() {
  const toast = useToast();
  const { data: config } = useConfig();
  const { data: nodes } = useNodes();
  const latest = useRef(config);
  latest.current = config;

  const [step, setStep] = useState(0);
  const [showMore, setShowMore] = useState(false);
  const [tplId, setTplId] = useState("light");
  const [picked, setPicked] = useState<Answers>({});
  const [pickedRoom, setPickedRoom] = useState("");
  const [typedName, setTypedName] = useState<string | null>(null);
  const [own, setOwn] = useState<Wires>({}); // chosen by hand under Advanced
  const [typedWatts, setTypedWatts] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [done, setDone] = useState<Set<number>>(new Set());
  const [saved, setSaved] = useState<Saved | null>(null);
  const [link, setLink] = useState<Link_>("waiting");
  const [choice, setChoice] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const waiting = useRef<{ version: number; node: string; timer: ReturnType<typeof setTimeout> } | null>(null);

  const tpl = templateById(tplId)!;
  const { questions, answers } = answersFor(tpl, picked);
  const kind = kindOf(answers);
  const rooms = sortedRooms(config);
  const roomId = config?.rooms?.[pickedRoom] ? pickedRoom : rooms[0]?.[0] ?? "";
  const room = config?.rooms?.[roomId];
  const node = room?.node ?? "";
  const free = useMemo(() => (config ? freeOn(config, node, saved?.id) : { pins: [], inas: [], devices: 0 }), [config, node, saved?.id]);

  // pins and address: what was chosen by hand when it is still free, else the first free one
  const wires: Wires = {};
  if (kind !== "monitor") wires.pin = free.pins.find((p) => p === own.pin) ?? free.pins.find((p) => p !== own.button);
  if (answers.sw === "yes") wires.button = free.pins.find((p) => p === own.button && p !== wires.pin) ?? free.pins.find((p) => p !== wires.pin);
  if (answers.ina === "yes") wires.ina = free.inas.find((a) => a === own.ina) ?? free.inas[0];

  const problem =
    free.devices < 1 ? `The ${node} node already runs ${NODE_MAX_DEVICES} devices, its limit. Choose another room or remove a device.`
    : (kind !== "monitor" && wires.pin === undefined) || (answers.sw === "yes" && wires.button === undefined)
      ? `The ${node} node has no free pin for this. Choose another room, remove a device${answers.sw === "yes" ? ", or leave out the wall switch" : ""}.`
    : answers.ina === "yes" && !wires.ina ? `The ${node} node has no address left for another power sensor.`
    : null;

  const names = new Set(rooms.flatMap(([, r]) => Object.entries(r.devices ?? {}).filter(([id]) => id !== saved?.id).map(([, d]) => d.name.toLowerCase())));
  let autoName = tpl.id === "custom" || !room ? "" : `${room.name} ${tpl.label === "TV" ? "TV" : tpl.label.toLowerCase()}`;
  if (names.has(autoName.toLowerCase())) {
    let n = 2;
    while (names.has(`${autoName} ${n}`.toLowerCase())) n++;
    autoName += ` ${n}`;
  }
  const name = typedName ?? autoName;
  const watts = typedWatts ?? tpl.watts;

  useEffect(() => { window.scrollTo(0, 0); document.querySelector(".scroll")?.scrollTo(0, 0); }, [step]);
  useEffect(() => { setDone(new Set()); setSelected(null); }, [tplId, roomId, kind, wires.pin, wires.button, wires.ina]);

  // the node confirmed the new /config
  useEffect(() => {
    const w = waiting.current;
    if (w && (nodes?.[w.node]?.config_version ?? 0) >= w.version) {
      clearTimeout(w.timer);
      waiting.current = null;
      setLink("ready");
    }
  }, [nodes, link, saved]);
  useEffect(() => () => { if (waiting.current) clearTimeout(waiting.current.timer); }, []);

  if (!config || !room) return <div className="skeleton" />;

  async function drop(s: Saved) {
    setSaved(null);
    const c = latest.current;
    if (c?.rooms?.[s.room]?.devices?.[s.id]) await removeDevice(c, s.room, s.id).catch(() => toast("Could not remove it. Check your connection."));
  }

  /** Save it (without automation) and wait for its node. Going back and forth without a change saves nothing. */
  async function tryIt() {
    const c = latest.current;
    if (!c) return;
    setStep(3);
    const device = buildDevice(tpl, answers, wires, name, watts);
    if (saved && saved.room === roomId && sameDevice(saved.device, device)) return setLink("ready");
    if (nodes && nodeUi(nodes, node) !== "online") {
      if (saved) void drop(saved);
      return setLink("silent");
    }
    setLink("waiting");
    const taken = Object.values(c.rooms).flatMap((r) => Object.keys(r.devices ?? {})).filter((x) => x !== saved?.id);
    const id = saved?.room === roomId ? saved.id : slugId(`${roomId}_${tpl.id}`, (x) => taken.includes(x));
    const nextRooms = { ...c.rooms };
    if (saved) {
      const { [saved.id]: _old, ...rest } = nextRooms[saved.room].devices ?? {};
      nextRooms[saved.room] = { ...nextRooms[saved.room], devices: rest };
    }
    nextRooms[roomId] = { ...nextRooms[roomId], devices: { ...nextRooms[roomId].devices, [id]: device } };
    const entry = { id, room: roomId, device };
    try {
      const version = await saveConfig({ ...c, rooms: nextRooms });
      setSaved(entry);
      const timer = setTimeout(() => {
        waiting.current = null;
        setLink("silent");
        void drop(entry);
      }, CONFIRM_MS);
      waiting.current = { version, node, timer };
      setLink("waiting");
    } catch {
      setStep(2);
      toast("Could not save. Check your connection.");
    }
  }

  function back(to: number) {
    if (waiting.current) { // left before the node answered: take it back
      clearTimeout(waiting.current.timer);
      waiting.current = null;
      if (saved) void drop(saved);
    }
    setStep(to);
  }

  function restart() {
    setStep(0); setPicked({}); setTypedName(null); setOwn({}); setTypedWatts(null);
    setSaved(null); setChoice({}); setShowMore(false);
  }

  const rows = suggestionsFor(tpl, answers, room, config.thresholds, lightNote(config, roomId, true));
  const isOn = (r: (typeof rows)[number]) => r.possible && (choice[r.id] ?? r.on);

  async function finish() {
    const c = latest.current;
    if (!saved || !c) return;
    const on = new Set<string>(rows.filter(isOn).map((r) => r.id));
    if (on.size) {
      setBusy(true);
      try {
        await updateDevice(c, saved.room, saved.id, withSuggestions(saved.device, on));
      } catch {
        return toast("Could not save. Check your connection.");
      } finally {
        setBusy(false);
      }
    }
    setStep(5);
  }

  const wiring = wiringFor(tpl, answers, wires);
  const left = free.pins.length - (wires.pin !== undefined ? 1 : 0) - (wires.button !== undefined ? 1 : 0);

  const tapWire = (i: number) => {
    const next = new Set(done);
    if (next.delete(i)) { setDone(next); return setSelected(i); }
    if (selected !== i) return setSelected(i);
    next.add(i);
    setDone(next);
    const open = wiring.steps.findIndex((_, j) => !next.has(j));
    setSelected(open < 0 ? null : open);
  };

  if (step === 5) {
    const on = rows.filter(isOn);
    return (
      <section className="card">
        <div className="ad-mid">
          <div className="ad-big ok"><ICheck size={34} sw={2.2} /></div>
          <h1 style={{ fontSize: 24 }}>{name} is ready</h1>
          <p className="muted">{[room.name, ...on.map((r) => r.title.toLowerCase())].join(" · ")}</p>
          <div className="ad-row">
            <Link href={`/room?id=${roomId}`} className="btn btn-light">Open {room.name}</Link>
            <button type="button" className="btn" onClick={restart}>Add another</button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        {step === 0
          ? <Link href="/settings" className="icon-btn" aria-label="Back to settings"><IBack size={20} /></Link>
          : <button type="button" className="icon-btn" aria-label="Previous step" onClick={() => back(step - 1)}><IBack size={20} /></button>}
        <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700 }}>Add device</h1>
      </div>
      <div>
        <div className="muted" style={{ fontSize: 13, marginBottom: 8 }}>Step {step + 1} of {STEPS.length} · {STEPS[step]}</div>
        <div className="ad-steps" aria-hidden="true">{STEPS.map((s, i) => <i key={s} className={i <= step ? "on" : ""} />)}</div>
      </div>

      {step === 0 && (
        <section className="card">
          <div className="h-label">What do you want to add?</div>
          <p className="muted" style={{ fontSize: 13.5, margin: "0 0 14px" }}>Pick the closest one. The next questions depend on it.</p>
          <div className="tpl-grid">
            {TEMPLATES.filter((t) => showMore || !t.more).map((t) => (
              <button key={t.id} type="button" className="tpl" disabled={!!t.soon}
                onClick={() => {
                  if (t.id !== tplId) { setPicked({}); setTypedName(null); setOwn({}); setTypedWatts(null); setChoice({}); }
                  setTplId(t.id);
                  setStep(1);
                }}>
                <span className={`t-ic ic-${t.icon}`}><DeviceIcon type={t.icon} size={18} /></span>
                {t.label}
                {t.soon && <span className="muted" style={{ fontSize: 12, fontWeight: 500 }}>Not yet</span>}
              </button>
            ))}
          </div>
          {!showMore && <button type="button" className="btn link-btn" style={{ marginTop: 8 }} onClick={() => setShowMore(true)}>More devices</button>}
          {TEMPLATES.filter((t) => t.soon).map((t) => (
            <p key={t.id} className="muted" style={{ fontSize: 12.5, margin: "8px 0 0" }}>{t.label}: {t.soon}</p>
          ))}
        </section>
      )}

      {step === 1 && (
        <>
          <section className="card">
            <div className="ad-q">
              <b>Where is it?</b>
              <div className="ad-opts">
                {rooms.map(([id, r]) => (
                  <button key={id} type="button" className={roomId === id ? "ad-opt on" : "ad-opt"} aria-pressed={roomId === id} onClick={() => setPickedRoom(id)}>{r.name}</button>
                ))}
              </div>
              {problem
                ? <div className="ad-note warn" role="alert">{problem}</div>
                : <small style={{ margin: 0 }}>{left === 0 ? "This takes the last free pin of this node." : `${left} free pin${left === 1 ? "" : "s"} left on this node after this one.`}</small>}
            </div>
            <div className="ad-q">
              <label className="field">
                Name
                <input type="text" maxLength={30} value={name} placeholder="For example: Desk buzzer" onChange={(e) => setTypedName(e.target.value)} />
              </label>
            </div>
            {questions.map((q) => (
              <div key={q.id} className="ad-q" role="group" aria-label={q.q}>
                <b>{q.q}</b>
                {q.sub && <small>{q.sub}</small>}
                <div className="ad-opts">
                  {q.options.map(([v, label, sub]) => (
                    <button key={v} type="button" className={answers[q.id] === v ? "ad-opt on" : "ad-opt"} aria-pressed={answers[q.id] === v}
                      onClick={() => setPicked({ ...picked, [q.id]: v })}>{label}<small>{sub}</small></button>
                  ))}
                </div>
              </div>
            ))}
            {kind === "monitor" && (
              <div className="ad-q">
                <div className="ad-note"><b>View only.</b> The home reads whether it is on from the power it uses, so it needs one INA226 sensor. You can&apos;t switch it from the app.</div>
              </div>
            )}
          </section>
          <button type="button" className="btn btn-light btn-block" disabled={!!problem || !name.trim()} onClick={() => setStep(2)}>Show me how to connect it</button>
        </>
      )}

      {step === 2 && (
        <>
          <section className="card">
            <div className="h-label">Connect {name}</div>
            <p className="muted" style={{ fontSize: 13.5, margin: "0 0 14px" }}>
              Unplug the 5V supply first. The left side is the <b style={{ color: "#F2F3F5" }}>{node}</b> node and the power rails.
            </p>
            <WiringDiagram wiring={wiring} selected={selected} />
            <div style={{ marginTop: 14 }}>
              {wiring.steps.map((s, i) => (
                <button key={i} type="button" className={`ad-wire${selected === i ? " on" : ""}${done.has(i) ? " done" : ""}`} aria-pressed={done.has(i)} onClick={() => tapWire(i)}>
                  <span className="n" style={{ background: s.color }}>{done.has(i) ? "✓" : i + 1}</span>
                  <span>{s.text}</span>
                </button>
              ))}
            </div>
            <p className="muted" style={{ fontSize: 12.5, margin: "10px 0 0" }}>Tap a wire to see it alone. Tap it again when it is connected.</p>
          </section>
          {wires.ina && INA_PADS[wires.ina] && (
            <div className="ad-note"><b>On the power sensor:</b> {INA_PADS[wires.ina]}. That gives it its own address ({wires.ina}).</div>
          )}
          <div className="ad-note warn"><b>Only 5V devices.</b> Anything on 220V needs parts made for it and an electrician.</div>
          <details className="card ad-more">
            <summary>Advanced</summary>
            <p className="muted" style={{ fontSize: 13, margin: "6px 0 12px" }}>Chosen for you. Change them only if you wired it differently.</p>
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {wires.pin !== undefined && (
                <label className="field">Signal pin
                  <select value={wires.pin} onChange={(e) => setOwn({ ...own, button: wires.button, pin: Number(e.target.value) })}>
                    {free.pins.filter((p) => p !== wires.button).map((p) => <option key={p} value={p}>GPIO {p}</option>)}
                  </select>
                </label>
              )}
              {wires.button !== undefined && (
                <label className="field">Wall switch pin
                  <select value={wires.button} onChange={(e) => setOwn({ ...own, pin: wires.pin, button: Number(e.target.value) })}>
                    {free.pins.filter((p) => p !== wires.pin).map((p) => <option key={p} value={p}>GPIO {p}</option>)}
                  </select>
                </label>
              )}
              {wires.ina && (
                <label className="field">Power sensor address
                  <select value={wires.ina} onChange={(e) => setOwn({ ...own, ina: e.target.value })}>
                    {free.inas.map((a) => <option key={a} value={a}>{a}</option>)}
                  </select>
                </label>
              )}
              <label className="field">Rated power in watts
                <input type="number" min={0} step={0.01} value={watts} onChange={(e) => setTypedWatts(Math.max(0, Number(e.target.value) || 0))} />
              </label>
            </div>
          </details>
          <button type="button" className="btn btn-light btn-block" disabled={!!problem} onClick={tryIt}>
            {done.size === wiring.steps.length ? "All connected, try it" : "I connected everything, try it"}
          </button>
        </>
      )}

      {step === 3 && (
        <section className="card">
          {link === "ready" && saved ? (
            <TryDevice key={saved.id} id={saved.id} device={saved.device} checks={checksFor(kind, wires)} switchChecks={switchChecks(wires)}
              onWorks={() => setStep(4)} onWiring={() => setStep(2)} onRemove={() => { void drop(saved); restart(); }} />
          ) : link === "silent" ? (
            <div className="ad-mid" aria-live="polite">
              <h2>The {node} node didn&apos;t answer</h2>
              <p className="muted">The device was not added, and your answers are still here. Check that the board has power and shows Online in Settings, then try again.</p>
              <div className="ad-row">
                <button type="button" className="btn btn-light" onClick={tryIt}>Try again</button>
                <button type="button" className="btn" onClick={() => back(2)}>Back to the wiring</button>
              </div>
            </div>
          ) : (
            <div className="ad-mid" aria-live="polite">
              <div className="ad-big"><span className="spin" style={{ width: 28, height: 28, margin: 0 }} /></div>
              <h2>Telling the {node} node…</h2>
              <p className="muted">This can take up to a minute.</p>
            </div>
          )}
        </section>
      )}

      {step === 4 && saved && (
        <>
          <section className="card">
            <div style={{ display: "flex", gap: 12, alignItems: "center", marginBottom: 14 }}>
              <div className="ad-big ok" style={{ width: 44, height: 44, flex: "none" }}><ICheck size={22} /></div>
              <div>
                <div style={{ fontSize: 18, fontWeight: 700 }}>{name} works</div>
                <div className="muted" style={{ fontSize: 13.5 }}>{rows.length ? "This is what the home can do with it. Turn off what you don't want." : "It is ready to use."}</div>
              </div>
            </div>
            {rows.map((r) => (
              <div key={r.id} className="sw-row">
                <div className="txt">{r.title}<small>{r.sub}</small></div>
                <button type="button" className={isOn(r) ? "sw on" : "sw"} aria-pressed={isOn(r)} aria-label={r.title} disabled={!r.possible}
                  onClick={() => setChoice({ ...choice, [r.id]: !isOn(r) })}><span className="k" /></button>
              </div>
            ))}
            {(tpl.note || answers.auto === "no") && (
              <div className="ad-note" style={{ marginTop: rows.length ? 12 : 0 }}>{tpl.note ?? "It never starts by itself. Only you can start it."}</div>
            )}
          </section>
          <button type="button" className="btn btn-light btn-block" disabled={busy} onClick={finish}>{busy && <span className="spin" />}Finish</button>
        </>
      )}
    </>
  );
}

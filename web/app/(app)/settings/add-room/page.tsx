"use client";

// Rooms, step by step. /settings/add-room        a new room: what it should know, which board, then its setup
//                      /settings/add-room?setup=x  go on with the setup of a room
//                      /settings/add-room?edit=x   name, sensors, remove
// A room is on Home only after something in it is real (lib/sensors.ts, roomStatus).

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { BoardPicker } from "@/components/BoardPicker";
import { RoomSetup } from "@/components/RoomSetup";
import { ScreenHeader } from "@/components/ScreenHeader";
import { StepHeader } from "@/components/StepHeader";
import { useToast } from "@/components/Toast";
import type { BoardType, HomeConfig } from "@/lib/contract";
import { addRoom, boardGoesWith, removeRoom, updateRoom, useConfig, useHomeState, useNodes } from "@/lib/home";
import { NODE_MAX_ROOMS, RESERVED_PINS, SENSORS, sensorsOf, takenBy, toggleSensor, withSensors, type SensorId } from "@/lib/sensors";
import { setUnfinished } from "@/lib/unfinished";
import { nodeUi, slugId, sortedRooms } from "@/lib/view";

const RESERVED = ["door", "hub"]; // MQTT names that are not rooms or boards (docs/contract.md)
const NEW = "+new";

export default function AddRoomPage() {
  return (
    <Suspense fallback={<div className="skeleton" />}>
      <Rooms />
    </Suspense>
  );
}

function Rooms() {
  const params = useSearchParams();
  const { data: config } = useConfig();
  const { data: nodes, loading } = useNodes();
  if (!config || loading) return <div className="skeleton" />;
  const setup = params.get("setup"), edit = params.get("edit");
  if (setup && config.rooms[setup]) return <RoomSetup key={setup} config={config} id={setup} />;
  if (edit && config.rooms[edit] && !config.rooms[edit].hidden) return <EditRoom key={edit} config={config} id={edit} />;
  return <NewRoom config={config} nodes={nodes} />;
}

function SensorPicker({ picked, onPick, taken }: { picked: SensorId[]; onPick: (p: SensorId[]) => void; taken?: (id: SensorId) => string | null }) {
  return SENSORS.map((s) => {
    const by = picked.includes(s.id) ? null : taken?.(s.id);
    const on = picked.includes(s.id);
    return (
      <div key={s.id} className="sw-row">
        <div className="txt">{s.label}<small>{by ? `This board's place for it is used by: ${by}` : s.part}</small></div>
        <button type="button" className={on ? "sw on" : "sw"} aria-pressed={on} aria-label={s.label} disabled={!!by} onClick={() => onPick(toggleSensor(picked, s.id))}>
          <span className="k" />
        </button>
      </div>
    );
  });
}

function Windowless({ on, onChange }: { on: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="sw-row">
      <div className="txt">It has no window<small>Always counts as dark, like a bathroom</small></div>
      <button type="button" className={on ? "sw on" : "sw"} aria-pressed={on} aria-label="No window" onClick={() => onChange(!on)}><span className="k" /></button>
    </div>
  );
}

function NewRoom({ config, nodes }: { config: HomeConfig; nodes: ReturnType<typeof useNodes>["data"] }) {
  const router = useRouter();
  const toast = useToast();
  const { data: home } = useHomeState();
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const [picked, setPicked] = useState<SensorId[]>([]);
  const [windowless, setWindowless] = useState(false);
  const [chosen, setChosen] = useState<string | null>(null);
  const [kind, setKind] = useState<BoardType>();
  const [saving, setSaving] = useState(false);

  const same = sortedRooms(config, true).some(([, r]) => r.name.toLowerCase() === name.trim().toLowerCase());
  const locks = new Set(Object.values(config.rooms).filter((r) => Object.values(r.devices ?? {}).some((d) => d.caps.lock)).map((r) => r.node));
  const boards = Object.entries(config.nodes).filter(([id]) => !locks.has(id)).map(([id, n]) => { // the door board runs its own program
    const label = (s: SensorId) => SENSORS.find((x) => x.id === s)!.label.toLowerCase();
    const full = picked.filter((s) => takenBy(config, id, s, picked));
    const rooms = sortedRooms(config, true).filter(([, r]) => r.node === id).length;
    const problem = rooms >= NODE_MAX_ROOMS ? `Already has ${NODE_MAX_ROOMS} rooms, its limit` : full.length ? `No place left for: ${full.map(label).join(", ")}` : null;
    return { id, name: n.name, problem, rooms };
  });
  const suggested = boards.find((b) => !b.problem)?.id ?? NEW;
  const board = chosen && (chosen === NEW || boards.some((b) => b.id === chosen && !b.problem)) ? chosen : suggested;

  async function save() {
    setSaving(true);
    // not a name the hub still remembers from something removed: its old readings would look like new ones
    const old = [...RESERVED, ...Object.keys(config.rooms), ...Object.keys(config.nodes), ...Object.keys(home?.rooms ?? {}), ...Object.keys(nodes ?? {})];
    const id = slugId(name.replace(/[^\x20-\x7e]/g, "") || "room", (x) => old.includes(x));
    const node = board === NEW ? id : board;
    const order = Math.max(0, ...Object.values(config.rooms).map((r) => r.order)) + 1;
    const room = withSensors({ name: name.trim(), node, order, ...(windowless ? { windowless: true } : {}), devices: {} }, picked);
    const waiting = board === NEW || nodeUi(nodes, board) === "never";
    const flow = ["hub" as const, ...(waiting ? ["program" as const] : []), ...(picked.length ? ["connect" as const, "check" as const] : [])];
    try {
      await addRoom(config, id, room, board === NEW ? { name: `${name.trim()} board`, reserved_pins: RESERVED_PINS, i2c: [], board: kind } : undefined);
      setUnfinished("rooms", id, { flow, at: "hub" });
      router.replace(`/settings/add-room?setup=${id}`);
    } catch {
      setSaving(false);
      toast("Could not save. Check your connection.");
    }
  }

  return (
    <>
      <StepHeader title="Add room" steps={["The room", "Its board"]} step={step} onBack={step ? () => setStep(0) : undefined} />
      {step === 0 ? (
        <>
          <section className="card">
            <label className="field">
              Name
              <input type="text" maxLength={30} value={name} placeholder="Balcony" onChange={(e) => setName(e.target.value)} />
            </label>
            {same && <div className="ad-note warn" style={{ marginTop: 10 }}>You already have a room with this name.</div>}
          </section>
          <section className="card">
            <div className="h-label">What should the home know about it?</div>
            <p className="muted" style={{ fontSize: 13.5, margin: "0 0 8px" }}>Choose the sensors you have for this room. None is fine too: then the room only has devices.</p>
            <SensorPicker picked={picked} onPick={setPicked} />
            <Windowless on={windowless} onChange={setWindowless} />
          </section>
          <button type="button" className="btn btn-light btn-block" disabled={!name.trim() || same} onClick={() => setStep(1)}>Continue</button>
        </>
      ) : (
        <>
          <section className="card">
            <div className="ad-q">
              <b>Which ESP32 board will it use?</b>
              <small>A board can serve several rooms, if the wires reach.</small>
              <div className="ad-opts">
                {boards.map((b) => (
                  <button key={b.id} type="button" className={board === b.id ? "ad-opt on" : "ad-opt"} aria-pressed={board === b.id} disabled={!!b.problem} onClick={() => setChosen(b.id)}>
                    {b.name}<small>{b.problem ?? (b.rooms ? "Has a place for everything you chose" : "Not used by any room")}</small>
                  </button>
                ))}
                <button type="button" className={board === NEW ? "ad-opt on" : "ad-opt"} aria-pressed={board === NEW} onClick={() => setChosen(NEW)}>
                  A new board<small>Needs an ESP32, and a computer once</small>
                </button>
              </div>
              {suggested === NEW && <div className="ad-note">Your boards have no place left for these sensors, so this room needs a new one.</div>}
            </div>
          </section>
          {board === NEW && <section className="card"><BoardPicker value={kind} onPick={setKind} /></section>}
          <div className="ad-note"><b>Next:</b> the app shows you each step. The room appears on Home when its first real {picked.length ? "reading arrives" : "device works"}.</div>
          <button type="button" className="btn btn-light btn-block" disabled={saving || (board === NEW && !kind)} onClick={save}>{saving && <span className="spin" />}Save and continue</button>
        </>
      )}
    </>
  );
}

function EditRoom({ config, id }: { config: HomeConfig; id: string }) {
  const router = useRouter();
  const toast = useToast();
  const room = config.rooms[id];
  const before = sensorsOf(room).map((s) => s.id);
  const [name, setName] = useState(room.name);
  const [picked, setPicked] = useState<SensorId[]>(before);
  const [windowless, setWindowless] = useState(!!room.windowless);
  const [removing, setRemoving] = useState(false);
  const [busy, setBusy] = useState(false);

  const devices = Object.values(room.devices ?? {}).map((d) => d.name);
  const same = Object.entries(config.rooms).some(([rid, r]) => rid !== id && r.name.toLowerCase() === name.trim().toLowerCase());
  const clash = picked.filter((s) => !before.includes(s) || picked.includes("radar") !== before.includes("radar")).find((s) => takenBy(config, room.node, s, picked, id));
  const added = picked.some((s) => !before.includes(s));
  const last = sortedRooms(config).length < 2;
  const board = boardGoesWith(config, id);

  async function run(what: () => Promise<unknown>, to: string) {
    setBusy(true);
    try {
      await what();
      router.replace(to);
    } catch {
      setBusy(false);
      toast("Could not save. Check your connection.");
    }
  }
  function save() {
    const { windowless: _old, ...rest } = room;
    const changed = [...picked].sort().join() !== [...before].sort().join();
    const next = { ...(changed ? withSensors(rest, picked) : rest), name: name.trim(), ...(windowless ? { windowless: true } : {}) };
    if (added) setUnfinished("rooms", id, { flow: ["connect", "check"], at: "connect" });
    void run(() => updateRoom(config, id, next), added ? `/settings/add-room?setup=${id}` : "/settings");
  }

  return (
    <>
      <ScreenHeader title={room.name} back="/settings" />
      <section className="card">
        <label className="field">
          Name
          <input type="text" maxLength={30} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        {same && <div className="ad-note warn" style={{ marginTop: 10 }}>You already have a room with this name.</div>}
      </section>
      <section className="card">
        <div className="h-label">Sensors</div>
        <p className="muted" style={{ fontSize: 13.5, margin: "0 0 8px" }}>On the {room.node} board. Turn one on to add it, and the app shows you how to connect it.</p>
        <SensorPicker picked={picked} onPick={setPicked} taken={(s) => takenBy(config, room.node, s, toggleSensor(picked, s), id)} />
        <Windowless on={windowless} onChange={setWindowless} />
        {clash && <div className="ad-note warn" style={{ marginTop: 8 }}>This board has no place left for {SENSORS.find((s) => s.id === clash)!.label.toLowerCase()} in this combination.</div>}
      </section>
      <button type="button" className="btn btn-light btn-block" disabled={busy || !name.trim() || same || !!clash} onClick={save}>{added ? "Save and connect it" : "Save"}</button>

      <section className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div className="h-label" style={{ margin: 0 }}>Remove this room</div>
        <div className="muted" style={{ fontSize: 13.5 }}>
          {last ? "This is your only room, so it can't be removed."
            : `${devices.length ? `These devices go with it: ${devices.join(", ")}. ` : ""}Its old history stays. ${board
              ? `Its board, ${config.nodes[board].name}, is removed too: no other room uses it. To use that ESP32 again, add it as a new board.`
              : "The board stays."}`}
        </div>
        {!last && (
          <div className="ad-row">
            <button type="button" className={removing ? "btn btn-danger" : "btn"} disabled={busy}
              onClick={() => (removing ? run(async () => { await removeRoom(config, id); setUnfinished("rooms", id, null); }, "/settings") : setRemoving(true))}>
              {removing ? `Yes, remove ${room.name}` : "Remove room"}
            </button>
            {removing && <button type="button" className="btn" onClick={() => setRemoving(false)}>Keep it</button>}
          </div>
        )}
      </section>
    </>
  );
}

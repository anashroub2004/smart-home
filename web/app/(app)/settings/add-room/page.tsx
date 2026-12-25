"use client";

// Add a room (rare). A room belongs to one ESP32 node and lists which sensors it has.

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";
import { useToast } from "@/components/Toast";
import { addRoom, useConfig } from "@/lib/home";
import { slugId, sortedRooms } from "@/lib/view";

// The `hw` words matter: the node and the hub read them (firmware/room_node, pi/house_state.py), so they match docs/seed.json.
// `slot` = the wires a sensor uses. A node has each slot once, so a slot taken by another room can't be picked again.
const SENSORS = [
  { id: "climate", label: "Temperature & humidity", sub: "DHT11 on GPIO 4", keys: ["temp", "hum"], hw: "DHT11", slot: /dht11/i },
  { id: "bh1750", label: "Light level", sub: "BH1750 on I2C", keys: ["lux"], hw: "BH1750", slot: /bh1750|\bldr\b/i },
  { id: "ldr", label: "Light level (estimate)", sub: "MH LDR module on GPIO 35", keys: ["lux"], hw: "MH LDR (AO GPIO35)", slot: /bh1750|\bldr\b/i },
  { id: "radar", label: "Presence, even when still", sub: "LD2410C radar on GPIO 16 / 17", keys: ["occ"], hw: "LD2410C mmWave", slot: /mmwave/i },
  { id: "motion", label: "Motion in the room", sub: "FC-51 on GPIO 34", keys: ["occ"], hw: "FC-51 motion", slot: /fc-51/i },
  { id: "doorway", label: "Counting at the door", sub: "FC-51 on GPIO 34, sees everyone who passes", keys: ["occ"], hw: "FC-51 motion (doorway)", slot: /fc-51/i },
];
const RESERVED = ["door", "hub"]; // MQTT names that are not rooms (docs/contract.md)

export default function AddRoomPage() {
  const { data: config } = useConfig();
  const router = useRouter();
  const toast = useToast();
  const [name, setName] = useState("");
  const [node, setNode] = useState<string>("");
  const [picked, setPicked] = useState<string[]>([]);
  const [windowless, setWindowless] = useState(false);
  const [saving, setSaving] = useState(false);

  if (!config) return <div className="skeleton" />;
  const lockNodes = new Set(Object.values(config.rooms).filter((r) => Object.values(r.devices ?? {}).some((d) => d.caps.lock)).map((r) => r.node));
  const nodeIds = Object.keys(config.nodes).filter((n) => !lockNodes.has(n)); // the door node runs its own program
  const chosenNode = node || nodeIds[0];

  /** Which room already uses this sensor's wires on the chosen node? */
  const takenBy = (s: (typeof SENSORS)[number]) =>
    sortedRooms(config, true).find(([, r]) => r.node === chosenNode && (r.hardware ?? []).some((h) => s.slot.test(h)))?.[1].name;
  const sel = SENSORS.filter((s) => picked.includes(s.id) && !takenBy(s));
  const toggle = (s: (typeof SENSORS)[number]) =>
    setPicked(
      picked.includes(s.id)
        ? picked.filter((x) => x !== s.id)
        : [...picked.filter((x) => SENSORS.find((o) => o.id === x)?.slot.source !== s.slot.source), s.id], // same wires: one or the other
    );

  async function save() {
    if (!config || !name.trim()) return;
    setSaving(true);
    const id = slugId(name, (x) => x in config.rooms || RESERVED.includes(x));
    const order = Math.max(0, ...Object.values(config.rooms).map((r) => r.order)) + 1;
    try {
      await addRoom(config, id, {
        name: name.trim(),
        node: chosenNode,
        order,
        sensors: [...new Set(sel.flatMap((s) => s.keys))],
        hardware: sel.map((s) => s.hw),
        ...(windowless ? { windowless: true } : {}),
        devices: {},
      });
      router.push(`/room?id=${id}`);
    } catch {
      setSaving(false);
      toast("Could not save. Check your connection.");
    }
  }

  return (
    <>
      <ScreenHeader title="Add room" back="/settings" />
      <section className="card" style={{ display: "flex", flexDirection: "column", gap: 18 }}>
        <label className="field">
          1 · Name
          <input type="text" value={name} placeholder="Balcony" onChange={(e) => setName(e.target.value)} aria-label="Room name" />
        </label>
        <div>
          <div className="h-label">2 · Which node is in this room?</div>
          <div className="scenes" role="group" aria-label="Node" style={{ flexWrap: "wrap" }}>
            {nodeIds.map((n) => (
              <button key={n} type="button" className={chosenNode === n ? "scene on" : "scene"} aria-pressed={chosenNode === n} onClick={() => setNode(n)}>{config.nodes[n].name}</button>
            ))}
          </div>
        </div>
        <div>
          <div className="h-label">3 · Sensors in the room</div>
          {SENSORS.map((s) => {
            const taken = takenBy(s);
            const on = picked.includes(s.id) && !taken;
            return (
              <div key={s.id} className="sw-row">
                <div className="txt">{s.label}<small>{taken ? `Used on this node by: ${taken}` : s.sub}</small></div>
                <button type="button" className={on ? "sw on" : "sw"} aria-pressed={on} aria-label={s.label} disabled={!!taken} onClick={() => toggle(s)}>
                  <span className="k" />
                </button>
              </div>
            );
          })}
          <div className="sw-row">
            <div className="txt">No window<small>Always counts as dark, like a bathroom</small></div>
            <button type="button" className={windowless ? "sw on" : "sw"} aria-pressed={windowless} aria-label="No window" onClick={() => setWindowless(!windowless)}>
              <span className="k" />
            </button>
          </div>
        </div>
        <div style={{ borderRadius: 14, background: "#1C1F24", padding: "12px 14px", fontSize: 13.5, color: "#C5CAD1" }}>
          <b style={{ color: "#F2F3F5" }}>After saving:</b> run the installer on the hub again (sudo bash pi/deploy/install.sh), so the node may use the new room.
        </div>
        <button type="button" className="btn btn-light btn-block" disabled={saving || !name.trim()} onClick={save}>
          {saving && <span className="spin" />}
          {saving ? "Saving…" : "Add room"}
        </button>
      </section>
    </>
  );
}

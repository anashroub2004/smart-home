"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";
import { useToast } from "@/components/Toast";
import { useAuth } from "@/lib/auth";
import type { Thresholds } from "@/lib/contract";
import { removeDevice, removeNode, setPref, setThreshold, useConfig, useConnected, useHomeState, useNodes, usePrefs } from "@/lib/home";
import { timeAgo } from "@/lib/format";
import { ROOM_STATUS_TEXT, roomStatus } from "@/lib/sensors";
import { setUnfinished, unfinished } from "@/lib/unfinished";
import { allDevices, C, controlSummary, hubSilent, nodeUi, sortedRooms } from "@/lib/view";
import { DeviceIcon } from "@/components/DeviceIcon";

const RULES: { key: keyof Thresholds; label: string; unit: string; step: number; min: number; max: number }[] = [
  { key: "fan_on_temp", label: "Fan on above", unit: "°C", step: 0.5, min: 22, max: 35 },
  { key: "fan_off_temp", label: "Fan off below", unit: "°C", step: 0.5, min: 20, max: 34 },
  { key: "light_on_lux", label: "Lights on below", unit: " lx", step: 10, min: 20, max: 400 },
  { key: "empty_room_off_min", label: "Turn off after empty for", unit: " min", step: 1, min: 2, max: 60 },
];

const LEARNING_MS = 21 * 86_400_000;

export default function SettingsPage() {
  const { user, signOut } = useAuth();
  const { data: config } = useConfig();
  const { data: state } = useHomeState();
  const { data: nodes } = useNodes();
  const { data: prefs } = usePrefs();
  const connected = useConnected();
  const toast = useToast();
  const [open, setOpen] = useState<ReturnType<typeof unfinished> | null>(null);
  useEffect(() => setOpen(unfinished()), []);
  const failed = () => toast("Could not save. Check your connection.");
  const isLock = (id: string) => Object.values(config?.rooms ?? {}).some((r) => r.node === id && Object.values(r.devices ?? {}).some((d) => d.caps.lock)); // runs its own program, other pins
  const boardRooms = (id: string) => Object.values(config?.rooms ?? {}).filter((r) => r.node === id).length;

  const hubOnline = !!state && !hubSilent(state);
  const health = [
    { name: "Raspberry Pi hub", state: hubOnline ? "Online" : `Not reporting · ${timeAgo(state?.updated_at)}`, ok: hubOnline, idle: false, spare: null, board: null },
    ...Object.entries(config?.nodes ?? {}).map(([id, n]) => {
      // no times here: the hub writes last_seen when a node connects, not on every message
      const ui = nodeUi(nodes, id);
      return { name: n.name, spare: boardRooms(id) ? null : id, board: isLock(id) ? null : id, state: ui === "online" ? "Online" : ui === "offline" ? "Offline" : "Not connected yet", ok: ui === "online", idle: ui === "never" };
    }),
    { name: "Cloud sync (Firebase)", state: connected ? "Synced" : "Reconnecting…", ok: connected, idle: false, spare: null, board: null },
  ];
  const devices = allDevices(config).filter((d) => !d.cfg.caps?.lock);
  const waste = prefs?.notify?.waste ?? true;
  const ai = prefs?.notify?.ai ?? true;

  return (
    <>
      <ScreenHeader title="Settings" />

      <section className="card">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <h2 className="h-label" style={{ margin: 0 }}>System health</h2>
          <Link href="/history" className="btn" style={{ minHeight: 34 }}>View history</Link>
        </div>
        <div style={{ height: 8 }} />
        {health.map((h) => (
          <div key={h.name} className="list-row">
            <span className="dot" style={{ background: h.ok ? C.good : h.idle ? C.dim : C.warn }} />
            <span style={{ flex: 1 }}>{h.name}{h.spare && <div className="muted" style={{ fontSize: 12.5 }}>No rooms use it</div>}</span>
            {h.board && <Link href={`/settings/board?id=${h.board}`} className="btn link-btn" aria-label={`Pins of ${h.name}`}>Pins</Link>}
            {h.spare && <button type="button" className="btn link-btn" onClick={() => removeNode(config!, h.spare!).catch(failed)}>Remove</button>}
            <span className="muted num" style={{ fontSize: 13 }}>{h.state}</span>
          </div>
        ))}
      </section>

      <section className="card">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <h2 className="h-label" style={{ margin: 0 }}>Devices</h2>
          <Link href="/settings/add-device" className="btn btn-light" style={{ minHeight: 36 }}>+ Add device</Link>
        </div>
        <div style={{ marginTop: 8 }}>
          {devices.map((d) => {
            const todo = !!open?.devices[d.id];
            const learning = !!d.cfg.added_at && Date.now() - d.cfg.added_at < LEARNING_MS;
            return (
              <div key={d.id} className="list-row">
                <span className="ev-ic" style={{ width: 32, height: 32 }}><DeviceIcon type={d.cfg.icon} size={16} /></span>
                <span style={{ flex: 1, minWidth: 0 }}>
                  {d.cfg.name}
                  <div className="muted" style={{ fontSize: 12.5 }}>
                    {d.room.name} · {controlSummary(d.cfg)}{learning && !todo ? " · learning" : ""}
                  </div>
                  {todo && (
                    <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", fontSize: 12.5, color: C.warn }}>
                      Not finished
                      <Link href={`/settings/add-device?continue=${d.id}`} className="btn link-btn">Continue</Link>
                      <button type="button" className="btn link-btn" onClick={() => removeDevice(config!, d.roomId, d.id)
                        .then(() => { setUnfinished("devices", d.id, null); setOpen(unfinished()); }, failed)}>Remove</button>
                    </div>
                  )}
                </span>
                <span className="muted num" style={{ fontSize: 13, textAlign: "right" }}>
                  {d.node}{d.cfg.hw.pin !== undefined ? ` · GPIO ${d.cfg.hw.pin}` : ""}{d.cfg.hw.ina ? ` · ${d.cfg.hw.ina}` : ""}
                </span>
              </div>
            );
          })}
        </div>
      </section>

      <section className="card">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <h2 className="h-label" style={{ margin: 0 }}>Rooms</h2>
          <Link href="/settings/add-room" className="btn" style={{ minHeight: 36 }}>+ Add room</Link>
        </div>
        <div style={{ marginTop: 8 }}>
          {sortedRooms(config).map(([id, r]) => {
            const status = roomStatus(id, r, state, nodes);
            const todo = status !== "ready" || !!open?.rooms[id];
            return (
            <div key={id} className="list-row">
              <span style={{ flex: 1, minWidth: 0 }}>
                {r.name}
                <div className="muted num" style={{ fontSize: 12.5 }}>{r.node} node · {Object.keys(r.devices ?? {}).length} {Object.keys(r.devices ?? {}).length === 1 ? "device" : "devices"}</div>
                <div className="muted" style={{ fontSize: 12.5 }}>{(r.hardware ?? []).join(" · ") || "No sensors"}</div>
                {todo && <div style={{ fontSize: 12.5, color: C.warn }}>{status === "ready" ? "Setup not finished" : `${ROOM_STATUS_TEXT[status]} · not on Home yet`}</div>}
              </span>
              {todo && <Link href={status === "device" && !open?.rooms[id] ? `/settings/add-device?room=${id}` : `/settings/add-room?setup=${id}`} className="btn link-btn">Continue</Link>}
              <Link href={`/settings/add-room?edit=${id}`} className="btn link-btn" aria-label={`Edit ${r.name}`}>Edit</Link>
            </div>
            );
          })}
        </div>
      </section>

      <section className="card">
        <h2 className="h-label">Automation rules</h2>
        {RULES.map((r) => {
          const v = config?.thresholds[r.key] as number | undefined;
          const fmt = (n: number) => (r.step < 1 ? n.toFixed(1) : String(n)) + r.unit;
          const set = (n: number) => {
            const nv = Math.round(Math.min(r.max, Math.max(r.min, n)) * 10) / 10;
            if (v !== undefined && nv !== v) setThreshold(r.key, nv);
          };
          return (
            <div key={r.key} className="list-row">
              <span style={{ flex: 1 }}>{r.label}</span>
              <div className="stepper">
                <button type="button" aria-label={`Decrease ${r.label}`} onClick={() => v !== undefined && set(v - r.step)}>−</button>
                <span className="num" style={{ minWidth: 64, textAlign: "center", fontWeight: 700 }}>{v !== undefined ? fmt(v) : "—"}</span>
                <button type="button" aria-label={`Increase ${r.label}`} onClick={() => v !== undefined && set(v + r.step)}>+</button>
              </div>
            </div>
          );
        })}
      </section>

      <section className="card">
        <h2 className="h-label">Notifications</h2>
        <div className="list-row">
          <span style={{ flex: 1 }}>
            Door alerts
            <div className="muted" style={{ fontSize: 12.5 }}>Always on for safety</div>
          </span>
          <button type="button" className="sw on" aria-pressed="true" aria-label="Door alerts" disabled>
            <span className="k" />
          </button>
        </div>
        <div className="list-row">
          <span style={{ flex: 1 }}>Energy waste stopped</span>
          <button type="button" className={waste ? "sw on" : "sw"} aria-pressed={waste} aria-label="Energy waste notifications" onClick={() => setPref("notify/waste", !waste)}>
            <span className="k" />
          </button>
        </div>
        <div className="list-row">
          <span style={{ flex: 1 }}>AI suggestions</span>
          <button type="button" className={ai ? "sw on" : "sw"} aria-pressed={ai} aria-label="AI suggestion notifications" onClick={() => setPref("notify/ai", !ai)}>
            <span className="k" />
          </button>
        </div>
      </section>

      <section className="card">
        <div className="list-row">
          <span style={{ flex: 1 }}>
            {user?.email}
            <div className="muted" style={{ fontSize: 12.5 }}>Owner</div>
          </span>
          <button type="button" className="btn" onClick={signOut}>Sign out</button>
        </div>
      </section>
    </>
  );
}

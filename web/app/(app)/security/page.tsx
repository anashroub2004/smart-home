"use client";

import { useEffect, useState } from "react";
import { DoorPhotos } from "@/components/DoorPhotos";
import { ICard, IExitDoor, IFinger, ILockClosed, ILockOpen, IPhone, IPin } from "@/components/Icons";
import { LiveCamera } from "@/components/LiveCamera";
import { useToast } from "@/components/Toast";
import { UnlockSheet } from "@/components/UnlockSheet";
import type { AccessEntry } from "@/lib/contract";
import { useAccessLog, useAlerts, useConfig, useDeviceCommand, useHomeState, useHub, useNodes } from "@/lib/home";
import { clock, HOME_TZ } from "@/lib/format";
import { ALERT_COLOR, findLock, hubDown, isToday, nodeUi } from "@/lib/view";

const METHOD_WORD: Record<string, string> = { rfid: "card", fingerprint: "fingerprint", keypad: "keypad", web: "this app", exit_button: "exit button" };

function accessView(a: AccessEntry, openS: number) {
  if (a.method === "web") return { Icon: IPhone, title: "Remote unlock · this app", sub: `Unlocked for ${openS} s`, color: "#8FB8FF" };
  if (a.method === "exit_button") return { Icon: IExitDoor, title: "Exit button", sub: "Opened from inside", color: "#C5CAD1" };
  if (a.method === "rfid")
    return a.ok
      ? { Icon: ICard, title: `${a.who ?? "Someone"} · card`, sub: "Unlocked", color: "#34C759" }
      : { Icon: ICard, title: "Unknown card", sub: "Door stayed locked", color: "#FF8A84" };
  if (a.method === "fingerprint")
    return a.ok
      ? { Icon: IFinger, title: `${a.who ?? "Someone"} · fingerprint`, sub: "Unlocked", color: "#34C759" }
      : { Icon: IFinger, title: "Unknown fingerprint", sub: "Door stayed locked", color: "#FF8A84" };
  if (a.method !== "keypad") // a new way to open the door still gets a sensible line
    return { Icon: a.ok ? ILockOpen : ILockClosed, title: a.who ? `${a.who} · ${a.method}` : String(a.method), sub: a.ok ? "Unlocked" : "Door stayed locked", color: a.ok ? "#34C759" : "#FF8A84" };
  return a.ok
    ? { Icon: IPin, title: "Keypad · correct PIN", sub: "Unlocked", color: "#34C759" }
    : { Icon: IPin, title: "Wrong PIN", sub: "Door stayed locked", color: "#FF8A84" };
}

export default function SecurityPage() {
  const toast = useToast();
  const { data: config } = useConfig();
  const { data: state } = useHomeState();
  const { data: nodes } = useNodes();
  const hub = useHub();
  const { list: access } = useAccessLog(50);
  const { list: alerts } = useAlerts(40);
  const lock = findLock(config);
  const lockId = lock?.id ?? "door_lock"; // the hook needs an id while /config loads
  const openS = lock?.cfg.caps.lock?.open_s ?? 5;
  const door = useDeviceCommand(lockId, () => toast("The door didn't respond. It stayed locked."));
  const [confirm, setConfirm] = useState(false);
  const [shown, setShown] = useState<string | null>(null); // whose photos are open
  const [, tick] = useState(0);

  const lockoutUntil = state?.door?.lockout_until ?? 0;
  const lockout = lockoutUntil > Date.now();
  useEffect(() => {
    if (!lockout && state?.devices?.[lockId]?.v !== 1) return;
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [lockout, state?.devices?.[lockId]?.v]);

  const opening = door.busy;
  const conn = lock ? nodeUi(nodes, lock.node) : "never";
  const offline = conn !== "online";
  const open = !offline && state?.devices?.[lockId]?.v === 1;
  const has = (part: RegExp) => (lock?.room.hardware ?? []).some((h) => part.test(h));
  const camera = has(/camera|esp32-cam/i), cards = has(/rfid|rc522/i);
  const last = state?.door?.last_open;
  const left = Math.max(0, Math.ceil((lockoutUntil - Date.now()) / 1000));
  const attempts = config?.thresholds.door_lockout_attempts ?? 5;

  const title = conn === "never" ? "Not connected yet" : offline ? "Not connected" : open ? "Unlocked" : opening ? "Unlocking…" : "Locked";
  const sub = conn === "never"
    ? "The door node has not connected to the hub yet"
    : offline
    ? `${hubDown(hub) ? "The hub is silent" : "The door is offline"}, so the app can't see or open the door`
    : open
      ? `Locks again in ${openS} seconds`
      : opening
        ? "Waiting for the door to confirm"
        : lockout
          ? `Keypad blocked for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} after ${attempts} wrong attempts`
          : last
            ? `Last opened ${clock(last.at)} · ${METHOD_WORD[last.method] ?? last.method}`
            : "No one has opened it yet";
  const bg = offline ? "#1F2227" : open || opening ? "#1E2A3F" : lockout ? "#2A1716" : "#13261B";
  const fg = offline ? "#9BA1AA" : open || opening ? "#8FB8FF" : lockout ? "#FF8A84" : "#34C759";

  const suspicious = alerts.filter((a) => a.go === "security" && (a.level === "critical" || a.level === "warning")).slice(0, 6);
  const when = (at: number) => (isToday(at) ? clock(at) : `${new Date(at).toLocaleDateString("en-GB", { timeZone: HOME_TZ, weekday: "short" })} ${clock(at)}`);
  const todayAccess = access.filter((a) => isToday(a.at));

  return (
    <>
      <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700 }}>Security</h1>

      <section className="card" style={{ display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center", gap: 10, padding: "26px 16px" }}>
        <div style={{ width: 96, height: 96, borderRadius: "50%", display: "flex", alignItems: "center", justifyContent: "center", background: bg, color: fg }}>
          {open ? <ILockOpen size={40} /> : <ILockClosed size={40} />}
        </div>
        <div style={{ fontSize: 22, fontWeight: 700 }}>{title}</div>
        <div className="muted num" style={{ fontSize: 14 }}>{sub}</div>
        {!open && !opening && !offline && hub.link === "live" && (
          <button type="button" className="btn btn-light" style={{ marginTop: 6, minHeight: 46, padding: "0 22px" }} onClick={() => setConfirm(true)}>
            Unlock for {openS} seconds
          </button>
        )}
      </section>

      {camera && <LiveCamera hubOnline={hub.link === "live"} />}

      <section className="card">
        <h2 className="h-label">Suspicious attempts</h2>
        {suspicious.map((a) => (
          <div key={a.id} className="list-row" style={{ flexWrap: "wrap" }}>
            <span className="dot" style={{ background: ALERT_COLOR[a.level] }} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontWeight: 600 }}>{a.title}</div>
              <div className="muted num" style={{ fontSize: 12.5 }}>{when(a.at)} · {a.where}</div>
            </div>
            {!!a.photos?.length && (
              <button type="button" className="btn link-btn" aria-expanded={shown === a.id} onClick={() => setShown(shown === a.id ? null : a.id)}>
                {shown === a.id ? "Hide" : a.photos.length > 1 ? `${Math.min(3, a.photos.length)} photos` : "Photo"}
              </button>
            )}
            {shown === a.id && <DoorPhotos ids={a.photos!} />}
          </div>
        ))}
        {!suspicious.length && <div className="empty">None.{cards && camera ? ` An unknown card takes a photo, and ${config?.thresholds.door_alarm_after ?? 3} in a row raise the red alarm.` : ""}</div>}
      </section>

      <section className="card">
        <h2 className="h-label">Today at the door</h2>
        {todayAccess.map((a) => {
          const v = accessView(a, openS);
          return (
            <div key={a.id} className="list-row">
              <span className="ev-ic" style={{ color: v.color }}><v.Icon size={18} /></span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 600 }}>{v.title}</div>
                <div className="muted" style={{ fontSize: 12.5 }}>{v.sub}</div>
              </div>
              <span className="muted num" style={{ fontSize: 13 }}>{clock(a.at)}</span>
            </div>
          );
        })}
        {!todayAccess.length && <div className="empty">No one has used the door today.</div>}
      </section>

      {confirm && <UnlockSheet openS={openS} onClose={() => setConfirm(false)} onUnlock={() => door.send(1)} />}
    </>
  );
}

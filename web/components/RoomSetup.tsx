"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import type { HomeConfig } from "@/lib/contract";
import { useHomeState, useHub, useNodes } from "@/lib/home";
import { readingOf, sensorsOf, sensorWiring } from "@/lib/sensors";
import { setUnfinished, unfinished, type SetupStep } from "@/lib/unfinished";
import { hubDown, nodeUi } from "@/lib/view";
import { ICheck } from "./Icons";
import { StepHeader } from "./StepHeader";
import { useToast } from "./Toast";
import { WireGuide } from "./WireGuide";

const NAMES: Record<SetupStep, string> = { hub: "Prepare the hub", program: "Prepare the board", connect: "Connect the sensors", check: "Check" };
const INSTALLER = "sudo bash pi/deploy/install.sh";
const SLOW_MS = 60_000; // after this without an answer, say what may be wrong

function CopyLine({ text }: { text: string }) {
  const toast = useToast();
  return (
    <div className="ad-code">
      <code>{text}</code>
      <button type="button" className="btn" style={{ minHeight: 34, fontSize: 13 }}
        onClick={() => navigator.clipboard.writeText(text).then(() => toast("Copied"), () => toast("Could not copy. Select the text instead."))}>Copy</button>
    </div>
  );
}

function Todo({ n, children }: { n: number; children: ReactNode }) {
  return <div className="list-row" style={{ alignItems: "flex-start" }}><span className="num muted">{n}</span><div style={{ flex: 1, minWidth: 0 }}>{children}</div></div>;
}

const ForInstaller = () => <span className="chip" style={{ alignSelf: "flex-start" }}>For the person who installs the system</span>;

/** After a room was saved: get its board and sensors working, one step at a time, until real readings arrive. */
export function RoomSetup({ config, id }: { config: HomeConfig; id: string }) {
  const { data: nodes } = useNodes();
  const { data: home } = useHomeState();
  const down = hubDown(useHub());
  const room = config.rooms[id];
  const node = room.node;
  const sensors = sensorsOf(room);
  const online = !!nodes && nodeUi(nodes, node) === "online";
  const never = !!nodes && nodeUi(nodes, node) === "never";

  const [flow] = useState<SetupStep[]>(() => unfinished().rooms[id]?.flow
    ?? ["hub", ...(never ? ["program" as const] : []), ...(sensors.length ? ["connect" as const, "check" as const] : [])]);
  const [at, setAt] = useState<SetupStep>(() => unfinished().rooms[id]?.at ?? flow[0]);
  const [finished, setFinished] = useState(false);
  const [slow, setSlow] = useState(false);
  const i = Math.max(0, flow.indexOf(at));

  useEffect(() => { if (!finished) setUnfinished("rooms", id, { flow, at }); }, [id, flow, at, finished]);
  useEffect(() => {
    setSlow(false);
    window.scrollTo(0, 0);
    const t = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(t);
  }, [at]);

  const next = () => {
    if (i + 1 < flow.length) return setAt(flow[i + 1]);
    setUnfinished("rooms", id, null);
    setFinished(true);
  };

  if (finished)
    return (
      <section className="card">
        <div className="ad-mid">
          <div className="ad-big ok"><ICheck size={34} sw={2.2} /></div>
          <h1 style={{ fontSize: 24 }}>{room.name} is ready</h1>
          <p className="muted">{sensors.length || Object.keys(room.devices ?? {}).length ? "It is on Home now." : "Add its first device, and it appears on Home."}</p>
          <div className="ad-row">
            <Link href={`/settings/add-device?room=${id}`} className="btn btn-light">Add a device</Link>
            <Link href={`/room?id=${id}`} className="btn">Open {room.name}</Link>
          </div>
        </div>
      </section>
    );

  const readings = sensors.map((s) => ({ s, value: readingOf(s, online ? home?.rooms?.[id] : undefined) })); // only live readings prove a sensor
  const missing = readings.filter((r) => !r.value);
  const fresh = flow.includes("hub"); // a new room: the hub has to allow it first

  return (
    <>
      <StepHeader title={room.name} steps={flow.map((s) => NAMES[s])} step={i} onBack={i ? () => setAt(flow[i - 1]) : undefined} />

      {at === "hub" && (
        <>
          <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <ForInstaller />
            <div>
              <Todo n={1}>Wait one minute, so the hub has read the new room.</Todo>
              <Todo n={2}>On the Raspberry Pi, open a terminal in the project folder and run:<CopyLine text={INSTALLER} /></Todo>
              <Todo n={3}>Wait until it lists the four services as active.</Todo>
            </div>
            <div className="ad-note"><b>Why?</b> Each board may only use its own rooms. This adds the new room{flow.includes("program") ? " and makes a password for the new board" : ""}. It needs internet, and the home&apos;s automation restarts while it runs.</div>
          </section>
          <button type="button" className="btn btn-light btn-block" onClick={next}>Done, continue</button>
        </>
      )}

      {at === "program" && (
        <>
          <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <ForInstaller />
            <p className="muted" style={{ fontSize: 13.5, margin: 0 }}>Nothing to write: the program is ready, it only needs to know which board it is.</p>
            <div>
              <Todo n={1}>On a computer, open <b>firmware/room_node</b> in Arduino IDE. Copy <b>secrets.example.h</b> to <b>secrets.h</b>.</Todo>
              <Todo n={2}>Give the board this exact name:<CopyLine text={`#define NODE_NAME   "${node}"`} /></Todo>
              <Todo n={3}>Fill in the Wi-Fi name and password (2.4 GHz only) and the Pi&apos;s address.</Todo>
              <Todo n={4}>The board&apos;s own password is on the Pi, in the line that starts with <b>{node}:</b><CopyLine text="sudo cat /etc/smart-home/mqtt-users.txt" /></Todo>
              <Todo n={5}>Choose <b>ESP32 Dev Module</b>, connect the board by USB and press Upload.</Todo>
            </div>
            <div className="ad-note"><b>Keep secrets.h to yourself.</b> Don&apos;t send it or put it on GitHub.</div>
          </section>
          <section className="card">
            <div className="list-row">
              {online ? <span style={{ color: "#34C759" }}><ICheck size={18} /></span> : <span className="spin" />}
              <span style={{ flex: 1 }}>{online ? "The board is connected" : "Waiting for the board to connect…"}</span>
            </div>
            {!online && slow && !down && (
              <div className="ad-note warn" style={{ marginTop: 8 }}>
                Open the Serial Monitor at 115200. <b>WiFi: not connected</b> = the Wi-Fi name or password. <b>rc=4</b> or <b>rc=5</b> = the board&apos;s name or password. <b>rc=-2</b> = the Pi&apos;s address.
              </div>
            )}
          </section>
          <button type="button" className="btn btn-light btn-block" disabled={!online} onClick={next}>Continue</button>
        </>
      )}

      {at === "connect" && (
        <>
          <section className="card">
            <p className="muted" style={{ fontSize: 13.5, margin: "0 0 14px" }}>
              Take the power off the board first, USB too. The first drawing is the board, the second shows each part. Its left side is the <b style={{ color: "#F2F3F5" }}>{node}</b> board and the power rails. Sensors that are already connected stay as they are.
            </p>
            <WireGuide wiring={sensorWiring(sensors.map((s) => s.id))} config={config} node={node} />
          </section>
          <div className="ad-note warn"><b>3V3 means 3V3.</b> A sensor that sends 5V to a GPIO can damage the board.</div>
          <button type="button" className="btn btn-light btn-block" onClick={next}>I connected everything, power is on</button>
        </>
      )}

      {at === "check" && (
        <>
          <section className="card" aria-live="polite">
            {!online && !down && <div className="ad-note warn" style={{ marginBottom: 8 }}>The {node} board is not connected right now. Check its power.</div>}
            {readings.map(({ s, value }) => (
              <div key={s.id} className="list-row" style={{ alignItems: "flex-start" }}>
                {value ? <span style={{ color: "#34C759" }}><ICheck size={18} /></span> : <span className="spin" style={{ marginTop: 3 }} />}
                <span style={{ flex: 1, minWidth: 0 }}>
                  {s.label}
                  <div className="muted" style={{ fontSize: 12.5 }}>{!value && slow ? s.tip : s.test}</div>
                </span>
                <span className="num" style={{ fontWeight: 600, textAlign: "right" }}>{value ?? "Waiting…"}</span>
              </div>
            ))}
            {missing.length > 0 && slow && online && fresh && missing.length === readings.length && (
              <div className="ad-note warn" style={{ marginTop: 8 }}>Nothing arrives at all? Then the hub may not allow this room yet: go back and run the installer again.</div>
            )}
          </section>
          {missing.length === 0
            ? <button type="button" className="btn btn-light btn-block" onClick={next}>Everything works, finish</button>
            : <Link href="/settings" className="btn btn-block">Finish later</Link>}
        </>
      )}
    </>
  );
}

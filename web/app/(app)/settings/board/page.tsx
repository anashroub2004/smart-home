"use client";

// /settings/board?id=living: the board as it looks, and what every pin does. Tap a pin to see who uses it.

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { BoardDrawing, type Mark } from "@/components/BoardDrawing";
import { BoardPicker } from "@/components/BoardPicker";
import { ScreenHeader } from "@/components/ScreenHeader";
import { useToast } from "@/components/Toast";
import { boardOf, DEVICE_PINS, pinUses, whereIs, type PinState } from "@/lib/boards";
import type { BoardType } from "@/lib/contract";
import { setBoard, useConfig } from "@/lib/home";

const LOOK: Record<PinState, [color: string, label: string]> = {
  free: ["#34C759", "Free"], used: ["#F5A524", "In use"], kept: ["#4C8DFF", "Kept for a sensor"], no: ["#55595F", "Don't use"],
};

export default function BoardPage() {
  return <Suspense fallback={<div className="skeleton" />}><BoardScreen /></Suspense>;
}

function BoardScreen() {
  const id = useSearchParams().get("id") ?? "";
  const { data: config } = useConfig();
  const toast = useToast();
  const [pin, setPin] = useState<number | null>(null);
  const [change, setChange] = useState(false);
  if (!config) return <div className="skeleton" />;
  const node = config.nodes[id];
  if (!node) return <><ScreenHeader title="Board" back="/settings" /><section className="card">This board is not in the home any more.</section></>;

  const board = boardOf(config, id);
  const uses = pinUses(config, id);
  const free = DEVICE_PINS.filter((p) => uses[p].state === "free");
  const marks: Record<number, Mark> = {};
  for (const [p, u] of Object.entries(uses)) marks[Number(p)] = { color: LOOK[u.state][0] };
  const save = (b: BoardType) => setBoard(config, id, b).then(() => setChange(false), () => toast("Could not save. Check your connection."));

  return (
    <>
      <ScreenHeader title={node.name} back="/settings" />
      {!board || change ? <section className="card"><BoardPicker value={board} onPick={save} /></section> : (
        <section className="card">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 14px", marginBottom: 14, fontSize: 12.5 }}>
            {Object.values(LOOK).map(([color, label]) => <span key={label} style={{ display: "flex", alignItems: "center", gap: 6 }}><i className="dot" style={{ background: color }} />{label}</span>)}
          </div>
          <BoardDrawing type={board} marks={marks} selected={pin} onPin={setPin} />
          <div className="ad-note" style={{ marginTop: 14 }} aria-live="polite">
            {pin === null ? "Tap a pin to see what it does." : <><b>GPIO {pin}: {LOOK[uses[pin].state][1].toLowerCase()}.</b> {uses[pin].who}<br />{whereIs(board, pin)}</>}
          </div>
          <button type="button" className="btn link-btn" onClick={() => setChange(true)}>My board looks different</button>
        </section>
      )}
      <section className="card">
        <div className="h-label">{free.length} free {free.length === 1 ? "pin" : "pins"}</div>
        <p className="num" style={{ margin: "0 0 10px" }}>{free.map((p) => `GPIO ${p}`).join(" · ") || "None left"}</p>
        {Object.entries(uses).filter(([, u]) => u.state === "used").map(([p, u]) => (
          <div key={p} className="list-row" style={{ alignItems: "flex-start" }}><span className="num" style={{ width: 66 }}>GPIO {p}</span><span className="muted" style={{ flex: 1, minWidth: 0, fontSize: 13.5 }}>{u.who}</span></div>
        ))}
        <p className="muted" style={{ fontSize: 12.5, margin: "10px 0 0" }}>This comes from what was added in the app. A wire you connected without adding it here is not shown.</p>
      </section>
      <Link href="/settings/add-device" className="btn btn-block">Add a device</Link>
    </>
  );
}

"use client";

import { useState } from "react";
import type { Wiring } from "@/lib/wiring";
import { WiringDiagram } from "./WiringDiagram";

/** The drawing and the list of its wires: tap one to see it alone, tap it again when it is connected. */
export function WireGuide({ wiring }: { wiring: Wiring }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [done, setDone] = useState<Set<number>>(new Set());

  const tap = (i: number) => {
    const next = new Set(done);
    if (next.delete(i)) { setDone(next); return setSelected(i); }
    if (selected !== i) return setSelected(i);
    next.add(i);
    setDone(next);
    const open = wiring.steps.findIndex((_, j) => !next.has(j));
    setSelected(open < 0 ? null : open);
  };

  return (
    <>
      <WiringDiagram wiring={wiring} selected={selected} />
      <div style={{ marginTop: 14 }}>
        {wiring.steps.map((s, i) => (
          <button key={i} type="button" className={`ad-wire${selected === i ? " on" : ""}${done.has(i) ? " done" : ""}`} aria-pressed={done.has(i)} onClick={() => tap(i)}>
            <span className="n" style={{ background: s.color }}>{done.has(i) ? "✓" : i + 1}</span>
            <span>{s.text}</span>
          </button>
        ))}
      </div>
      <p className="muted" style={{ fontSize: 12.5, margin: "10px 0 0" }}>Tap a wire to see it alone. Tap it again when it is connected.</p>
    </>
  );
}

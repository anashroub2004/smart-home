"use client";

import { useState } from "react";
import { boardOf, whereIs } from "@/lib/boards";
import type { HomeConfig } from "@/lib/contract";
import { setBoard } from "@/lib/home";
import type { Wiring } from "@/lib/wiring";
import { BoardDrawing, type Mark } from "./BoardDrawing";
import { BoardPicker } from "./BoardPicker";
import { useToast } from "./Toast";
import { WiringDiagram } from "./WiringDiagram";

const gpioOf = (text: string) => { const m = text.match(/^GPIO (\d+)/); return m ? Number(m[1]) : null; };

/** Where the wires go on the real board, the parts, and the list of wires: tap one to see it alone, again when it is connected. */
export function WireGuide({ wiring, config, node }: { wiring: Wiring; config: HomeConfig; node: string }) {
  const toast = useToast();
  const [selected, setSelected] = useState<number | null>(null);
  const [done, setDone] = useState<Set<number>>(new Set());
  const [change, setChange] = useState(false);
  const [saving, setSaving] = useState(false);
  const board = boardOf(config, node);

  const tap = (i: number) => {
    const next = new Set(done);
    if (next.delete(i)) { setDone(next); return setSelected(i); }
    if (selected !== i) return setSelected(i);
    next.add(i);
    setDone(next);
    const open = wiring.steps.findIndex((_, j) => !next.has(j));
    setSelected(open < 0 ? null : open);
  };

  const marks: Record<number, Mark> = {};
  wiring.steps.forEach((s, i) => {
    const g = gpioOf(s.text);
    if (g !== null) marks[g] = { color: s.color, text: `GPIO ${g}`, dim: selected !== null && selected !== i };
  });
  const toRail = selected !== null && gpioOf(wiring.steps[selected].text) === null;

  return (
    <>
      {!board || change ? (
        <div style={{ marginBottom: 18 }}>
          <BoardPicker value={board} disabled={saving} onPick={(b) => {
            setSaving(true);
            setBoard(config, node, b).then(() => setChange(false), () => toast("Could not save. Check your connection.")).finally(() => setSaving(false));
          }} />
        </div>
      ) : (
        <div style={{ marginBottom: 18 }}>
          <BoardDrawing type={board} marks={marks} />
          <p className="muted" style={{ fontSize: 12.5, margin: "8px 0 0", textAlign: "center" }}>
            {toRail ? "This wire doesn't go to a GPIO. See the drawing below." : "Hold it like this: USB at the bottom. The number printed on your board is the one that counts."}
            {" "}<button type="button" className="btn link-btn" style={{ minHeight: 0, padding: 0, fontSize: 12.5 }} onClick={() => setChange(true)}>My board looks different</button>
          </p>
        </div>
      )}
      <WiringDiagram wiring={wiring} selected={selected} />
      <div style={{ marginTop: 14 }}>
        {wiring.steps.map((s, i) => {
          const g = gpioOf(s.text);
          return (
            <button key={i} type="button" className={`ad-wire${selected === i ? " on" : ""}${done.has(i) ? " done" : ""}`} aria-pressed={done.has(i)} onClick={() => tap(i)}>
              <span className="n" style={{ background: s.color }}>{done.has(i) ? "✓" : i + 1}</span>
              <span>{s.text}{board && g !== null && <small className="muted" style={{ display: "block", fontSize: 12.5 }}>{whereIs(board, g)}</small>}</span>
            </button>
          );
        })}
      </div>
      <p className="muted" style={{ fontSize: 12.5, margin: "10px 0 0" }}>Tap a wire to see it alone. Tap it again when it is connected.</p>
    </>
  );
}

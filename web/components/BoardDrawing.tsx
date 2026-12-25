import { BOARDS, type Pad } from "@/lib/boards";
import type { BoardType } from "@/lib/contract";

const ROW = 21, TOP = 74, W = 352, X = 86, BW = 180; // the board is 180 wide, labels of the wires go beside it

export interface Mark { color: string; text?: string; dim?: boolean }

/** The board as it looks: antenna on top, USB at the bottom. `marks` = the pins to colour, by GPIO. */
export function BoardDrawing({ type, marks, onPin, selected, small }: {
  type: BoardType; marks?: Record<number, Mark>; onPin?: (gpio: number) => void; selected?: number | null; small?: boolean;
}) {
  const b = BOARDS[type];
  const h = TOP + b.perSide * ROW + 28;
  const side = (pads: Pad[], left: boolean) => pads.map(([label, gpio], i) => {
    const y = TOP + i * ROW + 6;
    const m = gpio === undefined ? undefined : marks?.[gpio];
    const x = left ? X + 11 : X + BW - 11;
    const pick = gpio !== undefined && onPin ? () => onPin(gpio) : undefined;
    return (
      <g key={i} opacity={m?.dim ? 0.25 : 1} onClick={pick} style={pick && { cursor: "pointer" }}>
        {pick && <rect x={left ? 0 : X + BW / 2} y={y - ROW / 2} width={X + BW / 2} height={ROW} fill="transparent" />}
        {m?.text && (
          <>
            <path d={left ? `M${X - 14} ${y}H${x}` : `M${x} ${y}H${X + BW + 14}`} stroke={m.color} strokeWidth={3} />
            <rect x={left ? 4 : X + BW + 14} y={y - 9} width={68} height={18} rx={6} fill={m.color} />
            <text x={left ? 38 : X + BW + 48} y={y + 4} textAnchor="middle" fill="#0E0F12" fontSize={10.5} fontWeight={700}>{m.text}</text>
          </>
        )}
        <circle cx={x} cy={y} r={6} fill={m?.color ?? "#6B7078"} stroke={selected === gpio && gpio !== undefined ? "#FFFFFF" : "none"} strokeWidth={2} />
        {!small && <text x={left ? X + 24 : X + BW - 24} y={y + 4} textAnchor={left ? "start" : "end"} fill={m ? "#FFFFFF" : "#9BA1AA"} fontSize={11.5} fontWeight={m ? 700 : 500}>{label}</text>}
      </g>
    );
  });
  return (
    <svg viewBox={small ? `${X - 4} 0 ${BW + 8} ${h + 6}` : `0 0 ${W} ${h + 6}`} role="img" aria-label={`ESP32 board with ${b.name}, USB at the bottom`}
      style={{ display: "block", width: "100%", maxWidth: small ? 92 : 440, margin: "0 auto" }}>
      <rect x={X} y={2} width={BW} height={h - 8} rx={10} fill="#16181C" stroke="#4A4F57" />
      <path d={`M${X + 55} 18v-8h14v8h14v-8h14v8h14v-8h14v8`} fill="none" stroke="#C9A94E" strokeWidth={2.5} />
      <rect x={X + 58} y={24} width={BW - 116} height={h > 440 ? 120 : 110} rx={5} fill="#B9BEC5" />
      {!small && <text x={X + BW / 2} y={82} textAnchor="middle" fill="#33363C" fontSize={12} fontWeight={700}>ESP32</text>}
      {side(b.left, true)}
      {side(b.right, false)}
      <rect x={X + BW / 2 - 20} y={h - 22} width={40} height={24} rx={4} fill="#8B9097" />
      {!small && <text x={X + BW / 2} y={h - 6} textAnchor="middle" fill="#0E0F12" fontSize={10.5} fontWeight={700}>USB</text>}
    </svg>
  );
}

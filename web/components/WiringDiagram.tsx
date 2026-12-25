import type { Wiring } from "@/lib/wiring";

const ROW = 30;
const rowY = (y: number, row: number) => y + 43 + row * ROW;

/** The node and the power rails on the left, the parts on the right. `selected` = show one wire alone. */
export function WiringDiagram({ wiring, selected }: { wiring: Wiring; selected: number | null }) {
  const dim = (step: number) => (selected === null || selected === step ? 1 : 0.16);
  let y = 8;
  const top = wiring.parts.map((p) => {
    const at = y;
    y += 30 + Math.max(p.left.length, p.right.length) * ROW + 14;
    return at;
  });
  return (
    <svg viewBox={`0 0 352 ${y}`} style={{ width: "100%", maxWidth: 470, display: "block", margin: "0 auto" }} role="img"
      aria-label="Wiring drawing. The same wires are listed below it.">
      {wiring.parts.map((p, k) => (
        <g key={k}>
          <rect x={172} y={top[k]} width={158} height={30 + Math.max(p.left.length, p.right.length) * ROW} rx={12} fill="#1F2227" stroke="#33363C" />
          <text x={184} y={top[k] + 20} fill="#F2F3F5" fontSize={p.name.length > 22 ? 9.5 : 12} fontWeight={700}>{p.name}</text>
          {p.left.map((w, row) => (
            <g key={row} opacity={dim(w.step)}>
              <rect x={6} y={rowY(top[k], row) - 11} width={66} height={22} rx={7} fill={w.color} />
              <text x={39} y={rowY(top[k], row) + 4} textAnchor="middle" fill="#0E0F12" fontSize={11} fontWeight={700}>{w.from}</text>
              <path d={`M72 ${rowY(top[k], row)}H172`} stroke={w.color} strokeWidth={3.5} />
              <circle cx={172} cy={rowY(top[k], row)} r={5} fill={w.color} />
              <text x={184} y={rowY(top[k], row) + 4} fill="#DADDE2" fontSize={11}>{w.terminal}</text>
            </g>
          ))}
          {p.right.map((label, row) => (
            <text key={label + row} x={318} y={rowY(top[k], row) + 4} textAnchor="end" fill="#DADDE2" fontSize={11}>{label}</text>
          ))}
        </g>
      ))}
      {wiring.links.map((l) => {
        const y1 = rowY(top[l.from[0]], l.from[1]), y2 = rowY(top[l.to[0]], l.to[1]);
        return (
          <g key={l.step} opacity={dim(l.step)}>
            <path d={`M330 ${y1}h14V${y2}h-14`} fill="none" stroke={l.color} strokeWidth={3.5} />
            <circle cx={330} cy={y1} r={5} fill={l.color} />
            <circle cx={330} cy={y2} r={5} fill={l.color} />
          </g>
        );
      })}
    </svg>
  );
}

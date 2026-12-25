import { BOARDS, BOARD_TYPES } from "@/lib/boards";
import type { BoardType } from "@/lib/contract";
import { BoardDrawing } from "./BoardDrawing";

/** "Which of these do you have?" Software can't tell: both boards carry the same chip. */
export function BoardPicker({ value, onPick, disabled }: { value?: BoardType; onPick: (b: BoardType) => void; disabled?: boolean }) {
  return (
    <div className="ad-q">
      <b>Which one looks like your board?</b>
      <small>Count the pins on one side.</small>
      <div className="ad-opts" style={{ gridTemplateColumns: "1fr 1fr" }}>
        {BOARD_TYPES.map((t) => (
          <button key={t} type="button" className={value === t ? "ad-opt on" : "ad-opt"} aria-pressed={value === t} disabled={disabled} onClick={() => onPick(t)}>
            <BoardDrawing type={t} small />
            <span style={{ display: "block", marginTop: 8 }}>{BOARDS[t].perSide} on each side<small>{BOARDS[t].name}</small></span>
          </button>
        ))}
      </div>
      <small style={{ margin: 0 }}>It must be a normal ESP32 (ESP32-WROOM-32). An ESP32-S3 or ESP32-C3 has other pins and doesn&apos;t work here.</small>
    </div>
  );
}
